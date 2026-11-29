"""Tests for the Debian package lists and live-user security settings."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LISTS = ROOT / "config" / "live-build" / "config" / "package-lists"
LIST_NAMES = (
    "lxos-base.list.chroot",
    "lxos-desktop.list.chroot",
    "lxos-chinese.list.chroot",
    "lxos-network.list.chroot",
    "lxos-tools.list.chroot",
)
PACKAGE_RE = re.compile(r"^[a-z0-9][a-z0-9+.-]*$")


def packages(name: str) -> list[str]:
    text = (LISTS / name).read_text(encoding="utf-8")
    return [
        line.strip()
        for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


def test_all_lists_exist() -> None:
    for name in LIST_NAMES:
        assert (LISTS / name).is_file(), name


def test_package_names_are_valid_and_unique() -> None:
    seen: set[str] = set()
    for name in LIST_NAMES:
        entries = packages(name)
        assert entries, f"{name} is empty"
        for package in entries:
            assert PACKAGE_RE.fullmatch(package), f"invalid name in {name}: {package}"
            assert package not in seen, f"duplicate package: {package}"
            seen.add(package)


def test_required_components_are_present() -> None:
    all_packages = {package for name in LIST_NAMES for package in packages(name)}
    required = {
        "systemd",
        "xfce4",
        "lightdm",
        "firefox-esr",
        "locales",
        "fonts-noto-cjk",
        "fcitx5",
        "network-manager",
        "pipewire",
        "polkitd",
    }
    assert required <= all_packages, required - all_packages


def test_no_insecure_or_server_packages() -> None:
    all_packages = {package for name in LIST_NAMES for package in packages(name)}
    assert "openssh-server" not in all_packages
    assert "dropbear" not in all_packages


def test_live_user_has_no_unrestricted_sudo() -> None:
    config = (ROOT / "config" / "live-build" / "auto" / "config").read_text(encoding="utf-8")
    assert "noroot username=lxos" in config
    includes = ROOT / "config" / "live-build" / "config" / "includes.chroot"
    for path in includes.rglob("*"):
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                assert "NOPASSWD" not in stripped, path


def test_no_third_party_apt_sources() -> None:
    sources = ROOT / "config" / "live-build" / "config" / "archives"
    if sources.is_dir():
        for path in sources.rglob("*"):
            if path.is_file():
                text = path.read_text(encoding="utf-8", errors="replace")
                assert "debian.org" in text or not text.strip()
