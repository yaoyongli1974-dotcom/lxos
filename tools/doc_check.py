#!/usr/bin/env python3
"""Lightweight documentation consistency checks for LX OS.

These checks are intentionally simple: they validate that referenced files
exist, declared commands are real, versions agree, and the documented CI
contract matches the actual workflow. No documentation platform is required.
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

REQUIRED_FILES = (
    "README.md",
    "VERSION",
    "CHANGELOG.md",
    "SECURITY.md",
    "CONTRIBUTING.md",
    "CODE_OF_CONDUCT.md",
    "pyproject.toml",
    "Makefile",
    ".pre-commit-config.yaml",
    ".github/workflows/ci.yml",
    ".github/PULL_REQUEST_TEMPLATE.md",
    ".github/ISSUE_TEMPLATE/bug_report.yml",
    ".github/ISSUE_TEMPLATE/feature_request.yml",
    ".github/ISSUE_TEMPLATE/config.yml",
    ".opencode/rules/lx-os-development.md",
)

REQUIRED_MAKE_TARGETS = (
    "help",
    "install-dev",
    "lint",
    "format",
    "format-check",
    "typecheck",
    "test",
    "project-check",
    "doc-check",
    "build",
    "package-check",
    "check",
    "pre-commit",
)

MILESTONES = tuple(f"0.{number}" for number in range(1, 10)) + ("1.0",)
ALLOWED_ROADMAP_STATUSES = {"PLANNED", "IN PROGRESS", "COMPLETED", "BLOCKED"}

LINK_PATTERN = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
MAKE_TARGET_PATTERN = re.compile(r"^([A-Za-z][A-Za-z0-9_-]*):", re.MULTILINE)
DOC_MAKE_PATTERN = re.compile(r"\bmake\s+([a-z][a-z0-9-]*)")
STATUS_PATTERN = re.compile(r"\b(PLANNED|IN PROGRESS|COMPLETED|BLOCKED|DONE|UNKNOWN|TODO)\b")


@dataclass(frozen=True)
class CheckResult:
    """A single documentation check outcome."""

    name: str
    status: str
    detail: str


def _read(root: Path, relative: str) -> str | None:
    path = root / relative
    return path.read_text(encoding="utf-8") if path.is_file() else None


def check_required_files(root: Path) -> CheckResult:
    missing = [name for name in REQUIRED_FILES if not (root / name).is_file()]
    return CheckResult(
        "required_files",
        PASS if not missing else FAIL,
        "All required project files exist" if not missing else f"Missing: {', '.join(missing)}",
    )


def check_readme_links(root: Path) -> CheckResult:
    readme = _read(root, "README.md")
    if readme is None:
        return CheckResult("readme_links", FAIL, "README.md is missing")
    broken: list[str] = []
    for raw_target in LINK_PATTERN.findall(readme):
        target = raw_target.strip().split("#", maxsplit=1)[0]
        if not target or target.startswith(("http://", "https://", "mailto:", "data:")):
            continue
        if not (root / target).exists():
            broken.append(raw_target)
    return CheckResult(
        "readme_links",
        PASS if not broken else FAIL,
        "All local README links resolve" if not broken else f"Broken links: {', '.join(broken)}",
    )


def check_make_contract(root: Path) -> CheckResult:
    makefile = _read(root, "Makefile")
    if makefile is None:
        return CheckResult("make_contract", FAIL, "Makefile is missing")
    targets = set(MAKE_TARGET_PATTERN.findall(makefile))
    missing_targets = [name for name in REQUIRED_MAKE_TARGETS if name not in targets]
    documented: set[str] = set()
    for doc in (
        "README.md",
        "docs/development/DEVELOPMENT_ENVIRONMENT.md",
        "docs/development/QUALITY_GATES.md",
    ):
        text = _read(root, doc)
        if text is not None:
            documented.update(DOC_MAKE_PATTERN.findall(text))
    undocumented = sorted(documented - targets)
    if missing_targets or undocumented:
        detail = (
            f"Missing targets: {', '.join(missing_targets)}; "
            f"documented but absent: {', '.join(undocumented)}"
        )
        return CheckResult("make_contract", FAIL, detail)
    return CheckResult(
        "make_contract",
        PASS,
        f"{len(REQUIRED_MAKE_TARGETS)} required targets exist and documented commands are valid",
    )


def check_roadmap(root: Path) -> CheckResult:
    text = _read(root, "docs/product/ROADMAP.md")
    if text is None:
        return CheckResult("roadmap", FAIL, "ROADMAP.md is missing")
    missing = [milestone for milestone in MILESTONES if milestone not in text]
    invalid = sorted(set(STATUS_PATTERN.findall(text)) - ALLOWED_ROADMAP_STATUSES)
    if missing or invalid:
        return CheckResult(
            "roadmap",
            FAIL,
            f"Missing milestones: {', '.join(missing)}; invalid statuses: {', '.join(invalid)}",
        )
    return CheckResult("roadmap", PASS, "All milestones present with valid status labels")


def check_version_alignment(root: Path) -> CheckResult:
    pyproject = _read(root, "pyproject.toml")
    version_text = _version_text(root)
    if pyproject is None or not version_text:
        return CheckResult("version_alignment", FAIL, "pyproject.toml or VERSION is missing")
    if 'version = { file = ["VERSION"] }' not in pyproject:
        return CheckResult(
            "version_alignment", FAIL, "pyproject.toml must read the version from VERSION"
        )
    env = os.environ.copy()
    env["PYTHONPATH"] = str(root / "src") + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    try:
        proc = subprocess.run(
            [
                sys.executable,
                "-c",
                "from lx_os.project_info import get_version; print(get_version())",
            ],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return CheckResult("version_alignment", FAIL, f"Could not read package version: {exc}")
    actual = proc.stdout.strip()
    if proc.returncode != 0 or actual != version_text:
        return CheckResult(
            "version_alignment", FAIL, f"VERSION={version_text!r}, package={actual!r}"
        )
    return CheckResult(
        "version_alignment", PASS, f"Single version source confirmed: {version_text}"
    )


def _version_text(root: Path) -> str:
    text = _read(root, "VERSION")
    if text is None:
        return ""
    return next((line.strip() for line in text.splitlines() if line.strip()), "")


def check_ci_contract(root: Path) -> CheckResult:
    text = _read(root, ".github/workflows/ci.yml")
    if text is None:
        return CheckResult("ci_contract", FAIL, "ci.yml is missing")
    required = (
        "permissions:",
        "contents: read",
        "actions/checkout@",
        "actions/setup-python@",
        "make lint",
        "make format-check",
        "make typecheck",
        "make test",
        "make project-check",
        "make doc-check",
        "make build",
        "make package-check",
    )
    missing = [item for item in required if item not in text]
    if "continue-on-error: true" in text:
        missing.append("no continue-on-error")
    return CheckResult(
        "ci_contract",
        PASS if not missing else FAIL,
        "CI steps and least-privilege permissions present"
        if not missing
        else f"Missing or forbidden: {', '.join(missing)}",
    )


def check_technical_baseline(root: Path) -> CheckResult:
    text = _read(root, "docs/architecture/TECHNICAL_BASELINE.md")
    if text is None:
        return CheckResult("technical_baseline", FAIL, "TECHNICAL_BASELINE.md is missing")
    required = (
        "Debian Stable 13",
        "trixie",
        "amd64",
        "XFCE",
        "GTK4",
        "systemd",
        "Debian Live Build",
    )
    missing = [item for item in required if item not in text]
    return CheckResult(
        "technical_baseline",
        PASS if not missing else FAIL,
        "Documented baseline matches the selected technologies"
        if not missing
        else f"Missing baseline items: {', '.join(missing)}",
    )


def check_quality_gates(root: Path) -> CheckResult:
    text = _read(root, "docs/development/QUALITY_GATES.md")
    if text is None:
        return CheckResult("quality_gates", FAIL, "QUALITY_GATES.md is missing")
    if "ci.yml" not in text:
        return CheckResult("quality_gates", FAIL, "QUALITY_GATES.md does not reference ci.yml")
    return CheckResult("quality_gates", PASS, "Quality gates reference the CI workflow")


def run_doc_checks(root: Path) -> list[CheckResult]:
    """Run all documentation checks against *root*."""

    return [
        check_required_files(root),
        check_readme_links(root),
        check_make_contract(root),
        check_roadmap(root),
        check_version_alignment(root),
        check_ci_contract(root),
        check_technical_baseline(root),
        check_quality_gates(root),
    ]


def overall_status(results: list[CheckResult]) -> str:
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
    parser = argparse.ArgumentParser(description="LX OS documentation consistency check")
    parser.add_argument("--root", help="Repository root (defaults to current directory)")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON only")
    args = parser.parse_args(argv)

    root = Path(args.root).expanduser().resolve() if args.root else Path.cwd().resolve()
    results = run_doc_checks(root)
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
