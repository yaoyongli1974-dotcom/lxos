#!/usr/bin/env python3
"""Dual-path cloud Release Gate probe (LXOS-011 TASK-4).

Path A deliberately corrupts a copy of the downloaded evidence and requires the
real gate to block it.  Path B runs the real gate on the untouched evidence and
requires RELEASE_READY.  The two paths use isolated temporary copies, so the
blocking test can never overwrite the evidence used for release.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

PASS = "PASS"
FAIL = "FAIL"
NOT_VERIFIED = "NOT_VERIFIED"
SCHEMA_VERSION = 1


def _canonical_hash(document: dict[str, Any]) -> str:
    payload = {k: v for k, v in document.items() if k != "report_sha256"}
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
            "utf-8"
        )
    ).hexdigest()


def _load(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return document if isinstance(document, dict) else {}


def _write_document(path: Path, document: dict[str, Any]) -> None:
    document["report_sha256"] = _canonical_hash(document)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def _copy_evidence(source: Path, destination: Path) -> list[str]:
    """Copy the build-prefix-stripped artifact into a fresh ``build/`` tree."""
    if not source.is_dir():
        return [f"evidence root is not a directory: {source}"]
    problems: list[str] = []
    build_root = destination / "build"
    build_root.mkdir(parents=True, exist_ok=True)
    for item in sorted(source.rglob("*")):
        relative = item.relative_to(source)
        target = build_root / relative
        if item.is_symlink() or (not item.is_file() and not item.is_dir()):
            problems.append(f"unsupported evidence entry: {relative.as_posix()}")
            continue
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(item, target, follow_symlinks=False)
    return problems


def _iso_relative_path(build_root: Path) -> str | None:
    index = _load(build_root / "release" / "artifact-index.json")
    for entry in index.get("files", []) if isinstance(index.get("files"), list) else []:
        if not isinstance(entry, dict):
            continue
        path = str(entry.get("path", ""))
        if path.startswith("iso/") and path.endswith(".iso"):
            return path
    return None


def _corrupt_reproducibility(build_root: Path) -> str | None:
    path = build_root / "release" / "reproducibility.json"
    document = _load(path)
    if not document:
        return "reproducibility report missing or unreadable"
    if "verdict" not in document:
        return "reproducibility report has no verdict"
    document["verdict"] = "NOT_REPRODUCIBLE"
    _write_document(path, document)
    return None


def _run_gate(
    python: Path,
    root: Path,
    output: Path,
    *,
    commit: str,
    workflow: str,
    iso_relative: str,
    attestation_key: Path | None,
) -> int:
    command = [
        str(python),
        str(Path(__file__).resolve().parent / "release_gate.py"),
        "--root",
        str(root),
        "--expected-commit",
        commit,
        "--expected-workflow",
        workflow,
        "--iso",
        str(root / iso_relative),
        "--output",
        str(output),
    ]
    if attestation_key is not None:
        command.extend(["--attestation-key", str(attestation_key)])
    completed = subprocess.run(command, capture_output=True, text=True, check=False)
    returncode = completed.returncode
    del completed  # stdout/stderr intentionally not copied into the report
    return returncode


def run_probe(
    evidence_root: Path,
    *,
    python: Path = Path(sys.executable),
    commit: str,
    workflow: str,
    attestation_key: Path | None = None,
) -> dict[str, Any]:
    """Run both paths and return an honest, secret-free report."""
    checks: list[dict[str, str]] = []

    def add(name: str, status: str, detail: str) -> None:
        checks.append({"name": name, "status": status, "detail": detail})

    overall = PASS
    block_rc = -1
    pass_rc = -1
    block_verdict = ""
    pass_verdict = ""

    with tempfile.TemporaryDirectory(prefix="lxos-release-gate-probe-") as temp_name:
        temp = Path(temp_name)
        block_root = temp / "path-a"
        pass_root = temp / "path-b"
        problems = _copy_evidence(evidence_root, block_root)
        problems += _copy_evidence(evidence_root, pass_root)
        if problems:
            for problem in problems:
                add("evidence_copy", NOT_VERIFIED, problem)
            overall = NOT_VERIFIED
        iso_relative = _iso_relative_path(pass_root / "build")
        if not iso_relative:
            add("iso_located", NOT_VERIFIED, "artifact index declares no ISO path")
            overall = NOT_VERIFIED
        else:
            add("iso_located", PASS, f"iso={iso_relative}")

        if overall != PASS or not iso_relative:
            block_verdict = pass_verdict = ""
        else:
            corrupt_problem = _corrupt_reproducibility(block_root / "build")
            if corrupt_problem:
                add("path_a_injection", NOT_VERIFIED, corrupt_problem)
                overall = NOT_VERIFIED
            else:
                add("path_a_injection", PASS, "reproducibility verdict changed to NOT_REPRODUCIBLE")
                block_rc = _run_gate(
                    python,
                    block_root,
                    block_root / "path-a.json",
                    commit=commit,
                    workflow=workflow,
                    iso_relative=iso_relative,
                    attestation_key=attestation_key,
                )
                block_report = _load(block_root / "path-a.json")
                block_verdict = str(block_report.get("overall", ""))
                if block_rc == 0 or block_verdict != "RELEASE_BLOCKED":
                    add(
                        "path_a_blocked",
                        FAIL,
                        "gate did not block invalid evidence "
                        f"(rc={block_rc}, overall={block_verdict or 'absent'})",
                    )
                    overall = FAIL
                else:
                    add("path_a_blocked", PASS, "invalid evidence blocked with non-zero exit")

            pass_rc = _run_gate(
                python,
                pass_root,
                pass_root / "path-b.json",
                commit=commit,
                workflow=workflow,
                iso_relative=iso_relative,
                attestation_key=attestation_key,
            )
            pass_report = _load(pass_root / "path-b.json")
            pass_verdict = str(pass_report.get("overall", ""))
            if pass_rc != 0 or pass_verdict != "RELEASE_READY":
                add(
                    "path_b_ready",
                    FAIL,
                    "real evidence did not reach RELEASE_READY "
                    f"(rc={pass_rc}, overall={pass_verdict or 'absent'})",
                )
                overall = FAIL
            else:
                add("path_b_ready", PASS, "real evidence reached RELEASE_READY")

    document: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "purpose": "cloud dual-path Release Gate execution; no synthesized PASS",
        "path_a": {
            "name": "blocking path",
            "exit_code": block_rc,
            "overall": block_verdict,
            "expected_nonzero": True,
        },
        "path_b": {
            "name": "release path",
            "exit_code": pass_rc,
            "overall": pass_verdict,
            "expected_ready": True,
        },
        "checks": checks,
        "overall": overall,
    }
    document["report_sha256"] = _canonical_hash(document)
    return document


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--workflow", required=True)
    parser.add_argument("--attestation-key", type=Path, default=None)
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    document = run_probe(
        args.evidence_root,
        python=args.python,
        commit=args.commit,
        workflow=args.workflow,
        attestation_key=args.attestation_key,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(document, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(f"{args.output}: {document['overall']}")
    return 0 if document["overall"] == PASS else 1


if __name__ == "__main__":
    raise SystemExit(main())
