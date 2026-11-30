#!/usr/bin/env python3
"""Honest boot-stage status model and evidence parsing for LX OS QEMU tests.

This module deliberately separates *process creation* from *firmware boot*,
*bootloader*, *kernel boot* and *live system* evidence. A process that merely
exists never proves that any later stage succeeded.

Status semantics:
  PASS          real evidence for this stage exists
  FAIL          explicit failure evidence exists
  BLOCKED       environment/dependency is missing; the stage cannot run
  TIMEOUT       the stage did not produce evidence within the deadline
  SKIP          intentionally skipped under an explicit condition
  WARN          risk observed, but success/failure cannot be decided
  NOT_VERIFIED  no reliable evidence was collected (never a success)
  INVALID_EVIDENCE  evidence is corrupt, tampered or bound to another identity

Only PASS is a success. Every other status is reported honestly and makes the
overall result non-PASS.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

PASS = "PASS"
FAIL = "FAIL"
BLOCKED = "BLOCKED"
TIMEOUT = "TIMEOUT"
SKIP = "SKIP"
WARN = "WARN"
NOT_VERIFIED = "NOT_VERIFIED"
INVALID_EVIDENCE = "INVALID_EVIDENCE"

VALID_STATUSES = frozenset(
    {PASS, FAIL, BLOCKED, TIMEOUT, SKIP, WARN, NOT_VERIFIED, INVALID_EVIDENCE}
)
# Backward-compatible spellings from older scripts; normalised on input.
STATUS_ALIASES = {"NOT_TESTED": NOT_VERIFIED, "PARTIAL": NOT_VERIFIED}

REQUIRED_BOOT_STAGES = (
    "qemu_process",
    "uefi_boot",
    "bootloader",
    "kernel_boot",
    "live_system",
)

# Evidence is matched per line; the first matching line is recorded so that a
# report can be audited against the original log.
_EVIDENCE_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "uefi_firmware": (
        re.compile(r"OVMF|Tianocore|EDK II|UEFI", re.IGNORECASE),
        re.compile(r"\bSEC\b.*\bPEI\b|\bPEI\b.*\bDXE\b|\bDXE\b", re.IGNORECASE),
    ),
    "bootloader": (
        re.compile(r"\bGRUB\b|grubx64|isolinux|syslinux", re.IGNORECASE),
        re.compile(r"Booting ['\"]?/live/vmlinuz", re.IGNORECASE),
    ),
    "kernel": (
        re.compile(r"Linux version \d"),
        re.compile(r"Kernel command line:"),
        re.compile(r"Booting Linux on physical CPU"),
    ),
    "live_system": (
        re.compile(r"LXOS_LIVE_SYSTEM_READY"),
        re.compile(r"Reached target.*(graphical|multi-user)", re.IGNORECASE),
        re.compile(r"lxos(?:-live)? login:", re.IGNORECASE),
    ),
}
_FAILURE_PATTERNS = (
    re.compile(r"Kernel panic|Kernel Panic|FATAL:|Unable to mount root", re.IGNORECASE),
)


class BootStatusError(ValueError):
    """Raised when an invalid status or record is supplied."""


@dataclass(frozen=True)
class Record:
    """One auditable check result."""

    name: str
    status: str
    detail: str


def normalise_status(raw: str) -> str:
    """Validate and normalise a status string."""
    status = STATUS_ALIASES.get(raw.strip().upper(), raw.strip().upper())
    if status not in VALID_STATUSES:
        raise BootStatusError(f"invalid status: {raw!r}")
    return status


def parse_record(line: str) -> Record:
    """Parse a ``name|status|detail`` line emitted by shell test scripts."""
    parts = line.split("|", 2)
    if len(parts) != 3:
        raise BootStatusError(f"malformed record line: {line!r}")
    name, raw_status, detail = parts
    if not name.strip():
        raise BootStatusError("record name must not be empty")
    return Record(name.strip(), normalise_status(raw_status), detail.strip())


def evaluate(records: Iterable[Record], required: Iterable[str] = ()) -> str:
    """Compute an honest overall status.

    FAIL/TIMEOUT/BLOCKED anywhere are decisive failures. Optional checks that
    are merely NOT_VERIFIED/WARN/SKIP are reported per item but do not spoil a
    result whose *required* stages all have real PASS evidence. A required
    stage that is missing or non-PASS is never treated as success.
    """
    items = tuple(records)
    if not items:
        return NOT_VERIFIED
    for candidate in (FAIL, INVALID_EVIDENCE, TIMEOUT, BLOCKED):
        if any(item.status == candidate for item in items):
            return candidate
    required_names = tuple(required)
    for candidate in (WARN, NOT_VERIFIED, SKIP):
        if any(item.status == candidate and item.name in required_names for item in items):
            return candidate
    for name in required_names:
        if not any(item.name == name and item.status == PASS for item in items):
            return NOT_VERIFIED
    return PASS


def exit_code(status: str) -> int:
    """Map an overall status to the unified test exit code."""
    normalised = normalise_status(status)
    return {
        PASS: 0,
        FAIL: 1,
        BLOCKED: 2,
        TIMEOUT: 3,
        INVALID_EVIDENCE: 2,
        NOT_VERIFIED: 1,
        SKIP: 1,
        WARN: 1,
    }[normalised]


def scan_log(handle: TextIO) -> dict[str, str | None]:
    """Return the first matching log line for each evidence category."""
    found: dict[str, str | None] = {name: None for name in _EVIDENCE_PATTERNS}
    for raw_line in handle:
        line = raw_line.rstrip("\n")
        for name, patterns in _EVIDENCE_PATTERNS.items():
            if found[name] is None and any(pattern.search(line) for pattern in patterns):
                found[name] = line
    return found


def find_failure(handle: TextIO) -> str | None:
    """Return the first explicit failure line, if any."""
    for raw_line in handle:
        line = raw_line.rstrip("\n")
        if any(pattern.search(line) for pattern in _FAILURE_PATTERNS):
            return line
    return None


def scan_files(paths: Iterable[Path]) -> dict[str, str | None]:
    """Scan readable log files in order, keeping the first evidence per category."""
    combined: dict[str, str | None] = {name: None for name in _EVIDENCE_PATTERNS}
    for path in paths:
        if not path.is_file():
            continue
        try:
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                partial = scan_log(handle)
        except OSError:
            continue
        for name, value in partial.items():
            if combined[name] is None and value is not None:
                combined[name] = value
    return combined


def find_failure_in_files(paths: Iterable[Path]) -> str | None:
    """Scan logs in order for an explicit boot failure line."""
    for path in paths:
        if not path.is_file():
            continue
        try:
            with path.open("r", encoding="utf-8", errors="replace") as handle:
                failure = find_failure(handle)
        except OSError:
            continue
        if failure is not None:
            return failure
    return None


def evidence_records(
    evidence: dict[str, str | None],
    *,
    failure: str | None = None,
    timed_out: bool = False,
    sources: Iterable[Path] = (),
) -> list[Record]:
    """Convert raw evidence into independently recorded boot stages."""
    source_names = ", ".join(path.name for path in sources) or "no logs"
    missing_status = TIMEOUT if timed_out else NOT_VERIFIED
    missing_detail = (
        f"deadline expired without evidence in {source_names}"
        if timed_out
        else f"no reliable evidence in {source_names}"
    )

    uefi = evidence.get("uefi_firmware")
    if uefi:
        uefi_record = Record(
            "uefi_boot", PASS, f"firmware evidence in {source_names}: {uefi[:160]}"
        )
    else:
        uefi_record = Record("uefi_boot", missing_status, f"UEFI stage {missing_detail}")

    bootloader_evidence = evidence.get("bootloader")
    if bootloader_evidence:
        bootloader_record = Record(
            "bootloader",
            PASS,
            f"bootloader evidence in {source_names}: {bootloader_evidence[:160]}",
        )
    else:
        bootloader_record = Record(
            "bootloader", missing_status, f"bootloader stage {missing_detail}"
        )

    if failure is not None:
        kernel_record = Record("kernel_boot", FAIL, f"explicit failure in log: {failure[:160]}")
        live_record = Record(
            "live_system", FAIL, "live system cannot be reached after boot failure"
        )
    else:
        kernel_evidence = evidence.get("kernel")
        if kernel_evidence:
            kernel_record = Record(
                "kernel_boot", PASS, f"kernel evidence in {source_names}: {kernel_evidence[:160]}"
            )
        else:
            kernel_record = Record("kernel_boot", missing_status, f"kernel stage {missing_detail}")
        live_evidence = evidence.get("live_system")
        if live_evidence:
            live_record = Record(
                "live_system", PASS, f"live evidence in {source_names}: {live_evidence[:160]}"
            )
        else:
            live_record = Record("live_system", missing_status, f"live stage {missing_detail}")
    return [uefi_record, bootloader_record, kernel_record, live_record]


def build_document(records: list[Record], required: Iterable[str]) -> dict[str, object]:
    """Create the structured report document written by test scripts."""
    overall = evaluate(records, required)
    return {
        "generated_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "checks": [{"name": r.name, "status": r.status, "detail": r.detail} for r in records],
        "required_stages": list(required),
        "overall": overall,
        "exit_code": exit_code(overall),
        "status_model": (
            "PASS is the only success; BLOCKED/TIMEOUT/SKIP/WARN/NOT_VERIFIED never pass"
        ),
    }


def write_report(path: Path, records: list[Record], required: Iterable[str]) -> dict[str, object]:
    """Write a JSON boot report atomically enough for test consumers."""
    document = build_document(records, required)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return document


def _write_command(args: argparse.Namespace) -> int:
    try:
        records = [parse_record(line) for line in sys.stdin.read().splitlines() if line.strip()]
        required = tuple(name.strip() for name in args.required.split(",") if name.strip())
        document = write_report(Path(args.report), records, required)
    except (BootStatusError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 5
    print(f"STATUS: {document['overall']}")
    if args.print_exit_code:
        print(document["exit_code"])
    return 0


def _evidence_command(args: argparse.Namespace) -> int:
    paths = [Path(args.log)] if args.log else []
    if args.debugcon:
        paths.append(Path(args.debugcon))
    try:
        evidence = scan_files(paths)
        failure = find_failure_in_files(paths)
        records = evidence_records(
            evidence, failure=failure, timed_out=args.timed_out, sources=paths
        )
    except OSError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 5
    for record in records:
        print(f"{record.name}|{record.status}|{record.detail}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    write = sub.add_parser("write", help="write a boot report from name|status|detail lines")
    write.add_argument("--report", required=True)
    write.add_argument("--required", default=",".join(REQUIRED_BOOT_STAGES))
    write.add_argument("--print-exit-code", action="store_true")
    write.set_defaults(handler=_write_command)

    evidence = sub.add_parser("evidence", help="emit boot evidence as record lines")
    evidence.add_argument("--log", help="serial console log")
    evidence.add_argument("--debugcon", help="OVMF debug console log")
    evidence.add_argument("--timed-out", action="store_true")
    evidence.set_defaults(handler=_evidence_command)

    args = parser.parse_args(argv)
    return int(args.handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
