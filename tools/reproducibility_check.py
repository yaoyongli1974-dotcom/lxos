#!/usr/bin/env python3
"""Compare two real LX OS builds for reproducibility.

This tool never builds an ISO.  It compares two already-produced artifacts and
their identity/metadata documents.  A single build can never prove
reproducibility: without two independent builds the verdict is NOT_VERIFIED.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from boot_status import (
    FAIL,
    NOT_VERIFIED,
    PASS,
    Record,
    build_document,
    exit_code,
)

BYTE_REPRODUCIBLE = "BYTE_REPRODUCIBLE"
FUNCTIONALLY_REPRODUCIBLE = "FUNCTIONALLY_REPRODUCIBLE"
NOT_REPRODUCIBLE = "NOT_REPRODUCIBLE"
VERDICTS = (BYTE_REPRODUCIBLE, FUNCTIONALLY_REPRODUCIBLE, NOT_REPRODUCIBLE, NOT_VERIFIED)


def load_json(path: Path) -> dict[str, object]:
    if not path.is_file():
        raise ValueError(f"missing required document: {path}")
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError(f"document is not a JSON object: {path}")
    return document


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


def compare_builds(
    iso_a: Path,
    iso_b: Path,
    info_a: dict[str, object],
    info_b: dict[str, object],
    manifest_a: dict[str, object],
    manifest_b: dict[str, object],
) -> tuple[str, list[Record]]:
    """Compute a reproducibility verdict from two real builds."""
    records: list[Record] = []
    iso_exists = iso_a.is_file() and iso_b.is_file()
    records.append(
        Record(
            "two_independent_builds",
            PASS if iso_exists else FAIL,
            f"A={iso_a} B={iso_b}",
        )
    )
    if not iso_exists:
        return NOT_VERIFIED, records

    import hashlib

    def sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    hash_a, hash_b = sha256(iso_a), sha256(iso_b)
    byte_identical = hash_a == hash_b
    records.append(
        Record(
            "byte_identity",
            PASS if byte_identical else NOT_VERIFIED,
            f"A={hash_a} B={hash_b}",
        )
    )

    fields = (
        "version",
        "commit_sha",
        "architecture",
        "debian_base",
        "iso_filename",
        "live_build_version",
    )
    identity_a = {key: str(info_a.get(key, "")) for key in fields}
    identity_b = {key: str(info_b.get(key, "")) for key in fields}
    identity_match = identity_a == identity_b
    records.append(
        Record(
            "build_parameters",
            PASS if identity_match else FAIL,
            f"A={identity_a} B={identity_b}",
        )
    )

    packages_match = package_set(manifest_a) == package_set(manifest_b)
    records.append(
        Record(
            "package_set_and_versions",
            PASS if packages_match else FAIL,
            f"A={len(package_set(manifest_a))} B={len(package_set(manifest_b))}",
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
            "boot_structure present and equal" if boot_match else "not comparable",
        )
    )

    if byte_identical and identity_match and packages_match:
        return BYTE_REPRODUCIBLE, records
    if identity_match and packages_match and boot_match:
        return FUNCTIONALLY_REPRODUCIBLE, records
    if identity_match and (not packages_match or not byte_identical):
        return NOT_REPRODUCIBLE, records
    return NOT_VERIFIED, records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iso-a", type=Path, required=True)
    parser.add_argument("--iso-b", type=Path, required=True)
    parser.add_argument("--build-info-a", type=Path, required=True)
    parser.add_argument("--build-info-b", type=Path, required=True)
    parser.add_argument("--manifest-a", type=Path, required=True)
    parser.add_argument("--manifest-b", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)

    try:
        info_a = load_json(args.build_info_a)
        info_b = load_json(args.build_info_b)
        manifest_a = load_json(args.manifest_a)
        manifest_b = load_json(args.manifest_b)
        verdict, records = compare_builds(
            args.iso_a, args.iso_b, info_a, info_b, manifest_a, manifest_b
        )
        document = build_document(
            records,
            required=("two_independent_builds", "build_parameters", "package_set_and_versions"),
        )
        document["verdict"] = verdict
        document["evidence_method"] = "byte hashes and metadata of two real builds"
        document["iso_a"] = str(args.iso_a)
        document["iso_b"] = str(args.iso_b)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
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
