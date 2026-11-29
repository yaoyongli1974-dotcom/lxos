"""Concurrency, crash recovery and failure-injection tests for stage states."""

from __future__ import annotations

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

import ci_stage_status as cs

TOOL = Path(__file__).resolve().parents[2] / "tools" / "ci_stage_status.py"


def _errors(results: list[object]) -> int:
    return sum(1 for item in results if isinstance(item, BaseException))


def test_concurrent_create_state_has_single_winner(tmp_path: Path) -> None:
    def attempt(_: int) -> object:
        try:
            return cs.create_state(tmp_path, "build", commit="a" * 40)
        except cs.StageStateError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(8)))
    assert _errors(results) == 7
    assert len(cs.state_files(tmp_path)) == 1


def test_concurrent_transition_has_single_winner(tmp_path: Path) -> None:
    cs.stage_start(tmp_path, "build", commit="a" * 40)
    path = cs.state_file(tmp_path, "build", 1)

    def attempt(_: int) -> object:
        try:
            return cs.transition_state(path, cs.PASS, method="unit test")
        except cs.StageStateError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(8)))
    assert _errors(results) == 7
    assert cs.load_state(path)["status"] == cs.PASS
    assert len(cs.load_state(path)["transitions"]) == 3  # PENDING, RUNNING, PASS


def test_recover_removes_orphaned_temporary_file(tmp_path: Path) -> None:
    stale = tmp_path / f".state-build.attempt-01.json.12345.{'0' * 32}.tmp"
    stale.write_text('{"partial": true', encoding="utf-8")
    report = cs.recover_state_directory(tmp_path)
    assert not stale.exists()
    assert report["removed_temporary_files"] == [stale.as_posix()]
    assert report["overall"] == cs.PASS


def test_recover_quarantines_corrupt_state(tmp_path: Path) -> None:
    state = tmp_path / "state-build.attempt-01.json"
    state.write_text('{"schema": "broken"', encoding="utf-8")
    report = cs.recover_state_directory(tmp_path)
    assert not state.exists()
    assert len(report["quarantined_state_files"]) == 1
    assert report["overall"] == cs.FAIL


def test_unfinished_stage_stays_a_failure_after_recovery(tmp_path: Path) -> None:
    cs.stage_start(tmp_path, "build", commit="a" * 40)
    report = cs.recover_state_directory(tmp_path)
    assert report["overall"] == cs.FAIL
    assert any("never reached a terminal state" in item for item in report["integrity_problems"])


@pytest.mark.parametrize(
    "kind,expected",
    [
        ("fail", cs.FAIL),
        ("timeout", cs.TIMEOUT),
        ("block", cs.BLOCKED),
    ],
)
def test_injected_failures_never_become_pass(tmp_path: Path, kind: str, expected: str) -> None:
    report = cs.inject_failure(tmp_path, "build", kind=kind, reason="resilience test")
    assert report["outcome"] == expected
    state = cs.latest_state(tmp_path, "build")
    assert state is not None and state[1]["status"] == expected
    final = cs.final_status({"build": expected}, ["build"])
    assert final == (cs.FAIL if expected == cs.TIMEOUT else expected)
    audit = json.loads(Path(report["audit"]).read_text())
    assert audit["note"] == "test-only event; never a PASS signal"


def test_interrupted_write_injection_requires_recovery(tmp_path: Path) -> None:
    report = cs.inject_failure(
        tmp_path, "build", kind="interrupted-write", reason="simulated SIGKILL"
    )
    assert report["outcome"] == "RUNNING_WITH_ORPHANED_TEMP_FILE"
    recovered = cs.recover_state_directory(tmp_path)
    assert recovered["removed_temporary_files"]
    assert recovered["overall"] == cs.FAIL
    assert cs.latest_state(tmp_path, "build")[1]["status"] == cs.RUNNING


def test_cli_recover_and_inject(tmp_path: Path) -> None:
    injected = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "inject-failure",
            "--dir",
            str(tmp_path),
            "--stage",
            "build",
            "--kind",
            "fail",
            "--reason",
            "cli resilience test",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert injected.returncode == 0, injected.stderr
    assert json.loads(injected.stdout)["outcome"] == cs.FAIL
    recovered = subprocess.run(
        [sys.executable, str(TOOL), "recover", "--dir", str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    # Recovery removes interrupted writes; a valid terminal FAIL stays FAIL.
    assert recovered.returncode == 0
    report = json.loads(recovered.stdout)
    assert report["overall"] == cs.PASS
    assert cs.latest_state(tmp_path, "build")[1]["status"] == cs.FAIL
