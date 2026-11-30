#!/usr/bin/env python3
"""Pre-upload secret leakage scan for build artifacts (LXOS-009 TASK-1).

The scanner walks every declared upload root recursively, including hidden
files, and refuses to pass when a key-like file, an obvious credential pattern
or the exact value of a protected environment secret is found.  It never logs
the secret itself.

LXOS-010: only the exact report selected with ``--output`` is exempt from the
scan.  Files are checked both as raw bytes and as decoded text, and their
fingerprints are rechecked after the scan to detect replacement during the
scan.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
TRUSTED_SECRET_ENV = "LXOS_ATTESTATION_KEY"
SELF_REPORT_NAME = "artifact-secret-scan.json"

_CHUNK_SIZE = 1024 * 1024
_OVERLAP = 4096

SUSPICIOUS_NAME_RE = re.compile(
    r"(?i)(?:^|[._-])(?:attestation[._-]*)?(?:secret|credential|token|password|private[._-]?key|key|pem|p12|pfx|der)(?:[._-]|$)",
)
CREDENTIAL_VALUE_RE = re.compile(
    r"(?i)(?:secret|token|password|api[_-]?key|private[_-]?key|attestation[_-]?key)\s*[:=]\s*[\"']?[A-Za-z0-9_\-]{16,}",
)
PRIVATE_BLOCK_RE = re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |PGP )?PRIVATE KEY-----")
GH_PAT_RE = re.compile(r"(?:ghp_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{40,})")
AWS_KEY_RE = re.compile(r"AKIA[0-9A-Z]{16}")

_TEXT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("credential assignment", CREDENTIAL_VALUE_RE),
    ("private key block", PRIVATE_BLOCK_RE),
    ("GitHub personal access token", GH_PAT_RE),
    ("AWS access key", AWS_KEY_RE),
)


@dataclass(frozen=True)
class _Fingerprint:
    sha256: str
    size: int
    mtime_ns: int
    inode: int
    mode: int


def _byte_pattern(pattern: re.Pattern[str]) -> re.Pattern[bytes]:
    """Mirror a text pattern for byte scanning (all patterns are ASCII)."""
    return re.compile(pattern.pattern.encode("ascii"), pattern.flags & ~re.UNICODE)


_BYTE_PATTERNS: tuple[tuple[str, re.Pattern[bytes]], ...] = tuple(
    (label, _byte_pattern(pattern)) for label, pattern in _TEXT_PATTERNS
)


def _canonical_hash(report: dict[str, Any]) -> str:
    payload = {key: value for key, value in report.items() if key != "report_sha256"}
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
            "utf-8"
        )
    ).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _fingerprint(path: Path) -> _Fingerprint:
    info = path.stat()
    return _Fingerprint(
        sha256=_sha256_file(path),
        size=info.st_size,
        mtime_ns=info.st_mtime_ns,
        inode=info.st_ino,
        mode=info.st_mode,
    )


def _reasons_in(
    data: bytes, secret_text: str | None, secret_bytes: bytes, reasons: set[str]
) -> None:
    """Collect content findings from one chunk without ever storing the secret."""
    if secret_bytes and secret_bytes in data:
        reasons.add("protected secret value present in file content")
    for label, byte_pattern in _BYTE_PATTERNS:
        if byte_pattern.search(data):
            reasons.add(label)
    text = data.decode("utf-8", errors="replace")
    if secret_text and secret_text in text:
        reasons.add("protected secret value present in file content")
    for label, text_pattern in _TEXT_PATTERNS:
        if text_pattern.search(text):
            reasons.add(label)


def _scan_content(path: Path, secret_value: str | None) -> tuple[str, list[str]]:
    """Hash and inspect raw bytes (and decoded text) of a regular file."""
    secret_text = secret_value or None
    secret_bytes = secret_value.encode("utf-8") if secret_value else b""
    overlap = max(_OVERLAP, len(secret_bytes) + 16)
    carry = b""
    digest = hashlib.sha256()
    reasons: set[str] = set()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_CHUNK_SIZE), b""):
            digest.update(chunk)
            window = carry + chunk
            _reasons_in(window, secret_text, secret_bytes, reasons)
            carry = window[-overlap:]
    return digest.hexdigest(), sorted(reasons)


def _path_key(path: Path, root: Path) -> str:
    candidate = path if path.is_absolute() else root / path
    return os.path.abspath(str(candidate))


def _expand(paths: list[str], root: Path) -> tuple[list[Path], list[dict[str, str]]]:
    """List every declared upload entry, including hidden/nested/special ones."""
    findings: list[dict[str, str]] = []
    found: list[Path] = []
    seen: set[str] = set()

    def add(item: Path) -> None:
        key = os.path.abspath(str(item))
        if key not in seen:
            seen.add(key)
            found.append(item)

    for raw in paths:
        candidate = Path(raw)
        base = candidate if candidate.is_absolute() else root / candidate
        try:
            if base.is_symlink():
                add(base)
            elif base.is_dir():
                for item in base.rglob("*"):
                    add(item)
            elif any(char in raw for char in "*?[]"):
                for item in root.glob(raw):
                    if item.is_dir() and not item.is_symlink():
                        for nested in item.rglob("*"):
                            add(nested)
                    else:
                        add(item)
            elif base.exists():
                add(base)
            else:
                findings.append(
                    {"path": raw, "reason": "unreadable path", "detail": "missing upload path"}
                )
        except OSError as exc:
            findings.append(
                {"path": raw, "reason": "unreadable path", "detail": type(exc).__name__}
            )
    return sorted(found, key=lambda item: os.path.abspath(str(item))), findings


def scan_and_verify(
    root: Path,
    paths: list[str],
    *,
    secret_value: str | None = None,
    self_report: str | Path | None = None,
) -> dict[str, Any]:
    """Scan upload roots and recheck every scanned file's fingerprint."""
    root = Path(root).resolve()
    exempt = _path_key(Path(self_report), root) if self_report is not None else None
    findings: list[dict[str, str]] = []
    scanned: list[str] = []
    fingerprints: dict[str, tuple[Path, _Fingerprint]] = {}

    items, expand_findings = _expand(paths, root)
    findings.extend(expand_findings)

    for item in items:
        if exempt is not None and os.path.abspath(str(item)) == exempt:
            continue
        if exempt is not None and not item.is_symlink():
            try:
                # A symlink to the report is not the report itself: still scan it.
                if str(item.resolve()) == exempt:
                    continue
            except OSError:
                pass

        relative = item.relative_to(root).as_posix() if root in item.parents else str(item)

        if item.is_symlink():
            try:
                target = item.resolve()
            except OSError as exc:
                findings.append(
                    {"path": relative, "reason": "unreadable path", "detail": type(exc).__name__}
                )
                continue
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
            if target.is_dir():
                findings.append(
                    {
                        "path": relative,
                        "reason": "special or unsupported file type",
                        "detail": "symlink to directory",
                    }
                )
                scanned.append(relative)
                continue

        if item.is_dir() and not item.is_symlink():
            continue
        try:
            info = item.stat()
            if not stat.S_ISREG(info.st_mode):
                findings.append(
                    {
                        "path": relative,
                        "reason": "special or unsupported file type",
                        "detail": stat.filemode(info.st_mode),
                    }
                )
                scanned.append(relative)
                continue
            digest, reasons = _scan_content(item, secret_value)
        except OSError as exc:
            findings.append(
                {"path": relative, "reason": "unreadable file", "detail": type(exc).__name__}
            )
            continue

        scanned.append(relative)
        fingerprints[relative] = (
            item,
            _Fingerprint(digest, info.st_size, info.st_mtime_ns, info.st_ino, info.st_mode),
        )
        if SUSPICIOUS_NAME_RE.search(item.name):
            findings.append(
                {
                    "path": relative,
                    "reason": "suspicious key/secret filename",
                    "detail": item.name,
                }
            )
        for reason in reasons:
            findings.append({"path": relative, "reason": reason, "detail": f"sha256={digest}"})

    for relative, (path, expected) in fingerprints.items():
        try:
            actual = _fingerprint(path)
        except OSError as exc:
            findings.append(
                {
                    "path": relative,
                    "reason": "file replaced after scan",
                    "detail": f"verification failed: {type(exc).__name__}",
                }
            )
            continue
        if actual != expected:
            findings.append(
                {
                    "path": relative,
                    "reason": "file replaced after scan",
                    "detail": f"sha256={expected.sha256}",
                }
            )

    # A filename is attacker-controlled: never echo the protected value even if
    # it was embedded in a path rather than in file content.
    roots = list(paths)
    if secret_value:
        roots = [entry.replace(secret_value, "<redacted>") for entry in roots]
        scanned = [entry.replace(secret_value, "<redacted>") for entry in scanned]
        for finding in findings:
            finding["path"] = finding["path"].replace(secret_value, "<redacted>")
            finding["detail"] = finding["detail"].replace(secret_value, "<redacted>")

    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "purpose": "block artifact upload when key material or credentials are present",
        "upload_roots": roots,
        "scanned_files": scanned,
        "findings": findings,
        "overall": "FAIL" if findings else "PASS",
    }
    report["report_sha256"] = _canonical_hash(report)
    return report


