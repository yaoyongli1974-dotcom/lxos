#!/usr/bin/env python3
"""Collect real LX OS runtime evidence from a QEMU/UEFI Live session.

The probe boots the canonical ISO with OVMF, connects to the guest serial
console, logs in as the documented live user, runs read-only inspection
commands, captures a QEMU monitor screenshot, and records auditable evidence.
It never marks a check PASS unless the evidence came from that session.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import select
import shutil
import socket
import subprocess
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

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

LOGIN_USER = "lxos"
LOGIN_PASSWORD = "live"  # documented live-config default for the live account
BEGIN = "LXOS_RT_BEGIN"
END = "LXOS_RT_END"
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\][^\x07]*\x07|\x1b[()][A-Z0-9]")
REQUIRED = (
    "xfce_desktop",
    "chinese_display",
    "chinese_input_environment",
    "network_connectivity",
    "runtime_services",
    "network_tcp_http",
    "network_https_tls",
    "network_recovery",
)


def utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def connect_socket(path: Path, timeout: float) -> socket.socket:
    deadline = time.monotonic() + timeout
    last_error: OSError | None = None
    while time.monotonic() < deadline:
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            client.connect(str(path))
            return client
        except OSError as exc:
            last_error = exc
            client.close()
            time.sleep(0.2)
    raise RuntimeError(f"could not connect to {path}: {last_error}")


def monitor_command(path: Path, command: str, timeout: int = 10) -> str:
    """Send one QEMU HMP command and return its response."""
    client = connect_socket(path, timeout)
    try:
        client.sendall((command + "\n").encode("utf-8"))
        # The initial monitor prompt is already in the stream; waiting for a
        # `(qemu)` substring returns before the command output arrives.
        time.sleep(2)
        client.setblocking(False)
        chunks: list[bytes] = []
        deadline = time.monotonic() + 15
        last_data = time.monotonic()
        while time.monotonic() < deadline:
            try:
                data = client.recv(65536)
            except BlockingIOError:
                if chunks and time.monotonic() - last_data > 2.0:
                    break
                time.sleep(0.1)
                continue
            if not data:
                break
            chunks.append(data)
            last_data = time.monotonic()
        return _ANSI_RE.sub("", b"".join(chunks).decode("utf-8", errors="replace"))
    finally:
        client.close()


class SerialSession:
    """Read guest serial output continuously while allowing command writes."""

    def __init__(self, sock: socket.socket, log_path: Path) -> None:
        self.sock = sock
        self.log_path = log_path
        self.buffer = bytearray()
        self.lock = threading.Lock()
        self.running = True
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.thread = threading.Thread(target=self._reader, daemon=True)
        self.thread.start()

    def _reader(self) -> None:
        with self.log_path.open("wb") as log:
            while self.running:
                ready, _, _ = select.select([self.sock], [], [], 0.2)
                if not ready:
                    continue
                try:
                    data = self.sock.recv(65536)
                except OSError:
                    break
                if not data:
                    break
                log.write(data)
                log.flush()
                with self.lock:
                    self.buffer.extend(data)

    def text(self) -> str:
        with self.lock:
            return bytes(self.buffer).decode("utf-8", errors="replace")

    def wait_for(self, needle: str, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if needle in self.text():
                return True
            time.sleep(0.2)
        return False

    def wait_for_count(self, needle: str, count: int, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.text().count(needle) >= count:
                return True
            time.sleep(0.2)
        return False

    def send(self, line: str) -> None:
        self.sock.sendall((line + "\n").encode("utf-8"))

    def close(self) -> None:
        self.running = False
        self.sock.close()
        self.thread.join(timeout=2)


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
        "-serial",
        f"unix:{serial},server=on,wait=off",
        "-monitor",
        f"unix:{monitor},server=on,wait=off",
        "-display",
        "vnc=:59",
        "-vga",
        "std",
    ]


def capture_screenshot(monitor: Path, target: Path, timeout: float) -> bool:
    client = connect_socket(monitor, timeout)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        client.sendall(f"screendump {target}\n".encode())
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if target.is_file() and target.stat().st_size > 20000:
                size = target.stat().st_size
                time.sleep(0.5)
                return target.stat().st_size == size
            time.sleep(0.2)
        return False
    finally:
        client.close()


def screenshot_stats(path: Path) -> dict[str, object]:
    if not path.is_file():
        return {"valid": False, "reason": "screenshot file missing"}
    data = path.read_bytes()
    header = re.match(rb"P6\s+(\d+)\s+(\d+)\s+(\d+)\s", data)
    if not header:
        return {"valid": False, "reason": "not a QEMU PPM screenshot", "bytes": len(data)}
    width, height, maxval = (int(header.group(i)) for i in (1, 2, 3))
    pixels = data[header.end() :]
    # The desktop occupies a small part of the framebuffer; sparse sampling can
    # miss it entirely. Inspect every pixel so a mostly-black X session is not
    # misclassified as a failed screenshot.
    samples = {pixels[i : i + 3] for i in range(0, len(pixels) - 2, 3)}
    valid = len(data) > 20000 and width >= 640 and height >= 400 and len(samples) >= 8
    return {
        "valid": valid,
        "bytes": len(data),
        "width": width,
        "height": height,
        "maxval": maxval,
        "distinct_sampled_colours": len(samples),
    }


def session_output(text: str) -> str:
    clean = _ANSI_RE.sub("", text)
    if BEGIN not in clean or END not in clean:
        return ""
    # The shell echoes the typed END command immediately, before earlier long
    # running commands finish. The second occurrence is the real output of
    # `echo END`, emitted after every queued command has completed.
    return clean.split(BEGIN, 1)[1].rsplit(END, 1)[0]


def build_records(output: str, stats: dict[str, object]) -> list[Record]:
    def has(pattern: str) -> bool:
        return re.search(pattern, output, re.IGNORECASE | re.MULTILINE) is not None

    def record(name: str, matched: bool, detail: str) -> Record:
        text = detail if matched else detail + "; no evidence"
        return Record(name, PASS if matched else "NOT_VERIFIED", text)

    desktop = bool(stats.get("valid")) and has(r"xfce4-session|xfwm4|mate-session|xfdesktop")
    chinese_display = has(r"LANG=zh_CN\.UTF-8") and has(r"zh_CN\.utf8")
    chinese_fonts = has(r"NotoSansCJK|Noto Sans CJK SC")
    ime = has(r"GTK_IM_MODULE=fcitx") and has(r"QT_IM_MODULE=fcitx") and has(r"XMODIFIERS=.*fcitx")
    network = has(r"inet\s+(?:10|172|192)\.") and has(r"default via") and has(r"deb\.debian\.org")
    services = has(r"NM=active") and has(r"LM=active")

    return [
        record("xfce_desktop", desktop, "screenshot and xfce4-session/xfwm4 process evidence"),
        record(
            "chinese_display",
            chinese_display and chinese_fonts,
            "LANG=zh_CN.UTF-8, locale -a and Noto Sans CJK SC font evidence",
        ),
        record(
            "chinese_input_environment",
            ime,
            "GTK_IM_MODULE/QT_IM_MODULE/XMODIFIERS=fcitx in live session",
        ),
        record(
            "network_connectivity",
            network,
            "DHCP address, default route and DNS resolution in live session",
        ),
        record("runtime_services", services, "NetworkManager and lightdm active in live session"),
        record(
            "network_tcp_http",
            has(r"HTTP=200"),
            "HTTP 200 from deb.debian.org in live session",
        ),
        record(
            "network_https_tls",
            has(r"HTTPS=200"),
            "HTTPS 200 from deb.debian.org with validated TLS in live session",
        ),
        record(
            "network_recovery",
            has(r"LINKDOWN_CARRIER=0")
            and has(r"LINKUP_CARRIER=1")
            and has(r"REIP=(?:10|172|192)\.")
            and has(r"REDNS=\d+\.\d+\.\d+\.\d+")
            and has(r"REHTTP=200")
            and has(r"REHTTPS=200"),
            "link down/UP carrier transition followed by post-recovery IP, DNS, "
            "HTTP 200 and HTTPS 200 (RE* markers)",
        ),
    ]


def classify_failures(output: str) -> list[Record]:
    """Classify observed network failures without inventing success.

    These records are diagnostic: they explain *why* a required check did not
    pass, but they are deliberately not part of REQUIRED so a missing marker
    can never turn into a PASS.
    """

    def marker(name: str) -> str:
        # Only real output lines count: echoed shell commands also contain
        # strings like `REHTTP=%{http_code}`, which must never be read as a
        # result. Strip terminal control codes per line so bracketed-paste
        # prefixes cannot hide a genuine marker.
        for line in output.splitlines():
            clean = _ANSI_RE.sub("", line).strip()
            match = re.match(rf"{re.escape(name)}=(\S*)", clean)
            if match and match.group(1) and not match.group(1).startswith("%"):
                return match.group(1)
        return ""

    down_dns, down_http, down_https = (marker("DOWNDNS"), marker("DOWNHTTP"), marker("DOWNHTTPS"))
    re_ip, re_dns, re_http, re_https = (
        marker("REIP"),
        marker("REDNS"),
        marker("REHTTP"),
        marker("REHTTPS"),
    )
    _link_down, link_up = marker("LINKDOWN_CARRIER"), marker("LINKUP_CARRIER")
    route = re.search(r"default via\s+\d+\.\d+\.\d+\.\d+", output) is not None

    def outcome(name: str, ok: bool, failed: bool, detail: str) -> Record:
        status = PASS if ok else FAIL if failed else NOT_VERIFIED
        return Record(
            name, status, detail if status != "NOT_VERIFIED" else detail + "; inconclusive"
        )

    return [
        outcome(
            "network_dhcp_failure",
            bool(re_ip.startswith(("10.", "172.", "192."))),
            link_up == "1" and not re_ip,
            "post-recovery DHCP address",
        ),
        outcome(
            "network_route_failure",
            route,
            link_up == "1" and not route,
            "default route in live session",
        ),
        outcome(
            "network_dns_failure",
            bool(re_dns),
            bool(down_dns) is False and not re_dns,
            "post-recovery DNS resolution (REDNS)",
        ),
        outcome(
            "network_tcp_failure",
            re_http == "200",
            down_http not in {"", "200"} and re_http == "000",
            "post-recovery HTTP (REHTTP)",
        ),
        outcome(
            "network_tls_failure",
            re_https == "200",
            down_https not in {"", "200"} and re_https in {"000", ""},
            "post-recovery HTTPS/TLS (REHTTPS)",
        ),
        outcome(
            "network_http_failure",
            re_http == "200",
            re_http != "200" and bool(re_http or down_http),
            "post-recovery HTTP status",
        ),
        outcome(
            "network_recovery_timeout",
            link_up == "1" and bool(re_ip),
            link_up == "1" and not re_ip,
            "link restored and address reacquired",
        ),
        outcome(
            "external_network_blocked",
            re_http == "200" or re_https == "200",
            not re_dns and re_http in {"", "000"} and re_https in {"", "000"},
            "external Debian host reachable after recovery",
        ),
    ]


def error_status(exc: Exception) -> str:
    """Classify a probe interruption without downgrading a real failure."""
    text = str(exc).lower()
    if "timeout" in text or "did not appear" in text or "did not complete" in text:
        return TIMEOUT
    if "missing" in text or "unavailable" in text or "prerequisite" in text:
        return BLOCKED
    return FAIL


def write_report(
    path: Path,
    iso: Path,
    records: list[Record],
    stats: dict[str, object],
    screenshot: Path,
    serial_log: Path,
    *,
    identity: dict[str, object] | None = None,
    probe_status: str | None = None,
    identity_mismatch: bool = False,
) -> dict[str, object]:
    all_records = list(records)
    if probe_status:
        all_records.append(Record("probe_execution", probe_status, "runtime probe interrupted"))
    if identity_mismatch:
        all_records.append(
            Record(
                "evidence_identity",
                INVALID_EVIDENCE,
                "runtime evidence does not match the frozen build identity",
            )
        )
    overall = evaluate(all_records, REQUIRED)
    iso_sha256 = sha256_file(iso)
    identity_fields: dict[str, object] = {
        "build_id": "",
        "source_commit": "",
        "source_tree_hash": "",
        "identity_sha256": "",
    }
    if identity is not None:
        identity_fields = {
            "build_id": str(identity.get("build_id", "")),
            "source_commit": str(identity.get("source_commit", "")),
            "source_tree_hash": str(identity.get("source_tree_hash", "")),
            "identity_sha256": str(identity.get("identity_sha256", "")),
        }
    document = {
        "schema_version": 2,
        "product": "LX OS",
        "version": read_version(repo_root()),
        "timestamp_utc": utc_now(),
        "evidence_method": (
            "QEMU/UEFI serial shell commands, QEMU monitor screendump and monitor link toggle"
        ),
        "iso": str(iso),
        "iso_sha256": iso_sha256,
        **identity_fields,
        "screenshot": str(screenshot),
        "screenshot_stats": stats,
        "serial_log": str(serial_log),
        "checks": [
            {"name": item.name, "status": item.status, "detail": item.detail}
            for item in all_records
        ],
        "required": list(REQUIRED),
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
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    path.write_text(payload, encoding="utf-8")
    return document


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iso", type=Path, required=True)
    parser.add_argument("--qemu", type=Path, default=Path("/usr/bin/qemu-system-x86_64"))
    parser.add_argument("--code", type=Path, default=Path("/usr/share/OVMF/OVMF_CODE_4M.fd"))
    parser.add_argument("--vars", type=Path, default=Path("/usr/share/OVMF/OVMF_VARS_4M.fd"))
    parser.add_argument("--output-dir", type=Path, default=Path("build/test/reports"))
    parser.add_argument("--timeout", type=float, default=120.0)
    parser.add_argument("--identity", type=Path, default=None)
    args = parser.parse_args(argv)

    if not args.iso.is_file() or not args.qemu.is_file() or not args.code.is_file():
        print("ERROR: ISO, QEMU or OVMF code file missing", file=sys.stderr)
        return 2
    bound_identity: dict[str, object] | None = None
    if args.identity is not None:
        try:
            bound_identity = build_identity.load_identity(args.identity)
        except (OSError, ValueError, build_identity.IdentityError) as exc:
            print(f"ERROR: unreadable build identity: {exc}", file=sys.stderr)
            return 2

    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    serial = output_dir / "runtime-serial.sock"
    monitor = output_dir / "runtime-monitor.sock"
    serial_log = output_dir / "runtime-serial.log"
    screenshot = output_dir / "runtime-desktop.ppm"
    vars_copy = output_dir / "runtime-OVMF_VARS.fd"
    shutil.copyfile(args.vars, vars_copy)
    for stale in (serial, monitor, screenshot, serial_log):
        if stale.exists():
            stale.unlink()

    command = qemu_command(args.qemu, args.iso, args.code, vars_copy, serial, monitor)
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    session: SerialSession | None = None
    try:
        session = SerialSession(connect_socket(serial, 30), serial_log)
        if not session.wait_for("login:", args.timeout):
            raise RuntimeError("live login prompt did not appear")
        session.send("")
        time.sleep(0.3)
        session.send(LOGIN_USER)
        time.sleep(0.3)
        session.send(LOGIN_PASSWORD)
        if not session.wait_for("$", 30):
            raise RuntimeError("live shell prompt did not appear")
        session.send(f"echo {BEGIN}")
        for cmd in (
            "id -un",
            "loginctl list-sessions",
            "printf 'NM=%s\\n' \"$(systemctl is-active NetworkManager)\"",
            "printf 'LM=%s\\n' \"$(systemctl is-active lightdm)\"",
            "printf 'LANG=%s\\n' \"$LANG\"",
            "locale -a | grep -i zh_CN",
            "fc-match 'Noto Sans CJK SC'",
            "printf 'GTK_IM_MODULE=%s QT_IM_MODULE=%s XMODIFIERS=%s\\n' "
            '"$GTK_IM_MODULE" "$QT_IM_MODULE" "$XMODIFIERS"',
            "ps -eo comm | grep -E 'xfce4-session|xfwm4|fcitx5'",
            "ip -4 addr show scope global",
            "ip route",
            "getent hosts deb.debian.org",
            "curl -sS -o /dev/null -w 'HTTP=%{http_code}\\n' --max-time 12 http://deb.debian.org/",
            "curl -sS -o /dev/null -w 'HTTPS=%{http_code}\\n' --max-time 12 https://deb.debian.org/",
        ):
            session.send(cmd)
            time.sleep(0.25)
        # HTTPS curl may take up to 12s; wait for it before touching the link.
        time.sleep(16)
        # The live user has no CAP_NET_ADMIN, so link state is toggled from the
        # isolated QEMU monitor instead of inside the guest shell.
        link_info = monitor_command(monitor, "info network")
        match = re.search(r"([A-Za-z0-9_.#-]+):\s+index=\d+,type=nic", link_info)
        if not match:
            raise RuntimeError(f"could not identify guest NIC from QEMU monitor: {link_info[:200]}")
        nic = match.group(1)
        monitor_command(monitor, f"set_link {nic} off")
        time.sleep(2)
        # Prove that the network is really down before restoring it; otherwise
        # a later success could be mistaken for recovery.
        for cmd in (
            "printf 'LINKDOWN_CARRIER=%s\\n' \"$(cat /sys/class/net/ens3/carrier)\"",
            "printf 'DOWNDNS=%s\\n' \"$(getent hosts deb.debian.org | head -n 1)\"",
            "curl -sS -o /dev/null -w 'DOWNHTTP=%{http_code}\\n' --max-time 4 http://deb.debian.org/",
            "curl -sS -o /dev/null -w 'DOWNHTTPS=%{http_code}\\n' --max-time 4 https://deb.debian.org/",
        ):
            session.send(cmd)
            time.sleep(0.25)
        time.sleep(5)
        monitor_command(monitor, f"set_link {nic} on")
        time.sleep(8)
        # Post-recovery evidence uses distinct RE* markers so it can never be
        # confused with the pre-outage probe above.
        for cmd in (
            "printf 'LINKUP_CARRIER=%s\\n' \"$(cat /sys/class/net/ens3/carrier)\"",
            "printf 'REIP=%s\\n' \"$(ip -4 addr show scope global "
            "| awk '/inet /{print $2; exit}')\"",
            "printf 'REDNS=%s\\n' \"$(getent ahostsv4 deb.debian.org | awk 'NR==1{print $1}')\"",
            "curl -sS -o /dev/null -w 'REHTTP=%{http_code}\\n' --max-time 12 http://deb.debian.org/",
            "curl -sS -o /dev/null -w 'REHTTPS=%{http_code}\\n' --max-time 12 https://deb.debian.org/",
        ):
            session.send(cmd)
            time.sleep(0.25)
        time.sleep(16)
        session.send(f"echo {END}")
        # First END is the echoed input; the second is the command's real
        # output and proves every queued command (HTTPS, link recovery) ran.
        if not session.wait_for_count(END, 2, 45):
            raise RuntimeError("runtime command block did not complete")
        time.sleep(1)
        captured = capture_screenshot(monitor, screenshot, 30)
        stats = screenshot_stats(screenshot)
        if not captured:
            stats = {"valid": False, "reason": "monitor screendump failed"}
        captured_output = session_output(session.text())
        records = [*build_records(captured_output, stats), *classify_failures(captured_output)]
        document = write_report(
            output_dir / "runtime-evidence.json",
            args.iso,
            records,
            stats,
            screenshot,
            serial_log,
            identity=bound_identity,
        )
        print(f"STATUS: {document['overall']}")
        print(f"Report: {output_dir / 'runtime-evidence.json'}")
        return cast("int", document["exit_code"])
    except (OSError, RuntimeError) as exc:
        status = error_status(exc)
        print(f"ERROR ({status}): {exc}", file=sys.stderr)
        document = write_report(
            output_dir / "runtime-evidence.json",
            args.iso,
            [],
            {"valid": False, "reason": str(exc)},
            screenshot,
            serial_log,
            identity=bound_identity,
            probe_status=status,
        )
        return cast("int", document["exit_code"])
    finally:
        if session is not None:
            session.close()
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
        for stale in (serial, monitor):
            if stale.exists():
                stale.unlink()


if __name__ == "__main__":
    raise SystemExit(main())
