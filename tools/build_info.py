#!/usr/bin/env python3
"""Generate build-info.json from real build inputs (never hardcoded)."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from lxos_meta import (
    ARCHITECTURE,
    BUILD_TYPE,
    DEBIAN_CODENAME,
    DEBIAN_RELEASE,
    DESKTOP,
    PROJECT_NAME,
    MetadataError,
    git_commit,
    iso_filename,
    read_version,
    repo_root,
)


def utc_now() -> str:
    """Return the current UTC timestamp in ISO 8601 form."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_info_document(
    root: Path,
    iso_path: Path,
    build_id: str,
    live_build_version: str,
    timestamp_utc: str | None = None,
) -> dict[str, object]:
    """Build the complete build-info document."""
    if not build_id or build_id == "generated-at-build-time":
        raise MetadataError("a real build ID is required")
    if not live_build_version or live_build_version == "actual-version":
        raise MetadataError("the real live-build version is required")
    return {
        "product": PROJECT_NAME,
        "version": read_version(root),
        "base_distribution": "Debian",
        "base_version": DEBIAN_RELEASE,
        "codename": DEBIAN_CODENAME,
        "architecture": ARCHITECTURE,
        "desktop": DESKTOP,
        "build_type": BUILD_TYPE,
        "build_id": build_id,
        "git_commit": git_commit(root),
        "build_timestamp_utc": timestamp_utc or utc_now(),
        "live_build_version": live_build_version,
        "iso_filename": iso_path.name or iso_filename(root),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="repository root (autodetected by default)")
    parser.add_argument("--iso", type=Path, required=True, help="path to the built ISO")
    parser.add_argument("--build-id", required=True, help="real build identifier")
    parser.add_argument(
        "--live-build-version", required=True, help="real live-build version string"
    )
    parser.add_argument("--timestamp", help="UTC timestamp (generated when omitted)")
    parser.add_argument("--output", type=Path, required=True, help="output JSON path")
    args = parser.parse_args(argv)

    try:
        root = args.root or repo_root()
        document = build_info_document(
            root, args.iso, args.build_id, args.live_build_version, args.timestamp
        )
    except MetadataError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
