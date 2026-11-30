#!/usr/bin/env python3
"""Dual-path cloud Release Gate probe (LXOS-011 TASK-4, LXOS-012 TASK-1).

Path A deliberately corrupts a copy of the downloaded evidence and requires the
real gate to block it.  Path B runs the real gate on the untouched evidence and
requires RELEASE_READY.  Both paths run in separate, real detached git worktrees
created from the evidence's source commit, so the blocking test can never
overwrite the evidence used for release and the gate's worktree check stays
meaningful instead of observing a non-git temporary directory.

The probe never asserts a verdict: it records the real gate's argv, exit code,
redacted stdout/stderr, report hash, report path, identity anchor and ISO SHA,
and validates those artifacts before accepting a result.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

PASS = "PASS"
FAIL = "FAIL"
NOT_VERIFIED = "NOT_VERIFIED"
SCHEMA_VERSION = 2
GATE_VERDICTS = {"RELEASE_READY", "RELEASE_BLOCKED", "RELEASE_NOT_VERIFIED"}
WORKTREE_EXPECTATION = "isolated"
EVIDENCE_PREFIX = "build/"
IDENTITY_COMMIT_KEYS = ("source_commit", "commit_sha", "git_commit", "commit")
MAX_SUMMARY = 120
SECRET_RE = re.compile(
    r"(?i)\b(secret|token|password|passphrase|private[_-]?key|attestation[_-]?key)"
    r"\b\s*[:=]\s*([^\s,;]+)"
)
LONG_TOKEN_RE = re.compile(r"\S{16,}")


def _canonical_hash(document: dict[str, Any]) -> str:
    payload = {k: v for k, v in document.items() if k not in {"report_sha256", "evidence_hash"}}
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


def _sha256_file(path: Path) -> str:
    if not path.is_file():
        return ""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _redact(value: str, replacements: dict[str, str]) -> str:
    for needle in sorted(replacements, key=len, reverse=True):
        value = value.replace(needle, replacements[needle])
    return value


def _safe_summary(text: str, replacements: dict[str, str]) -> str:
    """Summarize tool output without copying raw secrets or local paths."""
    redacted = SECRET_RE.sub(
        lambda match: f"{match.group(1)}=<REDACTED>", _redact(text, replacements)
    )
    digest = hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()
    lines = [line for line in redacted.splitlines() if line.strip()]
    preview = LONG_TOKEN_RE.sub("<REDACTED>", lines[0]) if lines else ""
    if len(preview) > MAX_SUMMARY:
        preview = preview[:MAX_SUMMARY] + "...<TRUNCATED>"
    return f"sha256={digest} lines={len(lines)} preview={preview}"


def _one_line(text: str) -> str:
    for line in text.splitlines():
        if line.strip():
            return line.strip()[:200]
    return "no diagnostic output"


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


def _iso_entry(build_root: Path) -> tuple[str, str] | None:
    index = _load(build_root / "release" / "artifact-index.json")
    files = index.get("files")
    for entry in files if isinstance(files, list) else []:
        if not isinstance(entry, dict):
            continue
        path = str(entry.get("path", ""))
        if path.startswith("iso/") and path.endswith(".iso"):
            return path, str(entry.get("sha256", ""))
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


def _git(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)


def _source_repository(source_repo: Path | None) -> tuple[Path | None, str]:
    """Resolve the real git repository that will supply the worktrees."""
    candidate = (source_repo or Path(__file__).resolve().parents[1]).resolve()
    try:
        top = _git(candidate, "rev-parse", "--show-toplevel")
    except OSError as exc:
        return None, f"source repository unavailable: {type(exc).__name__}"
    if top.returncode != 0 or not top.stdout.strip():
        return None, "source repository has no git metadata"
    root = Path(top.stdout.strip())
    try:
        head = _git(root, "rev-parse", "HEAD")
    except OSError:
        return None, "source repository HEAD is unavailable"
    if head.returncode != 0 or not head.stdout.strip():
        return None, "source repository has no HEAD commit"
    return root, ""


def _evidence_commit(evidence_root: Path) -> str:
    identity = _load(evidence_root / "iso" / "build-identity.json")
    for key in IDENTITY_COMMIT_KEYS:
        value = identity.get(key)
        if isinstance(value, (str, int)) and str(value).strip():
            return str(value).strip()
    return ""


def _create_worktree(
    source_repo: Path, destination: Path, commit: str
) -> tuple[Path | None, str, str]:
    """Create a real detached worktree at ``commit``; never fake git metadata."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        added = _git(source_repo, "worktree", "add", "--detach", str(destination), commit)
    except OSError as exc:
        return None, "", f"git worktree add could not start: {type(exc).__name__}"
    if added.returncode != 0:
        return None, "", f"git worktree add failed: {_one_line(added.stderr)}"
    worktree = destination
    if not ((worktree / ".git").is_file() or (worktree / ".git").is_dir()):
        return worktree, "", "created worktree has no .git metadata"
    head_result = _git(worktree, "rev-parse", "HEAD")
    head = head_result.stdout.strip() if head_result.returncode == 0 else ""
    if head != commit:
        return worktree, head, f"worktree HEAD {head or 'absent'} is not evidence commit {commit}"
    return worktree, head, ""


