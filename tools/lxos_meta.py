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


def iso_filename(root: Path | None = None) -> str:
    """Return the canonical ISO filename for this version and architecture."""
    base = root or repo_root()
    return f"lxos-{read_version(base)}-{ARCHITECTURE}.iso"
