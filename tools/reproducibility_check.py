#!/usr/bin/env python3
"""Fail-closed two-build reproducibility verification.

LXOS-007: a missing or unverifiable key-file manifest, a mismatched package
set, a changed boot structure or a copied ISO can no longer produce
FUNCTIONALLY_REPRODUCIBLE.  Hashes are always recomputed from real files.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import build_execution_evidence as bee
from boot_status import FAIL, NOT_VERIFIED, PASS, Record

NOT_APPLICABLE = "NOT_APPLICABLE"
BYTE_REPRODUCIBLE = "BYTE_REPRODUCIBLE"
FUNCTIONALLY_REPRODUCIBLE = "FUNCTIONALLY_REPRODUCIBLE"
NOT_REPRODUCIBLE = "NOT_REPRODUCIBLE"
VERDICTS = (BYTE_REPRODUCIBLE, FUNCTIONALLY_REPRODUCIBLE, NOT_REPRODUCIBLE, NOT_VERIFIED)

FULL_SHA_RE = re.compile(r"^[0-9a-f]{40}$|^[0-9a-f]{64}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

REQUIRED_INFO_FIELDS = (
    "version",
    "commit_sha",
    "architecture",
    "debian_base",
    "iso_filename",
    "live_build_version",
    "source_commit",
    "build_id",
    "build_config_hash",
    "source_tree_hash",
    "source_date_epoch",
    "source_dirty",
    "iso_sha256",
    "manifest_sha256",
    "manifest_package_count",
    "identity_sha256",
    "frozen_at_utc",
    "build_type",
)
ENVIRONMENT_REQUIRED = (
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
ENVIRONMENT_VOLATILE = ("runner", "job", "runner_id", "build_time_utc", "generated_at_utc")
ENVIRONMENT_OPTIONAL = (
    "qemu_version",
    "ovmf_version",
    "repository_release_hashes",
    "package_lock_hash",
)

# Categories are matched against real paths supplied in the key-file manifest;
# no file is assumed to exist merely because a category exists.
KEY_FILE_CATEGORIES: dict[str, re.Pattern[str]] = {
    "kernel": re.compile(r"(^|/)(vmlinuz|kernel|bzimage)[^/]*$", re.IGNORECASE),
    "initramfs": re.compile(r"(^|/)(initrd|initramfs)[^/]*$", re.IGNORECASE),
    "grub": re.compile(r"(^|/)grub(\.cfg|/|$)|grubenv", re.IGNORECASE),
    "efi": re.compile(r"\.efi$|(/|^)efi(/|\.img)|EFI/", re.IGNORECASE),
    "live_boot": re.compile(r"(^|/)live(/|-)|squashfs|\.squashfs$", re.IGNORECASE),
    "core_config": re.compile(r"(^|/)etc/|(^|/)config(uration)?(/|\.)|/fstab$", re.IGNORECASE),
    "ime_config": re.compile(r"fcitx|ibus|input[-_]?method|zh_CN", re.IGNORECASE),
}

KEY_VALIDATION_CHECKS = frozenset(
    {
        "key_files_a_valid",
        "key_files_b_valid",
        "key_files_categories",
    }
)
# Runner/host differences are reported by compare_evidence but the aggregate
# independence status (SAME_HOST / INDEPENDENCE_*) is the blocking decision.
EXECUTION_DIFFERENCE_INFO = frozenset({"independent_runners", "independent_hosts"})

FUNCTIONAL_CHECKS = frozenset(
    {
        "package_set_and_versions",
        "iso_boot_structure",
        "key_files_sets_equal",
        "key_files_hashes_equal",
        "key_files_match",
    }
    | KEY_VALIDATION_CHECKS
)


def load_json(path: Path) -> dict[str, Any]:
    try:
        document = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read JSON {path}: {exc}") from exc
    if not isinstance(document, dict):
        raise ValueError(f"JSON document is not an object: {path}")
    return document


def sha256_file(path: Path) -> str:
    return bee.sha256_file(path)


def _is_clean(value: object) -> bool:
    return value is False or (isinstance(value, str) and value.lower() == "clean")


def validate_manifest(
    document: dict[str, Any], path: Path | None, expected_count: object
) -> tuple[list[Record], set[tuple[str, str, str]], str]:
    """Reject malformed package manifests instead of silently skipping entries."""
    records: list[Record] = []

    def add(name: str, status: str, detail: str) -> None:
        records.append(Record(name, status, detail))

    actual_hash = sha256_file(path) if path is not None and path.is_file() else ""
    add(
        "manifest_actual_file",
        PASS if actual_hash else FAIL,
        f"manifest file={path} hash={actual_hash or 'missing'}",
    )
    declared = str(document.get("manifest_sha256", ""))
    if declared:
        add(
            "manifest_declared_hash",
            PASS if SHA256_RE.fullmatch(declared) else FAIL,
            f"declared manifest_sha256={declared!r}",
        )
        add(
            "manifest_hash_matches_file",
            PASS if actual_hash and actual_hash == declared else FAIL,
            f"actual={actual_hash} declared={declared}",
        )
    else:
        add(
            "manifest_declared_hash",
            NOT_APPLICABLE,
            "hash is declared in build-info and checked against the actual manifest file",
        )

    packages = document.get("packages")
    add(
        "manifest_packages_array",
        PASS if isinstance(packages, list) and bool(packages) else FAIL,
        f"packages={type(packages).__name__}"
        if not isinstance(packages, list)
        else f"packages=list:{len(packages)}",
    )
    if not isinstance(packages, list):
        return records, set(), actual_hash

    entries: set[tuple[str, str, str]] = set()
    conflicts: list[str] = []
    invalid: list[str] = []
    for index, item in enumerate(packages):
        if not isinstance(item, dict):
            invalid.append(f"#{index}:not-an-object")
            continue
        name = str(item.get("package", item.get("name", ""))).strip()
        version = str(item.get("version", "")).strip()
        arch = str(item.get("architecture", "")).strip()
        if not name or not version or not arch:
            invalid.append(f"#{index}:{name or '?'}/{version or '?'}/{arch or '?'}")
            continue
        key = (name, version, arch)
        if key in entries:
            conflicts.append(f"{name}:duplicate")
        entries.add(key)
    add(
        "manifest_entries_valid",
        PASS if not invalid else FAIL,
        f"invalid={len(invalid)} sample={invalid[:5]}",
    )
    add(
        "manifest_no_conflicts",
        PASS if not conflicts else FAIL,
        f"conflicts={len(conflicts)} sample={conflicts[:5]}",
    )
    internal_count = document.get("package_count")
    add(
        "manifest_count_matches",
        PASS
        if expected_count == len(packages)
        and (internal_count is None or internal_count == len(packages))
        else FAIL,
        f"info={expected_count} internal={internal_count} actual={len(packages)}",
    )
    return records, entries, actual_hash


def package_set(document: dict[str, Any]) -> set[tuple[str, str, str]]:
    """Strict package tuple set; raises on malformed data."""
    packages = document.get("packages")
    if not isinstance(packages, list):
        raise ValueError("package manifest has no packages list")
    result: set[tuple[str, str, str]] = set()
    for index, item in enumerate(packages):
        if not isinstance(item, dict):
            raise ValueError(f"package entry #{index} is not an object")
        name = str(item.get("package", item.get("name", ""))).strip()
        version = str(item.get("version", "")).strip()
        arch = str(item.get("architecture", "")).strip()
        if not name or not version or not arch:
            raise ValueError(f"package entry #{index} has an empty name/version/architecture")
        key = (name, version, arch)
        if key in result:
            raise ValueError(f"duplicate package entry #{index}: {key}")
        result.add(key)
    return result


def validate_environment(environment: object) -> list[Record]:
    """Fail-closed environment schema; optional components stay NOT_APPLICABLE."""
    records: list[Record] = []

    def add(name: str, status: str, detail: str) -> None:
        records.append(Record(name, status, detail))

    if not isinstance(environment, dict):
        add("environment_schema", FAIL, f"build_environment is {type(environment).__name__}")
        return records
    missing = [
        key
        for key in ENVIRONMENT_REQUIRED
        if key not in environment or environment[key] in (None, "", {})
    ]
    add(
        "environment_schema",
        PASS if not missing else FAIL,
        f"missing={','.join(missing)}" if missing else "all required fields present",
    )
    add(
        "environment_epoch",
        PASS
        if isinstance(environment.get("source_date_epoch"), int)
        and environment["source_date_epoch"] >= 0
        else FAIL,
        f"epoch={environment.get('source_date_epoch')!r}",
    )
    add(
        "environment_apt_sources",
        PASS if bool(SHA256_RE.fullmatch(str(environment.get("apt_sources_hash", "")))) else FAIL,
        f"apt_sources_hash={environment.get('apt_sources_hash')!r}",
    )
    add(
        "environment_tools",
        PASS
        if isinstance(environment.get("build_tool_versions"), dict)
        and bool(environment["build_tool_versions"])
        else FAIL,
        f"build_tool_versions={environment.get('build_tool_versions')!r}",
    )
    for key in ENVIRONMENT_OPTIONAL:
        if key not in environment:
            add(
                f"environment_{key}",
                NOT_APPLICABLE,
                "component not used by this build; reason: absent from build environment schema",
            )
    releases = environment.get("repository_release_hashes")
    if isinstance(releases, list):
        add(
            "environment_release_hashes",
            PASS if all(SHA256_RE.fullmatch(str(item)) for item in releases) else FAIL,
            f"{len(releases)} repository release hashes",
        )
    return records


def compare_environments(env_a: object, env_b: object) -> list[Record]:
    if not isinstance(env_a, dict) or not isinstance(env_b, dict):
        return [Record("build_environment_fields_match", FAIL, "both environments must be objects")]
    differences = [
        key
        for key in ENVIRONMENT_REQUIRED
        if key not in ENVIRONMENT_VOLATILE and env_a.get(key) != env_b.get(key)
    ]
    return [
        Record(
            "build_environment_fields_match",
            PASS if not differences else FAIL,
            "identical required environment fields"
            if not differences
            else "different: " + ",".join(differences),
        )
    ]


def validate_key_file_manifest(document: object) -> tuple[str, list[str]]:
    """Validate a path -> SHA256 mapping; never invent missing files."""
    if not isinstance(document, dict) or not document:
        return NOT_VERIFIED, ["key-file manifest must be a non-empty JSON object"]
    problems: list[str] = []
    canonical: set[str] = set()
    categories = {name: False for name in KEY_FILE_CATEGORIES}
    for path, value in document.items():
        if not isinstance(path, str) or not path.strip():
            problems.append("empty path")
            continue
        normalized = path.strip().replace("\\", "/")
        if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
            problems.append(f"absolute path: {path}")
        parts = normalized.split("/")
        if any(part in ("", ".", "..") for part in parts):
            problems.append(f"unsafe path component: {path}")
        if normalized in canonical:
            problems.append(f"duplicate path: {path}")
        canonical.add(normalized)
        if not isinstance(value, str) or not SHA256_RE.fullmatch(value):
            problems.append(f"invalid SHA256 for {path}: {value!r}")
        for name, pattern in KEY_FILE_CATEGORIES.items():
            if pattern.search(normalized):
                categories[name] = True
    missing = [name for name, present in categories.items() if not present]
    problems.extend(f"missing key category: {name}" for name in missing)
    return (FAIL if problems else PASS), problems


def compare_key_file_manifests(
    key_files_a: dict[str, str] | None, key_files_b: dict[str, str] | None
) -> list[Record]:
    records: list[Record] = []
    if key_files_a is None:
        records.append(Record("key_files_a_valid", NOT_VERIFIED, "manifest A not supplied"))
    else:
        status, problems = validate_key_file_manifest(key_files_a)
        records.append(
            Record("key_files_a_valid", status, "; ".join(problems) or "manifest A valid")
        )
    if key_files_b is None:
        records.append(Record("key_files_b_valid", NOT_VERIFIED, "manifest B not supplied"))
    else:
        status, problems = validate_key_file_manifest(key_files_b)
        records.append(
            Record("key_files_b_valid", status, "; ".join(problems) or "manifest B valid")
        )
    if key_files_a is None or key_files_b is None:
        records.append(Record("key_files_categories", NOT_VERIFIED, "both manifests required"))
        records.append(Record("key_files_sets_equal", NOT_VERIFIED, "both manifests required"))
        records.append(Record("key_files_hashes_equal", NOT_VERIFIED, "both manifests required"))
        records.append(Record("key_files_match", NOT_VERIFIED, "key-file evidence incomplete"))
        return records
    a_valid = validate_key_file_manifest(key_files_a)[0] == PASS
    b_valid = validate_key_file_manifest(key_files_b)[0] == PASS
    records.append(
        Record(
            "key_files_categories",
            PASS if a_valid and b_valid else NOT_VERIFIED,
            "all required categories present"
            if a_valid and b_valid
            else "category validation incomplete",
        )
    )
    same_keys = set(key_files_a) == set(key_files_b)
    records.append(
        Record(
            "key_files_sets_equal",
            PASS if same_keys else FAIL,
            f"A={sorted(key_files_a)} B={sorted(key_files_b)}",
        )
    )
    same_hashes = same_keys and key_files_a == key_files_b
    records.append(
        Record(
            "key_files_hashes_equal",
            PASS if same_hashes else FAIL,
            "all key-file SHA256 values equal" if same_hashes else "key-file contents differ",
        )
    )
    records.append(
        Record(
            "key_files_match",
            PASS
            if a_valid and b_valid and same_hashes
            else (NOT_VERIFIED if not (a_valid and b_valid) else FAIL),
            "aggregate key-file comparison",
        )
    )
    return records


def _validate_build(
    label: str,
    iso: Path,
    info: dict[str, Any],
    manifest: dict[str, Any],
    manifest_path: Path | None,
) -> tuple[list[Record], dict[str, Any]]:
    """Fail-closed validation of one build's evidence before comparison."""
    records: list[Record] = []

    def add(name: str, status: str, detail: str) -> None:
        records.append(Record(f"{label}_{name}", status, detail))

    missing = [key for key in REQUIRED_INFO_FIELDS if key not in info or info[key] in (None, "")]
    add(
        "evidence_fields",
        PASS if not missing else FAIL,
        f"{label} fields {len(REQUIRED_INFO_FIELDS) - len(missing)}/{len(REQUIRED_INFO_FIELDS)}"
        + (f" missing={','.join(missing)}" if missing else ""),
    )
    commit = str(info.get("commit_sha", ""))
    add("full_commit", PASS if FULL_SHA_RE.fullmatch(commit) else FAIL, f"commit={commit}")
    add(
        "source_commit_agrees",
        PASS if str(info.get("source_commit", "")) == commit else FAIL,
        f"source_commit={info.get('source_commit')!r} commit_sha={commit!r}",
    )
    add(
        "source_clean",
        PASS if _is_clean(info.get("source_dirty")) else FAIL,
        f"source_dirty={info.get('source_dirty')!r}",
    )
    add(
        "identity_sha256",
        PASS if SHA256_RE.fullmatch(str(info.get("identity_sha256", ""))) else FAIL,
        f"identity_sha256={info.get('identity_sha256')!r}",
    )
    add(
        "build_type_trusted",
        PASS if info.get("build_type") == "trusted" else FAIL,
        f"build_type={info.get('build_type')!r}",
    )
    epoch = info.get("source_date_epoch")
    add(
        "source_date_epoch",
        PASS if isinstance(epoch, int) and not isinstance(epoch, bool) and epoch >= 0 else FAIL,
        f"SOURCE_DATE_EPOCH={epoch!r}",
    )
    config_hash = str(info.get("build_config_hash", ""))
    add(
        "build_config_hash",
        PASS if SHA256_RE.fullmatch(config_hash) else FAIL,
        f"build_config_hash={config_hash}",
    )

    iso_exists = iso.is_file()
    add("iso_exists", PASS if iso_exists else FAIL, f"iso={iso}")
    iso_hash = sha256_file(iso) if iso_exists else ""
    declared_iso = str(info.get("iso_sha256", ""))
    add(
        "iso_sha256",
        PASS
        if iso_exists and SHA256_RE.fullmatch(declared_iso) and iso_hash == declared_iso
        else FAIL,
        f"actual={iso_hash} declared={declared_iso}",
    )

    manifest_records, packages, manifest_hash = validate_manifest(
        manifest, manifest_path, info.get("manifest_package_count")
    )
    records.extend(
        Record(f"{label}_{rec.name}", rec.status, rec.detail) for rec in manifest_records
    )
    add(
        "manifest_info_hash",
        PASS if manifest_hash and manifest_hash == str(info.get("manifest_sha256", "")) else FAIL,
        f"actual={manifest_hash} build_info={info.get('manifest_sha256')!r}",
    )

    environment = info.get("build_environment")
    records.extend(
        Record(f"{label}_{rec.name}", rec.status, rec.detail)
        for rec in validate_environment(environment)
    )
    normalized = {
        "version": str(info.get("version", "")),
        "commit_sha": commit,
        "architecture": str(info.get("architecture", "")),
        "debian_base": str(info.get("debian_base", "")),
        "iso_filename": str(info.get("iso_filename", "")),
        "live_build_version": str(info.get("live_build_version", "")),
        "source_tree_hash": str(info.get("source_tree_hash", "")),
        "build_config_hash": config_hash,
        "source_date_epoch": epoch,
        "source_dirty": info.get("source_dirty"),
        "build_environment": {
            key: value for key, value in environment.items() if key not in ENVIRONMENT_VOLATILE
        }
        if isinstance(environment, dict)
        else {},
    }
    return records, normalized


