#!/usr/bin/env python3
"""End-to-end Chinese IME probe in an isolated QEMU live session.

LXOS-006 P1-2: this probe deliberately does NOT create the test file with a
shell ``echo``.  It launches a graphical editor, injects pinyin through the
guest input method, commits a candidate and saves with the keyboard.  Only a
UTF-8 readback of the real guest file can prove ``text_committed``.  Stages
that need visual confirmation use optional OCR; without it they stay
NOT_VERIFIED rather than becoming a fake PASS.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import build_identity
from boot_status import (
    BLOCKED,
    FAIL,
    INVALID_EVIDENCE,
    NOT_VERIFIED,
    PASS,
    TIMEOUT,
    Record,
    evaluate,
    exit_code,
)
from lxos_meta import read_version, repo_root

BEGIN = "LXOS_CJK_BEGIN"
END = "LXOS_CJK_END"
EXPECTED_FRAGMENTS = ("中文", "LX OS")
EVIDENCE_CHECKS = (
    "live_boot",
    "live_login",
    "display_available",
    "input_focus_verified",
    "ime_environment",
    "editor_launched",
    "pinyin_typed",
    "candidate_window",
    "candidate_selected",
    "text_committed",
    "save_reopen_compare",
    "no_shell_file_forgery",
    "ocr_available",
)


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


def ocr_available(lang: str = "chi_sim") -> bool:
    """True only when a real OCR engine and the Chinese language data exist."""
    engine = shutil.which("tesseract")
    if not engine:
        return False
    try:
        result = subprocess.run(
            [engine, "--list-langs"], capture_output=True, text=True, check=False
        )
    except OSError:
        return False
    return lang in result.stdout.split()


def ocr_text(path: Path, lang: str = "chi_sim") -> str:
    if not path.is_file() or not ocr_available(lang):
        return ""
    try:
        result = subprocess.run(
            [shutil.which("tesseract") or "tesseract", str(path), "stdout", "-l", lang],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return ""
    return result.stdout if result.returncode == 0 else ""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _stage_status(
    observations: dict[str, Any],
    name: str,
    ok: bool,
    *,
    fail_key: str = "",
    timeout_key: str = "",
    blocked_key: str = "",
) -> str:
    """Classify a stage without ever downgrading a real failure."""
    if observations.get("evidence_identity_mismatch"):
        return INVALID_EVIDENCE
    if fail_key and observations.get(fail_key):
        return FAIL
    if timeout_key and observations.get(timeout_key):
        return TIMEOUT
    if name in observations.get("timeouts", []):
        return TIMEOUT
    if blocked_key and observations.get(blocked_key):
        return BLOCKED
    return PASS if ok else NOT_VERIFIED


def assess_evidence(observations: dict[str, Any]) -> list[Record]:
    """Map raw probe observations to honest, individually classified records."""
    boot = bool(observations.get("login_prompt"))
    login = bool(observations.get("shell_ready"))
    display = bool(observations.get("display_output"))
    focus = bool(observations.get("focus_window"))
    ime = bool(observations.get("ime_environment"))
    editor = bool(observations.get("editor_window"))
    keys_sent = bool(observations.get("pinyin_sent"))
    text = str(observations.get("committed_text", ""))
    reopened = str(observations.get("reopened_text", ""))
    committed = any(fragment in text for fragment in EXPECTED_FRAGMENTS)
    same_after_reopen = committed and text.strip() == reopened.strip()
    ocr_before = str(observations.get("ocr_before", ""))
    ocr_after = str(observations.get("ocr_after", ""))
    candidate = any(fragment in ocr_before for fragment in EXPECTED_FRAGMENTS)
    selected = any(fragment in ocr_after for fragment in EXPECTED_FRAGMENTS)
    no_forgery = not bool(observations.get("shell_file_created"))

    checks: dict[str, tuple[bool, str, str, str]] = {
        "live_boot": (boot, "boot_failed", "live_boot", ""),
        "live_login": (login, "login_failed", "live_login", ""),
        "display_available": (display, "", "display", "display_blocked"),
        "input_focus_verified": (focus, "focus_failed", "focus", ""),
        "ime_environment": (ime, "", "ime", "ime_blocked"),
        "editor_launched": (editor, "editor_failed", "editor", ""),
        "pinyin_typed": (
            keys_sent and focus and ime and committed and no_forgery,
            "commit_failed",
            "pinyin",
            "",
        ),
        "candidate_window": (
            candidate,
            "candidate_window_failed",
            "candidate_window",
            "",
        ),
        "candidate_selected": (
            selected,
            "candidate_selection_failed",
            "candidate_selection",
            "",
        ),
        "text_committed": (
            committed and no_forgery,
            "commit_failed",
            "text_commit",
            "",
        ),
        "save_reopen_compare": (
            same_after_reopen and no_forgery,
            "reopen_failed",
            "save_reopen",
            "",
        ),
        "no_shell_file_forgery": (no_forgery, "shell_file_created", "", ""),
        "ocr_available": (
            bool(observations.get("ocr_engine")),
            "",
            "",
            "ocr_blocked",
        ),
    }
    details: dict[str, str] = {
        "live_boot": "guest serial login prompt",
        "live_login": "guest shell PROBE_READY marker",
        "display_available": str(observations.get("display_output", ""))[:160],
        "input_focus_verified": str(observations.get("focus_window", ""))[:160],
        "ime_environment": str(observations.get("ime_environment", ""))[:160],
        "editor_launched": str(observations.get("editor_window", ""))[:160],
        "pinyin_typed": "end-to-end: injected pinyin -> committed UTF-8 text",
        "candidate_window": f"OCR before commit: {ocr_before[:80]!r}",
        "candidate_selected": f"OCR after commit: {ocr_after[:80]!r}",
        "text_committed": f"guest file readback: {text[:120]!r}",
        "save_reopen_compare": f"first={text[:80]!r} reopened={reopened[:80]!r}",
        "no_shell_file_forgery": "test file is never created by shell echo",
        "ocr_available": "Tesseract with chi_sim traineddata required for visual stages",
    }
    records: list[Record] = []
    for name, (ok, fail_key, timeout_key, blocked_key) in checks.items():
        records.append(
            Record(
                name,
                _stage_status(
                    observations,
                    name,
                    ok,
                    fail_key=fail_key,
                    timeout_key=timeout_key,
                    blocked_key=blocked_key,
                ),
                details[name],
            )
        )
    if observations.get("probe_error"):
        raw = str(observations["probe_error"])
        lowered = raw.lower()
        if observations.get("evidence_identity_mismatch"):
            execution_status = INVALID_EVIDENCE
        elif "timeout" in lowered or "did not appear" in lowered:
            execution_status = TIMEOUT
        elif "missing" in lowered or "prerequisite" in lowered or "unavailable" in lowered:
            execution_status = BLOCKED
        else:
            execution_status = FAIL
        records.append(Record("probe_execution", execution_status, raw))
    return records


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iso", type=Path, required=True)
    parser.add_argument("--qemu", type=Path, default=Path("/usr/bin/qemu-system-x86_64"))
    parser.add_argument("--code", type=Path, default=Path("/usr/share/OVMF/OVMF_CODE_4M.fd"))
    parser.add_argument("--vars", type=Path, default=Path("/usr/share/OVMF/OVMF_VARS_4M.fd"))
    parser.add_argument("--output-dir", type=Path, default=Path("build/iso/chinese-e2e"))
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--ocr-lang", default="chi_sim")
    parser.add_argument("--identity", type=Path, default=None)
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

    observations: dict[str, Any] = {
        "ocr_engine": ocr_available(args.ocr_lang),
        # The probe never writes the test file from the shell.
        "shell_file_created": False,
        "timeouts": [],
    }
    bound_identity: dict[str, Any] | None = None
    if args.identity is not None:
        bound_identity = build_identity.load_identity(args.identity)
    process = subprocess.Popen(
        qemu_command(args.qemu, args.iso, args.code, vars_copy, serial, monitor),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        serial_sock = connect_socket(serial, 30)
        monitor_sock = connect_socket(monitor, 30)
        boot = wait_for(serial_sock, "login:", args.timeout)
        observations["login_prompt"] = "login:" in boot
        if not observations["login_prompt"]:
            observations["timeouts"].append("live_boot")
            raise RuntimeError("live boot timeout: login prompt did not appear")
        serial_send(serial_sock, "")
        time.sleep(0.3)
        serial_send(serial_sock, "lxos")
        time.sleep(0.3)
        serial_send(serial_sock, "live")
        time.sleep(0.5)
        serial_send(serial_sock, "echo PROBE_READY")
        observations["shell_ready"] = "PROBE_READY" in wait_for(serial_sock, "PROBE_READY", 30)
        if not observations["shell_ready"]:
            observations["timeouts"].append("live_login")

        def guest(command: str, marker: str, timeout: float = 30.0) -> str:
            serial_send(serial_sock, f"echo {marker}")
            serial_send(serial_sock, command)
            serial_send(serial_sock, f"echo {marker}_END")
            captured = wait_for(serial_sock, f"{marker}_END", timeout)
            if marker not in captured:
                observations["timeouts"].append(marker)
                return ""
            return captured.split(marker, 1)[1].split(f"{marker}_END", 1)[0].strip()

        display_output = guest("echo DISPLAY=$DISPLAY; ls /tmp/.X11-unix 2>/dev/null", "CJKDSP")
        observations["display_output"] = display_output
        observations["display_blocked"] = not bool(display_output)
        focus_window = guest(
            "DISPLAY=:0 xdotool getactivewindow getwindowname 2>/dev/null "
            "|| DISPLAY=:0 xprop -root _NET_ACTIVE_WINDOW 2>/dev/null",
            "CJKFOC",
        )
        observations["focus_window"] = focus_window
        observations["focus_failed"] = not bool(focus_window)
        ime_env = guest(
            "env | grep -Ei 'INPUT_METHOD|GTK_IM_MODULE|QT_IM_MODULE|XMODIFIERS' || true",
            "CJKIME",
        )
        observations["ime_environment"] = ime_env
        observations["ime_blocked"] = not bool(ime_env)

        # Launch a real graphical editor; the text file must be created and
        # saved through the GUI, never through a serial shell echo.
        guest("DISPLAY=:0 mousepad /tmp/lxos-cjk.txt >/dev/null 2>&1 &", "CJKEDIT")
        time.sleep(5)
        editor_window = guest(
            "DISPLAY=:0 xdotool search --name 'lxos-cjk|mousepad' getwindowname "
            "2>/dev/null | head -1",
            "CJKWIN",
        )
        observations["editor_window"] = editor_window
        observations["editor_failed"] = not bool(editor_window)
        if editor_window:
            monitor_command(monitor_sock, "sendkey z h o n g w e n")
            observations["pinyin_sent"] = True
            time.sleep(2)
            monitor_command(monitor_sock, "screendump " + str(screenshot_before))
            if observations["ocr_engine"]:
                observations["ocr_before"] = ocr_text(screenshot_before, args.ocr_lang)
                observations["candidate_window_failed"] = not any(
                    fragment in observations["ocr_before"] for fragment in EXPECTED_FRAGMENTS
                )
            # Commit the candidate and save through the keyboard.
            monitor_command(monitor_sock, "sendkey spc")
            time.sleep(1)
            monitor_command(monitor_sock, "screendump " + str(screenshot_after))
            if observations["ocr_engine"]:
                observations["ocr_after"] = ocr_text(screenshot_after, args.ocr_lang)
                observations["candidate_selection_failed"] = not any(
                    fragment in observations["ocr_after"] for fragment in EXPECTED_FRAGMENTS
                )
            monitor_command(monitor_sock, "sendkey ret")
            time.sleep(0.5)
            monitor_command(monitor_sock, "sendkey ctrl-s")
            time.sleep(1)
            observations["committed_text"] = guest(
                "if [ -f /tmp/lxos-cjk.txt ]; then cat /tmp/lxos-cjk.txt; else echo NOFILE; fi",
                BEGIN,
            )
            observations["commit_failed"] = not any(
                fragment in observations["committed_text"] for fragment in EXPECTED_FRAGMENTS
            )
            # Reopen the saved file and compare the UTF-8 bytes again.
            guest(" DISPLAY=:0 xdotool key ctrl-w >/dev/null 2>&1 || true", "CJKWC")
            guest("DISPLAY=:0 mousepad /tmp/lxos-cjk.txt >/dev/null 2>&1 &", "CJKREOP")
            time.sleep(4)
            observations["reopened_text"] = guest(
                "if [ -f /tmp/lxos-cjk.txt ]; then cat /tmp/lxos-cjk.txt; else echo NOFILE; fi",
                BEGIN,
            )
            observations["reopen_failed"] = (
                not observations["commit_failed"]
                and observations["reopened_text"].strip() != observations["committed_text"].strip()
            )
        serial_log.write_text(
            json.dumps(observations, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except (OSError, RuntimeError) as exc:
        observations["probe_error"] = str(exc)
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()

    records = assess_evidence(observations)
    overall = evaluate(records, EVIDENCE_CHECKS)
    iso_sha256 = sha256_file(args.iso)
    identity_fields: dict[str, Any] = {
        "iso_sha256": iso_sha256,
        "build_id": "",
        "source_commit": "",
        "source_tree_hash": "",
        "identity_sha256": "",
    }
    if bound_identity is not None:
        identity_fields.update(
            {
                "build_id": str(bound_identity.get("build_id", "")),
                "source_commit": str(bound_identity.get("source_commit", "")),
                "source_tree_hash": str(bound_identity.get("source_tree_hash", "")),
                "identity_sha256": str(bound_identity.get("identity_sha256", "")),
            }
        )
        if (
            str(bound_identity.get("iso_sha256", iso_sha256)) != iso_sha256
            and str(bound_identity.get("iso_sha256", "")) != ""
        ):
            observations["evidence_identity_mismatch"] = True
            records = assess_evidence(observations)
            overall = evaluate(records, EVIDENCE_CHECKS)
    document = {
        "schema_version": 3,
        "product": "LX OS",
        "version": read_version(repo_root()),
        "evidence_method": (
            "QEMU monitor key injection into a real GUI editor with guest IME; "
            "OCR and serial UTF-8 readback (no shell-created test file)"
        ),
        "iso": str(args.iso),
        **identity_fields,
        "observations": observations,
        "checks": [
            {
                "check_id": f"cjk.{r.name}",
                "check_name": r.name,
                "name": r.name,
                "status": r.status,
                "detail": r.detail,
            }
            for r in records
        ],
        "required": list(EVIDENCE_CHECKS),
        "overall": overall,
        "exit_code": exit_code(overall),
    }
    document["report_sha256"] = hashlib.sha256(
        json.dumps(
            {key: value for key, value in document.items() if key != "report_sha256"},
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("utf-8")
    ).hexdigest()
    output = output_dir / "chinese-e2e.json"
    output.write_text(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"Chinese E2E: {overall}")
    print(f"Report: {output}")
    return exit_code(overall)


if __name__ == "__main__":
    raise SystemExit(main())
