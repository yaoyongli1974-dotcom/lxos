#!/usr/bin/env python3
"""Pre-upload secret leakage scan for build artifacts (LXOS-009 TASK-1).

The scanner walks every declared upload root recursively, including hidden
files, and refuses to pass when a key-like file, an obvious credential pattern
or the exact value of a protected environment secret is found.  It never logs
the secret itself.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
TRUSTED_SECRET_ENV = "LXOS_ATTESTATION_KEY"
# The scanner's own report lives inside an upload root and must not flag itself.
SELF_REPORT_NAME = "artifact-secret-scan.json"

SUSPICIOUS_NAME_RE = re.compile(
    r"(?i)(?:^|[._-])(?:attestation[._-]*)?(?:secret|credential|token|password|private[._-]?key|key|pem|p12|pfx|der)(?:[._-]|$)",
)
CREDENTIAL_VALUE_RE = re.compile(
    r"(?i)(?:secret|token|password|api[_-]?key|private[_-]?key|attestation[_-]?key)\s*[:=]\s*[\"']?[A-Za-z0-9_\-]{16,}",
)
PRIVATE_BLOCK_RE = re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----")
GH_PAT_RE = re.compile(r"(?:ghp_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{40,})")
AWS_KEY_RE = re.compile(r"AKIA[0-9A-Z]{16}")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _expand(paths: list[str], root: Path) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()
    for raw in paths:
        candidate = Path(raw)
        base = candidate if candidate.is_absolute() else root / candidate
        if base.is_dir():
            items: list[Path] = [item for item in base.rglob("*") if item.is_file()]
        elif any(char in raw for char in "*?[]"):
            items = [item for item in root.glob(raw) if item.is_file()]
        elif base.is_file():
            items = [base]
        else:
            items = []
        for item in items:
            try:
                resolved = item.resolve()
            except OSError:
                resolved = item
            if resolved not in seen:
                seen.add(resolved)
                found.append(item)
    return sorted(found, key=lambda item: str(item))


def scan_upload_paths(
    root: Path,
    paths: list[str],
    *,
    secret_value: str | None = None,
) -> dict[str, Any]:
    """Scan all declared upload paths; return a canonical report."""
    root = Path(root).resolve()
    findings: list[dict[str, str]] = []
    scanned: list[str] = []

    for item in _expand(paths, root):
        if item.name == SELF_REPORT_NAME:
            continue
        relative = item.relative_to(root).as_posix() if root in item.parents else str(item)
        try:
            if item.is_symlink():
                target = item.resolve()
                if root not in target.parents:
                    findings.append(
                        {
                            "path": relative,
                            "reason": "symlink escapes upload root",
                            "detail": "symlink target outside scanned root",
                        }
                    )
                    scanned.append(relative)
                    continue
            digest = _sha256_file(item)
            scanned.append(relative)
        except OSError as exc:
            findings.append(
                {"path": relative, "reason": "unreadable file", "detail": type(exc).__name__}
            )
            continue

        name_reason = (
            "suspicious key/secret filename" if SUSPICIOUS_NAME_RE.search(item.name) else ""
        )
        if name_reason:
            findings.append({"path": relative, "reason": name_reason, "detail": item.name})

        try:
            text = item.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        reasons: list[str] = []
        if secret_value and secret_value in text:
            reasons.append("protected secret value present in file content")
        for label, pattern in (
            ("credential assignment", CREDENTIAL_VALUE_RE),
            ("private key block", PRIVATE_BLOCK_RE),
            ("GitHub personal access token", GH_PAT_RE),
            ("AWS access key", AWS_KEY_RE),
        ):
            if pattern.search(text):
                reasons.append(label)
        for reason in reasons:
            findings.append({"path": relative, "reason": reason, "detail": f"sha256={digest}"})

    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "purpose": "block artifact upload when key material or credentials are present",
        "upload_roots": paths,
        "scanned_files": scanned,
        "findings": findings,
        "overall": "FAIL" if findings else "PASS",
    }
    report["report_sha256"] = hashlib.sha256(
        json.dumps(
            {key: value for key, value in report.items() if key != "report_sha256"},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("utf-8")
    ).hexdigest()
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--path", action="append", required=True, help="upload root to scan (repeatable)"
    )
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument(
        "--secret-env",
        default=TRUSTED_SECRET_ENV,
        help="environment variable holding the protected secret value (never printed)",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    secret = os.environ.get(args.secret_env) or None
    report = scan_upload_paths(root, args.path, secret_value=secret)
    output = args.output or root / "build" / "test" / "reports" / "artifact-secret-scan.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{output}: {report['overall']} ({len(report['findings'])} finding(s))")
    return 0 if report["overall"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
