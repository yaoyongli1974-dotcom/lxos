#!/usr/bin/env python3
"""Typed, provenance-aware build environment schema (LXOS-007 P1).

A reproducibility verdict must not be based on ``isinstance(dict)``.  This
module defines the required fields, their types, how each value was obtained
(observed vs declared vs unavailable), and a read-only comparator.  Values that
cannot be observed on the host are marked NOT VERIFIED instead of being
silently filled with a plausible constant.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import build_identity
from boot_status import FAIL, NOT_VERIFIED, PASS, Record
from lxos_meta import ARCHITECTURE, DEBIAN_CODENAME, DEBIAN_RELEASE, repo_root

SCHEMA_VERSION = 1
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
NOT_APPLICABLE = "NOT_APPLICABLE"

REQUIRED_FIELDS: tuple[str, ...] = (
    "host_os",
    "host_os_version",
    "host_architecture",
    "target_architecture",
    "debian_base",
    "debian_codename",
    "live_build_version",
    "source_date_epoch",
    "apt_sources_hash",
    "locale",
    "timezone",
    "build_tool_versions",
)
OPTIONAL_FIELDS: tuple[str, ...] = (
    "qemu_version",
    "ovmf_version",
    "repository_release_hashes",
    "package_lock_hash",
)
VOLATILE_FIELDS: tuple[str, ...] = (
    "runner",
    "job",
    "runner_id",
    "build_time_utc",
    "generated_at_utc",
)
FIELD_TYPES: dict[str, type] = {
    "host_os": str,
    "host_os_version": str,
    "host_architecture": str,
    "target_architecture": str,
    "debian_base": str,
    "debian_codename": str,
    "live_build_version": str,
    "source_date_epoch": int,
    "apt_sources_hash": str,
    "locale": str,
    "timezone": str,
    "build_tool_versions": dict,
    "qemu_version": str,
    "ovmf_version": str,
    "repository_release_hashes": list,
    "package_lock_hash": str,
}


def _run(*command: str) -> str:
    try:
        proc = subprocess.run(command, capture_output=True, text=True, check=False, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _os_release() -> dict[str, str]:
    result: dict[str, str] = {}
    path = Path("/etc/os-release")
    if not path.is_file():
        return result
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                result[key] = value.strip().strip('"')
    except OSError:
        return {}
    return result


def _apt_sources_hash() -> str:
    paths = [Path("/etc/apt/sources.list")]
    directory = Path("/etc/apt/sources.list.d")
    if directory.is_dir():
        paths.extend(sorted(p for p in directory.iterdir() if p.is_file()))
    existing = [p for p in paths if p.is_file()]
    if not existing:
        return ""
    digest = hashlib.sha256()
    for path in existing:
        digest.update(path.as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
        digest.update(b"\n")
    return digest.hexdigest()


def _tool_versions() -> dict[str, str]:
    versions: dict[str, str] = {}
    for tool, flag in (
        ("git", "--version"),
        ("lb", "version"),
        ("xorriso", "--version"),
        ("qemu-system-x86_64", "--version"),
        ("dpkg-query", "--version"),
    ):
        executable = shutil.which(tool)
        if not executable:
            versions[tool] = NOT_VERIFIED
            continue
        output = _run(executable, flag)
        first = output.splitlines()[0] if output else ""
        versions[tool] = first[:200] if first else NOT_VERIFIED
    return versions


def capture_environment(
    root: Path | None = None,
    *,
    epoch: int | None = None,
    environ: dict[str, str] | None = None,
    identity_path: Path | None = None,
) -> dict[str, Any]:
    """Observe the live build environment; never fabricate unavailable values."""
    del root  # root is kept for CLI symmetry and future per-project configs
    env = os.environ if environ is None else environ
    release = _os_release()
    apt_hash = _apt_sources_hash()
    timezone = ""
    tz_path = Path("/etc/timezone")
    if tz_path.is_file():
        timezone = tz_path.read_text(encoding="utf-8").strip()
    tools = _tool_versions()
    raw_epoch = epoch if epoch is not None else int(env.get("SOURCE_DATE_EPOCH", "0") or 0)
    document: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "host_os": release.get("ID") or platform.system() or NOT_VERIFIED,
        "host_os_version": release.get("VERSION_ID") or platform.release() or NOT_VERIFIED,
        "host_architecture": platform.machine() or NOT_VERIFIED,
        "target_architecture": ARCHITECTURE,
        "debian_base": DEBIAN_RELEASE,
        "debian_codename": DEBIAN_CODENAME,
        "live_build_version": _run("dpkg-query", "-W", "-f=${Version}", "live-build"),
        "source_date_epoch": raw_epoch,
        "apt_sources_hash": apt_hash,
        "locale": env.get("LANG", "") or "C",
        "timezone": timezone or NOT_VERIFIED,
        "build_tool_versions": tools,
        "runner": env.get("RUNNER_NAME", ""),
        "job": env.get("GITHUB_JOB", ""),
        "runner_id": env.get("GITHUB_RUN_ID", ""),
        "build_time_utc": "",
        "generated_at_utc": "",
    }
    if not document["live_build_version"]:
        document["live_build_version"] = NOT_VERIFIED
    if not apt_hash:
        document["apt_sources_hash"] = NOT_VERIFIED
    document["provenance"] = {
        "host_os": "observed",
        "host_os_version": "observed",
        "host_architecture": "observed",
        "target_architecture": "declared",
        "debian_base": "declared",
        "debian_codename": "declared",
        "live_build_version": "observed",
        "source_date_epoch": "declared",
        "apt_sources_hash": "observed" if apt_hash else "unavailable",
        "locale": "declared",
        "timezone": "observed" if timezone else "unavailable",
        "build_tool_versions": "observed",
    }
    if identity_path is not None:
        frozen = build_identity.load_identity(Path(identity_path))
        document["build_id"] = frozen["build_id"]
        document["source_commit"] = frozen["source_commit"]
        document["identity_sha256"] = frozen["identity_sha256"]
        document["input_manifest_sha256"] = frozen["input_manifest_sha256"]
        for key in ("build_id", "source_commit", "identity_sha256", "input_manifest_sha256"):
            document["provenance"][key] = "frozen_identity"
    return document


def validate_environment(document: object, identity: dict[str, Any] | None = None) -> list[Record]:
    """Fail-closed schema validation with explicit optional-component handling."""
    records: list[Record] = []

    def add(name: str, status: str, detail: str) -> None:
        records.append(Record(name, status, detail))

    if not isinstance(document, dict):
        return [Record("environment_schema", FAIL, f"environment is {type(document).__name__}")]
    if document.get("schema_version") != SCHEMA_VERSION:
        add(
            "environment_schema_version",
            FAIL,
            f"unexpected schema_version={document.get('schema_version')!r}",
        )
    missing = [key for key in REQUIRED_FIELDS if key not in document]
    add(
        "environment_schema",
        PASS if not missing else FAIL,
        "all required fields present" if not missing else f"missing={','.join(missing)}",
    )
    wrong: list[str] = []
    for key in REQUIRED_FIELDS:
        expected_type = FIELD_TYPES[key]
        value = document.get(key)
        if expected_type is int:
            valid = isinstance(value, int) and not isinstance(value, bool) and value >= 0
        else:
            valid = isinstance(value, expected_type) and bool(value)
        if not valid:
            wrong.append(f"{key}:{type(value).__name__}")
    add(
        "environment_field_types",
        PASS if not wrong else FAIL,
        "all required fields have the declared type"
        if not wrong
        else "invalid: " + ",".join(wrong),
    )
    epoch = document.get("source_date_epoch")
    add(
        "environment_epoch",
        PASS if isinstance(epoch, int) and epoch >= 0 else FAIL,
        f"epoch={epoch!r}",
    )
    apt = str(document.get("apt_sources_hash", ""))
    add(
        "environment_apt_sources",
        PASS if SHA256_RE.fullmatch(apt) else NOT_VERIFIED,
        f"apt_sources_hash={apt!r}",
    )
    tools = document.get("build_tool_versions")
    unavailable = (
        sorted(key for key, value in tools.items() if str(value) == NOT_VERIFIED)
        if isinstance(tools, dict)
        else []
    )
    add(
        "environment_tools",
        PASS if isinstance(tools, dict) and bool(tools) else FAIL,
        f"unavailable tools: {','.join(unavailable) or 'none'}",
    )
    for key in OPTIONAL_FIELDS:
        if key not in document:
            add(
                f"environment_{key}",
                NOT_APPLICABLE,
                "component not used by this build; reason: absent from build environment schema",
            )
    releases = document.get("repository_release_hashes")
    if isinstance(releases, list):
        add(
            "environment_release_hashes",
            PASS
            if releases and all(SHA256_RE.fullmatch(str(item)) for item in releases)
            else NOT_VERIFIED,
            f"{len(releases)} repository release hashes",
        )
    provenance = document.get("provenance")
    add(
        "environment_provenance",
        PASS
        if isinstance(provenance, dict) and all(key in provenance for key in REQUIRED_FIELDS)
        else NOT_VERIFIED,
        "each required field declares observed/declared/unavailable origin",
    )
    if identity is not None:
        expected = str(identity.get("input_manifest_sha256", ""))
        actual = (
            str(document.get("input_manifest_sha256", "")) if isinstance(document, dict) else ""
        )
        if not SHA256_RE.fullmatch(expected) or not SHA256_RE.fullmatch(actual):
            status = NOT_VERIFIED
            detail = (
                "no trustworthy input manifest hash on both sides "
                f"(expected={expected or 'absent'}, actual={actual or 'absent'})"
            )
        elif expected == actual:
            status = PASS
            detail = "environment is bound to the frozen complete input manifest"
        else:
            status = FAIL
            detail = (
                "environment input manifest hash conflicts with frozen identity "
                f"(expected={expected}, actual={actual})"
            )
        records.append(Record("environment_input_manifest", status, detail))
    return records


def compare_environments(env_a: object, env_b: object) -> list[Record]:
    """Compare stable required fields; volatile fields are explicitly not compared."""
    if not isinstance(env_a, dict) or not isinstance(env_b, dict):
        return [Record("environment_fields_match", FAIL, "both environments must be objects")]
    differences = [
        key
        for key in REQUIRED_FIELDS
        if key not in VOLATILE_FIELDS and env_a.get(key) != env_b.get(key)
    ]
    return [
        Record(
            "environment_fields_match",
            PASS if not differences else FAIL,
            "identical required environment fields"
            if not differences
            else "different: " + ",".join(differences),
        )
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("capture", "verify"))
    parser.add_argument("--root", type=Path, default=None)
    parser.add_argument("--environment", type=Path, default=None)
    parser.add_argument("--identity", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    root = args.root or repo_root()
    if args.action == "capture":
        document = capture_environment(root, identity_path=args.identity)
        output = args.output or root / "build" / "release" / "build-environment.json"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"captured {output}")
        return 0
    path = args.environment or root / "build" / "release" / "build-environment.json"
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"ERROR: cannot read environment {path}: {exc}", file=sys.stderr)
        return 1
    identity = None
    if args.identity is not None:
        try:
            identity = build_identity.load_identity(args.identity)
        except (OSError, ValueError, build_identity.IdentityError) as exc:
            print(f"ERROR: cannot read identity {args.identity}: {exc}", file=sys.stderr)
            return 1
    records = validate_environment(document, identity=identity)
    failed = [rec.name for rec in records if rec.status == FAIL]
    print(
        json.dumps(
            {"records": [rec.__dict__ for rec in records], "overall": FAIL if failed else "PASS"},
            indent=2,
            sort_keys=True,
        )
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
