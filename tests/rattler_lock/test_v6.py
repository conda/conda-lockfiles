from __future__ import annotations

from contextlib import nullcontext
from typing import TYPE_CHECKING

import pytest
from conda.base.context import context, reset_context
from conda.common.serialize import yaml
from conda.core.package_cache_data import PackageCacheData, ProgressiveFetchExtract
from conda.exceptions import CondaValueError
from conda.models.environment import Environment, EnvironmentConfig
from conda.models.records import PackageRecord

from conda_lockfiles.conda_lock import v1 as conda_lock_v1
from conda_lockfiles.exceptions import (
    CondaLockfilesParserError,
    EnvironmentExportNotSupported,
)
from conda_lockfiles.load_yaml import load_yaml
from conda_lockfiles.rattler_lock.v6 import (
    FORMAT,
    PIXI_LOCK_FILE,
    RattlerLockV6Loader,
    RattlerLockV6Package,
    multiplatform_export,
)
from conda_lockfiles.records_from_conda_urls import records_from_conda_urls

from .. import (
    INVALID_LOCKFILES_DIR,
    PIXI_DIR,
    PIXI_METADATA_DIR,
    SINGLE_PACKAGE_ENV,
    SINGLE_PACKAGE_NO_URL_ENV,
    compare_rattler_lock_v6,
)

if TYPE_CHECKING:
    from pathlib import Path

    from conda.testing.fixtures import CondaCLIFixture, TmpEnvFixture
    from pytest_mock import MockerFixture


@pytest.mark.parametrize(
    "prefix,exception",
    [
        pytest.param(SINGLE_PACKAGE_ENV, None, id="single-package"),
        pytest.param(
            SINGLE_PACKAGE_NO_URL_ENV,
            EnvironmentExportNotSupported,
            id="single-package-no-url",
        ),
    ],
)
def test_export_to_rattler_lock_v6(
    mocker: MockerFixture,
    tmp_path: Path,
    conda_cli: CondaCLIFixture,
    prefix: Path,
    exception: Exception | None,
) -> None:
    # mock context.channels to only contain conda-forge
    mocker.patch(
        "conda.base.context.Context.channels",
        new_callable=mocker.PropertyMock,
        return_value=(channels := ("conda-forge",)),
    )
    assert context.channels == channels

    reference = prefix / PIXI_LOCK_FILE
    lockfile = tmp_path / PIXI_LOCK_FILE
    with pytest.raises(exception) if exception else nullcontext():
        out, err, rc = conda_cli("export", f"--prefix={prefix}", f"--file={lockfile}")
        assert not out
        assert not err
        assert rc == 0
        assert compare_rattler_lock_v6(lockfile, reference)

    # TODO: conda's context is not reset when EnvironmentExportNotSupported is raised?
    reset_context()


def test_can_handle(tmp_path: Path) -> None:
    loader = RattlerLockV6Loader(PIXI_DIR / PIXI_LOCK_FILE)
    assert loader.can_handle()
    assert loader.env

    # Invalid yaml file should raise a parse error
    with pytest.raises(CondaLockfilesParserError, match="Unable to parse the content"):
        RattlerLockV6Loader(PIXI_DIR / "pixi.toml").can_handle()

    # Non-existent file should raise ValueError
    with pytest.raises(ValueError, match="File not found"):
        RattlerLockV6Loader(tmp_path / PIXI_LOCK_FILE).can_handle()


def test_data() -> None:
    loader = RattlerLockV6Loader(PIXI_DIR / PIXI_LOCK_FILE)
    assert loader._data["version"] == 6
    assert len(loader._data["environments"]["default"]["packages"]["noarch"]) == 2


