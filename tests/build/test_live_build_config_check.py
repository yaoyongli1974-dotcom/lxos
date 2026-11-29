"""Tests for static vs. real Live Build configuration checks."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "build" / "lxos-check-live-build-config"
MAKEFILE = ROOT / "Makefile"


def run_check(
    report_dir: Path,
    *,
    env_overrides: dict[str, str] | None = None,
    fake_lb: bool = False,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    for key in (
        "LXOS_DEBIAN_MIRROR",
        "LXOS_SECURITY_MIRROR",
        "LXOS_CACHE",
        "LXOS_BOOTLOADERS",
        "LXOS_UEFI_SECURE_BOOT",
        "LXOS_TEST_FORCE_LB_MISSING",
    ):
        env.pop(key, None)
    if env_overrides:
        env.update(env_overrides)
    if fake_lb:
        bin_dir = report_dir / "bin"
        bin_dir.mkdir(parents=True, exist_ok=True)
        lb = bin_dir / "lb"
        lb.write_text(
            "#!/usr/bin/env bash\n"
            'if [[ "${1:-}" == "version" || "${1:-}" == "--version" ]]; then '
            'echo "live-build fake"; exit 0; fi\n'
            'if [[ "${1:-}" == "config" || "${2:-}" == "config" ]]; then '
            'echo "fake lb config"; exit 0; fi\n'
            "exit 1\n",
            encoding="utf-8",
        )
        lb.chmod(0o755)
        env["PATH"] = f"{bin_dir}{os.pathsep}{env['PATH']}"
    return subprocess.run(
        [str(SCRIPT), "--report-dir", str(report_dir)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


def read_report(report_dir: Path) -> dict[str, object]:
    return json.loads((report_dir / "live-build-config.json").read_text(encoding="utf-8"))


def test_missing_lb_is_blocked_and_static_pass_is_not_promoted(tmp_path: Path) -> None:
    result = run_check(tmp_path, env_overrides={"LXOS_TEST_FORCE_LB_MISSING": "1"})
    assert result.returncode == 2, result.stderr
    assert "static_config_check: PASS" in result.stdout
    assert "live_build_config_check: BLOCKED" in result.stderr
    report = read_report(tmp_path)
    assert report["static_config_check"] == "PASS"
    assert report["live_build_config_check"] == "BLOCKED"
    assert report["live_build_execution"] == "NOT VERIFIED"
    assert report["iso_artifact_validation"] == "NOT VERIFIED"
    assert report["overall"] == "BLOCKED"
    assert report["exit_code"] == 2
    logs = report["logs"]
    assert isinstance(logs, dict)
    for log in logs.values():
        assert Path(str(log)).is_file()


def test_fake_lb_executes_real_config_and_reports_pass(tmp_path: Path) -> None:
    result = run_check(tmp_path, fake_lb=True)
    assert result.returncode == 0, result.stderr
    assert "live_build_config_check: PASS" in result.stdout
    report = read_report(tmp_path)
    assert report["static_config_check"] == "PASS"
    assert report["live_build_config_check"] == "PASS"
    assert report["overall"] == "PASS"
    assert report["exit_code"] == 0
    assert report["lb_version"] == "live-build fake"
    logs = report["logs"]
    assert isinstance(logs, dict)
    assert "lb config" in Path(str(logs["live_build_config"])).read_text(encoding="utf-8")


def test_static_failure_short_circuits_before_lb_config(tmp_path: Path) -> None:
    result = run_check(
        tmp_path,
        env_overrides={"LXOS_DEBIAN_MIRROR": "http://mirror.example.org/debian"},
        fake_lb=True,
    )
    assert result.returncode == 1
    report = read_report(tmp_path)
    assert report["static_config_check"] == "FAIL"
    assert report["live_build_config_check"] == "NOT VERIFIED"
    assert report["overall"] == "FAIL"
    assert not (tmp_path / "live-build-config.log").exists()


def test_invalid_argument_returns_exit_code_four(tmp_path: Path) -> None:
    result = subprocess.run(
        [str(SCRIPT), "--unknown-option"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 4


def test_make_targets_separate_static_and_real_checks() -> None:
    text = MAKEFILE.read_text(encoding="utf-8")
    assert "iso-static-check:\n\t./config/live-build/auto/config --check\n" in text
    assert "iso-config-check:\n\t./scripts/build/lxos-check-live-build-config\n" in text
