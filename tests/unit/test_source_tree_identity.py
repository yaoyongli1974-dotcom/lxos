"""Tests for untracked-aware source identity and concurrent-modification detection."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

import build_identity as ident


def _repo(tmp: Path) -> Path:
    (tmp / "VERSION").write_text("0.2.0-dev\n", encoding="utf-8")
    (tmp / "Makefile").write_text("all:\n\t@true\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(tmp)], check=True)
    subprocess.run(["git", "-C", str(tmp), "config", "user.email", "test@example.com"], check=True)
    subprocess.run(["git", "-C", str(tmp), "config", "user.name", "Test"], check=True)
    (tmp / "config" / "live-build").mkdir(parents=True)
    (tmp / "config" / "live-build" / "config").write_text("# build config\n", encoding="utf-8")
    (tmp / ".gitignore").write_text("build/\nconfig/live-build/local.conf\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(tmp), "commit", "-qm", "initial"], check=True)
    return tmp


def test_clean_hash_equals_committed_tree(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    assert ident.source_tree_hash(repo, race_check=False) == ident.git_tree_hash(repo)


def test_untracked_file_content_is_included(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "notes.txt").write_text("first version", encoding="utf-8")
    first = ident.source_tree_hash(repo, race_check=False)
    (repo / "notes.txt").write_text("second version", encoding="utf-8")
    assert ident.source_tree_hash(repo, race_check=False) != first


def test_untracked_file_removal_is_detected(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "notes.txt").write_text("temporary", encoding="utf-8")
    frozen = ident.freeze_identity(repo, build_id="build-untracked-0001", build_type="experimental")
    identity_path = repo / "build" / "iso" / "build-identity.json"
    ident.write_identity(frozen, identity_path)
    (repo / "notes.txt").unlink()
    doc = ident.load_identity(identity_path)
    records = ident.verify_identity(doc, repo, strict=False)
    assert any(
        rec["name"] == "identity_untracked_files" and rec["status"] == ident.FAIL for rec in records
    )


def test_file_mode_change_is_detected(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    script = repo / "notes.txt"
    script.write_text("content", encoding="utf-8")
    first = ident.source_tree_hash(repo, race_check=False)
    script.chmod(0o755)
    assert ident.source_tree_hash(repo, race_check=False) != first


def test_symlink_target_is_included(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    link = repo / "link"
    link.symlink_to("VERSION")
    first = ident.source_tree_hash(repo, race_check=False)
    link.unlink()
    link.symlink_to("Makefile")
    assert ident.source_tree_hash(repo, race_check=False) != first


def test_ignored_build_outputs_do_not_change_source_hash(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    first = ident.source_tree_hash(repo, race_check=False)
    (repo / "build").mkdir()
    (repo / "build" / "live.iso").write_bytes(b"x" * 2048)
    assert ident.source_tree_hash(repo, race_check=False) == first


def test_race_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _repo(tmp_path)
    output = [
        {"race_fingerprint": "one", "source_tree_hash": "a" * 64},
        {"race_fingerprint": "two", "source_tree_hash": "a" * 64},
    ]
    monkeypatch.setattr(ident, "_source_snapshot_once", lambda root: output.pop(0))
    with pytest.raises(ident.IdentityRaceError):
        ident.source_tree_snapshot(repo)


def test_stable_snapshot_passes_race_check(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    first = ident.source_tree_snapshot(repo)
    second = ident.source_tree_snapshot(repo)
    assert first["source_tree_hash"] == second["source_tree_hash"]


def test_trusted_freeze_still_rejects_dirty_tree(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "new.c").write_text("untracked\n", encoding="utf-8")
    with pytest.raises(ident.DirtyWorkspaceError):
        ident.freeze_identity(repo, build_id="build-dirty-0001")


def test_freeze_records_untracked_disclosure(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "notes.txt").write_text("content", encoding="utf-8")
    doc = ident.freeze_identity(repo, build_id="build-disclos-0001", build_type="experimental")
    assert doc["untracked_file_count"] == 1
    assert len(doc["untracked_content_hash"]) == 64
    assert doc["ignored_file_count"] == 0


def test_ignored_build_input_same_size_change_is_detected(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    local = repo / "config" / "live-build" / "local.conf"
    local.write_text("A" * 128, encoding="utf-8")
    first = ident.input_manifest(repo)
    entry = next(e for e in first["entries"] if e["path"] == "config/live-build/local.conf")
    assert entry["disposition"] == "build_input"
    assert "hashed in full" in entry["reason"]
    assert len(entry["sha256"]) == 64
    local.write_text("B" * 128, encoding="utf-8")
    second = ident.input_manifest(repo)
    assert first["counts"]["ignored_build_input"] >= 1
    assert second["manifest_sha256"] != first["manifest_sha256"]


def test_large_input_content_change_is_detected(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "tools").mkdir(exist_ok=True)
    large = repo / "tools" / "large.bin"
    payload = bytearray(b"a" * (ident.HASHABLE_FILE_LIMIT + 4096))
    large.write_bytes(payload)
    first = ident.input_manifest(repo)
    entry = next(e for e in first["entries"] if e["path"] == "tools/large.bin")
    assert entry["sha256"].startswith(tuple("0123456789abcdef"))
    assert not entry["sha256"].startswith("size-only")
    payload[-1] = 0x62
    large.write_bytes(payload)
    assert ident.input_manifest(repo)["manifest_sha256"] != first["manifest_sha256"]


def test_symlink_escape_is_rejected(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "tools").mkdir(exist_ok=True)
    (repo.parent / "outside.txt").write_text("secret", encoding="utf-8")
    (repo / "tools" / "escape").symlink_to("../../outside.txt")
    with pytest.raises(ident.IdentityError, match="escapes"):
        ident.input_manifest(repo)


def test_special_file_in_build_input_is_rejected(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "tools").mkdir(exist_ok=True)
    os.mkfifo(repo / "tools" / "pipe")
    with pytest.raises(ident.IdentityError, match="special file"):
        ident.input_manifest(repo)


def test_exclusions_have_explicit_audit_reasons(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    (repo / "build").mkdir(exist_ok=True)
    (repo / "build" / "old.iso").write_bytes(b"x" * 64)
    (repo / "dist").mkdir(exist_ok=True)
    (repo / "dist" / "old.whl").write_bytes(b"y" * 64)
    manifest = ident.input_manifest(repo)
    excluded = {
        entry["path"]: entry["reason"]
        for entry in manifest["entries"]
        if entry["disposition"] == "excluded"
    }
    assert "generated build outputs" in excluded["build/old.iso"]
    assert "generated distribution" in excluded["dist/old.whl"]
    assert manifest["counts"]["excluded"] >= 2


def test_verify_detects_input_change_after_freeze(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    local = repo / "config" / "live-build" / "local.conf"
    local.write_text("original", encoding="utf-8")
    frozen = ident.freeze_identity(
        repo, build_id="build-input-change-01", build_type="experimental"
    )
    local.write_text("tampered", encoding="utf-8")
    records = ident.verify_identity(frozen, repo, strict=False)
    assert any(
        rec["name"] == "identity_input_manifest_hash" and rec["status"] == ident.FAIL
        for rec in records
    )


def test_legacy_identity_is_readable_but_not_trusted(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    frozen = ident.freeze_identity(repo, build_id="build-legacy-0001", build_type="experimental")
    legacy = {key: value for key, value in frozen.items() if not key.startswith("input_manifest_")}
    legacy["schema_version"] = 2
    legacy["identity_sha256"] = ident._identity_digest(legacy)
    assert ident.validate_identity(legacy) == []
    records = ident.verify_identity(legacy, repo, strict=False)
    assert any(rec["name"] == "identity_schema" and rec["status"] == ident.FAIL for rec in records)
    assert any(
        rec["name"] == "identity_input_manifest_hash" and rec["status"] == ident.FAIL
        for rec in records
    )


def test_input_hash_failure_prevents_trusted_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path)
    (repo / "config" / "live-build" / "local.conf").write_text("input", encoding="utf-8")
    real_hash = ident._secure_file_hash

    def fail_second(path: Path, root: Path) -> tuple[str, int]:
        if path.name == "local.conf":
            raise ident.IdentityRaceError(f"input replaced while hashing: {path}")
        return real_hash(path, root)

    monkeypatch.setattr(ident, "_secure_file_hash", fail_second)
    with pytest.raises(ident.IdentityRaceError):
        ident.freeze_identity(repo, build_id="build-race-input-1", build_type="experimental")
