"""Structural ISO validation tests using a synthetic ISO9660-shaped file."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ISO_CHECK = ROOT / "tools" / "iso_check.py"
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
MARKERS = (
    b"live/vmlinuz",
    b"live/initrd.img",
    b"live/filesystem.squashfs",
    b"efi/boot/bootx64.efi",
    b"isolinux/isolinux.bin",
    b"boot/grub/grub.cfg",
    b"isolinux/live.cfg",
)


def make_synthetic_iso(path: Path) -> None:
    data = bytearray(128 * 1024)
    data[0x8000] = 1
    volume_id = b"LXOS_020".ljust(32, b" ")
    data[0x8028 : 0x8028 + 32] = volume_id
    for offset in (0x8001, 0x8801, 0x9001):
        data[offset : offset + 5] = b"CD001"
    payload = b"\0".join(MARKERS)
    data[0x10000 : 0x10000 + len(payload)] = payload
    path.write_bytes(data)


def write_metadata(output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "build-info.json").write_text(json.dumps({"version": VERSION}), encoding="utf-8")
    (output_dir / "package-manifest.json").write_text(
        json.dumps({"package_count": 2}), encoding="utf-8"
    )


def validate(iso: Path, output_dir: Path) -> tuple[int, dict[str, object]]:
    result = subprocess.run(
        [
            sys.executable,
            str(ISO_CHECK),
            "--root",
            str(ROOT),
            "--iso",
            str(iso),
            "--output-dir",
            str(output_dir),
            "--expected-version",
            VERSION,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    report = json.loads((output_dir / "validation-report.json").read_text(encoding="utf-8"))
    return result.returncode, report


def test_synthetic_iso_passes_structural_validation(tmp_path: Path) -> None:
    iso = tmp_path / "lxos.iso"
    make_synthetic_iso(iso)
    output = tmp_path / "out"
    write_metadata(output)
    returncode, report = validate(iso, output)
    assert returncode == 0, report
    assert report["overall"] == "PASS"
    checks = {item["name"]: item["status"] for item in report["checks"]}
    assert checks["ISO9660 file type"] == "PASS"
    assert checks["live/vmlinuz"] == "PASS"
    assert checks["EFI/BOOT/BOOTX64.EFI"] == "PASS"
    assert checks["UEFI boot"] == "NOT_TESTED"


def test_missing_iso_fails_loudly(tmp_path: Path) -> None:
    output = tmp_path / "out"
    write_metadata(output)
    returncode, report = validate(tmp_path / "missing.iso", output)
    assert returncode != 0
    assert report["overall"] == "FAIL"


def test_runtime_items_are_never_claimed_as_passed(tmp_path: Path) -> None:
    iso = tmp_path / "lxos.iso"
    make_synthetic_iso(iso)
    output = tmp_path / "out"
    write_metadata(output)
    _, report = validate(iso, output)
    runtime = (
        "UEFI boot",
        "GRUB menu",
        "Live Session",
        "XFCE desktop",
        "Chinese locale rendering",
        "Chinese input method",
        "Network",
        "Browser",
        "Shutdown and reboot",
    )
    statuses = {item["name"]: item["status"] for item in report["checks"]}
    for item in runtime:
        assert statuses[item] == "NOT_TESTED"
