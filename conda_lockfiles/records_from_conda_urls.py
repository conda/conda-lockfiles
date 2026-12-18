from __future__ import annotations

from typing import TYPE_CHECKING
from urllib.parse import urlsplit

from conda import CondaError
from conda.base.context import context
from conda.common.io import dashlist
from conda.core.package_cache_data import PackageCacheData, ProgressiveFetchExtract
from conda.exceptions import (
    CondaExitZero,
    CondaValueError,
    DryRunExit,
)
from conda.models.channel import Channel
from conda.models.dist import Dist
from conda.models.match_spec import MatchSpec
from conda.models.records import PackageRecord

if TYPE_CHECKING:
    from typing import Any, Final

    CondaPackageURL = str
    CondaPackageMetadata = dict[str, Any]


_WINDOWS_RESERVED_STEMS: Final = {
    "AUX",
    "CON",
    "CONIN$",
    "CONOUT$",
    "NUL",
    "PRN",
    *(f"COM{digit}" for digit in "123456789¹²³"),
    *(f"LPT{digit}" for digit in "123456789¹²³"),
}


def records_from_conda_urls(
    metadata_by_url: dict[CondaPackageURL, CondaPackageMetadata],
    dry_run: bool = False,
    download_only: bool = context.download_only,
    *,
    metadata_only: bool = False,
    platform: str | None = None,
) -> tuple[PackageRecord, ...]:
    """
    Return PackageRecords for a set of conda package URLs.

    Any metadata specified for the url in `metadata_by_url` will be reflected
    in the resulting PackageRecords. Fields not specified are filled from the
    package cache.

    With *metadata_only*, reconstruct records from URLs and supplied metadata
    without accessing package archives or caches. These records support lockfile
    inspection and transcoding. They may lack metadata needed for installation.
    Fetch-related *dry_run* and *download_only* flags have no effect in this mode.

    Wheels require their solved conda name, version, build and build number in
    the metadata. Their subdir must be supplied there or as the target *platform*.
    A supplied ``noarch`` subdir takes precedence over the target platform.
    """
    if metadata_only:
        return _records_from_metadata(metadata_by_url, platform=platform)

    fetch_specs = [
        MatchSpec(
            {"url": url} if urlsplit(url).path.endswith(".whl") else url,
            **{key: metadata[key] for key in ("md5", "sha256") if key in metadata},
        )
        for url, metadata in metadata_by_url.items()
    ]

    if dry_run:
        print("\nDry run would have fetched the following package records:")
        print(dashlist(fetch_specs))

        raise DryRunExit()

    pfe = ProgressiveFetchExtract(fetch_specs)
    pfe.execute()

    if download_only:
        raise CondaExitZero(
            "Package caches prepared. Installed cancelled with --download-only option."
        )

    records: list[PackageRecord] = []
    for fetch_spec in fetch_specs:
        cache_record = next(PackageCacheData.query_all(fetch_spec), None)
        if cache_record is None:
            raise AssertionError(f"Missing package cache record for: {fetch_spec}")
        url = fetch_spec.get("url")
        overrides = metadata_by_url.get(url, {})
        records.append(
            PackageRecord.from_objects(
                cache_record,
                **overrides,
            )
        )
    return tuple(records)


def _records_from_metadata(
    metadata_by_url: dict[CondaPackageURL, CondaPackageMetadata],
    *,
    platform: str | None,
) -> tuple[PackageRecord, ...]:
    """Reconstruct records while retaining the identity of solved wheel packages."""
    records: list[PackageRecord] = []
    for url, metadata in metadata_by_url.items():
        try:
            if "pypi" in metadata:
                raise ValueError("Package URL has inconsistent package sources")
            for key in ("conda", "url"):
                if metadata.get(key, url) != url:
                    raise ValueError(f"Package URL disagrees with its {key} metadata")
            filename = urlsplit(url).path.rsplit("/", 1)[-1]
            if filename.endswith(".whl"):
                fields = {
                    key: metadata.get(key) for key in ("name", "version", "build")
                }
                if not all(
                    isinstance(value, str) and value for value in fields.values()
                ):
                    raise ValueError(
                        "Wheel package is missing identity metadata. "
                        "Regenerate the lockfile"
                    )
                # Prefix records use this identity as a filename on every platform.
                record_filename = (
                    f"{fields['name']}-{fields['version']}-{fields['build']}.json"
                )
                if (
                    record_filename.split(".", 1)[0].upper() in _WINDOWS_RESERVED_STEMS
                    or len(record_filename.encode("utf-8", errors="surrogatepass"))
                    > 255
                    or any(
                        ord(char) < 32
                        or 0x7F <= ord(char) <= 0x9F
                        or char in '<>:"/\\|?*'
                        for char in record_filename
                    )
                ):
                    raise ValueError("Wheel package has unsafe identity metadata")
                subdir = metadata.get("subdir")
                if subdir is not None and (not isinstance(subdir, str) or not subdir):
                    raise ValueError("Wheel package has invalid subdir metadata")
                if subdir is None and platform not in context.known_subdirs:
                    raise ValueError(
                        "Cannot determine a conda subdir for wheel package"
                    )
                fields.update(subdir=subdir, fn=filename)
                channel = metadata.get("channel") or Channel(url)
                build_number = metadata.get("build_number")
                if build_number is None:
                    raise ValueError(
                        "Wheel package is missing build_number metadata. "
                        "Regenerate the lockfile"
                    )
            else:
                dist = Dist(url)
                fields = {
                    "name": dist.name,
                    "version": dist.version,
                    "build": dist.build_string,
                    "subdir": dist.subdir,
                    "fn": dist.to_filename(),
                }
                channel = metadata.get("channel") or dist.channel
                build_number = dist.build_number
            for key, value in fields.items():
                if metadata.get(key) is not None and metadata[key] != value:
                    raise ValueError(f"Package URL disagrees with its {key} metadata")
            if (
                fields["subdir"] is not None
                and platform in context.known_subdirs
                and fields["subdir"] not in {"noarch", platform}
            ):
                raise ValueError("Package URL does not match target platform")
            fields["subdir"] = fields["subdir"] or platform
            records.append(
                PackageRecord.from_objects(
                    metadata,
                    **fields,
                    build_number=metadata.get("build_number", build_number),
                    channel=channel,
                    url=url,
                )
            )
        except (CondaError, TypeError, ValueError) as e:
            detail = (
                "Invalid conda package URL" if isinstance(e, CondaError) else str(e)
            )
            raise CondaValueError(
                f"Unable to reconstruct a package record from a lockfile URL: {detail}"
            ) from e
    return tuple(records)
