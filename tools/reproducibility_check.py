#!/usr/bin/env python3
"""Compare two real LX OS builds for reproducibility.

LXOS-006 P1-5: a verdict is only allowed when both builds carry complete,
validated identity metadata.  Missing fields, unmatched source state, changed
build config, changed environment or an unmatched manifest hash produce
NOT_VERIFIED rather than a false PASS.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

from boot_status import FAIL, NOT_VERIFIED, PASS, Record, build_document, exit_code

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
    "source_date_epoch",
    "source_dirty",
    "iso_sha256",
    "manifest_sha256",
    "manifest_package_count",
)


def load_json(path: Path) -> dict[str, object]:
    if not path.is_file():
        raise ValueError(f"missing required document: {path}")
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError(f"document is not a JSON object: {path}")
    return document


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def package_set(document: dict[str, object]) -> set[tuple[str, str, str]]:
    packages = document.get("packages", [])
    if not isinstance(packages, list):
        raise ValueError("package manifest has no packages list")
    result: set[tuple[str, str, str]] = set()
    for item in packages:
        if not isinstance(item, dict):
            continue
        result.add(
            (
                str(item.get("package", "")),
                str(item.get("version", "")),
                str(item.get("architecture", "")),
            )
        )
    return result


def _is_clean(value: object) -> bool:
    return value is False or (isinstance(value, str) and value.lower() == "clean")


def _manifest_hash(document: dict[str, object], path: Path | None) -> str:
    if path is not None and path.is_file():
        return sha256_file(path)
    declared = str(document.get("manifest_sha256", ""))
    return declared if SHA256_RE.fullmatch(declared) else ""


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
        f"{label} build info fields present: "
        f"{len(REQUIRED_INFO_FIELDS) - len(missing)}/{len(REQUIRED_INFO_FIELDS)}"
        + (f" missing={','.join(missing)}" if missing else ""),
    )

    commit = str(info.get("commit_sha", ""))
    add(
        "full_commit",
        PASS if FULL_SHA_RE.fullmatch(commit) else FAIL,
        f"{label} commit={commit}",
    )
    add(
        "source_commit_agrees",
        PASS if str(info.get("source_commit", "")) == commit else FAIL,
        f"{label} source_commit={info.get('source_commit', '')!r} commit_sha={commit!r}",
    )
    add(
        "source_clean",
        PASS if _is_clean(info.get("source_dirty")) else FAIL,
        f"{label} source_dirty={info.get('source_dirty')!r}",
    )

    epoch = info.get("source_date_epoch")
    add(
        "source_date_epoch",
        PASS if isinstance(epoch, int) and not isinstance(epoch, bool) and epoch >= 0 else FAIL,
        f"{label} SOURCE_DATE_EPOCH={epoch!r}",
    )
    config_hash = str(info.get("build_config_hash", ""))
    add(
        "build_config_hash",
        PASS if SHA256_RE.fullmatch(config_hash) else FAIL,
        f"{label} build_config_hash={config_hash}",
    )

    iso_exists = iso.is_file()
    add("iso_exists", PASS if iso_exists else FAIL, f"{label} iso={iso}")
    iso_hash = sha256_file(iso) if iso_exists else ""
    declared_iso = str(info.get("iso_sha256", ""))
    add(
        "iso_sha256",
        PASS
        if iso_exists and SHA256_RE.fullmatch(declared_iso) and iso_hash == declared_iso
        else FAIL,
        f"{label} actual={iso_hash} declared={declared_iso}",
    )

    manifest_hash = _manifest_hash(manifest, manifest_path)
    declared_manifest = str(info.get("manifest_sha256", ""))
    add(
        "manifest_sha256",
        PASS if manifest_hash and manifest_hash == declared_manifest else FAIL,
        f"{label} actual={manifest_hash} declared={declared_manifest}",
    )
    packages = manifest.get("packages")
    count_ok = isinstance(packages, list) and info.get("manifest_package_count") == len(packages)
    add(
        "manifest_package_count",
        PASS if count_ok else FAIL,
        f"{label} declared={info.get('manifest_package_count')} actual="
        f"{len(packages) if isinstance(packages, list) else 'not-a-list'}",
    )

    environment = info.get("build_environment")
    add(
        "build_environment",
        PASS if isinstance(environment, dict) and bool(environment) else FAIL,
        f"{label} build_environment={environment!r}",
    )

    normalized: dict[str, Any] = {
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
        "build_environment": environment if isinstance(environment, dict) else {},
    }
    return records, normalized


def compare_builds(
    iso_a: Path,
    iso_b: Path,
    info_a: dict[str, object],
    info_b: dict[str, object],
    manifest_a: dict[str, object],
    manifest_b: dict[str, object],
    *,
    manifest_path_a: Path | None = None,
    manifest_path_b: Path | None = None,
    key_files_a: dict[str, str] | None = None,
    key_files_b: dict[str, str] | None = None,
) -> tuple[str, list[Record]]:
    """Compute a reproducibility verdict from two validated real builds."""
    records: list[Record] = []
    distinct = Path(iso_a) != Path(iso_b) and iso_a.is_file() and iso_b.is_file()
    records.append(
        Record("two_independent_builds", PASS if distinct else FAIL, f"A={iso_a} B={iso_b}")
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

    inputs_match = normalized_a == normalized_b
    records.append(
        Record(
            "build_inputs_match",
            PASS if inputs_match else FAIL,
            "identical source, config, environment and timestamps required"
            if inputs_match
            else f"A={json.dumps(normalized_a, sort_keys=True, default=str)} "
            f"B={json.dumps(normalized_b, sort_keys=True, default=str)}",
        )
    )

    packages_a, packages_b = package_set(manifest_a), package_set(manifest_b)
    packages_match = packages_a == packages_b
    records.append(
        Record(
            "package_set_and_versions",
            PASS if packages_match else FAIL,
            f"A={len(packages_a)} B={len(packages_b)}",
        )
    )

    boot_a = info_a.get("boot_structure")
    boot_b = info_b.get("boot_structure")
    boot_match = (
        bool(boot_a)
        and bool(boot_b)
        and json.dumps(boot_a, sort_keys=True) == json.dumps(boot_b, sort_keys=True)
    )
    records.append(
        Record(
            "iso_boot_structure",
            PASS if boot_match else NOT_VERIFIED,
            "boot structures present and equal" if boot_match else "not comparable",
        )
    )

    if key_files_a is not None and key_files_b is not None:
        keys_match = key_files_a == key_files_b
        records.append(
            Record(
                "key_files_match",
                PASS if keys_match else FAIL,
                "A="
                + json.dumps(key_files_a, sort_keys=True)
                + " B="
                + json.dumps(key_files_b, sort_keys=True),
            )
        )
    else:
        records.append(
            Record("key_files_match", NOT_VERIFIED, "no key-file hash documents supplied")
        )

    comparison_checks = {"package_set_and_versions", "iso_boot_structure", "key_files_match"}
    mandatory = [
        record
        for record in records
        if record.name not in comparison_checks and record.name != "byte_identity"
    ]
    inputs_valid = all(record.status == PASS for record in mandatory)
    if not inputs_valid:
        return NOT_VERIFIED, records

    hash_a = str(info_a.get("iso_sha256", ""))
    hash_b = str(info_b.get("iso_sha256", ""))
    byte_identical = hash_a == hash_b
    records.append(
        Record("byte_identity", PASS if byte_identical else NOT_VERIFIED, f"A={hash_a} B={hash_b}")
    )
    if byte_identical:
        return BYTE_REPRODUCIBLE, records
    if packages_match and boot_match:
        return FUNCTIONALLY_REPRODUCIBLE, records
    return NOT_REPRODUCIBLE, records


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
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)

    try:
        info_a = load_json(args.build_info_a)
        info_b = load_json(args.build_info_b)
        manifest_a = load_json(args.manifest_a)
        manifest_b = load_json(args.manifest_b)
        keys_a = (
            {str(key): str(value) for key, value in load_json(args.key_files_a).items()}
            if args.key_files_a
            else None
        )
        keys_b = (
            {str(key): str(value) for key, value in load_json(args.key_files_b).items()}
            if args.key_files_b
            else None
        )
        verdict, records = compare_builds(
            args.iso_a,
            args.iso_b,
            info_a,
            info_b,
            manifest_a,
            manifest_b,
            manifest_path_a=args.manifest_a,
            manifest_path_b=args.manifest_b,
            key_files_a=keys_a,
            key_files_b=keys_b,
        )
        required = tuple(
            record.name
            for record in records
            if record.name != "key_files_match" and record.name != "byte_identity"
        )
        document = build_document(records, required=required)
        document["verdict"] = verdict
        document["evidence_method"] = (
            "validated identity, recomputed artifact hashes, environment and package sets "
            "of two independent builds"
        )
        document["iso_a"] = str(args.iso_a)
        document["iso_b"] = str(args.iso_b)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n",
            encoding="utf-8",
        )
        print(f"Reproducibility: {verdict}")
        print(f"Report: {args.output}")
        if verdict == NOT_VERIFIED:
            return exit_code(NOT_VERIFIED)
        if verdict == NOT_REPRODUCIBLE:
            return exit_code(FAIL)
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 4


if __name__ == "__main__":
    raise SystemExit(main())
