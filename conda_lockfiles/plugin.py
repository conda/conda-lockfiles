from __future__ import annotations

from typing import TYPE_CHECKING

from conda.plugins import hookimpl
from conda.plugins.types import EnvironmentFormat

from .aliases import (
    CondaLockfilesEnvironmentExporter,
    CondaLockfilesEnvironmentSpecifier,
)

if TYPE_CHECKING:
    from collections.abc import Iterable


@hookimpl
def conda_environment_specifiers() -> Iterable[CondaLockfilesEnvironmentSpecifier]:
    from .conda_lock import v1 as conda_lock_v1
    from .rattler_lock import v6 as rattler_lock_v6
    from .rattler_lock import v7 as rattler_lock_v7

    yield CondaLockfilesEnvironmentSpecifier(
        name=conda_lock_v1.FORMAT,
        aliases=conda_lock_v1.ALIASES,
        default_filenames=conda_lock_v1.DEFAULT_FILENAMES,
        environment_spec=conda_lock_v1.CondaLockV1Loader,
        description="Multi-platform lockfile format with exact package versions",
        environment_format=EnvironmentFormat.lockfile,
    )
    # conda refuses a filename that two specifiers share, so v6 and v7 leave out
    # default_filenames and conda checks the contents instead.
    yield CondaLockfilesEnvironmentSpecifier(
        name=rattler_lock_v6.FORMAT,
        aliases=rattler_lock_v6.ALIASES,
        environment_spec=rattler_lock_v6.RattlerLockV6Loader,
        description="Rattler-based lockfile format from pixi",
        environment_format=EnvironmentFormat.lockfile,
    )
    yield CondaLockfilesEnvironmentSpecifier(
        name=rattler_lock_v7.FORMAT,
        aliases=rattler_lock_v7.ALIASES,
        environment_spec=rattler_lock_v7.RattlerLockV7Loader,
        description="Rattler-based lockfile format from pixi (v7)",
        environment_format=EnvironmentFormat.lockfile,
    )


@hookimpl
def conda_environment_exporters() -> Iterable[CondaLockfilesEnvironmentExporter]:
    from .conda_lock import v1 as conda_lock_v1
    from .rattler_lock import v6 as rattler_lock_v6
    from .rattler_lock import v7 as rattler_lock_v7

    yield CondaLockfilesEnvironmentExporter(
        name=conda_lock_v1.FORMAT,
        aliases=conda_lock_v1.ALIASES,
        default_filenames=conda_lock_v1.DEFAULT_FILENAMES,
        multiplatform_export=conda_lock_v1.multiplatform_export,
        description="Multi-platform lockfile format with exact package versions",
        environment_format=EnvironmentFormat.lockfile,
    )
    yield CondaLockfilesEnvironmentExporter(
        name=rattler_lock_v6.FORMAT,
        aliases=rattler_lock_v6.ALIASES,
        default_filenames=rattler_lock_v6.DEFAULT_FILENAMES,
        multiplatform_export=rattler_lock_v6.multiplatform_export,
        description="Rattler-based lockfile format from pixi",
        environment_format=EnvironmentFormat.lockfile,
    )
    yield CondaLockfilesEnvironmentExporter(
        name=rattler_lock_v7.FORMAT,
        aliases=rattler_lock_v7.ALIASES,
        default_filenames=rattler_lock_v7.DEFAULT_FILENAMES,
        multiplatform_export=rattler_lock_v7.multiplatform_export,
        description="Rattler-based lockfile format from pixi (v7)",
        environment_format=EnvironmentFormat.lockfile,
    )
