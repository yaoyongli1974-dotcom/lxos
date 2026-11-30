"""Concurrency, crash recovery and failure-injection tests for stage states."""

from __future__ import annotations

import json
import multiprocessing as mp
import signal
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

import ci_stage_status as cs

TOOL = Path(__file__).resolve().parents[2] / "tools" / "ci_stage_status.py"


def _errors(results: list[object]) -> int:
    return sum(1 for item in results if isinstance(item, BaseException))


# ---- real child-process helpers (fork context: no pickled module state) ----


def _child_start_finish(
    directory: Path, stage: str, evidence: str, start: Any, results: Any
) -> None:
    try:
        start.wait()
        cs.stage_start(directory, stage)
        cs.stage_finish(directory, stage, cs.PASS, method="real child", evidence=[evidence])
        results.put("ok")
    except BaseException as exc:
        results.put(f"{type(exc).__name__}: {exc}")


def _child_fail_stage(directory: Path, stage: str, start: Any, results: Any) -> None:
    try:
        start.wait()
        cs.stage_start(directory, stage)
        cs.stage_finish(
            directory, stage, cs.FAIL, method="child failure", error_summary="deliberate"
        )
        results.put("ok")
    except BaseException as exc:
        results.put(f"{type(exc).__name__}: {exc}")


def _child_stale_write(path: Path, release: Any, results: Any) -> None:
    release.wait()
    try:
        cs.transition_state(path, cs.PASS, method="stale delayed write", evidence=[])
        results.put("ok")
    except BaseException as exc:
        results.put(f"{type(exc).__name__}: {exc}")


def _child_hold_running(directory: Path, ready: Any, release: Any) -> None:
    cs.stage_start(directory, "build")
    ready.set()
    release.wait()


def _child_hold_lock(lock_path: Path, ready: Any, release: Any) -> None:
    with cs.state_lock(lock_path):
        ready.set()
        release.wait()


def _join(processes: list[Any]) -> None:
    for process in processes:
        process.join(timeout=20)
        assert not process.is_alive(), f"child {process.pid} did not exit"


def _raise_disk_error(*_: object) -> None:
    raise OSError("simulated disk write failure")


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


# ---- real concurrency, crash and evidence-integrity tests -----------------


def test_real_processes_update_same_stage_without_lost_updates(tmp_path: Path) -> None:
    evidence = tmp_path / "build.log"
    evidence.write_text("real build evidence", encoding="utf-8")
    context = mp.get_context("fork")
    start = context.Event()
    results = context.Queue()
    children = [
        context.Process(
            target=_child_start_finish, args=(tmp_path, "build", str(evidence), start, results)
        )
        for _ in range(6)
    ]
    for child in children:
        child.start()
    start.set()
    _join(children)
    assert all(child.exitcode == 0 for child in children)
    outcomes = [results.get(timeout=5) for _ in children]
    assert outcomes.count("ok") == 1, outcomes

    path = cs.state_file(tmp_path, "build", 1)
    state = cs.load_state(path)
    assert state["status"] == cs.PASS
    assert [step["to"] for step in state["transitions"]] == [cs.PENDING, cs.RUNNING, cs.PASS]
    assert len(cs.state_files(tmp_path)) == 1
    assert cs.verify_evidence(tmp_path)["overall"] == cs.PASS


def test_real_processes_write_different_attempts_concurrently(tmp_path: Path) -> None:
    evidence = tmp_path / "build.log"
    evidence.write_text("real build evidence", encoding="utf-8")
    context = mp.get_context("fork")
    start = context.Event()
    results = context.Queue()
    build_child = context.Process(
        target=_child_start_finish, args=(tmp_path, "build", str(evidence), start, results)
    )
    boot_child = context.Process(target=_child_fail_stage, args=(tmp_path, "boot", start, results))
    for child in (build_child, boot_child):
        child.start()
    start.set()
    _join([build_child, boot_child])
    assert build_child.exitcode == 0 and boot_child.exitcode == 0
    assert [results.get(timeout=5), results.get(timeout=5)].count("ok") == 2

    assert cs.load_state(cs.state_file(tmp_path, "build", 1))["status"] == cs.PASS
    assert cs.load_state(cs.state_file(tmp_path, "boot", 1))["status"] == cs.FAIL
    assert len(cs.state_files(tmp_path)) == 2
    assert cs.verify_evidence(tmp_path)["overall"] == cs.PASS

    # A retry opens a distinct, newer attempt; the first attempt is preserved.
    retry = cs.stage_retry(tmp_path, "boot", reason="deliberate failure")
    assert retry["stage_attempt"] == 2 and retry["status"] == cs.PENDING
    retry_evidence = tmp_path / "boot-retry.log"
    retry_evidence.write_text("real retry evidence", encoding="utf-8")
    cs.stage_start(tmp_path, "boot")
    cs.stage_finish(
        tmp_path, "boot", cs.PASS, method="retry evidence", evidence=[str(retry_evidence)]
    )
    latest = cs.latest_state(tmp_path, "boot")
    assert latest is not None and latest[1]["status"] == cs.PASS
    assert len(cs.state_files(tmp_path)) == 3


