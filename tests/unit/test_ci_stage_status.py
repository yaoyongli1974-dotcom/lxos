# SPDX-License-Identifier: MIT
"""Unit tests for evidence-based CI stage status reporting."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import ci_stage_status as cs
from boot_status import BLOCKED, FAIL, NOT_VERIFIED, PASS, SKIP

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL = REPO_ROOT / "tools" / "ci_stage_status.py"


def test_stage_round_trip(tmp_path: Path) -> None:
    output = tmp_path / "stage-YAML_VALID.json"
    document = cs.write_stage(
        "YAML_VALID",
        PASS,
        "yaml.safe_load",
        output,
        evidence=["workflow.yml"],
        details="parsed",
        commit="abc123",
    )
    assert document["status"] == PASS
    assert output.is_file()
    loaded = cs.load_stages(tmp_path)
    assert loaded["YAML_VALID"]["status"] == PASS
    assert loaded["YAML_VALID"]["evidence_file"] == str(output)


def test_successful_job_without_evidence_is_not_verified() -> None:
    assert cs.status_from_action_result("success") == NOT_VERIFIED
    assert cs.status_from_action_result("failure") == FAIL
    assert cs.status_from_action_result("skipped") == SKIP
    assert cs.status_from_action_result("cancelled") == SKIP
    assert cs.stage_status("missing", {}, {"missing": "success"}) == NOT_VERIFIED


def test_final_status_never_promotes_unsuccessful_stages() -> None:
    required = ["a", "b"]
    assert cs.final_status({"a": PASS, "b": PASS}, required) == PASS
    assert cs.final_status({"a": PASS, "b": NOT_VERIFIED}, required) == cs.CONDITIONAL
    assert cs.final_status({"a": PASS, "b": BLOCKED}, required) == BLOCKED
    assert cs.final_status({"a": FAIL, "b": BLOCKED}, required) == FAIL


def test_summary_records_evidence_files(tmp_path: Path) -> None:
    cs.write_stage("a", PASS, "m", tmp_path / "stage-a.json", evidence=["log"])
    output = tmp_path / "summary.json"
    markdown = tmp_path / "summary.md"
    document = cs.summarise(cs.load_stages(tmp_path), {}, ["a", "b"], output, markdown=markdown)
    assert document["final_status"] == cs.CONDITIONAL
    assert document["stages"]["b"] == NOT_VERIFIED
    assert "stage-a.json" in document["stage_evidence"]["a"]
    assert markdown.is_file()
    assert "NOT_VERIFIED" in markdown.read_text(encoding="utf-8")


def test_parse_results_rejects_malformed_values() -> None:
    assert cs.parse_results(["a=success", "b=failure"]) == {
        "a": "success",
        "b": "failure",
    }
    try:
        cs.parse_results(["broken"])
    except ValueError:
        pass
    else:
        raise AssertionError("malformed --result must be rejected")


def test_cli_rejects_invalid_status(tmp_path: Path) -> None:
    result = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "stage",
            "--stage",
            "a",
            "--status",
            "PASS_WITHOUT_EVIDENCE",
            "--method",
            "m",
            "--output",
            str(tmp_path / "stage-a.json"),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 4
    assert "ERROR" in result.stderr


def test_cli_summary_writes_json(tmp_path: Path) -> None:
    stage = tmp_path / "stage-a.json"
    cs.write_stage("a", PASS, "m", stage)
    summary = tmp_path / "summary.json"
    result = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "summary",
            "--search-dir",
            str(tmp_path),
            "--required",
            "a",
            "--output",
            str(summary),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(summary.read_text(encoding="utf-8"))["final_status"] == PASS


def test_malformed_stage_file_is_a_failure(tmp_path: Path) -> None:
    (tmp_path / "stage-a.json").write_text("{not json", encoding="utf-8")
    stages = cs.load_stages(tmp_path)
    assert stages["stage_evidence_integrity"]["status"] == FAIL
    assert stages["stage_evidence_integrity"]["evidence"]


def test_commit_mismatch_never_passes(tmp_path: Path) -> None:
    output = tmp_path / "stage-a.json"
    cs.write_stage("a", PASS, "m", output, commit="deadbeef")
    stages = cs.load_stages(tmp_path)
    assert cs.stage_status("a", stages, {}, expected_commit="cafebabe") == FAIL


def test_cli_summary_nonpass_exits_nonzero(tmp_path: Path) -> None:
    stage = tmp_path / "stage-a.json"
    cs.write_stage("a", NOT_VERIFIED, "m", stage)
    summary = tmp_path / "summary.json"
    result = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "summary",
            "--search-dir",
            str(tmp_path),
            "--required",
            "a",
            "--output",
            str(summary),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1, result.stderr
    assert json.loads(summary.read_text(encoding="utf-8"))["final_status"] == cs.CONDITIONAL
