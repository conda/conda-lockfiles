from __future__ import annotations

import json
from typing import TYPE_CHECKING
from zipfile import ZipFile

import pytest
from conda.base.context import context
from conda.common.serialize import yaml
from conda.core.package_cache_data import PackageCacheData, ProgressiveFetchExtract
from conda.exceptions import CondaValueError
from conda.plugins.types import EnvironmentFormat
from pydantic import ValidationError

if TYPE_CHECKING:
    from conda.plugins.manager import CondaPluginManager
    from pytest_mock import MockerFixture

from conda_lockfiles.conda_lock import v1 as conda_lock_v1
from conda_lockfiles.rattler_lock import v6 as rattler_lock_v6

from . import CONDA_LOCK_METADATA_DIR, PIXI_METADATA_DIR

CONDA_LOCK_METADATA_BUILDS = {
    "linux-64": "hee588c1_0",
    "osx-64": "hdb6dae5_0",
    "osx-arm64": "h3f77e49_0",
    "win-64": "h67fdade_0",
}

CONDA_LOCK_METADATA_SHA256 = {
    "linux-64": "b3dcd409c96121c011387bdf7f4b5758d876feeb9d8e3cfc32285b286931d0a7",
    "osx-64": "e88ea982455060b96fdab3d360b947389248bf2139e3b17576e4c72e139526fc",
    "osx-arm64": "80bbe9c53d4bf2e842eccdd089653d0659972deba7057cda3ebaebaf43198f79",
    "win-64": "92546e3ea213ee7b11385b22ea4e7c69bbde1c25586288765b37bc5e96b20dd9",
}

CONDA_LOCK_METADATA_MD5 = {
    "linux-64": "71888e92098d0f8c41b09a671ad289bc",
    "osx-64": "caf16742f7e16475603cd9981ef36195",
    "osx-arm64": "cda0ec640bc4698d0813a8fb459aee58",
    "win-64": "92b11b0b2120d563caa1629928122cee",
}

PYTHONHOSTED_WHEEL_URL = (
    "https://files.pythonhosted.org/packages/ab/cd/langfuse-4.6.1-py3-none-any.whl"
)
PYTHONHOSTED_WHEEL_MD5 = "0123456789abcdef0123456789abcdef"
PYTHONHOSTED_WHEEL_SHA256 = (
    "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
)
LOCAL_WHEEL_CHANNEL = "file:///tmp/local-pypi"
LOCAL_WHEEL_URL = f"{LOCAL_WHEEL_CHANNEL}/noarch/profiletools-0.2.0-py3-none-any.whl"


@pytest.mark.parametrize(
    "format_name,expected_description",
    [
        (
            conda_lock_v1.FORMAT,
            "Multi-platform lockfile format with exact package versions",
        ),
        (
            rattler_lock_v6.FORMAT,
            "Rattler-based lockfile format from pixi",
        ),
    ],
)
def test_specifier_plugin_metadata(
    plugin_manager: CondaPluginManager,
    format_name: str,
    expected_description: str,
) -> None:
    specifiers = plugin_manager.get_environment_specifiers()
    specifier = specifiers.get(format_name)
    assert specifier is not None
    assert specifier.description == expected_description
    assert specifier.environment_format == EnvironmentFormat.lockfile


@pytest.mark.parametrize(
    "format_name,expected_description",
    [
        (
            conda_lock_v1.FORMAT,
            "Multi-platform lockfile format with exact package versions",
        ),
        (
            rattler_lock_v6.FORMAT,
            "Rattler-based lockfile format from pixi",
        ),
    ],
)
def test_exporter_plugin_metadata(
    plugin_manager: CondaPluginManager,
    format_name: str,
    expected_description: str,
) -> None:
    exporter = plugin_manager.get_environment_exporter_by_format(format_name)
    assert exporter is not None
    assert exporter.description == expected_description
    assert exporter.environment_format == EnvironmentFormat.lockfile