def test_stale_attempt_child_cannot_override_newer_attempt(tmp_path: Path) -> None:
    cs.stage_start(tmp_path, "build")
    first = cs.state_file(tmp_path, "build", 1)
    evidence = tmp_path / "new.log"
    evidence.write_text("newest attempt evidence", encoding="utf-8")
    cs.create_state(tmp_path, "build", attempt=2, retry_of=first.as_posix(), blocked_by="retry")
    cs.transition_state(cs.state_file(tmp_path, "build", 2), cs.RUNNING, method="new start")
    cs.stage_finish(tmp_path, "build", cs.PASS, method="new finish", evidence=[str(evidence)])

    context = mp.get_context("fork")
    release = context.Event()
    results = context.Queue()
    stale_child = context.Process(target=_child_stale_write, args=(first, release, results))
    stale_child.start()
    release.set()
    _join([stale_child])
    assert stale_child.exitcode == 0
    outcome = results.get(timeout=5)
    assert "stale attempt" in outcome, outcome
    assert cs.load_state(first)["status"] == cs.RUNNING
    latest = cs.latest_state(tmp_path, "build")
    assert latest is not None and latest[1]["status"] == cs.PASS
    stages = cs.load_stages(tmp_path)
    assert stages["build"]["status"] == cs.PASS
    assert stages["stage_evidence_integrity"]["status"] == cs.FAIL  # unfinished attempt 1


def test_sigkilled_running_child_never_recovers_as_success(tmp_path: Path) -> None:
    context = mp.get_context("fork")
    ready = context.Event()
    release = context.Event()  # intentionally never set: the child must be killed
    child = context.Process(target=_child_hold_running, args=(tmp_path, ready, release))
    child.start()
    assert ready.wait(timeout=15)
    path = cs.state_file(tmp_path, "build", 1)
    assert cs.load_state(path)["status"] == cs.RUNNING
    child.kill()
    child.join(timeout=15)
    assert child.exitcode == -signal.SIGKILL

    # The kernel releases advisory locks held by a SIGKILLed process.
    with cs.stage_lock(tmp_path, "build"), cs.state_lock(path):
        pass

    report = cs.recover_state_directory(tmp_path)
    assert report["overall"] == cs.FAIL
    assert cs.load_state(path)["status"] == cs.RUNNING  # recovery invents no PASS
    stages = cs.load_stages(tmp_path)
    assert stages["build"]["status"] != cs.PASS
    assert cs.stage_status("build", stages, {"build": "success"}) != cs.PASS
    assert cs.final_status({"build": stages["build"]["status"]}, ["build"]) != cs.PASS
    assert cs.verify_evidence(tmp_path)["overall"] != cs.PASS


def test_truncated_state_and_orphan_temp_never_recover_as_success(tmp_path: Path) -> None:
    evidence = tmp_path / "evidence.bin"
    evidence.write_bytes(b"verified evidence")
    cs.stage_start(tmp_path, "build")
    cs.stage_finish(tmp_path, "build", cs.PASS, method="real evidence", evidence=[str(evidence)])
    truncated = cs.state_file(tmp_path, "build", 2)
    truncated.write_text('{"schema": "lxos-ci-stage-state-1", "status":', encoding="utf-8")
    orphan = tmp_path / f".{truncated.name}.4242.{'a' * 32}.tmp"
    orphan.write_text('{"partial": true', encoding="utf-8")

    report = cs.recover_state_directory(tmp_path)
    assert not orphan.exists()
    assert report["removed_temporary_files"] == [orphan.as_posix()]
    assert len(report["removed_temporary_files"]) == 1
    assert any("corrupt-" in item for item in report["quarantined_state_files"])
    assert report["overall"] == cs.FAIL
    assert any("corrupt state quarantined" in item for item in report["integrity_problems"])
    stages = cs.load_stages(tmp_path)
    assert stages["build"]["status"] != cs.PASS
    assert cs.verify_evidence(tmp_path)["overall"] != cs.PASS


