#!/usr/bin/env python3
"""Structural validation of an LX OS live ISO using real ISO filesystem data.

The old implementation searched raw ISO bytes for path-like strings. That can
never prove that a file exists at a directory path. This implementation asks
xorriso for the actual ISO9660 file list and assigns every matched path to at
most one independent check. Raw-byte markers are explicitly not evidence.

Runtime behaviour (UEFI boot, desktop, Chinese input) cannot be proven from an
ISO image; those items stay NOT_TESTED.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from boot_status import BLOCKED, FAIL, NOT_VERIFIED, PASS, SKIP, WARN
from lxos_meta import ARCHITECTURE, MetadataError, read_version, repo_root

NOT_TESTED = "NOT_TESTED"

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

# Candidate paths are lowercase and matched as prefixes of the real xorriso
# listing. File existence and El Torito bootability are deliberately separate:
# an efi.img file on the ISO is not proof that the firmware can boot it.
FILE_CHECKS: tuple[tuple[str, tuple[str, ...], bool], ...] = (
    (
        "EFI boot image",
        ("boot/grub/efi.img", "efi/boot/efi.img", "isolinux/efi.img"),
        True,
    ),
    (
        "EFI bootloader",
        (
            "efi/debian/grubx64.efi",
            "efi/boot/grubx64.efi",
            # Debian live-build installs GRUB itself as the fallback EFI image.
            "efi/boot/bootx64.efi",
            "efi/ubuntu/grubx64.efi",
            "efi/grub/grubx64.efi",
        ),
        True,
    ),
    ("GRUB config", ("boot/grub/grub.cfg", "grub/grub.cfg"), True),
    (
        "Live boot config",
        ("isolinux/live.cfg", "live/live.cfg", "live/boot.cfg", "syslinux/live.cfg"),
        True,
    ),
    ("Kernel", ("live/vmlinuz",), True),
    ("initramfs", ("live/initrd.img", "live/initrd"), True),
    ("SquashFS", ("live/filesystem.squashfs",), True),
    ("BIOS bootloader", ("isolinux/isolinux.bin", "syslinux/isolinux.bin"), False),
)

# Required checks that must be PASS in a real LX OS ISO. BIOS is optional
# because a UEFI-only build is a valid configuration.
REQUIRED_FILE_CHECKS = tuple(name for name, _, required in FILE_CHECKS if required)

EL_TORITO_CHECKS = (
    "El Torito catalog",
    "BIOS El Torito entry",
    "UEFI El Torito entry",
    "EFI architecture",
)

# Only these checks decide the overall result. Runtime items stay NOT_TESTED
# and optional BIOS/SquashFS-detail checks must not turn a valid ISO into SKIP.
DECISIVE_CHECKS = (
    "ISO exists",
    "SHA256",
    "ISO9660 file type",
    "ISO volume identity",
    "xorriso available",
    "ISO filesystem listing",
    *REQUIRED_FILE_CHECKS,
    *EL_TORITO_CHECKS,
    "Build Info",
    "Package Manifest",
)


class IsoToolError(RuntimeError):
    """Raised when an external ISO inspection tool cannot be used."""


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


def resolve_tool(explicit: str | None, name: str) -> str | None:
    """Return an explicit executable tool path or locate it on PATH."""
    if explicit:
        return explicit if Path(explicit).is_file() and os.access(explicit, os.X_OK) else None
    return shutil.which(name)


def list_iso_files(iso_path: Path, xorriso: str) -> list[str]:
    """Return real ISO9660 file paths using xorriso, not byte scanning."""
    try:
        result = subprocess.run(
            [xorriso, "-indev", str(iso_path), "-find", "/", "-type", "f"],
            capture_output=True,
            text=True,
            check=False,
            timeout=180,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise IsoToolError(f"xorriso execution failed: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        last = detail[-1] if detail else "no output"
        raise IsoToolError(f"xorriso exited {result.returncode}: {last}")
    paths: set[str] = set()
    for line in result.stdout.splitlines():
        item = line.strip()
        if not item:
            continue
        # xorriso quotes paths with single quotes (e.g. '/live/vmlinuz').
        if len(item) >= 2 and item.startswith("'") and item.endswith("'"):
            item = item[1:-1]
        paths.add(item.lstrip("/"))
    return sorted(paths)


@dataclass(frozen=True)
class ElToritoEntry:
    """One boot entry from the real ISO9660 El Torito catalog."""

    index: int
    platform: str
    bootable: bool
    media: str
    image_path: str


def read_eltorito(iso_path: Path, xorriso: str) -> dict[str, object]:
    """Read the real El Torito catalog with ``xorriso -report_el_torito plain``.

    The ``plain`` report exits 0. The ``as_mkisofs`` form exits 32 on some
    images because it tries to reproduce an Apple Partition Map, so it is not
    used as decisive evidence.
    """
    try:
        result = subprocess.run(
            [xorriso, "-indev", str(iso_path.resolve()), "-report_el_torito", "plain"],
            capture_output=True,
            text=True,
            check=False,
            timeout=180,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise IsoToolError(f"xorriso El Torito report failed: {exc}") from exc
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip().splitlines()
        last = detail[-1] if detail else "no output"
        raise IsoToolError(f"xorriso El Torito report exited {result.returncode}: {last}")

    catalog = ""
    catalog_path = ""
    images: dict[int, str] = {}
    boot_lines: list[tuple[int, str, bool, str]] = []
    for raw in result.stdout.splitlines():
        line = raw.strip()
        catalog_match = re.match(r"El Torito catalog\s*:\s*(\d+)\s+(\d+)", line)
        if catalog_match:
            catalog = f"block {catalog_match.group(1)} entries {catalog_match.group(2)}"
            continue
        path_match = re.match(r"El Torito cat path\s*:\s*(\S+)", line)
        if path_match:
            catalog_path = path_match.group(1)
            continue
        image_match = re.match(r"El Torito img path\s*:\s*(\d+)\s+(\S+)", line)
        if image_match:
            images[int(image_match.group(1))] = image_match.group(2).lstrip("/")
            continue
        boot_match = re.match(
            r"El Torito boot img\s*:\s*(\d+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)", line
        )
        if boot_match:
            boot_lines.append(
                (
                    int(boot_match.group(1)),
                    boot_match.group(2).upper(),
                    boot_match.group(3).lower() == "y",
                    boot_match.group(4),
                )
            )
    entries = [
        ElToritoEntry(
            index=index,
            platform=platform,
            bootable=bootable,
            media=media,
            image_path=images.get(index, ""),
        )
        for index, platform, bootable, media in boot_lines
    ]
    return {
        "catalog": catalog,
        "catalog_path": catalog_path,
        "entries": [asdict(item) for item in entries],
        "raw": result.stdout.strip(),
    }


def check_eltorito(
    report: dict[str, object], matched: dict[str, str | None]
) -> dict[str, tuple[str, str]]:
    """Turn El Torito evidence into independent, auditable check results."""
    catalog = str(report.get("catalog", ""))
    catalog_path = str(report.get("catalog_path", ""))
    raw_entries = cast("list[dict[str, object]]", report.get("entries", []))
    entries = [
        ElToritoEntry(
            index=int(str(item.get("index", 0))),
            platform=str(item.get("platform", "")),
            bootable=bool(item.get("bootable", False)),
            media=str(item.get("media", "")),
            image_path=str(item.get("image_path", "")),
        )
        for item in raw_entries
    ]

    def result(status: str, detail: str) -> tuple[str, str]:
        return status, detail

    checks: dict[str, tuple[str, str]] = {}
    checks["El Torito catalog"] = (
        result(PASS, f"catalog {catalog}; path={catalog_path}")
        if catalog
        else result(FAIL, "no El Torito catalog entry in xorriso report")
    )

    bios = [item for item in entries if item.platform == "BIOS" and item.bootable]
    bios_image = (matched.get("BIOS bootloader") or "").lower()
    if bios and bios_image and any(item.image_path.lower() == bios_image for item in bios):
        checks["BIOS El Torito entry"] = result(
            PASS, f"bootable BIOS entry #{bios[0].index} -> /{bios[0].image_path}"
        )
    elif bios:
        checks["BIOS El Torito entry"] = result(
            FAIL,
            f"BIOS entry exists but does not match a real bootloader file: /{bios[0].image_path}",
        )
    else:
        checks["BIOS El Torito entry"] = result(FAIL, "no bootable BIOS El Torito entry")

    uefi = [item for item in entries if item.platform == "UEFI" and item.bootable]
    uefi_image = (matched.get("EFI boot image") or "").lower()
    if uefi and uefi_image and any(item.image_path.lower() == uefi_image for item in uefi):
        checks["UEFI El Torito entry"] = result(
            PASS, f"bootable UEFI entry #{uefi[0].index} -> /{uefi[0].image_path}"
        )
    elif uefi:
        checks["UEFI El Torito entry"] = result(
            FAIL, f"UEFI entry exists but image is missing from ISO list: /{uefi[0].image_path}"
        )
    else:
        checks["UEFI El Torito entry"] = result(FAIL, "no bootable UEFI El Torito entry")

    boot_loader = matched.get("EFI bootloader") or ""
    if ARCHITECTURE == "amd64" and re.search(r"x64", boot_loader.lower()):
        checks["EFI architecture"] = result(PASS, f"x86_64 UEFI bootloader /{boot_loader}")
    else:
        checks["EFI architecture"] = result(
            FAIL, f"no x86_64 UEFI bootloader for architecture {ARCHITECTURE}"
        )
    return checks


def match_checks(paths: list[str]) -> dict[str, str | None]:
    """Match each independent check to a unique real file path."""
    lowered = [(path.lower(), path) for path in paths]
    used: set[str] = set()
    matched: dict[str, str | None] = {}
    for name, candidates, _ in FILE_CHECKS:
        hit: str | None = None
        for candidate in candidates:
            for lower, original in lowered:
                if not lower.startswith(candidate):
                    continue
                # Every independent file check must resolve to a distinct real
                # path; El Torito bootability is verified separately below.
                if original in used:
                    continue
                hit = original
                break
            if hit is not None:
                break
        if hit is not None:
            used.add(hit)
        matched[name] = hit
    return matched


def check_squashfs_contents(
    iso_path: Path,
    squashfs_path: str,
    xorriso: str,
    unsquashfs: str,
) -> tuple[str, str, str, str]:
    """Extract the real SquashFS to a temp dir and inspect it read-only.

    Returns (superblock_status, superblock_detail, identity_status,
    identity_detail). Extraction is bounded by available disk space and the
    temporary directory is always removed.
    """
    with tempfile.TemporaryDirectory(prefix="lxos-iso-check-") as tmp:
        workdir = Path(tmp)
        extracted = workdir / Path(squashfs_path).name
        try:
            result = subprocess.run(
                [
                    xorriso,
                    "-indev",
                    str(iso_path.resolve()),
                    "-osirrox",
                    "on",
                    "-extract",
                    f"/{squashfs_path}",
                    str(extracted),
                ],
                cwd=workdir,
                capture_output=True,
                text=True,
                check=False,
                timeout=300,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return BLOCKED, f"squashfs extraction failed: {exc}", NOT_TESTED, "no extracted content"
        if result.returncode != 0:
            return (
                FAIL,
                f"xorriso extraction exited {result.returncode}",
                NOT_TESTED,
                "no extracted content",
            )

        if not extracted.is_file() or extracted.stat().st_size == 0:
            return (
                FAIL,
                "extracted squashfs is missing or empty",
                NOT_TESTED,
                "no extracted content",
            )
        if shutil.disk_usage(workdir).free < extracted.stat().st_size * 2:
            return (
                WARN,
                "insufficient disk space for full squashfs validation",
                NOT_TESTED,
                "no extracted content",
            )
        try:
            superblock = subprocess.run(
                [unsquashfs, "-s", "-no-progress", str(extracted)],
                capture_output=True,
                text=True,
                check=False,
                timeout=300,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return (
                BLOCKED,
                f"unsquashfs execution failed: {exc}",
                NOT_TESTED,
                "no extracted content",
            )
        sb_status = PASS if superblock.returncode == 0 else FAIL
        sb_detail = (superblock.stdout or superblock.stderr).strip().splitlines()
        sb_text = sb_detail[0] if sb_detail else "no output"
        if sb_status == FAIL:
            return (
                sb_status,
                f"unsquashfs exited {superblock.returncode}: {sb_text}",
                NOT_TESTED,
                "no extracted content",
            )

        try:
            listing = subprocess.run(
                [unsquashfs, "-ll", "-no-progress", str(extracted)],
                capture_output=True,
                text=True,
                check=False,
                timeout=300,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return sb_status, sb_text, BLOCKED, f"unsquashfs listing failed: {exc}"
        identity_lines = [
            line
            for line in listing.stdout.splitlines()
            if "/etc/lxos-release" in line or "etc/lxos-release" in line
        ]
        if listing.returncode == 0 and identity_lines:
            return (
                sb_status,
                sb_text,
                PASS,
                f"identity found in squashfs: {identity_lines[0].strip()[:160]}",
            )
        return sb_status, sb_text, FAIL, "etc/lxos-release not found in SquashFS"


@dataclass
class Report:
    """Collect check results and compute an honest overall status."""

    checks: list[dict[str, str]]

    def __init__(self) -> None:
        self.checks = []

    def add(self, name: str, status: str, detail: str) -> None:
        self.checks.append({"name": name, "status": status, "detail": detail})

    def overall(self, required: tuple[str, ...]) -> str:
        statuses = {
            item["name"]: item["status"] for item in self.checks if item["name"] in required
        }
        for negative in (FAIL, BLOCKED, WARN, NOT_TESTED, SKIP, NOT_VERIFIED):
            if negative in statuses.values():
                return negative
        if all(statuses.get(name) == PASS for name in required):
            return PASS
        return NOT_VERIFIED


def validate(
    iso_path: Path,
    output_dir: Path,
    expected_version: str,
    *,
    xorriso: str | None = None,
    unsquashfs: str | None = None,
    check_squashfs: bool = False,
) -> dict[str, object]:
    """Run all structural checks and return a report document."""
    report = Report()
    required = DECISIVE_CHECKS
    boot_structure: dict[str, object] = {}

    if not iso_path.is_file():
        report.add("ISO exists", FAIL, f"not found: {iso_path}")
        return _document(report, iso_path, "", "", required, boot_structure)
    size = iso_path.stat().st_size
    if size <= 0:
        report.add("ISO exists", FAIL, "file is empty")
        return _document(report, iso_path, "", "", required, boot_structure)
    report.add("ISO exists", PASS, f"{size} bytes")

    try:
        digest = sha256_file(iso_path)
    except OSError as exc:
        report.add("SHA256", FAIL, f"cannot read ISO: {exc}")
        return _document(report, iso_path, "", "", required, boot_structure)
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

    tool = resolve_tool(xorriso, "xorriso")
    if tool is None:
        report.add(
            "xorriso available", BLOCKED, "xorriso not installed; no ISO filesystem evidence"
        )
        for name, _, _ in FILE_CHECKS:
            report.add(name, BLOCKED, "no xorriso file listing; raw markers are not evidence")
        for name in EL_TORITO_CHECKS:
            report.add(name, BLOCKED, "no xorriso El Torito report")
        report.add("SquashFS superblock", NOT_TESTED, "requires xorriso and unsquashfs extraction")
        report.add("System identity in SquashFS", NOT_TESTED, "requires extracted SquashFS")
    else:
        report.add("xorriso available", PASS, tool)
        try:
            paths = list_iso_files(iso_path, tool)
        except IsoToolError as exc:
            report.add("ISO filesystem listing", FAIL, str(exc))
            for name, _, _ in FILE_CHECKS:
                report.add(name, FAIL, "ISO filesystem listing unavailable")
            for name in EL_TORITO_CHECKS:
                report.add(name, FAIL, "ISO filesystem listing unavailable")
            report.add("SquashFS superblock", NOT_TESTED, "no reliable SquashFS file")
            report.add("System identity in SquashFS", NOT_TESTED, "no reliable SquashFS file")
        else:
            report.add("ISO filesystem listing", PASS, f"{len(paths)} files from xorriso")
            matched = match_checks(paths)
            for name, _, mandatory in FILE_CHECKS:
                hit = matched.get(name)
                if hit:
                    report.add(name, PASS, f"real ISO path: /{hit}")
                elif mandatory:
                    report.add(name, FAIL, "no matching file in xorriso listing")
                else:
                    report.add(name, SKIP, "optional in this build configuration")

            try:
                boot_structure = read_eltorito(iso_path, tool)
            except IsoToolError as exc:
                for name in EL_TORITO_CHECKS:
                    report.add(name, FAIL, str(exc))
            else:
                for name, (status, detail) in check_eltorito(boot_structure, matched).items():
                    report.add(name, status, detail)

            squashfs_path = matched.get("SquashFS")
            if check_squashfs and squashfs_path:
                squash_tool = resolve_tool(unsquashfs, "unsquashfs")
                if squash_tool is None:
                    report.add("SquashFS superblock", BLOCKED, "unsquashfs not installed")
                    report.add("System identity in SquashFS", BLOCKED, "unsquashfs not installed")
                else:
                    sb_status, sb_detail, id_status, id_detail = check_squashfs_contents(
                        iso_path, squashfs_path, tool, squash_tool
                    )
                    report.add("SquashFS superblock", sb_status, sb_detail)
                    report.add("System identity in SquashFS", id_status, id_detail)
            else:
                report.add(
                    "SquashFS superblock",
                    NOT_TESTED,
                    "use --check-squashfs-superblock in a resource-adequate build environment",
                )
                report.add(
                    "System identity in SquashFS", NOT_TESTED, "requires SquashFS extraction"
                )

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
        report.add("Package Manifest", PASS if count > 0 else FAIL, f"package_count={count}")

    for item in RUNTIME_ITEMS:
        report.add(item, NOT_TESTED, "requires QEMU/hardware run; not provable from ISO alone")

    return _document(report, iso_path, digest, volume_id, required, boot_structure)


def _document(
    report: Report,
    iso_path: Path,
    digest: str,
    volume_id: str,
    required: tuple[str, ...] = (),
    boot_structure: dict[str, object] | None = None,
) -> dict[str, object]:
    return {
        "iso": str(iso_path),
        "iso_size_bytes": iso_path.stat().st_size if iso_path.is_file() else 0,
        "sha256": digest,
        "volume_id": volume_id,
        "architecture": ARCHITECTURE,
        "evidence_method": (
            "xorriso ISO9660 file listing + El Torito catalog (raw byte markers are not evidence)"
        ),
        "boot_structure": boot_structure or {},
        "required_checks": list(required),
        "checks": report.checks,
        "overall": report.overall(required),
        "generated_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def _cli_exit(status: str) -> int:
    return {
        PASS: 0,
        FAIL: 1,
        BLOCKED: 2,
        WARN: 1,
        NOT_TESTED: 1,
        NOT_VERIFIED: 1,
        SKIP: 1,
    }.get(status, 5)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="repository root (autodetected by default)")
    parser.add_argument("--iso", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, default=Path("build/iso"))
    parser.add_argument("--report", type=Path, help="report JSON path")
    parser.add_argument("--expected-version", help="defaults to VERSION file value")
    parser.add_argument(
        "--xorriso", help="explicit xorriso path (for tests and dedicated builders)"
    )
    parser.add_argument("--unsquashfs", help="explicit unsquashfs path")
    parser.add_argument(
        "--check-squashfs-superblock",
        action="store_true",
        help="extract SquashFS to a temporary directory and inspect its superblock",
    )
    parser.add_argument("--json", action="store_true", help="print report JSON to stdout")
    args = parser.parse_args(argv)

    try:
        root = args.root or repo_root()
        version = args.expected_version or read_version(root)
        document = validate(
            args.iso,
            args.output_dir,
            version,
            xorriso=args.xorriso,
            unsquashfs=args.unsquashfs,
            check_squashfs=args.check_squashfs_superblock,
        )
    except (MetadataError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 4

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
    return _cli_exit(str(document["overall"]))


if __name__ == "__main__":
    raise SystemExit(main())
