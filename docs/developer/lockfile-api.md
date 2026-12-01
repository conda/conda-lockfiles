# Lockfile inspection and transcoding

## Read package records without downloads

`records_from_conda_urls()` normally fetches package archives and fills missing metadata from the package cache. Pass `metadata_only=True` to reconstruct records using only the URLs and metadata already in a lockfile.

This supports workspace freshness checks, such as comparing a locked package with a `MatchSpec`, without installing packages or touching the cache:

```python
from conda.models.match_spec import MatchSpec

from conda_lockfiles.records_from_conda_urls import records_from_conda_urls

url = "https://files.pythonhosted.org/packages/example-1.2-py3-none-any.whl"
(record,) = records_from_conda_urls(
    {
        url: {
            "name": "example",
            "version": "1.2",
            "build": "py3_none_any_0",
            "build_number": 0,
            "subdir": "noarch",
            "channel": "conda-pypi",
            "depends": [],
        }
    },
    metadata_only=True,
    platform="linux-64",
)
assert MatchSpec("conda-pypi::example=1.2=py3_none_any_0").match(record)
```

The existing positional arguments remain supported. In metadata-only mode, `dry_run` and `download_only` have no effect and the function produces no console output.

Conda archive URLs supply their name, version, build and subdir. Embedded identity fields must agree with the URL. Wheels require an explicit solved conda `name`, `version`, `build` and `build_number`, since a wheel filename cannot recover conda name mappings, build strings or build numbers. Missing wheel identity, including an absent or null `build_number`, raises `CondaValueError` with a request to regenerate the lockfile.

Supply a wheel's `subdir` in its metadata, or pass the selected conda `platform`. An explicit `noarch` value is retained. For a wheel shared across multiple target platforms, omit its platform-specific `subdir` from the shared metadata and pass each selected platform separately. A named workspace target must first be resolved to its conda subdir by the caller.

Include the declared channel in the metadata to preserve channel-specific matching. Format converters already resolve wheel channels using `channel_for_package_url()`. Consumers working directly with URL mappings can use that same function to obtain the channel override.

Explicit build numbers, including zero, are retained. Conda archive build numbers are inferred from the URL when absent. Hashes, dependencies and other supplied package fields are retained. Conflicting identity metadata and unsafe wheel identity fields are rejected.

These records may lack archive metadata needed for installation. Use the default fetching mode, or a loader's `env` or `env_for()`, when preparing an installation. Metadata-only reconstruction does not verify package contents against the supplied hashes.

## Transcode a lockfile

`CondaLockV1Loader.transcode()` and `RattlerLockV6Loader.transcode()` render selected platforms as a supported lockfile format without downloading archives or reading package caches:

```python
from conda_lockfiles.rattler_lock.v6 import RattlerLockV6Loader

loader = RattlerLockV6Loader("pixi.lock")
content = loader.transcode(("linux-64", "osx-arm64"), format_name="conda-lock")
```

The method returns serialized text and leaves the source file unchanged. Supported output formats are conda-lock v1 and rattler-lock v6, including their aliases. It keeps the intermediate environments internal and uses the same metadata-only record conversion described above.

Transcoding rejects package types or environment layouts that the exporters cannot retain, including external PyPI packages, optional or non-main conda-lock packages, and rattler lockfiles with multiple environments. Wheels can be transcoded when their solved identity is present. Conda-lock v1 does not store a wheel's conda build string, so those wheel records require the fetching API.
