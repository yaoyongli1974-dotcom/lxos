#!/usr/bin/env python3
"""Honest verification of GitHub Environment protection (LXOS-011 task 3).

The verifier only ever reads evidence: either a pre-captured GitHub API JSON
object (``--api-json``) or a single ``gh api`` call for the named environment.
It never prints or records the response body, reviewer identities, branch
patterns, tokens or any other sensitive configuration.  Missing evidence is
reported as NOT_VERIFIED, never as PASS.

A fully protected environment needs all of:

* a ``required_reviewers`` protection rule with at least one usable reviewer;
* a deployment branch policy protecting branches or explicitly allowing named
  branches/branch types;
* the current ref matching one of the explicitly allowed branch patterns;
* a workflow that references the verification-key secret only in the
  ``release-gate`` job, which declares the protected environment and does not
  swallow its own failures.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from lxos_meta import repo_root

SCHEMA_VERSION = 1
PASS = "PASS"
FAIL = "FAIL"
NOT_VERIFIED = "NOT_VERIFIED"

# The *name* of the secret is public and safe to look for in the workflow, but
# it is deliberately never written into a report (only generic details are).
VERIFY_KEY_NAME = "LXOS_ATTESTATION_VERIFY_KEY"
DEFAULT_ENVIRONMENT = "lxos-release-gate"
DEFAULT_WORKFLOW = ".github/workflows/iso-build.yml"
DEFAULT_OUTPUT = "build/test/reports/environment-protection-verification.json"

# Redacted labels: only the *kind* of credential is ever recorded, never its value.
DEDICATED_READ_CREDENTIAL = "dedicated-read-credential"
DEFAULT_GITHUB_TOKEN = "default-github-token"
_PERMISSION_SOURCES = frozenset({DEDICATED_READ_CREDENTIAL, DEFAULT_GITHUB_TOKEN})

# Fixed, safe api_status values and their equally fixed detail phrases.
_API_STATUSES = frozenset({"ok", "401", "403", "404", "timeout", "malformed", "unavailable"})
_API_ERROR_PHRASES = {
    "401": "GitHub API returned HTTP 401 for the environment",
    "403": "GitHub API returned HTTP 403 for the environment",
    "404": "GitHub API returned HTTP 404 for the environment",
    "timeout": "GitHub API request timed out",
    "malformed": "GitHub API response was missing or malformed",
    "unavailable": "GitHub API evidence unavailable",
}

_ERROR_KEYS = frozenset({"message", "documentation_url", "status", "error"})
_JOB_RE = re.compile(r"^  ([A-Za-z0-9][A-Za-z0-9_-]*):\s*(?:#.*)?$")
_BRANCH_KEYS = ("allowed_branches", "branches", "allowed_branch_names")
_TYPE_KEYS = ("allowed_branch_types", "branch_types", "allowed_ref_types")
_CHECK_NAMES = (
    "required_reviewers",
    "branch_policy",
    "current_branch_allowed",
    "verify_key_isolation",
    "gate_error_handling",
    "release_key_boundary",
)


def _canonical_hash(report: dict[str, Any]) -> str:
    """Hash the report canonically, excluding the hash field itself."""
    payload = {key: value for key, value in report.items() if key != "report_sha256"}
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
            "utf-8"
        )
    ).hexdigest()


def _check(name: str, status: str, detail: str) -> dict[str, str]:
    return {"name": name, "status": status, "detail": detail}


def _overall(checks: list[dict[str, str]]) -> str:
    statuses = {check["status"] for check in checks}
    if FAIL in statuses:
        return FAIL
    if NOT_VERIFIED in statuses or not checks:
        return NOT_VERIFIED
    return PASS


def _permission_source() -> str:
    """Return a redacted label for the credential used for API reads.

    A dedicated minimal-read token is preferred; its *value* is never placed
    in a report, a log line or a command-line argument.
    """
    if os.environ.get("GH_ENV_READ_TOKEN"):
        return DEDICATED_READ_CREDENTIAL
    return DEFAULT_GITHUB_TOKEN


def _finish(
    checks: list[dict[str, str]],
    ref: str,
    *,
    repo: str | None = None,
    environment: str | None = None,
    workflow: str | None = None,
    commit: str | None = None,
    run_id: str | None = None,
    run_attempt: str | None = None,
    api_permission_source: str | None = None,
    api_status: str | None = None,
) -> dict[str, Any]:
    """Build the canonical report.

    The context fields bind the report to a specific repository, environment,
    workflow and run.  They are deliberately limited to public identifiers:
    no API payload, reviewer identity, token or raw error is ever recorded.
    """
    source = (
        api_permission_source
        if api_permission_source in _PERMISSION_SOURCES
        else _permission_source()
    )
    status = api_status if api_status in _API_STATUSES else "unavailable"
    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "purpose": "read-only GitHub environment protection verification (no evidence, no PASS)",
        "ref": str(ref),
        "repo": "" if repo is None else str(repo),
        "environment": "" if environment is None else str(environment),
        "workflow": "" if workflow is None else str(workflow),
        "commit": "" if commit is None else str(commit),
        "run_id": "" if run_id is None else str(run_id),
        "run_attempt": "" if run_attempt is None else str(run_attempt),
        "api_permission_source": source,
        "api_status": status,
        "checks": checks,
        "overall": _overall(checks),
    }
    report["report_sha256"] = _canonical_hash(report)
    return report


def _environment_object(document: dict[str, Any] | None) -> dict[str, Any] | None:
    """Return the environment object, or None for absent/error-only payloads."""
    if not isinstance(document, dict) or not document:
        return None
    wrapped = document.get("environment")
    if isinstance(wrapped, dict):
        document = wrapped
    if not document or set(document).issubset(_ERROR_KEYS):
        return None
    if not any(key in document for key in ("name", "protection_rules", "deployment_branch_policy")):
        return None
    return document


def _classify_error_status(api_error: str | None) -> str:
    """Map a classified error phrase to a fixed api_status value.

    Only a small vocabulary of fixed phrases is ever interpreted; the raw
    stderr/JSON is never recorded, echoed or used as a report value.
    """
    text = api_error or ""
    if re.search(r"\b401\b", text):
        return "401"
    if re.search(r"\b403\b", text):
        return "403"
    if re.search(r"\b404\b", text):
        return "404"
    if re.search(r"timeout|timed[ -]?out|time[ -]?out|could not be completed", text, re.IGNORECASE):
        return "timeout"
    if re.search(
        r"malformed|not valid json|invalid json|not an object|unreadable or invalid",
        text,
        re.IGNORECASE,
    ):
        return "malformed"
    return "unavailable"


def _api_error_detail(api_error: str | None) -> str:
    """Map an API error to a fixed phrase; the raw error is never recorded."""
    return _API_ERROR_PHRASES[_classify_error_status(api_error)]


def _api_status(api_error: str | None, has_environment: bool) -> str:
    """Return the fixed api_status describing this verification run."""
    if api_error:
        return _classify_error_status(api_error)
    return "ok" if has_environment else "unavailable"


def _has_reviewer_identity(entry: Any) -> bool:
    """A usable reviewer must be a dict carrying a real id or login.

    Anonymous, empty or non-dict entries never satisfy the reviewer rule.
    """
    if not isinstance(entry, dict):
        return False
    identifier = entry.get("id")
    if identifier is not None and str(identifier).strip():
        return True
    login = entry.get("login")
    return isinstance(login, str) and bool(login.strip())


def _named_strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        found: list[str] = []
        for item in value:
            if isinstance(item, str) and item.strip():
                found.append(item.strip())
            elif (
                isinstance(item, dict)
                and isinstance(item.get("name"), str)
                and item["name"].strip()
            ):
                found.append(item["name"].strip())
        return found
    return []


def _allowed_branches(policy: dict[str, Any]) -> list[str]:
    for key in _BRANCH_KEYS:
        found = _named_strings(policy.get(key))
        if found:
            return found
    custom = policy.get("custom")
    if isinstance(custom, dict):
        return _allowed_branches(custom)
    policies = policy.get("branch_policies")
    if isinstance(policies, list):
        return [
            str(item.get("name"))
            for item in policies
            if isinstance(item, dict) and isinstance(item.get("name"), str) and item["name"].strip()
        ]
    return []


def _allowed_types(policy: dict[str, Any]) -> list[str]:
    for key in _TYPE_KEYS:
        found = _named_strings(policy.get(key))
        if found:
            return found
    custom = policy.get("custom")
    if isinstance(custom, dict):
        return _allowed_types(custom)
    return []


def _branch_matches(ref: str, pattern: str) -> bool:
    candidates = (ref, ref.removeprefix("refs/heads/"))
    wanted = (pattern, pattern.removeprefix("refs/heads/"))
    return any(
        candidate == target or fnmatch.fnmatchcase(candidate, target)
        for candidate in candidates
        for target in wanted
    )


def _strip_comment(line: str) -> str:
    """Remove a YAML comment without touching ``#`` inside quoted values."""
    quote: str | None = None
    for index, char in enumerate(line):
        if quote:
            if char == quote:
                quote = None
        elif char in ('"', "'"):
            quote = char
        elif char == "#" and (index == 0 or line[index - 1].isspace()):
            return line[:index]
    return line


