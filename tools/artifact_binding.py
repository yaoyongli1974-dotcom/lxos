#!/usr/bin/env python3
"""Strong, fail-closed artifact binding for LX OS ISO builds.

LXOS-006 P0-2: the previous binding accepted build-info regenerated after the
ISO with a different commit and a dirty worktree.  This version binds the ISO
to the *frozen* build identity and cross-checks every independent evidence
document (sidecar, validation, QEMU boot, runtime, package manifest and CI
metadata) against the same immutable identifiers and real file hashes.

Only PASS is success.  A missing field, an unreadable report or an
unverifiable claim is FAIL / NOT VERIFIED and is never reported as PASS.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from boot_status import FAIL, PASS, Record, evaluate
from build_identity import (
    IdentityError,
    load_identity,
    verify_identity,
)
from lxos_meta import (
    ARCHITECTURE,
    DEBIAN_RELEASE,
    MetadataError,
    iso_filename,
    read_version,
    repo_root,
)

NOT_VERIFIED = "NOT_VERIFIED"
NOT_APPLICABLE = "NOT_APPLICABLE"
_UNSET = object()

BUILD_INFO_REQUIRED_FIELDS: tuple[str, ...] = (
    "product",
    "version",
    "base_distribution",
    "base_version",
    "codename",
    "architecture",
    "desktop",
    "build_id",
    "git_commit",
    "build_timestamp_utc",
    "live_build_version",
    "iso_filename",
    "project",
    "commit_sha",
    "commit_short_sha",
    "commit_dirty",
    "build_time_utc",
    "build_environment",
    "build_type",
    "iso_sha256",
    "manifest_sha256",
    "manifest_package_count",
    "ci_provider",
    "ci_workflow",
    "ci_run_id",
    "ci_run_attempt",
    "ci_ref",
    "ci_event_name",
    "ci_actor",
    "ci_job",
    "ci_repository",
    "source_commit",
    "source_dirty",
    "source_tree_hash",
    "build_config_hash",
    "source_date_epoch",
    "identity_sha256",
)

CI_FIELDS: tuple[str, ...] = (
    "ci_provider",
    "ci_workflow",
    "ci_run_id",
    "ci_run_attempt",
    "ci_ref",
    "ci_event_name",
    "ci_actor",
    "ci_job",
    "ci_repository",
)


@dataclass(frozen=True)
class BindingCheck(Record):
    """A binding result with machine-readable audit fields."""

    check_id: str = ""
    check_name: str = ""
    expected: str = ""
    actual: str = ""
    evidence: str = ""
    error: str = ""

    def as_dict(self) -> dict[str, str]:
        return {
            "check_id": self.check_id or self.name,
            "check_name": self.check_name or self.name,
            "name": self.name,
            "status": self.status,
            "detail": self.detail,
            "expected": self.expected,
            "actual": self.actual,
            "evidence": self.evidence,
            "error": self.error,
        }


def sha256_file(path: Path) -> str:
    if not path.is_file():
        return ""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _as_text(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).lower()
    return str(value)


def check_binding(
    root: Path,
    iso: Path,
    build_info: Path,
    validation: Path,
    qemu: Path,
    runtime: Path,
    manifest: Path,
    expected_commit: str | None = None,
    *,
    identity: Path | None = None,
    ci_metadata: Path | None = None,
) -> dict[str, Any]:
    """Cross-check every artifact against the frozen identity.

    Returns a structured document; it never raises for a failing check so the
    caller can publish an auditable non-PASS report.
    """
    root = Path(root)
    iso = Path(iso)
    checks: list[BindingCheck] = []

    def add(
        name: str,
        status: str,
        detail: str,
        *,
        check_id: str = "",
        expected: object = "",
        actual: object = "",
        evidence: str = "",
        error: str = "",
    ) -> None:
        checks.append(
            BindingCheck(
                name=name,
                status=status,
                detail=detail,
                check_id=check_id,
                check_name=name,
                expected=_as_text(expected),
                actual=_as_text(actual),
                evidence=evidence,
                error=error,
            )
        )

    def load(path: Path, label: str, record_name: str) -> dict[str, Any]:
        try:
            document = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            add(
                record_name,
                FAIL,
                f"{label} is missing or unreadable",
                evidence=str(path),
                error=str(exc),
            )
            return {}
        if not isinstance(document, dict):
            add(record_name, FAIL, f"{label} is not a JSON object", evidence=str(path))
            return {}
        add(record_name, PASS, f"{label} parsed", evidence=str(path))
        return document

    def field(
        name: str,
        document: dict[str, Any],
        key: str,
        *,
        expected: object = _UNSET,
        allow_empty: bool = False,
        evidence: str = "",
        check_id: str = "",
    ) -> object:
        if key not in document:
            add(
                name,
                FAIL,
                f"required field {key} is missing",
                check_id=check_id,
                expected=_as_text(expected),
                error="missing field",
                evidence=evidence,
            )
            return ""
        value = document[key]
        if not allow_empty and (value is None or value == "" or value == [] or value == {}):
            add(
                name,
                FAIL,
                f"required field {key} is empty",
                check_id=check_id,
                expected=_as_text(expected),
                error="empty field",
                evidence=evidence,
            )
            return value
        if expected is not _UNSET and value != expected:
            add(
                name,
                FAIL,
                f"{key} does not match expected value",
                check_id=check_id,
                expected=expected,
                actual=value,
                evidence=evidence,
            )
            return value
        add(
            name,
            PASS,
            f"{key} present and consistent",
            check_id=check_id,
            expected=_as_text(expected) if expected is not _UNSET else "",
            actual=_as_text(value),
            evidence=evidence,
        )
        return value

    def hash_match(name: str, actual: str, expected: str, evidence: str) -> None:
        ok = bool(actual) and bool(expected) and actual == expected
        add(
            name,
            PASS if ok else FAIL,
            "SHA256 digests agree" if ok else "SHA256 digests disagree or are missing",
            expected=expected,
            actual=actual,
            evidence=evidence,
            error="" if ok else "hash mismatch",
        )

    # ---- ISO and sidecar ---------------------------------------------------
    iso_ok = iso.is_file() and _size(iso) > 0
    add(
        "iso_exists",
        PASS if iso_ok else FAIL,
        "built ISO exists and is non-empty" if iso_ok else "ISO missing or empty",
        actual=_size(iso),
        evidence=str(iso),
        error="" if iso_ok else "no ISO artifact",
    )
    iso_hash = sha256_file(iso) if iso_ok else ""
    sidecar = iso.with_suffix(iso.suffix + ".sha256")
    sidecar_hash = ""
    if sidecar.is_file():
        first = sidecar.read_text(encoding="utf-8", errors="replace").split()
        sidecar_hash = first[0] if first else ""
    hash_match("iso_sha256_sidecar", iso_hash, sidecar_hash.lower(), str(sidecar))

    # ---- Frozen identity ---------------------------------------------------
    identity_path = identity or iso.parent / "build-identity.json"
    frozen: dict[str, Any] | None = None
    try:
        frozen = load_identity(identity_path)
    except (IdentityError, OSError, ValueError) as exc:
        add(
            "build_identity_present",
            FAIL,
            "frozen build identity is missing or invalid",
            evidence=str(identity_path),
            error=str(exc),
        )
    else:
        add(
            "build_identity_present",
            PASS,
            "frozen build identity loaded",
            evidence=str(identity_path),
        )
    if frozen is not None:
        for record in verify_identity(frozen, root, expected_commit=expected_commit, strict=True):
            add(
                record["name"],
                record["status"],
                record["detail"],
                check_id=f"identity.{record['name']}",
                expected=record["expected"],
                actual=record["actual"],
                evidence=str(identity_path),
                error=record["error"],
            )
        field("identity_build_id", frozen, "build_id", evidence=str(identity_path))
        field("identity_commit_full", frozen, "source_commit", evidence=str(identity_path))
        add(
            "identity_build_type_trusted",
            PASS if frozen.get("build_type") == "trusted" else FAIL,
            "a releasable artifact must be frozen from a trusted clean build",
            expected="trusted",
            actual=frozen.get("build_type"),
            evidence=str(identity_path),
        )

    # ---- Build info --------------------------------------------------------
    info = load(build_info, "build-info", "build_info_readable")
    missing = [key for key in BUILD_INFO_REQUIRED_FIELDS if key not in info]
    add(
        "build_info_required_fields",
        PASS if not missing else FAIL,
        "all mandatory identity fields present" if not missing else "missing mandatory fields",
        expected=", ".join(BUILD_INFO_REQUIRED_FIELDS),
        actual=", ".join(missing),
        evidence=str(build_info),
        error="" if not missing else f"missing: {', '.join(missing)}",
    )
    if info:
        field(
            "build_info_commit",
            info,
            "commit_sha",
            expected=expected_commit,
            evidence=str(build_info),
        )
        field(
            "build_info_git_commit",
            info,
            "git_commit",
            expected=expected_commit,
            evidence=str(build_info),
        )
        field("build_info_build_id", info, "build_id", evidence=str(build_info))
        field("build_info_version", info, "version", evidence=str(build_info))
        field(
            "build_info_architecture",
            info,
            "architecture",
            expected=ARCHITECTURE,
            evidence=str(build_info),
        )
        field(
            "build_info_debian_base",
            info,
            "base_distribution",
            expected="Debian",
            evidence=str(build_info),
        )
        field(
            "build_info_debian_version",
            info,
            "base_version",
            expected=DEBIAN_RELEASE,
            evidence=str(build_info),
        )
        field(
            "build_info_iso_filename",
            info,
            "iso_filename",
            expected=iso.name or iso_filename(root),
            evidence=str(build_info),
        )
        add(
            "build_info_commit_sha_match",
            PASS if info.get("commit_sha") == info.get("git_commit") else FAIL,
            "commit_sha and git_commit agree",
            expected=info.get("commit_sha"),
            actual=info.get("git_commit"),
            evidence=str(build_info),
        )
        add(
            "build_info_full_commit",
            PASS
            if isinstance(info.get("commit_sha"), str) and len(info["commit_sha"]) >= 40
            else FAIL,
            "commit must be a full SHA, not an abbreviation",
            expected=">=40 hex characters",
            actual=info.get("commit_sha"),
            evidence=str(build_info),
        )
        hash_match(
            "build_info_iso_sha256", iso_hash, str(info.get("iso_sha256", "")), str(build_info)
        )

        if frozen is not None:
            field(
                "build_info_frozen_commit",
                info,
                "source_commit",
                expected=frozen.get("source_commit"),
                evidence=str(build_info),
            )
            field(
                "build_info_frozen_build_id",
                info,
                "build_id",
                expected=frozen.get("build_id"),
                evidence=str(build_info),
            )
            field(
                "build_info_frozen_config_hash",
                info,
                "build_config_hash",
                expected=frozen.get("build_config_hash"),
                evidence=str(build_info),
            )
            field(
                "build_info_frozen_tree_hash",
                info,
                "source_tree_hash",
                expected=frozen.get("source_tree_hash"),
                evidence=str(build_info),
            )
            field(
                "build_info_identity_hash",
                info,
                "identity_sha256",
                expected=frozen.get("identity_sha256"),
                evidence=str(build_info),
            )
            field(
                "build_info_source_date_epoch",
                info,
                "source_date_epoch",
                expected=frozen.get("source_date_epoch"),
                evidence=str(build_info),
            )
            dirty_ok = info.get("source_dirty") == frozen.get("source_dirty")
            add(
                "build_info_source_dirty",
                PASS if dirty_ok else FAIL,
                "dirty state agrees with the frozen identity",
                expected=frozen.get("source_dirty"),
                actual=info.get("source_dirty"),
                evidence=str(build_info),
            )
            expected_dirty = "dirty" if frozen.get("source_dirty") else "clean"
            add(
                "build_info_commit_dirty_matches_source",
                PASS if info.get("commit_dirty") == expected_dirty else FAIL,
                "legacy commit_dirty field must agree with frozen source_dirty",
                expected=expected_dirty,
                actual=info.get("commit_dirty"),
                evidence=str(build_info),
            )
            ci_ok = all(info.get(key, "") == frozen.get(key, "") for key in CI_FIELDS)
            add(
                "build_info_ci_identity",
                PASS if ci_ok else FAIL,
                "CI identity agrees with the frozen build",
                expected="; ".join(f"{k}={frozen.get(k, '')}" for k in CI_FIELDS),
                actual="; ".join(f"{k}={info.get(k, '')}" for k in CI_FIELDS),
                evidence=str(build_info),
            )
            add(
                "build_info_ci_run_label",
                PASS
                if (frozen.get("ci_provider") != "local") == bool(info.get("ci_run_id"))
                else FAIL,
                "cloud builds have a run id; local builds explicitly do not",
                expected=frozen.get("ci_provider"),
                actual=info.get("ci_run_id"),
                evidence=str(build_info),
            )

    # ---- Package manifest --------------------------------------------------
    package_doc = load(manifest, "package manifest", "manifest_readable")
    manifest_file = manifest
    manifest_hash = sha256_file(manifest_file)
    if package_doc:
        add(
            "manifest_schema",
            PASS if package_doc.get("schema_version") == 1 else FAIL,
            "manifest carries the identity-aware schema",
            expected=1,
            actual=package_doc.get("schema_version"),
            evidence=str(manifest),
        )
        field(
            "manifest_version",
            package_doc,
            "version",
            expected=read_version(root),
            evidence=str(manifest),
        )
        field(
            "manifest_architecture",
            package_doc,
            "architecture",
            expected=ARCHITECTURE,
            evidence=str(manifest),
        )
        packages = package_doc.get("packages")
        packages_ok = (
            isinstance(packages, list)
            and bool(packages)
            and all(
                isinstance(item, dict) and item.get("name") and item.get("version")
                for item in packages
            )
        )
        add(
            "manifest_structure_valid",
            PASS if packages_ok else FAIL,
            "manifest contains real installed-package records",
            actual=len(packages) if isinstance(packages, list) else "not-a-list",
            evidence=str(manifest),
        )
        declared_count = package_doc.get("package_count", 0)
        count_ok = isinstance(declared_count, int) and declared_count == len(packages or [])
        add(
            "manifest_package_count_self",
            PASS if count_ok else FAIL,
            "declared package count equals the package list length",
            expected=declared_count,
            actual=len(packages or []),
            evidence=str(manifest),
        )
        if info:
            hash_match(
                "build_info_manifest_sha256",
                manifest_hash,
                str(info.get("manifest_sha256", "")),
                str(manifest),
            )
            field(
                "build_info_manifest_package_count",
                info,
                "manifest_package_count",
                expected=len(packages or []),
                evidence=str(build_info),
            )
        if frozen is not None:
            field(
                "manifest_commit",
                package_doc,
                "source_commit",
                expected=frozen.get("source_commit"),
                evidence=str(manifest),
            )
            field(
                "manifest_build_id",
                package_doc,
                "build_id",
                expected=frozen.get("build_id"),
                evidence=str(manifest),
            )
            field(
                "manifest_config_hash",
                package_doc,
                "build_config_hash",
                expected=frozen.get("build_config_hash"),
                evidence=str(manifest),
            )
            field(
                "manifest_identity_hash",
                package_doc,
                "identity_sha256",
                expected=frozen.get("identity_sha256"),
                evidence=str(manifest),
            )

    # ---- Validation report -------------------------------------------------
    validation_doc = load(validation, "ISO validation report", "validation_report_readable")
    if validation_doc:
        add(
            "validation_matches_iso",
            PASS if validation_doc.get("overall") == PASS else FAIL,
            "ISO validation overall result is PASS",
            expected=PASS,
            actual=validation_doc.get("overall"),
            evidence=str(validation),
        )
        hash_match(
            "validation_iso_sha256",
            iso_hash,
            str(validation_doc.get("sha256", "")),
            str(validation),
        )
        add(
            "validation_iso_size",
            PASS if validation_doc.get("size") == _size(iso) else FAIL,
            "validated size equals the real ISO size",
            expected=_size(iso),
            actual=validation_doc.get("size"),
            evidence=str(validation),
        )
        if frozen is not None:
            for label, key in (
                ("validation_commit", "commit"),
                ("validation_build_id", "build_id"),
                ("validation_iso_sha256_identity", "iso_sha256"),
            ):
                expected = {
                    "commit": frozen.get("source_commit"),
                    "build_id": frozen.get("build_id"),
                    "iso_sha256": iso_hash,
                }[key]
                # Older validation reports call the ISO hash simply "sha256".
                if key in validation_doc or (key == "iso_sha256" and "sha256" in validation_doc):
                    value = validation_doc.get(key, validation_doc.get("sha256", ""))
                    add(
                        label,
                        PASS if value == expected else FAIL,
                        f"validation {key} agrees with the frozen identity",
                        expected=expected,
                        actual=value,
                        evidence=str(validation),
                    )
                else:
                    add(
                        label,
                        NOT_VERIFIED,
                        f"{key} not recorded in validation report",
                        expected=expected,
                        evidence=str(validation),
                    )

    # ---- QEMU boot report --------------------------------------------------
    qemu_doc = load(qemu, "QEMU boot report", "qemu_report_readable")
    if qemu_doc:
        add(
            "qemu_report_pass",
            PASS if qemu_doc.get("overall") == PASS else FAIL,
            "QEMU staged boot evidence reached PASS",
            expected=PASS,
            actual=qemu_doc.get("overall"),
            evidence=str(qemu),
        )
        if "iso_sha256" in qemu_doc:
            hash_match(
                "qemu_report_iso_sha256", iso_hash, str(qemu_doc.get("iso_sha256", "")), str(qemu)
            )
        else:
            add(
                "qemu_report_iso_sha256",
                NOT_VERIFIED,
                "QEMU report has no ISO hash; boot cannot be bound to this artifact",
                expected=iso_hash,
                evidence=str(qemu),
            )
        if frozen is not None:
            if "commit" in qemu_doc:
                field(
                    "qemu_report_commit",
                    qemu_doc,
                    "commit",
                    expected=frozen.get("source_commit"),
                    evidence=str(qemu),
                )
            else:
                add(
                    "qemu_report_commit",
                    NOT_VERIFIED,
                    "QEMU report has no commit identifier",
                    evidence=str(qemu),
                )
            if "build_id" in qemu_doc:
                field(
                    "qemu_report_build_id",
                    qemu_doc,
                    "build_id",
                    expected=frozen.get("build_id"),
                    evidence=str(qemu),
                )
            else:
                add(
                    "qemu_report_build_id",
                    NOT_VERIFIED,
                    "QEMU report has no build id",
                    evidence=str(qemu),
                )

    # ---- Runtime report ----------------------------------------------------
    runtime_doc = load(runtime, "live runtime report", "runtime_report_readable")
    if runtime_doc:
        add(
            "runtime_report_pass",
            PASS if runtime_doc.get("overall") == PASS else FAIL,
            "live desktop/Chinese/network runtime result is PASS",
            expected=PASS,
            actual=runtime_doc.get("overall"),
            evidence=str(runtime),
        )
        hash_match(
            "runtime_report_iso_sha256",
            iso_hash,
            str(runtime_doc.get("iso_sha256", "")),
            str(runtime),
        )
        field("runtime_report_version", runtime_doc, "version", evidence=str(runtime))

    # ---- Independent CI metadata ------------------------------------------
    if ci_metadata is not None and ci_metadata.is_file():
        ci_doc = load(ci_metadata, "CI metadata", "ci_metadata_readable")
        if ci_doc:
            hash_match(
                "ci_metadata_iso_sha256",
                iso_hash,
                str(ci_doc.get("iso_sha256", "")),
                str(ci_metadata),
            )
            if "commit" in ci_doc:
                field(
                    "ci_metadata_commit",
                    ci_doc,
                    "commit",
                    expected=expected_commit,
                    evidence=str(ci_metadata),
                )
            if "run_id" in ci_doc and frozen is not None:
                field(
                    "ci_metadata_run_id",
                    ci_doc,
                    "run_id",
                    expected=frozen.get("ci_run_id"),
                    evidence=str(ci_metadata),
                )
    elif frozen is not None and frozen.get("ci_provider") != "local":
        add(
            "ci_metadata_readable",
            NOT_VERIFIED,
            "cloud build has no independent CI metadata to cross-check",
            evidence=str(ci_metadata or ""),
        )
    else:
        add("ci_metadata_readable", NOT_APPLICABLE, "local build: no cloud run metadata expected")

    # ---- Overall ------------------------------------------------------------
    required = [c.name for c in checks if c.status != NOT_APPLICABLE]
    overall = evaluate(checks, required)
    failed = [c.name for c in checks if c.status == FAIL]
    unverified = [c.name for c in checks if c.status == NOT_VERIFIED]
    document: dict[str, Any] = {
        "schema_version": 2,
        "generated_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "product": "LX OS",
        "version": read_version(root),
        "git_commit": expected_commit or (frozen or {}).get("source_commit", ""),
        "build_id": (frozen or {}).get("build_id", info.get("build_id", "")),
        "iso": str(iso),
        "iso_sha256": iso_hash,
        "identity": str(identity_path),
        "checks": [c.as_dict() for c in checks],
        "failed_checks": failed,
        "unverified_checks": unverified,
        "required_checks": required,
        "overall": overall,
        "status_model": (
            "PASS is the only success; every identity, hash and report must agree; "
            "missing fields and unverifiable claims are never PASS"
        ),
    }
    document["report_sha256"] = hashlib.sha256(
        json.dumps(
            {k: v for k, v in document.items() if k != "report_sha256"},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("utf-8")
    ).hexdigest()
    return document


def write_binding(document: dict[str, Any], output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=None)
    parser.add_argument("--iso", type=Path, default=None)
    parser.add_argument("--build-info", type=Path, default=None)
    parser.add_argument("--validation-report", type=Path, default=None)
    parser.add_argument("--qemu-report", type=Path, default=None)
    parser.add_argument("--runtime-report", type=Path, default=None)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--identity", type=Path, default=None)
    parser.add_argument("--ci-metadata", type=Path, default=None)
    parser.add_argument("--expected-commit", default=None)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)

    try:
        root = args.root or repo_root()
        iso_dir = Path("build/iso")
        iso = args.iso or iso_dir / iso_filename(root)
        document = check_binding(
            root=root,
            iso=iso,
            build_info=args.build_info or iso.parent / "build-info.json",
            validation=args.validation_report or iso.parent / "validation-report.json",
            qemu=args.qemu_report or iso.parent / "qemu-boot-report.json",
            runtime=args.runtime_report or iso.parent / "runtime-report.json",
            manifest=args.manifest or iso.parent / "package-manifest.json",
            expected_commit=args.expected_commit,
            identity=args.identity,
            ci_metadata=args.ci_metadata,
        )
    except (MetadataError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    output = args.output or iso.parent / "artifact-binding.json"
    write_binding(document, output)
    print(
        f"{output}: {document['overall']} "
        f"({len(document['failed_checks'])} failed, "
        f"{len(document['unverified_checks'])} unverified)"
    )
    return 0 if document["overall"] == PASS else 1


if __name__ == "__main__":
    raise SystemExit(main())
