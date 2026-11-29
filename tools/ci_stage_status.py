#!/usr/bin/env python3
"""Record and summarise CI stage evidence without inventing PASS results.

A job succeeding only proves that its steps exited zero.  A stage is PASS
only when that job wrote an explicit stage evidence file.  This module keeps
those two facts separate so that a skipped, blocked or evidence-less job can
never be reported as a successful build or boot test.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import re
import sys
import uuid
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from boot_status import (
    BLOCKED,
    FAIL,
    NOT_VERIFIED,
    PASS,
    SKIP,
    TIMEOUT,
    normalise_status,
)

CONDITIONAL = "CONDITIONAL PASS"

# Stage lifecycle. A stage is created as PENDING, moves to RUNNING when its
# command actually starts, and is closed exactly once with a terminal status.
# Illegal transitions, skipped attempts and unfinished stages are evidence of
# an incomplete CI run, never of success.
PENDING = "PENDING"
RUNNING = "RUNNING"
TERMINAL_STATUSES = frozenset({PASS, FAIL, BLOCKED, TIMEOUT, SKIP, NOT_VERIFIED})
LEGAL_TRANSITIONS: dict[str, frozenset[str]] = {
    PENDING: frozenset({RUNNING, SKIP, BLOCKED, NOT_VERIFIED}),
    RUNNING: TERMINAL_STATUSES,
    PASS: frozenset(),
    FAIL: frozenset(),
    BLOCKED: frozenset(),
    TIMEOUT: frozenset(),
    SKIP: frozenset(),
    NOT_VERIFIED: frozenset(),
}
CI_IDENTITY_KEYS = (
    "GITHUB_REPOSITORY",
    "GITHUB_WORKFLOW",
    "GITHUB_RUN_ID",
    "GITHUB_RUN_NUMBER",
    "GITHUB_RUN_ATTEMPT",
    "GITHUB_SHA",
    "GITHUB_REF",
    "GITHUB_EVENT_NAME",
    "GITHUB_ACTOR",
    "GITHUB_JOB",
    "RUNNER_OS",
    "RUNNER_ARCH",
)


def parse_ci_environment(values: list[str]) -> dict[str, str]:
    """Parse KEY=VALUE CI identity values; local runs stay explicitly local.

    When no values are supplied, real GitHub Actions environment variables are
    read directly, so every stage call in a workflow records CI identity
    without needing a custom flag on each invocation.
    """
    env: dict[str, str] = {}
    for item in values:
        key, separator, value = item.partition("=")
        if separator and key.strip():
            env[key.strip()] = value.strip()
    if not env:
        import os

        env = {key: os.environ.get(key, "") for key in CI_IDENTITY_KEYS}
    return {key: env.get(key, "") for key in CI_IDENTITY_KEYS}


def is_cloud_run(env: dict[str, str]) -> bool:
    """A run is a cloud run only when a real GitHub run id is present."""
    return bool(env.get("GITHUB_RUN_ID"))


DEFAULT_REQUIRED = (
    "YAML_VALID",
    "static_config_check",
    "build_environment",
    "live_build_config_check",
    "live_build_execution",
    "iso_artifact_validation",
    "qemu_uefi_boot_test",
    "live_system_boot_test",
    "desktop_runtime",
    "chinese_runtime",
    "network_runtime",
    "artifact_integrity",
    "stage_evidence_integrity",
)


def utc_now() -> str:
    """Return the current UTC timestamp in ISO 8601 form."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _atomic_write_json(output: Path, document: dict[str, Any]) -> None:
    """Durably replace a JSON file without ever exposing a partial document.

    The temporary file is unique per process, flushed and fsynced before the
    atomic rename, and is always removed if any step fails.
    """
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            handle.write(json.dumps(document, ensure_ascii=False, indent=2) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, output)
        directory_fd = os.open(output.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except OSError:
        with contextlib.suppress(OSError):
            temporary.unlink()
        raise


# ---- P1-1: real per-attempt lifecycle state machine -----------------------

STATE_SCHEMA = "lxos-ci-stage-state-1"
STAGE_STATES = frozenset(LEGAL_TRANSITIONS)
RETRYABLE_STATUSES = frozenset({FAIL, BLOCKED, TIMEOUT})


class StageStateError(ValueError):
    """Raised for an illegal lifecycle transition or malformed state file."""


@contextlib.contextmanager
def state_lock(path: Path) -> Iterator[None]:
    """Serialise writers of one stage attempt across processes.

    The lock file is never the state file: an interrupted writer cannot damage
    the durable state document, and a second process waits rather than racing.
    """
    lock_path = path.with_name(path.name + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def state_file(directory: Path, stage: str, attempt: int = 1) -> Path:
    """Return the state file for one stage attempt."""
    if attempt < 1:
        raise StageStateError("attempt must be a positive integer")
    return Path(directory) / f"state-{stage}.attempt-{attempt:02d}.json"


def state_files(directory: Path) -> list[Path]:
    """Return all stage state files in deterministic attempt order."""
    root = Path(directory)
    if not root.is_dir():
        return []
    return sorted(root.glob("state-*.attempt-*.json"))


def load_state(path: Path) -> dict[str, Any]:
    """Load and validate one persisted stage state."""
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise StageStateError(f"cannot read state {path}: {exc}") from exc
    if not isinstance(document, dict):
        raise StageStateError(f"state is not a JSON object: {path}")
    if document.get("schema") != STATE_SCHEMA:
        raise StageStateError(f"unsupported state schema in {path}")
    status = str(document.get("status", ""))
    if status not in STAGE_STATES:
        raise StageStateError(f"invalid state status {status!r} in {path}")
    for key in ("stage", "stage_attempt", "started_at", "transitions"):
        if key not in document:
            raise StageStateError(f"missing state field {key} in {path}")
    transitions = document["transitions"]
    if not isinstance(transitions, list) or not transitions:
        raise StageStateError(f"state has no transition history: {path}")
    previous = ""
    for index, step in enumerate(transitions):
        if not isinstance(step, dict):
            raise StageStateError(f"malformed transition in {path}")
        source = str(step.get("from", ""))
        target = str(step.get("to", ""))
        if index == 0 and source == "" and target == PENDING:
            previous = target
            continue
        if source != previous or target not in LEGAL_TRANSITIONS.get(source, frozenset()):
            raise StageStateError(f"illegal transition {source} -> {target} in {path}")
        previous = target
    if previous != status:
        raise StageStateError(f"transition history ends at {previous}, not {status}: {path}")
    return document


def create_state(
    directory: Path,
    stage: str,
    *,
    commit: str = "",
    build_id: str = "",
    ci_environment: dict[str, str] | None = None,
    stage_id: str | None = None,
    attempt: int = 1,
    retry_of: str = "",
    blocked_by: str = "",
) -> dict[str, Any]:
    """Create a PENDING state for a stage attempt; never overwrite an attempt."""
    with state_lock(state_file(directory, stage, attempt)):
        return _create_state_unlocked(
            directory,
            stage,
            commit=commit,
            build_id=build_id,
            ci_environment=ci_environment,
            stage_id=stage_id,
            attempt=attempt,
            retry_of=retry_of,
            blocked_by=blocked_by,
        )


def _create_state_unlocked(
    directory: Path,
    stage: str,
    *,
    commit: str = "",
    build_id: str = "",
    ci_environment: dict[str, str] | None = None,
    stage_id: str | None = None,
    attempt: int = 1,
    retry_of: str = "",
    blocked_by: str = "",
) -> dict[str, Any]:
    path = state_file(directory, stage, attempt)
    if path.exists():
        raise StageStateError(f"state already exists: {path}")
    now = utc_now()
    document: dict[str, Any] = {
        "schema": STATE_SCHEMA,
        "stage": stage,
        "stage_id": stage_id or stage,
        "stage_attempt": attempt,
        "status": PENDING,
        "created_at": now,
        "started_at": "",
        "finished_at": "",
        "duration_seconds": 0,
        "commit_sha": commit,
        "build_id": build_id,
        "run_id": (ci_environment or {}).get("GITHUB_RUN_ID", ""),
        "run_attempt": (ci_environment or {}).get("GITHUB_RUN_ATTEMPT", "0"),
        "runner": " ".join(
            (ci_environment or {}).get(key, "") for key in ("RUNNER_OS", "RUNNER_ARCH")
        ).strip(),
        "ci_environment": ci_environment or {},
        "evidence_method": "",
        "evidence_files": [],
        "error_summary": "",
        "retry_of": retry_of,
        "blocked_by": blocked_by,
        "transitions": [{"from": "", "to": PENDING, "at": now}],
    }
    _atomic_write_json(path, document)
    return document


def transition_state(
    path: Path,
    target: str,
    *,
    method: str = "",
    evidence: list[str] | None = None,
    error_summary: str = "",
    details: str = "",
    commit: str | None = None,
    ci_environment: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Apply one validated lifecycle transition and persist it atomically."""
    with state_lock(Path(path)):
        return _transition_state_unlocked(
            path,
            target,
            method=method,
            evidence=evidence,
            error_summary=error_summary,
            details=details,
            commit=commit,
            ci_environment=ci_environment,
        )


def _transition_state_unlocked(
    path: Path,
    target: str,
    *,
    method: str = "",
    evidence: list[str] | None = None,
    error_summary: str = "",
    details: str = "",
    commit: str | None = None,
    ci_environment: dict[str, str] | None = None,
) -> dict[str, Any]:
    document = load_state(path)
    target = target.strip().upper()
    if target not in STAGE_STATES:
        raise StageStateError(f"unknown target state: {target!r}")
    current = str(document["status"])
    if target not in LEGAL_TRANSITIONS.get(current, frozenset()):
        raise StageStateError(f"illegal transition {current} -> {target} in {path}")
    if target in {PASS, FAIL, BLOCKED, SKIP, NOT_VERIFIED} and not method.strip():
        raise StageStateError("a terminal transition requires an evidence method")
    if target in {SKIP, BLOCKED} and not error_summary.strip():
        raise StageStateError(f"{target} requires a reason in error_summary")
    now = utc_now()
    if target == RUNNING:
        document["started_at"] = now
    if target in TERMINAL_STATUSES:
        document["finished_at"] = now
        started = str(document.get("started_at", ""))
        if started:
            try:
                start_dt = datetime.strptime(started, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
                finish_dt = datetime.strptime(now, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
                document["duration_seconds"] = max(0, int((finish_dt - start_dt).total_seconds()))
            except ValueError:
                document["duration_seconds"] = 0
    document["status"] = target
    document["transitions"].append({"from": current, "to": target, "at": now})
    if method:
        document["evidence_method"] = method
    if evidence:
        document["evidence_files"] = [str(item) for item in evidence]
    if error_summary:
        document["error_summary"] = error_summary
    if details:
        document["details"] = details
    if commit:
        document["commit_sha"] = commit
    if ci_environment:
        document["ci_environment"] = ci_environment
        document["run_id"] = ci_environment.get("GITHUB_RUN_ID", "")
        document["run_attempt"] = ci_environment.get("GITHUB_RUN_ATTEMPT", "0")
    _atomic_write_json(Path(path), document)
    return document


def latest_state(directory: Path, stage: str) -> tuple[Path, dict[str, Any]] | None:
    """Return the highest attempt state file for *stage*, if any."""
    matches: list[tuple[int, Path, dict[str, Any]]] = []
    for path in state_files(directory):
        try:
            document = load_state(path)
        except StageStateError:
            continue
        if document.get("stage") != stage:
            continue
        matches.append((int(document["stage_attempt"]), path, document))
    if not matches:
        return None
    _, path, document = max(matches, key=lambda item: item[0])
    return path, document


def stage_start(
    directory: Path,
    stage: str,
    *,
    commit: str = "",
    build_id: str = "",
    ci_environment: dict[str, str] | None = None,
    stage_id: str | None = None,
    method: str = "stage command started",
) -> dict[str, Any]:
    """PENDING -> RUNNING, creating the first/next attempt when needed."""
    current = latest_state(directory, stage)
    if current is None:
        document = create_state(
            directory,
            stage,
            commit=commit,
            build_id=build_id,
            ci_environment=ci_environment,
            stage_id=stage_id,
        )
        path = state_file(directory, stage, int(document["stage_attempt"]))
        return transition_state(path, RUNNING, method=method, commit=commit)
    path, document = current
    status = str(document["status"])
    if status == PENDING:
        return transition_state(path, RUNNING, method=method, commit=commit)
    if status == RUNNING:
        return document
    raise StageStateError(f"stage {stage} attempt {document['stage_attempt']} is already {status}")


def stage_finish(
    directory: Path,
    stage: str,
    target: str,
    *,
    method: str,
    evidence: list[str] | None = None,
    error_summary: str = "",
    details: str = "",
    commit: str | None = None,
    ci_environment: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Close the latest running attempt with a terminal state."""
    current = latest_state(directory, stage)
    if current is None:
        raise StageStateError(f"no state file for stage {stage}; call 'start' first")
    path, document = current
    if str(document["status"]) != RUNNING:
        raise StageStateError(f"stage {stage} is {document['status']}, not RUNNING")
    return transition_state(
        path,
        target,
        method=method,
        evidence=evidence,
        error_summary=error_summary,
        details=details,
        commit=commit,
        ci_environment=ci_environment,
    )


def stage_retry(
    directory: Path,
    stage: str,
    *,
    reason: str,
    commit: str = "",
    build_id: str = "",
    ci_environment: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Open a NEW attempt after a retryable terminal state; never rewrite history."""
    current = latest_state(directory, stage)
    if current is None:
        raise StageStateError(f"no state file for stage {stage}")
    path, document = current
    if str(document["status"]) not in RETRYABLE_STATUSES:
        raise StageStateError(
            f"stage {stage} is {document['status']}; only {sorted(RETRYABLE_STATUSES)} can retry"
        )
    if not reason.strip():
        raise StageStateError("a retry requires a reason")
    return create_state(
        directory,
        stage,
        commit=commit,
        build_id=build_id,
        ci_environment=ci_environment,
        stage_id=str(document.get("stage_id", stage)),
        attempt=int(document["stage_attempt"]) + 1,
        retry_of=path.as_posix(),
        blocked_by=reason,
    )


def state_integrity(directory: Path) -> list[str]:
    """Audit persisted state files; returns human-readable problems."""
    problems: list[str] = []
    files = state_files(directory)
    by_stage: dict[str, list[dict[str, Any]]] = {}
    for path in files:
        try:
            document = load_state(path)
        except StageStateError as exc:
            problems.append(str(exc))
            continue
        stage = str(document["stage"])
        status = str(document["status"])
        if status in {PENDING, RUNNING}:
            problems.append(
                f"{stage} attempt {document['stage_attempt']} never reached a terminal state"
            )
        if status in {SKIP, BLOCKED} and not str(document.get("error_summary", "")).strip():
            problems.append(f"{stage} attempt {document['stage_attempt']} has no reason")
        by_stage.setdefault(stage, []).append(document)
    for stage, documents in by_stage.items():
        ordered = sorted(documents, key=lambda doc: int(doc["stage_attempt"]))
        for previous, current in zip(ordered, ordered[1:], strict=False):
            if int(current["stage_attempt"]) != int(previous["stage_attempt"]) + 1:
                problems.append(f"{stage}: non-contiguous attempt numbers")
            if str(previous["status"]) not in RETRYABLE_STATUSES:
                problems.append(
                    f"{stage}: attempt {current['stage_attempt']} retried a "
                    f"{previous['status']} attempt"
                )
            if not str(current.get("retry_of", "")).strip():
                problems.append(
                    f"{stage}: attempt {current['stage_attempt']} has no retry_of evidence"
                )
    return problems


TEMP_FILE_RE = re.compile(r"^\..+\.\d+\.[0-9a-f]{32}\.tmp$")


def recover_state_directory(directory: Path) -> dict[str, Any]:
    """Recover from interrupted writers without inventing stage successes.

    Orphaned temporary files are removed (they were never valid evidence).
    Corrupt state files are quarantined, never silently repaired.  Any stage
    left in PENDING/RUNNING remains an integrity problem.
    """
    root = Path(directory)
    removed: list[str] = []
    quarantined: list[str] = []
    if root.is_dir():
        for path in sorted(root.glob(".*.tmp")):
            if TEMP_FILE_RE.fullmatch(path.name):
                path.unlink()
                removed.append(path.as_posix())
        for path in state_files(root):
            try:
                load_state(path)
            except StageStateError:
                target = path.with_name(path.name + f".corrupt-{utc_now().replace(':', '')}")
                path.rename(target)
                quarantined.append(target.as_posix())
    problems = state_integrity(root)
    return {
        "directory": root.as_posix(),
        "removed_temporary_files": removed,
        "quarantined_state_files": quarantined,
        "integrity_problems": problems,
        "overall": FAIL if problems or quarantined else PASS,
    }


def inject_failure(
    directory: Path,
    stage: str,
    *,
    kind: str,
    reason: str,
    commit: str = "",
    build_id: str = "",
    ci_environment: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Inject a NON-PASS failure for CI resilience tests; never injects PASS."""
    if kind not in {"fail", "timeout", "block", "interrupted-write"}:
        raise StageStateError(f"unknown injection kind: {kind!r}")
    if not reason.strip():
        raise StageStateError("failure injection requires a reason")
    root = Path(directory)
    current = latest_state(root, stage)
    if current and str(current[1]["status"]) in TERMINAL_STATUSES:
        raise StageStateError(f"cannot inject into terminal stage {stage}")
    if kind == "interrupted-write":
        document = stage_start(
            root, stage, commit=commit, build_id=build_id, ci_environment=ci_environment
        )
        path = state_file(root, stage, int(document["stage_attempt"]))
        temporary = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
        temporary.write_text(
            '{"schema": "lxos-ci-stage-state-1", "stage": "' + stage + '", "status": "RUNNING"',
            encoding="utf-8",
        )
        outcome = "RUNNING_WITH_ORPHANED_TEMP_FILE"
    else:
        target = {"fail": FAIL, "timeout": TIMEOUT, "block": BLOCKED}[kind]
        stage_start(root, stage, commit=commit, build_id=build_id, ci_environment=ci_environment)
        document = stage_finish(
            root,
            stage,
            target,
            method="injected failure (resilience test only)",
            error_summary=reason,
            commit=commit or None,
            ci_environment=ci_environment,
        )
        outcome = str(document["status"])
    root.mkdir(parents=True, exist_ok=True)
    audit = root / f"injection-{stage}-{utc_now().replace(':', '')}.json"
    _atomic_write_json(
        audit,
        {
            "stage": stage,
            "kind": kind,
            "reason": reason,
            "outcome": outcome,
            "injected_at_utc": utc_now(),
            "note": "test-only event; never a PASS signal",
        },
    )
    return {"stage": stage, "kind": kind, "outcome": outcome, "audit": audit.as_posix()}


def write_stage(
    stage: str,
    status: str,
    method: str,
    output: Path,
    evidence: list[str] | None = None,
    details: str | None = None,
    commit: str | None = None,
    *,
    lifecycle: dict[str, Any] | None = None,
    ci_environment: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Write one explicit stage evidence document.

    Statuses are normalised against the shared status model. ``CONDITIONAL PASS``
    is a summary verdict only and is rejected as a per-stage status.
    """
    if not stage.strip():
        raise ValueError("stage name must not be empty")
    if not method.strip():
        raise ValueError("evidence method must not be empty")
    if status.strip().upper() == CONDITIONAL.upper():
        raise ValueError("CONDITIONAL PASS is a summary verdict, not a stage status")
    normalised = normalise_status(status)
    lifecycle = lifecycle or {}
    started = str(lifecycle.get("started_at", ""))
    finished = str(lifecycle.get("finished_at", utc_now()))
    duration = lifecycle.get("duration_seconds")
    if duration is None and started:
        try:
            start_dt = datetime.strptime(started, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
            finish_dt = datetime.strptime(finished, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
            duration = max(0, int((finish_dt - start_dt).total_seconds()))
        except ValueError:
            duration = None
    ci = ci_environment or {}
    document: dict[str, Any] = {
        "schema": "lxos-ci-stage-2",
        "stage_id": str(lifecycle.get("stage_id", stage)),
        "stage": stage,
        "stage_name": str(lifecycle.get("stage_name", stage)),
        "status": normalised,
        "lifecycle_state": str(lifecycle.get("lifecycle_state", "final")),
        "started_at": started,
        "finished_at": finished,
        "duration_seconds": duration,
        "evidence_method": method,
        "evidence": evidence or [],
        "evidence_files": [str(item) for item in (lifecycle.get("evidence_files", evidence or []))],
        "details": details or "",
        "error_summary": str(lifecycle.get("error_summary", "")),
        "git_commit": commit or "",
        "timestamp_utc": finished,
        "ci_environment": ci,
        "build_type": "cloud" if is_cloud_run(ci) else "local",
    }
    _atomic_write_json(output, document)
    return document


def check_lifecycle(documents: Iterable[dict[str, Any]]) -> list[str]:
    """Return human-readable lifecycle problems found in stage documents."""
    problems: list[str] = []
    for document in documents:
        stage = str(document.get("stage", "<unknown>"))
        status = str(document.get("status", ""))
        state = str(document.get("lifecycle_state", "final"))
        if state == "running" or status == RUNNING:
            problems.append(f"{stage}: stage never reached a terminal status")
        if status and status not in TERMINAL_STATUSES and status != RUNNING:
            problems.append(f"{stage}: unknown terminal status {status}")
        if status == SKIP and not str(document.get("error_summary", "")).strip():
            problems.append(f"{stage}: SKIP without a reason in error_summary")
        evidence = document.get("evidence", [])
        if status == BLOCKED and not (isinstance(evidence, list) and evidence):
            problems.append(f"{stage}: BLOCKED without evidence")
    return problems


def load_stages(search_dir: Path) -> dict[str, dict[str, Any]]:
    """Load all stage evidence files below *search_dir*, indexed by stage."""
    stages: dict[str, dict[str, Any]] = {}
    invalid: list[str] = []
    if not search_dir.is_dir():
        stages["stage_evidence_integrity"] = {
            "stage": "stage_evidence_integrity",
            "status": FAIL,
            "evidence_method": "stage evidence search directory must exist",
            "evidence": [str(search_dir)],
            "evidence_file": "",
        }
        return stages
    for path in sorted(search_dir.rglob("stage-*.json")):
        try:
            document = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            invalid.append(str(path))
            continue
        if not isinstance(document, dict):
            invalid.append(str(path))
            continue
        stage = str(document.get("stage", ""))
        if not stage or "status" not in document:
            invalid.append(str(path))
            continue
        try:
            document["status"] = normalise_status(str(document["status"]))
        except ValueError:
            invalid.append(str(path))
            continue
        document["evidence_file"] = str(path)
        stages[stage] = document
    for document in stages.values():
        for path in document.get("evidence_files", []):
            if not Path(str(path)).exists():
                invalid.append(f"missing evidence file: {path}")
    # Persisted lifecycle states are also stage evidence. Only terminal states
    # count; PENDING/RUNNING and illegal transition histories are integrity
    # problems rather than PASS evidence.
    state_attempts: dict[str, int] = {}
    for path in state_files(search_dir):
        try:
            state = load_state(path)
        except StageStateError as exc:
            invalid.append(str(exc))
            continue
        stage = str(state.get("stage", ""))
        status = str(state["status"])
        if status in {PENDING, RUNNING}:
            invalid.append(f"{stage}: state file never reached a terminal status")
            continue
        attempt = int(state["stage_attempt"])
        if attempt <= state_attempts.get(stage, 0):
            continue
        state_attempts[stage] = attempt
        stages[stage] = {
            "stage": stage,
            "status": status,
            "evidence_method": str(state.get("evidence_method", "lifecycle state machine")),
            "evidence": list(state.get("evidence_files", [])),
            "evidence_files": list(state.get("evidence_files", [])),
            "error_summary": str(state.get("error_summary", "")),
            "git_commit": str(state.get("commit_sha", "")),
            "ci_environment": dict(state.get("ci_environment", {})),
            "stage_attempt": int(state["stage_attempt"]),
            "lifecycle_state": status,
            "evidence_file": str(path),
        }
    invalid.extend(state_integrity(search_dir))
    problems = check_lifecycle([document for document in stages.values()])
    invalid.extend(problems)
    stages["stage_evidence_integrity"] = {
        "stage": "stage_evidence_integrity",
        "status": FAIL if invalid else PASS,
        "evidence_method": (
            "every stage-*.json must be valid JSON, have a terminal status, "
            "and reference existing evidence files"
        ),
        "evidence": invalid,
        "evidence_file": "",
    }
    return stages


def status_from_action_result(result: str) -> str:
    """Map a GitHub Actions job result when no stage evidence was written."""
    if result == "failure":
        return FAIL
    if result in {"cancelled", "skipped"}:
        return SKIP
    # A successful job without an explicit stage file is NOT evidence.
    return NOT_VERIFIED


def stage_status(
    stage: str,
    stages: dict[str, dict[str, Any]],
    results: dict[str, str],
    expected_commit: str | None = None,
) -> str:
    """Return the only defensible status for *stage*."""
    document = stages.get(stage)
    if document is not None:
        recorded = str(document.get("git_commit", ""))
        if expected_commit and recorded and recorded != expected_commit:
            return FAIL
        return str(document["status"])
    return status_from_action_result(results.get(stage, ""))


def final_status(statuses: dict[str, str], required: list[str]) -> str:
    """Derive an overall status; missing or limited evidence is never PASS."""
    values = [statuses.get(name, NOT_VERIFIED) for name in required]
    if any(value in {FAIL, TIMEOUT} for value in values):
        return FAIL
    if any(value == BLOCKED for value in values):
        return BLOCKED
    if all(value == PASS for value in values):
        return PASS
    return CONDITIONAL


def summarise(
    stages: dict[str, dict[str, Any]],
    results: dict[str, str],
    required: list[str],
    output: Path,
    markdown: Path | None = None,
    expected_commit: str | None = None,
    ci_environment: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Write a structured, auditable CI acceptance summary."""
    statuses = {name: stage_status(name, stages, results, expected_commit) for name in required}
    document: dict[str, Any] = {
        "schema": "lxos-ci-acceptance-1",
        "timestamp_utc": utc_now(),
        "required_stages": required,
        "expected_commit": expected_commit or "",
        "build_type": "cloud" if is_cloud_run(ci_environment or {}) else "local",
        "ci_environment": ci_environment or {},
        "stages": statuses,
        "stage_evidence": {
            name: stages[name].get("evidence_file", "") for name in required if name in stages
        },
        "final_status": final_status(statuses, required),
        "note": (
            "PASS requires explicit stage evidence; a successful job with no evidence "
            "is recorded as NOT VERIFIED."
        ),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if markdown is not None:
        lines = [
            f"# LXOS-005 CI acceptance summary ({document['build_type']})",
            "",
            f"Final status: **{document['final_status']}**",
            "",
            "| Stage | Status | Evidence |",
            "| --- | --- | --- |",
        ]
        for name in required:
            evidence = document["stage_evidence"].get(name, "no stage evidence file")
            lines.append(f"| {name} | {statuses[name]} | {evidence} |")
        lines.append("")
        lines.append(document["note"])
        markdown.parent.mkdir(parents=True, exist_ok=True)
        with markdown.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
    return document


def parse_results(values: list[str]) -> dict[str, str]:
    """Parse repeatable ``stage=action-result`` CLI values."""
    results: dict[str, str] = {}
    for value in values:
        if "=" not in value:
            raise ValueError(f"invalid --result value (expected stage=result): {value}")
        stage, result = value.split("=", 1)
        if not stage.strip() or not result.strip():
            raise ValueError(f"invalid --result value (empty stage or result): {value}")
        results[stage.strip()] = result.strip()
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    stage_parser = subparsers.add_parser("stage", help="write one stage evidence file")
    stage_parser.add_argument("--stage", required=True)
    stage_parser.add_argument("--status", required=True)
    stage_parser.add_argument("--method", required=True)
    stage_parser.add_argument("--output", type=Path, required=True)
    stage_parser.add_argument("--evidence", action="append", default=[])
    stage_parser.add_argument("--details")
    stage_parser.add_argument("--commit")
    stage_parser.add_argument("--stage-id")
    stage_parser.add_argument("--stage-name")
    stage_parser.add_argument("--started-at")
    stage_parser.add_argument("--finished-at")
    stage_parser.add_argument("--duration-seconds", type=int)
    stage_parser.add_argument("--lifecycle-state", default="final")
    stage_parser.add_argument("--evidence-file", action="append", default=[])
    stage_parser.add_argument("--error-summary")
    stage_parser.add_argument("--ci-env", action="append", default=[])

    def add_state_args(parser: argparse.ArgumentParser, *, terminal: bool = False) -> None:
        parser.add_argument("--dir", type=Path, required=True, help="stage state directory")
        parser.add_argument("--stage", required=True)
        parser.add_argument("--attempt", type=int, help="explicit attempt number")
        parser.add_argument("--commit", default="")
        parser.add_argument("--build-id", default="")
        parser.add_argument("--ci-env", action="append", default=[])
        if terminal:
            parser.add_argument("--method", required=True, help="evidence method for this outcome")
            parser.add_argument("--evidence", action="append", default=[])
            parser.add_argument("--error-summary", default="")
            parser.add_argument("--details", default="")

    start_parser = subparsers.add_parser("start", help="PENDING -> RUNNING for a stage attempt")
    add_state_args(start_parser)
    for terminal_command, label in (
        ("pass", "RUNNING -> PASS"),
        ("fail", "RUNNING -> FAIL"),
        ("skip", "RUNNING -> SKIP"),
        ("block", "RUNNING -> BLOCKED"),
    ):
        terminal_parser = subparsers.add_parser(terminal_command, help=label)
        add_state_args(terminal_parser, terminal=True)
    retry_parser = subparsers.add_parser(
        "retry", help="open a new attempt after a retryable failure"
    )
    add_state_args(retry_parser)
    retry_parser.add_argument("--reason", required=True)
    report_parser = subparsers.add_parser("state-report", help="audit all persisted stage states")
    report_parser.add_argument("--dir", type=Path, required=True)

    recover_parser = subparsers.add_parser(
        "recover", help="clean interrupted writes and quarantine corrupt state files"
    )
    recover_parser.add_argument("--dir", type=Path, required=True)
    inject_parser = subparsers.add_parser(
        "inject-failure", help="inject a non-PASS failure for CI resilience tests"
    )
    add_state_args(inject_parser)
    inject_parser.add_argument(
        "--kind", required=True, choices=("fail", "timeout", "block", "interrupted-write")
    )
    inject_parser.add_argument("--reason", required=True)

    summary_parser = subparsers.add_parser("summary", help="summarise all stage evidence")
    summary_parser.add_argument("--search-dir", type=Path, required=True)
    summary_parser.add_argument("--result", action="append", default=[])
    summary_parser.add_argument("--required", default=",".join(DEFAULT_REQUIRED))
    summary_parser.add_argument("--output", type=Path, required=True)
    summary_parser.add_argument("--markdown", type=Path)
    summary_parser.add_argument(
        "--commit", help="expected git commit for every stage that records one"
    )
    summary_parser.add_argument("--ci-env", action="append", default=[])

    args = parser.parse_args(argv)
    try:
        if args.command == "start":
            document = stage_start(
                args.dir,
                args.stage,
                commit=args.commit,
                build_id=args.build_id,
                ci_environment=parse_ci_environment(args.ci_env),
            )
            print(json.dumps(document, sort_keys=True))
            return 0
        if args.command in {"pass", "fail", "skip", "block"}:
            target = {"pass": PASS, "fail": FAIL, "skip": SKIP, "block": BLOCKED}[args.command]
            document = stage_finish(
                args.dir,
                args.stage,
                target,
                method=args.method,
                evidence=args.evidence,
                error_summary=args.error_summary,
                details=args.details,
                commit=args.commit or None,
                ci_environment=parse_ci_environment(args.ci_env),
            )
            print(json.dumps(document, sort_keys=True))
            return 0
        if args.command == "retry":
            document = stage_retry(
                args.dir,
                args.stage,
                reason=args.reason,
                commit=args.commit,
                build_id=args.build_id,
                ci_environment=parse_ci_environment(args.ci_env),
            )
            print(json.dumps(document, sort_keys=True))
            return 0
        if args.command == "recover":
            report = recover_state_directory(args.dir)
            print(json.dumps(report, indent=2, sort_keys=True))
            return 0 if report["overall"] == PASS else 1
        if args.command == "inject-failure":
            report = inject_failure(
                args.dir,
                args.stage,
                kind=args.kind,
                reason=args.reason,
                commit=args.commit,
                build_id=args.build_id,
                ci_environment=parse_ci_environment(args.ci_env),
            )
            print(json.dumps(report, indent=2, sort_keys=True))
            return 0
        if args.command == "state-report":
            problems = state_integrity(args.dir)
            print(
                json.dumps(
                    {
                        "state_files": [p.as_posix() for p in state_files(args.dir)],
                        "problems": problems,
                        "overall": PASS if not problems else FAIL,
                    },
                    indent=2,
                    sort_keys=True,
                )
            )
            return 0 if not problems else 1
        if args.command == "stage":
            lifecycle: dict[str, Any] = {
                "stage_id": args.stage_id or args.stage,
                "stage_name": args.stage_name or args.stage,
                "started_at": args.started_at or "",
                "finished_at": args.finished_at or utc_now(),
                "duration_seconds": args.duration_seconds,
                "lifecycle_state": args.lifecycle_state,
                "evidence_files": args.evidence_file,
                "error_summary": args.error_summary or "",
            }
            write_stage(
                args.stage,
                args.status,
                args.method,
                args.output,
                evidence=args.evidence,
                details=args.details,
                commit=args.commit,
                lifecycle=lifecycle,
                ci_environment=parse_ci_environment(args.ci_env),
            )
            print(f"Wrote {args.output}")
            return 0
        if args.command == "summary":
            required = [name.strip() for name in args.required.split(",") if name.strip()]
            if not required:
                raise ValueError("--required must contain at least one stage")
            document = summarise(
                load_stages(args.search_dir),
                parse_results(args.result),
                required,
                args.output,
                markdown=args.markdown,
                expected_commit=args.commit,
                ci_environment=parse_ci_environment(args.ci_env),
            )
            print(f"Wrote {args.output}")
            return 0 if document["final_status"] == PASS else 1
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 4
    return 5


if __name__ == "__main__":
    raise SystemExit(main())
