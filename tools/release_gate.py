#!/usr/bin/env python3
"""Unified release gate with cross-evidence identity consistency (LXOS-008 TASK-03).

The gate consumes existing evidence documents and never repairs, upgrades or
fabricates a result.  Every report is indexed by the build identity fields it
declares; a missing key field stays NOT VERIFIED, a conflicting field blocks
release, and a report whose declared hash does not reproduce blocks release.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import build_execution_evidence as bee

RELEASE_READY = "RELEASE_READY"
RELEASE_BLOCKED = "RELEASE_BLOCKED"
RELEASE_NOT_VERIFIED = "RELEASE_NOT_VERIFIED"
PASS = "PASS"
FAIL = "FAIL"
NOT_VERIFIED = "NOT VERIFIED"
TIMEOUT = "TIMEOUT"
BLOCKED = "BLOCKED"
INVALID_EVIDENCE = "INVALID_EVIDENCE"
INDEPENDENCE_VERIFIED = "INDEPENDENCE_VERIFIED"
REPRO_VERDICTS = {"BYTE_REPRODUCIBLE", "FUNCTIONALLY_REPRODUCIBLE"}

# Worktree evaluation modes.  "auto" keeps the historical CLI behaviour (git
# status in --root).  "isolated" is only for callers that supply a real,
# separately created git worktree via --verification-root; it never accepts a
# boolean bypass or a directory that lacks git metadata.
WORKTREE_AUTO = "auto"
WORKTREE_ISOLATED = "isolated"
WORKTREE_EXPECTATIONS = (WORKTREE_AUTO, WORKTREE_ISOLATED)
# Only the untracked evidence directory copied into an isolated worktree is
# excluded from the cleanliness check; every other change still blocks.
DEFAULT_EVIDENCE_PREFIX = "build/"

# Canonical identity field -> accepted source document keys (case-insensitive).
FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "commit": ("source_commit", "commit_sha", "git_commit", "commit"),
    "build_id": ("build_id",),
    "source_tree_hash": ("source_tree_hash",),
    "build_config_hash": ("build_config_hash",),
    "iso_sha256": ("iso_sha256",),
    "manifest_sha256": ("manifest_sha256",),
    "identity_sha256": ("identity_sha256",),
    "ci_run_id": ("ci_run_id", "github_run_id", "run_id"),
    "ci_run_attempt": ("ci_run_attempt", "github_run_attempt", "run_attempt"),
    "workflow": ("ci_workflow", "workflow_identity", "workflow", "github_workflow"),
}
KEY_FIELDS = tuple(FIELD_ALIASES)
CLASSIC_LINK_FIELDS = ("commit", "build_id", "iso_sha256")
FULL_FIELDS = KEY_FIELDS
PRIORITY = (
    "identity",
    "build_info",
    "binding",
    "ci_metadata",
    "repro",
    "manifest",
    "ci_summary",
    "runtime",
    "chinese",
    "state_report",
    "apt",
    "execution",
)
REQUIRED_BY_LABEL: dict[str, tuple[str, ...]] = {
    "identity": FULL_FIELDS,
    "build_info": CLASSIC_LINK_FIELDS
    + ("manifest_sha256", "source_tree_hash", "build_config_hash"),
    "binding": FULL_FIELDS,
    "ci_metadata": CLASSIC_LINK_FIELDS + ("ci_run_id", "ci_run_attempt", "workflow"),
    "ci_summary": CLASSIC_LINK_FIELDS + ("ci_run_id", "ci_run_attempt", "workflow"),
    "state_report": CLASSIC_LINK_FIELDS,
    "apt": CLASSIC_LINK_FIELDS + ("manifest_sha256",),
    "runtime": CLASSIC_LINK_FIELDS,
    "chinese": CLASSIC_LINK_FIELDS,
    "repro": CLASSIC_LINK_FIELDS
    + ("manifest_sha256", "source_tree_hash", "build_config_hash", "identity_sha256"),
    "manifest": CLASSIC_LINK_FIELDS + ("manifest_sha256",),
    "execution": CLASSIC_LINK_FIELDS + ("source_tree_hash", "build_config_hash"),
    "execution_verification": CLASSIC_LINK_FIELDS,
}

EVIDENCE_DEFAULTS = {
    "identity": "build/iso/build-identity.json",
    "binding": "build/iso/artifact-binding.json",
    "ci_summary": "build/test/reports/ci-acceptance.json",
    "state_report": "build/test/reports/ci-stage-state-report.json",
    "apt": "build/iso/apt-provenance-verification.json",
    "runtime": "build/iso/runtime-evidence/runtime-evidence.json",
    "chinese": "build/iso/chinese-e2e/chinese-e2e.json",
    "repro": "build/release/reproducibility.json",
    "build_info": "build/iso/build-info.json",
    "manifest": "build/iso/package-manifest.json",
    "ci_metadata": "build/iso/ci-metadata.json",
    "execution": "build/iso/execution-evidence.json",
    "execution_verification": "build/test/reports/execution-verification.json",
}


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


def _file_sha256(path: Path | None) -> str:
    if path is None or not path.is_file():
        return ""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_text(root: Path, *args: str) -> str:
    """Return git stdout for a read-only command, or "" when it cannot be trusted."""
    try:
        proc = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)
    except OSError:
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _git_status(root: Path, *, evidence_prefix: str = "") -> tuple[str, int]:
    """Return (clean|dirty|unknown, number of unexpected status entries).

    ``evidence_prefix`` is only meaningful for an explicitly declared isolated
    verification worktree.  It suppresses the single collapsed untracked entry
    for the evidence copy (``?? build/``); tracked modifications and every
    other untracked path remain decisive.
    """
    try:
        proc = subprocess.run(
            ["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, check=False
        )
    except OSError:
        return "unknown", 0
    if proc.returncode != 0:
        return "unknown", 0
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    if evidence_prefix:
        directory = evidence_prefix.strip("/")
        ignored = {f"?? {directory}", f"?? {directory}/"}
        lines = [line for line in lines if line not in ignored]
    return ("dirty" if lines else "clean"), len(lines)


def _git_dirty(root: Path) -> str:
    return _git_status(root)[0]


def _validated_worktree_head(root: Path, expected_commit: str) -> tuple[str, str, str]:
    """Validate a real git worktree and return (HEAD, head_problem, binding_problem).

    A plain directory, a git repository subdirectory, or a tree without a
    resolvable HEAD is reported as a problem; none of them can produce PASS.
    """
    if not ((root / ".git").is_file() or (root / ".git").is_dir()):
        return "", "verification root has no .git file or directory", ""
    if _git_text(root, "rev-parse", "--is-inside-work-tree") != "true":
        return "", "verification root is not a git worktree", ""
    top = _git_text(root, "rev-parse", "--show-toplevel")
    if not top or Path(top).resolve() != root.resolve():
        return "", "verification root is not the top level of a git worktree", ""
    head = _git_text(root, "rev-parse", "HEAD")
    if len(head) not in (40, 64) or any(char not in "0123456789abcdef" for char in head):
        return "", "verification worktree has no resolvable HEAD commit", ""
    binding = ""
    if expected_commit and head != expected_commit:
        binding = f"verification worktree HEAD {head} is not the expected {expected_commit}"
    return head, "", binding


def _normalize_status(raw: object) -> str:
    """Map evidence statuses into one of three fail-closed gate statuses."""
    value = str(raw).strip().upper().replace(" ", "_")
    if value == PASS:
        return PASS
    if value in {FAIL, TIMEOUT, BLOCKED, INVALID_EVIDENCE, "NOT_REPRODUCIBLE"}:
        return FAIL
    return NOT_VERIFIED


def _canonical_hash(document: dict[str, Any]) -> str:
    payload = {k: v for k, v in document.items() if k not in {"report_sha256", "evidence_hash"}}
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
            "utf-8"
        )
    ).hexdigest()


def _norm_key(key: object) -> str:
    return str(key).strip().lower().replace("-", "_")


def _extract_identity(document: dict[str, Any]) -> dict[str, list[str]]:
    """Collect declared identity values, detecting intra-document conflicts."""
    found: dict[str, set[str]] = {field: set() for field in KEY_FIELDS}
    aliases = {alias: field for field, names in FIELD_ALIASES.items() for alias in names}

    def walk(node: object, depth: int = 0) -> None:
        if depth > 4 or not isinstance(node, dict):
            return
        for key, value in node.items():
            field = aliases.get(_norm_key(key))
            if field is not None and isinstance(value, (str, int)):
                text = str(value).strip()
                if text:
                    found[field].add(text)
            if isinstance(value, dict):
                walk(value, depth + 1)
            elif isinstance(value, list):
                for item in value[:50]:
                    if isinstance(item, dict):
                        walk(item, depth + 1)

    walk(document)
    return {field: sorted(values) for field, values in found.items() if values}


def evaluate_gate(
    root: Path,
    *,
    paths: dict[str, Path | None],
    attestation_key: bytes | None = None,
    attestation_key_problem: str | None = None,
    expected_commit: str | None = None,
    expected_workflow: str | None = None,
    verification_root: Path | None = None,
    worktree_expectation: str = WORKTREE_AUTO,
    verification_evidence_prefix: str = DEFAULT_EVIDENCE_PREFIX,
) -> dict[str, Any]:
    """Combine evidence into one fail-closed release decision.

    ``verification_root`` and ``worktree_expectation`` are an explicit,
    auditable contract for isolated callers such as the dual-path probe.  In
    ``WORKTREE_ISOLATED`` mode the gate validates that the supplied root is a
    real git worktree at the expected commit and checks *its* cleanliness.  The
    default ``WORKTREE_AUTO`` mode ignores both arguments and keeps the normal
    CLI behaviour of checking ``root``.  There is no boolean bypass: a missing,
    invalid, or dirty verification worktree can never yield PASS.
    """
    root = Path(root)
    verification_root = Path(verification_root) if verification_root is not None else None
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

    docs = {label: _load(paths.get(label)) for label in EVIDENCE_DEFAULTS}
    identities = {label: _extract_identity(doc) for label, doc in docs.items() if doc}

    # 1. Frozen build identity: schema and trust must both be current.
    identity = docs.get("identity") or {}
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
    elif str(identity.get("schema_version", 0)).isdigit() and int(identity["schema_version"]) < 3:
        add(
            "identity",
            "Frozen build identity",
            NOT_VERIFIED,
            "legacy identity schema predates complete input authentication",
            "schema_version>=3",
            str(identity.get("schema_version")),
        )
    elif not identity.get("input_manifest_sha256"):
        add(
            "identity",
            "Frozen build identity",
            NOT_VERIFIED,
            "complete build-input manifest hash is missing",
            "input_manifest_sha256",
            "absent",
        )
    else:
        add("identity", "Frozen build identity", PASS, "trusted identity from a clean tree")

    # 2. Strong artifact binding (explicit FAIL stays BLOCKED).
    binding = docs.get("binding") or {}
    binding_status = _normalize_status(binding.get("overall"))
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
            str(binding.get("overall", "no report")),
        )
    else:
        add(
            "binding",
            "Strong artifact binding",
            NOT_VERIFIED,
            "binding report missing or contains unverified checks",
            "PASS/no-unverified",
            str(binding.get("overall", "no report")),
        )

    # 3. Cloud CI acceptance and lifecycle integrity.
    ci = docs.get("ci_summary") or {}
    ci_status = _normalize_status(ci.get("final_status"))
    ci_env = ci.get("ci_environment")
    cloud = bool(isinstance(ci_env, dict) and ci_env.get("GITHUB_RUN_ID"))
    if ci_status == PASS and cloud:
        add("ci", "Cloud CI acceptance", PASS, "cloud run with explicit PASS stage evidence")
    elif ci_status == FAIL:
        add("ci", "Cloud CI acceptance", FAIL, "CI summary reports FAIL/TIMEOUT/BLOCKED")
    else:
        add(
            "ci",
            "Cloud CI acceptance",
            NOT_VERIFIED,
            "no real GitHub run id or no explicit PASS summary",
            "cloud PASS",
            str(ci.get("final_status", "no report")),
        )
    states = docs.get("state_report") or {}
    state_status = _normalize_status(states.get("overall"))
    if state_status == PASS and not states.get("problems"):
        add("lifecycle", "CI lifecycle state integrity", PASS, "all state files terminal and valid")
    elif state_status == FAIL or states.get("problems"):
        add("lifecycle", "CI lifecycle state integrity", FAIL, "stage state integrity problems")
    else:
        add("lifecycle", "CI lifecycle state integrity", NOT_VERIFIED, "no state report")

    # 4. Supply-chain and runtime evidence.
    apt = docs.get("apt") or {}
    apt_status = _normalize_status(apt.get("overall"))
    if apt_status == PASS:
        add("apt", "APT provenance integrity", PASS, "no false S3/S4 claims")
    elif apt_status == FAIL:
        add("apt", "APT provenance integrity", FAIL, "provenance evidence inconsistent")
    else:
        add("apt", "APT provenance integrity", NOT_VERIFIED, "no provenance audit report")

    runtime = docs.get("runtime") or {}
    runtime_status = _normalize_status(runtime.get("overall"))
    if runtime_status == PASS:
        add("runtime", "Runtime network/desktop evidence", PASS, "all required runtime checks PASS")
    elif runtime_status == FAIL:
        add(
            "runtime",
            "Runtime network/desktop evidence",
            FAIL,
            "runtime reports FAIL/TIMEOUT/BLOCKED/INVALID_EVIDENCE",
        )
    else:
        add("runtime", "Runtime network/desktop evidence", NOT_VERIFIED, "no runtime report")

    chinese = docs.get("chinese") or {}
    chinese_status = _normalize_status(chinese.get("overall"))
    if chinese_status == PASS:
        add(
            "chinese",
            "Chinese IME E2E evidence",
            PASS,
            "candidate selection and text commit observed",
        )
    elif chinese_status == FAIL:
        add(
            "chinese",
            "Chinese IME E2E evidence",
            FAIL,
            "Chinese IME stage reports FAIL/TIMEOUT/BLOCKED/INVALID_EVIDENCE",
        )
    else:
        add(
            "chinese",
            "Chinese IME E2E evidence",
            NOT_VERIFIED,
            "Chinese IME evidence is incomplete; OCR/selection not proven",
            "PASS",
            str(chinese.get("overall", "no report")),
        )

    # 5. Reproducibility and independent execution boundary.
    repro = docs.get("repro") or {}
    repro_verdict = str(repro.get("verdict", "")).strip().upper()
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
            "distinct CI run/attempt/runner and trusted attestation",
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
            "independence not proven (same host or no trusted attestation)",
            INDEPENDENCE_VERIFIED,
            independence or "absent",
        )

    # 6. LXOS-009: independent HMAC verification and real exit codes.  The
    # build job's self-reported attestation is never enough; the gate re-verifies
    # with its own protected key and refuses to accept failed finalize/verify.
    verification = docs.get("execution_verification") or {}
    verification_status = _normalize_status(verification.get("overall"))
    finalize_rc = verification.get("finalize_rc")
    verify_rc = verification.get("verify_rc")
    if not verification:
        add(
            "execution_verification",
            "Execution finalize/verify result",
            NOT_VERIFIED,
            "no execution verification report; exit codes are unknown",
            "finalize_rc=0/verify_rc=0",
            "absent",
        )
    elif (
        verification_status == PASS
        and finalize_rc == 0
        and verify_rc == 0
        and str(verification.get("failure_code") or "") in {"", bee.FAILURE_ATTESTATION_KEY_MISSING}
    ):
        add(
            "execution_verification",
            "Execution finalize/verify result",
            PASS,
            "finalize and verify both exited 0 with no hard failure"
            + (
                "; trust key absent (covered by release.attestation)"
                if verification.get("failure_code")
                else ""
            ),
        )
    else:
        add(
            "execution_verification",
            "Execution finalize/verify result",
            FAIL,
            "execution finalize/verify failed or reported a classified failure",
            "finalize_rc=0/verify_rc=0/PASS",
            f"finalize_rc={finalize_rc!r} verify_rc={verify_rc!r} "
            f"code={verification.get('failure_code')!r} status={verification.get('overall')!r}",
        )

    if attestation_key_problem:
        add(
            "attestation_key",
            "Independent verification key",
            FAIL,
            "supplied verification key is unreadable or invalid",
            "readable protected key",
            attestation_key_problem,
        )
    elif not attestation_key:
        add(
            "attestation",
            "Independent HMAC verification",
            NOT_VERIFIED,
            "release gate has no independent verification key; HMAC trust stays NOT VERIFIED",
            "verified attestation",
            "no key",
        )
    else:
        execution_doc = docs.get("execution") or {}
        att_status, att_detail = bee.attestation_status(execution_doc, key=attestation_key)
        if att_status == PASS:
            add(
                "attestation",
                "Independent HMAC verification",
                PASS,
                "attestation re-verified by release gate with its own protected key",
            )
        elif att_status == FAIL:
            add(
                "attestation",
                "Independent HMAC verification",
                FAIL,
                f"attestation failed independent verification: {att_detail}",
                "verified attestation",
                "invalid key or forged claims",
            )
        else:
            add(
                "attestation",
                "Independent HMAC verification",
                NOT_VERIFIED,
                f"no verifiable attestation: {att_detail}",
                "verified attestation",
                att_status,
            )

    # 7. Cross-evidence identity consistency.  The frozen identity is the
    # preferred anchor for each field; missing fields stay NOT VERIFIED.
    anchor: dict[str, str] = {}
    for field in KEY_FIELDS:
        for label in PRIORITY:
            anchor_values = identities.get(label, {}).get(field, [])
            if anchor_values:
                anchor[field] = anchor_values[0]
                break
        if field not in anchor:
            add(
                f"identity_fields.{field}",
                f"Identity anchor: {field}",
                NOT_VERIFIED,
                "no evidence document declares this required identity field",
                "one consistent value",
                "absent",
            )
        else:
            source_label = next(
                label
                for label in PRIORITY
                if anchor[field] in identities.get(label, {}).get(field, [])
            )
            add(
                f"identity_fields.{field}",
                f"Identity anchor: {field}",
                PASS,
                f"anchor taken from {source_label}",
                "one consistent value",
                anchor[field],
            )

    for label in PRIORITY:
        if label not in identities:
            continue
        declared_map = identities[label]
        required = REQUIRED_BY_LABEL[label]
        missing = [field for field in required if field not in declared_map]
        if missing:
            add(
                f"evidence_identity.{label}.missing",
                f"Identity coverage: {label}",
                NOT_VERIFIED,
                "required identity fields are absent; legacy report cannot be upgraded",
                ",".join(required),
                ",".join(missing) or "none",
            )
        for field, declared in declared_map.items():
            if len(declared) > 1:
                add(
                    f"evidence_identity.{label}.{field}",
                    f"Identity consistency: {label}.{field}",
                    FAIL,
                    "one evidence document declares conflicting values",
                    "one value",
                    ",".join(declared),
                )
            elif field in anchor and declared[0] != anchor[field]:
                add(
                    f"evidence_identity.{label}.{field}",
                    f"Identity consistency: {label}.{field}",
                    FAIL,
                    "evidence identity disagrees with the frozen build identity",
                    anchor[field],
                    declared[0],
                )

    # 8. Evidence hash integrity: a declared report hash must reproduce.
    for label, doc in docs.items():
        if not doc:
            continue
        declared_hash = doc.get("report_sha256", doc.get("evidence_hash"))
        if not isinstance(declared_hash, str) or not declared_hash:
            add(
                f"evidence_hash.{label}",
                f"Evidence hash: {label}",
                NOT_VERIFIED,
                "no declared report hash; report authenticity not proven",
                "reproducible report_sha256",
                "absent",
            )
        elif declared_hash != _canonical_hash(doc):
            add(
                f"evidence_hash.{label}",
                f"Evidence hash: {label}",
                FAIL,
                "declared report hash does not reproduce",
                _canonical_hash(doc),
                declared_hash,
            )
        else:
            add(
                f"evidence_hash.{label}",
                f"Evidence hash: {label}",
                PASS,
                "declared report hash reproduces from report content",
            )

    # 9. The verification workflow must check the very commit/workflow/ISO it
    # is releasing; an unbound gate cannot be trusted even if reports agree.
    anchor_commit = anchor.get("commit", "")
    if not expected_commit:
        add(
            "expected_commit",
            "Expected commit binding",
            NOT_VERIFIED,
            "release gate was not told which commit is being released",
            "explicit github.sha",
            "absent",
        )
    elif not anchor_commit:
        add(
            "expected_commit",
            "Expected commit binding",
            NOT_VERIFIED,
            "no commit in the frozen evidence anchor",
            expected_commit,
            "absent",
        )
    elif anchor_commit != expected_commit:
        add(
            "expected_commit",
            "Expected commit binding",
            FAIL,
            "evidence belongs to a different commit than the verification workflow",
            expected_commit,
            anchor_commit,
        )
    else:
        add(
            "expected_commit",
            "Expected commit binding",
            PASS,
            "evidence is bound to the workflow's exact commit",
            expected_commit,
            anchor_commit,
        )

    anchor_workflow = anchor.get("workflow", "")
    if not expected_workflow:
        add(
            "expected_workflow",
            "Expected workflow binding",
            NOT_VERIFIED,
            "release gate was not told which workflow is verifying",
            "explicit github.workflow",
            "absent",
        )
    elif not anchor_workflow:
        add(
            "expected_workflow",
            "Expected workflow binding",
            NOT_VERIFIED,
            "no workflow identity in the frozen evidence anchor",
            expected_workflow,
            "absent",
        )
    elif anchor_workflow != expected_workflow:
        add(
            "expected_workflow",
            "Expected workflow binding",
            FAIL,
            "evidence workflow identity disagrees with the verification workflow",
            expected_workflow,
            anchor_workflow,
        )
    else:
        add(
            "expected_workflow",
            "Expected workflow binding",
            PASS,
            "evidence is bound to the verification workflow identity",
            expected_workflow,
            anchor_workflow,
        )

    iso_path = paths.get("iso")
    actual_iso_hash = _file_sha256(iso_path)
    expected_iso_hash = anchor.get("iso_sha256", "")
    if not iso_path or not actual_iso_hash:
        add(
            "iso_hash",
            "Released ISO hash",
            NOT_VERIFIED,
            "the ISO to be released was not supplied to the gate",
            expected_iso_hash or "frozen ISO SHA256",
            "absent",
        )
    elif not expected_iso_hash:
        add(
            "iso_hash",
            "Released ISO hash",
            NOT_VERIFIED,
            "no ISO hash in the frozen evidence anchor",
            "frozen ISO SHA256",
            "absent",
        )
    elif actual_iso_hash != expected_iso_hash:
        add(
            "iso_hash",
            "Released ISO hash",
            FAIL,
            "the ISO bytes differ from the hash bound in the evidence",
            expected_iso_hash,
            actual_iso_hash,
        )
    else:
        add(
            "iso_hash",
            "Released ISO hash",
            PASS,
            "recomputed ISO SHA256 matches the frozen evidence anchor",
            expected_iso_hash,
            actual_iso_hash,
        )

    # 10. Repository must be committed and clean when the gate is evaluated.
    worktree_head = ""
    if worktree_expectation == WORKTREE_AUTO:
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
    elif worktree_expectation != WORKTREE_ISOLATED:
        add(
            "worktree",
            "Committed working tree",
            FAIL,
            f"unsupported worktree expectation: {worktree_expectation}",
            "auto|isolated",
            str(worktree_expectation),
        )
    elif verification_root is None:
        add(
            "worktree",
            "Committed working tree",
            FAIL,
            "isolated worktree expectation requires an explicit verification_root",
            "real git worktree",
            "absent",
        )
    else:
        worktree_head, head_problem, binding_problem = _validated_worktree_head(
            verification_root, expected_commit or anchor.get("commit", "")
        )
        if head_problem:
            add(
                "worktree",
                "Committed working tree",
                NOT_VERIFIED,
                head_problem,
                "real git worktree with HEAD",
                "unavailable",
            )
        elif binding_problem:
            add(
                "worktree",
                "Committed working tree",
                FAIL,
                binding_problem,
                expected_commit or anchor.get("commit", ""),
                worktree_head,
            )
        else:
            dirty, unexpected = _git_status(
                verification_root, evidence_prefix=verification_evidence_prefix
            )
            if dirty == "clean":
                add(
                    "worktree",
                    "Committed working tree",
                    PASS,
                    "isolated verification worktree is a real git worktree at the expected "
                    "commit with no unexpected changes"
                    + (
                        f" (the untracked {verification_evidence_prefix} evidence copy is excluded)"
                        if verification_evidence_prefix
                        else ""
                    ),
                )
            elif dirty == "dirty":
                add(
                    "worktree",
                    "Committed working tree",
                    FAIL,
                    f"isolated verification worktree has {unexpected} unexpected change(s)",
                    "clean worktree",
                    f"dirty ({unexpected} entries)",
                )
            else:
                add(
                    "worktree",
                    "Committed working tree",
                    NOT_VERIFIED,
                    "git status unavailable for the isolated verification worktree",
                )

    if any(check.status == FAIL for check in checks):
        overall = RELEASE_BLOCKED
    elif any(check.status == NOT_VERIFIED for check in checks):
        overall = RELEASE_NOT_VERIFIED
    else:
        overall = RELEASE_READY

    document: dict[str, Any] = {
        "schema_version": 2,
        "purpose": "unified release decision from existing evidence; never fabricates PASS",
        "identity_anchor": anchor,
        "attestation_scope": bee.ATTESTATION_SCOPE,
        "trust_boundaries": bee.TRUST_BOUNDARIES,
        "expected_commit": expected_commit or "",
        "expected_workflow": expected_workflow or "",
        "worktree_expectation": worktree_expectation,
        "verification_root": str(verification_root) if verification_root else "",
        "verification_head": worktree_head,
        "verification_evidence_prefix": (
            verification_evidence_prefix if worktree_expectation == WORKTREE_ISOLATED else ""
        ),
        "checks": [check.as_dict() for check in checks],
        "blocked_checks": [c.check_id for c in checks if c.status == FAIL],
        "unverified_checks": [c.check_id for c in checks if c.status == NOT_VERIFIED],
        "overall": overall,
    }
    document["report_sha256"] = _canonical_hash(document)
    return document


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    for key, help_text in EVIDENCE_DEFAULTS.items():
        parser.add_argument(
            f"--{key.replace('_', '-')}",
            type=Path,
            default=None,
            help=f"default: {help_text}",
        )
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument(
        "--iso",
        type=Path,
        default=None,
        help="ISO to be released; its SHA256 is recomputed by the gate",
    )
    parser.add_argument(
        "--expected-commit",
        default=None,
        help="exact github.sha the verification workflow is releasing",
    )
    parser.add_argument(
        "--expected-workflow",
        default=None,
        help="exact github.workflow identity of the verification workflow",
    )
    parser.add_argument(
        "--attestation-key",
        type=Path,
        default=None,
        help="independent verification key supplied only to the release-gate job",
    )
    parser.add_argument(
        "--verification-root",
        type=Path,
        default=None,
        help="real git worktree whose clean status is checked in isolated mode",
    )
    parser.add_argument(
        "--worktree-expectation",
        choices=WORKTREE_EXPECTATIONS,
        default=WORKTREE_AUTO,
        help="auto checks --root (CLI default); isolated requires --verification-root",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    paths: dict[str, Path | None] = {key: getattr(args, key) for key in EVIDENCE_DEFAULTS}
    paths["iso"] = args.iso
    for key in EVIDENCE_DEFAULTS:
        if paths[key] is None and (root / EVIDENCE_DEFAULTS[key]).is_file():
            paths[key] = root / EVIDENCE_DEFAULTS[key]
    # No implicit ISO discovery: an ISO that was not named explicitly cannot be
    # bound to the frozen evidence hash, so it stays NOT_VERIFIED.
    attestation_key: bytes | None = None
    attestation_key_problem: str | None = None
    if args.attestation_key:
        try:
            attestation_key = bee.load_attestation_key(args.attestation_key)
        except (OSError, ValueError) as exc:
            attestation_key_problem = f"{type(exc).__name__}: {exc}"
            print(f"ERROR: verification key unavailable: {exc}", file=sys.stderr)
    report = evaluate_gate(
        root,
        paths=paths,
        attestation_key=attestation_key,
        attestation_key_problem=attestation_key_problem,
        expected_commit=args.expected_commit,
        expected_workflow=args.expected_workflow,
        verification_root=args.verification_root,
        worktree_expectation=args.worktree_expectation,
    )
    output = args.output or root / "build" / "release" / "release-gate.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{output}: {report['overall']}")
    return 0 if report["overall"] == RELEASE_READY else 1


if __name__ == "__main__":
    raise SystemExit(main())
