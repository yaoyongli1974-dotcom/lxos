"""Strict reproducibility verdict matrix for LXOS-007."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import build_execution_evidence as bee
import reproducibility_check as rc

TOOL = Path(__file__).resolve().parents[2] / "tools" / "reproducibility_check.py"
ATTESTATION_KEY = b"lxos-repro-trust-root-key-0123456789abcdef"

KEY_FILES = {
    "live/boot/vmlinuz-6.1": "0" * 64,
    "live/boot/initrd.img-6.1": "1" * 64,
    "boot/grub/grub.cfg": "2" * 64,
    "EFI/boot/bootx64.efi": "3" * 64,
    "live/config/live.conf": "4" * 64,
    "etc/fstab": "5" * 64,
    "etc/fcitx/config": "6" * 64,
}


def _environment() -> dict[str, Any]:
    return {
        "host_os": "Debian",
        "host_os_version": "13",
        "host_architecture": "amd64",
        "target_architecture": "amd64",
        "debian_base": "13",
        "debian_codename": "trixie",
        "live_build_version": "1:20250505+deb13u1",
        "source_date_epoch": 0,
        "apt_sources_hash": "7" * 64,
        "locale": "zh_CN.UTF-8",
        "timezone": "UTC",
        "build_tool_versions": {"live-build": "1:20250505+deb13u1"},
    }


def _write_artifacts(
    tmp_path: Path,
    marker: bytes,
    *,
    version: str = "0.2.0-dev",
    package_version: str = "257.7-1",
    build_id: str | None = None,
    runner: str = "runner-A",
    host: str = "host-A",
    ci_run: str = "101",
    key_files: dict[str, str] | None = None,
    environment: dict[str, Any] | None = None,
) -> tuple[Path, Path, Path, Path, Path, Path]:
    """iso, info, manifest, key-files, execution, log."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    iso = tmp_path / "lxos.iso"
    iso.write_bytes(b"ISO" + marker)
    tag = build_id or f"build-{uuid.uuid4().hex[:12]}"
    manifest_doc: dict[str, Any] = {
        "build_id": tag,
        "package_count": 1,
        "packages": [{"package": "systemd", "version": package_version, "architecture": "amd64"}],
    }
    manifest_bytes = (json.dumps(manifest_doc, sort_keys=True) + "\n").encode()
    manifest = tmp_path / "manifest.json"
    manifest.write_bytes(manifest_bytes)
    env = environment if environment is not None else _environment()
    info = {
        "version": version,
        "commit_sha": "a" * 40,
        "source_commit": "a" * 40,
        "architecture": "amd64",
        "debian_base": "13",
        "iso_filename": iso.name,
        "live_build_version": "1:20250505+deb13u1",
        "boot_structure": {"catalog": 1, "uefi": "/efi.img"},
        "build_id": tag,
        "build_config_hash": "b" * 64,
        "source_tree_hash": "c" * 64,
        "source_date_epoch": 0,
        "source_dirty": False,
        "iso_sha256": hashlib.sha256(iso.read_bytes()).hexdigest(),
        "manifest_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
        "manifest_package_count": 1,
        "identity_sha256": "d" * 64,
        "frozen_at_utc": "2026-11-30T00:00:00Z",
        "build_type": "trusted",
        "build_environment": env,
    }
    info_path = tmp_path / "info.json"
    info_path.write_text(json.dumps(info), encoding="utf-8")
    key_path = tmp_path / "key-files.json"
    key_path.write_text(
        json.dumps(key_files if key_files is not None else KEY_FILES), encoding="utf-8"
    )
    log = tmp_path / "build.log"
    log.write_text(f"build id: {tag}\nlb build finished\n", encoding="utf-8")
    execution = bee.new_execution_evidence(
        build_id=tag,
        source_commit="a" * 40,
        source_tree_hash="c" * 64,
        build_config_hash="b" * 64,
        build_environment=env,
        ci_environment={"run_id": ci_run, "run_attempt": "1", "provider": "github-actions"},
        runner_id=runner,
        host_id=host,
        job_id=f"job-{ci_run}",
    )
    bee.finalize_execution_evidence(execution, log_path=log, iso_path=iso, manifest_path=manifest)
    execution[bee.ATTESTATION_FIELD] = bee.sign_platform_attestation(execution, key=ATTESTATION_KEY)
    execution_path = tmp_path / "execution.json"
    bee.write_evidence(execution, execution_path)
    (tmp_path / "trust-root.key").write_bytes(ATTESTATION_KEY)
    return iso, info_path, manifest, key_path, execution_path, log


