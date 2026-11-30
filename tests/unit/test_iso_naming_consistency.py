"""LXOS-012 TASK-2: authoritative ISO naming and path consistency.

``lxos_meta.iso_filename`` is the single source of truth for the ISO name.
These tests pin that contract for the metadata helpers themselves and for the
artifact manifest, which must never fall back to a different ISO file.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import artifact_manifest as am
import lxos_meta

REPO_ROOT = Path(__file__).resolve().parents[2]
TOOL = REPO_ROOT / "tools" / "artifact_manifest.py"
VERSION = lxos_meta.read_version(REPO_ROOT)
ARCHITECTURE = lxos_meta.ARCHITECTURE
ISO_NAME = lxos_meta.iso_filename(REPO_ROOT)
ISO_REL = f"iso/{ISO_NAME}"
WRONG_NAME = f"lxos-{VERSION}-arm64.iso"
PAYLOAD = b"LXOS-ISO\x00authoritative-payload"
GLOBS = (
    "iso/*.iso",
    "iso/*.sha256",
    "iso/build-info.json",
    "test/reports/*.json",
    "release/*.txt",
)
DEFAULTS: dict[str, str] = {
    "artifact_name": "lxos-evidence",
    "commit": "a" * 40,
    "version": VERSION,
    "architecture": ARCHITECTURE,
    "run_id": "123456789",
    "run_attempt": "2",
    "workflow": "release",
    "build_id": "build-2026-11-30",
}


def _identity(**overrides: str) -> am.Identity:
    return am.Identity(**{**DEFAULTS, **overrides})


def _flags(identity: am.Identity) -> list[str]:
    return [
        "--artifact-name",
        identity.artifact_name,
        "--commit",
        identity.commit,
        "--version",
        identity.version,
        "--architecture",
        identity.architecture,
        "--run-id",
        identity.run_id,
        "--run-attempt",
        identity.run_attempt,
        "--workflow",
        identity.workflow,
        "--build-id",
        identity.build_id,
    ]


def _tree(tmp_path: Path, *, iso_name: str = ISO_NAME) -> tuple[Path, dict[str, Path]]:
    """Create a git-free build tree with one ISO at *iso_name*."""
    root = tmp_path / "root"
    iso_dir = root / "build" / "iso"
    reports = root / "build" / "test" / "reports"
    release = root / "build" / "release"
    iso_dir.mkdir(parents=True)
    reports.mkdir(parents=True)
    release.mkdir(parents=True)

    iso = iso_dir / iso_name
    iso.write_bytes(PAYLOAD)
    digest = hashlib.sha256(PAYLOAD).hexdigest()
    sidecar = iso_dir / f"{iso_name}.sha256"
    sidecar.write_text(f"{digest}  {iso_name}\n", encoding="utf-8")
    info = iso_dir / "build-info.json"
    info.write_text(
        json.dumps({"iso_filename": iso_name, "iso_sha256": digest}, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    report = reports / "stage-pass.json"
    report.write_text(json.dumps({"status": "PASS", "stage": "qemu"}) + "\n", encoding="utf-8")
    notes = release / "build-summary.txt"
    notes.write_text("build completed\n", encoding="utf-8")
    return root, {"iso": iso, "sidecar": sidecar, "info": info, "report": report, "notes": notes}


def _index(root: Path) -> Path:
    return root / "build" / "release" / "artifact-index.json"


def _create(root: Path, identity: am.Identity | None = None) -> dict[str, Any]:
    return am.create_index(root, identity or _identity(), list(GLOBS), _index(root))


def _verify(
    root: Path,
    *,
    identity: am.Identity | None = None,
    expected_iso: Path | str | None = None,
) -> dict[str, Any]:
    return am.verify_index(root, _index(root), identity or _identity(), expected_iso=expected_iso)


def _check(report: dict[str, Any], name: str) -> dict[str, Any]:
    matches = [item for item in report["checks"] if item["name"] == name]
    assert len(matches) == 1
    return matches[0]


def _rewrite_index(root: Path, mutate: Any) -> None:
    path = _index(root)
    document = json.loads(path.read_text(encoding="utf-8"))
    mutate(document)
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(TOOL), *args], capture_output=True, text=True, check=False
    )


def _cli_create(root: Path, identity: am.Identity, output: Path) -> list[str]:
    args = ["create", "--root", str(root), *_flags(identity)]
    for glob in GLOBS:
        args.extend(["--path", glob])
    return [*args, "--output", str(output)]


# --- authoritative name helpers -------------------------------------------


def test_iso_filename_is_the_single_authoritative_generator() -> None:
    assert f"lxos-{VERSION}-{ARCHITECTURE}.iso" == ISO_NAME
    assert lxos_meta.iso_filename(REPO_ROOT) == lxos_meta.iso_filename_for(
        VERSION, architecture=ARCHITECTURE
    )
    assert lxos_meta.iso_filename_for(VERSION) == ISO_NAME
    with pytest.raises(lxos_meta.MetadataError):
        lxos_meta.iso_filename_for("not-a-version")


def test_resolve_single_iso_returns_the_authoritative_path(tmp_path: Path) -> None:
    root, files = _tree(tmp_path)
    resolved = lxos_meta.resolve_single_iso(
        root, iso_dir=root / "build" / "iso", version=VERSION, architecture=ARCHITECTURE
    )
    assert resolved == files["iso"]
    assert resolved.name == lxos_meta.iso_filename_for(VERSION)


def test_resolve_single_iso_accepts_explicit_authoritative_name(tmp_path: Path) -> None:
    root, files = _tree(tmp_path)
    resolved = lxos_meta.resolve_single_iso(
        root,
        explicit_name=ISO_NAME,
        iso_dir=root / "build" / "iso",
        version=VERSION,
    )
    assert resolved == files["iso"]


def test_resolve_single_iso_missing_fails(tmp_path: Path) -> None:
    iso_dir = tmp_path / "iso"
    iso_dir.mkdir()
    with pytest.raises(lxos_meta.IsoResolutionError, match="not found"):
        lxos_meta.resolve_single_iso(iso_dir=iso_dir, version=VERSION)


def test_resolve_single_iso_multiple_candidates_fail(tmp_path: Path) -> None:
    iso_dir = tmp_path / "iso"
    iso_dir.mkdir()
    (iso_dir / ISO_NAME).write_bytes(PAYLOAD)
    (iso_dir / WRONG_NAME).write_bytes(PAYLOAD)
    with pytest.raises(lxos_meta.IsoResolutionError, match="exactly one"):
        lxos_meta.resolve_single_iso(iso_dir=iso_dir, version=VERSION)


def test_resolve_single_iso_wrong_explicit_name_fails(tmp_path: Path) -> None:
    root, files = _tree(tmp_path)
    with pytest.raises(lxos_meta.IsoResolutionError, match="does not match authoritative"):
        lxos_meta.resolve_single_iso(
            root,
            explicit_name=WRONG_NAME,
            iso_dir=root / "build" / "iso",
            version=VERSION,
        )
    assert files["iso"].is_file()


def test_resolve_single_iso_symlink_fails(tmp_path: Path) -> None:
    root, files = _tree(tmp_path)
    outside = tmp_path / "outside.iso"
    outside.write_bytes(PAYLOAD)
    files["iso"].unlink()
    files["iso"].symlink_to(outside)
    with pytest.raises(lxos_meta.IsoResolutionError, match="symlink"):
        lxos_meta.resolve_single_iso(root, iso_dir=root / "build" / "iso", version=VERSION)


def test_resolve_single_iso_never_glob_falls_back(tmp_path: Path) -> None:
    iso_dir = tmp_path / "iso"
    iso_dir.mkdir()
    (iso_dir / WRONG_NAME).write_bytes(PAYLOAD)
    with pytest.raises(lxos_meta.IsoResolutionError, match="not found"):
        lxos_meta.resolve_single_iso(iso_dir=iso_dir, version=VERSION)


# --- create enforces the authoritative name --------------------------------


def test_create_rejects_non_authoritative_iso_name(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path, iso_name=WRONG_NAME)
    with pytest.raises(am.ManifestError, match="authoritative ISO"):
        _create(root)
    assert not _index(root).exists()


def test_create_rejects_multiple_iso_candidates(tmp_path: Path) -> None:
    root, files = _tree(tmp_path)
    (files["iso"].parent / WRONG_NAME).write_bytes(PAYLOAD)
    with pytest.raises(am.ManifestError, match="authoritative ISO"):
        _create(root)
    assert not _index(root).exists()


# --- verify enforces the authoritative ISO identity ------------------------


@pytest.mark.parametrize(
    "requested",
    [
        ISO_NAME,
        f"{ISO_NAME}.sha256",
        f"iso/{ISO_NAME}",
        f"build/iso/{ISO_NAME}",
    ],
)
def test_verify_accepts_authoritative_name_in_any_backward_compatible_form(
    tmp_path: Path, requested: str
) -> None:
    root, files = _tree(tmp_path)
    _create(root)
    report = _verify(root, expected_iso=requested)
    assert report["overall"] == "PASS"
    assert _check(report, "expected_iso")["status"] == "PASS"
    assert files["iso"].is_file()


def test_verify_accepts_absolute_authoritative_path(tmp_path: Path) -> None:
    root, files = _tree(tmp_path)
    _create(root)
    report = _verify(root, expected_iso=files["iso"])
    assert report["overall"] == "PASS"
    assert _check(report, "expected_iso")["status"] == "PASS"


def test_verify_accepts_authoritative_name_without_explicit_flag(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    _create(root)
    report = _verify(root)
    assert report["overall"] == "PASS"
    assert _check(report, "expected_iso")["status"] == "PASS"


def test_verify_missing_iso_fails(tmp_path: Path) -> None:
    root, files = _tree(tmp_path)
    _create(root)
    files["iso"].unlink()
    report = _verify(root, expected_iso=Path(f"build/iso/{ISO_NAME}"))
    assert report["overall"] == "FAIL"
    assert "expected_iso" in report["blocked"]
    assert "not found" in _check(report, "expected_iso")["detail"]


def test_verify_multiple_iso_candidates_fail(tmp_path: Path) -> None:
    root, files = _tree(tmp_path)
    _create(root)
    (files["iso"].parent / WRONG_NAME).write_bytes(PAYLOAD)
    report = _verify(root, expected_iso=Path(f"build/iso/{ISO_NAME}"))
    assert report["overall"] == "FAIL"
    assert "expected_iso" in report["blocked"]
    assert "exactly one" in _check(report, "expected_iso")["detail"]


def test_verify_wrong_expected_iso_name_fails(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    _create(root)
    report = _verify(root, expected_iso=Path(f"build/iso/{WRONG_NAME}"))
    assert report["overall"] == "FAIL"
    assert "expected_iso" in report["blocked"]
    assert "authoritative" in _check(report, "expected_iso")["detail"]


def test_verify_renamed_iso_on_disk_fails(tmp_path: Path) -> None:
    root, files = _tree(tmp_path)
    _create(root)
    files["iso"].rename(files["iso"].with_name(WRONG_NAME))
    report = _verify(root, expected_iso=Path(f"build/iso/{ISO_NAME}"))
    assert report["overall"] == "FAIL"
    assert "expected_iso" in report["blocked"]
    assert "not found" in _check(report, "expected_iso")["detail"]


def test_verify_symlinked_iso_fails(tmp_path: Path) -> None:
    root, files = _tree(tmp_path)
    _create(root)
    outside = tmp_path / "outside.iso"
    outside.write_bytes(PAYLOAD)
    files["iso"].unlink()
    files["iso"].symlink_to(outside)
    report = _verify(root, expected_iso=Path(f"build/iso/{ISO_NAME}"))
    assert report["overall"] == "FAIL"
    assert "expected_iso" in report["blocked"]
    assert "symlink" in _check(report, "expected_iso")["detail"]


def test_verify_iso_hash_tamper_fails(tmp_path: Path) -> None:
    root, files = _tree(tmp_path)
    _create(root)
    files["iso"].write_bytes(PAYLOAD + b"TAMPERED")
    report = _verify(root, expected_iso=Path(f"build/iso/{ISO_NAME}"))
    assert report["overall"] == "FAIL"
    assert "expected_iso" in report["blocked"]
    assert "iso_file" in _check(report, "expected_iso")["detail"]


def test_verify_sidecar_hash_tamper_fails(tmp_path: Path) -> None:
    root, files = _tree(tmp_path)
    _create(root)
    files["sidecar"].write_text(f"{'1' * 64}  {ISO_NAME}\n", encoding="utf-8")
    report = _verify(root, expected_iso=Path(f"build/iso/{ISO_NAME}"))
    assert report["overall"] == "FAIL"
    assert "expected_iso" in report["blocked"]
    assert "iso_sidecar" in _check(report, "expected_iso")["detail"]


@pytest.mark.parametrize(
    "requested",
    [
        "outside.iso",
        f"test/reports/{ISO_NAME}",
        "iso/../release/build-summary.txt",
    ],
)
def test_verify_expected_iso_outside_build_iso_fails(tmp_path: Path, requested: str) -> None:
    root, _ = _tree(tmp_path)
    _create(root)
    report = _verify(root, expected_iso=Path(requested))
    assert report["overall"] == "FAIL"
    assert "expected_iso" in report["blocked"]


def test_verify_manifest_iso_identity_mismatch_fails(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    _create(root)

    def rename(document: dict[str, Any]) -> None:
        for entry in document["files"]:
            if entry["path"] == ISO_REL:
                entry["path"] = f"iso/{WRONG_NAME}"

    _rewrite_index(root, rename)
    report = _verify(root)
    assert report["overall"] == "FAIL"
    assert "expected_iso" in report["blocked"]
    assert "authoritative" in _check(report, "expected_iso")["detail"]


def test_verify_manifest_iso_hash_mismatch_fails(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    _create(root)

    def tamper(document: dict[str, Any]) -> None:
        for entry in document["files"]:
            if entry["path"] == ISO_REL:
                entry["sha256"] = "0" * 64

    _rewrite_index(root, tamper)
    report = _verify(root)
    assert report["overall"] == "FAIL"
    assert "expected_iso" in report["blocked"]
    assert "disagrees" in _check(report, "expected_iso")["detail"]


def test_verify_build_info_wrong_iso_name_fails(tmp_path: Path) -> None:
    root, files = _tree(tmp_path)
    _create(root)
    digest = hashlib.sha256(PAYLOAD).hexdigest()
    files["info"].write_text(
        json.dumps({"iso_filename": WRONG_NAME, "iso_sha256": digest}, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    info_rel = "iso/build-info.json"

    def update(document: dict[str, Any]) -> None:
        payload = files["info"].read_bytes()
        for entry in document["files"]:
            if entry["path"] == info_rel:
                entry["sha256"] = hashlib.sha256(payload).hexdigest()
                entry["size"] = len(payload)

    _rewrite_index(root, update)
    report = _verify(root)
    assert report["overall"] == "FAIL"
    assert "expected_iso" in report["blocked"]


# --- CLI exit codes and canonical report hash ------------------------------


def test_cli_exit_codes_and_canonical_report_hash(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    identity = _identity()
    index = _index(root)

    created = _cli(*_cli_create(root, identity, index))
    assert created.returncode == 0, created.stderr

    verified = _cli(
        "verify",
        "--root",
        str(root),
        "--index",
        str(index),
        *_flags(identity),
        "--expected-iso",
        f"build/iso/{ISO_NAME}",
    )
    assert verified.returncode == 0, verified.stderr
    report = json.loads(verified.stdout)
    assert report["overall"] == "PASS"
    assert report["report_sha256"] == am.canonical_hash(
        {key: value for key, value in report.items() if key != "report_sha256"}
    )

    wrong = _cli(
        "verify",
        "--root",
        str(root),
        "--index",
        str(index),
        *_flags(identity),
        "--expected-iso",
        f"build/iso/{WRONG_NAME}",
    )
    assert wrong.returncode == 1
    failed = json.loads(wrong.stdout)
    assert failed["overall"] == "FAIL"
    assert "expected_iso" in failed["blocked"]
    assert failed["report_sha256"] == am.canonical_hash(
        {key: value for key, value in failed.items() if key != "report_sha256"}
    )

    bad_identity = _cli(
        "verify",
        "--root",
        str(root),
        "--index",
        str(index),
        *_flags(_identity(commit="0" * 40)),
    )
    assert bad_identity.returncode == 1
    assert json.loads(bad_identity.stdout)["overall"] == "FAIL"


def test_cli_create_rejects_non_authoritative_iso(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path, iso_name=WRONG_NAME)
    result = _cli(*_cli_create(root, _identity(), _index(root)))
    assert result.returncode == 1
    assert "authoritative ISO" in result.stderr
    assert not _index(root).exists()
