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


def write_stage(
    stage: str,
    status: str,
    method: str,
    output: Path,
    evidence: list[str] | None = None,
    details: str | None = None,
    commit: str | None = None,
) -> dict[str, Any]:
    """Write one explicit stage evidence document."""
    if not stage.strip():
        raise ValueError("stage name must not be empty")
    if not method.strip():
        raise ValueError("evidence method must not be empty")
    document: dict[str, Any] = {
        "stage": stage,
        "status": normalise_status(status),
        "evidence_method": method,
        "evidence": evidence or [],
        "details": details or "",
        "git_commit": commit or "",
        "timestamp_utc": utc_now(),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return document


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
    stages["stage_evidence_integrity"] = {
        "stage": "stage_evidence_integrity",
        "status": FAIL if invalid else PASS,
        "evidence_method": "every stage-*.json must be valid JSON with a known status",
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
) -> dict[str, Any]:
    """Write a structured, auditable CI acceptance summary."""
    statuses = {name: stage_status(name, stages, results, expected_commit) for name in required}
    document: dict[str, Any] = {
        "schema": "lxos-ci-acceptance-1",
        "timestamp_utc": utc_now(),
        "required_stages": required,
        "expected_commit": expected_commit or "",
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
            "# LXOS-004 CI acceptance summary",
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

    summary_parser = subparsers.add_parser("summary", help="summarise all stage evidence")
    summary_parser.add_argument("--search-dir", type=Path, required=True)
    summary_parser.add_argument("--result", action="append", default=[])
    summary_parser.add_argument("--required", default=",".join(DEFAULT_REQUIRED))
    summary_parser.add_argument("--output", type=Path, required=True)
    summary_parser.add_argument("--markdown", type=Path)
    summary_parser.add_argument(
        "--commit", help="expected git commit for every stage that records one"
    )

    args = parser.parse_args(argv)
    try:
        if args.command == "stage":
            write_stage(
                args.stage,
                args.status,
                args.method,
                args.output,
                evidence=args.evidence,
                details=args.details,
                commit=args.commit,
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
            )
            print(f"Wrote {args.output}")
            return 0 if document["final_status"] == PASS else 1
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 4
    return 5


if __name__ == "__main__":
    raise SystemExit(main())