def scan_upload_paths(
    root: Path,
    paths: list[str],
    *,
    secret_value: str | None = None,
    self_report: str | Path | None = None,
) -> dict[str, Any]:
    """Scan all declared upload paths; return a canonical report."""
    return scan_and_verify(root, paths, secret_value=secret_value, self_report=self_report)


def _error_report(paths: list[str], detail: str) -> dict[str, Any]:
    """Build a canonical FAIL report; detail must never contain the secret."""
    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "purpose": "block artifact upload when key material or credentials are present",
        "upload_roots": paths,
        "scanned_files": [],
        "findings": [{"path": "", "reason": "scanner error", "detail": detail}],
        "overall": "FAIL",
    }
    report["report_sha256"] = _canonical_hash(report)
    return report


def _write_report(output: Path, report: dict[str, Any]) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")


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
    paths: list[str] = args.path
    output = args.output or Path.cwd() / "build" / "test" / "reports" / SELF_REPORT_NAME

    try:
        root = args.root.resolve()
        output = args.output or root / "build" / "test" / "reports" / SELF_REPORT_NAME
        secret = os.environ.get(args.secret_env) or None
        report = scan_upload_paths(root, paths, secret_value=secret, self_report=output.resolve())
    except Exception as exc:
        # Only the exception type is reported: messages may contain the secret.
        report = _error_report(paths, type(exc).__name__)

    try:
        _write_report(output, report)
    except Exception as exc:
        report = _error_report(paths, f"write failed: {type(exc).__name__}")
        print(f"{output}: FAIL ({len(report['findings'])} finding(s))")
        print(f"scanner error: {type(exc).__name__}")
        return 1

    print(f"{output}: {report['overall']} ({len(report['findings'])} finding(s))")
    return 0 if report["overall"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
