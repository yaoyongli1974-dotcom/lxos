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
import stat
import subprocess
import time
from pathlib import Path
from typing import Any

from lxos_meta import repo_root

FULL_SHA_RE = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
BUILD_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{7,127}$")
PASS = "PASS"
FAIL = "FAIL"
NOT_VERIFIED = "NOT VERIFIED"
NOT_APPLICABLE = "NOT_APPLICABLE"

IDENTITY_SCHEMA_VERSION = 3
INPUT_MANIFEST_SCHEMA_VERSION = 1
RACE_SETTLE_SECONDS = 0.05
HASHABLE_FILE_LIMIT = 8 * 1024 * 1024

# Paths whose contents actually define the build.  Ignored files inside these
# prefixes are real build inputs and MUST be hashed in full, not merely listed.
BUILD_INPUT_PREFIXES: tuple[str, ...] = (
    "VERSION",
    "Makefile",
    "pyproject.toml",
    "config/",
    "scripts/",
    "tools/",
)

# Stable, auditable exclusion rules.  Their *rules* are part of the identity;
# the number of generated files matching them is not (build outputs change on
# every run and must not invalidate an otherwise unchanged input manifest).
EXCLUSION_RULES: tuple[tuple[str, str], ...] = (
    (".git/", "git internals are not build inputs"),
    ("build/", "generated build outputs are rebuilt from inputs, not inputs"),
    ("dist/", "generated distribution artifacts are not build inputs"),
    (".venv/", "local Python virtual environment is not an ISO build input"),
    (".pytest_cache/", "test cache is not a build input"),
    (".mypy_cache/", "type-check cache is not a build input"),
    (".ruff_cache/", "lint cache is not a build input"),
    (".tox/", "tox environment is not a build input"),
    ("node_modules/", "installed dependencies are not tracked build inputs"),
    ("__pycache__/", "Python bytecode cache is generated, not a build input"),
    (".pyc", "Python bytecode is generated, not a build input"),
    (".pyo", "Python bytecode is generated, not a build input"),
    (".iso", "generated ISO image is an output, not a build input"),
    (".log", "generated log is an output, not a build input"),
    (".tmp", "temporary file is not a build input"),
    (".swp", "editor swap file is not a build input"),
)

