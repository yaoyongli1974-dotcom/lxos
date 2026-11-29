#!/usr/bin/env python3
"""Generate build-info.json from real build inputs (never hardcoded)."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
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

LXOS_PRODUCT = PROJECT_NAME


def sha256_file(path: Path) -> str:
    """Stream a real file through SHA256 (empty string if it is unreadable)."""
    if not path.is_file():
        return ""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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
    if timestamp_utc is None:
        import os

        epoch = os.environ.get("SOURCE_DATE_EPOCH", "")
        if epoch.isdigit():
            timestamp_utc = datetime.fromtimestamp(int(epoch), UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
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
    parser.add_argument("--strong", action="store_true", help="emit strong P2 identity fields")
    parser.add_argument("--commit", help="commit bound to the ISO (default: current HEAD)")
    parser.add_argument("--manifest", type=Path, help="package manifest to hash and bind")
    parser.add_argument(
        "--identity", type=Path, help="frozen build-identity.json (commit/dirty come from it)"
    )
    parser.add_argument(
        "--ci-env",
        action="append",
        default=[],
        metavar="KEY=VALUE",
        help="explicit CI environment value; repeatable",
    )
    args = parser.parse_args(argv)

    try:
        root = args.root or repo_root()
        frozen = None
        if args.identity is not None:
            import build_identity

            frozen = build_identity.load_identity(args.identity)
        if args.strong:
            document = strong_build_info_document(
                root,
                args.iso,
                version=read_version(root),
                commit=args.commit or git_commit(root),
                build_id=args.build_id,
                timestamp=args.timestamp or utc_now(),
                live_build_version=args.live_build_version,
                ci_environment=parse_environment_values(args.ci_env),
                manifest_path=args.manifest,
                identity=frozen,
            )
        else:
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


def parse_environment_values(values: list[str]) -> dict[str, str]:
    """Parse KEY=VALUE strings from a CI environment into a flat mapping."""
    env: dict[str, str] = {}
    for item in values:
        key, separator, value = item.partition("=")
        if separator and key.strip():
            env[key.strip()] = value.strip()
    return env


def read_dirty_status(root: Path) -> str:
    """Report whether the source checkout had uncommitted changes at generation time.

    A dirty checkout means the ISO cannot be bound to a single commit.  This
    helper never changes the checkout; it only observes git state.
    """
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return "unknown"
    if result.returncode != 0:
        return "unknown"
    return "dirty" if result.stdout.strip() else "clean"


def strong_build_info_document(
    root: Path,
    iso: Path,
    *,
    version: str,
    commit: str,
    build_id: str,
    timestamp: str,
    live_build_version: str,
    ci_environment: dict[str, str] | None = None,
    manifest_path: Path | None = None,
    identity: dict[str, object] | None = None,
) -> dict[str, object]:
    """Build a strong identity document for P2 artifact binding.

    Every field is computed from a real file, git state, or explicit CI input.
    Missing CI inputs are represented as empty strings rather than invented
    values, and local builds are labelled as such.

    When a frozen ``identity`` is supplied, commit and dirty state come from
    that immutable record rather than from the live checkout.  This closes the
    LXOS-006 P0 hole where build-info was regenerated after the ISO with a
    different commit and a dirty worktree yet still reported PASS.
    """
    ci = ci_environment or {}
    if identity is not None:
        frozen_commit = identity.get("source_commit")
        frozen_build_id = identity.get("build_id")
        if not isinstance(frozen_commit, str) or not frozen_commit:
            raise MetadataError("frozen identity has no source_commit")
        if commit and commit != frozen_commit:
            raise MetadataError(
                f"commit {commit!r} disagrees with frozen identity commit {frozen_commit!r}"
            )
        if frozen_build_id and build_id != frozen_build_id:
            raise MetadataError(
                f"build_id {build_id!r} disagrees with frozen identity {frozen_build_id!r}"
            )
        commit = frozen_commit
    iso_hash = sha256_file(iso)
    manifest_hash = sha256_file(manifest_path) if manifest_path and manifest_path.is_file() else ""
    manifest_count = 0
    if manifest_path and manifest_path.is_file():
        try:
            document = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            document = {}
        if isinstance(document, dict):
            raw_count = document.get("package_count", 0)
            manifest_count = int(raw_count) if isinstance(raw_count, (int, str)) else 0
    provider = ci.get("CI_PROVIDER", "") or (
        "github-actions" if ci.get("GITHUB_ACTIONS") == "true" else "local"
    )
    build_environment = provider
    runner = ci.get("RUNNER_OS", "")
    if runner:
        arch = ci.get("RUNNER_ARCH", "")
        build_environment = f"{runner}/{arch}" if arch else runner
    document = build_info_document(
        root=root,
        iso_path=iso,
        build_id=build_id,
        live_build_version=live_build_version,
        timestamp_utc=timestamp,
    )
    dirty = read_dirty_status(root)
    build_type = "ci" if provider != "local" else "local"
    if identity is not None:
        frozen_dirty = identity.get("source_dirty")
        dirty = "clean" if frozen_dirty is False else "dirty" if frozen_dirty is True else "unknown"
        document["git_commit"] = frozen_commit
        build_type = str(identity.get("build_type", build_type))
    document.update(
        {
            "project": LXOS_PRODUCT,
            "commit_sha": commit,
            "commit_short_sha": commit[:8],
            "commit_dirty": dirty,
            "build_time_utc": timestamp,
            "build_environment": build_environment,
            "build_type": build_type,
            "iso_sha256": iso_hash,
            "manifest_sha256": manifest_hash,
            "manifest_package_count": manifest_count,
            "ci_provider": provider,
            "ci_workflow": ci.get("GITHUB_WORKFLOW", ""),
            "ci_run_id": ci.get("GITHUB_RUN_ID", ""),
            "ci_run_attempt": ci.get("GITHUB_RUN_ATTEMPT", ""),
            "ci_ref": ci.get("GITHUB_REF", ""),
            "ci_event_name": ci.get("GITHUB_EVENT_NAME", ""),
            "ci_actor": ci.get("GITHUB_ACTOR", ""),
            "ci_job": ci.get("GITHUB_JOB", ""),
            "ci_repository": ci.get("GITHUB_REPOSITORY", ""),
        }
    )
    if identity is not None:
        document.update(
            {
                "source_commit": frozen_commit,
                "source_dirty": frozen_dirty,
                "source_tree_hash": identity.get("source_tree_hash", ""),
                "build_config_hash": identity.get("build_config_hash", ""),
                "source_date_epoch": identity.get("source_date_epoch", 0),
                "frozen_at_utc": identity.get("frozen_at_utc", ""),
                "identity_sha256": identity.get("identity_sha256", ""),
                "ci_runner": identity.get("ci_runner", ""),
            }
        )
    return document


if __name__ == "__main__":
    raise SystemExit(main())