def compare_builds(
    iso_a: Path,
    iso_b: Path,
    info_a: dict[str, Any],
    info_b: dict[str, Any],
    manifest_a: dict[str, Any],
    manifest_b: dict[str, Any],
    *,
    manifest_path_a: Path | None = None,
    manifest_path_b: Path | None = None,
    key_files_a: dict[str, str] | None = None,
    key_files_b: dict[str, str] | None = None,
    execution_a: dict[str, Any] | None = None,
    execution_b: dict[str, Any] | None = None,
    log_a: Path | None = None,
    log_b: Path | None = None,
    attestation_key: bytes | None = None,
) -> tuple[str, list[Record]]:
    """Compute a strict reproducibility verdict from two real builds."""
    records: list[Record] = []
    distinct_paths = Path(iso_a) != Path(iso_b) and iso_a.is_file() and iso_b.is_file()
    same_file = False
    if distinct_paths:
        try:
            stat_a, stat_b = iso_a.stat(), iso_b.stat()
            same_file = (stat_a.st_dev, stat_a.st_ino) == (stat_b.st_dev, stat_b.st_ino)
        except OSError:
            same_file = True
    records.append(
        Record(
            "two_independent_builds",
            PASS if distinct_paths and not same_file else FAIL,
            f"A={iso_a} B={iso_b} same_inode={same_file}",
        )
    )
    for name, left, right in (
        ("two_independent_logs", log_a, log_b),
        ("two_independent_manifests", manifest_path_a, manifest_path_b),
    ):
        if left is not None and right is not None:
            reused = Path(left).resolve() == Path(right).resolve()
            records.append(
                Record(name, FAIL if reused else PASS, f"A={left} B={right} same_path={reused}")
            )

    if execution_a is not None and execution_b is not None:
        # Both executions must match the shared source commit.  Build IDs are
        # intentionally different for two builds, so they are checked by the
        # separate_build_ids record instead of an expected-build-id filter.
        expected_commit = str(info_a.get("commit_sha", "")) or None
        independence, exec_records = bee.compare_evidence(
            execution_a,
            execution_b,
            log_a=log_a,
            log_b=log_b,
            iso_a=iso_a,
            iso_b=iso_b,
            manifest_a=manifest_path_a,
            manifest_b=manifest_path_b,
            expected_commit=expected_commit,
            attestation_key=attestation_key,
        )
        records.extend(exec_records)
        status = (
            PASS
            if independence in (bee.INDEPENDENCE_VERIFIED, bee.SAME_HOST)
            else (FAIL if independence == bee.INDEPENDENCE_FAILED else NOT_VERIFIED)
        )
        records.append(Record("independent_execution", status, f"independence={independence}"))
    else:
        records.append(
            Record("independent_execution", NOT_VERIFIED, "no build execution evidence supplied")
        )

    records_a, normalized_a = _validate_build("a", Path(iso_a), info_a, manifest_a, manifest_path_a)
    records_b, normalized_b = _validate_build("b", Path(iso_b), info_b, manifest_b, manifest_path_b)
    records.extend(records_a)
    records.extend(records_b)

    build_ids_distinct = bool(info_a.get("build_id")) and info_a.get("build_id") != info_b.get(
        "build_id"
    )
    records.append(
        Record(
            "separate_build_ids",
            PASS if build_ids_distinct else FAIL,
            f"A={info_a.get('build_id')!r} B={info_b.get('build_id')!r}",
        )
    )
    records.extend(
        compare_environments(normalized_a["build_environment"], normalized_b["build_environment"])
    )
    inputs_match = {
        key: value for key, value in normalized_a.items() if key != "build_environment"
    } == {key: value for key, value in normalized_b.items() if key != "build_environment"}
    records.append(
        Record(
            "build_inputs_match",
            PASS if inputs_match else FAIL,
            "identical source, config and epoch required"
            if inputs_match
            else f"A={json.dumps(normalized_a, sort_keys=True, default=str)} "
            f"B={json.dumps(normalized_b, sort_keys=True, default=str)}",
        )
    )

    try:
        packages_a, packages_b = package_set(manifest_a), package_set(manifest_b)
        packages_match = packages_a == packages_b
        packages_status = PASS if packages_match else FAIL
    except ValueError:
        packages_match, packages_status = False, FAIL
    records.append(
        Record(
            "package_set_and_versions",
            packages_status,
            f"A={len(packages_a) if 'packages_a' in locals() else 'invalid'} "
            f"B={len(packages_b) if 'packages_b' in locals() else 'invalid'}",
        )
    )

    boot_a, boot_b = info_a.get("boot_structure"), info_b.get("boot_structure")
    if isinstance(boot_a, dict) and isinstance(boot_b, dict):
        boot_match = json.dumps(boot_a, sort_keys=True) == json.dumps(boot_b, sort_keys=True)
        boot_status = PASS if boot_match else FAIL
    else:
        boot_match, boot_status = False, NOT_VERIFIED
    records.append(
        Record(
            "iso_boot_structure",
            boot_status,
            "boot structures present and equal"
            if boot_match
            else "missing or different boot structure",
        )
    )

    records.extend(compare_key_file_manifests(key_files_a, key_files_b))

    blocking = [
        rec
        for rec in records
        if rec.name not in FUNCTIONAL_CHECKS
        and rec.name not in EXECUTION_DIFFERENCE_INFO
        and rec.name != "byte_identity"
        and not rec.name.endswith("execution_signature")
    ]
    if any(rec.status == FAIL for rec in blocking) or any(
        rec.status == NOT_VERIFIED for rec in blocking
    ):
        return NOT_VERIFIED, records
    key_validation = [rec for rec in records if rec.name in KEY_VALIDATION_CHECKS]
    if any(rec.status != PASS for rec in key_validation):
        return NOT_VERIFIED, records
    functional = [rec for rec in records if rec.name in FUNCTIONAL_CHECKS]
    if any(rec.status == FAIL for rec in functional):
        return NOT_REPRODUCIBLE, records
    if any(rec.status == NOT_VERIFIED for rec in functional):
        return NOT_VERIFIED, records

    hash_a, hash_b = str(info_a.get("iso_sha256", "")), str(info_b.get("iso_sha256", ""))
    byte_identical = hash_a == hash_b
    records.append(
        Record("byte_identity", PASS if byte_identical else NOT_VERIFIED, f"A={hash_a} B={hash_b}")
    )
    return (BYTE_REPRODUCIBLE if byte_identical else FUNCTIONALLY_REPRODUCIBLE), records


