#!/usr/bin/env python3
"""Validate built Python package artifacts with the standard library only."""

import argparse
import email.parser
import json
import re
import tarfile
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path

PASS = "PASS"
FAIL = "FAIL"

EXPECTED_NAME = "lx-os"
_VERSION_PATTERN = re.compile(
    r"^\d+\.\d+\.\d+(?:[-.]?(?:a|b|rc|dev|post)\d*)?(?:[-.][0-9A-Za-z]+)*$"
)


@dataclass(frozen=True)
class CheckResult:
    """A single artifact validation outcome."""

    name: str
    status: str
    detail: str


def _validate_metadata(fields: dict[str, str], label: str) -> CheckResult:
    name = fields.get("Name", "")
    version = fields.get("Version", "")
    requires_python = fields.get("Requires-Python", "")
    problems: list[str] = []
    if name.lower() != EXPECTED_NAME:
        problems.append(f"Name={name!r}")
    if not _VERSION_PATTERN.fullmatch(version):
        problems.append(f"Version={version!r}")
    if not requires_python:
        problems.append("Requires-Python is missing")
    return CheckResult(
        label,
        FAIL if problems else PASS,
        f"Invalid metadata: {', '.join(problems)}"
        if problems
        else f"{label}: name={name}, version={version}",
    )


def check_wheel(path: Path) -> CheckResult:
    """Validate a wheel archive and its core metadata."""

    if not zipfile.is_zipfile(path):
        return CheckResult(f"wheel:{path.name}", FAIL, "Not a valid zip archive")
    try:
        with zipfile.ZipFile(path) as archive:
            metadata_names = [
                name for name in archive.namelist() if name.endswith(".dist-info/METADATA")
            ]
            if len(metadata_names) != 1:
                return CheckResult(
                    f"wheel:{path.name}",
                    FAIL,
                    f"Expected exactly one METADATA file, found {len(metadata_names)}",
                )
            raw = archive.read(metadata_names[0]).decode("utf-8")
    except (OSError, KeyError, UnicodeDecodeError) as exc:
        return CheckResult(f"wheel:{path.name}", FAIL, f"Could not read wheel: {exc}")
    fields = dict(email.parser.Parser().parsestr(raw).items())
    result = _validate_metadata(fields, f"wheel:{path.name}")
    return result


def check_sdist(path: Path) -> CheckResult:
    """Validate a source distribution and its PKG-INFO metadata."""

    try:
        with tarfile.open(path, "r:gz") as archive:
            candidates = [
                member for member in archive.getmembers() if member.name.endswith("PKG-INFO")
            ]
            # setuptools sdist may include both <name>/PKG-INFO and a copy in
            # src/*.egg-info/PKG-INFO. The root-level file is authoritative.
            root_members = [member for member in candidates if member.name.count("/") == 1]
            members = root_members or candidates
            if len(members) != 1:
                return CheckResult(
                    f"sdist:{path.name}",
                    FAIL,
                    f"Expected exactly one PKG-INFO, found {len(candidates)}",
                )
            handle = archive.extractfile(members[0])
            if handle is None:
                return CheckResult(f"sdist:{path.name}", FAIL, "Could not read PKG-INFO")
            raw = handle.read().decode("utf-8")
    except (OSError, tarfile.TarError, UnicodeDecodeError) as exc:
        return CheckResult(f"sdist:{path.name}", FAIL, f"Could not read sdist: {exc}")
    fields = dict(email.parser.Parser().parsestr(raw).items())
    return _validate_metadata(fields, f"sdist:{path.name}")


def run_checks(dist: Path) -> list[CheckResult]:
    """Validate all artifacts found in *dist*."""

    if not dist.is_dir():
        return [CheckResult("dist_dir", FAIL, f"Not a directory: {dist}")]
    wheels = sorted(dist.glob("*.whl"))
    sdists = sorted(dist.glob("*.tar.gz"))
    results: list[CheckResult] = []
    if not wheels:
        results.append(CheckResult("wheel_present", FAIL, "No wheel found in dist directory"))
    if not sdists:
        results.append(CheckResult("sdist_present", FAIL, "No sdist found in dist directory"))
    for wheel in wheels:
        results.append(check_wheel(wheel))
    for sdist in sdists:
        results.append(check_sdist(sdist))
    return results


def overall_status(results: list[CheckResult]) -> str:
    return FAIL if any(result.status == FAIL for result in results) else PASS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate built LX OS package artifacts")
    parser.add_argument(
        "dist", nargs="?", default="dist", help="Directory containing build artifacts"
    )
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON only")
    args = parser.parse_args(argv)

    dist = Path(args.dist).expanduser().resolve()
    results = run_checks(dist)
    status = overall_status(results)
    if args.json:
        payload = {
            "dist": str(dist),
            "status": status,
            "checks": [asdict(result) for result in results],
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True))
    else:
        for result in results:
            print(f"{result.status:<4} {result.name}: {result.detail}")
        print(f"Overall: {status}")
    return 1 if status == FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
