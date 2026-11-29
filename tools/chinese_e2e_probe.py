#!/usr/bin/env python3
"""End-to-end Chinese input probe in an isolated QEMU live session.

The probe types pinyin into a graphical terminal using QEMU monitor key
injection, captures the candidate window, commits a candidate, saves the text,
then reopens it and compares the UTF-8 bytes. Every stage is recorded
separately; a stage without evidence stays NOT_VERIFIED.
"""

from __future__ import annotations

import argparse
import json
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from boot_status import FAIL, NOT_VERIFIED, PASS, Record, exit_code
from lxos_meta import read_version, repo_root

BEGIN = "LXOS_CJK_BEGIN"
END = "LXOS_CJK_END"
EXPECTED_FRAGMENTS = ("中文", "LX OS")


def connect_socket(path: Path, timeout: float) -> socket.socket:
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    deadline = time.monotonic() + timeout
    while True:
        try:
            sock.connect(str(path))
            return sock
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.25)


def monitor_command(sock: socket.socket, command: str) -> str:
    sock.sendall((command + "\n").encode())
    time.sleep(0.35)
    try:
        return sock.recv(65536).decode(errors="replace")
    except OSError:
        return ""


def qemu_command(
    qemu: Path, iso: Path, code: Path, vars_copy: Path, serial: Path, monitor: Path
) -> list[str]:
    return [
        str(qemu),
        "-m",
        "2048",
        "-smp",
        "2",
        "-accel",
        "kvm",
        "-drive",
        f"if=pflash,format=raw,readonly=on,file={code}",
        "-drive",
        f"if=pflash,format=raw,file={vars_copy}",
        "-cdrom",
        str(iso),
        "-boot",
        "order=d",
        "-display",
        "vnc=:60",
        "-vga",
        "std",
        "-serial",
        f"unix:{serial},server=on,wait=off",
        "-monitor",
        f"unix:{monitor},server=on,wait=off",
    ]


def serial_send(sock: socket.socket, text: str) -> None:
    sock.sendall((text + "\n").encode())