def build_report(verdict: str, records: list[Record]) -> dict[str, Any]:
    return {
        "schema_version": 2,
        "generated_at_utc": bee.utc_now(),
        "verdict": verdict,
        "status_model": {
            "byte": BYTE_REPRODUCIBLE,
            "functional": FUNCTIONALLY_REPRODUCIBLE,
            "different": NOT_REPRODUCIBLE,
            "unverified": NOT_VERIFIED,
        },
        "checks": [
            {
                "check_id": f"repro.{rec.name}",
                "check_name": rec.name,
                "name": rec.name,
                "status": rec.status,
                "detail": rec.detail,
            }
            for rec in records
        ],
        "failed_checks": [rec.name for rec in records if rec.status == FAIL],
        "unverified_checks": [rec.name for rec in records if rec.status == NOT_VERIFIED],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iso-a", type=Path, required=True)
    parser.add_argument("--iso-b", type=Path, required=True)
    parser.add_argument("--build-info-a", type=Path, required=True)
    parser.add_argument("--build-info-b", type=Path, required=True)
    parser.add_argument("--manifest-a", type=Path, required=True)
    parser.add_argument("--manifest-b", type=Path, required=True)
    parser.add_argument("--key-files-a", type=Path, default=None)
    parser.add_argument("--key-files-b", type=Path, default=None)
    parser.add_argument("--execution-a", type=Path, default=None)
    parser.add_argument("--execution-b", type=Path, default=None)
    parser.add_argument("--log-a", type=Path, default=None)
    parser.add_argument("--log-b", type=Path, default=None)
    parser.add_argument("--attestation-key", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    try:
        key_a = load_json(args.key_files_a) if args.key_files_a else None
        key_b = load_json(args.key_files_b) if args.key_files_b else None
        exec_a = bee.load_evidence(args.execution_a) if args.execution_a else None
        exec_b = bee.load_evidence(args.execution_b) if args.execution_b else None
        verdict, records = compare_builds(
            args.iso_a,
            args.iso_b,
            load_json(args.build_info_a),
            load_json(args.build_info_b),
            load_json(args.manifest_a),
            load_json(args.manifest_b),
            manifest_path_a=args.manifest_a,
            manifest_path_b=args.manifest_b,
            key_files_a=key_a,
            key_files_b=key_b,
            execution_a=exec_a,
            execution_b=exec_b,
            log_a=args.log_a,
            log_b=args.log_b,
            attestation_key=bee.load_attestation_key(args.attestation_key),
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    report = build_report(verdict, records)
    output = args.output or Path("build/release/reproducibility.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{output}: {verdict}")
    return 0 if verdict in (BYTE_REPRODUCIBLE, FUNCTIONALLY_REPRODUCIBLE) else 1


if __name__ == "__main__":
    raise SystemExit(main())
