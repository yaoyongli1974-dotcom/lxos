# SPDX-License-Identifier: MIT
"""Regression tests for honest CI stage evidence in the ISO workflow."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "iso-build.yml"


def test_workflow_is_manual_only_and_minimally_privileged() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "workflow_dispatch:" in text
    assert "permissions:" in text
    assert "contents: read" in text
    assert "push:" not in text
    assert "schedule:" not in text
    assert "action-gh-release" not in text
    assert "create_release" not in text


def test_workflow_records_all_required_stages() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    for stage in (
        "YAML_VALID",
        "static_config_check",
        "build_environment",
        "live_build_config_check",
        "live_build_execution",
        "iso_artifact_validation",
        "qemu_uefi_boot_test",
        "live_system_boot_test",
        "artifact_integrity",
    ):
        assert f"--stage {stage}" in text


def test_final_artifact_upload_is_gated_on_validation() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "steps.iso-validation.outcome == 'success'" in text
    assert "steps.artifact-integrity.outcome == 'success'" in text
    assert "if-no-files-found: error" in text


def test_static_job_does_not_install_build_dependencies() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    static_part = text.split("build-iso:", 1)[0]
    assert "apt-get install" not in static_part
    assert "make iso-static-check" in static_part


def test_qemu_stage_uses_report_not_process_existence() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "qemu-iso.json" in text
    assert 'c.get("name") == "live_system"' in text
