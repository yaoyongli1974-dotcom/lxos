# SPDX-License-Identifier: MIT
"""Regression tests for honest CI stage evidence in the ISO workflow."""

from __future__ import annotations

import os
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


def _injects_verify_key(step: dict) -> bool:
    """True when a step exposes the protected verification key value."""
    env = step.get("env")
    if isinstance(env, dict) and "LXOS_ATTESTATION_VERIFY_KEY" in env:
        return True
    return "LXOS_ATTESTATION_VERIFY_KEY" in str(step.get("run", ""))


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


def test_build_job_exposes_cross_job_outputs() -> None:
    job = _workflow()["jobs"]["build-iso"]
    outputs = job.get("outputs", {})
    for key in ("version", "commit", "short", "date", "evidence_artifact", "final_artifact"):
        assert key in outputs, key
        assert "steps.meta.outputs" in str(outputs[key]), key


def test_release_job_uses_needs_outputs_not_invalid_step_outputs() -> None:
    release_text = "".join(str(step) for step in _steps(_workflow()["jobs"]["release-gate"]))
    assert "steps.meta.outputs" not in release_text
    for key in ("evidence_artifact", "commit", "version", "final_artifact"):
        assert f"needs.build-iso.outputs.{key}" in release_text


def test_download_replaces_recomputed_name_and_verifies_identity() -> None:
    release_steps = _steps(_workflow()["jobs"]["release-gate"])
    download = next(
        s for s in release_steps if s.get("name") == "Download cross-job evidence artifact"
    )
    verify = next(s for s in release_steps if s.get("id") == "artifact-verify")
    download_run = str(download.get("run", ""))
    verify_run = str(verify.get("run", ""))
    assert "--dir build" in download_run
    assert "downloaded" not in download_run
    assert "date -u" not in download_run
    assert "tools/artifact_manifest.py verify" in verify_run
    assert "--index build/release/artifact-index.json" in verify_run
    assert "--expected-iso" in verify_run


def test_artifact_index_globs_are_build_relative() -> None:
    steps = _steps(_workflow()["jobs"]["build-iso"])
    index = next(s for s in steps if s.get("id") == "artifact-index")
    run = str(index.get("run", ""))
    assert "build/iso/*.iso" not in run
    assert "iso/${{ steps.iso-path.outputs.name }}" in run
    assert "iso/${{ steps.iso-path.outputs.name }}.sha256" in run
    assert "release/reproducibility.json" in run
    verify = next(
        s for s in _steps(_workflow()["jobs"]["release-gate"]) if s.get("id") == "artifact-verify"
    )
    assert "--root ." in str(verify.get("run", ""))


def test_environment_protection_is_a_hard_gate() -> None:
    steps = _steps(_workflow()["jobs"]["release-gate"])
    env_step = next(s for s in steps if s.get("id") == "env-protection")
    run = str(env_step.get("run", ""))
    assert "tools/environment_protection_verify.py" in run
    assert "--environment lxos-release-gate" in run
    assert "set -euo pipefail" in run


def test_dual_path_probe_runs_both_blocking_and_success_paths() -> None:
    steps = _steps(_workflow()["jobs"]["release-gate"])
    probe = next(s for s in steps if s.get("id") == "path-probe")
    run = str(probe.get("run", ""))
    assert "tools/release_gate_path_probe.py" in run
    assert "--evidence-root build" in run
    assert "release-gate-paths.json" in run
    assert "set -euo pipefail" in run


def test_final_upload_requires_every_release_gate() -> None:
    steps = _steps(_workflow()["jobs"]["release-gate"])
    final = next(
        s for s in steps if str(s.get("name", "")).startswith("Upload final validated ISO")
    )
    condition = str(final.get("if", ""))
    for gate in (
        "steps.artifact-verify.outcome == 'success'",
        "steps.path-probe.outcome == 'success'",
        "steps.release-gate.outcome == 'success'",
        "steps.env-protection.outcome == 'success'",
        "steps.release-secret-scan.outcome == 'success'",
        "needs.build-iso.outputs.final_artifact",
    ):
        assert gate in condition or gate in str(final), gate


def test_scan_report_filenames_do_not_trip_the_scanner() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    outputs = re.findall(r"--output\s+build/test/reports/([^\s\\]+)", text)
    scan_reports = {name for name in outputs if name.startswith("upload-scan-")}
    assert scan_reports == {
        "upload-scan-static.json",
        "upload-scan-build.json",
        "upload-scan-release.json",
        "upload-scan-release-no-key.json",
    }
    # The no-key report is explicitly sanctioned by the release-gate closure;
    # every other scan report name must stay free of secret-like words.
    for name in scan_reports - {"upload-scan-release-no-key.json"}:
        assert not re.search(r"(?i)(secret|key|token|password|credential)", name)
    assert not re.search(
        r"(?i)(secret|token|password|credential)", "upload-scan-release-no-key.json"
    )


