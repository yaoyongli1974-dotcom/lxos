#!/usr/bin/env python3
"""Bind the ISO, build info and verification reports to one git commit.

An ISO hash alone does not prove which commit produced it, and a report that
says PASS does not prove it describes the ISO on disk. This tool recomputes the
ISO hash, verifies the sidecar, and cross-checks every required report before
writing one auditable binding document.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path

from boot_status import PASS, Record, build_document, exit_code
from lxos_meta import MetadataError, git_commit, read_version, repo_root


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_json(path: Path) -> dict[str, object]:
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError(f"not a JSON object: {path}")
    return document


def read_sidecar_hash(path: Path) -> str:
    fields = path.read_text(encoding="utf-8").split()
    if not fields:
        raise ValueError(f"empty SHA256 sidecar: {path}")
    return fields[0].lower()


def check_binding(
    root: Path,
    iso: Path,
    build_info: Path,
    validation: Path,
    qemu: Path,
    runtime: Path,
    manifest: Path,
    expected_commit: str,
) -> list[Record]:
    """Cross-check all artifacts and return one auditable record per claim."""
    records: list[Record] = []
    version = read_version(root)

    def add(name: str, ok: bool, detail: str) -> None:
        records.append(Record(name, PASS if ok else "FAIL", detail))

    iso_ok = iso.is_file() and iso.stat().st_size > 0
    add("iso_exists", iso_ok, f"{iso} ({iso.stat().st_size if iso_ok else 0} bytes)")
    actual = sha256_file(iso) if iso_ok else ""
    sidecar = iso.with_name(iso.name + ".sha256")
    sidecar_ok = sidecar.is_file() and read_sidecar_hash(sidecar) == actual
    add("iso_sha256_sidecar", sidecar_ok, f"computed={actual} sidecar={sidecar}")

    try:
        info = load_json(build_info)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        info = {}
        add("build_info_readable", False, f"cannot read {build_info}: {exc}")
    else:
        add("build_info_readable", True, str(build_info))
    info_ok = (
        info.get("version") == version
        and info.get("git_commit") == expected_commit
        and info.get("iso_filename") == iso.name
    )
    add(
        "build_info_commit",
        info_ok,
        f"version={info.get('version')} commit={info.get('git_commit')} "
        f"iso={info.get('iso_filename')} expected={expected_commit}",
    )

    try:
        validation_doc = load_json(validation)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        validation_doc = {}
        add("validation_report_readable", False, f"cannot read {validation}: {exc}")
    else:
        add("validation_report_readable", True, str(validation))
    validation_ok = (
        validation_doc.get("overall") == PASS
        and validation_doc.get("sha256") == actual
        and validation_doc.get("iso_size_bytes") == (iso.stat().st_size if iso_ok else -1)
    )
    add(
        "validation_matches_iso",
        validation_ok,
        f"overall={validation_doc.get('overall')} sha256={validation_doc.get('sha256')} "
        f"size={validation_doc.get('iso_size_bytes')}",
    )

    try:
        qemu_doc = load_json(qemu)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        qemu_doc = {}
        add("qemu_report_readable", False, f"cannot read {qemu}: {exc}")
    else:
        add("qemu_report_readable", True, str(qemu))
    add("qemu_report_pass", qemu_doc.get("overall") == PASS, f"overall={qemu_doc.get('overall')}")

    try:
        runtime_doc = load_json(runtime)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        runtime_doc = {}
        add("runtime_report_readable", False, f"cannot read {runtime}: {exc}")
    else:
        add("runtime_report_readable", True, str(runtime))
    runtime_ok = (
        runtime_doc.get("overall") == PASS
        and runtime_doc.get("version") == version
        and runtime_doc.get("iso_sha256") == actual
    )
    add(
        "runtime_report_matches_iso",
        runtime_ok,
        f"overall={runtime_doc.get('overall')} version={runtime_doc.get('version')} "
        f"sha256={runtime_doc.get('iso_sha256')}",
    )

    try:
        manifest_doc = load_json(manifest)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        manifest_doc = {}
        add("manifest_readable", False, f"cannot read {manifest}: {exc}")
    else:
        add("manifest_readable", True, str(manifest))
    manifest_ok = (
        manifest_doc.get("version") == version
        and isinstance(manifest_doc.get("package_count"), int)
        and int(str(manifest_doc.get("package_count", 0))) > 0
    )
    add(
        "manifest_version",
        manifest_ok,
        f"version={manifest_doc.get('version')} packages={manifest_doc.get('package_count')}",
    )
    return records


def write_binding(
    records: Iterable[Record],
    output: Path,
    root: Path,
    iso: Path,
    expected_commit: str,
    report_paths: dict[str, Path],
) -> dict[str, object]:
    records_list = list(records)
    document = build_document(records_list, [record.name for record in records_list])
    document.update(
        {
            "product": "LX OS",
            "version": read_version(root),
            "git_commit": expected_commit,
            "iso": str(iso),
            "iso_sha256": sha256_file(iso) if iso.is_file() else "",
            "generated_at_utc": utc_now(),
            "evidence_method": "recomputed ISO SHA256 and cross-checked report fields",
            "report_sha256": {
                name: sha256_file(path) if path.is_file() else ""
                for name, path in sorted(report_paths.items())
            },
        }
    )
    document["exit_code"] = exit_code(str(document["overall"]))
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return document


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="repository root (autodetected by default)")
    parser.add_argument("--iso", type=Path, help="canonical ISO (default: VERSION-derived name)")
    parser.add_argument("--build-info", type=Path)
    parser.add_argument("--validation-report", type=Path)
    parser.add_argument("--qemu-report", type=Path)
    parser.add_argument("--runtime-report", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--expected-commit", help="commit that must own the artifacts")
    parser.add_argument("--output", type=Path, help="binding document output path")
    args = parser.parse_args(argv)

    try:
        root = args.root or repo_root()
        iso = args.iso or root / "build" / "iso" / "lxos-0.2.0-dev-amd64.iso"
        build_dir = args.iso.parent if args.iso else iso.parent
        commit = args.expected_commit or git_commit(root)
        if not commit or commit == "unknown":
            raise MetadataError("expected commit is unknown; pass --expected-commit")
        paths = {
            "build_info": args.build_info or build_dir / "build-info.json",
            "validation": args.validation_report or build_dir / "validation-report.json",
            "qemu": args.qemu_report or build_dir / "canonical-qemu" / "reports" / "qemu-iso.json",
            "runtime": args.runtime_report
            or build_dir / "runtime-evidence" / "runtime-evidence.json",
            "manifest": args.manifest or build_dir / "package-manifest.json",
        }
        records = check_binding(
            root,
            iso,
            paths["build_info"],
            paths["validation"],
            paths["qemu"],
            paths["runtime"],
            paths["manifest"],
            commit,
        )
        output = args.output or build_dir / "artifact-binding.json"
        document = write_binding(records, output, root, iso, commit, paths)
    except (MetadataError, ValueError, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 4
    print(f"Artifact binding: {document['overall']}")
    print(f"Report: {output}")
    return int(str(document["exit_code"]))


if __name__ == "__main__":
    raise SystemExit(main())
