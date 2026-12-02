from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from conda.base.context import reset_context
from conda.core.package_cache_data import PackageCacheData, ProgressiveFetchExtract
from conda.exceptions import CondaValueError, DryRunExit

from conda_lockfiles.records_from_conda_urls import records_from_conda_urls

if TYPE_CHECKING:
    from typing import Any


WHEEL_URL = (
    "https://files.pythonhosted.org/packages/ab/cd/"
    "apache_airflow-2.10.0-py3-none-any.whl"
)
ARCHIVE_URL = "https://conda.anaconda.org/conda-forge/linux-64/probe-1.0-h123_3.conda"


@pytest.fixture
def wheel_metadata() -> dict[str, Any]:
    return {
        "name": "airflow",
        "version": "2.10.0",
        "build": "solved_build_7",
        "build_number": 7,
        "subdir": "noarch",
        "channel": "conda-pypi",
        "depends": ["python >=3.11"],
        "md5": "0123456789abcdef0123456789abcdef",
        "sha256": "a" * 64,
    }


@pytest.fixture
def reject_package_access(monkeypatch: pytest.MonkeyPatch) -> None:
    def reject(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("Metadata-only reconstruction must not access packages")

    monkeypatch.setattr(ProgressiveFetchExtract, "execute", reject)
    monkeypatch.setattr(PackageCacheData, "query_all", reject)


def test_records_from_urls_and_metadata() -> None:
    md5 = "4222072737ccff51314b5ece9c7d6f5a"
    sha256 = "5aaa366385d716557e365f0a4e9c3fca43ba196872abbbe3d56bb610d131e192"
    license = "ONLY_IN_TEST"

    metadata_by_url = {
        "https://conda.anaconda.org/conda-forge/noarch/tzdata-2025b-h78e105d_0.conda": {
            "md5": md5,
            "sha256": sha256,
            "license": license,
        },
    }
    records = records_from_conda_urls(metadata_by_url)
    assert isinstance(records, tuple)
    assert len(records) == 1
    record = records[0]
    assert record.name == "tzdata"
    # set by passed metadata
    assert record.md5 == md5
    assert record.sha256 == sha256
    assert record.license == license
    # only known after downloading
    assert record.size == 122_968


@pytest.mark.parametrize(
    "build_number", [pytest.param(0, id="zero"), 7, pytest.param(None, id="omitted")]
)
@pytest.mark.parametrize("extension", [".conda", ".tar.bz2"])
@pytest.mark.usefixtures("reject_package_access")
def test_metadata_only_archive_identity(
    extension: str, build_number: int | None
) -> None:
    url = ARCHIVE_URL.removesuffix(".conda") + extension
    metadata: dict[str, Any] = {
        "depends": ["python >=3.11"],
        "license": "BSD-3-Clause",
        "sha256": "a" * 64,
    }
    if build_number is not None:
        metadata["build_number"] = build_number
    original = metadata.copy()

    (record,) = records_from_conda_urls({url: metadata}, metadata_only=True)

    assert (record.name, record.version, record.build) == ("probe", "1.0", "h123_3")
    assert record.build_number == (3 if build_number is None else build_number)
    assert record.subdir == "linux-64"
    assert record.channel.canonical_name == "conda-forge"
    assert record.fn == f"probe-1.0-h123_3{extension}"
    assert record.url == url
    assert record.depends == ("python >=3.11",)
    assert record.license == "BSD-3-Clause"
    assert record.sha256 == "a" * 64
    assert metadata == original


@pytest.mark.parametrize("build_number", [pytest.param(0, id="zero"), 7])
@pytest.mark.parametrize(
    "filename,subdir",
    [
        ("apache_airflow-2.10.0-py3-none-any.whl", "noarch"),
        (
            "apache_airflow-2.10.0-cp313-cp313-manylinux_2_17_x86_64.whl",
            "linux-64",
        ),
    ],
    ids=["pure-python", "platform-wheel"],
)
@pytest.mark.usefixtures("reject_package_access")
def test_metadata_only_wheel_preserves_solved_identity(
    wheel_metadata: dict[str, Any],
    filename: str,
    subdir: str,
    build_number: int,
) -> None:
    url = WHEEL_URL.rsplit("/", 1)[0] + "/" + filename
    wheel_metadata["subdir"] = subdir
    wheel_metadata["build_number"] = build_number
    original = wheel_metadata.copy()

    (record,) = records_from_conda_urls({url: wheel_metadata}, metadata_only=True)

    assert record.name == "airflow"
    assert record.version == "2.10.0"
    assert record.build == "solved_build_7"
    assert record.build_number == build_number
    assert record.channel.canonical_name == "conda-pypi"
    assert record.subdir == subdir
    assert record.fn == filename
    assert record.url == url
    assert record.depends == ("python >=3.11",)
    assert record.md5 == "0123456789abcdef0123456789abcdef"
    assert record.sha256 == "a" * 64
    assert wheel_metadata == original


@pytest.mark.parametrize("present", [False, True], ids=["missing", "null"])
@pytest.mark.usefixtures("reject_package_access")
def test_metadata_only_wheel_requires_build_number(
    wheel_metadata: dict[str, Any], present: bool
) -> None:
    if present:
        wheel_metadata["build_number"] = None
    else:
        del wheel_metadata["build_number"]

    with pytest.raises(
        CondaValueError, match="missing build_number metadata.*Regenerate the lockfile"
    ):
        records_from_conda_urls({WHEEL_URL: wheel_metadata}, metadata_only=True)


@pytest.mark.usefixtures("reject_package_access")
def test_metadata_only_wheel_uses_url_path_for_filename(
    wheel_metadata: dict[str, Any],
) -> None:
    url = WHEEL_URL + "?download=1#artifact"

    (record,) = records_from_conda_urls({url: wheel_metadata}, metadata_only=True)

    assert record.fn == "apache_airflow-2.10.0-py3-none-any.whl"
    assert record.url == url


@pytest.mark.parametrize("dry_run", [False, True], ids=["normal", "dry-run"])
@pytest.mark.parametrize("download_only", [False, True], ids=["install", "download"])
@pytest.mark.usefixtures("reject_package_access")
def test_metadata_only_ignores_fetch_modes_without_output(
    wheel_metadata: dict[str, Any],
    dry_run: bool,
    download_only: bool,
    capsys: pytest.CaptureFixture[str],
) -> None:
    records = records_from_conda_urls(
        {WHEEL_URL: wheel_metadata},
        dry_run=dry_run,
        download_only=download_only,
        metadata_only=True,
    )

    assert len(records) == 1
    assert isinstance(records, tuple)
    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("field", ["name", "version", "build"])
@pytest.mark.parametrize(
    "present,value",
    [(False, None), (True, None), (True, ""), (True, 7)],
    ids=["missing", "none", "empty", "number"],
)
@pytest.mark.usefixtures("reject_package_access")
def test_metadata_only_wheel_requires_solved_identity(
    wheel_metadata: dict[str, Any], field: str, present: bool, value: Any
) -> None:
    if present:
        wheel_metadata[field] = value
    else:
        del wheel_metadata[field]

    with pytest.raises(CondaValueError, match="Regenerate the lockfile"):
        records_from_conda_urls({WHEEL_URL: wheel_metadata}, metadata_only=True)


@pytest.mark.parametrize("field", ["name", "version", "build"])
@pytest.mark.parametrize(
    "character",
    ["/", "\\", ":", "\0", "\n", "\x7f", "?", "*", '"', "<", ">", "|"],
    ids=[
        "slash",
        "backslash",
        "colon",
        "null",
        "newline",
        "delete",
        "question",
        "asterisk",
        "quote",
        "less-than",
        "greater-than",
        "pipe",
    ],
)
@pytest.mark.usefixtures("reject_package_access")
def test_metadata_only_wheel_rejects_unsafe_identity(
    wheel_metadata: dict[str, Any], field: str, character: str
) -> None:
    wheel_metadata[field] = "bad" + character + "value"

    with pytest.raises(CondaValueError, match="unsafe identity metadata"):
        records_from_conda_urls({WHEEL_URL: wheel_metadata}, metadata_only=True)


@pytest.mark.parametrize(
    "field,value",
    [
        ("name", "different-name"),
        ("version", "2.0"),
        ("build", "other_0"),
        ("subdir", "osx-arm64"),
    ],
    ids=["name", "version", "build", "subdir"],
)
@pytest.mark.usefixtures("reject_package_access")
def test_metadata_only_archive_rejects_conflicting_identity(
    field: str, value: str
) -> None:
    with pytest.raises(CondaValueError, match=f"disagrees with its {field} metadata"):
        records_from_conda_urls({ARCHIVE_URL: {field: value}}, metadata_only=True)


@pytest.mark.parametrize("wheel", [False, True], ids=["archive", "wheel"])
@pytest.mark.parametrize(
    "field,value",
    [("fn", "other-1.0-0.conda"), ("url", "https://example.test/other.conda")],
    ids=["filename", "url"],
)
@pytest.mark.usefixtures("reject_package_access")
def test_metadata_only_rejects_conflicting_source(
    wheel_metadata: dict[str, Any], wheel: bool, field: str, value: str
) -> None:
    url, metadata = (WHEEL_URL, wheel_metadata) if wheel else (ARCHIVE_URL, {})
    metadata[field] = value

    with pytest.raises(CondaValueError, match=f"disagrees with its {field} metadata"):
        records_from_conda_urls({url: metadata}, metadata_only=True)


@pytest.mark.parametrize(
    "subdir,platform,expected",
    [
        ("noarch", None, "noarch"),
        ("noarch", "linux-64", "noarch"),
        (None, "linux-64", "linux-64"),
        (None, "osx-arm64", "osx-arm64"),
    ],
    ids=["stored", "noarch-target", "linux-fallback", "osx-fallback"],
)
@pytest.mark.usefixtures("reject_package_access")
def test_metadata_only_wheel_subdir(
    wheel_metadata: dict[str, Any],
    subdir: str | None,
    platform: str | None,
    expected: str,
) -> None:
    if subdir is None:
        del wheel_metadata["subdir"]
    else:
        wheel_metadata["subdir"] = subdir

    (record,) = records_from_conda_urls(
        {WHEEL_URL: wheel_metadata}, metadata_only=True, platform=platform
    )

    assert record.subdir == expected


@pytest.mark.parametrize("subdir", ["", 7], ids=["empty", "number"])
@pytest.mark.usefixtures("reject_package_access")
def test_metadata_only_wheel_rejects_invalid_subdir(
    wheel_metadata: dict[str, Any], subdir: Any
) -> None:
    wheel_metadata["subdir"] = subdir

    with pytest.raises(CondaValueError, match="invalid subdir metadata"):
        records_from_conda_urls({WHEEL_URL: wheel_metadata}, metadata_only=True)


@pytest.mark.parametrize(
    "platform", [None, "custom-target"], ids=["missing", "unknown"]
)
@pytest.mark.usefixtures("reject_package_access")
def test_metadata_only_wheel_requires_known_target_without_subdir(
    wheel_metadata: dict[str, Any], platform: str | None
) -> None:
    del wheel_metadata["subdir"]

    with pytest.raises(CondaValueError, match="Cannot determine a conda subdir"):
        records_from_conda_urls(
            {WHEEL_URL: wheel_metadata}, metadata_only=True, platform=platform
        )


@pytest.mark.parametrize("wheel", [False, True], ids=["archive", "wheel"])
@pytest.mark.usefixtures("reject_package_access")
def test_metadata_only_rejects_target_mismatch(
    wheel_metadata: dict[str, Any], wheel: bool
) -> None:
    wheel_metadata["subdir"] = "linux-64"
    url, metadata = (WHEEL_URL, wheel_metadata) if wheel else (ARCHIVE_URL, {})

    with pytest.raises(CondaValueError, match="does not match target"):
        records_from_conda_urls(
            {url: metadata}, metadata_only=True, platform="osx-arm64"
        )


@pytest.mark.usefixtures("reject_package_access")
def test_metadata_only_rejects_invalid_archive_url() -> None:
    with pytest.raises(
        CondaValueError,
        match="Unable to reconstruct a package record from a lockfile URL",
    ):
        records_from_conda_urls(
            {"https://example.com/noarch/bad.conda": {}}, metadata_only=True
        )


def test_records_from_conda_urls_dry_run(monkeypatch, capsys):
    """
    Ensure that the metadata_by_url is shown correctly when dry_run is True.

    Regression fix for: https://github.com/conda-incubator/conda-lockfiles/issues/109
    """

    #: Used in ``test_records_from_conda_urls_dry_run`` test as expected output
    expected_dry_run_output = (
        "\nDry run would have fetched the following package records:\n\n"
        "  - example/noarch::package==0.1.0=h396c80c_0[md5=edd329d7d3a4ab45dcf905899a"
        "7a6115,sha256=7c2df5721c742c2a47b2c8f960e718c930031663ac1174da67c1ed5999f7938c]\n"
        "  - example/noarch::dependency==0.2.1=h536810c_0[md5=a9d86bc62f39b94c466171"
        "6624eb21b0,sha256=799cab4b6cde62f91f750149995d149bc9db525ec12595e8a1d91b9317"
        "f038b3]\n"
    )

    monkeypatch.setenv("CONDA_CHANNEL_ALIAS", "https://example.com")

    reset_context(())

    metadata_by_url = {
        "https://example.com/example/noarch/package-0.1.0-h396c80c_0.conda": {
            "conda": (
                "https://example.com/example/noarch/package-0.1.0-h396c80c_0.conda"
            ),
            "sha256": (
                "7c2df5721c742c2a47b2c8f960e718c930031663ac1174da67c1ed5999f7938c"
            ),
            "md5": "edd329d7d3a4ab45dcf905899a7a6115",
        },
        "https://example.com/example/noarch/dependency-0.2.1-h536810c_0.conda": {
            "conda": (
                "https://example.com/example/noarch/dependency-0.2.1-h536810c_0.conda"
            ),
            "sha256": (
                "799cab4b6cde62f91f750149995d149bc9db525ec12595e8a1d91b9317f038b3"
            ),
            "md5": "a9d86bc62f39b94c4661716624eb21b0",
        },
    }

    with pytest.raises(DryRunExit):
        records_from_conda_urls(metadata_by_url, dry_run=True)

    out, err = capsys.readouterr()

    # breakpoint()

    assert out == expected_dry_run_output


@pytest.mark.parametrize(
    "name",
    ["con.example", "COM¹.example", "a" * 250, "é" * 125],
    ids=["windows-device", "windows-superscript-device", "long-ascii", "long-utf8"],
)
@pytest.mark.usefixtures("reject_package_access")
def test_metadata_only_wheel_rejects_nonportable_record_filename(
    wheel_metadata: dict[str, Any], name: str
) -> None:
    wheel_metadata["name"] = name

    with pytest.raises(CondaValueError, match="unsafe identity metadata"):
        records_from_conda_urls({WHEEL_URL: wheel_metadata}, metadata_only=True)
