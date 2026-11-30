"""Tests for the read-only live-build configuration check."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AUTO_CONFIG = ROOT / "config" / "live-build" / "auto" / "config"


def run_config(extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env.pop("LXOS_DEBIAN_MIRROR", None)
    env.pop("LXOS_SECURITY_MIRROR", None)
    env.pop("LXOS_CACHE", None)
    env.pop("LXOS_BOOTLOADERS", None)
    env.pop("LXOS_UEFI_SECURE_BOOT", None)
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [str(AUTO_CONFIG), "--check"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def test_config_check_succeeds_without_lb() -> None:
    result = run_config()
    assert result.returncode == 0, result.stderr
    for expected in (
        "trixie",
        "amd64",
        "iso-hybrid",
        "syslinux grub-efi",
        "noroot username=lxos",
        "Check level:       static (no lb config executed)",
        "Static config check: PASS",
        "live_build_config = NOT VERIFIED (lb config was not executed)",
        # Compatibility alias for pre-LXOS-003 callers.
        "Config check: PASS",
    ):
        assert expected in result.stdout, expected


def test_config_reads_version_from_version_file() -> None:
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    assert version == "0.2.0-dev"
    result = run_config()
    assert version in result.stdout


def test_config_rejects_unofficial_mirror() -> None:
    result = run_config({"LXOS_DEBIAN_MIRROR": "http://mirror.example.org/debian"})
    assert result.returncode != 0
    assert "拒绝非官方 Debian 镜像" in result.stderr


def test_config_rejects_invalid_secure_boot_value() -> None:
    result = run_config({"LXOS_UEFI_SECURE_BOOT": "maybe"})
    assert result.returncode != 0
    assert "LXOS_UEFI_SECURE_BOOT" in result.stderr


def test_config_never_disables_package_authentication() -> None:
    text = AUTO_CONFIG.read_text(encoding="utf-8")
    assert "--chroot-filesystem=squashfs" in text
    assert "--apt-secure=true" in text
    assert "--apt-secure false" not in text
    assert "apt-secure=false" not in text


def test_unsupported_live_build_flags_are_conditional() -> None:
    text = AUTO_CONFIG.read_text(encoding="utf-8")
    assert "lb_supports_option()" in text
    for flag in (
        "--chroot-squashfs-compression-type=zstd",
        "--bootloaders=${BOOTLOADERS}",
        "--uefi-secure-boot=${UEFI_SECURE_BOOT}",
        "--updates=true",
        "--image-name=${LXOS_ISO_BASENAME}",
    ):
        assert flag in text
        assert "if lb_supports_option" in text


def test_debian_mode_is_locked_and_explicit() -> None:
    text = AUTO_CONFIG.read_text(encoding="utf-8")
    assert 'MODE="debian"' in text
    assert "--mode=${MODE}" in text
    assert 'lb_supports_option "--mode"' in text


def test_debian_installer_flavour_has_compatible_fallback() -> None:
    text = AUTO_CONFIG.read_text(encoding="utf-8")
    assert "--debian-installer=false" in text
    assert 'LB_ARGS+=("--debian-installer=${DEBIAN_INSTALLER}")' in text
    assert "debian-installer" in text


def test_linux_packages_flag_is_explicit_and_conditional() -> None:
    text = AUTO_CONFIG.read_text(encoding="utf-8")
    assert 'if lb_supports_option "--linux-packages"' in text
    assert 'LB_ARGS+=("--linux-packages=linux-image")' in text


def test_security_suite_uses_explicit_debian_security_list() -> None:
    text = AUTO_CONFIG.read_text(encoding="utf-8")
    assert '"--security=false"' in text
    assert '"--security=true"' not in text
    security_list = (
        ROOT / "config" / "live-build" / "config" / "archives" / "lxos-security.list.chroot"
    )
    assert security_list.is_file()
    content = security_list.read_text(encoding="utf-8")
    assert "@DISTRIBUTION@-security" in content
    assert "@ARCHIVE_AREAS@" in content
    assert "trixie/updates" not in content


def test_isolinux_bootloader_is_in_tracked_chroot_package_list() -> None:
    base = ROOT / "config" / "live-build" / "config" / "package-lists" / "lxos-base.list.chroot"
    content = base.read_text(encoding="utf-8")
    assert "isolinux" in content
