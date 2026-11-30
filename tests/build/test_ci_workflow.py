# SPDX-License-Identifier: MIT
"""Regression tests for honest CI stage evidence in the ISO workflow."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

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
        "desktop_runtime",
        "chinese_runtime",
        "network_runtime",
        "artifact_integrity",
    ):
        assert stage in text


def test_final_artifact_upload_is_gated_on_validation() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "steps.iso-validation.outcome == 'success'" in text
    assert "steps.qemu-test.outcome == 'success'" in text
    assert "steps.runtime-evidence.outcome == 'success'" in text
    assert "steps.artifact-integrity.outcome == 'success'" in text
    assert "if-no-files-found: error" in text
    assert "retention-days:" in text


def test_static_job_does_not_install_build_dependencies() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    static_part = text.split("build-iso:", 1)[0]
    assert "apt-get install" not in static_part
    assert "make iso-static-check" in static_part


def test_qemu_stage_uses_report_not_process_existence() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "qemu-iso.json" in text
    assert 'c.get("name") == "live_system"' in text


def test_live_build_version_command_is_valid() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "lb --version" in text
    assert "lb version" not in text


def test_runtime_probe_is_wired_into_ci() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "make iso-runtime-test" in text
    assert "runtime-evidence.json" in text
    assert '--commit "${{ github.sha }}"' in text


def _workflow() -> dict:
    document = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(document, dict)
    return document


def _steps(job: dict) -> list[dict]:
    steps = job.get("steps")
    assert isinstance(steps, list)
    return [step for step in steps if isinstance(step, dict)]


def test_every_upload_is_gated_on_a_secret_scan() -> None:
    document = _workflow()
    jobs = document["jobs"]
    for job_name, job in jobs.items():
        for step in _steps(job):
            if step.get("uses") != "actions/upload-artifact@v4":
                continue
            condition = str(step.get("if", ""))
            assert "secret-scan.outcome == 'success'" in condition, (job_name, step.get("name"))


def test_no_error_swallowing_in_release_gate() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "continue-on-error" not in text
    gate = next(
        step
        for step in _steps(_workflow()["jobs"]["release-gate"])
        if step.get("name") == "Evaluate unified release gate"
    )
    run = str(gate.get("run", ""))
    assert "|| true" not in run
    assert 'exit "$gate_rc"' in run
    assert "--expected-commit" in run
    assert "--expected-workflow" in run
    assert "--iso" in run


def test_final_iso_upload_depends_on_release_gate_success() -> None:
    job = _workflow()["jobs"]["release-gate"]
    final = next(
        step
        for step in _steps(job)
        if str(step.get("name", "")).startswith("Upload final validated ISO")
    )
    condition = str(final.get("if", ""))
    assert "steps.release-gate.outcome == 'success'" in condition
    assert "steps.release-secret-scan.outcome == 'success'" in condition
    assert "success()" in condition


def test_verification_key_is_isolated_in_protected_environment() -> None:
    document = _workflow()
    jobs = document["jobs"]
    release_job = jobs["release-gate"]
    assert release_job.get("environment", {}).get("name") == "lxos-release-gate"
    build_text = "".join(str(step) for step in _steps(jobs["build-iso"]))
    assert "LXOS_ATTESTATION_VERIFY_KEY" not in build_text
    build_text_all = WORKFLOW.read_text(encoding="utf-8").split("  release-gate:", 1)[0]
    assert "LXOS_ATTESTATION_VERIFY_KEY" not in build_text_all


def test_upload_paths_exclude_key_material() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    for pattern in ("!**/*.key", "!**/attestation*", "!**/.env*", "!**/secret*"):
        assert pattern in text


def test_scan_report_filenames_do_not_trip_the_scanner() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    outputs = re.findall(r"--output\s+build/test/reports/([^\s\\]+)", text)
    scan_reports = {name for name in outputs if name.startswith("upload-scan-")}
    assert scan_reports == {
        "upload-scan-static.json",
        "upload-scan-build.json",
        "upload-scan-release.json",
    }
    for name in scan_reports:
        assert not re.search(r"(?i)(secret|key|token|password|credential)", name)
