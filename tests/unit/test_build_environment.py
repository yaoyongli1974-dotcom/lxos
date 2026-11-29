"""Tests for the typed build environment schema."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import build_environment as benv

TOOL = Path(__file__).resolve().parents[2] / "tools" / "build_environment.py"


def valid_document() -> dict:
    return {
        "schema_version": 1,
        "host_os": "Debian",
        "host_os_version": "13",
        "host_architecture": "x86_64",
        "target_architecture": "amd64",
        "debian_base": "13",
        "debian_codename": "trixie",
        "live_build_version": "1:20230509",
        "source_date_epoch": 1700000000,
        "apt_sources_hash": "a" * 64,
        "locale": "C.UTF-8",
        "timezone": "UTC",
        "build_tool_versions": {"git": "git version 2.47", "lb": "1:20230509"},
        "qemu_version": "8.2",
        "runner": "runner-1",
        "job": "build",
        "provenance": {key: "observed" for key in benv.REQUIRED_FIELDS},
    }


def statuses(records: list) -> dict[str, str]:
    return {rec.name: rec.status for rec in records}


def test_valid_document_passes() -> None:
    states = statuses(benv.validate_environment(valid_document()))
    assert states["environment_schema"] == "PASS"
    assert states["environment_field_types"] == "PASS"
    assert "FAIL" not in states.values()


def test_missing_required_field_fails() -> None:
    doc = valid_document()
    del doc["apt_sources_hash"]
    states = statuses(benv.validate_environment(doc))
    assert states["environment_schema"] == "FAIL"
    assert states["environment_apt_sources"] == "NOT_VERIFIED"


def test_wrong_type_fails() -> None:
    doc = valid_document()
    doc["source_date_epoch"] = "1700000000"
    assert statuses(benv.validate_environment(doc))["environment_field_types"] == "FAIL"


def test_negative_epoch_fails() -> None:
    doc = valid_document()
    doc["source_date_epoch"] = -1
    states = statuses(benv.validate_environment(doc))
    assert states["environment_epoch"] == "FAIL"
    assert states["environment_field_types"] == "FAIL"


def test_absent_optional_components_are_not_applicable() -> None:
    doc = valid_document()
    for key in benv.OPTIONAL_FIELDS:
        doc.pop(key, None)
    states = statuses(benv.validate_environment(doc))
    for key in benv.OPTIONAL_FIELDS:
        assert states[f"environment_{key}"] == "NOT_APPLICABLE"


def test_capture_observes_all_required_fields(tmp_path: Path) -> None:
    doc = benv.capture_environment(
        tmp_path, epoch=1700000000, environ={"LANG": "C.UTF-8", "RUNNER_NAME": "local"}
    )
    assert set(benv.REQUIRED_FIELDS) <= set(doc)
    assert doc["source_date_epoch"] == 1700000000
    assert set(benv.REQUIRED_FIELDS) <= set(doc["provenance"])
    assert not any(
        rec.status == "FAIL"
        for rec in benv.validate_environment(doc)
        if rec.name != "environment_apt_sources"
    )


def test_compare_ignores_volatile_fields() -> None:
    a = valid_document()
    b = copy.deepcopy(a)
    b["runner"] = "other-runner"
    b["generated_at_utc"] = "2026-01-01T00:00:00Z"
    assert benv.compare_environments(a, b)[0].status == "PASS"
    b["locale"] = "zh_CN.UTF-8"
    assert benv.compare_environments(a, b)[0].status == "FAIL"


def test_cli_verify(tmp_path: Path) -> None:
    path = tmp_path / "environment.json"
    path.write_text(json.dumps(valid_document()), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(TOOL), "verify", "--environment", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert '"overall": "PASS"' in result.stdout