@pytest.mark.parametrize(
    "alias,canonical_format",
    [
        ("conda-lock", conda_lock_v1.FORMAT),
        ("pixi-lock-v6", rattler_lock_v6.FORMAT),
        ("pixi", rattler_lock_v6.FORMAT),
    ],
)
def test_specifier_alias_resolves(
    plugin_manager: CondaPluginManager,
    alias: str,
    canonical_format: str,
) -> None:
    """Aliases resolve to the same plugin as the canonical format name."""
    specifiers = plugin_manager.get_environment_specifiers()
    assert alias in specifiers
    assert specifiers[alias].name == canonical_format


@pytest.mark.parametrize(
    "alias,canonical_format",
    [
        ("conda-lock", conda_lock_v1.FORMAT),
        ("pixi-lock-v6", rattler_lock_v6.FORMAT),
        ("pixi", rattler_lock_v6.FORMAT),
    ],
)
def test_exporter_alias_resolves(
    plugin_manager: CondaPluginManager,
    alias: str,
    canonical_format: str,
) -> None:
    """`conda export --format <alias>` resolves to the canonical exporter."""
    exporter = plugin_manager.get_environment_exporter_by_format(alias)
    assert exporter is not None
    assert exporter.name == canonical_format


def test_create_environment_from_conda_lock_v1(
    plugin_manager: CondaPluginManager,
) -> None:
    path = CONDA_LOCK_METADATA_DIR / conda_lock_v1.CONDA_LOCK_FILE
    loader = plugin_manager.get_environment_specifier(
        path,
        conda_lock_v1.FORMAT,
    )
    assert loader.name == conda_lock_v1.FORMAT
    assert loader.environment_spec == conda_lock_v1.CondaLockV1Loader

    spec = loader.environment_spec(path)
    assert spec.can_handle()
    assert spec.env
    assert spec.env.prefix == context.target_prefix
    assert spec.env.platform == context.subdir
    assert not spec.env.requested_packages
    assert not spec.env.external_packages

    explicit_packages = spec.env.explicit_packages
    # each platform may have a different number of packages
    assert explicit_packages

    pkg = next(pkg for pkg in explicit_packages if pkg.name == "libsqlite")
    assert pkg.name == "libsqlite"
    assert pkg.version == "3.50.0"
    assert pkg.build == CONDA_LOCK_METADATA_BUILDS[context.subdir]
    assert pkg.sha256 == CONDA_LOCK_METADATA_SHA256[context.subdir]
    assert pkg.md5 == CONDA_LOCK_METADATA_MD5[context.subdir]
    assert pkg.depends == ("ONLY_IN_LOCKFILE 0",)


def test_create_environment_from_rattler_lock_v6(
    plugin_manager: CondaPluginManager,
) -> None:
    path = PIXI_METADATA_DIR / rattler_lock_v6.PIXI_LOCK_FILE
    loader = plugin_manager.get_environment_specifier(
        path,
        rattler_lock_v6.FORMAT,
    )
    assert loader.name == rattler_lock_v6.FORMAT
    assert loader.environment_spec == rattler_lock_v6.RattlerLockV6Loader

    spec = loader.environment_spec(path)
    assert spec.can_handle()
    assert spec.env
    assert spec.env.prefix == context.target_prefix
    assert spec.env.platform == context.subdir
    assert not spec.env.requested_packages
    assert not spec.env.external_packages

    explicit_packages = spec.env.explicit_packages
    assert len(explicit_packages) == 1

    pkg = explicit_packages[0]
    assert pkg.name == "tzdata"
    assert pkg.version == "2025b"
    assert pkg.build == "h78e105d_0"
    assert pkg.build_number == 0
    assert (
        pkg.sha256 == "5aaa366385d716557e365f0a4e9c3fca43ba196872abbbe3d56bb610d131e192"
    )
    assert pkg.md5 == "4222072737ccff51314b5ece9c7d6f5a"
    assert pkg.license == "ONLY_IN_LOCKFILE"
    assert pkg.size == 122968
    assert pkg.timestamp == 1742727099.393


EXPECTED_PLATFORMS = ("linux-64", "osx-64", "osx-arm64", "win-64")


@pytest.fixture(
    params=[
        pytest.param(
            (
                conda_lock_v1.CondaLockV1Loader,
                CONDA_LOCK_METADATA_DIR / conda_lock_v1.CONDA_LOCK_FILE,
            ),
            id="conda-lock-v1",
        ),
        pytest.param(
            (
                rattler_lock_v6.RattlerLockV6Loader,
                PIXI_METADATA_DIR / rattler_lock_v6.PIXI_LOCK_FILE,
            ),
            id="rattler-lock-v6",
        ),
    ],
)
def loader(request):
    cls, path = request.param
    spec = cls(path)
    spec.can_handle()
    return spec


