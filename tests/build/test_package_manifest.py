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


def run_manifest(
    status: Path, output_dir: Path, extra: list[str] | None = None
) -> subprocess.CompletedProcess[str]:
    command = [
        sys.executable,
        str(MANIFEST),
        "--root",
        str(ROOT),
        "--dpkg-status",
        str(status),
        "--output-dir",
        str(output_dir),
    ]
    if extra:
        command.extend(extra)
    return subprocess.run(
        command,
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


def test_manifest_marks_unknown_without_apt_evidence(tmp_path: Path) -> None:
    status = tmp_path / "status"
    status.write_text(STATUS, encoding="utf-8")
    output_dir = tmp_path / "out"
    result = run_manifest(status, output_dir)
    assert result.returncode == 0, result.stderr
    document = json.loads((output_dir / "package-manifest.json").read_text(encoding="utf-8"))
    assert document["provenance_summary"]["unknown"] == 2
    assert document["provenance_download_records"] == 0
    for item in document["packages"]:
        assert item["source"]["status"] == "unknown"
        assert isinstance(item["repository"], str)
        assert "verified via apt-secure" not in item["repository"]
        assert "unknown" in item["repository"]


def test_manifest_records_official_download_evidence(tmp_path: Path) -> None:
    status = tmp_path / "status"
    status.write_text(STATUS, encoding="utf-8")
    apt = tmp_path / "etc" / "apt"
    apt.mkdir(parents=True)
    (apt / "sources.list").write_text("deb http://deb.debian.org/debian trixie main\n")
    log = tmp_path / "term.log"
    log.write_text(
        "Get:1 http://deb.debian.org/debian trixie/main amd64 systemd 257.7-1 [8000 kB]\n",
        encoding="utf-8",
    )
    output_dir = tmp_path / "out"
    result = run_manifest(
        status,
        output_dir,
        ["--apt-sources-dir", str(apt), "--apt-log", str(log)],
    )
    assert result.returncode == 0, result.stderr
    document = json.loads((output_dir / "package-manifest.json").read_text(encoding="utf-8"))
    items = {item["package"]: item for item in document["packages"]}
    assert items["systemd"]["source"]["status"] == "download_observed"
    assert items["systemd"]["source"]["evidence_level"] == "S1"
    assert items["fcitx5"]["source"]["status"] == "unknown"
    assert document["provenance_summary"] == {
        "verified": 0,
        "signature_verified": 0,
        "repository_attributed": 0,
        "download_observed": 1,
        "configured": 0,
        "local": 0,
        "third_party": 0,
        "mixed": 0,
        "conflict": 0,
        "unknown": 1,
    }
    assert document["provenance_level_summary"] == {
        "S0": 1,
        "S1": 1,
        "S2": 0,
        "S3": 0,
        "S4": 0,
    }
