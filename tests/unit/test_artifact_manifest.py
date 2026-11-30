"""Deterministic artifact path/identity closure tests (LXOS-011 task 1)."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

import artifact_manifest as am

TOOL = Path(__file__).resolve().parents[2] / "tools" / "artifact_manifest.py"
VERSION = "0.2.0-dev"
ARCHITECTURE = "amd64"
ISO_NAME = f"lxos-{VERSION}-{ARCHITECTURE}.iso"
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
    values = {**DEFAULTS, **overrides}
    return am.Identity(**values)


def _tree(tmp_path: Path) -> tuple[Path, dict[str, Path]]:
    """Build a git-free evidence tree whose paths are build-relative."""
    root = tmp_path / "root"
    iso_dir = root / "build" / "iso"
    reports = root / "build" / "test" / "reports"
    release = root / "build" / "release"
    iso_dir.mkdir(parents=True)
    reports.mkdir(parents=True)
    release.mkdir(parents=True)

    iso = iso_dir / ISO_NAME
    iso.write_bytes(b"LXOS-ISO\x00payload")
    iso_hash = hashlib.sha256(iso.read_bytes()).hexdigest()
    sidecar = iso_dir / f"{ISO_NAME}.sha256"
    sidecar.write_text(f"{iso_hash}  {ISO_NAME}\n", encoding="utf-8")
    info = iso_dir / "build-info.json"
    info.write_text(
        json.dumps({"iso_filename": ISO_NAME, "iso_sha256": iso_hash}, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    report = reports / "stage-pass.json"
    report.write_text(json.dumps({"status": "PASS", "stage": "qemu"}) + "\n", encoding="utf-8")
    notes = release / "build-summary.txt"
    notes.write_text("build completed\n", encoding="utf-8")
    return root, {
        "iso": iso,
        "sidecar": sidecar,
        "info": info,
        "report": report,
        "notes": notes,
    }


def _index(root: Path) -> Path:
    return root / "build" / "release" / "artifact-index.json"


def _create(
    root: Path,
    *,
    identity: am.Identity | None = None,
    globs: tuple[str, ...] | list[str] = GLOBS,
    output: Path | None = None,
) -> dict[str, Any]:
    return am.create_index(root, identity or _identity(), list(globs), output or _index(root))


def _verify(
    root: Path,
    *,
    identity: am.Identity | None = None,
    expected_iso: Path | None = None,
) -> dict[str, Any]:
    return am.verify_index(root, _index(root), identity or _identity(), expected_iso=expected_iso)


def _check(report: dict[str, Any], name: str) -> dict[str, Any]:
    matches = [item for item in report["checks"] if item["name"] == name]
    assert len(matches) == 1, f"expected exactly one {name!r} check"
    return matches[0]


def _rewrite_index(root: Path, mutate: Any) -> None:
    path = _index(root)
    document = json.loads(path.read_text(encoding="utf-8"))
    mutate(document)
    path.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf-8")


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


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(TOOL), *args], capture_output=True, text=True, check=False
    )


def _cli_create_args(
    root: Path, identity: am.Identity, globs: tuple[str, ...], output: Path
) -> list[str]:
    args = ["create", "--root", str(root), *_flags(identity)]
    for glob in globs:
        args.extend(["--path", glob])
    args.extend(["--output", str(output)])
    return args


# --- happy path ------------------------------------------------------------


def test_create_index_has_expected_shape_and_files(tmp_path: Path) -> None:
    root, files = _tree(tmp_path)
    document = _create(root)

    assert document["schema_version"] == 1
    assert document["layout"] == "build-prefix-stripped"
    assert document["artifact_name"] == DEFAULTS["artifact_name"]
    assert document["commit"] == DEFAULTS["commit"]
    assert document["version"] == VERSION
    assert document["architecture"] == ARCHITECTURE
    assert document["run_id"] == DEFAULTS["run_id"]
    assert document["run_attempt"] == DEFAULTS["run_attempt"]
    assert document["workflow"] == DEFAULTS["workflow"]
    assert document["build_id"] == DEFAULTS["build_id"]
    assert document["generated_at_utc"].endswith("Z")

    paths = [item["path"] for item in document["files"]]
    assert paths == sorted(paths)
    assert paths == [
        "iso/build-info.json",
        f"iso/{ISO_NAME}",
        f"iso/{ISO_NAME}.sha256",
        "release/build-summary.txt",
        "test/reports/stage-pass.json",
    ]
    for entry in document["files"]:
        actual = root / "build" / entry["path"]
        assert actual.is_file()
        assert entry["sha256"] == hashlib.sha256(actual.read_bytes()).hexdigest()
        assert entry["size"] == actual.stat().st_size
    assert _index(root).is_file()
    assert files["iso"].name == ISO_NAME


def test_create_and_verify_pass(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    _create(root)
    report = _verify(root)

    assert report["overall"] == "PASS"
    assert report["blocked"] == []
    assert report["unverified"] == []
    assert report["layout"] == "build-prefix-stripped"
    assert report["schema_version"] == 1
    assert all(check["status"] == "PASS" for check in report["checks"])


def test_canonical_hash_is_reproducible_and_order_independent(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    document = _create(root)
    report = _verify(root)

    assert am.canonical_hash({"b": 2, "a": 1}) == am.canonical_hash({"a": 1, "b": 2})
    assert document["report_sha256"] == am.canonical_hash(
        {key: value for key, value in document.items() if key != "report_sha256"}
    )
    assert report["report_sha256"] == am.canonical_hash(
        {key: value for key, value in report.items() if key != "report_sha256"}
    )


def test_verify_report_uses_record_shaped_checks(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    _create(root)
    report = _verify(root)
    assert report["checks"]
    for check in report["checks"]:
        assert set(check) == {"name", "status", "detail"}
        assert check["status"] in {"PASS", "FAIL", "NOT_VERIFIED"}
        assert isinstance(check["detail"], str)


# --- create must fail closed ----------------------------------------------


def test_create_rejects_empty_glob(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    with pytest.raises(am.ManifestError, match="no files match"):
        _create(root, globs=["iso/*.missing"])
    assert not _index(root).exists()


@pytest.mark.parametrize("glob", ["iso/*.iso", "iso/lxos-0.2.0-dev-amd64.iso"])
def test_create_rejects_duplicate_matches(tmp_path: Path, glob: str) -> None:
    root, _ = _tree(tmp_path)
    with pytest.raises(am.ManifestError, match="duplicate path"):
        _create(root, globs=["iso/*.iso", glob])


@pytest.mark.parametrize("glob", ["../outside.txt", "/etc/passwd", "iso/../../outside.txt"])
def test_create_rejects_escaping_glob(tmp_path: Path, glob: str) -> None:
    root, _ = _tree(tmp_path)
    with pytest.raises(am.ManifestError, match="escapes build directory"):
        _create(root, globs=[glob])


def test_create_rejects_symlink(tmp_path: Path) -> None:
    root, files = _tree(tmp_path)
    outside = tmp_path / "outside.iso"
    outside.write_bytes(b"elsewhere")
    (root / "build" / "iso" / "linked.iso").symlink_to(outside)
    with pytest.raises(am.ManifestError, match="symlink path"):
        _create(root, globs=["iso/*.iso"])


def test_create_rejects_non_regular_match(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    with pytest.raises(am.ManifestError, match="not a regular file"):
        _create(root, globs=["release"])


def test_create_rejects_unreadable_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root, _ = _tree(tmp_path)
    original = am._sha256_file

    def fail(path: Path) -> str:
        if path.name == "stage-pass.json":
            raise OSError("simulated access denied")
        return original(path)

    monkeypatch.setattr(am, "_sha256_file", fail)
    with pytest.raises(am.ManifestError, match="unreadable file"):
        _create(root)


# --- verify must fail closed ----------------------------------------------


def test_verify_missing_index_is_fail(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    report = _verify(root)
    assert report["overall"] == "FAIL"
    assert "index_readable" in report["blocked"]
    assert report["blocked"]


def test_verify_missing_file_fails(tmp_path: Path) -> None:
    root, files = _tree(tmp_path)
    _create(root)
    files["report"].unlink()
    report = _verify(root)
    assert report["overall"] == "FAIL"
    assert "files_present" in report["blocked"]
    assert "test/reports/stage-pass.json" in _check(report, "files_present")["detail"]


def test_verify_tampered_content_hash_fails(tmp_path: Path) -> None:
    root, files = _tree(tmp_path)
    _create(root)
    content = files["report"].read_bytes()
    assert b"PASS" in content
    files["report"].write_bytes(content.replace(b"PASS", b"FAI!"))
    report = _verify(root)
    assert report["overall"] == "FAIL"
    assert "files_sha256" in report["blocked"]
    assert "files_size" not in report["blocked"]


def test_verify_unexpected_extra_file_fails(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    _create(root)
    extra = root / "build" / "test" / "reports" / "extra.json"
    extra.write_text("{}", encoding="utf-8")
    report = _verify(root)
    assert report["overall"] == "FAIL"
    assert "unexpected_files" in report["blocked"]
    assert "test/reports/extra.json" in _check(report, "unexpected_files")["detail"]


def test_verify_unexpected_file_list_is_capped_at_20(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    _create(root)
    extras = root / "build" / "extras"
    extras.mkdir()
    for number in range(25):
        (extras / f"extra-{number:02d}.txt").write_text("x", encoding="utf-8")
    detail = _check(_verify(root), "unexpected_files")["detail"]
    listed = [part for part in detail.replace(",", "").split() if part.startswith("extras/")]
    assert len(listed) == 20
    assert "(+5 more)" in detail


def test_verify_duplicate_entry_fails(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    _create(root)

    def duplicate(document: dict[str, Any]) -> None:
        document["files"].append(dict(document["files"][0]))

    _rewrite_index(root, duplicate)
    report = _verify(root)
    assert report["overall"] == "FAIL"
    assert "duplicate_paths" in report["blocked"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("artifact_name", "another-artifact"),
        ("commit", "0" * 40),
        ("version", "9.9.9"),
        ("architecture", "arm64"),
        ("run_id", "999999999"),
        ("run_attempt", "7"),
        ("workflow", "nightly"),
        ("build_id", "build-other"),
    ],
)
def test_verify_identity_mismatch_fails(tmp_path: Path, field: str, value: str) -> None:
    root, _ = _tree(tmp_path)
    _create(root)
    report = _verify(root, identity=_identity(**{field: value}))
    assert report["overall"] == "FAIL"
    assert f"identity_{field}" in report["blocked"]


@pytest.mark.parametrize("bad", ["../outside.txt", "/etc/passwd", "iso/../../outside.txt"])
def test_verify_path_escape_fails(tmp_path: Path, bad: str) -> None:
    root, _ = _tree(tmp_path)
    _create(root)

    def inject(document: dict[str, Any]) -> None:
        document["files"].append({"path": bad, "sha256": "0" * 64, "size": 0})

    _rewrite_index(root, inject)
    report = _verify(root)
    assert report["overall"] == "FAIL"
    assert "path_traversal" in report["blocked"]
    assert bad in _check(report, "path_traversal")["detail"]


def test_verify_symlink_path_fails(tmp_path: Path) -> None:
    root, files = _tree(tmp_path)
    _create(root)
    target = files["report"]
    outside = tmp_path / "outside.json"
    outside.write_bytes(target.read_bytes())
    target.unlink()
    target.symlink_to(outside)
    report = _verify(root)
    assert report["overall"] == "FAIL"
    assert "files_symlink_free" in report["blocked"]
    assert "test/reports/stage-pass.json" in _check(report, "files_symlink_free")["detail"]


@pytest.mark.parametrize(
    ("field", "value"),
    [("schema_version", 2), ("layout", "other-layout"), ("generated_at_utc", "")],
)
def test_verify_invalid_index_metadata_fails(tmp_path: Path, field: str, value: object) -> None:
    root, _ = _tree(tmp_path)
    _create(root)
    expected_check = {
        "schema_version": "index_schema",
        "layout": "index_layout",
        "generated_at_utc": "index_generated_at",
    }[field]
    _rewrite_index(root, lambda document: document.update({field: value}))
    report = _verify(root)
    assert report["overall"] == "FAIL"
    assert expected_check in report["blocked"]


def test_verify_expected_iso_hash_against_sidecar_and_info(tmp_path: Path) -> None:
    root, files = _tree(tmp_path)
    _create(root)
    assert _check(_verify(root, expected_iso=files["iso"]), "expected_iso")["status"] == "PASS"

    sidecar_rel = f"iso/{ISO_NAME}.sha256"
    content = "1" * 64 + f"  {ISO_NAME}\n"
    files["sidecar"].write_text(content, encoding="utf-8")

    def update_sidecar(document: dict[str, Any]) -> None:
        for entry in document["files"]:
            if entry["path"] == sidecar_rel:
                payload = content.encode("utf-8")
                entry["sha256"] = hashlib.sha256(payload).hexdigest()
                entry["size"] = len(payload)

    _rewrite_index(root, update_sidecar)
    report = _verify(root, expected_iso=files["iso"])
    assert report["overall"] == "FAIL"
    assert "expected_iso" in report["blocked"]
    assert "files_sha256" not in report["blocked"]


def test_verify_expected_iso_outside_build_fails(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    _create(root)
    report = _verify(root, expected_iso=tmp_path / "outside.iso")
    assert report["overall"] == "FAIL"
    assert "expected_iso" in report["blocked"]


# --- CLI ------------------------------------------------------------------


def test_cli_exit_codes(tmp_path: Path) -> None:
    root, _ = _tree(tmp_path)
    identity = _identity()
    index = _index(root)
    created = _run(*_cli_create_args(root, identity, GLOBS, index))
    assert created.returncode == 0, created.stderr

    verified = _run("verify", "--root", str(root), "--index", str(index), *_flags(identity))
    assert verified.returncode == 0, verified.stderr
    assert json.loads(verified.stdout)["overall"] == "PASS"

    mismatch = _run(
        "verify",
        "--root",
        str(root),
        "--index",
        str(index),
        *_flags(_identity(commit="0" * 40)),
    )
    assert mismatch.returncode == 1
    assert json.loads(mismatch.stdout)["overall"] == "FAIL"

    bad_create = _run(
        *_cli_create_args(root, identity, ("iso/*.missing",), root / "build" / "bad.json")
    )
    assert bad_create.returncode == 1
    assert not (root / "build" / "bad.json").exists()