def _compare(a: tuple, b: tuple, **overrides: Any) -> tuple[str, list]:
    kwargs: dict[str, Any] = {
        "manifest_path_a": overrides.pop("manifest_path_a", a[2]),
        "manifest_path_b": overrides.pop("manifest_path_b", b[2]),
        "key_files_a": overrides.pop("key_files_a", json.loads(a[3].read_text())),
        "key_files_b": overrides.pop("key_files_b", json.loads(b[3].read_text())),
        "execution_a": overrides.pop("execution_a", bee.load_evidence(a[4])),
        "execution_b": overrides.pop("execution_b", bee.load_evidence(b[4])),
        "log_a": overrides.pop("log_a", a[5]),
        "log_b": overrides.pop("log_b", b[5]),
        "attestation_key": overrides.pop("attestation_key", ATTESTATION_KEY),
    }
    iso_a = overrides.pop("iso_a", a[0])
    iso_b = overrides.pop("iso_b", b[0])
    info_a = overrides.pop("info_a", json.loads(a[1].read_text()))
    info_b = overrides.pop("info_b", json.loads(b[1].read_text()))
    manifest_a = overrides.pop("manifest_a", json.loads(a[2].read_text()))
    manifest_b = overrides.pop("manifest_b", json.loads(b[2].read_text()))
    assert not overrides, f"unexpected overrides: {overrides}"
    return rc.compare_builds(iso_a, iso_b, info_a, info_b, manifest_a, manifest_b, **kwargs)