def _job_blocks(workflow_text: str) -> dict[str, str]:
    """Extract top-level ``jobs:`` blocks using simple indentation checks."""
    lines = [_strip_comment(line) for line in workflow_text.splitlines()]
    start = next(
        (index + 1 for index, line in enumerate(lines) if line.rstrip() == "jobs:"),
        0,
    )
    end = len(lines)
    for index in range(start, len(lines)):
        line = lines[index]
        if line.strip() and not line[0].isspace():
            end = index
            break
    region = lines[start:end]
    matches = [
        (match.group(1), index)
        for index, line in enumerate(region)
        if (match := _JOB_RE.match(line))
    ]
    blocks: dict[str, str] = {}
    for position, (name, begin) in enumerate(matches):
        stop = matches[position + 1][1] if position + 1 < len(matches) else len(region)
        blocks[name] = "\n".join(region[begin:stop])
    return blocks


def _declares_environment(block: str, environment: str) -> bool:
    lines = block.splitlines()
    for index, line in enumerate(lines):
        match = re.match(r"^\s*environment:\s*(.*)$", line)
        if not match:
            continue
        inline = match.group(1).strip().strip("\"'")
        if inline == environment:
            return True
        if inline not in ("", "|", ">"):
            continue
        base_indent = len(line) - len(line.lstrip())
        for following in lines[index + 1 :]:
            if not following.strip():
                continue
            indent = len(following) - len(following.lstrip())
            if indent <= base_indent:
                break
            nested = re.match(r"^\s*name:\s*(.*)$", following)
            if nested and nested.group(1).strip().strip("\"'") == environment:
                return True
    return False