def test_available_platforms(loader) -> None:
    assert loader.available_platforms == EXPECTED_PLATFORMS


@pytest.mark.parametrize("platform", EXPECTED_PLATFORMS)
def test_env_for(loader, platform) -> None:
    env = loader.env_for(platform)
    assert env.platform == platform
    assert env.explicit_packages


@pytest.mark.parametrize(
    "target_format,expected_key",
    [
        pytest.param(conda_lock_v1.FORMAT, "package:", id="conda-lock-v1"),
        pytest.param(conda_lock_v1.ALIASES[0], "package:", id="conda-lock-alias"),
        pytest.param(rattler_lock_v6.FORMAT, "environments:", id="rattler-lock-v6"),
        pytest.param(rattler_lock_v6.ALIASES[0], "environments:", id="pixi-alias"),
    ],
)
def test_transcode_does_not_fetch(
    loader,
    mocker: MockerFixture,
    target_format: str,
    expected_key: str,
) -> None:
    execute = mocker.patch(
        "conda.core.package_cache_data.ProgressiveFetchExtract.execute",
        side_effect=AssertionError("package fetch attempted"),
    )
    query_all = mocker.patch(
        "conda.core.package_cache_data.PackageCacheData.query_all",
        side_effect=AssertionError("package cache read attempted"),
    )
    content = loader.transcode((context.subdir,), format_name=target_format)

    execute.assert_not_called()
    query_all.assert_not_called()
    assert expected_key in content


@pytest.mark.parametrize(
    "build_number", [pytest.param(0, id="zero"), 7, pytest.param(None, id="omitted")]
)
def test_rattler_lock_v6_transcode_preserves_build_number(
    tmp_path, monkeypatch, build_number
) -> None:
    url = "https://example.test/channel/linux-64/probe-1.0-h0_0.conda"
    package = {"conda": url}
    if build_number is not None:
        package["build_number"] = build_number
    data = {
        "version": 6,
        "environments": {
            "default": {
                "channels": [],
                "packages": {"linux-64": [{"conda": url}]},
            }
        },
        "packages": [package],
    }
    path = tmp_path / "pixi.lock"
    path.write_text(yaml.dumps(data))

    def reject_package_access(*args, **kwargs):
        raise AssertionError("Transcoding must not fetch packages or read the cache")

    monkeypatch.setattr(ProgressiveFetchExtract, "execute", reject_package_access)
    monkeypatch.setattr(PackageCacheData, "query_all", reject_package_access)
    loader = rattler_lock_v6.RattlerLockV6Loader(path)
    content = loader.transcode(("linux-64",), format_name=rattler_lock_v6.FORMAT)

    result = yaml.loads(content)
    assert result["packages"][0]["conda"] == url
    assert result["packages"][0]["build_number"] == (
        0 if build_number is None else build_number
    )
    assert yaml.loads(path.read_text()) == data


def test_env_for_unknown_platform_raises(loader) -> None:
    with pytest.raises(ValueError, match="not in lockfile"):
        loader.env_for("not-a-real-platform")


@pytest.mark.parametrize(
    "platforms,error",
    [
        pytest.param((), "At least one platform", id="empty"),
        pytest.param(("not-a-real-platform",), "not in lockfile", id="unknown"),
    ],
)
def test_transcode_rejects_invalid_platforms(loader, platforms, error) -> None:
    with pytest.raises(CondaValueError, match=error):
        loader.transcode(platforms, format_name=conda_lock_v1.FORMAT)


