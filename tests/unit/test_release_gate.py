"""Unit tests for the unified, fail-closed release gate (LXOS-008 TASK-03)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import release_gate as rg

TOOL = Path(__file__).resolve().parents[2] / "tools" / "release_gate.py"
BASE_IDENTITY: dict[str, str] = {
    "commit": "a" * 40,
    "build_id": "ci-release-gate-test",
    "source_tree_hash": "b" * 64,
    "build_config_hash": "c" * 64,
    "iso_sha256": "d" * 64,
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
    }
    paths: dict[str, Path] = {}
    for name, document in docs.items():
        path = evidence / f"{name}.json"
        _write(path, document)
        paths[name] = path
    return root, paths


def _evaluate(root: Path, paths: dict[str, Path]) -> dict[str, Any]:
    return rg.evaluate_gate(root, paths=paths)  # type: ignore[arg-type]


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
    report = _evaluate(root, paths)
    assert len(report["report_sha256"]) == 64
    result = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "--root",
            str(root),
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
