"""Tests for two-build reproducibility comparison."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import uuid
from pathlib import Path

import reproducibility_check as rc

TOOL = Path(__file__).resolve().parents[2] / "tools" / "reproducibility_check.py"


def _write_artifacts(
    tmp_path: Path, marker: bytes, version: str = "0.2.0-dev", package_version: str = "257.7-1"
) -> tuple:
    tmp_path.mkdir(parents=True, exist_ok=True)
    iso = tmp_path / "lxos.iso"
    iso.write_bytes(b"ISO" + marker)
    tag = f"{marker.decode()}-{uuid.uuid4().hex[:8]}"
    manifest = {
        "packages": [
            {"package": "systemd", "version": package_version, "architecture": "amd64"},
        ]
    }
    info_path = tmp_path / "info.json"
    manifest_path = tmp_path / "manifest.json"
    manifest_bytes = (json.dumps(manifest, sort_keys=True) + "\n").encode()
    manifest["manifest_sha256"] = hashlib.sha256(manifest_bytes).hexdigest()
    manifest_path.write_bytes(manifest_bytes)
    info = {
        "version": version,
        "commit_sha": "a" * 40,
        "source_commit": "a" * 40,
        "architecture": "amd64",
        "debian_base": "13",
        "iso_filename": iso.name,
        "live_build_version": "1:20250505+deb13u1",
        "boot_structure": {"catalog": 1, "uefi": "/efi.img"},
        "build_id": f"build-{tag}",
        "build_config_hash": "b" * 64,
        "source_tree_hash": "c" * 64,
        "source_date_epoch": 0,
        "source_dirty": False,
        "iso_sha256": hashlib.sha256(iso.read_bytes()).hexdigest(),
        "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "manifest_package_count": len(manifest["packages"]),
        "build_environment": {"live_build": "1:20250505+deb13u1", "architecture": "amd64"},
    }
    info_path.write_text(json.dumps(info), encoding="utf-8")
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
        manifest_path_a=a[2],
        manifest_path_b=b[2],
    )
    assert verdict == rc.BYTE_REPRODUCIBLE
    assert all(record.status == "PASS" for record in records if record.name != "key_files_match")


def test_different_packages_are_not_reproducible(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A")
    b = _write_artifacts(tmp_path / "b", b"B", package_version="999")
    manifest_b = json.loads(b[2].read_text())
    verdict, _ = rc.compare_builds(
        a[0],
        b[0],
        json.loads(a[1].read_text()),
        json.loads(b[1].read_text()),
        json.loads(a[2].read_text()),
        manifest_b,
        manifest_path_a=a[2],
        manifest_path_b=b[2],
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


def _compare(a: tuple, b: tuple, **kwargs: object) -> tuple[str, list]:
    return rc.compare_builds(
        a[0],
        b[0],
        json.loads(a[1].read_text()),
        json.loads(b[1].read_text()),
        json.loads(a[2].read_text()),
        json.loads(b[2].read_text()),
        manifest_path_a=a[2],
        manifest_path_b=b[2],
        **kwargs,
    )


def test_missing_identity_field_is_not_verified(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A")
    b = _write_artifacts(tmp_path / "b", b"A")
    info_b = json.loads(b[1].read_text())
    del info_b["build_config_hash"]
    b[1].write_text(json.dumps(info_b), encoding="utf-8")
    verdict, records = _compare(a, b)
    assert verdict == rc.NOT_VERIFIED
    assert any(r.name == "b_evidence_fields" and r.status == "FAIL" for r in records)


def test_dirty_source_is_not_verified(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A")
    b = _write_artifacts(tmp_path / "b", b"A")
    info_b = json.loads(b[1].read_text())
    info_b["source_dirty"] = True
    b[1].write_text(json.dumps(info_b), encoding="utf-8")
    verdict, _ = _compare(a, b)
    assert verdict == rc.NOT_VERIFIED


def test_changed_environment_is_not_verified(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A")
    b = _write_artifacts(tmp_path / "b", b"A")
    info_b = json.loads(b[1].read_text())
    info_b["build_environment"] = {"live_build": "different", "architecture": "amd64"}
    b[1].write_text(json.dumps(info_b), encoding="utf-8")
    verdict, records = _compare(a, b)
    assert verdict == rc.NOT_VERIFIED
    assert any(r.name == "build_inputs_match" and r.status == "FAIL" for r in records)


def test_mismatched_key_files_are_fail(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A")
    b = _write_artifacts(tmp_path / "b", b"A")
    verdict, records = _compare(
        a, b, key_files_a={"key.asc": "a" * 64}, key_files_b={"key.asc": "b" * 64}
    )
    assert verdict == rc.BYTE_REPRODUCIBLE
    assert any(r.name == "key_files_match" and r.status == "FAIL" for r in records)