def test_transcode_rejects_unsupported_format(loader) -> None:
    with pytest.raises(CondaValueError, match="Unsupported lockfile transcode format"):
        loader.transcode((context.subdir,), format_name="other-lockfile")


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"manager": "pip"}, id="pip"),
        pytest.param({"category": "dev"}, id="non-main"),
        pytest.param({"optional": True}, id="optional"),
    ],
)
def test_conda_lock_v1_transcode_rejects_unrepresented_packages(overrides) -> None:
    package = {
        "name": "example",
        "version": "1.0",
        "manager": "conda",
        "platform": "linux-64",
        "url": "https://example.com/linux-64/example-1.0-0.conda",
        **overrides,
    }
    lockfile = conda_lock_v1.CondaLockV1(
        metadata=conda_lock_v1.CondaLockV1Metadata(
            channels=[],
            platforms=["linux-64"],
        ),
        package=[conda_lock_v1.CondaLockV1Package(**package)],
    )
    loader = conda_lock_v1.CondaLockV1Loader("unused")
    loader._model = lockfile

    with pytest.raises(CondaValueError, match="without losing lockfile data"):
        loader.transcode(("linux-64",), format_name=rattler_lock_v6.FORMAT)


def test_rattler_lock_v6_transcode_rejects_multiple_environments() -> None:
    url = "https://example.com/linux-64/example-1.0-0.conda"
    environment = rattler_lock_v6.RattlerLockV6Environment(
        channels=[],
        packages={
            "linux-64": [rattler_lock_v6.RattlerLockV6PackageReference(conda=url)]
        },
    )
    lockfile = rattler_lock_v6.RattlerLockV6(
        environments={"default": environment, "dev": environment},
        packages=[rattler_lock_v6.RattlerLockV6Package(conda=url)],
    )
    loader = rattler_lock_v6.RattlerLockV6Loader("unused")
    loader._model = lockfile

    with pytest.raises(CondaValueError, match="multiple environments"):
        loader.transcode(("linux-64",), format_name=conda_lock_v1.FORMAT)


def test_rattler_lock_v6_transcode_rejects_pypi_packages() -> None:
    url = "https://files.pythonhosted.org/packages/example-1.0-py3-none-any.whl"
    lockfile = rattler_lock_v6.RattlerLockV6(
        environments={
            "default": rattler_lock_v6.RattlerLockV6Environment(
                channels=[],
                packages={
                    "linux-64": [
                        rattler_lock_v6.RattlerLockV6PackageReference(pypi=url)
                    ]
                },
            )
        },
        packages=[rattler_lock_v6.RattlerLockV6Package(pypi=url)],
    )
    loader = rattler_lock_v6.RattlerLockV6Loader("unused")
    loader._model = lockfile

    with pytest.raises(CondaValueError, match="PyPI packages"):
        loader.transcode(("linux-64",), format_name=conda_lock_v1.FORMAT)


@pytest.mark.parametrize(
    ("reference_type", "package_type"),
    [
        pytest.param("conda", None, id="missing-conda"),
        pytest.param("pypi", None, id="missing-pypi"),
        pytest.param("conda", "pypi", id="manager-mismatch"),
    ],
)
def test_rattler_lock_v6_rejects_invalid_package_reference(
    reference_type,
    package_type,
) -> None:
    url = "https://example.com/linux-64/example-1.0-0.conda"
    packages = (
        []
        if package_type is None
        else [rattler_lock_v6.RattlerLockV6Package(**{package_type: url})]
    )
    with pytest.raises(ValidationError, match="missing from the packages list"):
        rattler_lock_v6.RattlerLockV6(
            environments={
                "default": rattler_lock_v6.RattlerLockV6Environment(
                    channels=[],
                    packages={
                        "linux-64": [
                            rattler_lock_v6.RattlerLockV6PackageReference(
                                **{reference_type: url}
                            )
                        ]
                    },
                )
            },
            packages=packages,
        )


def test_rattler_lock_v6_uses_metadata_with_matching_manager() -> None:
    url = "https://example.com/linux-64/example-1.0-0.conda"
    lockfile = rattler_lock_v6.RattlerLockV6(
        environments={
            "default": rattler_lock_v6.RattlerLockV6Environment(
                channels=[],
                packages={
                    "linux-64": [
                        rattler_lock_v6.RattlerLockV6PackageReference(conda=url)
                    ]
                },
            )
        },
        packages=[
            rattler_lock_v6.RattlerLockV6Package(
                conda=url,
                depends=["conda-dependency"],
            ),
            rattler_lock_v6.RattlerLockV6Package(
                pypi=url,
                depends=["pypi-dependency"],
            ),
        ],
    )
    loader = rattler_lock_v6.RattlerLockV6Loader("unused")
    loader._model = lockfile

    content = loader.transcode(("linux-64",), format_name=rattler_lock_v6.FORMAT)

    assert "conda-dependency" in content
    assert "pypi-dependency" not in content


