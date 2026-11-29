"""Tests for build-info.json generation."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD_INFO = ROOT / "tools" / "build_info.py"
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()


def run_build_info(output: Path, **overrides: str) -> subprocess.CompletedProcess[str]:
    args = [
        sys.executable,
        str(BUILD_INFO),
        "--root",
        str(ROOT),
        "--iso",
        str(ROOT / "build" / "iso" / "lxos.iso"),
        "--build-id",
        "20260101T000000Z-test",
        "--live-build-version",
        "1:20250505+deb13u1",
        "--timestamp",
        "2026-01-01T00:00:00Z",
        "--output",
        str(output),
    ]
    for key, value in overrides.items():
        flag = "--" + key.replace("_", "-")
        index = args.index(flag)
        args[index + 1] = value
    return subprocess.run(args, cwd=ROOT, capture_output=True, text=True, check=False, timeout=30)


def test_build_info_contains_all_required_fields(tmp_path: Path) -> None:
    output = tmp_path / "build-info.json"
    result = run_build_info(output)
    assert result.returncode == 0, result.stderr
    document = json.loads(output.read_text(encoding="utf-8"))
    expected = {
        "product": "LX OS",
        "version": VERSION,
        "base_distribution": "Debian",
        "base_version": "13",
        "codename": "trixie",
        "architecture": "amd64",
        "desktop": "XFCE",
        "build_type": "live-iso",
        "build_id": "20260101T000000Z-test",
        "build_timestamp_utc": "2026-01-01T00:00:00Z",
        "live_build_version": "1:20250505+deb13u1",
        "iso_filename": "lxos.iso",
    }
    for key, value in expected.items():
        assert document[key] == value, key
    assert document["git_commit"]


def test_placeholder_build_id_is_rejected(tmp_path: Path) -> None:
    output = tmp_path / "build-info.json"
    result = run_build_info(output, build_id="generated-at-build-time")
    assert result.returncode != 0
    assert "build ID" in result.stderr


def test_placeholder_live_build_version_is_rejected(tmp_path: Path) -> None:
    output = tmp_path / "build-info.json"
    result = run_build_info(output, live_build_version="actual-version")
    assert result.returncode != 0
    assert "live-build version" in result.stderr
