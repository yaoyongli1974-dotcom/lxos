"""Tests for strong build-info identity fields."""

from __future__ import annotations

import json
from pathlib import Path

import build_info as bi
from lxos_meta import repo_root

ROOT = repo_root()


def test_strong_document_records_commit_environment_and_hashes(tmp_path: Path) -> None:
    iso = tmp_path / "lxos.iso"
    iso.write_bytes(b"real iso")
    manifest = tmp_path / "package-manifest.json"
    manifest.write_text(json.dumps({"package_count": 42}), encoding="utf-8")
    document = bi.strong_build_info_document(
        ROOT,
        iso,
        version="0.2.0-dev",
        commit="deadbeefcafe",
        build_id="20261130T000000Z-deadbee",
        timestamp="2026-11-30T00:00:00Z",
        live_build_version="1:20250505+deb13u1",
        ci_environment={
            "GITHUB_ACTIONS": "true",
            "GITHUB_RUN_ID": "123",
            "GITHUB_RUN_ATTEMPT": "2",
            "GITHUB_WORKFLOW": "iso-build",
            "RUNNER_OS": "Linux",
            "RUNNER_ARCH": "X64",
        },
        manifest_path=manifest,
    )
    assert document["commit_sha"] == "deadbeefcafe"
    assert document["commit_short_sha"] == "deadbeef"
    assert document["iso_sha256"] == bi.sha256_file(iso)
    assert document["manifest_package_count"] == 42
    assert document["ci_run_id"] == "123"
    assert document["ci_run_attempt"] == "2"
    assert document["build_environment"] == "Linux/X64"
    assert document["build_type"] == "ci"


def test_local_build_is_labelled_local(tmp_path: Path) -> None:
    iso = tmp_path / "lxos.iso"
    iso.write_bytes(b"local")
    document = bi.strong_build_info_document(
        ROOT,
        iso,
        version="0.2.0-dev",
        commit="abc",
        build_id="id",
        timestamp="t",
        live_build_version="v",
        ci_environment={},
    )
    assert document["build_type"] == "local"
    assert document["ci_run_id"] == ""


def test_source_date_epoch_controls_timestamp(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "1764460800")
    iso = tmp_path / "lxos.iso"
    iso.write_bytes(b"epoch")
    document = bi.build_info_document(
        ROOT, iso, build_id="id", live_build_version="v", timestamp_utc=None
    )
    assert document["build_timestamp_utc"] == "2025-11-30T00:00:00Z"
