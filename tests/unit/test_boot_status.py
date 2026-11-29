"""Unit tests for the honest boot-stage status model."""

from __future__ import annotations

import json
import subprocess
import sys
from io import StringIO
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[2] / "tools" / "boot_status.py"


def test_normalise_status_and_reject_invalid() -> None:
    from boot_status import BLOCKED, NOT_VERIFIED, normalise_status

    assert normalise_status("pass") == "PASS"
    assert normalise_status("NOT_TESTED") == NOT_VERIFIED
    assert normalise_status("PARTIAL") == NOT_VERIFIED
    assert normalise_status(" blocked ") == BLOCKED
    with pytest.raises(ValueError):
        normalise_status("SUCCESS")


def test_parse_record() -> None:
    from boot_status import parse_record

    record = parse_record("kernel_boot|PASS|Linux version 6.12 on ttyS0")
    assert record.name == "kernel_boot"
    assert record.status == "PASS"
    assert "Linux version" in record.detail
    with pytest.raises(ValueError):
        parse_record("kernel_boot|PASS")
    with pytest.raises(ValueError):
        parse_record("|PASS|detail")


def test_evaluate_does_not_turn_non_success_into_pass() -> None:
    from boot_status import (
        BLOCKED,
        FAIL,
        NOT_VERIFIED,
        PASS,
        TIMEOUT,
        Record,
        evaluate,
    )

    stages = ("qemu_process", "uefi_boot")
    passing = [Record("qemu_process", PASS, ""), Record("uefi_boot", PASS, "")]
    assert evaluate(passing, stages) == PASS
    assert evaluate([], stages) == NOT_VERIFIED
    assert evaluate([Record("qemu_process", PASS, "")], stages) == NOT_VERIFIED
    assert evaluate([Record("uefi_boot", BLOCKED, ""), *passing], stages) == BLOCKED
    assert evaluate([Record("bootloader", TIMEOUT, ""), *passing], stages) == TIMEOUT
    assert evaluate([Record("kernel", FAIL, ""), *passing], stages) == FAIL
    # A PASS record from an unrelated stage must not satisfy a required stage.
    assert evaluate([Record("qemu_process", FAIL, ""), *passing], stages) == FAIL
    # Optional NOT_VERIFIED items are reported but cannot turn required PASS into failure.
    assert evaluate([*passing, Record("desktop", NOT_VERIFIED, "")], stages) == PASS


def test_exit_code_mapping() -> None:
    from boot_status import exit_code

    assert exit_code("PASS") == 0
    assert exit_code("FAIL") == 1
    assert exit_code("BLOCKED") == 2
    assert exit_code("TIMEOUT") == 3
    for status in ("NOT_VERIFIED", "NOT_TESTED", "PARTIAL", "SKIP", "WARN"):
        assert exit_code(status) == 1
    with pytest.raises(ValueError):
        exit_code("MAYBE")


def test_scan_log_finds_evidence_and_failure() -> None:
    from boot_status import find_failure, scan_log

    log = StringIO(
        "OVMF: Tianocore DXE loaded\n"
        "GRUB loading\n"
        "Linux version 6.12.0-amd64 (debian-kernel@lists.debian.org)\n"
        "Reached target graphical interface.\n"
        "Kernel panic - not syncing\n"
    )
    evidence = scan_log(log)
    assert "Tianocore" in str(evidence["uefi_firmware"])
    assert "GRUB" in str(evidence["bootloader"])
    assert "Linux version 6.12" in str(evidence["kernel"])
    assert "Reached target" in str(evidence["live_system"])
    assert "panic" in str(find_failure(StringIO("Kernel panic - not syncing\n")))


def test_scan_log_matches_real_live_hostname_prompt() -> None:
    from boot_status import scan_log

    log = StringIO("Debian GNU/Linux 13 lxos-live ttyS0\nlxos-live login: _\n")
    evidence = scan_log(log)
    assert "lxos-live login:" in str(evidence["live_system"])


def test_evidence_records_are_independent() -> None:
    from boot_status import NOT_VERIFIED, PASS, TIMEOUT, evidence_records

    full = {
        "uefi_firmware": "OVMF firmware",
        "bootloader": "GRUB",
        "kernel": "Linux version 6.12",
        "live_system": "LXOS_LIVE_SYSTEM_READY",
    }
    records = evidence_records(full)
    assert {item.name: item.status for item in records} == {
        "uefi_boot": PASS,
        "bootloader": PASS,
        "kernel_boot": PASS,
        "live_system": PASS,
    }
    empty = evidence_records({name: None for name in full})
    assert all(item.status == NOT_VERIFIED for item in empty)
    timed_out = evidence_records({name: None for name in full}, timed_out=True)
    assert all(item.status == TIMEOUT for item in timed_out)


def test_cli_write_and_evidence(tmp_path: Path) -> None:
    report = tmp_path / "boot.json"
    proc = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "write",
            "--report",
            str(report),
            "--required",
            "qemu_process,bootloader",
            "--print-exit-code",
        ],
        input="qemu_process|PASS|alive\nbootloader|NOT_VERIFIED|no logs\n",
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "STATUS: NOT_VERIFIED" in proc.stdout
    document = json.loads(report.read_text(encoding="utf-8"))
    assert document["overall"] == "NOT_VERIFIED"
    assert document["exit_code"] == 1

    log = tmp_path / "serial.log"
    log.write_text("Linux version 6.12.0-amd64\n", encoding="utf-8")
    evidence = subprocess.run(
        [sys.executable, str(TOOL), "evidence", "--log", str(log)],
        text=True,
        capture_output=True,
        check=False,
    )
    assert evidence.returncode == 0
    assert "kernel_boot|PASS|" in evidence.stdout
    assert "live_system|NOT_VERIFIED|" in evidence.stdout
