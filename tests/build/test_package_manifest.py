"""Tests for package manifest generation from a real dpkg status file."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "tools" / "package_manifest.py"
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
STATUS = """\
Package: systemd
Status: install ok installed
Priority: optional
Version: 257.7-1
Architecture: amd64
Installed-Size: 8000

Package: fcitx5
Status: install ok installed
Version: 5.1.11-1
Architecture: amd64
Installed-Size: 2000

Package: not-installed
Status: deinstall ok config-files
Version: 1.0
Architecture: amd64

Package: systemd
Status: install ok installed
Version: 257.7-1
Architecture: amd64
Installed-Size: 8000

"""


def run_manifest(status: Path, output_dir: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(MANIFEST),
            "--root",
            str(ROOT),
            "--dpkg-status",
            str(status),
            "--output-dir",
            str(output_dir),
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def test_manifest_is_built_from_installed_packages_only(tmp_path: Path) -> None:
    status = tmp_path / "status"
    status.write_text(STATUS, encoding="utf-8")
    output_dir = tmp_path / "out"
    result = run_manifest(status, output_dir)
    assert result.returncode == 0, result.stderr
    document = json.loads((output_dir / "package-manifest.json").read_text(encoding="utf-8"))
    assert document["package_count"] == 2
    assert document["version"] == VERSION
    assert document["architecture"] == "amd64"
    names = {item["package"] for item in document["packages"]}
    assert names == {"systemd", "fcitx5"}
    text = (output_dir / "package-manifest.txt").read_text(encoding="utf-8")
    assert "systemd\t257.7-1\tamd64" in text


def test_missing_status_file_fails(tmp_path: Path) -> None:
    result = run_manifest(tmp_path / "missing", tmp_path / "out")
    assert result.returncode != 0
    assert "not found" in result.stderr