def test_identical_evidence_is_byte_reproducible(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A", ci_run="101")
    b = _write_artifacts(tmp_path / "b", b"A", ci_run="102")
    verdict, records = _compare(a, b)
    assert verdict == rc.BYTE_REPRODUCIBLE
    assert not [
        r
        for r in records
        if r.status in ("FAIL", "NOT_VERIFIED") and not r.name.endswith("execution_signature")
    ]


def test_different_iso_same_key_files_is_functional(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A", ci_run="101")
    b = _write_artifacts(tmp_path / "b", b"B", ci_run="102")
    verdict, _ = _compare(a, b)
    assert verdict == rc.FUNCTIONALLY_REPRODUCIBLE


def test_different_key_file_hash_is_not_reproducible(tmp_path: Path) -> None:
    keys_b = dict(KEY_FILES)
    keys_b["live/boot/vmlinuz-6.1"] = "f" * 64
    a = _write_artifacts(tmp_path / "a", b"A", ci_run="101")
    b = _write_artifacts(tmp_path / "b", b"B", ci_run="102", key_files=keys_b)
    verdict, records = _compare(a, b)
    assert verdict == rc.NOT_REPRODUCIBLE
    assert any(r.name == "key_files_hashes_equal" and r.status == "FAIL" for r in records)


def test_missing_key_file_manifest_is_not_verified(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A", ci_run="101")
    b = _write_artifacts(tmp_path / "b", b"B", ci_run="102")
    verdict, records = _compare(a, b, key_files_b=None)
    assert verdict == rc.NOT_VERIFIED
    assert any(r.name == "key_files_b_valid" and r.status == "NOT_VERIFIED" for r in records)


def test_empty_key_file_manifest_is_not_verified(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A", ci_run="101")
    b = _write_artifacts(tmp_path / "b", b"B", ci_run="102")
    verdict, _ = _compare(a, b, key_files_b={})
    assert verdict == rc.NOT_VERIFIED


def test_path_traversal_key_file_is_not_verified(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A", ci_run="101")
    bad = dict(KEY_FILES)
    bad["../../etc/passwd"] = "a" * 64
    b = _write_artifacts(tmp_path / "b", b"B", ci_run="102", key_files=bad)
    verdict, records = _compare(a, b)
    assert verdict == rc.NOT_VERIFIED
    assert any(r.name == "key_files_b_valid" and r.status == "FAIL" for r in records)


def test_key_file_set_difference_is_not_reproducible(tmp_path: Path) -> None:
    keys_b = {key: value for key, value in KEY_FILES.items() if "fcitx" not in key}
    keys_b["etc/ibus/config"] = "6" * 64
    a = _write_artifacts(tmp_path / "a", b"A", ci_run="101")
    b = _write_artifacts(tmp_path / "b", b"B", ci_run="102", key_files=keys_b)
    verdict, _ = _compare(a, b)
    assert verdict == rc.NOT_REPRODUCIBLE


def test_manifest_missing_version_is_not_verified(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A", ci_run="101")
    b = _write_artifacts(tmp_path / "b", b"B", ci_run="102")
    manifest_b = json.loads(b[2].read_text())
    del manifest_b["packages"][0]["version"]
    verdict, records = _compare(a, b, manifest_b=manifest_b)
    assert verdict == rc.NOT_VERIFIED
    assert any(r.name == "b_manifest_entries_valid" and r.status == "FAIL" for r in records)


def test_manifest_count_mismatch_is_not_verified(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A", ci_run="101")
    b = _write_artifacts(tmp_path / "b", b"B", ci_run="102")
    info_b = json.loads(b[1].read_text())
    info_b["manifest_package_count"] = 99
    verdict, _ = _compare(a, b, info_b=info_b)
    assert verdict == rc.NOT_VERIFIED


def test_iso_hash_mismatch_is_not_verified(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A", ci_run="101")
    b = _write_artifacts(tmp_path / "b", b"B", ci_run="102")
    info_b = json.loads(b[1].read_text())
    info_b["iso_sha256"] = "0" * 64
    verdict, _ = _compare(a, b, info_b=info_b)
    assert verdict == rc.NOT_VERIFIED


def test_missing_identity_is_not_verified(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A", ci_run="101")
    b = _write_artifacts(tmp_path / "b", b"B", ci_run="102")
    info_b = json.loads(b[1].read_text())
    del info_b["identity_sha256"]
    verdict, _ = _compare(a, b, info_b=info_b)
    assert verdict == rc.NOT_VERIFIED


def test_missing_environment_is_not_verified(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A", ci_run="101")
    b = _write_artifacts(tmp_path / "b", b"B", ci_run="102")
    info_b = json.loads(b[1].read_text())
    info_b["build_environment"] = {"architecture": "amd64"}
    verdict, _ = _compare(a, b, info_b=info_b)
    assert verdict == rc.NOT_VERIFIED


def test_same_build_id_is_not_verified(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A", build_id="same-build", ci_run="101")
    b = _write_artifacts(tmp_path / "b", b"B", build_id="same-build", ci_run="102")
    verdict, _ = _compare(a, b)
    assert verdict == rc.NOT_VERIFIED


def test_copied_iso_is_not_verified(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A", ci_run="101")
    b = _write_artifacts(tmp_path / "b", b"B", ci_run="102")
    verdict, records = _compare(a, b, iso_b=a[0])
    assert verdict == rc.NOT_VERIFIED
    assert any(r.name == "two_independent_builds" and r.status == "FAIL" for r in records)


def test_log_without_build_id_is_not_verified(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A", ci_run="101")
    b = _write_artifacts(tmp_path / "b", b"B", ci_run="102")
    b[5].write_text("unrelated log\n", encoding="utf-8")
    verdict, _ = _compare(a, b)
    assert verdict == rc.NOT_VERIFIED


def test_different_source_commit_is_not_verified(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A", ci_run="101")
    b = _write_artifacts(tmp_path / "b", b"B", ci_run="102")
    info_b = json.loads(b[1].read_text())
    info_b["commit_sha"] = "f" * 40
    info_b["source_commit"] = "f" * 40
    verdict, _ = _compare(a, b, info_b=info_b)
    assert verdict == rc.NOT_VERIFIED


def test_different_environment_is_not_verified(tmp_path: Path) -> None:
    env = _environment()
    env["apt_sources_hash"] = "e" * 64
    a = _write_artifacts(tmp_path / "a", b"A", ci_run="101")
    b = _write_artifacts(tmp_path / "b", b"B", ci_run="102", environment=env)
    verdict, records = _compare(a, b)
    assert verdict == rc.NOT_VERIFIED
    assert any(r.name == "build_environment_fields_match" and r.status == "FAIL" for r in records)


def test_cli_writes_verdict(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A", ci_run="101")
    b = _write_artifacts(tmp_path / "b", b"A", ci_run="102")
    output = tmp_path / "repro.json"
    result = subprocess.run(
        [
            sys.executable,
            str(TOOL),
            "--iso-a",
            str(a[0]),
            "--iso-b",
            str(b[0]),
            "--build-info-a",
            str(a[1]),
            "--build-info-b",
            str(b[1]),
            "--manifest-a",
            str(a[2]),
            "--manifest-b",
            str(b[2]),
            "--key-files-a",
            str(a[3]),
            "--key-files-b",
            str(b[3]),
            "--execution-a",
            str(a[4]),
            "--execution-b",
            str(b[4]),
            "--log-a",
            str(a[5]),
            "--log-b",
            str(b[5]),
            "--attestation-key",
            str(a[4].parent / "trust-root.key"),
            "--output",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(output.read_text())["verdict"] == rc.BYTE_REPRODUCIBLE


def _independent_artifacts(tmp_path: Path) -> tuple[tuple, tuple]:
    """Two builds with genuinely distinct execution identities and hosts."""
    return (
        _write_artifacts(tmp_path / "a", b"A", runner="runner-A", host="host-A", ci_run="101"),
        _write_artifacts(tmp_path / "b", b"A", runner="runner-B", host="host-B", ci_run="102"),
    )


def test_distinct_executions_are_byte_reproducible(tmp_path: Path) -> None:
    a, b = _independent_artifacts(tmp_path)
    verdict, records = _compare(a, b)
    assert verdict == rc.BYTE_REPRODUCIBLE
    assert any(
        rec.name == "independent_execution" and rec.detail == "independence=INDEPENDENCE_VERIFIED"
        for rec in records
    )


def test_same_run_id_is_not_verified(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A", runner="runner-A", host="host-A", ci_run="777")
    b = _write_artifacts(tmp_path / "b", b"A", runner="runner-B", host="host-B", ci_run="777")
    verdict, records = _compare(a, b)
    assert verdict == rc.NOT_VERIFIED
    assert any(
        rec.name == "independent_execution"
        and rec.detail == "independence=INDEPENDENCE_NOT_VERIFIED"
        for rec in records
    )


def test_no_attestation_trust_root_is_not_verified(tmp_path: Path) -> None:
    a, b = _independent_artifacts(tmp_path)
    verdict, records = _compare(a, b, attestation_key=None)
    assert verdict == rc.NOT_VERIFIED
    assert any(
        rec.name == "independent_execution"
        and rec.detail == "independence=INDEPENDENCE_NOT_VERIFIED"
        for rec in records
    )


def test_forged_runner_is_not_verified(tmp_path: Path) -> None:
    a, b = _independent_artifacts(tmp_path)
    execution_b = bee.load_evidence(b[4])
    execution_b["runner_id"] = "forged-runner"
    verdict, records = _compare(a, b, execution_b=execution_b)
    assert verdict == rc.NOT_VERIFIED
    assert any(
        rec.name == "independent_execution" and rec.detail == "independence=INDEPENDENCE_FAILED"
        for rec in records
    )
    assert any(
        rec.name == "b_execution_platform_attestation" and rec.status == "FAIL" for rec in records
    )


def test_copied_log_is_not_verified(tmp_path: Path) -> None:
    a, b = _independent_artifacts(tmp_path)
    (b[5]).write_bytes(a[5].read_bytes())
    verdict, records = _compare(a, b)
    assert verdict == rc.NOT_VERIFIED
    assert any(rec.name == "b_execution_log_sha256" and rec.status == "FAIL" for rec in records)


def test_reused_log_path_is_not_verified(tmp_path: Path) -> None:
    a, b = _independent_artifacts(tmp_path)
    verdict, records = _compare(a, b, log_b=a[5])
    assert verdict == rc.NOT_VERIFIED
    assert any(rec.name == "two_independent_logs" and rec.status == "FAIL" for rec in records)


def test_copied_manifest_is_not_verified(tmp_path: Path) -> None:
    a, b = _independent_artifacts(tmp_path)
    b[2].write_bytes(a[2].read_bytes())
    verdict, records = _compare(a, b)
    assert verdict == rc.NOT_VERIFIED
    assert any(
        rec.name == "b_execution_manifest_sha256" and rec.status == "FAIL" for rec in records
    )


def test_copied_iso_with_stale_attestation_is_not_verified(tmp_path: Path) -> None:
    a = _write_artifacts(tmp_path / "a", b"A", runner="runner-A", host="host-A", ci_run="101")
    b = _write_artifacts(tmp_path / "b", b"B", runner="runner-B", host="host-B", ci_run="102")
    b[0].write_bytes(a[0].read_bytes())
    info_b = json.loads(b[1].read_text())
    info_b["iso_sha256"] = hashlib.sha256(a[0].read_bytes()).hexdigest()
    b[1].write_text(json.dumps(info_b), encoding="utf-8")
    execution_b = bee.load_evidence(b[4])
    bee.finalize_execution_evidence(execution_b, log_path=b[5], iso_path=b[0], manifest_path=b[2])
    verdict, records = _compare(a, b, execution_b=execution_b)
    assert verdict == rc.NOT_VERIFIED
    assert any(
        rec.name == "independent_execution" and rec.detail == "independence=INDEPENDENCE_FAILED"
        for rec in records
    )
    assert any(
        rec.name == "b_execution_platform_attestation" and rec.status == "FAIL" for rec in records
    )


def test_repeated_nonce_is_not_verified(tmp_path: Path) -> None:
    a, b = _independent_artifacts(tmp_path)
    execution_b = bee.load_evidence(b[4])
    execution_b["execution_nonce"] = bee.load_evidence(a[4])["execution_nonce"]
    verdict, records = _compare(a, b, execution_b=execution_b)
    assert verdict == rc.NOT_VERIFIED
    assert any(rec.name == "independent_nonces" and rec.status == "FAIL" for rec in records)


def test_wrong_execution_commit_is_not_verified(tmp_path: Path) -> None:
    a, b = _independent_artifacts(tmp_path)
    execution_b = bee.load_evidence(b[4])
    execution_b["source_commit"] = "f" * 40
    verdict, records = _compare(a, b, execution_b=execution_b)
    assert verdict == rc.NOT_VERIFIED
    assert any(
        rec.name == "b_execution_expected_commit" and rec.status == "FAIL" for rec in records
    )


def test_wrong_build_id_in_evidence_is_not_verified(tmp_path: Path) -> None:
    a, b = _independent_artifacts(tmp_path)
    execution_b = bee.load_evidence(b[4])
    execution_b["build_id"] = bee.load_evidence(a[4])["build_id"]
    execution_b[bee.ATTESTATION_FIELD] = bee.sign_platform_attestation(
        execution_b, key=ATTESTATION_KEY
    )
    verdict, records = _compare(a, b, execution_b=execution_b)
    assert verdict == rc.NOT_VERIFIED
    assert any(rec.name == "independent_build_ids" and rec.status == "FAIL" for rec in records)


def test_cross_execution_log_mixing_is_not_verified(tmp_path: Path) -> None:
    a, b = _independent_artifacts(tmp_path)
    info_b = json.loads(b[1].read_text())
    b[5].write_text(
        f"build id={info_b['build_id']}\nbuild id={json.loads(a[1].read_text())['build_id']}\n",
        encoding="utf-8",
    )
    execution_b = bee.load_evidence(b[4])
    bee.finalize_execution_evidence(execution_b, log_path=b[5], iso_path=b[0], manifest_path=b[2])
    execution_b[bee.ATTESTATION_FIELD] = bee.sign_platform_attestation(
        execution_b, key=ATTESTATION_KEY
    )
    verdict, records = _compare(a, b, execution_b=execution_b)
    assert verdict == rc.NOT_VERIFIED
    assert any(rec.name == "b_log_b_isolation" and rec.status == "FAIL" for rec in records)


def test_missing_execution_evidence_is_not_verified(tmp_path: Path) -> None:
    a, b = _independent_artifacts(tmp_path)
    verdict, records = _compare(a, b, execution_b=None)
    assert verdict == rc.NOT_VERIFIED
    assert any(
        rec.name == "independent_execution" and rec.status == "NOT_VERIFIED" for rec in records
    )