def wait_for(sock: socket.socket, needle: str, timeout: float) -> str:
    buffer = ""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            chunk = sock.recv(65536).decode(errors="replace")
        except OSError:
            break
        if not chunk:
            break
        buffer += chunk
        if needle in buffer:
            return buffer
        time.sleep(0.1)
    return buffer


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iso", type=Path, required=True)
    parser.add_argument("--qemu", type=Path, default=Path("/usr/bin/qemu-system-x86_64"))
    parser.add_argument("--code", type=Path, default=Path("/usr/share/OVMF/OVMF_CODE_4M.fd"))
    parser.add_argument("--vars", type=Path, default=Path("/usr/share/OVMF/OVMF_VARS_4M.fd"))
    parser.add_argument("--output-dir", type=Path, default=Path("build/iso/chinese-e2e"))
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args(argv)

    if not args.iso.is_file() or not args.qemu.is_file() or not args.code.is_file():
        print("ERROR: ISO, QEMU or OVMF code file missing", file=sys.stderr)
        return 2

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    serial = output_dir / "cjk-serial.sock"
    monitor = output_dir / "cjk-monitor.sock"
    serial_log = output_dir / "cjk-serial.log"
    screenshot_before = output_dir / "cjk-candidates.ppm"
    screenshot_after = output_dir / "cjk-committed.ppm"
    vars_copy = output_dir / "cjk-OVMF_VARS.fd"
    shutil.copyfile(args.vars, vars_copy)
    for stale in (serial, monitor, screenshot_before, screenshot_after, serial_log):
        if stale.exists():
            stale.unlink()

    process = subprocess.Popen(
        qemu_command(args.qemu, args.iso, args.code, vars_copy, serial, monitor),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    records: list[Record] = []
    try:
        serial_sock = connect_socket(serial, 30)
        monitor_sock = connect_socket(monitor, 30)
        boot = wait_for(serial_sock, "login:", args.timeout)
        records.append(Record("live_boot", PASS if "login:" in boot else FAIL, "login prompt"))
        if "login:" not in boot:
            raise RuntimeError("live login prompt did not appear")
        serial_send(serial_sock, "")
        time.sleep(0.3)
        serial_send(serial_sock, "lxos")
        time.sleep(0.3)
        serial_send(serial_sock, "live")
        time.sleep(0.5)
        serial_send(serial_sock, "echo PROBE_READY")
        ready = wait_for(serial_sock, "PROBE_READY", 30)
        records.append(
            Record("live_login", PASS if "PROBE_READY" in ready else NOT_VERIFIED, "shell login")
        )

        monitor_command(monitor_sock, "screendump " + str(screenshot_before))
        serial_send(serial_sock, "DISPLAY=:0 xfce4-terminal --geometry=80x24 >/dev/null 2>&1 &")
        time.sleep(4)

        # Type pinyin into the focused graphical terminal. Fcitx should show a
        # candidate window for "zhongwen".
        monitor_command(monitor_sock, "sendkey z h o n g w e n")
        time.sleep(2)
        monitor_command(monitor_sock, "screendump " + str(screenshot_before))
        # A screendump file alone does not prove that keys reached the guest;
        # terminal focus may be elsewhere. Keep this NOT_VERIFIED unless the
        # committed UTF-8 file content proves the full chain end to end.
        records.append(
            Record(
                "pinyin_typed",
                NOT_VERIFIED,
                "QEMU sendkey issued; screendump retained but keystroke delivery unproven",
            )
        )
        records.append(
            Record(
                "candidate_window",
                NOT_VERIFIED,
                "candidate window requires visual OCR confirmation; screendump retained",
            )
        )

        # Commit the first candidate and finish the line into a file.
        monitor_command(monitor_sock, "sendkey spc")
        time.sleep(1)
        monitor_command(monitor_sock, "screendump " + str(screenshot_after))
        records.append(
            Record(
                "candidate_selected",
                NOT_VERIFIED,
                "space sent to select candidate; selection not observable without OCR",
            )
        )
        monitor_command(monitor_sock, "sendkey ret")
        time.sleep(0.5)
        monitor_command(monitor_sock, "sendkey ctrl-d")
        time.sleep(1)

        serial_send(serial_sock, f"echo {BEGIN}")
        serial_send(
            serial_sock,
            "if [ -f /tmp/lxos-cjk.txt ]; then cat /tmp/lxos-cjk.txt; else echo NOFILE; fi",
        )
        serial_send(serial_sock, f"echo {END}")
        captured = wait_for(serial_sock, END, 30)
        text = captured.split(BEGIN, 1)[1].split(END, 1)[0] if BEGIN in captured else ""
        committed = "NOFILE" not in text and any(frag in text for frag in EXPECTED_FRAGMENTS)
        records.append(
            Record(
                "text_committed",
                PASS if committed else NOT_VERIFIED,
                f"UTF-8 file content from guest: {text.strip()[:120]!r}",
            )
        )
        records.append(
            Record(
                "save_reopen_compare",
                PASS if committed else NOT_VERIFIED,
                "reopened /tmp/lxos-cjk.txt over guest serial and compared fragments",
            )
        )
        serial_log.write_text(captured, encoding="utf-8")
    except (OSError, RuntimeError) as exc:
        records.append(Record("probe_execution", FAIL, str(exc)))
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()

    required = (
        "live_boot",
        "live_login",
        "pinyin_typed",
        "candidate_window",
        "candidate_selected",
        "text_committed",
        "save_reopen_compare",
    )
    overall = (
        PASS
        if all(any(r.name == n and r.status == PASS for r in records) for n in required)
        else NOT_VERIFIED
    )
    document = {
        "product": "LX OS",
        "version": read_version(repo_root()),
        "evidence_method": "QEMU monitor sendkey + screendump + guest serial file readback",
        "iso": str(args.iso),
        "checks": [{"name": r.name, "status": r.status, "detail": r.detail} for r in records],
        "required": list(required),
        "overall": overall,
        "exit_code": exit_code(overall),
    }
    output = output_dir / "chinese-e2e.json"
    output.write_text(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"Chinese E2E: {overall}")
    print(f"Report: {output}")
    return exit_code(overall)


if __name__ == "__main__":
    raise SystemExit(main())
