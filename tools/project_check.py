#!/usr/bin/env python3
"""Read-only health check for the LX OS repository.

The checker never modifies files, never requires root privileges, and never
accesses the network. Every check reports PASS, WARN, or FAIL.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

PASS = "PASS"
WARN = "WARN"
FAIL = "FAIL"

REQUIRED_DOCS = (
    "docs/development/INITIAL_REPOSITORY_AUDIT.md",
    "docs/development/DEVELOPMENT_ENVIRONMENT.md",
    "docs/development/AI_DEVELOPMENT_WORKFLOW.md",
    "docs/development/CODING_STANDARDS.md",
    "docs/development/TESTING.md",
    "docs/development/QUALITY_GATES.md",
    "docs/product/PRODUCT_SPEC.md",
    "docs/product/ROADMAP.md",
    "docs/product/RELEASE_POLICY.md",
    "docs/architecture/SYSTEM_ARCHITECTURE.md",
    "docs/architecture/TECHNICAL_BASELINE.md",
    "docs/architecture/ARCHITECTURE_DECISIONS.md",
    "docs/architecture/ADR/ADR-0001.md",
    "docs/architecture/ADR/ADR-0002.md",
    "docs/architecture/ADR/ADR-0003.md",
    "docs/architecture/ADR/ADR-0004.md",
    "docs/architecture/ADR/ADR-0005.md",
    "docs/architecture/ADR/ADR-0006.md",
    "docs/design/DESIGN_SYSTEM.md",
    "docs/build/BUILD_OVERVIEW.md",
    "docs/security/SECURITY_BASELINE.md",
    "docs/release/RELEASE_CHECKLIST.md",
    "docs/hardware/HARDWARE_COMPATIBILITY.md",
)

REQUIRED_TESTS = (
    "tests/unit/test_project_info.py",
    "tests/unit/test_project_check.py",
)

_VERSION_PATTERN = re.compile(
    r"^\d+\.\d+\.\d+(?:[-.]?(?:a|b|rc|dev|post)\d*)?(?:[-.][0-9A-Za-z]+)*$"
)


@dataclass(frozen=True)
class CheckResult:
    """A single check outcome."""

    name: str
    status: str
    detail: str


def detect_root(explicit: str | None = None) -> Path:
    """Find the repository root from an explicit path or from this file."""

    if explicit is not None:
        return Path(explicit).expanduser().resolve()
    here = Path(__file__).resolve()
    for parent in [here.parent, *here.parents]:
        if (parent / "pyproject.toml").is_file() and (parent / "VERSION").is_file():
            return parent
    return Path.cwd().resolve()


def _version_text(root: Path) -> str:
    path = root / "VERSION"
    if not path.is_file():
        return ""
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    return next((line for line in lines if line and not line.startswith("#")), "")


def _python_env(root: Path) -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root / "src") + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _run_python(root: Path, code: str) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            [sys.executable, "-c", code],
            cwd=root,
            env=_python_env(root),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    return proc.returncode, proc.stdout.strip()


def _run_git(root: Path, args: list[str]) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    return proc.returncode, proc.stdout.strip()


def check_root(root: Path) -> CheckResult:
    ok = root.is_dir() and (root / "pyproject.toml").is_file() and (root / "src" / "lx_os").is_dir()
    return CheckResult(
        "root",
        PASS if ok else FAIL,
        f"Repository root: {root}" if ok else "Expected pyproject.toml and src/lx_os are missing",
    )


def check_version_file(root: Path) -> CheckResult:
    exists = (root / "VERSION").is_file()
    return CheckResult(
        "version_file",
        PASS if exists else FAIL,
        "VERSION file exists" if exists else "VERSION file is missing",
    )


def check_version_format(root: Path) -> CheckResult:
    value = _version_text(root)
    ok = bool(value) and bool(_VERSION_PATTERN.fullmatch(value))
    return CheckResult(
        "version_format",
        PASS if ok else FAIL,
        f"VERSION = {value!r}" if ok else f"Invalid or empty VERSION value: {value!r}",
    )


def _check_file(root: Path, name: str, relative: str) -> CheckResult:
    exists = (root / relative).is_file()
    return CheckResult(
        name,
        PASS if exists else FAIL,
        f"{relative} exists" if exists else f"{relative} is missing",
    )


def check_readme(root: Path) -> CheckResult:
    return _check_file(root, "readme", "README.md")


def check_pyproject(root: Path) -> CheckResult:
    return _check_file(root, "pyproject", "pyproject.toml")


def check_package_import(root: Path) -> CheckResult:
    code = "import lx_os, sys; print(lx_os.__file__)"
    rc, output = _run_python(root, code)
    ok = rc == 0 and bool(output)
    return CheckResult(
        "package_import",
        PASS if ok else FAIL,
        f"Imported lx_os from {output}" if ok else f"Failed to import lx_os: {output[:200]}",
    )


def check_version_consistency(root: Path) -> CheckResult:
    expected = _version_text(root)
    if not expected:
        return CheckResult("version_consistency", FAIL, "No VERSION value to compare")
    rc, actual = _run_python(
        root, "from lx_os.project_info import get_version; print(get_version())"
    )
    ok = rc == 0 and actual == expected
    detail = (
        f"VERSION and package metadata agree: {expected}"
        if ok
        else f"VERSION={expected!r}, package={actual!r} (rc={rc})"
    )
    return CheckResult("version_consistency", PASS if ok else FAIL, detail)


def check_required_docs(root: Path) -> CheckResult:
    missing = [doc for doc in REQUIRED_DOCS if not (root / doc).is_file()]
    return CheckResult(
        "required_docs",
        PASS if not missing else FAIL,
        f"{len(REQUIRED_DOCS)} required documents present"
        if not missing
        else f"Missing: {', '.join(missing)}",
    )


def check_git(root: Path) -> CheckResult:
    if not (root / ".git").exists():
        return CheckResult("git", WARN, "No .git directory detected (nothing to inspect)")
    # symbolic-ref works before the first commit; rev-parse covers detached HEAD.
    rc_branch, branch = _run_git(root, ["symbolic-ref", "--short", "HEAD"])
    if rc_branch != 0:
        rc_branch, branch = _run_git(root, ["rev-parse", "--short", "HEAD"])
    rc_status, status = _run_git(root, ["status", "--porcelain"])
    if rc_branch != 0 or rc_status != 0:
        return CheckResult("git", WARN, "Git repository detected but status could not be read")
    changes = len(status.splitlines())
    return CheckResult(
        "git",
        PASS,
        f"Branch {branch}, {changes} uncommitted change(s)",
    )


def check_ci(root: Path) -> CheckResult:
    return _check_file(root, "ci", ".github/workflows/ci.yml")


def check_tests(root: Path) -> CheckResult:
    missing = [name for name in REQUIRED_TESTS if not (root / name).is_file()]
    return CheckResult(
        "tests",
        PASS if not missing else FAIL,
        "Key test files present" if not missing else f"Missing: {', '.join(missing)}",
    )


def run_checks(root: Path) -> list[CheckResult]:
    """Run every check against *root* and return the ordered results."""

    return [
        check_root(root),
        check_version_file(root),
        check_version_format(root),
        check_readme(root),
        check_pyproject(root),
        check_package_import(root),
        check_version_consistency(root),
        check_required_docs(root),
        check_git(root),
        check_ci(root),
        check_tests(root),
    ]


def overall_status(results: list[CheckResult]) -> str:
    """Aggregate results using FAIL > WARN > PASS precedence."""

    statuses = {result.status for result in results}
    if FAIL in statuses:
        return FAIL
    if WARN in statuses:
        return WARN
    return PASS


def render_text(results: list[CheckResult], status: str) -> str:
    lines = [f"{result.status:<4} {result.name}: {result.detail}" for result in results]
    lines.append(f"Overall: {status}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="LX OS repository health check")
    parser.add_argument("--root", help="Repository root (auto-detected by default)")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON only")
    args = parser.parse_args(argv)

    root = detect_root(args.root)
    results = run_checks(root)
    status = overall_status(results)

    if args.json:
        payload = {
            "root": str(root),
            "status": status,
            "checks": [asdict(result) for result in results],
        }
        print(json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True))
    else:
        print(render_text(results, status))
    return 1 if status == FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
