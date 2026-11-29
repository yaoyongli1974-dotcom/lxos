"""QEMU boot-stage tests using fake QEMU binaries (no real virtualisation)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from textwrap import dedent

ROOT = Path(__file__).resolve().parents[2]
TEST_ISO = ROOT / "scripts" / "test" / "lxos-test-iso"
TEST_LIVE = ROOT / "scripts" / "test" / "lxos-test-live"


def write_fake_qemu(path: Path, mode: str) -> Path:
    """Create a fake qemu that records evidence according to the chosen mode."""
    if mode == "full":
        body = dedent(
            """\
            {
              printf 'OVMF: Tianocore DXE loaded\\n'
            } > "$debugcon"
            {
              printf 'GRUB loading...\\n'
              printf 'Booting /live/vmlinuz\\n'
              printf 'Linux version 6.12.0-amd64\\n'
              printf 'Reached target graphical interface.\\n'
              printf 'LXOS_LIVE_SYSTEM_READY\\n'
            } > "$serial"
            sleep 2
            exit 0
            """
        )
    elif mode == "silent":
        body = dedent(
            """\
            : > "$serial"
            : > "$debugcon"
            sleep 2
            exit 0
            """
        )
    elif mode == "timeout":
        body = dedent(
            """\
            : > "$serial"
            : > "$debugcon"
            sleep 10
            exit 0
            """
        )
    elif mode == "immediate-exit":
        body = "exit 3\n"
    else:  # pragma: no cover - guarded by tests
        raise ValueError(mode)
    path.write_text(
        dedent(
            f"""\
            #!/bin/sh
            serial=""
            debugcon=""
            while [ "$#" -gt 0 ]; do
                case "$1" in
                    -serial) serial=${{2#file:}}; shift 2 ;;
                    -debugcon) debugcon=${{2#file:}}; shift 2 ;;
                    *) shift ;;
                esac
            done
            {body}
            """
        ),
        encoding="utf-8",
    )
    path.chmod(0o755)
    return path


def prepare(tmp_path: Path, qemu_mode: str = "full") -> tuple[Path, Path, Path]:
    iso = tmp_path / "input.iso"
    iso.write_bytes(b"not a real iso" * 100)
    ovmf = tmp_path / "OVMF_CODE.fd"
    ovmf.write_bytes(b"firmware")
    qemu = write_fake_qemu(tmp_path / "fake-qemu", qemu_mode)
    return iso, ovmf, qemu


def run_iso(
    tmp_path: Path,
    iso: Path,
    ovmf: Path,
    qemu: Path,
    timeout: int = 5,
) -> subprocess.CompletedProcess[str]:
    output = tmp_path / "output"
    return subprocess.run(
        [
            str(TEST_ISO),
            "--iso",
            str(iso),
            "--timeout",
            str(timeout),
            "--output-dir",
            str(output),
            "--qemu",
            str(qemu),
            "--ovmf",
            str(ovmf),
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )


def statuses(output: Path) -> dict[str, str]:
    document = json.loads((output / "reports" / "qemu-iso.json").read_text(encoding="utf-8"))
    return {item["name"]: item["status"] for item in document["checks"]}


def test_full_boot_evidence_passes(tmp_path: Path) -> None:
    iso, ovmf, qemu = prepare(tmp_path)
    proc = run_iso(tmp_path, iso, ovmf, qemu)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    checks = statuses(tmp_path / "output")
    for stage in ("qemu_process", "uefi_boot", "bootloader", "kernel_boot", "live_system"):
        assert checks[stage] == "PASS"
    # Optional interactive items are reported but do not fake success.
    assert checks["XFCE desktop"] == "NOT_VERIFIED"


def test_process_start_alone_is_not_boot_evidence(tmp_path: Path) -> None:
    iso, ovmf, qemu = prepare(tmp_path, "silent")
    proc = run_iso(tmp_path, iso, ovmf, qemu)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    checks = statuses(tmp_path / "output")
    assert checks["qemu_process"] == "PASS"
    assert checks["uefi_boot"] == "NOT_VERIFIED"
    assert checks["kernel_boot"] == "NOT_VERIFIED"
    assert checks["live_system"] == "NOT_VERIFIED"


def test_immediate_qemu_exit_is_failure(tmp_path: Path) -> None:
    iso, ovmf, qemu = prepare(tmp_path, "immediate-exit")
    proc = run_iso(tmp_path, iso, ovmf, qemu)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    checks = statuses(tmp_path / "output")
    assert checks["qemu_process"] == "FAIL"
    assert checks["uefi_boot"] == "BLOCKED"


def test_boot_timeout_is_not_success(tmp_path: Path) -> None:
    iso, ovmf, qemu = prepare(tmp_path, "timeout")
    proc = run_iso(tmp_path, iso, ovmf, qemu, timeout=2)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    checks = statuses(tmp_path / "output")
    assert checks["qemu_process"] == "PASS"
    assert checks["uefi_boot"] == "TIMEOUT"
    assert checks["live_system"] == "TIMEOUT"


def test_missing_iso_is_failure(tmp_path: Path) -> None:
    _, ovmf, qemu = prepare(tmp_path)
    proc = run_iso(tmp_path, tmp_path / "absent.iso", ovmf, qemu)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    checks = statuses(tmp_path / "output")
    assert checks["ISO input"] == "FAIL"


def test_missing_qemu_and_ovmf_are_blocked(tmp_path: Path) -> None:
    iso, ovmf, qemu = prepare(tmp_path)
    proc = run_iso(tmp_path, iso, ovmf, tmp_path / "absent-qemu")
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert statuses(tmp_path / "output")["qemu_process"] == "BLOCKED"

    output = tmp_path / "output-ovmf"
    proc = subprocess.run(
        [
            str(TEST_ISO),
            "--iso",
            str(iso),
            "--output-dir",
            str(output),
            "--qemu",
            str(qemu),
            "--ovmf",
            str(tmp_path / "absent-ovmf"),
        ],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert statuses(output)["uefi_boot"] == "BLOCKED"


def test_live_test_mirrors_without_inventing_pass(tmp_path: Path) -> None:
    iso, ovmf, qemu = prepare(tmp_path)
    assert run_iso(tmp_path, iso, ovmf, qemu).returncode == 0
    output = tmp_path / "output"
    proc = subprocess.run(
        [str(TEST_LIVE), "--output-dir", str(output)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    live = json.loads((output / "reports" / "live-session.json").read_text(encoding="utf-8"))
    live_checks = {item["name"]: item["status"] for item in live["checks"]}
    assert live_checks["live_system"] == "PASS"

    source = output / "reports" / "qemu-iso.json"
    document = json.loads(source.read_text(encoding="utf-8"))
    document["checks"] = [item for item in document["checks"] if item["name"] != "live_system"]
    source.write_text(json.dumps(document), encoding="utf-8")
    proc = subprocess.run(
        [str(TEST_LIVE), "--output-dir", str(output)],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
        timeout=30,
    )
    assert proc.returncode == 1
    live = json.loads((output / "reports" / "live-session.json").read_text(encoding="utf-8"))
    live_checks = {item["name"]: item["status"] for item in live["checks"]}
    assert live_checks["live_system"] == "NOT_VERIFIED"