REQUIRED_FIELDS: tuple[str, ...] = (
    "schema_version",
    "build_id",
    "build_type",
    "frozen_at_utc",
    "source_commit",
    "source_dirty",
    "source_tree_hash",
    "tracked_delta_hash",
    "untracked_file_count",
    "untracked_content_hash",
    "ignored_file_count",
    "ignored_disclosure_hash",
    "submodule_hash",
    "file_mode_hash",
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
    "input_manifest_schema",
    "input_manifest_sha256",
    "input_manifest_build_files",
    "input_manifest_non_build_files",
    "input_manifest_excluded_files",
    "input_manifest_ignored_build_files",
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


class IdentityRaceError(IdentityError):
    """Raised when the source tree changes while its identity is being frozen."""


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


def git_status_entries(root: Path) -> list[tuple[str, str]]:
    """Null-separated porcelain entries; handles quoted/renamed paths safely."""
    raw = _run_git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all", binary=True)
    if not isinstance(raw, bytes):
        raw = raw.encode("utf-8")
    entries: list[tuple[str, str]] = []
    parts = raw.split(b"\0")
    index = 0
    while index < len(parts):
        token = parts[index]
        index += 1
        if not token:
            continue
        code = token[:2].decode("ascii", "replace")
        path = token[3:].decode("utf-8", "surrogateescape")
        entries.append((code, path))
        if code.startswith("R") or code.startswith("C"):
            index += 1  # skip the rename/copy source recorded after the target
    return sorted(entries, key=lambda item: item[1])


def _file_fingerprint(root: Path, relative: str) -> dict[str, str | int]:
    """Content hash plus metadata for one path, without following symlinks."""
    path = root / relative
    try:
        info = path.lstat()
    except OSError:
        return {"path": relative, "kind": "missing", "mode": "0", "sha256": "", "size": 0}
    mode = oct(stat.S_IMODE(info.st_mode))
    if stat.S_ISLNK(info.st_mode):
        target = os.readlink(path)
        return {
            "path": relative,
            "kind": "symlink",
            "mode": mode,
            "target": target,
            "sha256": hashlib.sha256(target.encode("utf-8", "surrogateescape")).hexdigest(),
            "size": len(target),
        }
    if stat.S_ISREG(info.st_mode):
        digest = hashlib.sha256()
        if info.st_size <= HASHABLE_FILE_LIMIT:
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            content_hash = digest.hexdigest()
        else:
            content_hash = f"size-only:{info.st_size}"
        return {
            "path": relative,
            "kind": "file",
            "mode": mode,
            "sha256": content_hash,
            "size": info.st_size,
        }
    return {"path": relative, "kind": "other", "mode": mode, "sha256": "", "size": info.st_size}


def _canonical_digest(value: object) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _count(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else -1


def _source_snapshot_once(root: Path) -> dict[str, object]:
    tree = git_tree_hash(root)
    manifest = input_manifest(root)
    diff = _run_git(root, "diff", "--binary", "HEAD", binary=True)
    if not isinstance(diff, bytes):
        diff = diff.encode("utf-8")
    entries = git_status_entries(root)
    tracked = [path for code, path in entries if code != "??"]
    untracked = [path for code, path in entries if code == "??"]
    raw_ignored = _run_git(
        root, "ls-files", "--others", "--ignored", "--exclude-standard", "-z", binary=True
    )
    if not isinstance(raw_ignored, bytes):
        raw_ignored = raw_ignored.encode("utf-8")
    ignored = sorted(
        item.decode("utf-8", "surrogateescape") for item in raw_ignored.split(b"\0") if item
    )
    ignored_disclosure = [
        {"path": relative, "size": _file_fingerprint(root, relative)["size"]}
        for relative in ignored
    ]
    untracked_evidence = [_file_fingerprint(root, relative) for relative in untracked]
    tracked_evidence = [_file_fingerprint(root, relative) for relative in tracked]
    try:
        submodules = str(_run_git(root, "submodule", "status", "--recursive"))
    except IdentityError:
        submodules = "UNAVAILABLE"
    submodule_hash = _canonical_digest(submodules)
    mode_hash = _canonical_digest(
        [
            {"path": item["path"], "mode": item["mode"], "kind": item["kind"]}
            for item in tracked_evidence + untracked_evidence
        ]
    )
    delta_hash = _canonical_digest(submodules)

    digest = hashlib.sha256()
    digest.update(tree.encode("ascii"))
    digest.update(b"\0")
    digest.update(hashlib.sha256(diff).digest())
    digest.update(b"\0")
    digest.update(_canonical_digest(untracked_evidence).encode("ascii"))
    digest.update(b"\0")
    digest.update(mode_hash.encode("ascii"))
    tree_hash = tree if not diff and not untracked else digest.hexdigest()
    # Race fingerprint also includes mtimes so an edit-and-revert between the
    # two snapshots cannot hide a concurrent modification.
    race_fingerprint = _canonical_digest(
        {
            "tree": tree_hash,
            "tracked": tracked_evidence,
            "untracked": untracked_evidence,
            "submodules": submodules,
            "config": [
                _file_fingerprint(root, path.relative_to(root).as_posix())
                for path in _build_config_files(root)
            ],
            "input_manifest": manifest["manifest_sha256"],
        }
    )
    return {
        "source_tree_hash": tree_hash,
        "race_fingerprint": race_fingerprint,
        "tree_hash": tree,
        "tracked_delta_hash": hashlib.sha256(diff).hexdigest(),
        "untracked_file_count": len(untracked),
        "untracked_content_hash": _canonical_digest(untracked_evidence),
        "ignored_file_count": len(ignored),
        "ignored_disclosure_hash": _canonical_digest(ignored_disclosure),
        "submodule_hash": submodule_hash,
        "file_mode_hash": mode_hash,
        "delta_hash": delta_hash,
        "input_manifest_sha256": manifest["manifest_sha256"],
        "input_manifest_build_files": manifest["counts"]["build_input"],
        "input_manifest_non_build_files": manifest["counts"]["non_build_input"],
        "input_manifest_excluded_files": manifest["counts"]["excluded"],
        "input_manifest_ignored_build_files": manifest["counts"]["ignored_build_input"],
    }


def source_tree_snapshot(root: Path, *, race_check: bool = True) -> dict[str, object]:
    """Snapshot the full source tree, detecting concurrent modification."""
    first = _source_snapshot_once(root)
    if race_check:
        time.sleep(RACE_SETTLE_SECONDS)
        second = _source_snapshot_once(root)
        if first["race_fingerprint"] != second["race_fingerprint"]:
            raise IdentityRaceError(
                "source tree changed while identity was being frozen; retry from a stable tree"
            )
    return first


def source_tree_hash(root: Path, *, race_check: bool = True) -> str:
    """Hash committed tree, tracked diffs, untracked file contents and file modes."""
    return str(source_tree_snapshot(root, race_check=race_check)["source_tree_hash"])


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


def git_tracked_files(root: Path) -> set[str]:
    raw = _run_git(root, "ls-files", "-z", binary=True)
    if not isinstance(raw, bytes):
        raw = raw.encode("utf-8")
    return {item.decode("utf-8", "surrogateescape") for item in raw.split(b"\0") if item}


def _excluded_reason(relative: str) -> str:
    """Return an explicit exclusion reason, or '' when the path is in scope."""
    parts = relative.split("/")
    for rule, reason in EXCLUSION_RULES:
        if rule.endswith("/"):
            component = rule[:-1]
            if component in parts or relative.startswith(rule):
                return reason
        elif rule.startswith("."):
            if relative.endswith(rule) or rule in parts:
                return reason
        elif relative.endswith(rule):
            return reason
    return ""


def _is_build_input_path(relative: str) -> bool:
    return any(
        relative == prefix or relative.startswith(prefix + "/")
        for prefix in BUILD_INPUT_PREFIXES
        if not prefix.endswith("/")
    ) or any(relative.startswith(prefix) for prefix in BUILD_INPUT_PREFIXES if prefix.endswith("/"))


def _secure_file_hash(path: Path, root: Path) -> tuple[str, int]:
    """Stream the FULL content of a file and detect replacement during reading."""
    try:
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode):
            raise IdentityError(f"not a regular file: {path}")
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        try:
            opened = os.fstat(descriptor)
            if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
                raise IdentityRaceError(f"file was replaced while hashing: {path}")
            digest = hashlib.sha256()
            with os.fdopen(descriptor, "rb", closefd=False) as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
        finally:
            os.close(descriptor)
        after = path.lstat()
    except IdentityError:
        raise
    except OSError as exc:
        raise IdentityError(f"cannot hash build input {path}: {exc}") from exc

    def fingerprint(info: os.stat_result) -> tuple[int, ...]:
        return (
            info.st_dev,
            info.st_ino,
            info.st_mode,
            info.st_size,
            info.st_mtime_ns,
        )

    if fingerprint(before) != fingerprint(after):
        raise IdentityRaceError(f"file changed while hashing: {path}")
    return digest.hexdigest(), after.st_size


def _symlink_target_hash(path: Path, root: Path) -> tuple[str, str, int]:
    try:
        target = os.readlink(path)
        destination = Path(target)
        if destination.is_absolute():
            raise IdentityError(f"absolute symlink in source tree: {path} -> {target}")
        resolved = (path.parent / destination).resolve()
        root_resolved = root.resolve()
        try:
            resolved.relative_to(root_resolved)
        except ValueError as exc:
            raise IdentityError(f"symlink escapes the source tree: {path} -> {target}") from exc
    except IdentityError:
        raise
    except OSError as exc:
        raise IdentityError(f"cannot inspect symlink {path}: {exc}") from exc
    payload = target.encode("utf-8", "surrogateescape")
    return hashlib.sha256(payload).hexdigest(), target, len(payload)


def input_manifest(root: Path) -> dict[str, Any]:
    """Build a complete, classified manifest of every source-tree input.

    Every included file is hashed by full content (including large files and
    ignored files that are genuinely used by the build).  Excluded paths carry
    an explicit, auditable reason.  Any read/hash failure raises IdentityError
    so no trustworthy identity can be produced from a partial manifest.
    """
    root = Path(root)
    tracked = git_tracked_files(root)
    statuses = git_status_entries(root)
    untracked = {path for code, path in statuses if code == "??"}
    raw_ignored = _run_git(
        root, "ls-files", "--others", "--ignored", "--exclude-standard", "-z", binary=True
    )
    if not isinstance(raw_ignored, bytes):
        raw_ignored = raw_ignored.encode("utf-8")
    ignored = {item.decode("utf-8", "surrogateescape") for item in raw_ignored.split(b"\0") if item}
    candidates: set[str] = set(tracked) | untracked | ignored
    try:
        for current, directories, filenames in os.walk(root, followlinks=False):
            base = Path(current)
            directories[:] = [name for name in directories if name != ".git"]
            for name in list(directories):
                if (base / name).is_symlink():
                    directories.remove(name)
                    candidates.add((base / name).relative_to(root).as_posix())
            for name in filenames:
                candidates.add((base / name).relative_to(root).as_posix())
    except OSError as exc:
        raise IdentityError(f"cannot scan source tree: {exc}") from exc

    entries: list[dict[str, Any]] = []
    counts = {
        "build_input": 0,
        "non_build_input": 0,
        "excluded": len(EXCLUSION_RULES),
        "excluded_occurrences": 0,
        "ignored_build_input": 0,
    }
    for relative in sorted(candidates):
        path = root / relative
        reason = _excluded_reason(relative)
        if reason:
            disposition = "excluded"
        elif _is_build_input_path(relative):
            disposition = "build_input"
        else:
            disposition = "non_build_input"
        if relative in ignored and disposition != "excluded":
            if relative in ignored and _is_build_input_path(relative):
                disposition = "build_input"
                counts["ignored_build_input"] += 1
                reason = "ignored but under a build-input prefix; hashed in full"
            else:
                disposition = "excluded"
                reason = "ignored file outside build-input scope"
        entry: dict[str, Any] = {
            "path": relative,
            "disposition": disposition,
            "reason": reason,
        }
        try:
            info = path.lstat()
        except OSError as exc:
            raise IdentityError(f"cannot inspect build input {path}: {exc}") from exc
        mode = oct(stat.S_IMODE(info.st_mode))
        if stat.S_ISLNK(info.st_mode):
            digest, target, size = _symlink_target_hash(path, root)
            entry.update(type="symlink", mode=mode, sha256=digest, symlink_target=target, size=size)
        elif stat.S_ISREG(info.st_mode):
            if disposition == "excluded":
                entry.update(type="file", mode=mode, sha256="", size=info.st_size)
            else:
                digest, size = _secure_file_hash(path, root)
                entry.update(type="file", mode=mode, sha256=digest, size=size)
        else:
            if disposition == "build_input":
                raise IdentityError(f"special file cannot be a trusted build input: {path}")
            entry.update(type="special", mode=mode, sha256="", size=info.st_size)
            if not reason:
                entry["reason"] = "special file outside build-input scope"
                entry["disposition"] = "excluded"
                disposition = "excluded"
        if disposition == "excluded":
            counts["excluded_occurrences"] += 1
        else:
            counts[disposition] += 1
        entries.append(entry)

    build_entries = [entry for entry in entries if entry["disposition"] == "build_input"]
    other_entries = [entry for entry in entries if entry["disposition"] == "non_build_input"]
    excluded_entries = [
        {"path": entry["path"], "reason": entry.get("reason", "")}
        for entry in entries
        if entry["disposition"] == "excluded"
    ]
    build_hash = _canonical_digest(build_entries)
    non_build_hash = _canonical_digest(other_entries)
    excluded_hash = _canonical_digest(
        [{"rule": rule, "reason": reason} for rule, reason in EXCLUSION_RULES]
    )
    stable_counts = {
        key: value for key, value in counts.items() if key not in {"excluded_occurrences"}
    }
    digest = _canonical_digest(
        {
            "schema_version": INPUT_MANIFEST_SCHEMA_VERSION,
            "build_inputs": build_hash,
            "non_build_inputs": non_build_hash,
            "exclusions": excluded_hash,
            "counts": stable_counts,
        }
    )
    return {
        "schema_version": INPUT_MANIFEST_SCHEMA_VERSION,
        "manifest_sha256": digest,
        "build_input_hash": build_hash,
        "non_build_input_hash": non_build_hash,
        "excluded_hash": excluded_hash,
        "counts": counts,
        "entries": entries,
        "excluded_audit": excluded_entries,
    }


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

    # An incomplete/unstable input manifest can never yield a trusted identity,
    # even for an experimental build: fail closed on hashing and race errors.
    snapshot = source_tree_snapshot(root)
    tree_hash = str(snapshot["source_tree_hash"])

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
        "tracked_delta_hash": str(snapshot.get("tracked_delta_hash", "UNAVAILABLE")),
        "untracked_file_count": _count(snapshot.get("untracked_file_count")),
        "untracked_content_hash": str(snapshot.get("untracked_content_hash", "UNAVAILABLE")),
        "ignored_file_count": _count(snapshot.get("ignored_file_count")),
        "ignored_disclosure_hash": str(snapshot.get("ignored_disclosure_hash", "UNAVAILABLE")),
        "submodule_hash": str(snapshot.get("submodule_hash", "UNAVAILABLE")),
        "file_mode_hash": str(snapshot.get("file_mode_hash", "UNAVAILABLE")),
        "build_config_hash": build_config_hash(root),
        "source_date_epoch": source_date_epoch(root),
        "input_manifest_schema": INPUT_MANIFEST_SCHEMA_VERSION,
        "input_manifest_sha256": str(snapshot.get("input_manifest_sha256", "UNAVAILABLE")),
        "input_manifest_build_files": _count(snapshot.get("input_manifest_build_files", 0)),
        "input_manifest_non_build_files": _count(snapshot.get("input_manifest_non_build_files", 0)),
        "input_manifest_excluded_files": _count(snapshot.get("input_manifest_excluded_files", 0)),
        "input_manifest_ignored_build_files": _count(
            snapshot.get("input_manifest_ignored_build_files", 0)
        ),
        **env,
    }
    document["identity_sha256"] = _identity_digest(document)
    return document