def test_disk_write_failures_leave_previous_state_intact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    evidence = tmp_path / "evidence.txt"
    evidence.write_text("evidence", encoding="utf-8")
    cs.stage_start(tmp_path, "build")
    path = cs.state_file(tmp_path, "build", 1)
    before = path.read_bytes()

    with monkeypatch.context() as patch:
        patch.setattr(cs.os, "fsync", _raise_disk_error)
        with pytest.raises(OSError, match="simulated disk write failure"):
            cs.transition_state(path, cs.PASS, method="fsync failure", evidence=[str(evidence)])
    assert path.read_bytes() == before
    assert not list(tmp_path.glob(".*.tmp"))

    with monkeypatch.context() as patch:
        patch.setattr(cs.os, "replace", _raise_disk_error)
        with pytest.raises(OSError, match="simulated disk write failure"):
            cs.transition_state(path, cs.PASS, method="replace failure", evidence=[str(evidence)])
    assert path.read_bytes() == before
    assert not list(tmp_path.glob(".*.tmp"))

    # The lock was released by both failures; a retry can still succeed.
    document = cs.transition_state(path, cs.PASS, method="recovered", evidence=[str(evidence)])
    assert document["status"] == cs.PASS
    assert cs.verify_evidence(tmp_path)["overall"] == cs.PASS


def test_missing_or_tampered_evidence_invalidates_pass(tmp_path: Path) -> None:
    case = tmp_path / "case"
    case.mkdir()
    evidence = case / "evidence.txt"
    evidence.write_text("original evidence", encoding="utf-8")
    cs.stage_start(case, "build")
    cs.stage_finish(case, "build", cs.PASS, method="real evidence", evidence=[str(evidence)])
    assert cs.verify_evidence(case)["overall"] == cs.PASS
    assert cs.load_stages(case)["build"]["status"] == cs.PASS

    evidence.write_text("tampered evidence", encoding="utf-8")
    tampered = cs.verify_evidence(case, "build")
    assert tampered["overall"] == cs.FAIL
    assert any("tampered" in item for item in tampered["problems"])
    assert any("tampered" in item for item in cs.state_integrity(case))
    assert cs.load_stages(case)["build"]["status"] != cs.PASS
    assert (
        cs.final_status({"build": cs.stage_status("build", cs.load_stages(case), {})}, ["build"])
        != cs.PASS
    )

    evidence.unlink()
    missing = cs.verify_evidence(case, "build")
    assert missing["overall"] == cs.FAIL
    assert any("missing" in item for item in missing["problems"])
    assert cs.load_stages(case)["build"]["status"] != cs.PASS

    cli = subprocess.run(
        [sys.executable, str(TOOL), "verify-evidence", "--dir", str(case)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert cli.returncode == 1
    assert json.loads(cli.stdout)["overall"] == cs.FAIL


def test_pass_without_any_evidence_is_not_a_success(tmp_path: Path) -> None:
    cs.stage_start(tmp_path, "build")
    cs.stage_finish(tmp_path, "build", cs.PASS, method="no evidence at all")
    report = cs.verify_evidence(tmp_path)
    assert report["overall"] == cs.FAIL
    assert any("no evidence files" in item for item in report["problems"])
    stages = cs.load_stages(tmp_path)
    assert stages["build"]["status"] != cs.PASS
    assert stages["stage_evidence_integrity"]["status"] == cs.FAIL
    assert cs.final_status({"build": cs.stage_status("build", stages, {})}, ["build"]) != cs.PASS


def test_locks_release_on_exception_and_after_child_exit(tmp_path: Path) -> None:
    path = cs.state_file(tmp_path, "build", 1)
    with pytest.raises(RuntimeError, match="interrupted"), cs.stage_lock(tmp_path, "build"):
        raise RuntimeError("interrupted runner")
    with cs.stage_lock(tmp_path, "build"), cs.state_lock(path):
        pass

    context = mp.get_context("fork")
    ready = context.Event()
    release = context.Event()  # never set; the runner is killed while holding the lock
    child = context.Process(target=_child_hold_lock, args=(path, ready, release))
    child.start()
    assert ready.wait(timeout=15)
    child.kill()
    child.join(timeout=15)
    assert child.exitcode == -signal.SIGKILL
    with cs.state_lock(path), cs.stage_lock(tmp_path, "build"):
        pass