def test_noarch(
    mocker: MockerFixture,
    conda_cli: CondaCLIFixture,
    tmp_env: TmpEnvFixture,
    tmp_path: Path,
) -> None:
    """Test that noarch packages are listed once within lockfile."""
    platforms = ["linux-64", "osx-arm64"]  # more than one
    lockfile = tmp_path / PIXI_LOCK_FILE
    with tmp_env("--override-channels", "--channel=conda-forge", "boltons") as prefix:
        out, err, rc = conda_cli(
            "export",
            f"--prefix={prefix}",
            f"--file={lockfile}",
            "--override-platforms",
            *(f"--platform={platform}" for platform in platforms),
        )
        assert "Collecting package metadata" in out
        assert not err
        assert rc == 0

        data = load_yaml(lockfile)
        assert (
            sum(
                "conda-forge/noarch/boltons-" in package["conda"]
                for package in data["packages"]
            )
            == 1
        )


@pytest.mark.parametrize(
    "lockfile,should_raise",
    [
        pytest.param(
            PIXI_METADATA_DIR / PIXI_LOCK_FILE,
            False,
            id="valid-lockfile",
        ),
        pytest.param(
            INVALID_LOCKFILES_DIR / "pixi-lock-v6-missing-environments.lock",
            True,
            id="missing-environments",
        ),
        pytest.param(
            INVALID_LOCKFILES_DIR / "pixi-lock-v6-missing-packages.lock",
            True,
            id="missing-packages",
        ),
        pytest.param(
            INVALID_LOCKFILES_DIR / "pixi-lock-v6-invalid-environments-type.lock",
            True,
            id="invalid-environments-type",
        ),
    ],
)
def test_can_handle_validation(lockfile: Path, should_raise: bool) -> None:
    """Test that can_handle properly validates lockfile structure."""
    loader = RattlerLockV6Loader(lockfile)

    with pytest.raises(ValueError) if should_raise else nullcontext():
        result = loader.can_handle()
        if not should_raise:
            # If the validation should be successful, ensure that
            # can_handle returns True and the environment can be loaded.
            assert result
            loader.env


def test_can_handle_raises_validation_errors(tmp_path: Path) -> None:
    """Test that validation errors raise CondaValueError with descriptive messages."""
    # Create an invalid lockfile
    invalid_lockfile = tmp_path / PIXI_LOCK_FILE
    invalid_lockfile.write_text("version: 6\npackages: []")

    loader = RattlerLockV6Loader(invalid_lockfile)

    # Should raise CondaValueError with descriptive message
    with pytest.raises(CondaValueError, match="missing required field 'environments'"):
        loader.can_handle()


@pytest.mark.parametrize(
    "build_number", [pytest.param(0, id="zero"), 7, pytest.param(None, id="omitted")]
)
@pytest.mark.parametrize(
    "identity_overrides",
    [
        pytest.param({}, id="archive-identity"),
        pytest.param(
            {
                "name": "../../synthetic-escape",
                "version": "2.0",
                "build": "../synthetic-build",
                "subdir": "win-64",
            },
            id="untrusted-lockfile-identity",
        ),
    ],
)
def test_build_number_round_trip_overrides_cached_record(
    tmp_path: Path,
    monkeypatch,
    build_number: int | None,
    identity_overrides: dict[str, str],
) -> None:
    channel = "https://example.test/channel"
    record = PackageRecord(
        name="probe",
        version="1.0",
        build="h0_0",
        build_number=build_number or 0,
        subdir="linux-64",
        channel=channel,
        url=f"{channel}/linux-64/probe-1.0-h0_0.conda",
    )
    environment = Environment(
        platform="linux-64",
        config=EnvironmentConfig(channels=(channel,)),
        explicit_packages=[record],
    )
    path = tmp_path / PIXI_LOCK_FILE
    data = yaml.loads(multiplatform_export([environment]))
    assert data["packages"][0]["build_number"] == record.build_number
    if build_number is None:
        del data["packages"][0]["build_number"]
    data["packages"][0].update(identity_overrides)
    path.write_text(yaml.dumps(data))

    cached = PackageRecord.from_objects(record, build_number=99)
    monkeypatch.setattr(ProgressiveFetchExtract, "execute", lambda self: None)
    monkeypatch.setattr(PackageCacheData, "query_all", lambda *args: iter([cached]))
    loaded = RattlerLockV6Loader(path).env_for("linux-64").explicit_packages[0]
    assert loaded.build_number == (99 if build_number is None else build_number)
    for field in ("name", "version", "build", "subdir", "fn"):
        assert getattr(loaded, field) == getattr(cached, field)


