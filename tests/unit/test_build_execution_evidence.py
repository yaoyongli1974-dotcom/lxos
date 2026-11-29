"""Unit tests for build execution evidence and independence boundaries."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import build_execution_evidence as bee

TOOL = Path(__file__).resolve().parents[2] / "tools" / "build_execution_evidence.py"


def _execution(tmp: Path, tag: str, *, runner: str, host: str, run_id: str) -> tuple:
    tmp.mkdir(parents=True, exist_ok=True)
    iso = tmp / "live.iso"
    iso.write_bytes(b"ISO-" + uuid.uuid4().hex.encode())
    manifest = tmp / "manifest.json"
    manifest.write_text('{"packages": []}\n', encoding="utf-8")
    log = tmp / "build.log"
    log.write_text(f"build id={tag}\nsuccess\n", encoding="utf-8")
    doc = bee.new_execution_evidence(
        build_id=tag,
        source_commit="a" * 40,
        source_tree_hash="b" * 64,
        build_config_hash="c" * 64,
        build_environment={"host_os": "Debian", "epoch": 0},
        ci_environment={
            "run_id": run_id,
            "run_attempt": "1",
            "provider": "github-actions",
            "runner": runner,
            "job": f"job-{run_id}",
        },
        runner_id=runner,
        host_id=host,
    )
    bee.finalize_execution_evidence(doc, log_path=log, iso_path=iso, manifest_path=manifest)
    path = tmp / "execution.json"
    bee.write_evidence(doc, path)
    return doc, path, iso, manifest, log


def test_nonces_and_execution_ids_are_unique(tmp_path: Path) -> None:
    kwargs = dict(
        source_commit="a" * 40,
        source_tree_hash="b" * 64,
        build_config_hash="c" * 64,
        build_environment={"host_os": "Debian"},
    )
    first = bee.new_execution_evidence(build_id="build-one-0001", **kwargs)
    second = bee.new_execution_evidence(build_id="build-two-0002", **kwargs)
    assert first["execution_nonce"] != second["execution_nonce"]
    assert first["execution_id"] != second["execution_id"]
    assert len(first["execution_nonce"]) == 64


def test_verification_recomputes_hashes(tmp_path: Path) -> None:
    doc, path, iso, manifest, log = _execution(
        tmp_path, "build-aaaaaaa1", runner="r1", host="h1", run_id="10"
    )
    loaded = bee.load_evidence(path)
    records = bee.verify_evidence(
        loaded, log_path=log, iso_path=iso, manifest_path=manifest, expected_commit="a" * 40
    )
    assert all(rec.status == "PASS" for rec in records if rec.name != "execution_signature")
    assert any(
        rec.name == "execution_signature" and rec.status == "NOT_VERIFIED" for rec in records
    )


def test_tampered_log_hash_fails(tmp_path: Path) -> None:
    doc, path, iso, manifest, log = _execution(
        tmp_path, "build-bbbbbbb2", runner="r1", host="h1", run_id="10"
    )
    log.write_text("different content\n", encoding="utf-8")
    records = bee.verify_evidence(doc, log_path=log, iso_path=iso, manifest_path=manifest)
    assert any(rec.name == "execution_log_sha256" and rec.status == "FAIL" for rec in records)


def test_log_without_build_id_fails(tmp_path: Path) -> None:
    doc, path, iso, manifest, log = _execution(
        tmp_path, "build-ccccccc3", runner="r1", host="h1", run_id="10"
    )
    log.write_text("no build id here\n", encoding="utf-8")
    records = bee.verify_evidence(doc, log_path=log, iso_path=iso, manifest_path=manifest)
    assert any(rec.name == "execution_log_build_id" and rec.status == "FAIL" for rec in records)


def test_two_runners_are_independent(tmp_path: Path) -> None:
    a = _execution(tmp_path / "a", "build-11111111", runner="runner-1", host="host-1", run_id="101")
    b = _execution(tmp_path / "b", "build-22222222", runner="runner-2", host="host-2", run_id="102")
    verdict, records = bee.compare_evidence(
        a[0], b[0], log_a=a[4], log_b=b[4], iso_a=a[2], iso_b=b[2], manifest_a=a[3], manifest_b=b[3]
    )
    assert verdict == bee.INDEPENDENCE_VERIFIED
    assert all(rec.status != "FAIL" for rec in records)


def test_same_host_is_reported_as_same_host(tmp_path: Path) -> None:
    a = _execution(
        tmp_path / "a", "build-33333333", runner="runner-1", host="shared-host", run_id="101"
    )
    b = _execution(
        tmp_path / "b", "build-44444444", runner="runner-2", host="shared-host", run_id="102"
    )
    verdict, records = bee.compare_evidence(
        a[0], b[0], log_a=a[4], log_b=b[4], iso_a=a[2], iso_b=b[2], manifest_a=a[3], manifest_b=b[3]
    )
    assert verdict == bee.SAME_HOST
    assert any(
        rec.name == "independence_boundary" and rec.status == bee.SAME_HOST for rec in records
    )


def test_copied_iso_with_same_execution_fails(tmp_path: Path) -> None:
    a = _execution(tmp_path / "a", "build-55555555", runner="r1", host="h1", run_id="10")
    b = _execution(tmp_path / "b", "build-66666666", runner="r2", host="h2", run_id="11")
    shutil.copyfile(a[2], b[2])  # second "build" reuses the first ISO
    verdict, records = bee.compare_evidence(
        a[0], b[0], log_a=a[4], log_b=b[4], iso_a=a[2], iso_b=b[2], manifest_a=a[3], manifest_b=b[3]
    )
    assert verdict == bee.INDEPENDENCE_FAILED
    assert any(rec.status == "FAIL" for rec in records)


def test_same_nonce_is_rejected(tmp_path: Path) -> None:
    a = _execution(tmp_path / "a", "build-77777777", runner="r1", host="h1", run_id="10")
    b = _execution(tmp_path / "b", "build-88888888", runner="r2", host="h2", run_id="11")
    b[0]["execution_nonce"] = a[0]["execution_nonce"]
    bee.write_evidence(b[0], b[1])
    verdict, records = bee.compare_evidence(
        a[0], b[0], log_a=a[4], log_b=b[4], iso_a=a[2], iso_b=b[2], manifest_a=a[3], manifest_b=b[3]
    )
    assert verdict == bee.INDEPENDENCE_FAILED
    assert any(rec.name == "independent_nonces" and rec.status == "FAIL" for rec in records)


def test_cli_verify(tmp_path: Path) -> None:
    doc, path, iso, manifest, log = _execution(
        tmp_path, "build-99999999", runner="r1", host="h1", run_id="10"
    )
    result = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "verify",
            "--evidence",
            str(path),
            "--log",
            str(log),
            "--iso",
            str(iso),
            "--manifest",
            str(manifest),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "PASS execution evidence" in result.stdout


def test_report_never_contains_secrets(tmp_path: Path) -> None:
    doc, path, iso, manifest, log = _execution(
        tmp_path, "build-abcdef01", runner="r1", host="h1", run_id="10"
    )
    report = json.loads(path.read_text())
    dumped = json.dumps(report)
    assert "token" not in dumped.lower()
    assert "secret" not in dumped.lower()
