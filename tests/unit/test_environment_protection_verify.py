"""Tests for honest GitHub environment protection verification (LXOS-011 task 3)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import environment_protection_verify as epv

TOOL = Path(__file__).resolve().parents[2] / "tools" / "environment_protection_verify.py"
TOKEN = "ghp_abcdefghijklmnopqrstuvwxyz0123456789"

WORKFLOW = """\
name: iso-build
jobs:
  build-iso:
    runs-on: ubuntu-24.04
    steps:
      - name: Build ISO
        run: echo building
  release-gate:
    needs: build-iso
    environment:
      name: lxos-release-gate
    steps:
      - name: Verify protected environment configuration
        id: env-protection
        run: |
          umask 077
          KEY_FILE="$RUNNER_TEMP/lxos-attestation-verify.key"
          trap 'rm -f "$KEY_FILE"' EXIT INT TERM HUP
          chmod 600 "$KEY_FILE"
          python tools/environment_protection_verify.py --repo example/repo
      - name: Evaluate gate
        env:
          LXOS_ATTESTATION_VERIFY_KEY: ${{ secrets.LXOS_ATTESTATION_VERIFY_KEY }}
        run: python tools/release_gate.py
"""


def _api_document(
    *,
    reviewers: Any = None,
    policy: Any = None,
) -> dict[str, Any]:
    document: dict[str, Any] = {
        "name": "lxos-release-gate",
        "protection_rules": [
            {
                "type": "required_reviewers",
                "reviewers": reviewers if reviewers is not None else [{"id": 42}],
            }
        ],
        "deployment_branch_policy": (
            policy
            if policy is not None
            else {
                "protected_branches": False,
                "custom_branch_policies": True,
                "branches": ["main", "release/*"],
            }
        ),
    }
    return document


def _statuses(report: dict[str, Any]) -> dict[str, str]:
    return {check["name"]: check["status"] for check in report["checks"]}


def _verify(
    document: dict[str, Any] | None = None,
    workflow: str = WORKFLOW,
    *,
    ref: str = "main",
    api_error: str | None = None,
) -> dict[str, Any]:
    return epv.verify_environment(document, workflow, ref=ref, api_error=api_error)


def test_fully_protected_environment_passes() -> None:
    report = _verify(_api_document())
    assert report["overall"] == "PASS"
    assert _statuses(report) == {
        "environment_api": "PASS",
        "required_reviewers": "PASS",
        "branch_policy": "PASS",
        "current_branch_allowed": "PASS",
        "verify_key_isolation": "PASS",
        "gate_error_handling": "PASS",
        "release_key_boundary": "PASS",
    }
    assert all(set(check) == {"name", "status", "detail"} for check in report["checks"])


def test_protected_branches_without_explicit_names_is_not_verified() -> None:
    report = _verify(_api_document(policy={"protected_branches": True}))
    assert _statuses(report)["branch_policy"] == "PASS"
    assert _statuses(report)["current_branch_allowed"] == "NOT_VERIFIED"
    assert report["overall"] == "NOT_VERIFIED"


def test_api_404_is_never_pass() -> None:
    report = _verify(None, api_error="HTTP 404: Not Found")
    assert _statuses(report)["environment_api"] == "NOT_VERIFIED"
    assert report["overall"] == "NOT_VERIFIED"
    assert all(check["status"] == "NOT_VERIFIED" for check in report["checks"])


def test_api_403_is_never_pass() -> None:
    report = _verify({}, api_error="HTTP 403 Forbidden")
    assert _statuses(report)["environment_api"] == "NOT_VERIFIED"
    assert report["overall"] == "NOT_VERIFIED"


def test_error_payload_without_api_error_is_not_verified() -> None:
    payload = {"message": "Not Found", "documentation_url": "https://docs.example.test"}
    report = _verify(payload)
    assert _statuses(report)["environment_api"] == "NOT_VERIFIED"
    assert report["overall"] == "NOT_VERIFIED"


def test_missing_reviewers_is_not_verified() -> None:
    report = _verify(_api_document(reviewers=[]))
    assert _statuses(report)["required_reviewers"] == "NOT_VERIFIED"
    assert report["overall"] == "NOT_VERIFIED"


def test_reviewer_without_id_or_login_is_not_verified() -> None:
    report = _verify(_api_document(reviewers=[{"type": "User"}]))
    assert _statuses(report)["required_reviewers"] == "NOT_VERIFIED"
    assert report["overall"] == "NOT_VERIFIED"


def test_missing_branch_policy_is_not_verified() -> None:
    document = _api_document(policy=None)
    del document["deployment_branch_policy"]
    report = _verify(document)
    assert _statuses(report)["branch_policy"] == "NOT_VERIFIED"
    assert _statuses(report)["current_branch_allowed"] == "NOT_VERIFIED"
    assert report["overall"] == "NOT_VERIFIED"


def test_custom_policy_without_explicit_branches_is_not_verified() -> None:
    report = _verify(_api_document(policy={"custom_branch_policies": True}))
    assert _statuses(report)["branch_policy"] == "NOT_VERIFIED"
    assert report["overall"] == "NOT_VERIFIED"


def test_document_level_allowed_branches_are_verified() -> None:
    document = _api_document(policy={"protected_branches": True})
    document["allowed_branches"] = ["release/*"]
    report = _verify(document, ref="main")
    assert _statuses(report)["branch_policy"] == "PASS"
    assert _statuses(report)["current_branch_allowed"] == "FAIL"
    assert report["overall"] == "FAIL"


def test_current_branch_disallowed_fails() -> None:
    report = _verify(_api_document(), ref="feature/unauthorized")
    assert _statuses(report)["current_branch_allowed"] == "FAIL"
    assert report["overall"] == "FAIL"


def test_fnmatch_branch_pattern_allows_release_ref() -> None:
    report = _verify(_api_document(), ref="release/1.2.3")
    assert _statuses(report)["current_branch_allowed"] == "PASS"
    assert report["overall"] == "PASS"


def test_verify_key_leak_in_build_job_fails() -> None:
    leaked = WORKFLOW.replace(
        "        run: echo building\n",
        "        env:\n          LXOS_ATTESTATION_VERIFY_KEY: ${{ secrets.X }}\n",
    )
    report = _verify(_api_document(), leaked)
    assert _statuses(report)["verify_key_isolation"] == "FAIL"
    assert report["overall"] == "FAIL"


def test_release_job_missing_environment_fails() -> None:
    changed = WORKFLOW.replace(
        "    environment:\n      name: lxos-release-gate\n", "    environment: other-env\n"
    )
    report = _verify(_api_document(), changed)
    assert _statuses(report)["verify_key_isolation"] == "FAIL"
    assert report["overall"] == "FAIL"


def test_release_job_missing_secret_reference_fails() -> None:
    changed = WORKFLOW.replace(
        "          LXOS_ATTESTATION_VERIFY_KEY: ${{ secrets.LXOS_ATTESTATION_VERIFY_KEY }}\n", ""
    )
    report = _verify(_api_document(), changed)
    assert _statuses(report)["verify_key_isolation"] == "FAIL"
    assert report["overall"] == "FAIL"


@pytest.mark.parametrize(
    "swallow",
    ["    continue-on-error: true\n", "        run: python tools/release_gate.py || true\n"],
)
def test_workflow_swallowing_gate_error_fails(swallow: str) -> None:
    anchor = "      - name: Evaluate gate\n"
    changed = WORKFLOW.replace(anchor, f"{swallow}      - name: Evaluate gate\n")
    report = _verify(_api_document(), changed)
    assert _statuses(report)["gate_error_handling"] == "FAIL"
    assert report["overall"] == "FAIL"


def test_missing_jobs_fail_workflow_checks() -> None:
    report = _verify(_api_document(), "name: empty\njobs: {}\n")
    assert _statuses(report)["verify_key_isolation"] == "FAIL"
    assert report["overall"] == "FAIL"


def test_canonical_hash_is_reproducible() -> None:
    first = _verify(_api_document())
    second = _verify(_api_document())
    assert first == second
    payload = {key: value for key, value in first.items() if key != "report_sha256"}
    assert first["report_sha256"] == epv._canonical_hash(payload)
    assert len(first["report_sha256"]) == 64


def test_no_secret_or_token_strings_in_report() -> None:
    document = _api_document(reviewers=[{"id": 1, "login": TOKEN}])
    report = _verify(document, WORKFLOW, api_error=f"gh: bad credentials {TOKEN}")
    serialized = json.dumps(report, sort_keys=True)
    assert TOKEN not in serialized
    assert "LXOS_ATTESTATION_VERIFY_KEY" not in serialized
    assert "gh: bad credentials" not in serialized
    assert report["overall"] == "NOT_VERIFIED"


def _cli(
    tmp_path: Path,
    *,
    api_json: Path | None,
    workflow: Path | None = None,
    output: Path | None = None,
    ref: str = "main",
    env: dict[str, str] | None = None,
    extra_args: list[str] | None = None,
) -> tuple[int, dict[str, Any], str]:
    workflow_file = workflow or tmp_path / "workflow.yml"
    workflow_file.write_text(WORKFLOW, encoding="utf-8")
    output_file = output or tmp_path / "report.json"
    command = [
        "--repo",
        "yaoyongli1974-dotcom/lxos",
        "--environment",
        "lxos-release-gate",
        "--ref",
        ref,
        "--workflow",
        str(workflow_file),
        "--output",
        str(output_file),
    ]
    if api_json is not None:
        command += ["--api-json", str(api_json)]
    if extra_args:
        command += extra_args
    result = subprocess.run(
        [sys.executable, str(TOOL), *command],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, **(env or {})},
    )
    return result.returncode, json.loads(output_file.read_text(encoding="utf-8")), result.stdout


def test_cli_pass_exit_code_and_written_hash(tmp_path: Path) -> None:
    api = tmp_path / "api.json"
    api.write_text(json.dumps(_api_document()), encoding="utf-8")
    code, report, stdout = _cli(tmp_path, api_json=api)
    assert code == 0
    assert report["overall"] == "PASS"
    assert str(tmp_path / "report.json") in stdout
    payload = {key: value for key, value in report.items() if key != "report_sha256"}
    assert report["report_sha256"] == epv._canonical_hash(payload)
    assert (tmp_path / "report.json").exists()


def test_cli_not_verified_exit_code(tmp_path: Path) -> None:
    api = tmp_path / "api.json"
    document = _api_document(reviewers=[])
    api.write_text(json.dumps(document), encoding="utf-8")
    code, report, _ = _cli(tmp_path, api_json=api)
    assert code == 1
    assert report["overall"] == "NOT_VERIFIED"
    assert _statuses(report)["required_reviewers"] == "NOT_VERIFIED"


def test_cli_fail_exit_code(tmp_path: Path) -> None:
    api = tmp_path / "api.json"
    api.write_text(json.dumps(_api_document()), encoding="utf-8")
    code, report, _ = _cli(tmp_path, api_json=api, ref="feature/forbidden")
    assert code == 1
    assert report["overall"] == "FAIL"
    assert _statuses(report)["current_branch_allowed"] == "FAIL"


def test_cli_missing_api_json_is_not_verified(tmp_path: Path) -> None:
    code, report, _ = _cli(tmp_path, api_json=tmp_path / "does-not-exist.json")
    assert code == 1
    assert report["overall"] == "NOT_VERIFIED"


def test_cli_gh_api_404_is_not_verified_without_echoing_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    def fake_run(*args: Any, **kwargs: Any) -> SimpleNamespace:
        calls.append(list(args[0]))
        return SimpleNamespace(
            returncode=1, stdout="", stderr=f"gh: Not Found (HTTP 404) token={TOKEN}"
        )

    monkeypatch.setattr(epv.subprocess, "run", fake_run)
    workflow = tmp_path / "workflow.yml"
    workflow.write_text(WORKFLOW, encoding="utf-8")
    output = tmp_path / "report.json"
    code = epv.main(
        [
            "--repo",
            "yaoyongli1974-dotcom/lxos",
            "--environment",
            "lxos-release-gate",
            "--ref",
            "main",
            "--workflow",
            str(workflow),
            "--output",
            str(output),
        ]
    )
    report = json.loads(output.read_text(encoding="utf-8"))
    assert code == 1
    assert report["overall"] == "NOT_VERIFIED"
    assert TOKEN not in output.read_text(encoding="utf-8")
    assert calls[0][2] == "repos/yaoyongli1974-dotcom/lxos/environments/lxos-release-gate"


def test_cli_gh_api_success_returns_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(*args: Any, **kwargs: Any) -> SimpleNamespace:
        return SimpleNamespace(returncode=0, stdout=json.dumps(_api_document()), stderr="")

    monkeypatch.setattr(epv.subprocess, "run", fake_run)
    workflow = tmp_path / "workflow.yml"
    workflow.write_text(WORKFLOW, encoding="utf-8")
    output = tmp_path / "report.json"
    code = epv.main(
        [
            "--repo",
            "owner/repo",
            "--environment",
            "lxos-release-gate",
            "--ref",
            "main",
            "--workflow",
            str(workflow),
            "--output",
            str(output),
        ]
    )
    assert code == 0
    assert json.loads(output.read_text(encoding="utf-8"))["overall"] == "PASS"


# --- LXOS-013: run-bound, redacted report context -------------------------


BINDINGS: dict[str, str] = {
    "repo": "yaoyongli1974-dotcom/lxos",
    "environment": "lxos-release-gate",
    "workflow": ".github/workflows/iso-build.yml",
    "commit": "0123456789abcdef0123456789abcdef01234567",
    "run_id": "987654321",
    "run_attempt": "2",
}
BINDING_FIELDS = tuple(BINDINGS)


def _verify_bound(
    document: dict[str, Any] | None = None,
    workflow_text: str = WORKFLOW,
    *,
    api_error: str | None = None,
    **overrides: str,
) -> dict[str, Any]:
    bindings = {**BINDINGS, **overrides}
    return epv.verify_environment(
        document,
        workflow_text,
        ref="main",
        api_error=api_error,
        repo=bindings["repo"],
        environment=bindings["environment"],
        workflow_path=bindings["workflow"],
        commit=bindings["commit"],
        run_id=bindings["run_id"],
        run_attempt=bindings["run_attempt"],
    )


def test_report_contains_all_binding_fields() -> None:
    report = _verify_bound(_api_document())
    assert report["ref"] == "main"
    for field in BINDING_FIELDS:
        assert report[field] == BINDINGS[field]
    assert (
        report["purpose"]
        == epv.verify_environment(_api_document(), WORKFLOW, ref="main")["purpose"]
    )


def test_fully_protected_pass_still_works_with_bindings() -> None:
    report = _verify_bound(_api_document())
    assert report["overall"] == "PASS"
    assert _statuses(report) == {
        "environment_api": "PASS",
        "required_reviewers": "PASS",
        "branch_policy": "PASS",
        "current_branch_allowed": "PASS",
        "verify_key_isolation": "PASS",
        "gate_error_handling": "PASS",
        "release_key_boundary": "PASS",
    }
    for field in BINDING_FIELDS:
        assert report[field] == BINDINGS[field]


@pytest.mark.parametrize("field", BINDING_FIELDS)
def test_canonical_hash_changes_when_binding_changes(field: str) -> None:
    original = _verify_bound(_api_document())
    changed = _verify_bound(_api_document(), **{field: "changed-value"})
    assert changed[field] == "changed-value"
    assert changed["report_sha256"] != original["report_sha256"]
    payload = {key: value for key, value in changed.items() if key != "report_sha256"}
    assert changed["report_sha256"] == epv._canonical_hash(payload)


def test_bound_report_does_not_contain_token_or_reviewer_identity() -> None:
    document = _api_document(reviewers=[{"id": 1, "login": TOKEN}])
    report = _verify_bound(document, api_error=f"gh: bad credentials {TOKEN}")
    serialized = json.dumps(report, sort_keys=True)
    assert TOKEN not in serialized
    assert "LXOS_ATTESTATION_VERIFY_KEY" not in serialized
    assert "gh: bad credentials" not in serialized
    for field in BINDING_FIELDS:
        assert report[field] == BINDINGS[field]


@pytest.mark.parametrize(
    ("document", "api_error"),
    [
        (None, "HTTP 404: Not Found"),
        ({}, "HTTP 403 Forbidden"),
    ],
)
def test_404_and_403_stay_not_verified_with_bindings(
    document: dict[str, Any] | None, api_error: str
) -> None:
    report = _verify_bound(document, api_error=api_error)
    assert report["overall"] == "NOT_VERIFIED"
    assert _statuses(report)["environment_api"] == "NOT_VERIFIED"
    assert all(check["status"] == "NOT_VERIFIED" for check in report["checks"])
    for field in BINDING_FIELDS:
        assert report[field] == BINDINGS[field]


def test_cli_binding_env_fallbacks(tmp_path: Path) -> None:
    api = tmp_path / "api.json"
    api.write_text(json.dumps(_api_document()), encoding="utf-8")
    env = {
        "GITHUB_SHA": "aaaabbbbccccddddeeeeffff0000111122223333",
        "GITHUB_RUN_ID": "55556666",
        "GITHUB_RUN_ATTEMPT": "3",
    }
    code, report, _ = _cli(tmp_path, api_json=api, env=env)
    assert code == 0
    assert report["repo"] == "yaoyongli1974-dotcom/lxos"
    assert report["environment"] == "lxos-release-gate"
    assert report["workflow"] == str(tmp_path / "workflow.yml")
    assert report["commit"] == env["GITHUB_SHA"]
    assert report["run_id"] == env["GITHUB_RUN_ID"]
    assert report["run_attempt"] == env["GITHUB_RUN_ATTEMPT"]


def test_cli_explicit_binding_flags_override_env(tmp_path: Path) -> None:
    api = tmp_path / "api.json"
    api.write_text(json.dumps(_api_document()), encoding="utf-8")
    workflow = tmp_path / "custom.yml"
    env = {
        "GITHUB_SHA": "ignored-sha",
        "GITHUB_RUN_ID": "ignored-run",
        "GITHUB_RUN_ATTEMPT": "ignored-attempt",
    }
    extra_args = [
        "--repo",
        "other-owner/other-repo",
        "--environment",
        "other-environment",
        "--commit",
        "explicit-sha",
        "--run-id",
        "424242",
        "--run-attempt",
        "7",
    ]
    code, report, _ = _cli(
        tmp_path, api_json=api, workflow=workflow, env=env, extra_args=extra_args
    )
    assert code == 0
    assert report["repo"] == "other-owner/other-repo"
    assert report["environment"] == "other-environment"
    assert report["workflow"] == str(workflow)
    assert report["commit"] == "explicit-sha"
    assert report["run_id"] == "424242"
    assert report["run_attempt"] == "7"


def test_cli_404_with_bindings_never_echoes_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[list[str]] = []

    def fake_run(*args: Any, **kwargs: Any) -> SimpleNamespace:
        calls.append(list(args[0]))
        return SimpleNamespace(
            returncode=1, stdout="", stderr=f"gh: Not Found (HTTP 404) token={TOKEN}"
        )

    monkeypatch.setattr(epv.subprocess, "run", fake_run)
    monkeypatch.setenv("GITHUB_SHA", "abcdef1234567890")
    monkeypatch.setenv("GITHUB_RUN_ID", "123456")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "4")
    workflow = tmp_path / "workflow.yml"
    workflow.write_text(WORKFLOW, encoding="utf-8")
    output = tmp_path / "report.json"
    code = epv.main(
        [
            "--repo",
            "yaoyongli1974-dotcom/lxos",
            "--environment",
            "lxos-release-gate",
            "--ref",
            "main",
            "--workflow",
            str(workflow),
            "--output",
            str(output),
        ]
    )
    serialized = output.read_text(encoding="utf-8")
    report = json.loads(serialized)
    assert code == 1
    assert report["overall"] == "NOT_VERIFIED"
    assert report["commit"] == "abcdef1234567890"
    assert report["run_id"] == "123456"
    assert report["run_attempt"] == "4"
    assert TOKEN not in serialized
    assert calls[0][2] == "repos/yaoyongli1974-dotcom/lxos/environments/lxos-release-gate"


_ENV_STEP = """      - name: Verify protected environment configuration
        id: env-protection
        run: |
          umask 077
          KEY_FILE="$RUNNER_TEMP/lxos-attestation-verify.key"
          trap 'rm -f "$KEY_FILE"' EXIT INT TERM HUP
          chmod 600 "$KEY_FILE"
          python tools/environment_protection_verify.py --repo example/repo
