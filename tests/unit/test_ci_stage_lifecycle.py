"""Tests for CI stage lifecycle and cloud identity evidence."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import ci_stage_status as cs

TOOL = Path(__file__).resolve().parents[2] / "tools" / "ci_stage_status.py"


def test_conditional_is_not_a_stage_status(tmp_path: Path) -> None:
    try:
        cs.write_stage("a", cs.CONDITIONAL, "m", tmp_path / "a.json")
    except ValueError as exc:
        assert "summary verdict" in str(exc)
    else:
        raise AssertionError("CONDITIONAL PASS must be rejected as a stage status")


def test_lifecycle_fields_and_duration(tmp_path: Path) -> None:
    document = cs.write_stage(
        "a",
        cs.PASS,
        "m",
        tmp_path / "a.json",
        lifecycle={
            "stage_id": "stage-a",
            "stage_name": "Stage A",
            "started_at": "2026-11-30T00:00:00Z",
            "finished_at": "2026-11-30T00:01:30Z",
            "evidence_files": ["build/iso/lxos.iso"],
            "error_summary": "",
        },
    )
    assert document["stage_id"] == "stage-a"
    assert document["duration_seconds"] == 90
    assert document["evidence_files"] == ["build/iso/lxos.iso"]


def test_skip_without_reason_is_a_problem() -> None:
    problems = cs.check_lifecycle([{"stage": "a", "status": cs.SKIP, "error_summary": ""}])
    assert any("SKIP without a reason" in item for item in problems)


def test_ci_identity_detects_cloud_run() -> None:
    env = cs.parse_ci_environment(["GITHUB_RUN_ID=123", "GITHUB_RUN_ATTEMPT=2", "GITHUB_SHA=abc"])
    assert cs.is_cloud_run(env) is True
    assert env["GITHUB_RUN_ATTEMPT"] == "2"
    assert "GITHUB_RUN_ID" in env


def test_summary_records_build_type(tmp_path: Path) -> None:
    output = tmp_path / "summary.json"
    document = cs.summarise(
        {},
        {},
        ["a"],
        output,
        ci_environment={"GITHUB_RUN_ID": "7"},
    )
    assert document["build_type"] == "cloud"


def test_cli_stage_accepts_lifecycle(tmp_path: Path) -> None:
    out = tmp_path / "stage-a.json"
    result = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "stage",
            "--stage",
            "a",
            "--status",
            "PASS",
            "--method",
            "unit test",
            "--output",
            str(out),
            "--stage-id",
            "id-a",
            "--started-at",
            "2026-11-30T00:00:00Z",
            "--finished-at",
            "2026-11-30T00:00:05Z",
            "--ci-env",
            "GITHUB_RUN_ID=99",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    document = json.loads(out.read_text(encoding="utf-8"))
    assert document["stage_id"] == "id-a"
    assert document["duration_seconds"] == 5
    assert document["build_type"] == "cloud"
