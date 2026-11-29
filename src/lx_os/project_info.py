"""Static project metadata for LX OS.

The version is read from the repository's ``VERSION`` file (the single source
of truth). When the package is installed without that file, the version is
read from installed distribution metadata instead.

This module never modifies the host, spawns processes, accesses the network,
or imports GUI/system-specific libraries.
"""

import re
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

PROJECT_NAME = "LX OS"
PROJECT_STAGE = "DEVELOPMENT"
VALID_STAGES = frozenset({"DEVELOPMENT", "ALPHA", "BETA", "RC", "STABLE", "MAINTENANCE"})

DEBIAN_RELEASE = "13"
DEBIAN_CODENAME = "trixie"
DEBIAN_BASELINE = f"Debian Stable {DEBIAN_RELEASE} ({DEBIAN_CODENAME})"
TARGET_ARCHITECTURE = "amd64"
DESKTOP_ENVIRONMENT = "XFCE"
PYTHON_MIN_VERSION = "3.12"

# Accepts both the canonical file form (0.1.0-dev) and PEP 440 normalized
# forms produced by build metadata (0.1.0.dev0).
_VERSION_PATTERN = re.compile(
    r"^\d+\.\d+\.\d+(?:[-.]?(?:a|b|rc|dev|post)\d*)?(?:[-.][0-9A-Za-z]+)*$"
)


class ProjectInfoError(RuntimeError):
    """Raised when project metadata cannot be resolved or is invalid."""


@dataclass(frozen=True, slots=True)
class ProjectInfo:
    """Immutable snapshot of the project's declared engineering baseline."""

    name: str
    version: str
    stage: str
    debian_baseline: str
    debian_release: str
    debian_codename: str
    architecture: str
    desktop_environment: str
    python_min_version: str


def is_valid_version(value: str) -> bool:
    """Return ``True`` if *value* is a supported project version string."""

    return bool(_VERSION_PATTERN.fullmatch(value.strip()))


def read_version_file(root: Path | None = None) -> str:
    """Read and validate the version from a ``VERSION`` file.

    When *root* is given, only ``root/VERSION`` is considered. Otherwise the
    parent directories of this module are searched, which works for both a
    source checkout (src layout) and an editable install.
    """

    paths = (
        [root / "VERSION"]
        if root is not None
        else [parent / "VERSION" for parent in Path(__file__).resolve().parents]
    )
    for path in paths:
        if not path.is_file():
            continue
        lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
        value = next((line for line in lines if line and not line.startswith("#")), "")
        if not is_valid_version(value):
            raise ProjectInfoError(f"Invalid version in {path}: {value!r}")
        return value
    raise ProjectInfoError("VERSION file not found")


def get_version() -> str:
    """Return the canonical project version from the VERSION file or metadata."""

    try:
        return read_version_file()
    except ProjectInfoError:
        try:
            value = metadata.version("lx-os")
        except metadata.PackageNotFoundError as exc:
            raise ProjectInfoError("Cannot resolve project version") from exc
        if not is_valid_version(value):
            raise ProjectInfoError(f"Invalid installed version: {value!r}") from None
        return value


def get_project_info() -> ProjectInfo:
    """Return the complete, immutable project metadata snapshot."""

    return ProjectInfo(
        name=PROJECT_NAME,
        version=get_version(),
        stage=PROJECT_STAGE,
        debian_baseline=DEBIAN_BASELINE,
        debian_release=DEBIAN_RELEASE,
        debian_codename=DEBIAN_CODENAME,
        architecture=TARGET_ARCHITECTURE,
        desktop_environment=DESKTOP_ENVIRONMENT,
        python_min_version=PYTHON_MIN_VERSION,
    )


VERSION = get_version()
