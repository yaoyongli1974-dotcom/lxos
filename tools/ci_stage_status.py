#!/usr/bin/env python3
"""Record and summarise CI stage evidence without inventing PASS results.

A job succeeding only proves that its steps exited zero.  A stage is PASS
only when that job wrote an explicit stage evidence file.  This module keeps
those two facts separate so that a skipped, blocked or evidence-less job can
never be reported as a successful build or boot test.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable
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

# Stage lifecycle. A stage is created as RUNNING, then closed exactly once with
# a terminal status. Illegal transitions and unfinished stages are evidence of
# an incomplete CI run, never of success.
RUNNING = "RUNNING"
TERMINAL_STATUSES = frozenset({PASS, FAIL, BLOCKED, TIMEOUT, SKIP, NOT_VERIFIED})
LEGAL_TRANSITIONS: dict[str, frozenset[str]] = {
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
    """Write JSON atomically so a crash never leaves a half-written stage file."""
    import os

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".tmp")
    temporary.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    os.replace(temporary, output)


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
