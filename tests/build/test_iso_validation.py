"""Structural ISO validation tests with a fake xorriso file listing."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ISO_CHECK = ROOT / "tools" / "iso_check.py"
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()

# Raw bytes deliberately contain every path marker. They must never be used as
# file-existence evidence.
RAW_MARKERS = (
    b"live/vmlinuz",
    b"live/initrd.img",
    b"live/filesystem.squashfs",
    b"efi/boot/bootx64.efi",
    b"efi/debian/grubx64.efi",
    b"isolinux/isolinux.bin",
    b"boot/grub/grub.cfg",
    b"isolinux/live.cfg",
)

FULL_LISTING = (
    "/EFI/BOOT/BOOTX64.EFI",
    "/EFI/DEBIAN/GRUBX64.EFI",
    "/boot/grub/efi.img",
    "/boot/grub/grub.cfg",
    "/isolinux/live.cfg",
    "/live/vmlinuz-6.1.0",
    "/live/initrd.img-6.1.0",
    "/live/filesystem.squashfs",
    "/isolinux/isolinux.bin",
)


def make_synthetic_iso(path: Path) -> None:
    data = bytearray(128 * 1024)
    data[0x8000] = 1
    volume_id = b"LXOS_020".ljust(32, b" ")
    data[0x8028 : 0x8028 + 32] = volume_id
    for offset in (0x8001, 0x8801, 0x9001):
        data[offset : offset + 5] = b"CD001"
    payload = b"\0".join(RAW_MARKERS)
    data[0x10000 : 0x10000 + len(payload)] = payload
    path.write_bytes(data)


def write_metadata(output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "build-info.json").write_text(json.dumps({"version": VERSION}), encoding="utf-8")
    (output_dir / "package-manifest.json").write_text(
        json.dumps({"package_count": 2}), encoding="utf-8"
    )


ELTORITO_REPORT = """\
El Torito catalog : 555123 1
El Torito cat path : /isolinux/boot.cat
El Torito boot img : 1 BIOS y none 0x0000 0x00 4 404
El Torito boot img : 2 UEFI y none 0x0000 0x00 1280 84
El Torito img path : 1 /isolinux/isolinux.bin
El Torito img path : 2 /boot/grub/efi.img
"""


def make_fake_xorriso(
    path: Path, listing: tuple[str, ...] = FULL_LISTING, *, fail: bool = False
) -> Path:
    # Real xorriso quotes each path with single quotes; the validator must
    # strip those quotes before matching file checks.
    lines = "\n".join(f"'{item}'" for item in listing)
    script = (
        "#!/bin/sh\n"
        f"[ -n {json.dumps(str(fail))} ] && [ {json.dumps(str(fail))} = True ] && exit 1\n"
        "while [ $# -gt 0 ]; do\n"
        '    case "$1" in\n'
        "        -find) printf '%b\\n' " + json.dumps(lines) + "; exit 0 ;;\n"
        "        -report_el_torito) cat <<'ELTORITO'\n"
        + ELTORITO_REPORT
        + "ELTORITO\n        exit 0 ;;\n"
        + "        -extract) shift; shift; printf 'fake squashfs\\n' > \"$1\"; exit 0 ;;\n"
        "        -osirrox) shift ;;\n"
        "    esac\n"
        "    shift\n"
        "done\n"
        "echo 'unsupported xorriso invocation' >&2\n"
        "exit 1\n"
    )
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)
    return path


def make_fake_unsquashfs(
    path: Path, *, superblock_fail: bool = False, no_identity: bool = False
) -> Path:
    sb_line = "squashfs version 4.0" if not superblock_fail else "corrupt superblock"
    identity = "" if no_identity else "squashfs-root/etc/lxos-release"
    script = (
        "#!/bin/sh\n"
        'for arg in "$@"; do\n'
        '    case "$arg" in\n'
        f"        -s) echo {json.dumps(sb_line)}; "
        f"{'exit 1' if superblock_fail else 'exit 0'} ;;\n"
        f"        -ll) printf '%s\\n' {json.dumps(identity)}; exit 0 ;;\n"
        "    esac\n"
        "done\n"
        "exit 1\n"
    )
    path.write_text(script, encoding="utf-8")
    path.chmod(0o755)
    return path


def validate(
    iso: Path,
    output_dir: Path,
    *,
    xorriso: Path | str | None = None,
    unsquashfs: Path | None = None,
    squashfs: bool = False,
) -> tuple[int, dict[str, object]]:
    cmd = [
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
    ]
    if xorriso is not None:
        cmd += ["--xorriso", str(xorriso)]
    if unsquashfs is not None:
        cmd += ["--unsquashfs", str(unsquashfs)]
    if squashfs:
        cmd.append("--check-squashfs-superblock")
    result = subprocess.run(
        cmd,
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    report = json.loads((output_dir / "validation-report.json").read_text(encoding="utf-8"))
    return result.returncode, report


def statuses(report: dict[str, object]) -> dict[str, str]:
    return {item["name"]: item["status"] for item in report["checks"]}  # type: ignore[union-attr]


def test_synthetic_iso_passes_with_real_xorriso_listing(tmp_path: Path) -> None:
    iso = tmp_path / "lxos.iso"
    make_synthetic_iso(iso)
    output = tmp_path / "out"
    write_metadata(output)
    fake = make_fake_xorriso(tmp_path / "xorriso")
    returncode, report = validate(iso, output, xorriso=fake)
    assert returncode == 0, report
    assert report["overall"] == "PASS"
    checks = statuses(report)
    assert checks["ISO9660 file type"] == "PASS"
    assert checks["xorriso available"] == "PASS"
    assert checks["Kernel"] == "PASS"
    assert checks["EFI boot image"] == "PASS"
    assert checks["SquashFS"] == "PASS"
    assert report["evidence_method"] == (
        "xorriso ISO9660 file listing + El Torito catalog (raw byte markers are not evidence)"
    )
    assert checks["El Torito catalog"] == "PASS"
    assert checks["BIOS El Torito entry"] == "PASS"
    assert checks["UEFI El Torito entry"] == "PASS"
    assert checks["EFI architecture"] == "PASS"


def test_raw_byte_markers_are_not_file_evidence(tmp_path: Path) -> None:
    iso = tmp_path / "lxos.iso"
    make_synthetic_iso(iso)
    output = tmp_path / "out"
    write_metadata(output)
    returncode, report = validate(iso, output, xorriso="/nonexistent/xorriso")
    assert returncode != 0
    assert report["overall"] == "BLOCKED"
    checks = statuses(report)
    assert checks["xorriso available"] == "BLOCKED"
    for name in ("Kernel", "EFI boot image", "GRUB config", "SquashFS"):
        assert checks[name] == "BLOCKED"


def test_missing_iso_fails_loudly(tmp_path: Path) -> None:
    output = tmp_path / "out"
    write_metadata(output)
    returncode, report = validate(tmp_path / "missing.iso", output)
    assert returncode != 0
    assert report["overall"] == "FAIL"


def test_empty_and_invalid_iso_fail(tmp_path: Path) -> None:
    output = tmp_path / "out"
    write_metadata(output)
    empty = tmp_path / "empty.iso"
    empty.write_bytes(b"")
    assert validate(empty, output)[1]["overall"] == "FAIL"
    invalid = tmp_path / "invalid.iso"
    invalid.write_bytes(b"not an iso" * 100)
    assert validate(invalid, output)[1]["overall"] == "FAIL"


def test_missing_required_files_fail_independently(tmp_path: Path) -> None:
    iso = tmp_path / "lxos.iso"
    make_synthetic_iso(iso)
    output = tmp_path / "out"
    write_metadata(output)
    partial = ("/boot/grub/grub.cfg", "/isolinux/live.cfg", "/live/initrd.img-6.1.0")
    fake = make_fake_xorriso(tmp_path / "xorriso", partial)
    _, report = validate(iso, output, xorriso=fake)
    checks = statuses(report)
    assert report["overall"] == "FAIL"
    assert checks["GRUB config"] == "PASS"
    assert checks["EFI boot image"] == "FAIL"
    assert checks["EFI bootloader"] == "FAIL"
    assert checks["Kernel"] == "FAIL"
    assert checks["SquashFS"] == "FAIL"


def test_one_file_cannot_satisfy_two_independent_checks(tmp_path: Path) -> None:
    iso = tmp_path / "lxos.iso"
    make_synthetic_iso(iso)
    output = tmp_path / "out"
    write_metadata(output)
    fake = make_fake_xorriso(tmp_path / "xorriso", ("/boot/grub/grub.cfg",))
    _, report = validate(iso, output, xorriso=fake)
    checks = statuses(report)
    assert checks["GRUB config"] == "PASS"
    assert checks["Live boot config"] == "FAIL"
    assert report["overall"] == "FAIL"


def test_xorriso_execution_failure_is_fail(tmp_path: Path) -> None:
    iso = tmp_path / "lxos.iso"
    make_synthetic_iso(iso)
    output = tmp_path / "out"
    write_metadata(output)
    fake = make_fake_xorriso(tmp_path / "xorriso", fail=True)
    _, report = validate(iso, output, xorriso=fake)
    assert report["overall"] == "FAIL"
    assert statuses(report)["ISO filesystem listing"] == "FAIL"


def test_squashfs_superblock_and_identity_are_checked(tmp_path: Path) -> None:
    iso = tmp_path / "lxos.iso"
    make_synthetic_iso(iso)
    output = tmp_path / "out"
    write_metadata(output)
    xorriso = make_fake_xorriso(tmp_path / "xorriso")
    unsquashfs = make_fake_unsquashfs(tmp_path / "unsquashfs")
    _, report = validate(iso, output, xorriso=xorriso, unsquashfs=unsquashfs, squashfs=True)
    checks = statuses(report)
    assert checks["SquashFS superblock"] == "PASS"
    assert checks["System identity in SquashFS"] == "PASS"


def test_corrupt_squashfs_superblock_fails(tmp_path: Path) -> None:
    iso = tmp_path / "lxos.iso"
    make_synthetic_iso(iso)
    output = tmp_path / "out"
    write_metadata(output)
    xorriso = make_fake_xorriso(tmp_path / "xorriso")
    unsquashfs = make_fake_unsquashfs(tmp_path / "unsquashfs", superblock_fail=True)
    _, report = validate(iso, output, xorriso=xorriso, unsquashfs=unsquashfs, squashfs=True)
    checks = statuses(report)
    assert checks["SquashFS superblock"] == "FAIL"
    assert checks["System identity in SquashFS"] == "NOT_TESTED"


def test_runtime_items_are_never_claimed_as_passed(tmp_path: Path) -> None:
    iso = tmp_path / "lxos.iso"
    make_synthetic_iso(iso)
    output = tmp_path / "out"
    write_metadata(output)
    fake = make_fake_xorriso(tmp_path / "xorriso")
    _, report = validate(iso, output, xorriso=fake)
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
    checks = statuses(report)
    for item in runtime:
        assert checks[item] == "NOT_TESTED"


def test_unreadable_iso_fails(tmp_path: Path) -> None:
    if os.geteuid() == 0:
        return
    iso = tmp_path / "lxos.iso"
    make_synthetic_iso(iso)
    iso.chmod(0o000)
    output = tmp_path / "out"
    write_metadata(output)
    fake = make_fake_xorriso(tmp_path / "xorriso")
    returncode, report = validate(iso, output, xorriso=fake)
    assert returncode != 0
    assert statuses(report)["SHA256"] == "FAIL"
