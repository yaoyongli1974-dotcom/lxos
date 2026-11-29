"""Tests for strong, fail-closed ISO/report/commit/identity binding evidence."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import build_identity
from lxos_meta import ARCHITECTURE, DEBIAN_CODENAME, DEBIAN_RELEASE

TOOL = Path(__file__).resolve().parents[2] / "tools" / "artifact_binding.py"
VERSION = "0.2.0-dev"
BUILD_ID = "20261130T000000Z-binding-test"


def git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=True)
    return result.stdout.strip()


def make_iso(path: Path, payload: bytes = b"lxos-binding-fixture") -> str:
    data = bytearray(4096)
    data[0x8001:0x8004] = b"CD001"
    path.write_bytes(bytes(data) + payload)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_json(path: Path, document: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def setup(
    tmp_path: Path,
    *,
    tamper_validation: bool = False,
    tamper_manifest: bool = False,
    missing_qemu: bool = False,
    dirty_identity: bool = False,
) -> tuple[Path, Path, str]:
    """Create a clean source repo, freeze identity, then write real artifacts."""
    (tmp_path / "VERSION").write_text(VERSION + "\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("build/\n", encoding="utf-8")
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "fixture")
    commit = git(tmp_path, "rev-parse", "HEAD")

    identity = build_identity.freeze_identity(
        tmp_path,
        build_id=BUILD_ID,
        build_type="trusted",
        timestamp_utc="2026-11-30T00:00:00Z",
    )
    out = tmp_path / "build" / "iso"
    out.mkdir(parents=True, exist_ok=True)
    write_json(out / "build-identity.json", dict(identity))

    iso = out / f"lxos-{VERSION}-amd64.iso"
    digest = make_iso(iso)
    (out / f"{iso.name}.sha256").write_text(f"{digest}  {iso.name}\n", encoding="utf-8")

    packages = [
        {
            "name": f"pkg-{index:04d}",
            "version": "1.0",
            "architecture": "amd64",
            "installed_size_kb": 100,
            "source_package": f"pkg-{index:04d}",
        }
        for index in range(981)
    ]
    manifest: dict[str, Any] = {
        "schema_version": 1,
        "version": VERSION,
        "architecture": ARCHITECTURE,
        "package_count": 981 if not tamper_manifest else 980,
        "packages": packages,
        "source_commit": commit,
        "build_id": BUILD_ID,
        "source_dirty": False,
        "source_tree_hash": identity["source_tree_hash"],
        "build_config_hash": identity["build_config_hash"],
        "identity_sha256": identity["identity_sha256"],
        "source_package": "fixture",
    }
    write_json(out / "package-manifest.json", manifest)
    manifest_digest = hashlib.sha256((out / "package-manifest.json").read_bytes()).hexdigest()

    build_info: dict[str, Any] = {
        "product": "LX OS",
        "version": VERSION,
        "base_distribution": "Debian",
        "base_version": DEBIAN_RELEASE,
        "codename": DEBIAN_CODENAME,
        "architecture": ARCHITECTURE,
        "desktop": "XFCE",
        "build_type": "trusted",
        "build_id": BUILD_ID,
        "git_commit": commit,
        "build_timestamp_utc": "2026-11-30T00:00:00Z",
        "live_build_version": "1:20250505+deb13u1",
        "iso_filename": iso.name,
        "project": "LX OS",
        "commit_sha": commit,
        "commit_short_sha": commit[:8],
        "commit_dirty": "dirty" if dirty_identity else "clean",
        "build_time_utc": "2026-11-30T00:00:00Z",
        "build_environment": "local",
        "iso_sha256": digest,
        "manifest_sha256": manifest_digest,
        "manifest_package_count": manifest["package_count"],
        "ci_provider": "local",
        "ci_workflow": "",
        "ci_run_id": "",
        "ci_run_attempt": "0",
        "ci_ref": "",
        "ci_event_name": "",
        "ci_actor": "",
        "ci_job": "",
        "ci_repository": "",
        "source_commit": commit,
        "source_dirty": dirty_identity,
        "source_tree_hash": identity["source_tree_hash"],
        "build_config_hash": identity["build_config_hash"],
        "source_date_epoch": 0,
        "identity_sha256": identity["identity_sha256"],
        "ci_runner": "",
    }
    write_json(out / "build-info.json", build_info)
    write_json(
        out / "validation-report.json",
        {
            "overall": "PASS",
            "sha256": "b" * 64 if tamper_validation else digest,
            "size": iso.stat().st_size,
            "commit": commit,
            "build_id": BUILD_ID,
        },
    )
    if not missing_qemu:
        write_json(
            out / "qemu.json",
            {"overall": "PASS", "iso_sha256": digest, "commit": commit, "build_id": BUILD_ID},
        )
    write_json(out / "runtime.json", {"overall": "PASS", "version": VERSION, "iso_sha256": digest})
    return iso, out, commit


def run(tmp_path: Path, iso: Path, out: Path, commit: str) -> tuple[int, dict[str, Any]]:
    result = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "--root",
            str(tmp_path),
            "--iso",
            str(iso),
            "--build-info",
            str(out / "build-info.json"),
            "--validation-report",
            str(out / "validation-report.json"),
            "--qemu-report",
            str(out / "qemu.json"),
            "--runtime-report",
            str(out / "runtime.json"),
            "--manifest",
            str(out / "package-manifest.json"),
            "--identity",
            str(out / "build-identity.json"),
            "--expected-commit",
            commit,
            "--output",
            str(out / "binding.json"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    document = json.loads((out / "binding.json").read_text(encoding="utf-8"))
    return result.returncode, document


def statuses(document: dict[str, Any]) -> dict[str, str]:
    checks = document.get("checks", [])
    assert isinstance(checks, list)
    return {str(item["name"]): str(item["status"]) for item in checks}


def test_binding_passes_with_matching_artifacts(tmp_path: Path) -> None:
    iso, out, commit = setup(tmp_path)
    rc, document = run(tmp_path, iso, out, commit)
    assert rc == 0, document["failed_checks"]
    assert document["overall"] == "PASS"
    assert document["failed_checks"] == []
    assert statuses(document)["build_info_commit"] == "PASS"
    assert statuses(document)["identity_source_tree_hash"] == "PASS"
    assert statuses(document)["build_info_manifest_sha256"] == "PASS"
    assert isinstance(document["report_sha256"], str) and len(document["report_sha256"]) == 64
    assert document["report_sha256"] != ""


def test_wrong_commit_is_a_failure(tmp_path: Path) -> None:
    iso, out, commit = setup(tmp_path)
    rc, document = run(tmp_path, iso, out, "d" * 40)
    assert rc == 1
    assert document["overall"] == "FAIL"
    assert statuses(document)["build_info_commit"] == "FAIL"
    assert statuses(document)["identity_expected_commit"] == "FAIL"


def test_tampered_validation_hash_is_a_failure(tmp_path: Path) -> None:
    iso, out, commit = setup(tmp_path, tamper_validation=True)
    rc, document = run(tmp_path, iso, out, commit)
    assert rc == 1
    assert statuses(document)["validation_iso_sha256"] == "FAIL"
    assert "validation_iso_sha256" in document["failed_checks"]


def test_missing_report_is_a_failure(tmp_path: Path) -> None:
    iso, out, commit = setup(tmp_path, missing_qemu=True)
    rc, document = run(tmp_path, iso, out, commit)
    assert rc == 1
    assert statuses(document)["qemu_report_readable"] == "FAIL"
    assert "qemu_report_readable" in document["failed_checks"]


def test_tampered_manifest_is_a_failure(tmp_path: Path) -> None:
    iso, out, commit = setup(tmp_path, tamper_manifest=True)
    rc, document = run(tmp_path, iso, out, commit)
    assert rc == 1
    assert statuses(document)["manifest_package_count_self"] == "FAIL"
    assert statuses(document)["build_info_manifest_package_count"] == "FAIL"


def test_dirty_identity_metadata_is_a_failure(tmp_path: Path) -> None:
    iso, out, commit = setup(tmp_path, dirty_identity=True)
    rc, document = run(tmp_path, iso, out, commit)
    assert rc == 1
    assert statuses(document)["build_info_source_dirty"] == "FAIL"


def test_missing_identity_is_a_failure(tmp_path: Path) -> None:
    iso, out, commit = setup(tmp_path)
    (out / "build-identity.json").unlink()
    rc, document = run(tmp_path, iso, out, commit)
    assert rc == 1
    assert statuses(document)["build_identity_present"] == "FAIL"


def test_every_check_has_structured_audit_fields(tmp_path: Path) -> None:
    iso, out, commit = setup(tmp_path)
    _, document = run(tmp_path, iso, out, commit)
    required_fields = {
        "check_id",
        "check_name",
        "status",
        "expected",
        "actual",
        "evidence",
        "error",
    }
    assert document["checks"]
    assert all(required_fields <= set(check) for check in document["checks"])
