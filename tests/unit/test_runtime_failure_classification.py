"""Unified runtime failure classification tests (LXOS-008 TASK-04)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import qemu_runtime_probe as runtime
from boot_status import BLOCKED, FAIL, INVALID_EVIDENCE, PASS, TIMEOUT, Record


def _iso(tmp_path: Path) -> Path:
    iso = tmp_path / "live.iso"
    iso.write_bytes(b"ISO" * 32)
    return iso


def _passing_records() -> list[Record]:
    return [Record(name, PASS, "real evidence") for name in runtime.REQUIRED]


def _report(tmp_path: Path, **kwargs: object) -> dict[str, object]:
    iso = _iso(tmp_path)
    return runtime.write_report(
        tmp_path / "runtime-evidence.json",
        iso,
        _passing_records(),
        {"valid": True},
        tmp_path / "screen.ppm",
        tmp_path / "serial.log",
        **kwargs,  # type: ignore[arg-type]
    )


def test_error_classification() -> None:
    assert runtime.error_status(RuntimeError("live boot timeout")) == TIMEOUT
    assert runtime.error_status(RuntimeError("runtime command block did not complete")) == TIMEOUT
    assert runtime.error_status(RuntimeError("OVMF file missing")) == BLOCKED
    assert runtime.error_status(RuntimeError("guest command failed")) == FAIL


def test_passing_report_has_identity_and_report_hash(tmp_path: Path) -> None:
    document = _report(
        tmp_path,
        identity={
            "build_id": "build-identity-01",
            "source_commit": "a" * 40,
            "source_tree_hash": "b" * 64,
            "identity_sha256": "c" * 64,
        },
    )
    assert document["overall"] == PASS
    assert document["build_id"] == "build-identity-01"
    clone = dict(document)
    declared = str(clone.pop("report_sha256"))
    assert (
        hashlib.sha256(
            json.dumps(clone, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()
        ).hexdigest()
        == declared
    )


def test_timeout_probe_is_not_a_generic_not_verified(tmp_path: Path) -> None:
    document = _report(tmp_path, probe_status=TIMEOUT)
    assert document["overall"] == TIMEOUT
    assert document["exit_code"] == 3


def test_blocked_probe_is_reported(tmp_path: Path) -> None:
    document = _report(tmp_path, probe_status=BLOCKED)
    assert document["overall"] == BLOCKED
    assert document["exit_code"] == 2


def test_identity_mismatch_invalidates_passing_checks(tmp_path: Path) -> None:
    document = _report(tmp_path, identity_mismatch=True)
    assert document["overall"] == INVALID_EVIDENCE
    check_statuses = {
        check["name"]: check["status"]
        for check in document["checks"]  # type: ignore[union-attr]
    }
    assert check_statuses["evidence_identity"] == INVALID_EVIDENCE
    assert check_statuses["network_recovery"] == PASS