def test_environment_protection_precedes_any_verification_key_use() -> None:
    steps = _steps(_workflow()["jobs"]["release-gate"])
    env_indices = [i for i, step in enumerate(steps) if step.get("id") == "env-protection"]
    assert len(env_indices) == 1, env_indices
    key_indices = [
        i
        for i, step in enumerate(steps)
        if "LXOS_ATTESTATION_VERIFY_KEY" in str(step.get("run", ""))
    ]
    assert key_indices, "no step uses the verification key"
    assert env_indices[0] < min(key_indices)


def test_workflow_has_no_hardcoded_versioned_iso_names() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    for name in ("lxos-0.2.0-dev-amd64.iso", "lxos-$(cat VERSION)-amd64.iso"):
        assert name not in text, name


def test_final_release_upload_uses_authoritative_iso_path() -> None:
    steps = _steps(_workflow()["jobs"]["release-gate"])
    final = next(
        step for step in steps if str(step.get("name", "")).startswith("Upload final validated ISO")
    )
    paths = str(final.get("with", {}).get("path", ""))
    assert "${{ needs.build-iso.outputs.iso_path }}" in paths
    assert "${{ needs.build-iso.outputs.iso_path }}.sha256" in paths
    assert "*.iso" not in paths
    assert "*.sha256" not in paths


def test_workflow_never_swallows_verification_errors() -> None:
    text = WORKFLOW.read_text(encoding="utf-8")
    assert "continue-on-error" not in text
    assert "|| true" not in text
    env_step = next(
        step
        for step in _steps(_workflow()["jobs"]["release-gate"])
        if step.get("id") == "env-protection"
    )
    assert "continue-on-error" not in str(env_step)
    assert "|| true" not in str(env_step.get("run", ""))


def test_final_upload_requires_every_prior_gate_success() -> None:
    steps = _steps(_workflow()["jobs"]["release-gate"])
    final_index = next(
        i
        for i, step in enumerate(steps)
        if str(step.get("name", "")).startswith("Upload final validated ISO")
    )
    condition = str(steps[final_index].get("if", ""))
    assert "success()" in condition
    for step in steps[:final_index]:
        step_id = step.get("id")
        # The no-key scan is failure-path-only evidence; it must never be a
        # prerequisite for the final (key-authorized) ISO upload.
        if step_id in (None, "release-secret-scan-no-key"):
            continue
        assert f"steps.{step_id}.outcome == 'success'" in condition, step_id


def test_workflow_exports_tools_on_pythonpath() -> None:
    env = _workflow().get("env", {})
    assert str(env.get("PYTHONPATH", "")).split(os.pathsep) == ["tools"]


def test_apt_provenance_evidence_flags_are_repeatable() -> None:
    step = next(
        s for s in _steps(_workflow()["jobs"]["build-iso"]) if s.get("id") == "apt-provenance"
    )
    run = str(step.get("run", ""))
    assert re.search(
        r"^\s*--evidence\s+build/iso/package-manifest\.json[\\\s]*$", run, re.MULTILINE
    )
    assert re.search(
        r"^\s*--evidence\s+build/iso/apt-provenance-verification\.json[\\\s]*$",
        run,
        re.MULTILINE,
    )
    assert not re.search(
        r"^\s+build/iso/apt-provenance-verification\.json[\\\s]*$", run, re.MULTILINE
    )


def test_no_always_step_can_access_the_verification_key() -> None:
    """A failure-path step must never have the protected key in scope."""
    for job_name, job in _workflow()["jobs"].items():
        for step in _steps(job):
            if "always()" in str(step.get("if", "")):
                assert not _injects_verify_key(step), (job_name, step.get("name"))


def test_every_verification_key_step_requires_protected_environment_success() -> None:
    """Zero key access is enforced by each step's own condition."""
    steps = _steps(_workflow()["jobs"]["release-gate"])
    keyed = [step for step in steps if _injects_verify_key(step)]
    assert len(keyed) >= 3, [step.get("name") for step in keyed]
    for step in keyed:
        condition = str(step.get("if", ""))
        assert "success()" in condition, step.get("name")
        assert "steps.env-protection.outcome == 'success'" in condition, step.get("name")


def test_failure_path_scan_runs_without_the_verification_key() -> None:
    steps = _steps(_workflow()["jobs"]["release-gate"])
    scan = next(step for step in steps if step.get("id") == "release-secret-scan-no-key")
    condition = str(scan.get("if", ""))
    assert "failure()" in condition
    assert "steps.env-protection.outcome != 'success'" in condition
    assert not _injects_verify_key(scan)
    run = str(scan.get("run", ""))
    assert "tools/artifact_secret_scan.py" in run
    for path in ("build/iso", "build/test/reports", "build/release"):
        assert f"--path {path}" in run
    assert "--output build/test/reports/upload-scan-release-no-key.json" in run
    assert "--secret-env" not in run
    assert "continue-on-error" not in str(scan)
    assert "|| true" not in run