@pytest.mark.parametrize(
    "values",
    [
        pytest.param({}, id="neither"),
        pytest.param({"conda": "conda-url", "pypi": "pypi-url"}, id="both"),
    ],
)
def test_rattler_package_reference_requires_one_manager(values) -> None:
    with pytest.raises(ValidationError, match="Exactly one"):
        rattler_lock_v6.RattlerLockV6PackageReference(**values)


@pytest.mark.parametrize(
    "target_format",
    [
        pytest.param(conda_lock_v1.FORMAT, id="conda-lock-v1"),
        pytest.param(conda_lock_v1.ALIASES[0], id="conda-lock-alias"),
        pytest.param(rattler_lock_v6.FORMAT, id="rattler-lock-v6"),
    ],
)
@pytest.mark.parametrize(
    "url", [PYTHONHOSTED_WHEEL_URL, LOCAL_WHEEL_URL], ids=["pythonhosted", "local"]
)
@pytest.mark.parametrize(
    "metadata,error",
    [
        ({}, "identity metadata"),
        (
            {"name": "mapped-name", "version": "1.0", "build": "solved_build_7"},
            "build_number metadata",
        ),
    ],
    ids=["missing-identity", "missing-build-number"],
)
def test_rattler_lock_v6_rejects_unrecoverable_wheel_identity(
    target_format, url, metadata, error
) -> None:
    lockfile = rattler_lock_v6.RattlerLockV6(
        environments={
            "default": rattler_lock_v6.RattlerLockV6Environment(
                channels=[rattler_lock_v6.RattlerLockV6Channel(url="conda-pypi")],
                packages={
                    "osx-arm64": [
                        rattler_lock_v6.RattlerLockV6PackageReference(conda=url)
                    ]
                },
            )
        },
        packages=[rattler_lock_v6.RattlerLockV6Package(conda=url, **metadata)],
    )
    loader = rattler_lock_v6.RattlerLockV6Loader("unused")
    loader._model = lockfile
    with pytest.raises(CondaValueError, match=error):
        loader.transcode(("osx-arm64",), format_name=target_format)


@pytest.mark.parametrize(
    "target_format", [conda_lock_v1.FORMAT, rattler_lock_v6.FORMAT]
)
@pytest.mark.parametrize(
    "url", [PYTHONHOSTED_WHEEL_URL, LOCAL_WHEEL_URL], ids=["pythonhosted", "local"]
)
def test_conda_lock_v1_rejects_unrecoverable_wheel_build(target_format, url) -> None:
    lockfile = conda_lock_v1.CondaLockV1(
        metadata=conda_lock_v1.CondaLockV1Metadata(
            channels=[conda_lock_v1.CondaLockV1Channel(url="conda-pypi")],
            platforms=["osx-arm64"],
        ),
        package=[
            conda_lock_v1.CondaLockV1Package(
                name="mapped-name",
                version="1.0",
                manager="conda",
                platform="osx-arm64",
                url=url,
            )
        ],
    )
    loader = conda_lock_v1.CondaLockV1Loader("unused")
    loader._model = lockfile
    with pytest.raises(CondaValueError, match="identity metadata"):
        loader.transcode(("osx-arm64",), format_name=target_format)


