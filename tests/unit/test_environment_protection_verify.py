"""Tests for honest GitHub environment protection verification (LXOS-011 task 3)."""

from __future__ import annotations

import json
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
    anchor = "    steps:\n      - name: Evaluate gate\n"
    changed = WORKFLOW.replace(anchor, f"    steps:\n{swallow}      - name: Evaluate gate\n")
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
    result = subprocess.run(
        [sys.executable, str(TOOL), *command], capture_output=True, text=True, check=False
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
