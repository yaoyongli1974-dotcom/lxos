#!/usr/bin/env python3
"""Bind one ISO build to a real, uniquely identified execution.

LXOS-007: two different ISO paths are not evidence of two builds.  This module
records an execution identity, a cryptographically random nonce, the build log
hash and recomputed artifact hashes, then compares two executions without ever
trusting self-reported hashes.  Signature verification is an explicit extension
point that stays NOT_VERIFIED until a real verifier is supplied.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import build_identity
from boot_status import FAIL, NOT_VERIFIED, PASS, Record

SCHEMA_VERSION = 1
EXECUTION_SCHEMA = "lxos-build-execution-evidence-1"
INDEPENDENCE_VERIFIED = "INDEPENDENCE_VERIFIED"
INDEPENDENCE_NOT_VERIFIED = "INDEPENDENCE_NOT_VERIFIED"
INDEPENDENCE_FAILED = "INDEPENDENCE_FAILED"
SAME_HOST = "SAME_HOST"

# Trusted platform identity is an explicit capability, not a self-report.  An
# HMAC-signed attestation binds the execution identity to the hashes of the
# real artifacts.  Without the trust-root key the attestation can never be
# verified, so INDEPENDENCE_VERIFIED is unreachable.
ATTESTATION_FIELD = "platform_attestation"
ATTESTATION_VERSION = 1
ATTESTATION_CLAIM_FIELDS = (
    "build_id",
    "source_commit",
    "source_tree_hash",
    "build_config_hash",
    "execution_id",
    "execution_nonce",
    "runner_id",
    "host_id",
    "ci_run_id",
    "ci_run_attempt",
    "ci_provider",
    "ci_workflow",
    "ci_job_id",
    "build_log_sha256",
    "iso_sha256",
    "manifest_sha256",
)
IDENTITY_PRESENT = "PRESENT"
IDENTITY_MISSING = "MISSING"
IDENTITY_INVALID = "INVALID"

# LXOS-009: verification failures must be recorded with an explicit reason and
# a stable classification code.  These codes never embed key material.
VERIFICATION_SCHEMA_VERSION = 1
FAILURE_BUILD_FINALIZE = "BUILD_OR_FINALIZE_FAILURE"
FAILURE_EVIDENCE_MISSING = "EVIDENCE_MISSING"
FAILURE_HASH_MISMATCH = "HASH_MISMATCH"
FAILURE_SIGNATURE_INVALID = "SIGNATURE_INVALID"
FAILURE_COMMIT_MISMATCH = "COMMIT_MISMATCH"
FAILURE_ATTESTATION_KEY_MISSING = "ATTESTATION_KEY_MISSING"
FAILURE_UNCLASSIFIED = "UNCLASSIFIED_FAILURE"
ATTESTATION_SCOPE = {
    "proves": [
        "the signed identity fields and recomputed log/ISO/manifest hashes "
        "were bound together by the signing key",
        "the attestation was verified against a key supplied by the independent verification step",
    ],
    "does_not_prove": [
        "that two builds ran on different physical hosts",
        "that the build job did not control the verification key",
        "that the platform or toolchain was free of compromise",
        "that the ISO is reproducible or releasable",
    ],
}

# LXOS-010: three distinct trust boundaries must never be collapsed into one
# job or one key.  They are declared here so every report states the limits of
# what its cryptography proves.
TRUST_BOUNDARIES = {
    "build_signing": {
        "key": "LXOS_ATTESTATION_KEY (build job only)",
        "proves": "the build job bound the signed identity and artifact hashes together",
        "does_not_prove": "the build is trustworthy or the verification key was unavailable",
    },
    "independent_verification": {
        "key": "LXOS_ATTESTATION_VERIFY_KEY (protected release-gate environment only)",
        "proves": "an independent step verified the signed claims against a separate trust root",
        "does_not_prove": "the release is authorized or the build host was uncompromised",
    },
    "release_authorization": {
        "key": "GitHub Environment protection (required reviewers and branch policy)",
        "proves": "the release gate outcome was produced under protected approval policy",
        "does_not_prove": "the ISO is reproducible, free of CVEs, or approved outside GitHub",
    },
}

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
BUILD_ID_RE = build_identity.BUILD_ID_RE
FULL_SHA_RE = build_identity.FULL_SHA_RE
EXECUTION_ID_RE = re.compile(r"^[0-9a-f]{32}$")
NONCE_RE = re.compile(r"^[0-9a-f]{64}$")

REQUIRED_FIELDS = (
    "schema_version",
    "schema",
    "build_id",
    "build_type",
    "source_commit",
    "source_tree_hash",
    "build_config_hash",
    "build_environment_hash",
    "started_at_utc",
    "execution_id",
    "execution_nonce",
    "runner_id",
    "build_log_sha256",
    "iso_sha256",
    "manifest_sha256",
    "exit_code",
    "status",
)


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_hash(value: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    ).hexdigest()


def _identity_fields(document: dict[str, Any]) -> dict[str, Any]:
    """Normalize raw fields without any trust decision (no recursion)."""
    doc = document if isinstance(document, dict) else {}

    def text(key: str) -> str:
        value = doc.get(key, "")
        return value if isinstance(value, str) else str(value) if value is not None else ""

    return {
        "build_id": text("build_id"),
        "build_type": text("build_type"),
        "source_commit": text("source_commit"),
        "source_tree_hash": text("source_tree_hash"),
        "build_config_hash": text("build_config_hash"),
        "build_environment_hash": text("build_environment_hash"),
        "execution_id": text("execution_id"),
        "execution_nonce": text("execution_nonce"),
        "runner_id": text("runner_id"),
        "host_id": text("host_id"),
        "ci_run_id": text("ci_run_id"),
        "ci_run_attempt": text("ci_run_attempt"),
        "ci_provider": text("ci_provider"),
        "ci_workflow": text("ci_workflow"),
        "ci_job_id": text("ci_job_id"),
        "build_log_sha256": text("build_log_sha256"),
        "iso_sha256": text("iso_sha256"),
        "manifest_sha256": text("manifest_sha256"),
        "started_at_utc": text("started_at_utc"),
        "finished_at_utc": text("finished_at_utc"),
        "status": text("status"),
        "exit_code": doc.get("exit_code"),
        "signature_verification": text("signature_verification") or NOT_VERIFIED,
    }


def _attestation_claims(document: dict[str, Any]) -> dict[str, str]:
    """Select only identity fields that are bound by a platform attestation."""
    identity = _identity_fields(document)
    return {key: str(identity.get(key, "")) for key in ATTESTATION_CLAIM_FIELDS}


def sign_platform_attestation(document: dict[str, Any], *, key: bytes) -> dict[str, Any]:
    """Sign the execution identity with a real trust-root HMAC-SHA256 key.

    The signature binds identity, runner/host, CI run, workflow/job and the
    recomputed log/ISO/manifest hashes.  It is deliberately not produced by
    default: a caller that controls the trust root must supply the key.
    """
    if not isinstance(key, bytes) or len(key) < 16:
        raise ValueError("attestation key must be at least 16 bytes")
    claims = _attestation_claims(document)
    payload = json.dumps(claims, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    signature = hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return {"version": ATTESTATION_VERSION, "claims": claims, "signature": signature}


def verify_platform_attestation(
    document: dict[str, Any], *, key: bytes | None = None
) -> tuple[bool, str]:
    """Verify a signed attestation; an absent verifier/key never authenticates."""
    if not isinstance(key, bytes) or len(key) < 16:
        return False, "no trusted platform attestation verifier/key supplied"
    field = document.get(ATTESTATION_FIELD) if isinstance(document, dict) else None
    if not isinstance(field, dict):
        return False, "no platform attestation field in execution evidence"
    if field.get("version") != ATTESTATION_VERSION:
        return False, f"unsupported attestation version={field.get('version')!r}"
    signature = field.get("signature")
    if not isinstance(signature, str) or not SHA256_RE.fullmatch(signature):
        return False, "attestation signature is absent or malformed"
    claims = field.get("claims")
    if not isinstance(claims, dict) or set(claims) != set(ATTESTATION_CLAIM_FIELDS):
        return False, "attestation claims do not match the required claim set"
    if claims != _attestation_claims(document):
        return False, "attestation claims do not match the execution identity"
    payload = json.dumps(claims, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    expected = hmac.new(key, payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return False, "attestation signature does not verify against the trust root"
    return True, "platform attestation verified against the trust root"


def attestation_status(document: dict[str, Any], *, key: bytes | None = None) -> tuple[str, str]:
    """Map attestation verification to a boot_status-compatible record status."""
    verified, detail = verify_platform_attestation(document, key=key)
    if verified:
        return PASS, detail
    if not isinstance(key, bytes) or len(key) < 16:
        # Missing capability is an honest NOT_VERIFIED, never a forgery claim.
        return NOT_VERIFIED, "no trusted platform attestation verifier/key supplied"
    return FAIL, detail


def load_attestation_key(path: Path | None) -> bytes | None:
    """Read a trust-root key from a real file; never invent one."""
    if path is None:
        return None
    key = Path(path).read_bytes()
    if len(key) < 16:
        raise ValueError(f"attestation key is too short: {path}")
    return key


def execution_identity(
    document: dict[str, Any], *, attestation_key: bytes | None = None
) -> dict[str, Any]:
    """Return a normalized identity view for gate consumers.

    This is intentionally read-only and additive: it never changes the stored
    evidence and never upgrades an untrusted self-report into a PASS.  Callers
    must combine ``identity_status`` with attestation verification before
    claiming an independent build.
    """
    doc = document if isinstance(document, dict) else {}
    identity: dict[str, Any] = _identity_fields(doc)
    att_status, _ = attestation_status(doc, key=attestation_key)
    identity["attestation_status"] = att_status

    core = (
        "build_id",
        "source_commit",
        "source_tree_hash",
        "build_config_hash",
        "execution_id",
        "execution_nonce",
        "runner_id",
        "build_log_sha256",
        "iso_sha256",
        "manifest_sha256",
    )
    patterns = {
        "build_id": BUILD_ID_RE,
        "source_commit": FULL_SHA_RE,
        "source_tree_hash": SHA256_RE,
        "build_config_hash": SHA256_RE,
        "execution_id": EXECUTION_ID_RE,
        "execution_nonce": NONCE_RE,
        "build_log_sha256": SHA256_RE,
        "iso_sha256": SHA256_RE,
        "manifest_sha256": SHA256_RE,
    }
    populated = [key for key in core if identity[key]]
    if not populated:
        identity["identity_status"] = IDENTITY_MISSING
        return identity
    schema_ok = (
        doc.get("schema_version") == SCHEMA_VERSION and doc.get("schema") == EXECUTION_SCHEMA
    )
    fields_ok = all(bool(patterns[key].fullmatch(identity[key])) for key in patterns)
    environment_ok = isinstance(doc.get("build_environment"), dict) and bool(
        doc.get("build_environment")
    )
    success_ok = doc.get("exit_code") == 0 and identity["status"] == "PASS"
    env_hash_ok = (
        identity["build_environment_hash"] == canonical_hash(doc["build_environment"])
        if environment_ok
        else False
    )
    identity["identity_status"] = (
        IDENTITY_PRESENT
        if schema_ok and len(populated) == len(core) and fields_ok and env_hash_ok and success_ok
        else IDENTITY_INVALID
    )
    return identity


def _atomic_write_json(output: Path, document: dict[str, Any]) -> None:
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(f".{output.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as handle:
            handle.write(json.dumps(document, indent=2, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, output)
        fd = os.open(output.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        with contextlib.suppress(OSError):
            temporary.unlink()
        raise


def new_execution_evidence(
    *,
    build_id: str,
    source_commit: str,
    source_tree_hash: str,
    build_config_hash: str,
    build_environment: dict[str, Any],
    build_type: str = "trusted",
    ci_environment: dict[str, str] | None = None,
    runner_id: str | None = None,
    host_id: str | None = None,
    job_id: str | None = None,
) -> dict[str, Any]:
    """Create an execution record with a secure random nonce."""
    ci = ci_environment or {}
    return {
        "schema_version": SCHEMA_VERSION,
        "schema": EXECUTION_SCHEMA,
        "build_id": build_id,
        "build_type": build_type,
        "source_commit": source_commit,
        "source_tree_hash": source_tree_hash,
        "build_config_hash": build_config_hash,
        "build_environment": build_environment,
        "build_environment_hash": canonical_hash(build_environment),
        "started_at_utc": utc_now(),
        "finished_at_utc": "",
        "execution_id": uuid.uuid4().hex,
        "execution_nonce": secrets.token_hex(32),
        "runner_id": runner_id or ci.get("runner", "local-runner"),
        "host_id": host_id or ci.get("runner", "local-host"),
        "ci_job_id": job_id or ci.get("job", ""),
        "ci_workflow": ci.get("workflow", ci.get("workflow_ref", ci.get("workflow_id", ""))),
        "ci_run_id": ci.get("run_id", ""),
        "ci_run_attempt": ci.get("run_attempt", ""),
        "ci_provider": ci.get("provider", "local"),
        "build_log_sha256": "",
        "iso_sha256": "",
        "manifest_sha256": "",
        "exit_code": None,
        "status": "RUNNING",
        "signature_verification": "NOT_VERIFIED",
    }


def finalize_execution_evidence(
    document: dict[str, Any],
    *,
    log_path: Path,
    iso_path: Path,
    manifest_path: Path | None,
    status: str = "PASS",
    exit_code: int = 0,
) -> dict[str, Any]:
    """Fill in hashes by reading the real files, never from self-reporting."""
    for label, path in (("build log", log_path), ("ISO", iso_path)):
        if not path.is_file():
            raise FileNotFoundError(f"{label} does not exist: {path}")
    document["build_log_sha256"] = sha256_file(log_path)
    document["iso_sha256"] = sha256_file(iso_path)
    if manifest_path is not None:
        if not manifest_path.is_file():
            raise FileNotFoundError(f"manifest does not exist: {manifest_path}")
        document["manifest_sha256"] = sha256_file(manifest_path)
    document["finished_at_utc"] = utc_now()
    document["exit_code"] = exit_code
    document["status"] = status
    return document


def write_evidence(document: dict[str, Any], path: Path) -> None:
    _atomic_write_json(path, document)


def load_evidence(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read execution evidence {path}: {exc}") from exc
    if not isinstance(document, dict):
        raise ValueError(f"execution evidence is not an object: {path}")
    missing = [key for key in REQUIRED_FIELDS if key not in document]
    if missing:
        raise ValueError(f"execution evidence missing fields: {', '.join(missing)}")
    if (
        document.get("schema_version") != SCHEMA_VERSION
        or document.get("schema") != EXECUTION_SCHEMA
    ):
        raise ValueError(f"unsupported execution evidence schema in {path}")
    return document


def verify_evidence(
    document: dict[str, Any],
    *,
    log_path: Path | None = None,
    iso_path: Path | None = None,
    manifest_path: Path | None = None,
    expected_build_id: str | None = None,
    expected_commit: str | None = None,
) -> list[Record]:
    """Recompute hashes and validate the execution record; never upgrades."""
    records: list[Record] = []

    def add(name: str, status: str, detail: str) -> None:
        records.append(Record(name, status, detail))

    add(
        "execution_schema",
        PASS
        if document.get("schema_version") == SCHEMA_VERSION
        and document.get("schema") == EXECUTION_SCHEMA
        else FAIL,
        f"schema={document.get('schema')!r} version={document.get('schema_version')!r}",
    )
    build_id = str(document.get("build_id", ""))
    add(
        "execution_build_id",
        PASS if BUILD_ID_RE.fullmatch(build_id) else FAIL,
        f"build_id={build_id!r}",
    )
    add(
        "execution_build_type",
        PASS if document.get("build_type") == "trusted" else FAIL,
        f"build_type={document.get('build_type')!r}",
    )
    add(
        "execution_identity_present",
        PASS if execution_identity(document)["identity_status"] == IDENTITY_PRESENT else FAIL,
        "all identity fields present, well formed and finalized successfully",
    )
    if expected_build_id:
        add(
            "execution_expected_build_id",
            PASS if build_id == expected_build_id else FAIL,
            f"expected={expected_build_id!r} actual={build_id!r}",
        )
    commit = str(document.get("source_commit", ""))
    add(
        "execution_commit",
        PASS if FULL_SHA_RE.fullmatch(commit) else FAIL,
        f"source_commit={commit!r}",
    )
    if expected_commit:
        add(
            "execution_expected_commit",
            PASS if commit == expected_commit else FAIL,
            f"expected={expected_commit!r} actual={commit!r}",
        )
    for name, value, pattern in (
        ("execution_id", document.get("execution_id"), EXECUTION_ID_RE),
        ("execution_nonce", document.get("execution_nonce"), NONCE_RE),
        ("execution_source_tree_hash", document.get("source_tree_hash"), SHA256_RE),
        ("execution_config_hash", document.get("build_config_hash"), SHA256_RE),
        ("execution_log_hash_field", document.get("build_log_sha256"), SHA256_RE),
        ("execution_iso_hash_field", document.get("iso_sha256"), SHA256_RE),
        ("execution_manifest_hash_field", document.get("manifest_sha256"), SHA256_RE),
    ):
        add(
            name,
            PASS if isinstance(value, str) and bool(pattern.fullmatch(value)) else FAIL,
            f"{name}={value!r}",
        )
    env = document.get("build_environment")
    env_hash_ok = (
        isinstance(env, dict)
        and bool(env)
        and bool(SHA256_RE.fullmatch(str(document.get("build_environment_hash", ""))))
        and canonical_hash(env) == document.get("build_environment_hash")
    )
    add(
        "execution_environment_hash",
        PASS if env_hash_ok else FAIL,
        "build environment hash recomputed from the embedded environment",
    )
    add(
        "execution_times",
        PASS
        if bool(str(document.get("started_at_utc", "")).endswith("Z"))
        and bool(str(document.get("finished_at_utc", "")).endswith("Z"))
        else FAIL,
        f"started={document.get('started_at_utc')} finished={document.get('finished_at_utc')}",
    )
    add(
        "execution_success",
        PASS if document.get("exit_code") == 0 and document.get("status") == "PASS" else FAIL,
        f"exit_code={document.get('exit_code')} status={document.get('status')}",
    )
    for name, path, field in (
        ("execution_log_exists", log_path, None),
        ("execution_iso_exists", iso_path, None),
        ("execution_log_sha256", log_path, "build_log_sha256"),
        ("execution_iso_sha256", iso_path, "iso_sha256"),
        ("execution_manifest_sha256", manifest_path, "manifest_sha256"),
    ):
        if path is None:
            add(name, NOT_VERIFIED, "file path not supplied")
            continue
        exists = path.is_file()
        if field is None:
            add(name, PASS if exists else FAIL, f"path={path}")
        else:
            actual = sha256_file(path) if exists else ""
            declared = str(document.get(field, ""))
            add(
                name,
                PASS if exists and actual == declared else FAIL,
                f"actual={actual} declared={declared}",
            )
    if log_path is not None and log_path.is_file():
        text = log_path.read_text(encoding="utf-8", errors="replace")
        add(
            "execution_log_build_id",
            PASS if build_id in text else FAIL,
            f"build id {build_id!r} present in build log",
        )
    else:
        add("execution_log_build_id", NOT_VERIFIED, "build log not supplied")
    add(
        "execution_signature",
        NOT_VERIFIED,
        "no signature verifier supplied (extension reserved; never a PASS by default)",
    )
    return records


def classify_verification_failure(
    records: list[Record],
    *,
    finalize_rc: int = 0,
    attestation_status: str = NOT_VERIFIED,
) -> tuple[str, str]:
    """Map real verification failures to a stable, auditable reason code."""
    failed = [record for record in records if record.status == FAIL]
    if finalize_rc != 0:
        return FAILURE_BUILD_FINALIZE, f"finalize exited with rc={finalize_rc}"
    if any("exists" in record.name for record in failed):
        names = ",".join(record.name for record in failed if "exists" in record.name)
        return FAILURE_EVIDENCE_MISSING, f"required artifact missing: {names}"
    if any("sha256" in record.name for record in failed):
        names = ",".join(record.name for record in failed if "sha256" in record.name)
        return FAILURE_HASH_MISMATCH, f"recomputed hash disagrees: {names}"
    if any("signature" in record.name for record in failed) or attestation_status == FAIL:
        return FAILURE_SIGNATURE_INVALID, "HMAC signature or attestation claims are invalid"
    if any(record.name == "execution_expected_commit" for record in failed):
        return FAILURE_COMMIT_MISMATCH, "execution evidence is bound to a different commit"
    if attestation_status == NOT_VERIFIED:
        return FAILURE_ATTESTATION_KEY_MISSING, "no independent verification key was supplied"
    if failed:
        return FAILURE_UNCLASSIFIED, "verification failed: " + ",".join(
            record.name for record in failed
        )
    return "", ""


def build_verification_report(
    document: dict[str, Any],
    records: list[Record],
    *,
    finalize_rc: int,
    verify_rc: int,
    attestation_status: str,
    attestation_detail: str,
) -> dict[str, Any]:
    """Produce a fail-closed verification report containing actual exit codes."""
    failed = [record for record in records if record.status == FAIL]
    overall = "PASS" if not failed and finalize_rc == 0 and verify_rc == 0 else "FAIL"
    code, reason = classify_verification_failure(
        records, finalize_rc=finalize_rc, attestation_status=attestation_status
    )
    report: dict[str, Any] = {
        "schema_version": VERIFICATION_SCHEMA_VERSION,
        "purpose": "actual finalize/verify exit codes and failure classification; no key material",
        "build_id": str(document.get("build_id", "")),
        "execution_id": str(document.get("execution_id", "")),
        "source_commit": str(document.get("source_commit", "")),
        "attestation_status": attestation_status,
        "attestation_detail": attestation_detail,
        "attestation_scope": ATTESTATION_SCOPE,
        "trust_boundaries": TRUST_BOUNDARIES,
        "finalize_rc": finalize_rc,
        "verify_rc": verify_rc,
        "overall": overall,
        "failure_code": code,
        "failure_reason": reason,
        "failed_checks": [
            {"name": record.name, "status": record.status, "detail": record.detail}
            for record in failed
        ],
    }
    report["report_sha256"] = canonical_hash(
        {key: value for key, value in report.items() if key != "report_sha256"}
    )
    return report


def failure_report(
    *,
    finalize_rc: int,
    verify_rc: int,
    reason: str,
    code: str = FAILURE_UNCLASSIFIED,
) -> dict[str, Any]:
    """Report even when evidence cannot be loaded at all."""
    report = build_verification_report(
        {},
        [Record("execution_evidence_readable", FAIL, reason)],
        finalize_rc=finalize_rc,
        verify_rc=verify_rc,
        attestation_status=NOT_VERIFIED,
        attestation_detail="verification did not complete",
    )
    report["failure_code"] = code
    report["failure_reason"] = reason
    report["report_sha256"] = canonical_hash(
        {key: value for key, value in report.items() if key != "report_sha256"}
    )
    return report


def compare_evidence(
    document_a: dict[str, Any],
    document_b: dict[str, Any],
    *,
    log_a: Path | None = None,
    iso_a: Path | None = None,
    manifest_a: Path | None = None,
    log_b: Path | None = None,
    iso_b: Path | None = None,
    manifest_b: Path | None = None,
    expected_commit: str | None = None,
    expected_build_id: str | None = None,
    attestation_key: bytes | None = None,
) -> tuple[str, list[Record]]:
    """Compare two executions across the whole build trust boundary.

    Different paths, run ids, execution ids or nonces are never independence
    evidence on their own.  Both records must be structurally sound, bound to
    the real log/ISO/manifest, derived from the same commit, free of reused
    artifacts and cross-execution contamination, and authenticated by a real
    trusted platform attestation before INDEPENDENCE_VERIFIED is possible.
    """
    records = verify_evidence(
        document_a,
        log_path=log_a,
        iso_path=iso_a,
        manifest_path=manifest_a,
        expected_build_id=expected_build_id,
        expected_commit=expected_commit,
    )
    records.extend(
        Record("b_" + rec.name, rec.status, rec.detail)
        for rec in verify_evidence(
            document_b,
            log_path=log_b,
            iso_path=iso_b,
            manifest_path=manifest_b,
            expected_build_id=expected_build_id,
            expected_commit=expected_commit,
        )
    )

    def add(name: str, status: str, detail: str) -> None:
        records.append(Record(name, status, detail))

    id_a = execution_identity(document_a)
    id_b = execution_identity(document_b)

    # Contradictory evidence (a FAIL) is stronger than merely missing evidence.
    structural_fail = any(rec.status == FAIL for rec in records)
    missing_evidence = any(
        rec.status == NOT_VERIFIED and not rec.name.endswith("execution_signature")
        for rec in records
    )

    def distinct(name: str, key: str) -> bool:
        left, right = id_a[key], id_b[key]
        ok = bool(left) and bool(right) and left != right
        add(name, PASS if ok else FAIL, f"A={left!r} B={right!r}")
        return ok

    build_ids_distinct = distinct("independent_build_ids", "build_id")
    execution_ids_distinct = distinct("independent_execution_ids", "execution_id")
    nonces_distinct = distinct("independent_nonces", "execution_nonce")

    def runner_or_host(name: str, key: str) -> None:
        left, right = id_a[key], id_b[key]
        if left and right and left == right:
            status, detail = SAME_HOST, f"both builds report the same {key}: {left!r}"
        elif left and right:
            status, detail = PASS, f"A={left!r} B={right!r}"
        else:
            status, detail = NOT_VERIFIED, f"A={left!r} B={right!r}"
        add(name, status, detail)

    # Same runner/host is an honest distinct status, not a contradiction.
    runner_or_host("independent_runners", "runner_id")
    runner_or_host("independent_hosts", "host_id")

    commit_a, commit_b = id_a["source_commit"], id_b["source_commit"]
    commits_equal = (
        bool(commit_a) and bool(FULL_SHA_RE.fullmatch(commit_a)) and commit_a == commit_b
    )
    add(
        "same_source_commit",
        PASS if commits_equal else FAIL,
        f"A={commit_a!r} B={commit_b!r}",
    )

    # Reused artifacts detached from an execution record: same file, symlink or
    # hard link.  Byte-identical *output* from two distinct executions is not
    # treated as copying; the per-execution attestation binds each artifact.
    same_artifact_path = False
    for name, left, right in (
        ("independent_logs", log_a, log_b),
        ("independent_isos", iso_a, iso_b),
        ("independent_manifests", manifest_a, manifest_b),
    ):
        if left is None or right is None:
            add(name, NOT_VERIFIED, f"A={left} B={right}")
            continue
        reused = left.resolve() == right.resolve()
        same_artifact_path = same_artifact_path or reused
        add(name, FAIL if reused else PASS, f"A={left} B={right} same_path={reused}")

    # A log that carries the other execution's build id is cross-mixed evidence.
    log_isolation_ok = True
    for name, log, own_build_id, other_build_id in (
        ("log_a_isolation", log_a, id_a["build_id"], id_b["build_id"]),
        ("b_log_b_isolation", log_b, id_b["build_id"], id_a["build_id"]),
    ):
        if log is None or not log.is_file():
            add(name, NOT_VERIFIED, "log not supplied")
            continue
        text = log.read_text(encoding="utf-8", errors="replace")
        contaminated = own_build_id in text and bool(other_build_id) and other_build_id in text
        log_isolation_ok = log_isolation_ok and not contaminated
        add(
            name,
            FAIL if contaminated else PASS,
            f"log={log} own_build_id={own_build_id!r} other_build_id={other_build_id!r}",
        )

    ci_identity_ok = all(
        bool(identity["ci_provider"]) and bool(identity["ci_job_id"]) for identity in (id_a, id_b)
    )
    add(
        "ci_identity_recorded",
        PASS if ci_identity_ok else NOT_VERIFIED,
        f"A=({id_a['ci_provider']!r},{id_a['ci_run_id']!r},{id_a['ci_run_attempt']!r},"
        f"{id_a['ci_workflow']!r},{id_a['ci_job_id']!r}) "
        f"B=({id_b['ci_provider']!r},{id_b['ci_run_id']!r},{id_b['ci_run_attempt']!r},"
        f"{id_b['ci_workflow']!r},{id_b['ci_job_id']!r})",
    )
    missing_evidence = missing_evidence or not ci_identity_ok

    run_a = (id_a["ci_run_id"], id_a["ci_run_attempt"])
    run_b = (id_b["ci_run_id"], id_b["ci_run_attempt"])
    runs_distinct = bool(run_a[0]) and bool(run_b[0]) and run_a != run_b
    add(
        "distinct_ci_runs",
        PASS if runs_distinct else NOT_VERIFIED,
        f"A={run_a} B={run_b}; a different run id/attempt is necessary but never sufficient",
    )

    attestation_a, detail_a = attestation_status(document_a, key=attestation_key)
    attestation_b, detail_b = attestation_status(document_b, key=attestation_key)
    add("execution_platform_attestation", attestation_a, f"A: {detail_a}")
    add("b_execution_platform_attestation", attestation_b, f"B: {detail_b}")
    forged_attestation = FAIL in (attestation_a, attestation_b)
    attestation_verified = attestation_a == PASS and attestation_b == PASS
    add(
        "execution_signature",
        NOT_VERIFIED,
        "no signature verifier supplied (extension reserved; never a PASS by default)",
    )

    contradictory = (
        structural_fail
        or not (build_ids_distinct and execution_ids_distinct and nonces_distinct and commits_equal)
        or same_artifact_path
        or not log_isolation_ok
        or forged_attestation
    )
    return _independence(
        records,
        contradictory=contradictory,
        missing_evidence=missing_evidence,
        same_host=bool(id_a["host_id"]) and id_a["host_id"] == id_b["host_id"],
        same_runner=bool(id_a["runner_id"]) and id_a["runner_id"] == id_b["runner_id"],
        runs_distinct=runs_distinct,
        attestation_verified=attestation_verified,
    )


def _independence(
    records: list[Record],
    *,
    contradictory: bool,
    missing_evidence: bool,
    same_host: bool,
    same_runner: bool,
    runs_distinct: bool,
    attestation_verified: bool,
) -> tuple[str, list[Record]]:
    def boundary(status: str, detail: str) -> tuple[str, list[Record]]:
        records.append(Record("independence_boundary", status, detail))
        return status, records

    if contradictory:
        return boundary(
            INDEPENDENCE_FAILED, "contradictory, copied or cross-mixed execution evidence"
        )
    if missing_evidence:
        return boundary(INDEPENDENCE_NOT_VERIFIED, "incomplete or untrustworthy execution evidence")
    if same_host or same_runner:
        return boundary(
            SAME_HOST,
            "two executions proven, but same host or runner; not two independent hosts",
        )
    if not runs_distinct:
        return boundary(
            INDEPENDENCE_NOT_VERIFIED,
            "same CI run/attempt; run identity alone never proves independence",
        )
    if not attestation_verified:
        return boundary(
            INDEPENDENCE_NOT_VERIFIED,
            "no verified trusted platform attestation; independence cannot be claimed",
        )
    records.append(
        Record(
            "independent_verified_build",
            PASS,
            "distinct execution, runner, host and CI run with verified platform attestation",
        )
    )
    return boundary(INDEPENDENCE_VERIFIED, "two independently attested builds on different hosts")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init", help="create a new execution record with a secure nonce")
    init.add_argument("--build-id", required=True)
    init.add_argument("--commit", required=True)
    init.add_argument("--source-tree-hash", required=True)
    init.add_argument("--build-config-hash", required=True)
    init.add_argument("--build-type", default="trusted")
    init.add_argument("--ci-env", action="append", default=[])
    init.add_argument("--output", type=Path, required=True)
    final = sub.add_parser("finalize", help="bind real file hashes to an execution record")
    final.add_argument("--evidence", type=Path, required=True)
    final.add_argument("--log", type=Path, required=True)
    final.add_argument("--iso", type=Path, required=True)
    final.add_argument("--manifest", type=Path, default=None)
    final.add_argument("--attestation-key", type=Path, default=None)
    final.add_argument("--output", type=Path, required=True)
    verify = sub.add_parser("verify", help="verify one execution record")
    verify.add_argument("--evidence", type=Path, required=True)
    verify.add_argument("--log", type=Path, default=None)
    verify.add_argument("--iso", type=Path, default=None)
    verify.add_argument("--manifest", type=Path, default=None)
    verify.add_argument("--expected-commit", default=None)
    verify.add_argument("--attestation-key", type=Path, default=None)
    verify.add_argument("--finalize-rc", type=int, default=0)
    verify.add_argument("--report", type=Path, default=None)
    args = parser.parse_args(argv)

    if args.command == "init":
        ci = build_identity.parse_environment_values(args.ci_env)
        doc = new_execution_evidence(
            build_id=args.build_id,
            source_commit=args.commit,
            source_tree_hash=args.source_tree_hash,
            build_config_hash=args.build_config_hash,
            build_environment={"ci": ci},
            build_type=args.build_type,
            ci_environment=ci,
        )
        write_evidence(doc, args.output)
        print(f"{args.output}: execution={doc['execution_id']} nonce generated")
        return 0
    if args.command == "finalize":
        document = load_evidence(args.evidence)
        finalize_execution_evidence(
            document, log_path=args.log, iso_path=args.iso, manifest_path=args.manifest
        )
        key = load_attestation_key(args.attestation_key)
        if key is not None:
            document[ATTESTATION_FIELD] = sign_platform_attestation(document, key=key)
        write_evidence(document, args.output)
        print(f"{args.output}: {document['status']}")
        return 0
    try:
        document = load_evidence(args.evidence)
        key = load_attestation_key(args.attestation_key)
    except (OSError, ValueError) as exc:
        report = failure_report(
            finalize_rc=args.finalize_rc,
            verify_rc=1,
            reason=str(exc),
            code=FAILURE_EVIDENCE_MISSING,
        )
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(
                json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
            )
        print(f"FAIL execution evidence: {exc}", file=sys.stderr)
        return 1

    attestation_status_text, attestation_detail = attestation_status(document, key=key)
    if attestation_status_text != PASS:
        print(
            f"{attestation_status_text}: execution_platform_attestation: {attestation_detail}",
            file=sys.stderr,
        )
    records = verify_evidence(
        document,
        log_path=args.log,
        iso_path=args.iso,
        manifest_path=args.manifest,
        expected_commit=args.expected_commit,
    )
    for rec in records:
        if rec.status != PASS:
            print(f"{rec.status}: {rec.name}: {rec.detail}", file=sys.stderr)
    verify_rc = (
        0 if all(rec.status == PASS for rec in records if rec.name != "execution_signature") else 1
    )
    report = build_verification_report(
        document,
        records,
        finalize_rc=args.finalize_rc,
        verify_rc=verify_rc,
        attestation_status=attestation_status_text,
        attestation_detail=attestation_detail,
    )
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        print(f"{args.report}: {report['overall']} ({report['failure_code'] or 'none'})")
    print(
        "PASS execution evidence"
        if verify_rc == 0 and args.finalize_rc == 0
        else "FAIL execution evidence"
    )
    return 0 if verify_rc == 0 and args.finalize_rc == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
