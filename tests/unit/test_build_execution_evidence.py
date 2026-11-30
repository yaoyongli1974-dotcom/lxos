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
ATTESTATION_KEY = b"lxos-unit-test-trust-root-key-0123456789"


def _execution(
    tmp: Path, tag: str, *, runner: str, host: str, run_id: str, attest: bool = True
) -> tuple:
    tmp.mkdir(parents=True, exist_ok=True)
    iso = tmp / "live.iso"
    iso.write_bytes(b"ISO-" + uuid.uuid4().hex.encode())
    manifest = tmp / "manifest.json"
    manifest.write_text(json.dumps({"build_id": tag, "packages": []}) + "\n", encoding="utf-8")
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
    if attest:
        doc[bee.ATTESTATION_FIELD] = bee.sign_platform_attestation(doc, key=ATTESTATION_KEY)
    path = tmp / "execution.json"
    bee.write_evidence(doc, path)
    return doc, path, iso, manifest, log


def _compare(a: tuple, b: tuple, **overrides: object) -> tuple:
    kwargs: dict[str, object] = {
        "log_a": a[4],
        "log_b": b[4],
        "iso_a": a[2],
        "iso_b": b[2],
        "manifest_a": a[3],
        "manifest_b": b[3],
        "attestation_key": ATTESTATION_KEY,
    }
    kwargs.update(overrides)
    return bee.compare_evidence(a[0], b[0], **kwargs)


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
        a[0],
        b[0],
        log_a=a[4],
        log_b=b[4],
        iso_a=a[2],
        iso_b=b[2],
        manifest_a=a[3],
        manifest_b=b[3],
        attestation_key=ATTESTATION_KEY,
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
        a[0],
        b[0],
        log_a=a[4],
        log_b=b[4],
        iso_a=a[2],
        iso_b=b[2],
        manifest_a=a[3],
        manifest_b=b[3],
        attestation_key=ATTESTATION_KEY,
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
        a[0],
        b[0],
        log_a=a[4],
        log_b=b[4],
        iso_a=a[2],
        iso_b=b[2],
        manifest_a=a[3],
        manifest_b=b[3],
        attestation_key=ATTESTATION_KEY,
    )
    assert verdict == bee.INDEPENDENCE_FAILED
    assert any(rec.status == "FAIL" for rec in records)