@pytest.mark.parametrize(
    "module,lockfile,load_env,expected_overrides",
    [
        pytest.param(
            conda_lock_v1,
            conda_lock_v1.CondaLockV1(
                metadata=conda_lock_v1.CondaLockV1Metadata(
                    channels=[
                        conda_lock_v1.CondaLockV1Channel(url="main"),
                        conda_lock_v1.CondaLockV1Channel(url="conda-pypi"),
                    ],
                    platforms=["osx-arm64"],
                ),
                package=[
                    conda_lock_v1.CondaLockV1Package(
                        name="langfuse",
                        version="4.6.1",
                        manager="conda",
                        platform="osx-arm64",
                        dependencies={"protobuf": ">=6"},
                        url=PYTHONHOSTED_WHEEL_URL,
                        hash=conda_lock_v1.CondaLockV1Hash(
                            md5=PYTHONHOSTED_WHEEL_MD5,
                            sha256=PYTHONHOSTED_WHEEL_SHA256,
                        ),
                    )
                ],
            ),
            conda_lock_v1.conda_lock_v1_to_conda_env,
            {
                "channel": "conda-pypi",
                "depends": ["protobuf >=6"],
                "md5": PYTHONHOSTED_WHEEL_MD5,
                "name": "langfuse",
                "sha256": PYTHONHOSTED_WHEEL_SHA256,
                "version": "4.6.1",
            },
            id="conda-lock-v1",
        ),
        pytest.param(
            rattler_lock_v6,
            rattler_lock_v6.RattlerLockV6(
                environments={
                    "default": rattler_lock_v6.RattlerLockV6Environment(
                        channels=[
                            rattler_lock_v6.RattlerLockV6Channel(url="main"),
                            rattler_lock_v6.RattlerLockV6Channel(url="conda-pypi"),
                        ],
                        packages={
                            "osx-arm64": [
                                rattler_lock_v6.RattlerLockV6PackageReference(
                                    conda=PYTHONHOSTED_WHEEL_URL,
                                )
                            ]
                        },
                    )
                },
                packages=[
                    rattler_lock_v6.RattlerLockV6Package(
                        conda=PYTHONHOSTED_WHEEL_URL,
                        md5=PYTHONHOSTED_WHEEL_MD5,
                        sha256=PYTHONHOSTED_WHEEL_SHA256,
                        depends=["python >=3.14"],
                        license="MIT",
                    )
                ],
            ),
            rattler_lock_v6.rattler_lock_v6_to_conda_env,
            {
                "channel": "conda-pypi",
                "depends": ["python >=3.14"],
                "license": "MIT",
                "md5": PYTHONHOSTED_WHEEL_MD5,
                "sha256": PYTHONHOSTED_WHEEL_SHA256,
            },
            id="rattler-lock-v6",
        ),
    ],
)
def test_conda_pypi_record_overrides(
    module,
    lockfile,
    load_env,
    expected_overrides,
    mocker: MockerFixture,
) -> None:
    """Loaders preserve conda-pypi metadata for explicit package records."""
    captured_metadata = {}

    def capture_records(metadata_by_url, **kwargs):
        captured_metadata.update(metadata_by_url)
        return ()

    mocker.patch.object(
        module,
        "records_from_conda_urls",
        side_effect=capture_records,
    )

    load_env(lockfile, platform="osx-arm64")

    assert captured_metadata[PYTHONHOSTED_WHEEL_URL] == expected_overrides


@pytest.mark.parametrize(
    "module,lockfile,load_env",
    [
        pytest.param(
            conda_lock_v1,
            conda_lock_v1.CondaLockV1(
                metadata=conda_lock_v1.CondaLockV1Metadata(
                    channels=[
                        conda_lock_v1.CondaLockV1Channel(url=LOCAL_WHEEL_CHANNEL),
                    ],
                    platforms=["osx-arm64"],
                ),
                package=[
                    conda_lock_v1.CondaLockV1Package(
                        name="profiletools",
                        version="0.2.0",
                        manager="conda",
                        platform="osx-arm64",
                        url=LOCAL_WHEEL_URL,
                    )
                ],
            ),
            conda_lock_v1.conda_lock_v1_to_conda_env,
            id="conda-lock-v1",
        ),
        pytest.param(
            rattler_lock_v6,
            rattler_lock_v6.RattlerLockV6(
                environments={
                    "default": rattler_lock_v6.RattlerLockV6Environment(
                        channels=[
                            rattler_lock_v6.RattlerLockV6Channel(
                                url=LOCAL_WHEEL_CHANNEL
                            ),
                        ],
                        packages={
                            "osx-arm64": [
                                rattler_lock_v6.RattlerLockV6PackageReference(
                                    conda=LOCAL_WHEEL_URL,
                                )
                            ]
                        },
                    )
                },
                packages=[rattler_lock_v6.RattlerLockV6Package(conda=LOCAL_WHEEL_URL)],
            ),
            rattler_lock_v6.rattler_lock_v6_to_conda_env,
            id="rattler-lock-v6",
        ),
    ],
)
def test_local_wheel_channel_overrides(
    module, lockfile, load_env, mocker: MockerFixture
) -> None:
    captured_metadata = {}

    def capture_records(metadata_by_url, **kwargs):
        captured_metadata.update(metadata_by_url)
        return ()

    mocker.patch.object(module, "records_from_conda_urls", side_effect=capture_records)
    load_env(lockfile, platform="osx-arm64")
    assert captured_metadata[LOCAL_WHEEL_URL]["channel"] == LOCAL_WHEEL_CHANNEL