def _release_key_boundary(block: str) -> dict[str, str]:
    """Check env verification happens before any use of the verify key."""
    if not block:
        return _check("release_key_boundary", NOT_VERIFIED, "release-gate job not found")
    if VERIFY_KEY_NAME not in block:
        return _check(
            "release_key_boundary",
            NOT_VERIFIED,
            "release-gate job does not reference the verification secret",
        )
    lines = block.splitlines()
    starts = [
        index for index, line in enumerate(lines) if re.match(r"^\s+-\s+(?:name|uses|run):", line)
    ]
    if not starts:
        starts = [0]
    steps: list[str] = []
    for position, begin in enumerate(starts):
        finish = starts[position + 1] if position + 1 < len(starts) else len(lines)
        steps.append("\n".join(lines[begin:finish]))
    key_steps = [index for index, step in enumerate(steps) if VERIFY_KEY_NAME in step]
    if not key_steps:
        return _check(
            "release_key_boundary",
            NOT_VERIFIED,
            "no step in release-gate uses the verification secret",
        )
    verifier_steps = [
        index for index, step in enumerate(steps) if "environment_protection_verify.py" in step
    ]
    if not verifier_steps:
        return _check(
            "release_key_boundary",
            FAIL,
            "no environment-protection verification step runs before key use",
        )
    first_key = min(key_steps)
    if min(verifier_steps) >= first_key:
        return _check(
            "release_key_boundary",
            FAIL,
            "verification key is used before environment protection is verified",
        )
    hygiene = ("$RUNNER_TEMP", "umask", "trap", "chmod 600")
    missing = [item for item in hygiene if item not in block]
    if missing:
        return _check(
            "release_key_boundary",
            FAIL,
            "verification key temp-file hygiene missing: " + ", ".join(missing),
        )
    return _check(
        "release_key_boundary",
        PASS,
        "environment protection verified before key use; key uses isolated, "
        "minimal-permission temp file with cleanup",
    )


