"""Integration hooks for the real Debian Live Build pipeline.

The test is skipped (not marked PASS) when live-build is unavailable. When it
is available it only exercises read-only configuration checks; an actual ISO
build is intentionally left to the documented manual/CI workflow because it
requires root and can take a long time.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
AUTO_CONFIG = ROOT / "config" / "live-build" / "auto" / "config"

pytestmark = pytest.mark.skipif(
    shutil.which("lb") is None,
    reason="live-build (lb) is not installed; real build cannot be attempted",
)


def test_live_build_config_check() -> None:
    result = subprocess.run(
        [str(AUTO_CONFIG), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "Config check: PASS" in result.stdout


def test_canonical_iso_name_matches_version() -> None:
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    expected = f"lxos-{version}-amd64.iso"
    result = subprocess.run(
        [
            "bash",
            "-c",
            'source scripts/build/lxos-common && lxos_iso_filename "$(pwd)"',
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == expected