@pytest.mark.parametrize("layout", ["noarch", "profiletools"])
@pytest.mark.parametrize("populated_cache", [True, False], ids=["populated", "empty"])
@pytest.mark.parametrize(
    "loader_index",
    [pytest.param(0, id="conda-lock-v1"), pytest.param(1, id="rattler-v6")],
)
def test_local_wheel_records_from_cache(
    tmp_path, tmp_pkgs_dir, layout, populated_cache, loader_index
) -> None:
    """Both loaders preserve wheel records with populated and empty caches."""
    if not populated_cache:
        pytest.importorskip("conda_pypi")
    channel_dir = tmp_path / "local-pypi"
    wheel = channel_dir / layout / "profiletools-0.2.0-py3-none-any.whl"
    wheel.parent.mkdir(parents=True)
    # Build a wheel.
    with ZipFile(wheel, "w") as archive:
        archive.writestr("profiletools/__init__.py", "")
        archive.writestr(
            "profiletools-0.2.0.dist-info/METADATA",
            "Metadata-Version: 2.1\nName: profiletools\nVersion: 0.2.0\n",
        )
        archive.writestr(
            "profiletools-0.2.0.dist-info/WHEEL",
            "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        )
        archive.writestr("profiletools-0.2.0.dist-info/RECORD", "")
    channel, url = channel_dir.as_uri(), wheel.as_uri()

    if populated_cache:
        (tmp_pkgs_dir / wheel.name).write_bytes(wheel.read_bytes())
        extracted = tmp_pkgs_dir / "profiletools-0.2.0-py3-none-any"
        with ZipFile(wheel) as archive:
            archive.extractall(extracted)
        info = extracted / "info"
        info.mkdir()
        (info / "index.json").write_text(
            json.dumps(
                {
                    "name": "profiletools",
                    "version": "0.2.0",
                    "build": "py3_none_any_0",
                    "build_number": 0,
                    "subdir": "noarch",
                    "fn": wheel.name,
                    "url": url,
                    "depends": [],
                }
            )
        )

    loaders = [
        (
            conda_lock_v1.CondaLockV1(
                metadata=conda_lock_v1.CondaLockV1Metadata(
                    channels=[conda_lock_v1.CondaLockV1Channel(url=channel)],
                    platforms=["osx-arm64"],
                ),
                package=[
                    conda_lock_v1.CondaLockV1Package(
                        name="profiletools",
                        version="0.2.0",
                        manager="conda",
                        platform="osx-arm64",
                        url=url,
                    )
                ],
            ),
            conda_lock_v1.conda_lock_v1_to_conda_env,
        ),
        (
            rattler_lock_v6.RattlerLockV6(
                environments={
                    "default": rattler_lock_v6.RattlerLockV6Environment(
                        channels=[rattler_lock_v6.RattlerLockV6Channel(url=channel)],
                        packages={
                            "osx-arm64": [
                                rattler_lock_v6.RattlerLockV6PackageReference(conda=url)
                            ]
                        },
                    )
                },
                packages=[rattler_lock_v6.RattlerLockV6Package(conda=url)],
            ),
            rattler_lock_v6.rattler_lock_v6_to_conda_env,
        ),
    ]
    lockfile, load_env = loaders[loader_index]
    (record,) = load_env(lockfile, platform="osx-arm64").explicit_packages
    (cache_record,) = PackageCacheData(tmp_pkgs_dir).values()
    assert (record.name, record.version, record.build, record.channel) == (
        "profiletools",
        "0.2.0",
        cache_record.build,
        channel,
    )
