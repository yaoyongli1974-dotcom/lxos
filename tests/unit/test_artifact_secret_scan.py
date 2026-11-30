"""Pre-upload secret leakage scanner tests (LXOS-009 TASK-1)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import artifact_secret_scan as scan

TOOL = Path(__file__).resolve().parents[2] / "tools" / "artifact_secret_scan.py"
SECRET = "lxos-009-super-secret-attestation-value-0123456789"


def _tree(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "root"
    uploads = root / "build" / "test" / "reports"
    uploads.mkdir(parents=True)
    (uploads / "stage-pass.json").write_text(
        json.dumps({"status": "PASS", "detail": "monkey banana keyhole"}), encoding="utf-8"
    )
    return root, uploads


def _report(tmp: Path) -> dict[str, object]:
    return scan.scan_upload_paths(tmp, ["build/test/reports"], secret_value=SECRET)


def test_clean_upload_tree_passes(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    report = _report(root)
    assert report["overall"] == "PASS"
    assert report["findings"] == []
    assert len(report["report_sha256"]) == 64


def test_hidden_env_file_with_credential_is_detected(tmp_path: Path) -> None:
    root, uploads = _tree(tmp_path)
    (uploads / ".env").write_text(f"ATTESTATION_KEY={SECRET}\n", encoding="utf-8")
    report = _report(root)
    assert report["overall"] == "FAIL"
    assert any("credential assignment" in f["reason"] for f in report["findings"])  # type: ignore[union-attr]


def test_suspicious_key_filename_is_detected(tmp_path: Path) -> None:
    root, uploads = _tree(tmp_path)
    (uploads / "private.key").write_text("not a real key\n", encoding="utf-8")
    report = _report(root)
    assert report["overall"] == "FAIL"
    assert any("filename" in f["reason"] for f in report["findings"])  # type: ignore[union-attr]


def test_exact_secret_value_is_detected_but_never_logged(tmp_path: Path) -> None:
    root, uploads = _tree(tmp_path)
    (uploads / "notes.txt").write_text(f"copy: {SECRET}\n", encoding="utf-8")
    report = _report(root)
    assert report["overall"] == "FAIL"
    assert any("protected secret value" in f["reason"] for f in report["findings"])  # type: ignore[union-attr]
    assert SECRET not in json.dumps(report)


def test_symlink_escaping_upload_root_is_detected(tmp_path: Path) -> None:
    root, uploads = _tree(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("outside\n", encoding="utf-8")
    (uploads / "link.txt").symlink_to(outside)
    report = _report(root)
    assert report["overall"] == "FAIL"
    assert any("escapes" in f["reason"] for f in report["findings"])  # type: ignore[union-attr]


def test_known_credential_patterns_are_detected(tmp_path: Path) -> None:
    root, uploads = _tree(tmp_path)
    (uploads / "patterns.txt").write_text(
        "ghp_abcdefghijklmnopqrstuvwxyz0123456789abcd\nAKIAABCDEFGHIJKLMNOP\n"
        "-----BEGIN PRIVATE KEY-----\n",
        encoding="utf-8",
    )
    report = _report(root)
    reasons = {f["reason"] for f in report["findings"]}  # type: ignore[union-attr]
    assert "GitHub personal access token" in reasons
    assert "AWS access key" in reasons
    assert "private key block" in reasons


def test_scanner_does_not_flag_its_own_report(tmp_path: Path) -> None:
    root, uploads = _tree(tmp_path)
    (uploads / scan.SELF_REPORT_NAME).write_text(
        json.dumps({"overall": "PASS", "findings": []}), encoding="utf-8"
    )
    assert _report(root)["overall"] == "PASS"


def test_cli_reports_and_exit_codes(tmp_path: Path) -> None:
    root, uploads = _tree(tmp_path)
    output = uploads / scan.SELF_REPORT_NAME
    clean = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "--root",
            str(root),
            "--path",
            "build/test/reports",
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": "/usr/bin:/bin", "LXOS_ATTESTATION_KEY": SECRET},
    )
    assert clean.returncode == 0, clean.stderr
    assert json.loads(output.read_text())["overall"] == "PASS"

    (uploads / "leaked.txt").write_text(SECRET, encoding="utf-8")
    failed = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "--root",
            str(root),
            "--path",
            "build/test/reports",
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": "/usr/bin:/bin", "LXOS_ATTESTATION_KEY": SECRET},
    )
    assert failed.returncode == 1
    assert SECRET not in failed.stdout + failed.stderr