def test_release_report_upload_accepts_either_successful_scan() -> None:
    steps = _steps(_workflow()["jobs"]["release-gate"])
    upload = next(step for step in steps if step.get("name") == "Upload release gate report")
    condition = str(upload.get("if", ""))
    assert "always()" in condition
    assert "steps.release-secret-scan.outcome == 'success'" in condition
    assert "steps.release-secret-scan-no-key.outcome == 'success'" in condition
    paths = str(upload.get("with", {}).get("path", ""))
    assert "build/test/reports/upload-scan-release.json" in paths
    assert "build/test/reports/upload-scan-release-no-key.json" in paths
    for pattern in ("!**/*.key", "!**/attestation*", "!**/.env*", "!**/secret*"):
        assert pattern in paths
    assert upload.get("with", {}).get("if-no-files-found") == "error"


def test_final_upload_is_not_authorized_by_the_no_key_scan() -> None:
    steps = _steps(_workflow()["jobs"]["release-gate"])
    final = next(
        step for step in steps if str(step.get("name", "")).startswith("Upload final validated ISO")
    )
    condition = str(final.get("if", ""))
    assert "steps.release-secret-scan.outcome == 'success'" in condition
    assert "steps.release-secret-scan-no-key" not in condition


def test_final_artifact_sha256_verification_is_a_hard_gate() -> None:
    steps = _steps(_workflow()["jobs"]["release-gate"])
    final_index = next(
        i
        for i, step in enumerate(steps)
        if str(step.get("name", "")).startswith("Upload final validated ISO")
    )
    verify_index = next(
        i
        for i, step in enumerate(steps)
        if step.get("name") == "Download final artifact and verify SHA256"
    )
    assert verify_index > final_index
    verify = steps[verify_index]
    assert "always()" not in str(verify.get("if", ""))
    run = str(verify.get("run", ""))
    assert 'gh run download "${{ github.run_id }}" --repo "${{ github.repository }}"' in run
    assert '--name "${{ needs.build-iso.outputs.final_artifact }}" --dir final-artifact' in run
    assert "sha256sum" in run
    assert "build/iso/${{ needs.build-iso.outputs.iso_name }}" in run
    assert "build/release/artifact-index.json" in run
    assert "build/release/final-artifact-sha256.json" in run
    assert "raise SystemExit(0 if not findings else 1)" in run
    assert "|| true" not in run

    upload = next(
        step for step in steps if step.get("name") == "Upload final artifact verification"
    )
    paths = str(upload.get("with", {}).get("path", ""))
    assert "build/release/final-artifact-sha256.json" in paths
    assert "${{ needs.build-iso.outputs.iso_name }}.sha256" in paths
    assert "always()" not in str(upload.get("if", ""))
    assert "steps.release-secret-scan.outcome == 'success'" in str(upload.get("if", ""))


def test_no_bare_multi_path_evidence_arguments() -> None:
    for job_name, job in _workflow()["jobs"].items():
        for step in _steps(job):
            run = str(step.get("run", ""))
            for line in run.splitlines():
                cleaned = line.strip().rstrip("\\").strip()
                if not cleaned.startswith("--evidence "):
                    continue
                parts = cleaned.split()
                assert len(parts) == 2, (job_name, step.get("name"), cleaned)


def test_identity_freeze_follows_live_config_generation() -> None:
    steps = _steps(_workflow()["jobs"]["build-iso"])
    names = [str(step.get("name", "")) for step in steps]
    live = next(
        index
        for index, name in enumerate(names)
        if name.startswith("Real live-build configuration check")
    )
    freeze = next(
        index
        for index, name in enumerate(names)
        if name.startswith("Freeze source identity and initialise execution evidence")
    )
    environment = next(
        index
        for index, name in enumerate(names)
        if name.startswith("Capture typed build environment schema")
    )
    build = next(index for index, name in enumerate(names) if name.startswith("Build ISO"))
    assert live < freeze < environment < build


def test_build_execution_verification_lifecycle_is_started() -> None:
    step = next(s for s in _steps(_workflow()["jobs"]["build-iso"]) if s.get("name") == "Build ISO")
    run = str(step.get("run", ""))
    start = re.search(
        r"ci_stage_status\.py start\s*\\\s*\n\s*--dir \"\$CI_STATES_DIR\" "
        r"--stage build_execution_verification",
        run,
    )
    stage = re.search(
        r"ci_stage_status\.py stage\s*\\\s*\n\s*--stage build_execution_verification",
        run,
    )
    assert start is not None
    assert stage is not None
    assert start.start() < stage.start()


def test_build_image_bootloader_packages_are_installed() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    assert "apt-get install -y --no-install-recommends" in workflow
    for package in ("isolinux", "syslinux-common", "syslinux"):
        assert package in workflow
