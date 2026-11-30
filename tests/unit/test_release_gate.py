"""Unit tests for the unified, fail-closed release gate (LXOS-008 TASK-03)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import build_execution_evidence as bee
import release_gate as rg

TOOL = Path(__file__).resolve().parents[2] / "tools" / "release_gate.py"
TEST_KEY = b"lxos-009-trust-root-key-for-unit-tests-0123456789"
ISO_BYTES = b"LXOS-010-ISO-FOR-GATE-TESTS"
ISO_SHA = hashlib.sha256(ISO_BYTES).hexdigest()
BASE_IDENTITY: dict[str, str] = {
    "commit": "a" * 40,
    "build_id": "ci-release-gate-test",
    "source_tree_hash": "b" * 64,
    "build_config_hash": "c" * 64,
    "iso_sha256": ISO_SHA,
    "manifest_sha256": "e" * 64,
    "identity_sha256": "f" * 64,
    "ci_run_id": "12345",
    "ci_run_attempt": "1",
    "workflow": "iso-build",
}


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _hash(document: dict[str, Any]) -> str:
    payload = {k: v for k, v in document.items() if k != "report_sha256"}
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
    ).hexdigest()


def _write(path: Path, document: dict[str, Any]) -> None:
    document["report_sha256"] = _hash(document)
    path.write_text(json.dumps(document), encoding="utf-8")


def _execution_doc() -> dict[str, Any]:
    document = bee.new_execution_evidence(
        build_id=BASE_IDENTITY["build_id"],
        source_commit=BASE_IDENTITY["commit"],
        source_tree_hash=BASE_IDENTITY["source_tree_hash"],
        build_config_hash=BASE_IDENTITY["build_config_hash"],
        build_environment={"host_os": "Linux", "target_architecture": "amd64"},
        ci_environment={
            "provider": "github-actions",
            "runner": "runner-1",
            "job": "job-1",
            "workflow": "iso-build",
            "run_id": BASE_IDENTITY["ci_run_id"],
            "run_attempt": BASE_IDENTITY["ci_run_attempt"],
        },
    )
    document.update(
        {
            "build_log_sha256": "1" * 64,
            "iso_sha256": BASE_IDENTITY["iso_sha256"],
            "manifest_sha256": BASE_IDENTITY["manifest_sha256"],
            "finished_at_utc": "2026-11-30T00:00:00Z",
            "exit_code": 0,
            "status": "PASS",
            "signature_verification": "PASS",
        }
    )
    document["platform_attestation"] = bee.sign_platform_attestation(document, key=TEST_KEY)
    return document


def _fixture(tmp_path: Path) -> tuple[Path, dict[str, Path]]:
    root = tmp_path / "repo"
    root.mkdir()
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    _git("init", "-q", cwd=root)
    _git("config", "user.email", "test@example.invalid", cwd=root)
    _git("config", "user.name", "Test", cwd=root)
    _git("commit", "-q", "--allow-empty", "-m", "base", cwd=root)
    docs: dict[str, dict[str, Any]] = {
        "identity": {
            **BASE_IDENTITY,
            "schema_version": 3,
            "build_type": "trusted",
            "source_dirty": False,
            "input_manifest_sha256": "9" * 64,
        },
        "binding": {
            **BASE_IDENTITY,
            "overall": "PASS",
            "failed_checks": [],
            "unverified_checks": [],
        },
        "ci_summary": {
            **BASE_IDENTITY,
            "final_status": "PASS",
            "ci_environment": {
                "GITHUB_RUN_ID": "12345",
                "GITHUB_RUN_ATTEMPT": "1",
                "GITHUB_WORKFLOW": "iso-build",
            },
        },
        "state_report": {**BASE_IDENTITY, "overall": "PASS", "problems": []},
        "apt": {**BASE_IDENTITY, "overall": "PASS"},
        "runtime": {**BASE_IDENTITY, "overall": "PASS"},
        "chinese": {**BASE_IDENTITY, "overall": "PASS"},
        "repro": {
            **BASE_IDENTITY,
            "verdict": "FUNCTIONALLY_REPRODUCIBLE",
            "checks": [
                {"name": "independent_execution", "detail": "independence=INDEPENDENCE_VERIFIED"}
            ],
        },
        "execution": _execution_doc(),
        "execution_verification": {
            **BASE_IDENTITY,
            "overall": "PASS",
            "finalize_rc": 0,
            "verify_rc": 0,
            "failure_code": "",
            "failure_reason": "",
            "failed_checks": [],
            "attestation_status": "PASS",
            "attestation_detail": "verified by test trust root",
        },
    }
    paths: dict[str, Path] = {}
    for name, document in docs.items():
        path = evidence / f"{name}.json"
        _write(path, document)
        paths[name] = path
    iso = evidence / "live.iso"
    iso.write_bytes(ISO_BYTES)
    paths["iso"] = iso
    return root, paths


def _replace_commit(node: Any, old: str, new: str) -> None:
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(value, str) and value == old:
                node[key] = new
            else:
                _replace_commit(value, old, new)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            if isinstance(value, str) and value == old:
                node[index] = new
            else:
                _replace_commit(value, old, new)


def _rebind_paths(paths: dict[str, Path], commit: str) -> None:
    """Bind a fixture to a real git HEAD so isolated worktree checks can pass."""
    for path in paths.values():
        if path.suffix != ".json":
            continue
        document = _load(path)
        _replace_commit(document, BASE_IDENTITY["commit"], commit)
        if "platform_attestation" in document:
            document["platform_attestation"] = bee.sign_platform_attestation(document, key=TEST_KEY)
        _write(path, document)


def _worktree(
    root: Path, tmp_path: Path, *, name: str = "wt", rev: str = "HEAD"
) -> tuple[Path, str]:
    worktree = tmp_path / name
    _git("worktree", "add", "--detach", str(worktree), rev, cwd=root)
    head = subprocess.run(
        ["git", "-C", str(worktree), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return worktree, head


def _evaluate(
    root: Path, paths: dict[str, Path], *, key: bytes | None = TEST_KEY
) -> dict[str, Any]:
    return rg.evaluate_gate(  # type: ignore[arg-type]
        root,
        paths=paths,
        attestation_key=key,
        expected_commit=BASE_IDENTITY["commit"],
        expected_workflow=BASE_IDENTITY["workflow"],
    )


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _mutate(path: Path, **changes: object) -> None:
    document = _load(path)
    document.update(changes)
    _write(path, document)


def test_all_pass_is_release_ready(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    assert _evaluate(root, paths)["overall"] == rg.RELEASE_READY


def test_binding_failure_blocks_release(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    _mutate(paths["binding"], overall="FAIL", failed_checks=["iso_sha256"])
    result = _evaluate(root, paths)
    assert result["overall"] == rg.RELEASE_BLOCKED
    assert "release.binding" in result["blocked_checks"]


def test_missing_reproducibility_is_not_verified(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    del paths["repro"]
    result = _evaluate(root, paths)
    assert result["overall"] == rg.RELEASE_NOT_VERIFIED
    assert "release.repro" in result["unverified_checks"]


def test_same_host_is_not_independent(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    document = _load(paths["repro"])
    document["checks"][0]["detail"] = "independence=SAME_HOST"
    _write(paths["repro"], document)
    result = _evaluate(root, paths)
    assert result["overall"] == rg.RELEASE_NOT_VERIFIED
    assert "release.independence" in result["unverified_checks"]


def test_not_reproducible_blocks_release(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    _mutate(paths["repro"], verdict="NOT_REPRODUCIBLE")
    assert _evaluate(root, paths)["overall"] == rg.RELEASE_BLOCKED


def test_chinese_not_verified_stays_not_verified(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    _mutate(paths["chinese"], overall="NOT VERIFIED")
    assert _evaluate(root, paths)["overall"] == rg.RELEASE_NOT_VERIFIED


@pytest.mark.parametrize("status", ["FAIL", "TIMEOUT", "BLOCKED", "INVALID_EVIDENCE"])
def test_runtime_decisive_failures_block_release(tmp_path: Path, status: str) -> None:
    root, paths = _fixture(tmp_path)
    _mutate(paths["runtime"], overall=status)
    result = _evaluate(root, paths)
    assert result["overall"] == rg.RELEASE_BLOCKED
    assert "release.runtime" in result["blocked_checks"]


@pytest.mark.parametrize("status", ["FAIL", "TIMEOUT", "BLOCKED", "INVALID_EVIDENCE"])
def test_chinese_decisive_failures_block_release(tmp_path: Path, status: str) -> None:
    root, paths = _fixture(tmp_path)
    _mutate(paths["chinese"], overall=status)
    result = _evaluate(root, paths)
    assert result["overall"] == rg.RELEASE_BLOCKED
    assert "release.chinese" in result["blocked_checks"]


def test_cross_evidence_commit_mismatch_blocks_release(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    _mutate(paths["binding"], commit="f" * 40)
    result = _evaluate(root, paths)
    assert result["overall"] == rg.RELEASE_BLOCKED
    assert "release.evidence_identity.binding.commit" in result["blocked_checks"]


def test_cross_evidence_build_id_mismatch_blocks_release(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    _mutate(paths["runtime"], build_id="another-build")
    result = _evaluate(root, paths)
    assert "release.evidence_identity.runtime.build_id" in result["blocked_checks"]


def test_cross_evidence_iso_hash_mismatch_blocks_release(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    _mutate(paths["apt"], iso_sha256="0" * 64)
    result = _evaluate(root, paths)
    assert "release.evidence_identity.apt.iso_sha256" in result["blocked_checks"]


def test_ci_run_attempt_mismatch_blocks_release(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    _mutate(paths["ci_summary"], ci_run_attempt="2")
    result = _evaluate(root, paths)
    assert "release.evidence_identity.ci_summary.ci_run_attempt" in result["blocked_checks"]


def test_workflow_identity_mismatch_blocks_release(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    _mutate(paths["state_report"], workflow="other-workflow")
    result = _evaluate(root, paths)
    assert "release.evidence_identity.state_report.workflow" in result["blocked_checks"]


def test_missing_identity_field_stays_not_verified(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    document = _load(paths["runtime"])
    del document["iso_sha256"]
    _write(paths["runtime"], document)
    result = _evaluate(root, paths)
    assert result["overall"] == rg.RELEASE_NOT_VERIFIED
    assert "release.evidence_identity.runtime.missing" in result["unverified_checks"]
    assert not any("release.runtime" in key for key in result["blocked_checks"])


def test_tampered_evidence_hash_blocks_release(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    document = _load(paths["chinese"])
    document["detail"] = "tampered after signing"
    paths["chinese"].write_text(json.dumps(document), encoding="utf-8")
    result = _evaluate(root, paths)
    assert result["overall"] == rg.RELEASE_BLOCKED
    assert "release.evidence_hash.chinese" in result["blocked_checks"]


def test_legacy_identity_is_not_upgraded_to_ready(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    document = _load(paths["identity"])
    document["schema_version"] = 2
    del document["input_manifest_sha256"]
    _write(paths["identity"], document)
    result = _evaluate(root, paths)
    assert result["overall"] == rg.RELEASE_NOT_VERIFIED
    assert "release.identity" in result["unverified_checks"]


def test_dirty_worktree_blocks_release(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    (root / "uncommitted.txt").write_text("new file\n", encoding="utf-8")
    result = _evaluate(root, paths)
    assert result["overall"] == rg.RELEASE_BLOCKED
    assert "release.worktree" in result["blocked_checks"]


def test_report_hash_and_cli(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    key_file = tmp_path / "verify.key"
    key_file.write_bytes(TEST_KEY)
    key_file.chmod(0o600)
    report = _evaluate(root, paths)
    assert len(report["report_sha256"]) == 64
    result = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "--root",
            str(root),
            "--attestation-key",
            str(key_file),
            "--expected-commit",
            BASE_IDENTITY["commit"],
            "--expected-workflow",
            BASE_IDENTITY["workflow"],
            "--output",
            str(root / "gate.json"),
            *[
                flag
                for key, path in paths.items()
                for flag in (f"--{key.replace('_', '-')}", str(path))
            ],
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads((root / "gate.json").read_text())["overall"] == rg.RELEASE_READY


def test_no_fake_pass_when_identity_missing(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    del paths["identity"]
    result = _evaluate(root, paths)
    assert result["overall"] == rg.RELEASE_NOT_VERIFIED
    assert not any(
        c["status"] == "PASS" for c in result["checks"] if c["check_id"] == "release.identity"
    )


def test_expected_commit_mismatch_blocks_release(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    result = rg.evaluate_gate(  # type: ignore[arg-type]
        root,
        paths=paths,
        attestation_key=TEST_KEY,
        expected_commit="b" * 40,
        expected_workflow=BASE_IDENTITY["workflow"],
    )
    assert result["overall"] == rg.RELEASE_BLOCKED
    assert "release.expected_commit" in result["blocked_checks"]


def test_expected_workflow_mismatch_blocks_release(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    result = rg.evaluate_gate(  # type: ignore[arg-type]
        root,
        paths=paths,
        attestation_key=TEST_KEY,
        expected_commit=BASE_IDENTITY["commit"],
        expected_workflow="untrusted-workflow",
    )
    assert result["overall"] == rg.RELEASE_BLOCKED
    assert "release.expected_workflow" in result["blocked_checks"]


def test_iso_hash_recomputed_from_real_bytes(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    paths["iso"].write_bytes(b"tampered ISO")
    result = _evaluate(root, paths)
    assert result["overall"] == rg.RELEASE_BLOCKED
    assert "release.iso_hash" in result["blocked_checks"]


def test_missing_expected_context_stays_not_verified(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    result = rg.evaluate_gate(root, paths=paths, attestation_key=TEST_KEY)  # type: ignore[arg-type]
    assert result["overall"] == rg.RELEASE_NOT_VERIFIED
    assert "release.expected_commit" in result["unverified_checks"]
    assert "release.expected_workflow" in result["unverified_checks"]


def test_trust_boundaries_are_explicit(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    report = _evaluate(root, paths)
    boundaries = report["trust_boundaries"]
    assert set(boundaries) == {"build_signing", "independent_verification", "release_authorization"}
    assert "LXOS_ATTESTATION_VERIFY_KEY" in boundaries["independent_verification"]["key"]


# --- LXOS-009 TASK-2/TASK-3: hard blocking and trust-root isolation ---


def test_no_independent_key_stays_not_verified(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    result = _evaluate(root, paths, key=None)
    assert result["overall"] == rg.RELEASE_NOT_VERIFIED
    assert "release.attestation" in result["unverified_checks"]


def test_key_missing_code_is_not_a_hard_failure(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    _mutate(
        paths["execution_verification"],
        failure_code=bee.FAILURE_ATTESTATION_KEY_MISSING,
    )
    result = _evaluate(root, paths, key=None)
    assert result["overall"] == rg.RELEASE_NOT_VERIFIED
    assert "release.execution_verification" not in result["blocked_checks"]


def test_wrong_independent_key_blocks_release(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    result = _evaluate(root, paths, key=b"a-different-trust-root-key-0123456789")
    assert result["overall"] == rg.RELEASE_BLOCKED
    assert "release.attestation" in result["blocked_checks"]


def test_tampered_attestation_claim_blocks_release(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    document = _load(paths["execution"])
    document["platform_attestation"]["claims"]["iso_sha256"] = "0" * 64
    _write(paths["execution"], document)
    result = _evaluate(root, paths)
    assert result["overall"] == rg.RELEASE_BLOCKED
    assert "release.attestation" in result["blocked_checks"]


def test_missing_execution_verification_stays_not_verified(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    del paths["execution_verification"]
    result = _evaluate(root, paths)
    assert result["overall"] == rg.RELEASE_NOT_VERIFIED
    assert "release.execution_verification" in result["unverified_checks"]


@pytest.mark.parametrize("field", ["finalize_rc", "verify_rc"])
def test_nonzero_exit_code_blocks_release(tmp_path: Path, field: str) -> None:
    root, paths = _fixture(tmp_path)
    _mutate(paths["execution_verification"], **{field: 1})
    result = _evaluate(root, paths)
    assert result["overall"] == rg.RELEASE_BLOCKED
    assert "release.execution_verification" in result["blocked_checks"]


def test_unreadable_verification_key_blocks_release(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    result = rg.evaluate_gate(  # type: ignore[arg-type]
        root,
        paths=paths,
        attestation_key=TEST_KEY,
        attestation_key_problem="verification key could not be read",
    )
    assert result["overall"] == rg.RELEASE_BLOCKED
    assert "release.attestation_key" in result["blocked_checks"]


def test_attestation_scope_is_explicitly_disclosed(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    result = _evaluate(root, paths)
    scope = result["attestation_scope"]
    assert scope["proves"]
    assert scope["does_not_prove"]


# --- LXOS-012 TASK-1: explicit isolated worktree verification ---


def test_isolated_worktree_reaches_ready(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    worktree, head = _worktree(root, tmp_path)
    _rebind_paths(paths, head)
    report = rg.evaluate_gate(  # type: ignore[arg-type]
        root,
        paths=paths,
        attestation_key=TEST_KEY,
        expected_commit=head,
        expected_workflow=BASE_IDENTITY["workflow"],
        verification_root=worktree,
        worktree_expectation=rg.WORKTREE_ISOLATED,
    )
    assert report["overall"] == rg.RELEASE_READY
    assert report["worktree_expectation"] == rg.WORKTREE_ISOLATED
    assert report["verification_head"] == head
    assert any(
        check["check_id"] == "release.worktree" and check["status"] == rg.PASS
        for check in report["checks"]
    )


def test_isolated_dirty_worktree_blocks(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    worktree, head = _worktree(root, tmp_path)
    _rebind_paths(paths, head)
    (worktree / "uncommitted.txt").write_text("new file\n", encoding="utf-8")
    report = rg.evaluate_gate(  # type: ignore[arg-type]
        root,
        paths=paths,
        attestation_key=TEST_KEY,
        expected_commit=head,
        expected_workflow=BASE_IDENTITY["workflow"],
        verification_root=worktree,
        worktree_expectation=rg.WORKTREE_ISOLATED,
    )
    assert report["overall"] == rg.RELEASE_BLOCKED
    assert "release.worktree" in report["blocked_checks"]


def test_isolated_worktree_without_git_metadata_is_not_verified(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    plain_directory = tmp_path / "plain-directory"
    plain_directory.mkdir()
    report = rg.evaluate_gate(  # type: ignore[arg-type]
        root,
        paths=paths,
        attestation_key=TEST_KEY,
        expected_commit=BASE_IDENTITY["commit"],
        expected_workflow=BASE_IDENTITY["workflow"],
        verification_root=plain_directory,
        worktree_expectation=rg.WORKTREE_ISOLATED,
    )
    assert report["overall"] == rg.RELEASE_NOT_VERIFIED
    assert "release.worktree" in report["unverified_checks"]


def test_isolated_worktree_at_wrong_commit_blocks(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    _git("commit", "-q", "--allow-empty", "-m", "second", cwd=root)
    head = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    worktree, worktree_head = _worktree(root, tmp_path, rev="HEAD~1")
    _rebind_paths(paths, head)
    assert worktree_head != head
    report = rg.evaluate_gate(  # type: ignore[arg-type]
        root,
        paths=paths,
        attestation_key=TEST_KEY,
        expected_commit=head,
        expected_workflow=BASE_IDENTITY["workflow"],
        verification_root=worktree,
        worktree_expectation=rg.WORKTREE_ISOLATED,
    )
    assert report["overall"] == rg.RELEASE_BLOCKED
    assert "release.worktree" in report["blocked_checks"]


def test_isolated_expectation_requires_verification_root(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    report = rg.evaluate_gate(  # type: ignore[arg-type]
        root,
        paths=paths,
        attestation_key=TEST_KEY,
        expected_commit=BASE_IDENTITY["commit"],
        expected_workflow=BASE_IDENTITY["workflow"],
        worktree_expectation=rg.WORKTREE_ISOLATED,
    )
    assert report["overall"] == rg.RELEASE_BLOCKED
    assert "release.worktree" in report["blocked_checks"]


def test_unsupported_worktree_expectation_blocks(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    report = rg.evaluate_gate(  # type: ignore[arg-type]
        root,
        paths=paths,
        attestation_key=TEST_KEY,
        expected_commit=BASE_IDENTITY["commit"],
        expected_workflow=BASE_IDENTITY["workflow"],
        worktree_expectation="bypass",
    )
    assert report["overall"] == rg.RELEASE_BLOCKED
    assert "release.worktree" in report["blocked_checks"]


def test_auto_mode_keeps_original_root_check(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    worktree, _head = _worktree(root, tmp_path)
    (worktree / "uncommitted.txt").write_text("new file\n", encoding="utf-8")
    report = rg.evaluate_gate(  # type: ignore[arg-type]
        root,
        paths=paths,
        attestation_key=TEST_KEY,
        expected_commit=BASE_IDENTITY["commit"],
        expected_workflow=BASE_IDENTITY["workflow"],
        verification_root=worktree,
        worktree_expectation=rg.WORKTREE_AUTO,
    )
    assert report["overall"] == rg.RELEASE_READY
    assert report["verification_root"] == str(worktree)
    assert report["verification_head"] == ""


def test_cli_isolated_worktree_reaches_ready(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    worktree, head = _worktree(root, tmp_path)
    _rebind_paths(paths, head)
    key_file = tmp_path / "verify.key"
    key_file.write_bytes(TEST_KEY)
    key_file.chmod(0o600)
    output = tmp_path / "isolated-gate.json"
    result = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "--root",
            str(worktree),
            "--verification-root",
            str(worktree),
            "--worktree-expectation",
            rg.WORKTREE_ISOLATED,
            "--attestation-key",
            str(key_file),
            "--expected-commit",
            head,
            "--expected-workflow",
            BASE_IDENTITY["workflow"],
            "--output",
            str(output),
            *[
                flag
                for key, path in paths.items()
                for flag in (f"--{key.replace('_', '-')}", str(path))
            ],
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    report = _load(output)
    assert report["overall"] == rg.RELEASE_READY
    assert report["verification_head"] == head


def test_cli_without_explicit_iso_stays_not_verified(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    key_file = tmp_path / "verify.key"
    key_file.write_bytes(TEST_KEY)
    key_file.chmod(0o600)
    output = tmp_path / "no-iso-gate.json"
    result = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "--root",
            str(root),
            "--attestation-key",
            str(key_file),
            "--expected-commit",
            BASE_IDENTITY["commit"],
            "--expected-workflow",
            BASE_IDENTITY["workflow"],
            "--output",
            str(output),
            *[
                flag
                for key, path in paths.items()
                if key != "iso"
                for flag in (f"--{key.replace('_', '-')}", str(path))
            ],
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    report = _load(output)
    assert report["overall"] == rg.RELEASE_NOT_VERIFIED
    assert "release.iso_hash" in report["unverified_checks"]