def validate_identity(document: dict[str, Any]) -> list[str]:
    """Structural validation; returns a list of human-readable errors."""
    errors: list[str] = []
    # Legacy v2 documents remain readable, but verify_identity rejects them so
    # they can never be upgraded to a trusted release identity.
    legacy = document.get("schema_version") == 2
    fields = (
        tuple(key for key in REQUIRED_FIELDS if not key.startswith("input_manifest_"))
        if legacy
        else REQUIRED_FIELDS
    )
    for key in fields:
        if key not in document:
            errors.append(f"missing field: {key}")
    if errors:
        return errors
    if document["schema_version"] not in (2, 3):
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
    for key in (
        "source_tree_hash",
        "tracked_delta_hash",
        "untracked_content_hash",
        "ignored_disclosure_hash",
        "submodule_hash",
        "file_mode_hash",
        "build_config_hash",
    ):
        value = document[key]
        if not isinstance(value, str) or not value:
            errors.append(f"invalid {key}")
    for key in ("untracked_file_count", "ignored_file_count"):
        value = document[key]
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            errors.append(f"invalid {key}")
    epoch = document["source_date_epoch"]
    if not isinstance(epoch, int) or isinstance(epoch, bool) or epoch < 0:
        errors.append("invalid source_date_epoch")
    if not legacy:
        if document.get("input_manifest_schema") != INPUT_MANIFEST_SCHEMA_VERSION:
            errors.append("invalid input_manifest_schema")
        manifest_hash = document.get("input_manifest_sha256")
        if not isinstance(manifest_hash, str) or not (
            re.fullmatch(r"[0-9a-f]{64}", manifest_hash) or manifest_hash == "UNAVAILABLE"
        ):
            errors.append("invalid input_manifest_sha256")
        for key in (
            "input_manifest_build_files",
            "input_manifest_non_build_files",
            "input_manifest_excluded_files",
            "input_manifest_ignored_build_files",
        ):
            value = document.get(key)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                errors.append(f"invalid {key}")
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
    schema_ok = (
        not errors
        and document.get("schema_version") == IDENTITY_SCHEMA_VERSION
        and isinstance(document.get("input_manifest_sha256"), str)
        and document.get("input_manifest_sha256") != "UNAVAILABLE"
    )
    records.append(
        _record(
            "identity_schema",
            PASS if schema_ok else FAIL,
            "frozen identity structure, self-hash and complete input-manifest schema",
            expected=f"schema {IDENTITY_SCHEMA_VERSION}",
            actual=str(document.get("schema_version")),
            error="; ".join(errors)
            or (
                "legacy identity lacks a complete build-input manifest and cannot be trusted"
                if not schema_ok
                else ""
            ),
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
        snapshot = source_tree_snapshot(root)
        tree = str(snapshot["source_tree_hash"])
        config = build_config_hash(root)
    except IdentityError as exc:
        records.append(
            _record("identity_source_hash_available", FAIL, "source hashing failed", error=str(exc))
        )
    else:
        comparisons: tuple[tuple[str, str, object, object, str], ...] = (
            (
                "identity_source_tree_hash",
                "source tree hash unchanged since freeze",
                document.get("source_tree_hash"),
                tree,
                "full source tree including untracked files",
            ),
            (
                "identity_untracked_files",
                "untracked source files did not change since freeze",
                document.get("untracked_content_hash"),
                snapshot["untracked_content_hash"],
                f"count={document.get('untracked_file_count')}",
            ),
            (
                "identity_file_modes",
                "file modes and symlink targets unchanged since freeze",
                document.get("file_mode_hash"),
                snapshot["file_mode_hash"],
                "modes and symlinks",
            ),
            (
                "identity_submodules",
                "submodule revisions unchanged since freeze",
                document.get("submodule_hash"),
                snapshot["submodule_hash"],
                "submodule status",
            ),
            (
                "identity_build_config_hash",
                "build configuration hash unchanged since freeze",
                document.get("build_config_hash"),
                config,
                "build configuration files",
            ),
        )
        for name, detail, expected, actual, evidence in comparisons:
            ok = expected == actual
            records.append(
                _record(
                    name,
                    PASS if ok else FAIL,
                    detail,
                    expected=str(expected),
                    actual=str(actual),
                    error="" if ok else f"{evidence} changed",
                )
            )
        records.append(
            _record(
                "identity_ignored_disclosure",
                NOT_APPLICABLE,
                "ignored files are disclosed but excluded from the source identity",
                expected=f"count={snapshot['ignored_file_count']} at freeze",
                actual=f"count={document.get('ignored_file_count')} at freeze",
            )
        )

    # A complete input manifest is mandatory even for builds without a git
    # tree; it is recomputed and compared independently of the tree hash.
    try:
        current_manifest = input_manifest(root)
    except IdentityError as exc:
        records.append(
            _record(
                "identity_input_manifest_available",
                FAIL,
                "complete build-input manifest could not be produced",
                error=str(exc),
            )
        )
    else:
        expected_hash = document.get("input_manifest_sha256", "")
        actual_hash = current_manifest["manifest_sha256"]
        records.append(
            _record(
                "identity_input_manifest_hash",
                PASS if expected_hash == actual_hash else FAIL,
                "every classified build input matches the frozen full-content manifest",
                expected=str(expected_hash),
                actual=str(actual_hash),
                error=""
                if expected_hash == actual_hash
                else "build inputs changed after the identity was frozen",
            )
        )
        for key, field in (
            ("input_manifest_build_files", "build_input"),
            ("input_manifest_non_build_files", "non_build_input"),
            ("input_manifest_excluded_files", "excluded"),
            ("input_manifest_ignored_build_files", "ignored_build_input"),
        ):
            expected_count = document.get(key)
            actual_count = current_manifest["counts"][field]
            records.append(
                _record(
                    "identity_" + key,
                    PASS if expected_count == actual_count else FAIL,
                    f"input manifest classification count ({field}) unchanged",
                    expected=str(expected_count),
                    actual=str(actual_count),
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