def _remove_worktree(source_repo: Path, worktree: Path | None) -> None:
    if worktree is None:
        return
    try:
        _git(source_repo, "worktree", "remove", "--force", str(worktree))
        _git(source_repo, "worktree", "prune")
    except OSError:
        pass


def _empty_path_result() -> dict[str, Any]:
    return {
        "exit_code": -1,
        "overall": "",
        "command_argv": [],
        "stdout": "",
        "stderr": "",
        "gate_report_path": "",
        "gate_report_sha256": "",
        "identity_anchor": {},
        "commit": "",
        "workflow": "",
        "iso_sha256": "",
        "worktree_path": "",
        "worktree_head": "",
    }


def _run_gate(
    python: Path,
    gate_script: Path,
    root: Path,
    output: Path,
    *,
    commit: str,
    workflow: str,
    iso_relative: str,
    attestation_key: Path | None,
    replacements: dict[str, str],
) -> dict[str, Any]:
    """Run the real gate as a subprocess and capture honest, redacted evidence."""
    command = [
        str(python),
        str(gate_script),
        "--root",
        str(root),
        "--verification-root",
        str(root),
        "--worktree-expectation",
        WORKTREE_EXPECTATION,
        "--expected-commit",
        commit,
        "--expected-workflow",
        workflow,
        "--iso",
        str(root / EVIDENCE_PREFIX / iso_relative),
        "--output",
        str(output),
    ]
    if attestation_key is not None:
        command.extend(["--attestation-key", str(attestation_key)])
    result: dict[str, Any] = {
        "command_argv": [_redact(part, replacements) for part in command],
        "gate_report_path": _redact(str(output), replacements),
        "gate_report_sha256": "",
        "exit_code": -1,
        "stdout": "",
        "stderr": "",
    }
    try:
        completed = subprocess.run(command, capture_output=True, text=True, check=False)
    except OSError as exc:
        result["stderr"] = f"gate could not be started: {type(exc).__name__}"
        return result
    result["exit_code"] = completed.returncode
    result["stdout"] = _safe_summary(completed.stdout, replacements)
    result["stderr"] = _safe_summary(completed.stderr, replacements)
    result["gate_report_sha256"] = _sha256_file(output)
    return result


def _validated_gate_report(
    path: Path,
    *,
    commit: str,
    workflow: str,
    iso_sha256: str,
    verification_root: Path,
) -> tuple[dict[str, Any], list[str]]:
    """Accept a gate verdict only if the report itself is authentic and bound."""
    document = _load(path)
    if not document:
        return {}, ["gate report is missing or unreadable"]
    problems: list[str] = []
    if document.get("report_sha256") != _canonical_hash(document):
        problems.append("gate report hash does not reproduce from its content")
    if document.get("overall") not in GATE_VERDICTS:
        problems.append("gate report has no recognized overall verdict")
    anchor = document.get("identity_anchor")
    if not isinstance(anchor, dict):
        anchor = {}
        problems.append("gate report has no identity anchor")
    else:
        for field, expected in (
            ("commit", commit),
            ("workflow", workflow),
            ("iso_sha256", iso_sha256),
        ):
            if not expected or anchor.get(field) != expected:
                problems.append(f"gate identity anchor {field} is not bound to the probe")
    if document.get("expected_commit") != commit or document.get("expected_workflow") != workflow:
        problems.append("gate report expected context differs from the probe's context")
    if document.get("worktree_expectation") != WORKTREE_EXPECTATION:
        problems.append("gate did not evaluate an isolated worktree")
    if document.get("verification_root") != str(verification_root):
        problems.append("gate report does not name the verified worktree")
    checks = document.get("checks")
    if not isinstance(checks, list):
        problems.append("gate report has no check list")
    else:
        worktree_check = next(
            (
                check
                for check in checks
                if isinstance(check, dict) and check.get("check_id") == "release.worktree"
            ),
            None,
        )
        if not worktree_check:
            problems.append("gate report has no isolated worktree check")
        elif document.get("overall") == "RELEASE_READY" and worktree_check.get("status") != PASS:
            problems.append("gate claimed RELEASE_READY without a clean isolated worktree")
    return document, problems


