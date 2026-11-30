"""Shared read-only metadata helpers for LX OS build tools.

The version is always read from the repository VERSION file. No version
number is hardcoded in any build tool.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

PROJECT_NAME = "LX OS"
DEBIAN_RELEASE = "13"
DEBIAN_CODENAME = "trixie"
ARCHITECTURE = "amd64"
DESKTOP = "XFCE"
BUILD_TYPE = "live-iso"

_VERSION_PATTERN = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?$")


class MetadataError(RuntimeError):
    """Raised when repository metadata cannot be resolved."""


class IsoResolutionError(MetadataError):
    """Raised when the authoritative ISO cannot be resolved unambiguously."""


def repo_root(start: Path | None = None) -> Path:
    """Walk upwards from *start* to find the repository root."""
    current = (start or Path.cwd()).resolve()
    candidates = [current, *current.parents]
    for candidate in candidates:
        if (candidate / "VERSION").is_file() and (candidate / "pyproject.toml").is_file():
            return candidate
    raise MetadataError("repository root (VERSION + pyproject.toml) not found")


def read_version(root: Path | None = None) -> str:
    """Read and validate the canonical version string."""
    base = root or repo_root()
    lines = (base / "VERSION").read_text(encoding="utf-8").splitlines()
    value = next((line.strip() for line in lines if line.strip() and not line.startswith("#")), "")
    if not _VERSION_PATTERN.fullmatch(value):
        raise MetadataError(f"invalid version in {base / 'VERSION'}: {value!r}")
    return value


def git_commit(root: Path | None = None) -> str:
    """Return the actual HEAD commit, or 'unknown' when unavailable."""
    base = root or repo_root()
    try:
        result = subprocess.run(
            ["git", "-C", str(base), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return "unknown"
    commit = result.stdout.strip()
    return commit if result.returncode == 0 and commit else "unknown"


def iso_filename_for(version: str, *, architecture: str = ARCHITECTURE) -> str:
    """Return the canonical ISO filename for an explicit version/architecture.

    This is the pure form of :func:`iso_filename`: callers that already hold a
    version (for example from an artifact identity, where no VERSION file
    exists) must use this function rather than reimplementing the pattern.
    """
    if not _VERSION_PATTERN.fullmatch(version):
        raise MetadataError(f"invalid version: {version!r}")
    if not architecture:
        raise MetadataError("architecture must not be empty")
    return f"lxos-{version}-{architecture}.iso"


def iso_filename(root: Path | None = None) -> str:
    """Return the canonical ISO filename for this version and architecture."""
    base = root or repo_root()
    return iso_filename_for(read_version(base))


def resolve_single_iso(
    root: Path | None = None,
    *,
    explicit_name: str | None = None,
    iso_dir: Path | None = None,
    version: str | None = None,
    architecture: str = ARCHITECTURE,
) -> Path:
    """Resolve exactly one authoritative ISO path, failing closed.

    The authoritative name always comes from :func:`iso_filename_for` (or
    :func:`iso_filename` when *version* is omitted).  An *explicit_name* is
    accepted only when it equals that authoritative name; there is never a
    glob-fallback to a different file.  Missing files, multiple ``*.iso``
    candidates, symlinks and name mismatches raise :class:`IsoResolutionError`.
    """
    authoritative = iso_filename_for(
        version if version is not None else read_version(root or repo_root()),
        architecture=architecture,
    )
    requested = explicit_name if explicit_name is not None else authoritative
    if requested != authoritative:
        raise IsoResolutionError(
            f"ISO name {requested!r} does not match authoritative name {authoritative!r}"
        )

    directory = Path(iso_dir) if iso_dir is not None else (root or repo_root()) / "build" / "iso"
    if directory.is_symlink():
        raise IsoResolutionError(f"ISO directory is a symlink: {directory}")
    target = directory / authoritative
    if target.is_symlink():
        raise IsoResolutionError(f"ISO is a symlink: {target}")
    if not target.exists():
        raise IsoResolutionError(f"ISO not found: {target}")
    if not target.is_file():
        raise IsoResolutionError(f"ISO is not a regular file: {target}")

    matches = sorted(
        item for item in directory.glob("*.iso") if item.is_file() or item.is_symlink()
    )
    if len(matches) != 1 or matches[0].resolve() != target.resolve():
        names = [item.name for item in matches]
        raise IsoResolutionError(
            f"expected exactly one ISO named {authoritative!r} in {directory}, found {names}"
        )
    return target