def _workflow_checks(workflow_text: str) -> list[dict[str, str]]:
    blocks = _job_blocks(workflow_text)
    build = blocks.get("build-iso", "")
    gate = blocks.get("release-gate", "")
    isolation_problems: list[str] = []
    if not build:
        isolation_problems.append("build-iso job not found")
    elif VERIFY_KEY_NAME in build:
        isolation_problems.append("verification-key secret referenced in build-iso job")
    if not gate:
        isolation_problems.append("release-gate job not found")
    else:
        if VERIFY_KEY_NAME not in gate:
            isolation_problems.append("release-gate job does not reference the verification secret")
        if not _declares_environment(gate, DEFAULT_ENVIRONMENT):
            isolation_problems.append("release-gate job does not declare the protected environment")
    isolation = (
        _check(
            "verify_key_isolation",
            FAIL,
            "; ".join(isolation_problems),
        )
        if isolation_problems
        else _check(
            "verify_key_isolation",
            PASS,
            "verification-key secret is isolated in the protected release-gate job",
        )
    )

    if not gate:
        error_handling = _check("gate_error_handling", FAIL, "release-gate job not found")
    elif re.search(
        r"^\s*continue-on-error:\s*(?:true|[\"']true[\"'])\s*$", gate, re.MULTILINE
    ) or re.search(r"\|\|\s*true\b", gate):
        error_handling = _check(
            "gate_error_handling", FAIL, "release-gate job can swallow failures"
        )
    else:
        error_handling = _check(
            "gate_error_handling", PASS, "release-gate job does not swallow failures"
        )
    return [isolation, error_handling, _release_key_boundary(gate)]


def verify_environment(
    document: dict[str, Any] | None,
    workflow_text: str,
    *,
    ref: str,
    api_error: str | None = None,
    repo: str | None = None,
    environment: str = DEFAULT_ENVIRONMENT,
    commit: str | None = None,
    run_id: str | None = None,
    run_attempt: str | None = None,
    workflow_path: str | Path | None = None,
    api_permission_source: str | None = None,
    api_status: str | None = None,
) -> dict[str, Any]:
    """Verify environment protection evidence; return a canonical report.

    ``document`` is the environment API payload or ``None``.  ``api_error`` is
    a *classified* error phrase (never raw stderr).  No evidence produces
    NOT_VERIFIED checks, never PASS.

    The optional context arguments bind the report to the repository,
    environment, workflow text and run being verified.  Only public
    identifiers are recorded; secrets and reviewer identities never are.
    """
    bindings: dict[str, str | None] = {
        "repo": repo,
        "environment": environment,
        "workflow": None if workflow_path is None else str(workflow_path),
        "commit": commit,
        "run_id": run_id,
        "run_attempt": run_attempt,
        "api_permission_source": api_permission_source,
        "api_status": api_status,
    }
    environment_object = None if api_error else _environment_object(document)
    # A classified API problem is always NOT_VERIFIED (never PASS, never FAIL):
    # it is a missing-evidence/platform blocker, not a protection verdict.
    status = (
        api_status
        if api_status in _API_STATUSES
        else _api_status(api_error, environment_object is not None)
    )
    bindings["api_status"] = status
    if environment_object is None:
        checks = [
            _check(
                "environment_api",
                NOT_VERIFIED,
                _api_error_detail(api_error)
                if api_error
                else "environment object absent from API evidence",
            )
        ]
        checks.extend(
            _check(name, NOT_VERIFIED, "environment API evidence unavailable")
            for name in _CHECK_NAMES
        )
        return _finish(checks, ref, **bindings)

    checks = [
        _check(
            "environment_api",
            PASS,
            "environment object present; raw API configuration is not recorded",
        )
    ]

    reviewers: list[dict[str, Any]] = []
    rules = environment_object.get("protection_rules")
    if isinstance(rules, list):
        for rule in rules:
            if (
                not isinstance(rule, dict)
                or str(rule.get("type", "")).lower() != "required_reviewers"
            ):
                continue
            entries = rule.get("reviewers")
            if isinstance(entries, list):
                reviewers.extend(entry for entry in entries if _has_reviewer_identity(entry))
    checks.append(
        _check(
            "required_reviewers",
            PASS if reviewers else NOT_VERIFIED,
            f"{len(reviewers)} usable required reviewer(s) configured",
        )
    )

    policy_value = environment_object.get("deployment_branch_policy")
    policy = policy_value if isinstance(policy_value, dict) else {}
    branches = _allowed_branches(policy) or _named_strings(
        environment_object.get("allowed_branches")
    )
    types = _allowed_types(policy) or _named_strings(environment_object.get("allowed_branch_types"))
    protected = policy.get("protected_branches") is True
    custom = policy.get("custom_branch_policies") is True or policy.get("custom") is True
    policy_ok = protected or (custom and bool(branches or types))
    checks.append(
        _check(
            "branch_policy",
            PASS if policy_ok else NOT_VERIFIED,
            "deployment branch policy protects branches or declares an explicit custom policy"
            if policy_ok
            else "no explicit protected-branch or custom deployment branch policy",
        )
    )

    if not branches:
        branch_check = _check(
            "current_branch_allowed", NOT_VERIFIED, "no explicit allowed branch patterns"
        )
    else:
        matched = sum(1 for pattern in branches if _branch_matches(str(ref), pattern))
        branch_check = _check(
            "current_branch_allowed",
            PASS if matched else FAIL,
            f"current ref matches {matched} of {len(branches)} allowed branch pattern(s)",
        )
    checks.append(branch_check)
    checks.extend(_workflow_checks(workflow_text))
    return _finish(checks, ref, **bindings)


