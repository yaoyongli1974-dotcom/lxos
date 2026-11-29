"""Tests for two-build reproducibility comparison."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import reproducibility_check as rc

TOOL = Path(__file__).resolve().parents[2] / "tools" / "reproducibility_check.py"


def _write_artifacts(tmp_path: Path, marker: bytes, version: str = "0.2.0-dev") -> tuple:
    tmp_path.mkdir(parents=True, exist_ok=True)
    iso = tmp_path / "lxos.iso"
    iso.write_bytes(b"ISO" + marker)
    info = {
        "version": version,
        "commit_sha": "abc123",
        "architecture": "amd64",
        "debian_base": "13",
        "iso_filename": iso.name,
        "live_build_version": "1:20250505+deb13u1",
        "boot_structure": {"catalog": 1, "uefi": "/efi.img"},
    }
    manifest = {
        "packages": [
            {"package": "systemd", "version": "257.7-1", "architecture": "amd64"},
        ]
    }
    info_path = tmp_path / "info.json"
    manifest_path = tmp_path / "manifest.json"
    info_path.write_text(json.dumps(info), encoding="utf-8")
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return iso, info_path, manifest_path


def test_two_identical_builds_are_byte_reproducible(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A")
    b = _write_artifacts(tmp_path / "b", b"A")
    verdict, records = rc.compare_builds(
        a[0],
        b[0],
        json.loads(a[1].read_text()),
        json.loads(b[1].read_text()),
        json.loads(a[2].read_text()),
        json.loads(b[2].read_text()),
    )
    assert verdict == rc.BYTE_REPRODUCIBLE
    assert all(record.status == "PASS" for record in records)


def test_different_packages_are_not_reproducible(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A")
    b = _write_artifacts(tmp_path / "b", b"B")
    manifest_b = json.loads(b[2].read_text())
    manifest_b["packages"][0]["version"] = "999"
    b[2].write_text(json.dumps(manifest_b), encoding="utf-8")
    verdict, _ = rc.compare_builds(
        a[0],
        b[0],
        json.loads(a[1].read_text()),
        json.loads(b[1].read_text()),
        json.loads(a[2].read_text()),
        manifest_b,
    )
    assert verdict == rc.NOT_REPRODUCIBLE


def test_missing_second_build_is_not_verified(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A")
    verdict, records = rc.compare_builds(
        a[0],
        tmp_path / "missing.iso",
        json.loads(a[1].read_text()),
        json.loads(a[1].read_text()),
        json.loads(a[2].read_text()),
        json.loads(a[2].read_text()),
    )
    assert verdict == rc.NOT_VERIFIED
    assert records[0].status == "FAIL"


def test_cli_writes_verdict(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A")
    b = _write_artifacts(tmp_path / "b", b"A")
    output = tmp_path / "repro.json"
    result = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "--iso-a",
            str(a[0]),
            "--iso-b",
            str(b[0]),
            "--build-info-a",
            str(a[1]),
            "--build-info-b",
            str(b[1]),
            "--manifest-a",
            str(a[2]),
            "--manifest-b",
            str(b[2]),
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(output.read_text())["verdict"] == rc.BYTE_REPRODUCIBLE
