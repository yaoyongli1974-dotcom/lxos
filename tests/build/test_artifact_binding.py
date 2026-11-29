"""Tests for ISO/report/commit binding evidence."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parents[2] / "tools" / "artifact_binding.py"
COMMIT = "a" * 40
VERSION = "0.2.0-dev"


def make_iso(path: Path, payload: bytes = b"lxos-binding-fixture") -> str:
    data = bytearray(4096)
    data[0x8001:0x8004] = b"CD001"
    path.write_bytes(bytes(data) + payload)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, document: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2), encoding="utf-8")


def setup(tmp_path: Path, *, tamper_validation: bool = False, missing_qemu: bool = False) -> Path:
    (tmp_path / "VERSION").write_text(VERSION + "\n", encoding="utf-8")
    iso = tmp_path / "lxos-0.2.0-dev-amd64.iso"
    digest = make_iso(iso)
    (tmp_path / f"{iso.name}.sha256").write_text(f"{digest}  {iso}\n", encoding="utf-8")
    write_json(
        tmp_path / "build-info.json",
        {
            "version": VERSION,
            "git_commit": COMMIT,
            "iso_filename": iso.name,
        },
    )
    write_json(
        tmp_path / "validation-report.json",
        {
            "overall": "PASS",
            "sha256": "b" * 64 if tamper_validation else digest,
            "iso_size_bytes": iso.stat().st_size,
        },
    )
    if not missing_qemu:
        write_json(tmp_path / "qemu.json", {"overall": "PASS"})
    write_json(
        tmp_path / "runtime.json",
        {"overall": "PASS", "version": VERSION, "iso_sha256": digest},
    )
    write_json(
        tmp_path / "manifest.json",
        {"version": VERSION, "package_count": 981},
    )
    return iso


def run(tmp_path: Path, iso: Path, commit: str = COMMIT) -> tuple[int, dict[str, object]]:
    result = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "--root",
            str(tmp_path),
            "--iso",
            str(iso),
            "--build-info",
            str(tmp_path / "build-info.json"),
            "--validation-report",
            str(tmp_path / "validation-report.json"),
            "--qemu-report",
            str(tmp_path / "qemu.json"),
            "--runtime-report",
            str(tmp_path / "runtime.json"),
            "--manifest",
            str(tmp_path / "manifest.json"),
            "--expected-commit",
            commit,
            "--output",
            str(tmp_path / "binding.json"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    document = json.loads((tmp_path / "binding.json").read_text(encoding="utf-8"))
    return result.returncode, document


def statuses(document: dict[str, object]) -> dict[str, str]:
    checks = document.get("checks", [])
    assert isinstance(checks, list)
    return {str(item["name"]): str(item["status"]) for item in checks}


def test_binding_passes_with_matching_artifacts(tmp_path: Path) -> None:
    iso = setup(tmp_path)
    rc, document = run(tmp_path, iso)
    assert rc == 0, document
    assert document["overall"] == "PASS"
    assert statuses(document)["build_info_commit"] == "PASS"
    assert set(document["report_sha256"]) == {
        "build_info",
        "manifest",
        "qemu",
        "runtime",
        "validation",
    }


def test_wrong_commit_is_a_failure(tmp_path: Path) -> None:
    iso = setup(tmp_path)
    rc, document = run(tmp_path, iso, commit="d" * 40)
    assert rc == 1
    assert document["overall"] == "FAIL"
    assert statuses(document)["build_info_commit"] == "FAIL"


def test_tampered_validation_hash_is_a_failure(tmp_path: Path) -> None:
    iso = setup(tmp_path, tamper_validation=True)
    rc, document = run(tmp_path, iso)
    assert rc == 1
    assert statuses(document)["validation_matches_iso"] == "FAIL"


def test_missing_report_is_a_failure(tmp_path: Path) -> None:
    iso = setup(tmp_path, missing_qemu=True)
    rc, document = run(tmp_path, iso)
    assert rc == 1
    assert statuses(document)["qemu_report_readable"] == "FAIL"
    assert document["report_sha256"]["qemu"] == ""