def _read_api_json(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "local API JSON unreadable or invalid"
    if not isinstance(document, dict):
        return None, "local API JSON is not an object"
    return document, None


def _fetch_gh_environment(repo: str, environment: str) -> tuple[dict[str, Any] | None, str | None]:
    """Fetch one environment via gh; return only classified errors, never raw output."""
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
        return None, "invalid repository argument"
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", environment):
        return None, "invalid environment argument"
    command = ["gh", "api", f"repos/{repo}/environments/{environment}"]
    # Prefer a dedicated minimal-read credential.  It travels only through the
    # child process environment: never through argv, stdout, stderr or a report.
    child_env = os.environ.copy()
    dedicated_token = os.environ.get("GH_ENV_READ_TOKEN")
    if dedicated_token:
        child_env["GH_TOKEN"] = dedicated_token
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, check=False, timeout=30, env=child_env
        )
    except subprocess.TimeoutExpired:
        return None, "GitHub API request timed out"
    except OSError:
        return None, "GitHub API request could not be completed"
    if result.returncode != 0:
        # stderr/stdout may contain credentials in an error message: classify only.
        if re.search(r"\b404\b", result.stderr):
            return None, "HTTP 404 Not Found"
        if re.search(r"\b403\b", result.stderr):
            return None, "HTTP 403 Forbidden"
        if re.search(r"\b401\b", result.stderr):
            return None, "HTTP 401 Unauthorized"
        return None, f"GitHub API request failed (exit {result.returncode})"
    try:
        document = json.loads(result.stdout)
    except ValueError:
        return None, "GitHub API response was not valid JSON"
    if not isinstance(document, dict):
        return None, "GitHub API response was not an object"
    return document, None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo",
        default=os.environ.get("GITHUB_REPOSITORY", ""),
        help="OWNER/REPO used for the gh api call",
    )
    parser.add_argument("--environment", default=DEFAULT_ENVIRONMENT, help="environment name")
    parser.add_argument(
        "--ref",
        default=os.environ.get("GITHUB_REF_NAME", ""),
        help="current ref to check against allowed branches",
    )
    parser.add_argument(
        "--commit",
        default=os.environ.get("GITHUB_SHA", ""),
        help="commit SHA this verification is bound to (GITHUB_SHA)",
    )
    parser.add_argument(
        "--run-id",
        default=os.environ.get("GITHUB_RUN_ID", ""),
        help="workflow run id this verification is bound to (GITHUB_RUN_ID)",
    )
    parser.add_argument(
        "--run-attempt",
        default=os.environ.get("GITHUB_RUN_ATTEMPT", ""),
        help="workflow run attempt this verification is bound to (GITHUB_RUN_ATTEMPT)",
    )
    parser.add_argument("--api-json", type=Path, default=None, help="pre-captured GH API JSON")
    parser.add_argument("--workflow", type=Path, default=None, help="workflow file to inspect")
    parser.add_argument("--output", type=Path, default=None, help="canonical report path")
    args = parser.parse_args(argv)

    try:
        root = repo_root()
    except Exception:
        root = Path.cwd()
    workflow_path = args.workflow or root / DEFAULT_WORKFLOW
    output = args.output or root / DEFAULT_OUTPUT

    if args.api_json is not None:
        document, api_error = _read_api_json(args.api_json)
    else:
        document, api_error = _fetch_gh_environment(args.repo, args.environment)

    try:
        workflow_text = workflow_path.read_text(encoding="utf-8")
    except OSError:
        workflow_text = ""
    report = verify_environment(
        document,
        workflow_text,
        ref=args.ref,
        api_error=api_error,
        repo=args.repo,
        environment=args.environment,
        workflow_path=str(workflow_path),
        commit=args.commit,
        run_id=args.run_id,
        run_attempt=args.run_attempt,
        api_permission_source=_permission_source(),
    )

    try:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    except OSError:
        print(f"{output}: FAIL (could not write report)")
        return 1
    print(f"{output}: {report['overall']}")
    return 0 if report["overall"] == PASS else 1


if __name__ == "__main__":
    raise SystemExit(main())
