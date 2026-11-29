#!/usr/bin/env python3
"""Read-only integrity audit of APT S0-S4 provenance evidence in a manifest.

LXOS-006 P1-4: provenance *classification* may only lower or keep a grade.
This auditor never upgrades a package and never turns missing evidence into a
PASS. It checks that S3/S4 claims are backed by real signature, index and DEB
hash flags, that summary counts were recomputed from the package list, and
that no contradictory evidence is present.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import package_provenance as provenance
from lxos_meta import repo_root

PASS = "PASS"
FAIL = "FAIL"
NOT_VERIFIED = "NOT_VERIFIED"
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str
    expected: str = ""
    actual: str = ""
    evidence: str = ""

    def as_dict(self) -> dict[str, str]:
        return {
            "check_id": f"apt.{self.name}",
            "check_name": self.name,
            "name": self.name,
            "status": self.status,
            "detail": self.detail,
            "expected": self.expected,
            "actual": self.actual,
            "evidence": self.evidence,
            "error": "" if self.status == PASS else self.detail,
        }


def _source(package: dict[str, Any]) -> dict[str, Any]:
    source = package.get("source")
    return source if isinstance(source, dict) else {}


def _name(package: dict[str, Any]) -> str:
    """Package identity: older manifests use `package`, newer ones use `name`."""
    return str(package.get("name") or package.get("package") or "unnamed")


def verify_manifest(document: dict[str, Any]) -> dict[str, Any]:
    """Audit a package manifest; returns a structured, non-mutating report."""
    checks: list[Check] = []

    def add(
        name: str, status: str, detail: str, *, expected: object = "", actual: object = ""
    ) -> None:
        checks.append(
            Check(name, status, detail, str(expected), str(actual), "package-manifest.json")
        )

    packages = document.get("packages")
    structure_ok = (
        isinstance(packages, list)
        and bool(packages)
        and all(
            isinstance(item, dict)
            and _name(item) != "unnamed"
            and item.get("version")
            and isinstance(item.get("source"), dict)
            for item in packages
        )
    )
    add(
        "manifest_structure",
        PASS if structure_ok else FAIL,
        "manifest has real installed-package records with source evidence",
        actual=len(packages) if isinstance(packages, list) else "not-a-list",
    )
    if not structure_ok:
        return _finish(checks, {}, {}, NOT_VERIFIED)

    items: list[dict[str, Any]] = packages  # type: ignore[assignment]
    by_level = provenance.summarise_levels(items)
    statuses: list[dict[str, object]] = [
        {
            "source_status": str(
                item.get("source_status", _source(item).get("status", provenance.UNKNOWN))
            )
        }
        for item in items
    ]
    by_status = provenance.summarise(statuses)

    # Level/status agreement: a grade must be derived, never hand-written.
    inconsistent = [
        _name(item)
        for item in items
        if provenance.LEVEL_BY_STATUS.get(
            str(item.get("source_status", _source(item).get("status", provenance.UNKNOWN))),
            provenance.LEVEL_S0,
        )
        != str(_source(item).get("evidence_level", provenance.LEVEL_S0))
    ]
    add(
        "level_status_consistency",
        PASS if not inconsistent else FAIL,
        "evidence_level agrees with source_status for every package",
        expected="0 inconsistencies",
        actual=len(inconsistent),
    )
    if inconsistent:
        add("inconsistent_packages", FAIL, "sample: " + ", ".join(inconsistent[:15]))

    unknown_levels = sorted(
        {str(_source(item).get("evidence_level", provenance.LEVEL_S0)) for item in items}
        - set(by_level)
    )
    add(
        "no_unknown_levels",
        PASS if not unknown_levels else FAIL,
        "all packages use the documented S0-S4 ladder",
        expected="S0..S4",
        actual=", ".join(unknown_levels) or "S0..S4",
    )

    # S4 requires the complete evidence chain.
    incomplete_s4: list[str] = []
    for item in items:
        source = _source(item)
        if str(source.get("evidence_level")) != provenance.LEVEL_S4:
            continue
        missing = [
            key
            for key, value in (
                ("signature_verified", source.get("signature_verified") is True),
                ("index_verified", source.get("index_verified") is True),
                ("hash_verified", source.get("hash_verified") is True),
                (
                    "artifact_sha256",
                    bool(SHA256_RE.fullmatch(str(source.get("artifact_sha256", "")))),
                ),
                ("signed_by", bool(str(source.get("signed_by", "")).strip())),
                ("evidence", bool(source.get("evidence"))),
            )
            if not value
        ]
        if missing:
            incomplete_s4.append(f"{item.get('name')}:{','.join(missing)}")
    add(
        "s4_requires_full_evidence",
        PASS if not incomplete_s4 else FAIL,
        "every 'verified' package has signature + index + DEB SHA256 evidence",
        expected=f"{by_level[provenance.LEVEL_S4]} complete S4 records",
        actual=f"{len(incomplete_s4)} incomplete",
    )
    if incomplete_s4:
        add("incomplete_s4_samples", FAIL, "sample: " + ", ".join(incomplete_s4[:15]))

    # S3 requires positive signature and index evidence.
    incomplete_s3: list[str] = []
    for item in items:
        source = _source(item)
        if str(source.get("evidence_level")) != provenance.LEVEL_S3:
            continue
        if not (
            source.get("signature_verified") is True
            and source.get("index_verified") is True
            and bool(source.get("evidence"))
        ):
            incomplete_s3.append(_name(item))
    add(
        "s3_requires_signature_and_index",
        PASS if not incomplete_s3 else FAIL,
        "every S3 package has verified Release signature and Packages index",
        expected=f"{by_level[provenance.LEVEL_S3]} complete S3 records",
        actual=f"{len(incomplete_s3)} incomplete",
    )

    # Nothing below S3 may carry an S3/S4-only flag: that would be an
    # unaudited upgrade of a grade.
    upgrades = [
        _name(item)
        for item in items
        if str(_source(item).get("evidence_level", provenance.LEVEL_S0))
        in {provenance.LEVEL_S0, provenance.LEVEL_S1, provenance.LEVEL_S2}
        and (
            _source(item).get("signature_verified") is True
            or _source(item).get("hash_verified") is True
        )
    ]
    add(
        "no_unaudited_grade_upgrade",
        PASS if not upgrades else FAIL,
        "lower-graded packages never carry signature/hash verification flags",
        expected="0 upgrades",
        actual=f"{len(upgrades)}",
    )
    if upgrades:
        add("upgrade_samples", FAIL, "sample: " + ", ".join(upgrades[:15]))

    signature_failures = document.get("signature_verification_failures", [])
    high_grade = by_level[provenance.LEVEL_S3] + by_level[provenance.LEVEL_S4]
    conflict = bool(signature_failures) and high_grade > 0
    add(
        "no_signature_failure_conflict",
        PASS if not conflict else FAIL,
        "no S3/S4 claim coexists with recorded signature failures",
        expected="0 conflicts",
        actual=(
            f"{len(signature_failures) if isinstance(signature_failures, list) else '?'} failures "
            f"/ {high_grade} high-grade"
        ),
    )

    def count_check(name: str, key: str, required_if: int, detail: str) -> None:
        recorded = document.get(key, 0)
        ok = isinstance(recorded, int) and recorded >= 0 and (required_if == 0 or recorded > 0)
        add(
            name,
            PASS if ok else FAIL,
            detail,
            expected=f">0 when needed ({required_if})",
            actual=recorded,
        )

    count_check(
        "release_evidence_present",
        "provenance_release_files",
        high_grade,
        "Release evidence exists when S3/S4 is claimed",
    )
    count_check(
        "index_evidence_present",
        "provenance_packages_index_records",
        by_level[provenance.LEVEL_S2] + high_grade,
        "Packages index evidence exists when S2+ is claimed",
    )
    count_check(
        "hash_evidence_present",
        "provenance_deb_hash_records",
        by_level[provenance.LEVEL_S4],
        "DEB hash evidence exists when S4 is claimed",
    )

    declared_status = document.get("provenance_summary")
    status_ok = declared_status == by_status
    add(
        "summary_status_counts_match",
        PASS if status_ok else FAIL,
        "provenance_summary was recomputed from the package list",
        expected=json.dumps(by_status, sort_keys=True),
        actual=json.dumps(declared_status, sort_keys=True),
    )
    declared_levels = document.get("provenance_level_summary")
    level_ok = declared_levels == by_level
    add(
        "summary_level_counts_match",
        PASS if level_ok else FAIL,
        "provenance_level_summary was recomputed from the package list",
        expected=json.dumps(by_level, sort_keys=True),
        actual=json.dumps(declared_levels, sort_keys=True),
    )

    third_party_high = [
        _name(item)
        for item in items
        if str(item.get("source_status")) == provenance.THIRD_PARTY
        and str(_source(item).get("evidence_level")) in {provenance.LEVEL_S3, provenance.LEVEL_S4}
    ]
    add(
        "third_party_not_verified",
        PASS if not third_party_high else FAIL,
        "third-party packages are never graded S3/S4",
        expected="0",
        actual=f"{len(third_party_high)}",
    )

    return _finish(checks, by_status, by_level, "")


def _finish(
    checks: list[Check],
    by_status: dict[str, int],
    by_level: dict[str, int],
    override: str,
) -> dict[str, Any]:
    if override:
        overall = override
    elif any(check.status == FAIL for check in checks):
        overall = FAIL
    elif all(check.status == PASS for check in checks):
        overall = PASS
    else:
        overall = NOT_VERIFIED
    document: dict[str, Any] = {
        "schema_version": 1,
        "generated_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "purpose": "read-only APT provenance evidence integrity audit (never upgrades a grade)",
        "checks": [check.as_dict() for check in checks],
        "status_counts": by_status,
        "level_counts": by_level,
        "overall": overall,
    }
    document["report_sha256"] = hashlib.sha256(
        json.dumps(
            {key: value for key, value in document.items() if key != "report_sha256"},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("utf-8")
    ).hexdigest()
    return document


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=None)
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)
    root = args.root or repo_root()
    manifest = args.manifest or root / "build" / "iso" / "package-manifest.json"
    try:
        document = json.loads(Path(manifest).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"ERROR: cannot read manifest {manifest}: {exc}", file=sys.stderr)
        return 1
    if not isinstance(document, dict):
        print("ERROR: manifest is not a JSON object", file=sys.stderr)
        return 1
    report = verify_manifest(document)
    output = args.output or root / "build" / "iso" / "apt-provenance-verification.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{output}: {report['overall']}")
    return 0 if report["overall"] == PASS else 1


if __name__ == "__main__":
    raise SystemExit(main())
