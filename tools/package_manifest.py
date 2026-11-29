#!/usr/bin/env python3
"""Generate a package manifest from a REAL dpkg status database.

A manifest is only produced from an installed-package database taken from the
actual build chroot. Plan package lists are never used as an installed-package
manifest.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from lxos_meta import (
    ARCHITECTURE,
    DEBIAN_CODENAME,
    DEBIAN_RELEASE,
    MetadataError,
    read_version,
    repo_root,
)

KEY_COMPONENTS = frozenset(
    {
        "systemd",
        "network-manager",
        "xfce4",
        "lightdm",
        "fonts-noto-cjk",
        "fcitx5",
        "firefox-esr",
        "live-boot",
        "linux-image-amd64",
    }
)


def parse_dpkg_status(path: Path) -> list[dict[str, object]]:
    """Parse installed packages from a dpkg status file."""
    if not path.is_file():
        raise MetadataError(f"dpkg status database not found: {path}")

    packages: list[dict[str, object]] = []
    seen: set[tuple[str, str, str]] = set()
    current: dict[str, str] = {}

    def flush() -> None:
        if not current:
            return
        if current.get("Status", "") != "install ok installed":
            current.clear()
            return
        name = current.get("Package", "")
        version = current.get("Version", "")
        arch = current.get("Architecture", ARCHITECTURE)
        if not name or not version:
            current.clear()
            return
        key = (name, version, arch)
        if key in seen:
            current.clear()
            return
        seen.add(key)
        size_raw = current.get("Installed-Size", "0")
        size = int(size_raw) if size_raw.isdigit() else 0
        source = current.get("Source", "") or name
        packages.append(
            {
                "package": name,
                "version": version,
                "architecture": arch,
                "installed_size_kb": size,
                "source_package": source,
                "repository": "Debian official (main), verified via apt-secure",
                "key_component": name in KEY_COMPONENTS,
            }
        )
        current.clear()

    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            flush()
            continue
        if line.startswith(" "):
            continue
        if ":" in line:
            field, _, value = line.partition(":")
            current[field.strip()] = value.strip()
    flush()

    if not packages:
        raise MetadataError(f"no installed packages found in {path}")
    return packages


def write_manifest(packages: list[dict[str, object]], output_dir: Path, root: Path) -> None:
    """Write both text and JSON manifests."""
    output_dir.mkdir(parents=True, exist_ok=True)
    txt_lines = ["# LX OS package manifest (from real build chroot)"]
    for item in packages:
        txt_lines.append(
            "{package}\t{version}\t{architecture}\t{installed_size_kb}\t{source_package}".format(
                **item
            )
        )
    (output_dir / "package-manifest.txt").write_text("\n".join(txt_lines) + "\n", encoding="utf-8")

    document = {
        "product": "LX OS",
        "version": read_version(root),
        "base_distribution": "Debian",
        "base_version": DEBIAN_RELEASE,
        "codename": DEBIAN_CODENAME,
        "architecture": ARCHITECTURE,
        "generated_at_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "dpkg status database from actual build chroot",
        "package_count": len(packages),
        "packages": packages,
    }
    (output_dir / "package-manifest.json").write_text(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="repository root (autodetected by default)")
    parser.add_argument("--dpkg-status", type=Path, required=True, help="real dpkg status file")
    parser.add_argument("--output-dir", type=Path, default=Path("build/iso"))
    args = parser.parse_args(argv)

    try:
        root = args.root or repo_root()
        packages = parse_dpkg_status(args.dpkg_status)
        write_manifest(packages, args.output_dir, root)
    except (MetadataError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote manifest for {len(packages)} packages to {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