def test_same_nonce_is_rejected(tmp_path: Path) -> None:
    a = _execution(tmp_path / "a", "build-77777777", runner="r1", host="h1", run_id="10")
    b = _execution(tmp_path / "b", "build-88888888", runner="r2", host="h2", run_id="11")
    b[0]["execution_nonce"] = a[0]["execution_nonce"]
    bee.write_evidence(b[0], b[1])
    verdict, records = bee.compare_evidence(
        a[0],
        b[0],
        log_a=a[4],
        log_b=b[4],
        iso_a=a[2],
        iso_b=b[2],
        manifest_a=a[3],
        manifest_b=b[3],
        attestation_key=ATTESTATION_KEY,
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


def test_verification_failure_classification_is_ordered() -> None:
    records = [bee.Record("execution_iso_exists", bee.FAIL, "iso missing")]
    assert (
        bee.classify_verification_failure(records, finalize_rc=9)[0] == bee.FAILURE_BUILD_FINALIZE
    )
    assert bee.classify_verification_failure(records)[0] == bee.FAILURE_EVIDENCE_MISSING
    assert (
        bee.classify_verification_failure(
            [bee.Record("execution_iso_sha256", bee.FAIL, "bad hash")]
        )[0]
        == bee.FAILURE_HASH_MISMATCH
    )
    assert (
        bee.classify_verification_failure([], attestation_status=bee.FAIL)[0]
        == bee.FAILURE_SIGNATURE_INVALID
    )
    assert (
        bee.classify_verification_failure([], attestation_status=bee.NOT_VERIFIED)[0]
        == bee.FAILURE_ATTESTATION_KEY_MISSING
    )
    assert bee.classify_verification_failure([], attestation_status=bee.PASS)[0] == ""


def test_verification_report_records_real_exit_codes(tmp_path: Path) -> None:
    doc, path, iso, manifest, log = _execution(
        tmp_path, "build-verify01", runner="r1", host="h1", run_id="10"
    )
    records = bee.verify_evidence(doc, log_path=log, iso_path=iso, manifest_path=manifest)
    report = bee.build_verification_report(
        doc,
        records,
        finalize_rc=3,
        verify_rc=1,
        attestation_status=bee.PASS,
        attestation_detail="verified",
    )
    assert report["overall"] == "FAIL"
    assert report["finalize_rc"] == 3
    assert report["verify_rc"] == 1
    assert report["failure_code"] == bee.FAILURE_BUILD_FINALIZE
    assert report["attestation_scope"]["does_not_prove"]
    assert len(report["report_sha256"]) == 64


def test_cli_verify_writes_report_and_propagates_finalize_failure(tmp_path: Path) -> None:
    doc, path, iso, manifest, log = _execution(
        tmp_path, "build-verify02", runner="r1", host="h1", run_id="10"
    )
    report_path = tmp_path / "execution-verification.json"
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
            "--finalize-rc",
            "7",
            "--report",
            str(report_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    report = json.loads(report_path.read_text())
    assert report["overall"] == "FAIL"
    assert report["finalize_rc"] == 7
    assert report["failure_code"] == bee.FAILURE_BUILD_FINALIZE


def test_cli_missing_artifact_is_classified(tmp_path: Path) -> None:
    doc, path, iso, manifest, log = _execution(
        tmp_path, "build-verify03", runner="r1", host="h1", run_id="10"
    )
    report_path = tmp_path / "missing-iso-verification.json"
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
            str(tmp_path / "absent.iso"),
            "--manifest",
            str(manifest),
            "--report",
            str(report_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    report = json.loads(report_path.read_text())
    assert report["failure_code"] == bee.FAILURE_EVIDENCE_MISSING
    assert report["overall"] == "FAIL"


def test_cli_commit_mismatch_is_classified(tmp_path: Path) -> None:
    doc, path, iso, manifest, log = _execution(
        tmp_path, "build-verify04", runner="r1", host="h1", run_id="10"
    )
    report_path = tmp_path / "commit-verification.json"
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
            "--expected-commit",
            "f" * 40,
            "--report",
            str(report_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    report = json.loads(report_path.read_text())
    assert report["failure_code"] == bee.FAILURE_COMMIT_MISMATCH


def test_cli_unreadable_evidence_writes_failure_report(tmp_path: Path) -> None:
    report_path = tmp_path / "unreadable-verification.json"
    result = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "verify",
            "--evidence",
            str(tmp_path / "absent.json"),
            "--report",
            str(report_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    report = json.loads(report_path.read_text())
    assert report["failure_code"] == bee.FAILURE_EVIDENCE_MISSING


def test_no_attestation_capability_never_verifies(tmp_path: Path) -> None:
    a = _execution(
        tmp_path / "a",
        "build-aaaa1101",
        runner="runner-1",
        host="host-1",
        run_id="201",
        attest=False,
    )
    b = _execution(
        tmp_path / "b",
        "build-bbbb1102",
        runner="runner-2",
        host="host-2",
        run_id="202",
        attest=False,
    )
    verdict, records = _compare(a, b, attestation_key=None)
    assert verdict == bee.INDEPENDENCE_NOT_VERIFIED
    assert any(
        rec.name == "execution_platform_attestation" and rec.status == "NOT_VERIFIED"
        for rec in records
    )
    assert not any(rec.name == "independent_verified_build" for rec in records)


def test_attested_evidence_without_trust_root_is_not_verified(tmp_path: Path) -> None:
    a = _execution(tmp_path / "a", "build-aaaa1201", runner="runner-1", host="host-1", run_id="211")
    b = _execution(tmp_path / "b", "build-bbbb1202", runner="runner-2", host="host-2", run_id="212")
    verdict, records = _compare(a, b, attestation_key=None)
    assert verdict == bee.INDEPENDENCE_NOT_VERIFIED
    assert any(rec.name == "execution_platform_attestation" for rec in records)


def test_attestation_verifies_and_detects_tampering(tmp_path: Path) -> None:
    doc, _, _, _, _ = _execution(
        tmp_path, "build-aaaa1301", runner="runner-1", host="host-1", run_id="221"
    )
    ok, detail = bee.verify_platform_attestation(doc, key=ATTESTATION_KEY)
    assert ok, detail
    assert bee.attestation_status(doc, key=ATTESTATION_KEY)[0] == "PASS"
    forged = dict(doc)
    forged["runner_id"] = "forged-runner"
    ok, detail = bee.verify_platform_attestation(forged, key=ATTESTATION_KEY)
    assert not ok
    assert "claims" in detail
    assert bee.attestation_status(forged, key=ATTESTATION_KEY)[0] == "FAIL"
    assert bee.attestation_status(doc, key=None)[0] == "NOT_VERIFIED"


def test_forged_runner_attestation_fails(tmp_path: Path) -> None:
    a = _execution(tmp_path / "a", "build-aaaa1401", runner="runner-1", host="host-1", run_id="231")
    b = _execution(tmp_path / "b", "build-bbbb1402", runner="runner-2", host="host-2", run_id="232")
    b[0]["runner_id"] = "forged-runner"
    bee.write_evidence(b[0], b[1])
    verdict, records = _compare(a, b)
    assert verdict == bee.INDEPENDENCE_FAILED
    assert any(
        rec.name == "b_execution_platform_attestation" and rec.status == "FAIL" for rec in records
    )


def test_same_run_id_alone_is_not_independence(tmp_path: Path) -> None:
    a = _execution(tmp_path / "a", "build-aaaa1501", runner="runner-1", host="host-1", run_id="99")
    b = _execution(tmp_path / "b", "build-bbbb1502", runner="runner-2", host="host-2", run_id="99")
    verdict, records = _compare(a, b)
    assert verdict == bee.INDEPENDENCE_NOT_VERIFIED
    assert any(rec.name == "distinct_ci_runs" and rec.status == "NOT_VERIFIED" for rec in records)


def test_same_runner_is_same_host(tmp_path: Path) -> None:
    a = _execution(tmp_path / "a", "build-aaaa1601", runner="shared", host="host-1", run_id="241")
    b = _execution(tmp_path / "b", "build-bbbb1602", runner="shared", host="host-2", run_id="242")
    verdict, records = _compare(a, b)
    assert verdict == bee.SAME_HOST
    assert any(rec.name == "independent_hosts" and rec.status == "PASS" for rec in records)
    assert any(rec.name == "independent_runners" and rec.status == bee.SAME_HOST for rec in records)


def test_copied_log_is_detected(tmp_path: Path) -> None:
    a = _execution(tmp_path / "a", "build-aaaa1701", runner="runner-1", host="host-1", run_id="251")
    b = _execution(tmp_path / "b", "build-bbbb1702", runner="runner-2", host="host-2", run_id="252")
    shutil.copyfile(a[4], b[4])
    verdict, records = _compare(a, b)
    assert verdict == bee.INDEPENDENCE_FAILED
    assert any(rec.name == "b_execution_log_sha256" and rec.status == "FAIL" for rec in records)


def test_copied_manifest_is_detected(tmp_path: Path) -> None:
    a = _execution(tmp_path / "a", "build-aaaa1801", runner="runner-1", host="host-1", run_id="261")
    b = _execution(tmp_path / "b", "build-bbbb1802", runner="runner-2", host="host-2", run_id="262")
    shutil.copyfile(a[3], b[3])
    verdict, records = _compare(a, b)
    assert verdict == bee.INDEPENDENCE_FAILED
    assert any(
        rec.name == "b_execution_manifest_sha256" and rec.status == "FAIL" for rec in records
    )


def test_reused_artifact_path_is_detected(tmp_path: Path) -> None:
    a = _execution(tmp_path / "a", "build-aaaa1901", runner="runner-1", host="host-1", run_id="271")
    b = _execution(tmp_path / "b", "build-bbbb1902", runner="runner-2", host="host-2", run_id="272")
    verdict, records = _compare(a, b, log_b=a[4])
    assert verdict == bee.INDEPENDENCE_FAILED
    assert any(rec.name == "independent_logs" and rec.status == "FAIL" for rec in records)


def test_wrong_expected_commit_fails(tmp_path: Path) -> None:
    a = _execution(tmp_path / "a", "build-aaaa2001", runner="runner-1", host="host-1", run_id="281")
    b = _execution(tmp_path / "b", "build-bbbb2002", runner="runner-2", host="host-2", run_id="282")
    verdict, records = _compare(a, b, expected_commit="f" * 40)
    assert verdict == bee.INDEPENDENCE_FAILED
    assert any(
        rec.name == "b_execution_expected_commit" and rec.status == "FAIL" for rec in records
    )


def test_wrong_expected_build_id_fails(tmp_path: Path) -> None:
    a = _execution(tmp_path / "a", "build-aaaa2101", runner="runner-1", host="host-1", run_id="291")
    b = _execution(tmp_path / "b", "build-bbbb2102", runner="runner-2", host="host-2", run_id="292")
    verdict, records = _compare(a, b, expected_build_id=a[0]["build_id"])
    assert verdict == bee.INDEPENDENCE_FAILED
    assert any(
        rec.name == "b_execution_expected_build_id" and rec.status == "FAIL" for rec in records
    )


def test_missing_file_evidence_is_not_verified(tmp_path: Path) -> None:
    a = _execution(tmp_path / "a", "build-aaaa2201", runner="runner-1", host="host-1", run_id="301")
    b = _execution(tmp_path / "b", "build-bbbb2202", runner="runner-2", host="host-2", run_id="302")
    verdict, records = _compare(
        a,
        b,
        log_a=None,
        log_b=None,
        iso_a=None,
        iso_b=None,
        manifest_a=None,
        manifest_b=None,
    )
    assert verdict == bee.INDEPENDENCE_NOT_VERIFIED
    assert any(
        rec.name == "execution_log_exists" and rec.status == "NOT_VERIFIED" for rec in records
    )


def test_cross_execution_log_mixing_fails(tmp_path: Path) -> None:
    a = _execution(tmp_path / "a", "build-aaaa2301", runner="runner-1", host="host-1", run_id="311")
    b = _execution(tmp_path / "b", "build-bbbb2302", runner="runner-2", host="host-2", run_id="312")
    b[4].write_text(f"build id={b[0]['build_id']}\nbuild id={a[0]['build_id']}\n", encoding="utf-8")
    bee.finalize_execution_evidence(b[0], log_path=b[4], iso_path=b[2], manifest_path=b[3])
    b[0][bee.ATTESTATION_FIELD] = bee.sign_platform_attestation(b[0], key=ATTESTATION_KEY)
    bee.write_evidence(b[0], b[1])
    verdict, records = _compare(a, b)
    assert verdict == bee.INDEPENDENCE_FAILED
    assert any(rec.name == "b_log_b_isolation" and rec.status == "FAIL" for rec in records)


def test_identical_iso_bytes_are_not_copied_evidence(tmp_path: Path) -> None:
    a = _execution(tmp_path / "a", "build-aaaa2401", runner="runner-1", host="host-1", run_id="321")
    b = _execution(tmp_path / "b", "build-bbbb2402", runner="runner-2", host="host-2", run_id="322")
    b[2].write_bytes(a[2].read_bytes())
    bee.finalize_execution_evidence(b[0], log_path=b[4], iso_path=b[2], manifest_path=b[3])
    b[0][bee.ATTESTATION_FIELD] = bee.sign_platform_attestation(b[0], key=ATTESTATION_KEY)
    bee.write_evidence(b[0], b[1])
    verdict, records = _compare(a, b)
    assert verdict == bee.INDEPENDENCE_VERIFIED
    assert any(rec.name == "independent_isos" and rec.status == "PASS" for rec in records)


def test_execution_identity_reports_present_missing_and_invalid(tmp_path: Path) -> None:
    doc, _, _, _, _ = _execution(
        tmp_path, "build-aaaa2501", runner="runner-1", host="host-1", run_id="331"
    )
    identity = bee.execution_identity(doc)
    assert identity["identity_status"] == "PRESENT"
    assert identity["build_id"] == doc["build_id"]
    assert identity["iso_sha256"] == doc["iso_sha256"]
    assert identity["attestation_status"] == "NOT_VERIFIED"
    assert (
        bee.execution_identity(doc, attestation_key=ATTESTATION_KEY)["attestation_status"] == "PASS"
    )
    assert bee.execution_identity({})["identity_status"] == "MISSING"
    broken = dict(doc)
    broken["execution_nonce"] = "not-a-nonce"
    assert bee.execution_identity(broken)["identity_status"] == "INVALID"


def test_cli_finalize_and_verify_with_attestation(tmp_path: Path) -> None:
    key_path = tmp_path / "trust-root.key"
    key_path.write_bytes(ATTESTATION_KEY)
    evidence = tmp_path / "execution.json"
    result = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "init",
            "--build-id",
            "build-aaaa2601",
            "--commit",
            "a" * 40,
            "--source-tree-hash",
            "b" * 64,
            "--build-config-hash",
            "c" * 64,
            "--output",
            str(evidence),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    document = bee.load_evidence(evidence)
    document["build_environment"] = {"host_os": "Debian"}
    document["build_environment_hash"] = bee.canonical_hash(document["build_environment"])
    bee.write_evidence(document, evidence)
    log = tmp_path / "build.log"
    log.write_text("build id=build-aaaa2601\n", encoding="utf-8")
    iso = tmp_path / "live.iso"
    iso.write_bytes(b"ISO-attested")
    manifest = tmp_path / "manifest.json"
    manifest.write_text('{"packages": []}\n', encoding="utf-8")
    finalized = tmp_path / "finalized.json"
    result = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "finalize",
            "--evidence",
            str(evidence),
            "--log",
            str(log),
            "--iso",
            str(iso),
            "--manifest",
            str(manifest),
            "--attestation-key",
            str(key_path),
            "--output",
            str(finalized),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert bee.attestation_status(bee.load_evidence(finalized), key=ATTESTATION_KEY)[0] == "PASS"
    result = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "verify",
            "--evidence",
            str(finalized),
            "--log",
            str(log),
            "--iso",
            str(iso),
            "--manifest",
            str(manifest),
            "--attestation-key",
            str(key_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "PASS execution evidence" in result.stdout


def test_trust_boundaries_are_explicit_and_isolated() -> None:
    boundaries = bee.TRUST_BOUNDARIES
    assert set(boundaries) == {"build_signing", "independent_verification", "release_authorization"}
    assert "LXOS_ATTESTATION_KEY" in boundaries["build_signing"]["key"]
    assert "LXOS_ATTESTATION_VERIFY_KEY" in boundaries["independent_verification"]["key"]
    assert "Environment" in boundaries["release_authorization"]["key"]
    assert all("does_not_prove" in boundary for boundary in boundaries.values())
