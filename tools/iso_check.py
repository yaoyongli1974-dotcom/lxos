#!/usr/bin/env python3
"""Structural validation of an LX OS live ISO without external dependencies.

Runtime behaviour (UEFI boot, desktop, Chinese input) cannot be proven from an
ISO image; those items are explicitly reported as NOT_TESTED.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from lxos_meta import ARCHITECTURE, MetadataError, read_version, repo_root

PASS = "PASS"
FAIL = "FAIL"
WARN = "WARN"
NOT_TESTED = "NOT_TESTED"

MARKERS = {
    "kernel": (b"live/vmlinuz", b"live/vmlinuz-"),
    "initramfs": (b"live/initrd.img", b"live/initrd"),
    "squashfs": (b"live/filesystem.squashfs", b"filesystem.squashfs"),
    "efi_bootloader": (b"efi/boot/bootx64.efi", b"bootx64.efi"),
    "bios_bootloader": (b"isolinux/isolinux.bin", b"isolinux.bin"),
    "grub_config": (b"boot/grub/grub.cfg", b"grub.cfg"),
    "live_boot_config": (b"isolinux/live.cfg", b"live.cfg", b"boot/grub/grub.cfg"),
}

RUNTIME_ITEMS = (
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


def sha256_file(path: Path) -> str:
    """Stream a SHA-256 digest of *path*."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def iso_header(path: Path) -> tuple[bool, str]:
    """Return (is_iso9660, volume_id) from the primary volume descriptor."""
    with path.open("rb") as handle:
        header = handle.read(65536)
        is_iso = any(
            len(header) > offset and header[offset : offset + 5] == b"CD001"
            for offset in (0x8001, 0x8801, 0x9001)
        )
        handle.seek(0x8000)
        pvd = handle.read(2048)
    volume_id = ""
    if len(pvd) > 72 and pvd[0] == 1:
        volume_id = pvd[40:72].decode("ascii", errors="replace").strip()
    return is_iso, volume_id


def scan_markers(path: Path) -> set[str]:
    """Find ISO path markers by streaming the image in bounded chunks."""
    needles = {name: tuple(marker for marker in group) for name, group in MARKERS.items()}
    found: set[str] = set()
    overlap = b""
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            data = (overlap + chunk).lower()
            for name, group in needles.items():
                if name not in found and any(marker in data for marker in group):
                    found.add(name)
            overlap = data[-256:]
    return found


class Report:
    """Collect check results and compute an honest overall status."""

    def __init__(self) -> None:
        self.checks: list[dict[str, str]] = []

    def add(self, name: str, status: str, detail: str) -> None:
        self.checks.append({"name": name, "status": status, "detail": detail})

    def overall(self) -> str:
        statuses = [c["status"] for c in self.checks if c["status"] != NOT_TESTED]
        if FAIL in statuses:
            return FAIL
        if WARN in statuses:
            return WARN
        return PASS if statuses else NOT_TESTED


def validate(iso_path: Path, output_dir: Path, expected_version: str) -> dict[str, object]:
    """Run all ISO structural checks and return a report document."""
    report = Report()

    if not iso_path.is_file():
        report.add("ISO exists", FAIL, f"not found: {iso_path}")
        return _document(report, iso_path, "", "")
    size = iso_path.stat().st_size
    if size <= 0:
        report.add("ISO exists", FAIL, "file is empty")
        return _document(report, iso_path, "", "")
    report.add("ISO exists", PASS, f"{size} bytes")

    digest = sha256_file(iso_path)
    report.add("SHA256", PASS, digest)

    is_iso, volume_id = iso_header(iso_path)
    report.add(
        "ISO9660 file type",
        PASS if is_iso else FAIL,
        f"volume id={volume_id!r}" if is_iso else "CD001 magic not found",
    )
    report.add(
        "ISO volume identity",
        PASS if "LXOS" in volume_id.upper() else WARN,
        f"volume id={volume_id!r}",
    )

    markers = scan_markers(iso_path)
    expected = {
        "kernel": "live/vmlinuz",
        "initramfs": "live/initrd.img",
        "squashfs": "live/filesystem.squashfs",
        "efi_bootloader": "EFI/BOOT/BOOTX64.EFI",
        "bios_bootloader": "isolinux/isolinux.bin",
        "grub_config": "boot/grub/grub.cfg",
        "live_boot_config": "live boot configuration",
    }
    for name, description in expected.items():
        status = PASS if name in markers else (WARN if name == "bios_bootloader" else FAIL)
        report.add(description, status, "found" if name in markers else "marker not found")

    build_info_path = output_dir / "build-info.json"
    if not build_info_path.is_file():
        report.add("Build Info", FAIL, f"missing: {build_info_path}")
    else:
        info = json.loads(build_info_path.read_text(encoding="utf-8"))
        actual = str(info.get("version", ""))
        report.add(
            "Build Info",
            PASS if actual == expected_version else FAIL,
            f"version={actual} expected={expected_version}",
        )

    manifest_path = output_dir / "package-manifest.json"
    if not manifest_path.is_file():
        report.add("Package Manifest", FAIL, f"missing: {manifest_path}")
    else:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        count = int(manifest.get("package_count", 0))
        report.add(
            "Package Manifest",
            PASS if count > 0 else FAIL,
            f"package_count={count}",
        )

    for item in RUNTIME_ITEMS:
        report.add(item, NOT_TESTED, "requires QEMU/hardware run; not provable from ISO alone")

    return _document(report, iso_path, digest, volume_id)


def _document(report: Report, iso_path: Path, digest: str, volume_id: str) -> dict[str, object]:
    return {
        "iso": str(iso_path),
        "iso_size_bytes": iso_path.stat().st_size if iso_path.is_file() else 0,
        "sha256": digest,
        "volume_id": volume_id,
        "architecture": ARCHITECTURE,
        "checks": report.checks,
        "overall": report.overall(),
        "generated_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="repository root (autodetected by default)")
    parser.add_argument("--iso", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, default=Path("build/iso"))
    parser.add_argument("--report", type=Path, help="report JSON path")
    parser.add_argument("--expected-version", help="defaults to VERSION file value")
    parser.add_argument("--json", action="store_true", help="print report JSON to stdout")
    args = parser.parse_args(argv)

    try:
        root = args.root or repo_root()
        version = args.expected_version or read_version(root)
        document = validate(args.iso, args.output_dir, version)
    except (MetadataError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    report_path = args.report or args.output_dir / "validation-report.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    if args.json:
        print(json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        checks = cast("list[dict[str, str]]", document["checks"])
        for check in checks:
            print(f"[{check['status']}] {check['name']}: {check['detail']}")
        print(f"Overall: {document['overall']}")
        print(f"Report: {report_path}")
    return 0 if document["overall"] != FAIL else 1


if __name__ == "__main__":
    raise SystemExit(main())
