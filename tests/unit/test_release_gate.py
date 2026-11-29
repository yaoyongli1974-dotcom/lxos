"""Unit tests for the unified, fail-closed release gate."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import release_gate as rg

TOOL = Path(__file__).resolve().parents[2] / "tools" / "release_gate.py"


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


def _fixture(tmp_path: Path) -> tuple[Path, dict[str, Path]]:
    root = tmp_path / "repo"
    root.mkdir()
    evidence = tmp_path / "evidence"
    evidence.mkdir()
    _git("init", "-q", cwd=root)
    _git("config", "user.email", "test@example.invalid", cwd=root)
    _git("config", "user.name", "Test", cwd=root)
    _git("commit", "-q", "--allow-empty", "-m", "base", cwd=root)
    docs = {
        "identity": {"build_type": "trusted", "source_dirty": False, "schema_version": 2},
        "binding": {"overall": "PASS", "failed_checks": [], "unverified_checks": []},
        "ci_summary": {"final_status": "PASS", "ci_environment": {"GITHUB_RUN_ID": "12345"}},
        "state_report": {"overall": "PASS", "problems": []},
        "apt": {"overall": "PASS"},
        "runtime": {"overall": "PASS"},
        "chinese": {"overall": "PASS"},
        "repro": {
            "verdict": "FUNCTIONALLY_REPRODUCIBLE",
            "checks": [
                {"name": "independent_execution", "detail": "independence=INDEPENDENCE_VERIFIED"}
            ],
        },
    }
    paths: dict[str, Path] = {}
    for name, document in docs.items():
        path = evidence / f"{name}.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        paths[name] = path
    return root, paths


def _evaluate(tmp_path: Path, paths: dict[str, Path]) -> dict:
    return rg.evaluate_gate(tmp_path, paths=paths)  # type: ignore[arg-type]


def test_all_pass_is_release_ready(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    assert _evaluate(root, paths)["overall"] == rg.RELEASE_READY


def test_binding_failure_blocks_release(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    doc = json.loads(paths["binding"].read_text())
    doc["overall"] = "FAIL"
    doc["failed_checks"] = ["iso_sha256"]
    paths["binding"].write_text(json.dumps(doc), encoding="utf-8")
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
    doc = json.loads(paths["repro"].read_text())
    doc["checks"][0]["detail"] = "independence=SAME_HOST"
    paths["repro"].write_text(json.dumps(doc), encoding="utf-8")
    result = _evaluate(root, paths)
    assert result["overall"] == rg.RELEASE_NOT_VERIFIED
    assert "release.independence" in result["unverified_checks"]


def test_not_reproducible_blocks_release(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    doc = json.loads(paths["repro"].read_text())
    doc["verdict"] = "NOT_REPRODUCIBLE"
    paths["repro"].write_text(json.dumps(doc), encoding="utf-8")
    assert _evaluate(root, paths)["overall"] == rg.RELEASE_BLOCKED


def test_chinese_not_verified_stays_not_verified(tmp_path: Path) -> None:
    root, paths = _fixture(tmp_path)
    doc = json.loads(paths["chinese"].read_text())
    doc["overall"] = "NOT VERIFIED"
    paths["chinese"].write_text(json.dumps(doc), encoding="utf-8")
    assert _evaluate(root, paths)["overall"] == rg.RELEASE_NOT_VERIFIED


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
