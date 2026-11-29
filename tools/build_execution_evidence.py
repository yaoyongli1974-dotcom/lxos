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
) -> tuple[str, list[Record]]:
    """Compare two executions and return the independence trust boundary."""
    records = verify_evidence(
        document_a,
        log_path=log_a,
        iso_path=iso_a,
        manifest_path=manifest_a,
        expected_commit=expected_commit,
    )
    records.extend(
        Record("b_" + rec.name, rec.status, rec.detail)
        for rec in verify_evidence(
            document_b,
            log_path=log_b,
            iso_path=iso_b,
            manifest_path=manifest_b,
            expected_commit=expected_commit,
        )
    )
    for name, key in (
        ("independent_build_ids", "build_id"),
        ("independent_execution_ids", "execution_id"),
        ("independent_nonces", "execution_nonce"),
    ):
        add_status = (
            PASS if document_a.get(key) and document_a.get(key) != document_b.get(key) else FAIL
        )
        records.append(
            Record(name, add_status, f"A={document_a.get(key)!r} B={document_b.get(key)!r}")
        )
    records.append(
        Record(
            "independent_logs",
            PASS
            if log_a is not None and log_b is not None and log_a.resolve() != log_b.resolve()
            else FAIL,
            f"A={log_a} B={log_b}",
        )
    )
    records.append(
        Record(
            "execution_signature",
            NOT_VERIFIED,
            "no signature verifier supplied (extension reserved; never a PASS by default)",
        )
    )
    return _independence(records, document_a, document_b, log_a is not None and log_b is not None)


def _independence(
    records: list[Record], a: dict[str, Any], b: dict[str, Any], logs_present: bool
) -> tuple[str, list[Record]]:
    mandatory = [rec for rec in records if not rec.name.endswith("execution_signature")]
    if any(rec.status == FAIL for rec in mandatory) or not logs_present:
        return INDEPENDENCE_FAILED, records
    host_same = a.get("host_id") and a.get("host_id") == b.get("host_id")
    runner_same = a.get("runner_id") and a.get("runner_id") == b.get("runner_id")
    if host_same or runner_same:
        records.append(
            Record(
                "independence_boundary",
                SAME_HOST,
                "two executions proven, but not two independent hosts",
            )
        )
        return SAME_HOST, records
    run_a = (str(a.get("ci_run_id", "")), str(a.get("ci_run_attempt", "")))
    run_b = (str(b.get("ci_run_id", "")), str(b.get("ci_run_attempt", "")))
    if run_a != run_b and any(run_a) and any(run_b):
        records.append(
            Record(
                "independence_boundary",
                INDEPENDENCE_VERIFIED,
                "distinct CI run id/attempt and distinct runner identity",
            )
        )
        return INDEPENDENCE_VERIFIED, records
    records.append(
        Record(
            "independence_boundary",
            INDEPENDENCE_NOT_VERIFIED,
            "distinct execution identity but no trusted CI/runner source",
        )
    )
    return INDEPENDENCE_NOT_VERIFIED, records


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
    final.add_argument("--output", type=Path, required=True)
    verify = sub.add_parser("verify", help="verify one execution record")
    verify.add_argument("--evidence", type=Path, required=True)
    verify.add_argument("--log", type=Path, default=None)
    verify.add_argument("--iso", type=Path, default=None)
    verify.add_argument("--manifest", type=Path, default=None)
    verify.add_argument("--expected-commit", default=None)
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
        write_evidence(document, args.output)
        print(f"{args.output}: {document['status']}")
        return 0
    document = load_evidence(args.evidence)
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
    print(
        "PASS execution evidence"
        if all(rec.status == PASS for rec in records if rec.name != "execution_signature")
        else "FAIL execution evidence"
    )
    return (
        0 if all(rec.status == PASS for rec in records if rec.name != "execution_signature") else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