"""

_GATE_STEP = """      - name: Evaluate gate
        env:
          LXOS_ATTESTATION_VERIFY_KEY: ${{ secrets.LXOS_ATTESTATION_VERIFY_KEY }}
        run: python tools/release_gate.py
"""


def test_release_key_boundary_fails_without_environment_verification() -> None:
    workflow = WORKFLOW.replace(_ENV_STEP, "")
    report = _verify(_api_document(), workflow=workflow)
    assert _statuses(report)["release_key_boundary"] == "FAIL"
    assert report["overall"] == "FAIL"


def test_release_key_boundary_fails_when_verification_follows_key_use() -> None:
    workflow = WORKFLOW.replace(_ENV_STEP + _GATE_STEP, _GATE_STEP + _ENV_STEP)
    assert workflow != WORKFLOW
    report = _verify(_api_document(), workflow=workflow)
    assert _statuses(report)["release_key_boundary"] == "FAIL"
    assert report["overall"] == "FAIL"


def test_release_key_boundary_fails_without_temp_file_hygiene() -> None:
    workflow = WORKFLOW.replace("umask 077\n", "")
    report = _verify(_api_document(), workflow=workflow)
    assert _statuses(report)["release_key_boundary"] == "FAIL"
    assert report["overall"] == "FAIL"


def test_release_key_boundary_not_verified_without_key_use() -> None:
    workflow = WORKFLOW.replace(
        "          LXOS_ATTESTATION_VERIFY_KEY: ${{ secrets.LXOS_ATTESTATION_VERIFY_KEY }}\n", ""
    )
    report = _verify(_api_document(), workflow=workflow)
    assert _statuses(report)["release_key_boundary"] == "NOT_VERIFIED"


# --- LXOS-014: minimal-permission API reads and honest failure blocking ----


def test_dedicated_credential_source_label(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GH_ENV_READ_TOKEN", TOKEN)
    report = _verify(_api_document())
    assert report["api_permission_source"] == "dedicated-read-credential"
    assert report["overall"] == "PASS"
    assert TOKEN not in json.dumps(report, sort_keys=True)


def test_default_token_source_label(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GH_ENV_READ_TOKEN", raising=False)
    monkeypatch.setenv("GH_TOKEN", TOKEN)
    report = _verify(_api_document())
    assert report["api_permission_source"] == "default-github-token"
    assert TOKEN not in json.dumps(report, sort_keys=True)


@pytest.mark.parametrize(
    ("api_error", "expected_status"),
    [
        ("HTTP 401 Unauthorized", "401"),
        ("HTTP 403 Forbidden", "403"),
        ("HTTP 404 Not Found", "404"),
        ("GitHub API request timed out", "timeout"),
        ("GitHub API request could not be completed", "timeout"),
        ("GitHub API response was not valid JSON", "malformed"),
        ("GitHub API response was not an object", "malformed"),
    ],
)
def test_classified_api_errors_are_never_pass(api_error: str, expected_status: str) -> None:
    report = _verify(None, api_error=api_error)
    assert report["api_status"] == expected_status
    assert report["overall"] == "NOT_VERIFIED"
    assert all(check["status"] == "NOT_VERIFIED" for check in report["checks"])


def test_api_status_is_ok_only_with_environment_evidence() -> None:
    assert _verify(_api_document())["api_status"] == "ok"
    error_payload = {"message": "Not Found", "documentation_url": "https://docs.example.test"}
    assert _verify(error_payload)["api_status"] == "unavailable"


@pytest.mark.parametrize(
    "reviewers",
    [[], [{}], [{"login": "   "}], [{"id": ""}], ["anonymous"], [None]],
)
def test_reviewers_without_identity_are_not_verified(reviewers: Any) -> None:
    report = _verify(_api_document(reviewers=reviewers))
    assert _statuses(report)["required_reviewers"] == "NOT_VERIFIED"
    assert report["overall"] == "NOT_VERIFIED"


def test_nested_custom_policy_without_branches_is_not_verified() -> None:
    report = _verify(_api_document(policy={"custom": {"custom_branch_policies": True}}))
    assert _statuses(report)["branch_policy"] == "NOT_VERIFIED"
    assert _statuses(report)["current_branch_allowed"] == "NOT_VERIFIED"
    assert report["overall"] == "NOT_VERIFIED"


def test_api_permission_source_is_bound_into_hash() -> None:
    first = epv.verify_environment(
        _api_document(), WORKFLOW, ref="main", api_permission_source=epv.DEDICATED_READ_CREDENTIAL
    )
    second = epv.verify_environment(
        _api_document(), WORKFLOW, ref="main", api_permission_source=epv.DEFAULT_GITHUB_TOKEN
    )
    assert first["api_permission_source"] == "dedicated-read-credential"
    assert second["api_permission_source"] == "default-github-token"
    assert first["report_sha256"] != second["report_sha256"]


def test_api_status_is_bound_into_hash() -> None:
    first = epv.verify_environment(_api_document(), WORKFLOW, ref="main", api_status="ok")
    second = epv.verify_environment(_api_document(), WORKFLOW, ref="main", api_status="unavailable")
    assert first["api_status"] == "ok"
    assert second["api_status"] == "unavailable"
    assert first["report_sha256"] != second["report_sha256"]


def test_bound_report_has_both_new_fields_without_secret_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GH_ENV_READ_TOKEN", TOKEN)
    report = _verify_bound(_api_document(reviewers=[{"id": 1, "login": TOKEN}]))
    assert report["api_permission_source"] == "dedicated-read-credential"
    assert report["api_status"] == "ok"
    serialized = json.dumps(report, sort_keys=True)
    assert TOKEN not in serialized
    assert "LXOS_ATTESTATION_VERIFY_KEY" not in serialized
    payload = {key: value for key, value in report.items() if key != "report_sha256"}
    assert report["report_sha256"] == epv._canonical_hash(payload)


def test_cli_prefers_dedicated_read_token_without_echoing_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    child_envs: list[dict[str, str]] = []

    def fake_run(*args: Any, **kwargs: Any) -> SimpleNamespace:
        child_envs.append(dict(kwargs["env"]))
        return SimpleNamespace(returncode=0, stdout=json.dumps(_api_document()), stderr="")

    monkeypatch.setattr(epv.subprocess, "run", fake_run)
    monkeypatch.setenv("GH_ENV_READ_TOKEN", TOKEN)
    monkeypatch.setenv("GH_TOKEN", "ghp_defaulttokenvalue")
    workflow = tmp_path / "workflow.yml"
    workflow.write_text(WORKFLOW, encoding="utf-8")
    output = tmp_path / "report.json"
    code = epv.main(
        [
            "--repo",
            "owner/repo",
            "--environment",
            "lxos-release-gate",
            "--ref",
            "main",
            "--workflow",
            str(workflow),
            "--output",
            str(output),
        ]
    )
    serialized = output.read_text(encoding="utf-8")
    report = json.loads(serialized)
    assert code == 0
    assert report["api_permission_source"] == "dedicated-read-credential"
    assert child_envs[0]["GH_TOKEN"] == TOKEN
    assert TOKEN not in serialized
    assert "ghp_defaulttokenvalue" not in serialized


def test_cli_gh_api_401_is_not_verified(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(*args: Any, **kwargs: Any) -> SimpleNamespace:
        return SimpleNamespace(
            returncode=1, stdout="", stderr="gh: Unauthorized (HTTP 401) credential"
        )

    monkeypatch.setattr(epv.subprocess, "run", fake_run)
    workflow = tmp_path / "workflow.yml"
    workflow.write_text(WORKFLOW, encoding="utf-8")
    output = tmp_path / "report.json"
    code = epv.main(
        [
            "--repo",
            "owner/repo",
            "--environment",
            "lxos-release-gate",
            "--ref",
            "main",
            "--workflow",
            str(workflow),
            "--output",
            str(output),
        ]
    )
    report = json.loads(output.read_text(encoding="utf-8"))
    assert code == 1
    assert report["api_status"] == "401"
    assert report["overall"] == "NOT_VERIFIED"
    assert "credential" not in output.read_text(encoding="utf-8")


def test_cli_gh_api_timeout_is_not_verified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_run(*args: Any, **kwargs: Any) -> SimpleNamespace:
        raise subprocess.TimeoutExpired(args[0], 30)

    monkeypatch.setattr(epv.subprocess, "run", fake_run)
    workflow = tmp_path / "workflow.yml"
    workflow.write_text(WORKFLOW, encoding="utf-8")
    output = tmp_path / "report.json"
    code = epv.main(
        [
            "--repo",
            "owner/repo",
            "--environment",
            "lxos-release-gate",
            "--ref",
            "main",
            "--workflow",
            str(workflow),
            "--output",
            str(output),
        ]
    )
    report = json.loads(output.read_text(encoding="utf-8"))
    assert code == 1
    assert report["api_status"] == "timeout"
    assert report["overall"] == "NOT_VERIFIED"


def test_cli_gh_api_malformed_json_is_not_verified(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fake_run(*args: Any, **kwargs: Any) -> SimpleNamespace:
        return SimpleNamespace(returncode=0, stdout="not valid json", stderr="")

    monkeypatch.setattr(epv.subprocess, "run", fake_run)
    workflow = tmp_path / "workflow.yml"
    workflow.write_text(WORKFLOW, encoding="utf-8")
    output = tmp_path / "report.json"
    code = epv.main(
        [
            "--repo",
            "owner/repo",
            "--environment",
            "lxos-release-gate",
            "--ref",
            "main",
            "--workflow",
            str(workflow),
            "--output",
            str(output),
        ]
    )
    report = json.loads(output.read_text(encoding="utf-8"))
    assert code == 1
    assert report["api_status"] == "malformed"
    assert report["overall"] == "NOT_VERIFIED"
