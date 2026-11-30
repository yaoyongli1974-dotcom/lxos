"""Pre-upload secret leakage scanner tests (LXOS-009 TASK-1, LXOS-010)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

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


def _report(tmp: Path, *, self_report: str | Path | None = None) -> dict[str, object]:
    return scan.scan_upload_paths(
        tmp, ["build/test/reports"], secret_value=SECRET, self_report=self_report
    )


def _reasons(report: dict[str, object]) -> set[str]:
    return {finding["reason"] for finding in report["findings"]}  # type: ignore[union-attr]


def test_benign_nested_directory_passes(tmp_path: Path) -> None:
    root, uploads = _tree(tmp_path)
    nested = uploads / "states"
    nested.mkdir()
    (nested / "state-pass.json").write_text('{"status": "PASS"}\n', encoding="utf-8")
    report = _report(root)
    assert report["overall"] == "PASS"
    assert report["findings"] == []


def test_clean_upload_tree_passes(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    report = _report(root)
    assert report["overall"] == "PASS"
    assert report["findings"] == []
    assert len(report["report_sha256"]) == 64


def test_report_sha256_is_canonical(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    report = _report(root)
    payload = {key: value for key, value in report.items() if key != "report_sha256"}
    assert report["report_sha256"] == scan._canonical_hash(payload)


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
    output = uploads / scan.SELF_REPORT_NAME
    output.write_text(
        json.dumps({"overall": "PASS", "findings": [], "copy": SECRET}), encoding="utf-8"
    )
    report = _report(root, self_report=output)
    assert report["overall"] == "PASS"
    assert SECRET not in json.dumps(report)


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


# --- LXOS-010 hardening ---------------------------------------------------


def test_nested_same_name_report_with_secret_is_flagged(tmp_path: Path) -> None:
    root, uploads = _tree(tmp_path)
    output = uploads / scan.SELF_REPORT_NAME
    nested = uploads / "nested" / scan.SELF_REPORT_NAME
    nested.parent.mkdir()
    nested.write_text(json.dumps({"copy": SECRET}), encoding="utf-8")
    report = _report(root, self_report=output)
    assert report["overall"] == "FAIL"
    findings = report["findings"]  # type: ignore[assignment]
    assert any(
        finding["path"] == "build/test/reports/nested/artifact-secret-scan.json"
        for finding in findings
    )
    assert "protected secret value present in file content" in _reasons(report)
    assert SECRET not in json.dumps(report)


def test_hidden_file_with_secret_is_detected(tmp_path: Path) -> None:
    root, uploads = _tree(tmp_path)
    hidden = uploads / ".hidden-payload.txt"
    hidden.write_text(f"copy: {SECRET}\n", encoding="utf-8")
    report = _report(root)
    assert report["overall"] == "FAIL"
    assert "build/test/reports/.hidden-payload.txt" in report["scanned_files"]
    assert "protected secret value present in file content" in _reasons(report)
    assert SECRET not in json.dumps(report)


def test_symlink_to_outside_sensitive_file_is_flagged(tmp_path: Path) -> None:
    root, uploads = _tree(tmp_path)
    outside = tmp_path / "outside-secret.txt"
    outside.write_text(SECRET, encoding="utf-8")
    (uploads / "link.txt").symlink_to(outside)
    report = _report(root)
    assert report["overall"] == "FAIL"
    assert "symlink escapes upload root" in _reasons(report)
    assert SECRET not in json.dumps(report)


def test_binary_file_with_secret_and_credentials_is_flagged(tmp_path: Path) -> None:
    root, uploads = _tree(tmp_path)
    payload = (
        b"\x00\x01binary\x00"
        + SECRET.encode("utf-8")
        + b"\x00\xfftoken=abcdefghijklmnopqrstuvwxyz0123456789\x00"
        + b"ghp_abcdefghijklmnopqrstuvwxyz0123456789abcd\x00"
        + b"AKIAABCDEFGHIJKLMNOP\x00"
        + b"-----BEGIN PRIVATE KEY-----\x00"
    )
    (uploads / "blob.bin").write_bytes(payload)
    report = _report(root)
    reasons = _reasons(report)
    assert "protected secret value present in file content" in reasons
    assert "credential assignment" in reasons
    assert "GitHub personal access token" in reasons
    assert "AWS access key" in reasons
    assert "private key block" in reasons
    assert SECRET not in json.dumps(report)


def test_file_replaced_after_scan_is_flagged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, uploads = _tree(tmp_path)
    target = uploads / "payload.bin"
    target.write_bytes(b"original-content")
    original = scan._scan_content

    def replacing_scan(path: Path, secret: str | None) -> tuple[str, list[str]]:
        result = original(path, secret)
        if path == target:
            target.write_bytes(b"replaced-content-is-longer")
        return result

    monkeypatch.setattr(scan, "_scan_content", replacing_scan)
    report = _report(root)
    assert report["overall"] == "FAIL"
    assert "file replaced after scan" in _reasons(report)


def test_scanner_exception_produces_fail_report_and_exit_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, uploads = _tree(tmp_path)
    output = uploads / scan.SELF_REPORT_NAME

    def failing_scan(*args: Any, **kwargs: Any) -> dict[str, Any]:
        raise RuntimeError(f"boom {SECRET}")

    monkeypatch.setattr(scan, "scan_upload_paths", failing_scan)
    exit_code = scan.main(
        ["--root", str(root), "--path", "build/test/reports", "--output", str(output)]
    )
    assert exit_code == 1
    document = json.loads(output.read_text(encoding="utf-8"))
    assert document["overall"] == "FAIL"
    assert document["findings"][0]["reason"] == "scanner error"
    assert document["findings"][0]["detail"] == "RuntimeError"
    assert SECRET not in output.read_text(encoding="utf-8")
    payload = {key: value for key, value in document.items() if key != "report_sha256"}
    assert document["report_sha256"] == scan._canonical_hash(payload)


def test_report_write_exception_exits_one_without_secret(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root, uploads = _tree(tmp_path)
    output = uploads / scan.SELF_REPORT_NAME

    def failing_write(*args: Any, **kwargs: Any) -> None:
        raise OSError(f"cannot write {SECRET}")

    monkeypatch.setattr(scan, "_write_report", failing_write)
    exit_code = scan.main(
        ["--root", str(root), "--path", "build/test/reports", "--output", str(output)]
    )
    printed = capsys.readouterr()
    assert exit_code == 1
    assert "FAIL" in printed.out
    assert SECRET not in printed.out + printed.err


def test_exact_self_report_is_skipped(tmp_path: Path) -> None:
    root, uploads = _tree(tmp_path)
    output = uploads / scan.SELF_REPORT_NAME
    output.write_text(json.dumps({"copy": SECRET}), encoding="utf-8")
    assert _report(root, self_report=output)["overall"] == "PASS"
    assert (
        _report(root, self_report="build/test/reports/artifact-secret-scan.json")["overall"]
        == "PASS"
    )


def test_special_file_type_is_flagged(tmp_path: Path) -> None:
    root, uploads = _tree(tmp_path)
    pipe = uploads / "pipe.fifo"
    os.mkfifo(pipe)
    report = _report(root)
    assert report["overall"] == "FAIL"
    assert "special or unsupported file type" in _reasons(report)


def test_missing_upload_path_is_flagged(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    report = scan.scan_upload_paths(
        root, ["build/test/reports", "does/not/exist"], secret_value=SECRET
    )
    assert report["overall"] == "FAIL"
    assert "unreadable path" in _reasons(report)


def test_secret_value_in_filename_is_redacted(tmp_path: Path) -> None:
    root, uploads = _tree(tmp_path)
    (uploads / f"note-{SECRET}.txt").write_text("nothing special here\n", encoding="utf-8")
    report = _report(root)
    assert report["overall"] == "FAIL"
    assert SECRET not in json.dumps(report)


def test_unreadable_file_is_flagged(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, uploads = _tree(tmp_path)
    target = uploads / "locked.txt"
    target.write_text("nothing special here\n", encoding="utf-8")
    original = scan._scan_content

    def unreadable(path: Path, secret: str | None) -> tuple[str, list[str]]:
        if path == target:
            raise PermissionError(13, "Permission denied")
        return original(path, secret)

    monkeypatch.setattr(scan, "_scan_content", unreadable)
    report = _report(root)
    assert report["overall"] == "FAIL"
    assert "unreadable file" in _reasons(report)