def run_probe(
    evidence_root: Path,
    *,
    python: Path = Path(sys.executable),
    commit: str,
    workflow: str,
    attestation_key: Path | None = None,
    gate_script: Path | None = None,
    source_repo: Path | None = None,
) -> dict[str, Any]:
    """Run both paths in real git worktrees and return an honest, secret-free report.

    ``gate_script`` is an explicit test-only override; production callers must
    leave it unset so the real ``tools/release_gate.py`` is executed.
    """
    evidence_root = Path(evidence_root)
    python = Path(python)
    script = (
        Path(gate_script)
        if gate_script is not None
        else Path(__file__).resolve().parent / "release_gate.py"
    )
    checks: list[dict[str, str]] = []
    results = {"path_a": _empty_path_result(), "path_b": _empty_path_result()}
    source: Path | None = None
    base_commit = ""
    overall = PASS

    def add(name: str, status: str, detail: str) -> None:
        checks.append({"name": name, "status": status, "detail": _redact(detail, replacements)})

    def note(status: str) -> None:
        nonlocal overall
        if status == FAIL:
            overall = FAIL
        elif status == NOT_VERIFIED and overall != FAIL:
            overall = NOT_VERIFIED

    def finalize() -> dict[str, Any]:
        document: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "purpose": "cloud dual-path Release Gate execution; no synthesized PASS",
            "worktree_expectation": WORKTREE_EXPECTATION,
            "evidence_prefix": EVIDENCE_PREFIX,
            "source_repository": _redact(str(source), replacements) if source else "",
            "source_commit": base_commit,
            "commit": commit,
            "workflow": workflow,
            "attestation_key_supplied": attestation_key is not None,
            "path_a": results["path_a"],
            "path_b": results["path_b"],
            "checks": checks,
            "overall": overall,
        }
        document["report_sha256"] = _canonical_hash(document)
        return document

    with tempfile.TemporaryDirectory(prefix="lxos-release-gate-probe-") as temp_name:
        temp = Path(temp_name)
        replacements = {str(temp): "<PROBE_TEMP>"}
        if attestation_key is not None:
            replacements[str(attestation_key)] = "<ATTESTATION_KEY>"
        worktrees: dict[str, Path | None] = {"path_a": None, "path_b": None}
        try:
            source, problem = _source_repository(source_repo)
            if problem:
                add("source_repository", NOT_VERIFIED, problem)
                note(NOT_VERIFIED)
                return finalize()
            assert source is not None
            add("source_repository", PASS, f"real git source repository at {source}")

            evidence_commit = _evidence_commit(evidence_root)
            if evidence_commit and evidence_commit != commit:
                add(
                    "commit_binding",
                    FAIL,
                    f"evidence source commit {evidence_commit} differs from {commit}",
                )
                note(FAIL)
                return finalize()
            base_commit = evidence_commit or commit
            if evidence_commit:
                exists = _git(source, "cat-file", "-e", f"{base_commit}^{{commit}}")
                if exists.returncode != 0:
                    add(
                        "source_commit",
                        NOT_VERIFIED,
                        f"evidence commit {base_commit} is absent from the source repository",
                    )
                    note(NOT_VERIFIED)
                    return finalize()
                add("source_commit", PASS, f"worktrees created from evidence commit {base_commit}")
            else:
                add(
                    "source_commit",
                    PASS,
                    "build identity declares no source commit; "
                    f"using workflow commit {base_commit}",
                )

            for name in ("path_a", "path_b"):
                worktree, head, problem = _create_worktree(source, temp / name / "wt", base_commit)
                worktrees[name] = worktree
                results[name]["worktree_path"] = (
                    _redact(str(worktree), replacements) if worktree else ""
                )
                results[name]["worktree_head"] = head
                if problem:
                    add(f"{name}_worktree", NOT_VERIFIED, problem)
                    note(NOT_VERIFIED)
                    return finalize()
                add(f"{name}_worktree", PASS, f"real detached git worktree at {head}")

            for name in ("path_a", "path_b"):
                worktree = worktrees[name]
                assert worktree is not None
                problems = _copy_evidence(evidence_root, worktree)
                if problems:
                    for problem in problems:
                        add(f"{name}_evidence_copy", NOT_VERIFIED, problem)
                        note(NOT_VERIFIED)
                    return finalize()
                add(
                    f"{name}_evidence_copy",
                    PASS,
                    "build-prefix-stripped evidence copied into worktree/build",
                )

            path_b_worktree = worktrees["path_b"]
            assert path_b_worktree is not None
            iso_entry = _iso_entry(path_b_worktree / "build")
            if iso_entry is None:
                add("iso_located", NOT_VERIFIED, "artifact index declares no ISO path")
                note(NOT_VERIFIED)
                return finalize()
            iso_relative, declared_iso_sha = iso_entry
            iso_file = path_b_worktree / "build" / iso_relative
            actual_iso_sha = _sha256_file(iso_file)
            if not actual_iso_sha:
                add("iso_located", NOT_VERIFIED, f"declared ISO is absent: {iso_relative}")
                note(NOT_VERIFIED)
                return finalize()
            if declared_iso_sha and declared_iso_sha != actual_iso_sha:
                add(
                    "iso_index_hash",
                    NOT_VERIFIED,
                    f"artifact index ISO SHA {declared_iso_sha} differs from {actual_iso_sha}",
                )
                note(NOT_VERIFIED)
                return finalize()
            add("iso_located", PASS, f"iso={iso_relative} sha256={actual_iso_sha}")

            path_a_worktree = worktrees["path_a"]
            assert path_a_worktree is not None
            corrupt_problem = _corrupt_reproducibility(path_a_worktree / "build")
            if corrupt_problem:
                add("path_a_injection", NOT_VERIFIED, corrupt_problem)
                note(NOT_VERIFIED)
                return finalize()
            add(
                "path_a_injection",
                PASS,
                "reproducibility verdict changed with a recomputed canonical hash",
            )

            for name in ("path_a", "path_b"):
                worktree = worktrees[name]
                assert worktree is not None
                run = _run_gate(
                    python,
                    script,
                    worktree,
                    temp / name / "gate-report.json",
                    commit=commit,
                    workflow=workflow,
                    iso_relative=iso_relative,
                    attestation_key=attestation_key,
                    replacements=replacements,
                )
                report, problems = _validated_gate_report(
                    temp / name / "gate-report.json",
                    commit=commit,
                    workflow=workflow,
                    iso_sha256=actual_iso_sha,
                    verification_root=worktree,
                )
                results[name].update(run)
                results[name]["overall"] = str(report.get("overall", ""))
                anchor = report.get("identity_anchor")
                if isinstance(anchor, dict):
                    results[name]["identity_anchor"] = anchor
                    results[name]["commit"] = str(anchor.get("commit", ""))
                    results[name]["workflow"] = str(anchor.get("workflow", ""))
                    results[name]["iso_sha256"] = str(anchor.get("iso_sha256", ""))
                for problem in problems:
                    add(f"{name}_report_integrity", NOT_VERIFIED, problem)
                    note(NOT_VERIFIED)
                trusted = not problems
                if name == "path_a":
                    if not trusted:
                        add(
                            "path_a_blocked",
                            NOT_VERIFIED,
                            "gate report failed validation; its verdict was not accepted",
                        )
                    elif run["exit_code"] == 0 or report.get("overall") != "RELEASE_BLOCKED":
                        add(
                            "path_a_blocked",
                            FAIL,
                            "gate did not block corrupted evidence "
                            f"(rc={run['exit_code']}, "
                            f"overall={results[name]['overall'] or 'absent'})",
                        )
                        note(FAIL)
                    else:
                        add(
                            "path_a_blocked",
                            PASS,
                            "corrupted evidence blocked with a non-zero exit",
                        )
                elif not trusted:
                    add(
                        "path_b_ready",
                        NOT_VERIFIED,
                        "gate report failed validation; its verdict was not accepted",
                    )
                elif run["exit_code"] != 0 or report.get("overall") != "RELEASE_READY":
                    add(
                        "path_b_ready",
                        FAIL,
                        "real evidence did not reach RELEASE_READY "
                        f"(rc={run['exit_code']}, overall={results[name]['overall'] or 'absent'})",
                    )
                    note(FAIL)
                else:
                    add("path_b_ready", PASS, "real evidence reached RELEASE_READY")
            return finalize()
        finally:
            for worktree in worktrees.values():
                if source is not None:
                    _remove_worktree(source, worktree)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-root", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--workflow", required=True)
    parser.add_argument("--attestation-key", type=Path, default=None)
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    parser.add_argument("--source-repo", type=Path, default=None)
    parser.add_argument(
        "--gate-script",
        type=Path,
        default=None,
        help="explicit test-only override; production uses the real tools/release_gate.py",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    document = run_probe(
        args.evidence_root,
        python=args.python,
        commit=args.commit,
        workflow=args.workflow,
        attestation_key=args.attestation_key,
        gate_script=args.gate_script,
        source_repo=args.source_repo,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(document, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(f"{args.output}: {document['overall']}")
    return 0 if document["overall"] == PASS else 1


if __name__ == "__main__":
    raise SystemExit(main())
