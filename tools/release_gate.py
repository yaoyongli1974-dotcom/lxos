#!/usr/bin/env python3
"""Unified, fail-closed release gate (LXOS-007 P0).

The gate consumes *existing evidence documents* and never repairs, upgrades or
fabricates a result.  A missing/unreadable report is NOT VERIFIED; a report
that explicitly fails is BLOCKED.  Only a complete, trusted, cloud-backed,
independently reproduced evidence chain yields RELEASE_READY.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

RELEASE_READY = "RELEASE_READY"
RELEASE_BLOCKED = "RELEASE_BLOCKED"
RELEASE_NOT_VERIFIED = "RELEASE_NOT_VERIFIED"
PASS = "PASS"
FAIL = "FAIL"
NOT_VERIFIED = "NOT VERIFIED"
INDEPENDENCE_VERIFIED = "INDEPENDENCE_VERIFIED"
REPRO_VERDICTS = {"BYTE_REPRODUCIBLE", "FUNCTIONALLY_REPRODUCIBLE"}


@dataclass(frozen=True)
class GateCheck:
    check_id: str
    check_name: str
    status: str
    detail: str
    expected: str
    actual: str
    evidence: str

    def as_dict(self) -> dict[str, str]:
        return {
            "check_id": self.check_id,
            "check_name": self.check_name,
            "status": self.status,
            "detail": self.detail,
            "expected": self.expected,
            "actual": self.actual,
            "evidence": self.evidence,
        }


def _load(path: Path | None) -> dict[str, Any]:
    if path is None or not path.is_file():
        return {}
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return document if isinstance(document, dict) else {}


def _git_dirty(root: Path) -> str:
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, check=False
        )
    except OSError:
        return "unknown"
    if proc.returncode != 0:
        return "unknown"
    return "dirty" if proc.stdout.strip() else "clean"


def evaluate_gate(root: Path, *, paths: dict[str, Path | None]) -> dict[str, Any]:
    """Combine evidence into one release decision."""
    root = Path(root)
    checks: list[GateCheck] = []

    def add(
        key: str, name: str, status: str, detail: str, expected: str = "", actual: str = ""
    ) -> None:
        path = paths.get(key)
        checks.append(
            GateCheck(
                f"release.{key}",
                name,
                status,
                detail,
                expected,
                actual,
                str(path) if path else "not supplied",
            )
        )

    def verdict(doc: dict[str, Any], field: str = "overall") -> str:
        return str(doc.get(field, "")).strip().upper().replace(" ", "_")

    # 1. Frozen build identity.
    identity = _load(paths.get("identity"))
    if not identity:
        add("identity", "Frozen build identity", NOT_VERIFIED, "no readable build-identity.json")
    elif identity.get("build_type") != "trusted" or identity.get("source_dirty") is not False:
        add(
            "identity",
            "Frozen build identity",
            FAIL,
            "release requires a trusted, clean-tree identity",
            "trusted/clean",
            f"{identity.get('build_type')}/{identity.get('source_dirty')}",
        )
    else:
        add(
            "identity",
            "Frozen build identity",
            PASS,
            "trusted identity from a clean tree",
            "trusted/clean",
            "trusted/clean",
        )

    # 2. Strong artifact binding.
    binding = _load(paths.get("binding"))
    binding_status = verdict(binding)
    if (
        binding_status == PASS
        and not binding.get("failed_checks")
        and not binding.get("unverified_checks")
    ):
        add("binding", "Strong artifact binding", PASS, "all required binding checks PASS")
    elif binding_status == FAIL or binding.get("failed_checks"):
        add(
            "binding",
            "Strong artifact binding",
            FAIL,
            "binding has failed checks",
            "PASS/no-failures",
            binding_status or "no report",
        )
    else:
        add(
            "binding",
            "Strong artifact binding",
            NOT_VERIFIED,
            "binding report missing or contains unverified checks",
            "PASS/no-unverified",
            binding_status or "no report",
        )

    # 3. Cloud CI acceptance and lifecycle integrity.
    ci = _load(paths.get("ci_summary"))
    ci_status = verdict(ci, "final_status")
    cloud = (
        bool(ci.get("ci_environment", {}).get("GITHUB_RUN_ID"))
        if isinstance(ci.get("ci_environment"), dict)
        else False
    )
    if ci_status == PASS and cloud:
        add("ci", "Cloud CI acceptance", PASS, "cloud run with explicit PASS stage evidence")
    elif ci_status == FAIL:
        add("ci", "Cloud CI acceptance", FAIL, "CI summary reports FAIL")
    else:
        add(
            "ci",
            "Cloud CI acceptance",
            NOT_VERIFIED,
            "no real GitHub run id or no explicit PASS summary",
            "cloud PASS",
            ci_status or "no report",
        )
    states = _load(paths.get("state_report"))
    state_status = verdict(states)
    if state_status == PASS and not states.get("problems"):
        add("lifecycle", "CI lifecycle state integrity", PASS, "all state files terminal and valid")
    elif state_status == FAIL or states.get("problems"):
        add("lifecycle", "CI lifecycle state integrity", FAIL, "stage state integrity problems")
    else:
        add("lifecycle", "CI lifecycle state integrity", NOT_VERIFIED, "no state report")

    # 4. Supply-chain and runtime evidence.
    apt = _load(paths.get("apt"))
    apt_status = verdict(apt)
    if apt_status == PASS:
        add("apt", "APT provenance integrity", PASS, "no false S3/S4 claims")
    elif apt_status == FAIL:
        add("apt", "APT provenance integrity", FAIL, "provenance evidence inconsistent")
    else:
        add("apt", "APT provenance integrity", NOT_VERIFIED, "no provenance audit report")

    runtime = _load(paths.get("runtime"))
    runtime_status = verdict(runtime)
    if runtime_status == PASS:
        add("runtime", "Runtime network/desktop evidence", PASS, "all required runtime checks PASS")
    elif runtime_status == FAIL:
        add("runtime", "Runtime network/desktop evidence", FAIL, "runtime checks failed")
    else:
        add("runtime", "Runtime network/desktop evidence", NOT_VERIFIED, "no runtime report")

    chinese = _load(paths.get("chinese"))
    chinese_status = verdict(chinese)
    if chinese_status == PASS:
        add(
            "chinese",
            "Chinese IME E2E evidence",
            PASS,
            "candidate selection and text commit observed",
        )
    else:
        add(
            "chinese",
            "Chinese IME E2E evidence",
            NOT_VERIFIED,
            "Chinese IME evidence is incomplete; OCR/selection not proven",
            "PASS",
            chinese_status or "no report",
        )

    # 5. Reproducibility and independent execution boundary.
    repro = _load(paths.get("repro"))
    repro_verdict = verdict(repro, "verdict")
    if repro_verdict in REPRO_VERDICTS:
        add(
            "repro",
            "Reproducibility verdict",
            PASS,
            f"verdict={repro_verdict}",
            "BYTE/FUNCTIONALLY_REPRODUCIBLE",
            repro_verdict,
        )
    elif repro_verdict == "NOT_REPRODUCIBLE":
        add("repro", "Reproducibility verdict", FAIL, "builds differ functionally")
    else:
        add(
            "repro",
            "Reproducibility verdict",
            NOT_VERIFIED,
            "no valid reproducibility verdict",
            "BYTE/FUNCTIONALLY_REPRODUCIBLE",
            repro_verdict or "no report",
        )
    independence = ""
    for record in repro.get("checks", []) if isinstance(repro.get("checks"), list) else []:
        if isinstance(record, dict) and str(record.get("name")) == "independent_execution":
            independence = str(record.get("detail", "")).replace("independence=", "")
            break
    if independence == INDEPENDENCE_VERIFIED:
        add(
            "independence",
            "Independent build boundary",
            PASS,
            "distinct CI run/attempt/runner and unique nonces",
        )
    elif independence == "INDEPENDENCE_FAILED":
        add(
            "independence",
            "Independent build boundary",
            FAIL,
            "execution evidence contradicts independence",
        )
    else:
        add(
            "independence",
            "Independent build boundary",
            NOT_VERIFIED,
            "independence not proven (same host or no evidence)",
            INDEPENDENCE_VERIFIED,
            independence or "absent",
        )

    # 6. Repository must be committed and clean when the gate is evaluated.
    dirty = _git_dirty(root)
    if dirty == "clean":
        add("worktree", "Committed working tree", PASS, "no uncommitted source changes")
    elif dirty == "dirty":
        add(
            "worktree",
            "Committed working tree",
            FAIL,
            "release cannot be evaluated from a dirty working tree",
        )
    else:
        add("worktree", "Committed working tree", NOT_VERIFIED, "git status unavailable")

    if any(check.status == FAIL for check in checks):
        overall = RELEASE_BLOCKED
    elif any(check.status == NOT_VERIFIED for check in checks):
        overall = RELEASE_NOT_VERIFIED
    else:
        overall = RELEASE_READY

    document: dict[str, Any] = {
        "schema_version": 1,
        "purpose": "unified release decision from existing evidence; never fabricates PASS",
        "checks": [check.as_dict() for check in checks],
        "blocked_checks": [c.check_id for c in checks if c.status == FAIL],
        "unverified_checks": [c.check_id for c in checks if c.status == NOT_VERIFIED],
        "overall": overall,
    }
    document["report_sha256"] = hashlib.sha256(
        json.dumps(
            {k: v for k, v in document.items() if k != "report_sha256"},
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    return document


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    for key, default in (
        ("identity", "build/iso/build-identity.json"),
        ("binding", "build/iso/artifact-binding.json"),
        ("ci-summary", "build/test/reports/ci-acceptance.json"),
        ("state-report", "build/test/reports/ci-stage-state-report.json"),
        ("apt", "build/iso/apt-provenance-verification.json"),
        ("runtime", "build/iso/runtime-evidence/runtime-evidence.json"),
        ("chinese", "build/iso/chinese-e2e/chinese-e2e.json"),
        ("repro", "build/release/reproducibility.json"),
    ):
        parser.add_argument(f"--{key}", type=Path, default=None, help=default)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    root = args.root.resolve()
    keys = (
        "identity",
        "binding",
        "ci_summary",
        "state_report",
        "apt",
        "runtime",
        "chinese",
        "repro",
    )
    paths: dict[str, Path | None] = {key: getattr(args, key.replace("-", "_")) for key in keys}
    defaults = {
        "identity": "build/iso/build-identity.json",
        "binding": "build/iso/artifact-binding.json",
        "ci_summary": "build/test/reports/ci-acceptance.json",
        "state_report": "build/test/reports/ci-stage-state-report.json",
        "apt": "build/iso/apt-provenance-verification.json",
        "runtime": "build/iso/runtime-evidence/runtime-evidence.json",
        "chinese": "build/iso/chinese-e2e/chinese-e2e.json",
        "repro": "build/release/reproducibility.json",
    }
    for key, path in paths.items():
        if path is None and (root / defaults[key]).is_file():
            paths[key] = root / defaults[key]
    report = evaluate_gate(root, paths=paths)
    output = args.output or root / "build" / "release" / "release-gate.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{output}: {report['overall']}")
    return 0 if report["overall"] == RELEASE_READY else 1


if __name__ == "__main__":
    raise SystemExit(main())
