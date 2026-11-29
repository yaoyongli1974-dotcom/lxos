#!/usr/bin/env python3
"""Freeze and verify immutable build-source identity before an ISO is built.

LXOS-006 P0-1: the 0.2.0-dev ISO was built from one source state but described
by a build-info.json regenerated later with a *different* commit and a dirty
working tree, while artifact binding still reported PASS.  A build must record
its identity once, before the build starts, and later evidence must be checked
against that frozen record rather than against the live checkout.

This module never mutates the git repository: no commit, no tag, no stash.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from lxos_meta import repo_root

FULL_SHA_RE = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
BUILD_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{7,127}$")
PASS = "PASS"
FAIL = "FAIL"
NOT_VERIFIED = "NOT VERIFIED"

IDENTITY_SCHEMA_VERSION = 1

REQUIRED_FIELDS: tuple[str, ...] = (
    "schema_version",
    "build_id",
    "build_type",
    "frozen_at_utc",
    "source_commit",
    "source_dirty",
    "source_tree_hash",
    "build_config_hash",
    "source_date_epoch",
    "ci_provider",
    "ci_workflow",
    "ci_run_id",
    "ci_run_attempt",
    "ci_ref",
    "ci_event_name",
    "ci_actor",
    "ci_job",
    "ci_repository",
    "ci_runner",
    "identity_sha256",
)

# Files and directories whose content defines the build configuration.
BUILD_CONFIG_PATHS: tuple[str, ...] = (
    "VERSION",
    "Makefile",
    "pyproject.toml",
    "config/live-build",
    "scripts/build",
    "tools/build_identity.py",
)


class IdentityError(RuntimeError):
    """Raised when a trustworthy identity cannot be established."""


class DirtyWorkspaceError(IdentityError):
    """Raised when a trusted build is attempted from a dirty working tree."""

    def __init__(self, dirty_files: list[str]) -> None:
        self.dirty_files = dirty_files
        super().__init__(
            "trusted build requires a clean working tree; dirty paths: "
            + ", ".join(dirty_files[:20])
        )


def utc_now() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _run_git(root: Path, *args: str, binary: bool = False) -> bytes | str:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=root,
            capture_output=True,
            check=False,
        )
    except OSError as exc:
        raise IdentityError(f"cannot execute git: {exc}") from exc
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()
        raise IdentityError(f"git {' '.join(args)} failed: {detail or proc.returncode}")
    return proc.stdout if binary else proc.stdout.decode("utf-8", "replace").strip()


def git_full_commit(root: Path) -> str:
    """Return the full HEAD SHA; never a short/abbreviated identifier."""
    value = str(_run_git(root, "rev-parse", "HEAD"))
    if not FULL_SHA_RE.fullmatch(value):
        raise IdentityError(f"git returned a non-full commit identifier: {value!r}")
    return value


def git_status(root: Path) -> list[str]:
    output = str(_run_git(root, "status", "--porcelain=v1", "--untracked-files=all"))
    return sorted(line for line in output.splitlines() if line.strip())


def git_tree_hash(root: Path) -> str:
    return str(_run_git(root, "rev-parse", "HEAD^{tree}"))


def source_tree_hash(root: Path) -> str:
    """Hash the committed tree plus any uncommitted/untacked delta.

    A clean tree yields the committed tree hash.  A dirty tree yields a
    deterministic digest that includes the binary diff and the porcelain
    status (which also covers untracked files).  Nothing is written to git.
    """
    tree = git_tree_hash(root)
    diff = _run_git(root, "diff", "--binary", "HEAD", binary=True)
    if not isinstance(diff, bytes):
        diff = diff.encode("utf-8")
    status = "\n".join(git_status(root)).encode("utf-8")
    if not diff and not status:
        return tree
    digest = hashlib.sha256()
    digest.update(tree.encode("ascii"))
    digest.update(b"\0")
    digest.update(hashlib.sha256(diff).digest())
    digest.update(b"\0")
    digest.update(hashlib.sha256(status).digest())
    return digest.hexdigest()


def _build_config_files(root: Path) -> list[Path]:
    files: set[Path] = set()
    for entry in BUILD_CONFIG_PATHS:
        path = root / entry
        if path.is_file():
            files.add(path)
        elif path.is_dir():
            files.update(p for p in path.rglob("*") if p.is_file())
    return sorted(files, key=lambda p: p.relative_to(root).as_posix())


def build_config_hash(root: Path) -> str:
    """Hash the build configuration independently of generator timestamps."""
    digest = hashlib.sha256()
    for path in _build_config_files(root):
        rel = path.relative_to(root).as_posix()
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
        digest.update(b"\n")
    return digest.hexdigest()


def source_date_epoch(root: Path) -> int:
    """Resolve SOURCE_DATE_EPOCH; 0 means 'not supplied by the caller'."""
    del root  # kept for API symmetry with other resolvers
    value = os.environ.get("SOURCE_DATE_EPOCH", "0")
    if not re.fullmatch(r"\d+", value or "0"):
        raise IdentityError(f"SOURCE_DATE_EPOCH must be a non-negative integer, got {value!r}")
    return int(value or 0)


def ci_environment_from_env() -> dict[str, str]:
    """Read CI identity; local runs are explicitly labelled and have no run id."""
    keys = (
        "GITHUB_ACTIONS",
        "GITHUB_WORKFLOW",
        "GITHUB_RUN_ID",
        "GITHUB_RUN_ATTEMPT",
        "GITHUB_REF",
        "GITHUB_EVENT_NAME",
        "GITHUB_ACTOR",
        "GITHUB_JOB",
        "GITHUB_REPOSITORY",
        "RUNNER_NAME",
    )
    values = {key: os.environ.get(key, "") for key in keys}
    is_github = values["GITHUB_ACTIONS"].lower() == "true"
    return {
        "ci_provider": "github-actions" if is_github else "local",
        "ci_workflow": values["GITHUB_WORKFLOW"],
        "ci_run_id": values["GITHUB_RUN_ID"] if is_github else "",
        "ci_run_attempt": values["GITHUB_RUN_ATTEMPT"] if is_github else "0",
        "ci_ref": values["GITHUB_REF"],
        "ci_event_name": values["GITHUB_EVENT_NAME"],
        "ci_actor": values["GITHUB_ACTOR"],
        "ci_job": values["GITHUB_JOB"],
        "ci_repository": values["GITHUB_REPOSITORY"],
        "ci_runner": values["RUNNER_NAME"],
    }


def parse_environment_values(pairs: list[str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for pair in pairs:
        if "=" not in pair:
            raise IdentityError(f"invalid --ci-env value (expected KEY=VALUE): {pair!r}")
        key, value = pair.split("=", 1)
        result[key.strip()] = value.strip()
    return result


def _identity_digest(document: dict[str, Any]) -> str:
    clone = {key: value for key, value in document.items() if key != "identity_sha256"}
    payload = json.dumps(clone, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def freeze_identity(
    root: Path,
    *,
    build_id: str,
    build_type: str = "trusted",
    timestamp_utc: str | None = None,
    ci_environment: dict[str, str] | None = None,
    allow_dirty: bool = False,
) -> dict[str, Any]:
    """Capture the one immutable identity record for a build."""
    if not BUILD_ID_RE.fullmatch(build_id or ""):
        raise IdentityError(f"build_id must be 8-127 safe characters, got {build_id!r}")
    if build_type not in {"trusted", "experimental"}:
        raise IdentityError(f"build_type must be 'trusted' or 'experimental', got {build_type!r}")

    try:
        commit = git_full_commit(root)
    except IdentityError:
        if build_type != "experimental":
            raise
        commit = "UNAVAILABLE"

    try:
        dirty_files = git_status(root)
    except IdentityError:
        if build_type != "experimental":
            raise
        dirty_files = []
        source_dirty: bool | str = "unknown"
    else:
        source_dirty = bool(dirty_files)

    if source_dirty is True and build_type == "trusted" and not allow_dirty:
        raise DirtyWorkspaceError(dirty_files)

    try:
        tree_hash = source_tree_hash(root)
    except IdentityError:
        if build_type != "experimental":
            raise
        tree_hash = "UNAVAILABLE"

    env = ci_environment_from_env()
    if ci_environment:
        unknown = set(ci_environment) - set(env)
        if unknown:
            raise IdentityError(f"unknown CI identity keys: {sorted(unknown)}")
        env.update(ci_environment)

    document: dict[str, Any] = {
        "schema_version": IDENTITY_SCHEMA_VERSION,
        "build_id": build_id,
        "build_type": build_type,
        "frozen_at_utc": timestamp_utc or utc_now(),
        "source_commit": commit,
        "source_dirty": source_dirty,
        "source_tree_hash": tree_hash,
        "build_config_hash": build_config_hash(root),
        "source_date_epoch": source_date_epoch(root),
        **env,
    }
    document["identity_sha256"] = _identity_digest(document)
    return document


def validate_identity(document: dict[str, Any]) -> list[str]:
    """Structural validation; returns a list of human-readable errors."""
    errors: list[str] = []
    for key in REQUIRED_FIELDS:
        if key not in document:
            errors.append(f"missing field: {key}")
    if errors:
        return errors
    if document["schema_version"] != IDENTITY_SCHEMA_VERSION:
        errors.append(f"unsupported schema_version: {document['schema_version']!r}")
    if not isinstance(document["build_id"], str) or not BUILD_ID_RE.fullmatch(document["build_id"]):
        errors.append("invalid build_id")
    if document["build_type"] not in {"trusted", "experimental"}:
        errors.append("invalid build_type")
    if not isinstance(document["frozen_at_utc"], str) or not document["frozen_at_utc"]:
        errors.append("invalid frozen_at_utc")
    commit = document["source_commit"]
    if not isinstance(commit, str) or (
        commit != "UNAVAILABLE" and not FULL_SHA_RE.fullmatch(commit)
    ):
        errors.append("source_commit is not a full SHA (or explicit UNAVAILABLE)")
    if document["source_dirty"] not in (True, False, "unknown"):
        errors.append("invalid source_dirty")
    for key in ("source_tree_hash", "build_config_hash"):
        value = document[key]
        if not isinstance(value, str) or not value:
            errors.append(f"invalid {key}")
    epoch = document["source_date_epoch"]
    if not isinstance(epoch, int) or isinstance(epoch, bool) or epoch < 0:
        errors.append("invalid source_date_epoch")
    for key in (
        "ci_provider",
        "ci_workflow",
        "ci_run_id",
        "ci_run_attempt",
        "ci_ref",
        "ci_event_name",
        "ci_actor",
        "ci_job",
        "ci_repository",
        "ci_runner",
    ):
        if not isinstance(document.get(key), str):
            errors.append(f"invalid {key}")
    if document.get("identity_sha256") != _identity_digest(document):
        errors.append("identity_sha256 does not match the document")
    return errors


def load_identity(path: Path) -> dict[str, Any]:
    document = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise IdentityError(f"identity document is not an object: {path}")
    errors = validate_identity(document)
    if errors:
        raise IdentityError(f"invalid identity document {path}: " + "; ".join(errors))
    return document


def write_identity(document: dict[str, Any], path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(document, indent=2, sort_keys=True, ensure_ascii=True) + "\n"
    path.write_text(payload, encoding="utf-8")


def _record(
    name: str, status: str, detail: str, *, expected: str = "", actual: str = "", error: str = ""
) -> dict[str, str]:
    return {
        "name": name,
        "status": status,
        "detail": detail,
        "expected": expected,
        "actual": actual,
        "error": error,
    }


def verify_identity(
    document: dict[str, Any],
    root: Path,
    *,
    expected_commit: str | None = None,
    strict: bool = True,
) -> list[dict[str, str]]:
    """Re-check a frozen identity against the current source and expectations.

    This function is read-only and never upgrades a grade: a missing or failed
    check stays FAIL / NOT VERIFIED.
    """
    records: list[dict[str, str]] = []

    errors = validate_identity(document)
    records.append(
        _record(
            "identity_schema",
            PASS if not errors else FAIL,
            "frozen identity structure and self-hash",
            error="; ".join(errors),
        )
    )

    if document.get("build_type") == "trusted":
        dirty_ok = document.get("source_dirty") is False
        records.append(
            _record(
                "identity_trusted_clean",
                PASS if dirty_ok else FAIL,
                "trusted build must be frozen from a clean working tree",
                expected="False",
                actual=str(document.get("source_dirty")),
                error="" if dirty_ok else "trusted build was frozen from a dirty tree",
            )
        )
    else:
        records.append(
            _record(
                "identity_trusted_clean",
                NOT_VERIFIED,
                "experimental build: clean-tree requirement not applicable",
            )
        )

    if expected_commit:
        ok = document.get("source_commit") == expected_commit
        records.append(
            _record(
                "identity_expected_commit",
                PASS if ok else FAIL,
                "frozen commit matches the caller's expected commit",
                expected=expected_commit,
                actual=str(document.get("source_commit")),
            )
        )

    try:
        current_commit = git_full_commit(root)
    except IdentityError as exc:
        records.append(
            _record("identity_commit_available", FAIL, "HEAD must be readable", error=str(exc))
        )
    else:
        ok = current_commit == document.get("source_commit")
        records.append(
            _record(
                "identity_commit_unchanged",
                PASS if ok else FAIL,
                "HEAD did not change after the identity was frozen",
                expected=str(document.get("source_commit")),
                actual=current_commit,
            )
        )

    try:
        current_dirty = bool(git_status(root))
    except IdentityError as exc:
        records.append(
            _record(
                "identity_worktree_available", FAIL, "git status must be readable", error=str(exc)
            )
        )
    else:
        if strict and current_dirty:
            records.append(
                _record(
                    "identity_worktree_clean",
                    FAIL,
                    "working tree became dirty after the build started",
                    expected="False",
                    actual="True",
                )
            )
        else:
            records.append(
                _record(
                    "identity_worktree_clean",
                    PASS if document.get("source_dirty") == current_dirty else FAIL,
                    "working-tree state agrees with the frozen identity",
                    expected=str(document.get("source_dirty")),
                    actual=str(current_dirty),
                )
            )

    try:
        tree = source_tree_hash(root)
        config = build_config_hash(root)
    except IdentityError as exc:
        records.append(
            _record("identity_source_hash_available", FAIL, "source hashing failed", error=str(exc))
        )
    else:
        tree_ok = tree == document.get("source_tree_hash")
        config_ok = config == document.get("build_config_hash")
        records.append(
            _record(
                "identity_source_tree_hash",
                PASS if tree_ok else FAIL,
                "source tree hash unchanged since freeze",
                expected=str(document.get("source_tree_hash")),
                actual=tree,
            )
        )
        records.append(
            _record(
                "identity_build_config_hash",
                PASS if config_ok else FAIL,
                "build configuration hash unchanged since freeze",
                expected=str(document.get("build_config_hash")),
                actual=config,
            )
        )

    epoch = source_date_epoch(root)
    epoch_ok = epoch == document.get("source_date_epoch")
    records.append(
        _record(
            "identity_source_date_epoch",
            PASS if epoch_ok else FAIL,
            "SOURCE_DATE_EPOCH agrees with the frozen identity",
            expected=str(document.get("source_date_epoch")),
            actual=str(epoch),
        )
    )

    if document.get("ci_provider") == "local":
        run_ok = not document.get("ci_run_id") and document.get("ci_run_attempt") == "0"
        records.append(
            _record(
                "identity_ci_metadata",
                PASS if run_ok else FAIL,
                "local build is explicitly labelled and has no cloud run id",
                expected="local/no-run-id",
                actual=f"{document.get('ci_provider')}/{document.get('ci_run_id')}",
            )
        )
    else:
        run_ok = bool(document.get("ci_run_id")) and bool(document.get("ci_workflow"))
        records.append(
            _record(
                "identity_ci_metadata",
                PASS if run_ok else FAIL,
                "cloud build records workflow and run id",
                expected="github-actions with run id",
                actual=f"{document.get('ci_provider')}/{document.get('ci_run_id')}",
            )
        )
    return records


def all_pass(records: list[dict[str, str]]) -> bool:
    """Overall is PASS only when no check failed; NOT VERIFIED is non-fatal."""
    return all(r["status"] not in {FAIL} for r in records)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "verify"))
    parser.add_argument("--root", type=Path, default=None)
    parser.add_argument("--build-id", default="")
    parser.add_argument("--build-type", default="trusted", choices=("trusted", "experimental"))
    parser.add_argument("--timestamp", default=None)
    parser.add_argument("--ci-env", action="append", default=[])
    parser.add_argument("--expected-commit", default=None)
    parser.add_argument("--identity", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--allow-dirty", action="store_true")
    parser.add_argument("--no-strict", action="store_true")
    args = parser.parse_args(argv)

    root = (args.root or Path.cwd()).resolve()
    if args.root is None:
        root = repo_root(root)

    if args.action == "freeze":
        document = freeze_identity(
            root,
            build_id=args.build_id,
            build_type=args.build_type,
            timestamp_utc=args.timestamp,
            ci_environment=parse_environment_values(args.ci_env),
            allow_dirty=args.allow_dirty,
        )
        output = args.output or root / "build" / "iso" / "build-identity.json"
        write_identity(document, output)
        print(json.dumps(document, sort_keys=True))
        return 0

    identity_path = args.identity or root / "build" / "iso" / "build-identity.json"
    try:
        document = load_identity(identity_path)
    except (OSError, ValueError, IdentityError) as exc:
        print(f"identity verification FAIL: {exc}")
        return 1
    records = verify_identity(
        document,
        root,
        expected_commit=args.expected_commit,
        strict=not args.no_strict,
    )
    report = {
        "identity": identity_path.as_posix(),
        "records": records,
        "overall": PASS if all_pass(records) else FAIL,
    }
    if args.output:
        write_identity(report, args.output)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["overall"] == PASS else 1


if __name__ == "__main__":
    raise SystemExit(main())
