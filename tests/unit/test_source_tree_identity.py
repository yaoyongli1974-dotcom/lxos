"""Tests for untracked-aware source identity and concurrent-modification detection."""

from __future__ import annotations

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
    (tmp / ".gitignore").write_text("build/\n", encoding="utf-8")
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