@pytest.mark.parametrize("package_type", ["conda", "pypi"])
def test_package_without_build_number_keeps_field_absent(package_type: str) -> None:
    package = RattlerLockV6Package(**{package_type: "https://example.test/package"})
    assert package.build_number is None
    assert "build_number" not in package.model_dump(exclude_none=True)


@pytest.fixture(
    params=[
        (
            "example",
            "example-1.0-py3-none-any.whl",
            "py3_none_any_0",
            0,
            True,
            ("linux-64",),
        ),
        (
            "airflow",
            "apache_airflow-1.0-py3-none-any.whl",
            "py3_none_any_7",
            7,
            True,
            ("linux-64",),
        ),
        (
            "example",
            "example-1.0-cp313-cp313-manylinux_2_17_x86_64.whl",
            "cp313_cp313_manylinux_2_17_x86_64_7",
            7,
            False,
            ("linux-64",),
        ),
        (
            "example",
            "example-1.0-cp313-cp313-macosx_11_0_universal2.whl",
            "cp313_cp313_macosx_11_0_universal2_7",
            7,
            False,
            ("osx-64", "osx-arm64"),
        ),
    ],
    ids=["noarch", "mapped-name", "platform-wheel", "shared-universal2-url"],
)
def wheel_environments(request: pytest.FixtureRequest) -> list[Environment]:
    name, filename, build, build_number, noarch, platforms = request.param
    channel = "conda-pypi"
    return [
        Environment(
            platform=platform,
            config=EnvironmentConfig(channels=(channel,)),
            explicit_packages=[
                PackageRecord(
                    name=name,
                    version="1.0",
                    build=build,
                    build_number=build_number,
                    subdir="noarch" if noarch else platform,
                    channel=channel,
                    fn=filename,
                    url=f"https://files.pythonhosted.org/packages/ab/cd/{filename}",
                    sha256="a" * 64,
                    depends=["python >=3.13"],
                )
            ],
        )
        for platform in platforms
    ]


@pytest.mark.parametrize("target_format", [FORMAT, conda_lock_v1.FORMAT])
def test_wheel_identity_survives_export_and_transcode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    wheel_environments: list[Environment],
    target_format: str,
) -> None:
    def reject_package_access(*args, **kwargs):
        pytest.fail("Metadata conversion accessed the package cache")

    monkeypatch.setattr(ProgressiveFetchExtract, "execute", reject_package_access)
    monkeypatch.setattr(PackageCacheData, "query_all", reject_package_access)
    data = yaml.loads(multiplatform_export(wheel_environments))
    (metadata,) = data["packages"]
    first = wheel_environments[0].explicit_packages[0]
    assert metadata["name"] == first.name
    assert metadata["version"] == first.version
    assert metadata["build"] == first.build
    assert metadata["build_number"] == first.build_number
    assert metadata.get("subdir") == ("noarch" if first.subdir == "noarch" else None)

    for environment in wheel_environments:
        (original,) = environment.explicit_packages
        (restored,) = records_from_conda_urls(
            {original.url: {**metadata, "channel": original.channel}},
            metadata_only=True,
            platform=environment.platform,
        )
        for field in (
            "name",
            "version",
            "build",
            "build_number",
            "subdir",
            "fn",
            "url",
            "sha256",
            "depends",
            "channel",
        ):
            assert getattr(restored, field) == getattr(original, field)

    path = tmp_path / PIXI_LOCK_FILE
    path.write_text(yaml.dumps(data))
    loader = RattlerLockV6Loader(path)
    result = yaml.loads(
        loader.transcode(
            tuple(environment.platform for environment in wheel_environments),
            format_name=target_format,
        )
    )
    if target_format == FORMAT:
        assert result == data
    else:
        assert len(result["package"]) == len(wheel_environments)
        assert {package["name"] for package in result["package"]} == {first.name}
        assert {package["version"] for package in result["package"]} == {first.version}
        assert {package["url"] for package in result["package"]} == {first.url}
    assert yaml.loads(path.read_text()) == data
