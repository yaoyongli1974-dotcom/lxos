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
from typing import cast

import build_identity
import package_provenance as provenance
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


def collect_provenance(
    sources_dirs: list[Path],
    apt_logs: list[Path],
    apt_histories: list[Path],
    release_files: list[Path] | None = None,
    packages_indexes: list[Path] | None = None,
    deb_hash_files: list[Path] | None = None,
) -> dict[str, object]:
    """Collect all available source evidence before reading dpkg status."""
    releases_inputs = release_files or []
    index_inputs = packages_indexes or []
    hash_inputs = deb_hash_files or []
    sources: list[provenance.SourceConfig] = []
    downloads: list[provenance.DownloadRecord] = []
    history: list[provenance.DownloadRecord] = []
    for directory in sources_dirs:
        sources.extend(provenance.parse_sources_dir(directory))
    for log in apt_logs:
        downloads.extend(provenance.parse_apt_log(log))
    for record in apt_histories:
        history.extend(provenance.parse_apt_history(record))
    failures = provenance.find_signature_failures([*apt_logs, *apt_histories])
    return {
        "sources": sources,
        "downloads": downloads,
        "history": history,
        "signature_failures": failures,
        "release_evidence": provenance.parse_release_evidence(
            releases_inputs, [*apt_logs, *apt_histories], sources
        ),
        "index_records": provenance.parse_packages_index(index_inputs),
        "deb_hashes": provenance.parse_deb_hashes(hash_inputs),
    }


def parse_dpkg_status(
    path: Path, evidence: dict[str, object] | None = None
) -> list[dict[str, object]]:
    """Parse installed packages from a dpkg status file.

    Installation facts come from dpkg; source facts are attached only when
    explicit APT evidence is supplied.
    """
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
        sources = cast("list[provenance.SourceConfig]", (evidence or {}).get("sources", []))
        downloads = cast("list[provenance.DownloadRecord]", (evidence or {}).get("downloads", []))
        history = cast("list[provenance.DownloadRecord]", (evidence or {}).get("history", []))
        failures = cast("list[str]", (evidence or {}).get("signature_failures", []))
        index_records = cast(
            "list[provenance.IndexRecord]", (evidence or {}).get("index_records", [])
        )
        releases = cast(
            "list[provenance.ReleaseEvidence]", (evidence or {}).get("release_evidence", [])
        )
        hashes = cast("list[provenance.DebHashRecord]", (evidence or {}).get("deb_hashes", []))
        source_evidence = provenance.build_source_evidence(
            name,
            version,
            sources,
            downloads,
            failures,
            history,
            arch,
            index_records,
            releases,
            hashes,
        )
        packages.append(
            {
                "package": name,
                "version": version,
                "architecture": arch,
                "installed_size_kb": size,
                "source_package": source,
                "repository": source_evidence["repository"],
                "source": source_evidence,
                "source_status": source_evidence["status"],
                "source_evidence": source_evidence["evidence"],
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


def write_manifest(
    packages: list[dict[str, object]],
    output_dir: Path,
    root: Path,
    evidence: dict[str, object],
    identity: dict[str, object] | None = None,
) -> None:
    """Write both text and JSON manifests.

    When a frozen build identity is supplied, its commit/build-id/config hash
    are copied into the manifest so artifact binding can cross-check all three
    documents instead of trusting metadata regenerated after the build.
    """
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
        "installation_facts_source": "dpkg status database (installed packages only)",
        "provenance_model": (
            "dpkg installation facts + S0-S4 APT evidence ladder "
            "(download, Packages index, Release signature, DEB SHA256)"
        ),
        "provenance_summary": provenance.summarise(packages),
        "provenance_level_summary": provenance.summarise_levels(packages),
        "provenance_sources_configured": len(
            cast("list[provenance.SourceConfig]", evidence.get("sources", []))
        ),
        "provenance_download_records": len(
            cast("list[provenance.DownloadRecord]", evidence.get("downloads", []))
        ),
        "signature_verification_failures": cast(
            "list[str]", evidence.get("signature_failures", [])
        ),
        "provenance_release_files": len(
            cast("list[provenance.ReleaseEvidence]", evidence.get("release_evidence", []))
        ),
        "provenance_packages_index_records": len(
            cast("list[provenance.IndexRecord]", evidence.get("index_records", []))
        ),
        "provenance_deb_hash_records": len(
            cast("list[provenance.DebHashRecord]", evidence.get("deb_hashes", []))
        ),
        "package_count": len(packages),
        "packages": packages,
        **(
            {
                "schema_version": 1,
                "build_id": identity.get("build_id", ""),
                "source_commit": identity.get("source_commit", ""),
                "source_dirty": identity.get("source_dirty", "unknown"),
                "source_tree_hash": identity.get("source_tree_hash", ""),
                "build_config_hash": identity.get("build_config_hash", ""),
                "identity_sha256": identity.get("identity_sha256", ""),
            }
            if identity is not None
            else {}
        ),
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
    parser.add_argument(
        "--apt-sources-dir",
        type=Path,
        action="append",
        default=[],
        help="APT sources directory (.list/.sources); repeatable",
    )
    parser.add_argument(
        "--apt-log",
        type=Path,
        action="append",
        default=[],
        help="APT term.log containing Get records; repeatable",
    )
    parser.add_argument(
        "--apt-history",
        type=Path,
        action="append",
        default=[],
        help="APT history.log containing install records; repeatable",
    )
    parser.add_argument(
        "--release-file",
        type=Path,
        action="append",
        default=[],
        help="Release/InRelease file from APT lists; repeatable",
    )
    parser.add_argument(
        "--packages-index",
        type=Path,
        action="append",
        default=[],
        help="Packages index from APT lists; repeatable",
    )
    parser.add_argument(
        "--deb-sha256",
        type=Path,
        action="append",
        default=[],
        help="sha256sum-style DEB artifact records; repeatable",
    )
    parser.add_argument(
        "--identity", type=Path, help="frozen build-identity.json to bind into the manifest"
    )
    args = parser.parse_args(argv)

    try:
        root = args.root or repo_root()
        identity = None
        if args.identity is not None:
            identity = build_identity.load_identity(args.identity)
        evidence = collect_provenance(
            args.apt_sources_dir,
            args.apt_log,
            args.apt_history,
            args.release_file,
            args.packages_index,
            args.deb_sha256,
        )
        packages = parse_dpkg_status(args.dpkg_status, evidence)
        write_manifest(packages, args.output_dir, root, evidence, identity)
    except (MetadataError, ValueError, build_identity.IdentityError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote manifest for {len(packages)} packages to {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
