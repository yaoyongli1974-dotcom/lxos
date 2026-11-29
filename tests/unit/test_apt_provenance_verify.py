"""Tests for the read-only APT provenance evidence integrity audit (P1-4)."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import apt_provenance_verify as auditor
import package_provenance as provenance

TOOLS = Path(__file__).resolve().parents[2] / "tools"


def _package(name: str, level: str, status: str, **flags: object) -> dict[str, object]:
    verified = level == provenance.LEVEL_S4
    signature = level in {provenance.LEVEL_S3, provenance.LEVEL_S4}
    source: dict[str, object] = {
        "status": status,
        "evidence_level": level,
        "signature_verified": flags.get("signature_verified", signature),
        "index_verified": flags.get("index_verified", level != provenance.LEVEL_S0),
        "hash_verified": flags.get("hash_verified", verified),
        "artifact_sha256": flags.get("artifact_sha256", "a" * 64 if verified else ""),
        "signed_by": flags.get(
            "signed_by", "Debian Archive Automatic Signing Key" if signature else ""
        ),
        "evidence": flags.get(
            "evidence", "verified evidence" if level != provenance.LEVEL_S0 else ""
        ),
    }
    return {"name": name, "version": "1.0", "source_status": status, "source": source}


def _manifest() -> dict[str, object]:
    packages = [
        _package("pkg-s4", provenance.LEVEL_S4, provenance.VERIFIED),
        _package("pkg-s3", provenance.LEVEL_S3, provenance.SIGNATURE_VERIFIED),
        _package("pkg-s2", provenance.LEVEL_S2, provenance.REPOSITORY_ATTRIBUTED),
        _package("pkg-unknown", provenance.LEVEL_S0, provenance.UNKNOWN),
    ]
    return {
        "schema_version": 1,
        "packages": packages,
        "provenance_summary": provenance.summarise(
            [{"source_status": str(p["source_status"])} for p in packages]
        ),
        "provenance_level_summary": provenance.summarise_levels(packages),  # type: ignore[arg-type]
        "signature_verification_failures": [],
        "provenance_release_files": 2,
        "provenance_packages_index_records": 2,
        "provenance_deb_hash_records": 1,
    }


def _status(report: dict[str, object], name: str) -> str:
    for check in report["checks"]:
        if check["name"] == name:
            return str(check["status"])
    raise AssertionError(f"missing check {name}")


def test_complete_evidence_chain_passes() -> None:
    report = auditor.verify_manifest(_manifest())
    assert report["overall"] == auditor.PASS
    assert report["level_counts"]["S4"] == 1
    assert report["report_sha256"]


def test_s4_without_deb_hash_is_fail() -> None:
    manifest = _manifest()
    manifest["packages"][0]["source"]["hash_verified"] = False  # type: ignore[index]
    manifest["packages"][0]["source"]["artifact_sha256"] = ""  # type: ignore[index]
    report = auditor.verify_manifest(manifest)
    assert report["overall"] == auditor.FAIL
    assert _status(report, "s4_requires_full_evidence") == auditor.FAIL


def test_s3_without_signature_is_fail() -> None:
    manifest = _manifest()
    manifest["packages"][1]["source"]["signature_verified"] = False  # type: ignore[index]
    report = auditor.verify_manifest(manifest)
    assert report["overall"] == auditor.FAIL
    assert _status(report, "s3_requires_signature_and_index") == auditor.FAIL


def test_forged_summary_counts_are_fail() -> None:
    manifest = _manifest()
    manifest["provenance_level_summary"] = {
        level: 0 for level in manifest["provenance_level_summary"]
    }  # type: ignore[union-attr]
    report = auditor.verify_manifest(manifest)
    assert report["overall"] == auditor.FAIL
    assert _status(report, "summary_level_counts_match") == auditor.FAIL


def test_missing_release_evidence_for_s4_is_fail() -> None:
    manifest = _manifest()
    manifest["provenance_release_files"] = 0
    report = auditor.verify_manifest(manifest)
    assert _status(report, "release_evidence_present") == auditor.FAIL


def test_signature_failure_conflicts_with_s4() -> None:
    manifest = _manifest()
    manifest["signature_verification_failures"] = ["NO_PUBKEY"]
    report = auditor.verify_manifest(manifest)
    assert _status(report, "no_signature_failure_conflict") == auditor.FAIL


def test_auditor_never_upgrades_a_grade() -> None:
    manifest = _manifest()
    before = copy.deepcopy(manifest)
    report = auditor.verify_manifest(manifest)
    assert report["level_counts"]["S0"] == 1
    assert manifest == before, "auditor must not mutate the manifest"
    assert _status(report, "no_unaudited_grade_upgrade") == auditor.PASS


def test_all_unknown_manifest_is_honest_pass() -> None:
    packages = [_package(f"p{i}", provenance.LEVEL_S0, provenance.UNKNOWN) for i in range(3)]
    manifest: dict[str, object] = {
        "packages": packages,
        "provenance_summary": provenance.summarise(
            [{"source_status": provenance.UNKNOWN} for _ in packages]
        ),
        "provenance_level_summary": provenance.summarise_levels(packages),  # type: ignore[arg-type]
        "signature_verification_failures": [],
        "provenance_release_files": 0,
        "provenance_packages_index_records": 0,
        "provenance_deb_hash_records": 0,
    }
    report = auditor.verify_manifest(manifest)
    assert report["overall"] == auditor.PASS
    assert report["level_counts"]["S4"] == 0


def test_empty_manifest_is_not_verified() -> None:
    report = auditor.verify_manifest({"packages": []})
    assert report["overall"] == auditor.NOT_VERIFIED


def test_cli_writes_report(tmp_path: Path) -> None:
    manifest = tmp_path / "package-manifest.json"
    manifest.write_text(json.dumps(_manifest()), encoding="utf-8")
    output = tmp_path / "apt.json"
    result = subprocess.run(
        [
            sys.executable,
            str(TOOLS / "apt_provenance_verify.py"),
            "--manifest",
            str(manifest),
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(output.read_text(encoding="utf-8"))["overall"] == auditor.PASS
