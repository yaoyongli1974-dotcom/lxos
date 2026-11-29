"""Static checks for the build and QEMU test shell scripts."""

from __future__ import annotations

import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = sorted((ROOT / "scripts" / "build").glob("lxos-*")) + sorted(
    (ROOT / "scripts" / "test").glob("lxos-*")
)
AUTO = sorted((ROOT / "config" / "live-build" / "auto").glob("*"))
HOOKS = sorted((ROOT / "config" / "live-build" / "config" / "hooks").rglob("*.hook.chroot"))
ALL_SCRIPTS = SCRIPTS + AUTO + HOOKS


def test_expected_scripts_exist() -> None:
    names = {path.name for path in SCRIPTS}
    required = {
        "lxos-common",
        "lxos-check-build-env",
        "lxos-build-iso",
        "lxos-clean-build",
        "lxos-validate-iso",
        "lxos-generate-manifest",
        "lxos-generate-build-info",
        "lxos-test-common",
        "lxos-test-iso",
        "lxos-test-uefi",
        "lxos-test-live",
        "lxos-test-desktop",
        "lxos-test-chinese",
    }
    assert required <= names, required - names


def test_all_scripts_have_valid_shell_syntax() -> None:
    assert ALL_SCRIPTS
    result = subprocess.run(
        ["bash", "-n", *[str(path) for path in ALL_SCRIPTS]],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr


def test_dispatch_scripts_are_executable() -> None:
    for path in SCRIPTS + AUTO + HOOKS:
        assert path.stat().st_mode & stat.S_IXUSR, f"not executable: {path}"


def test_dispatch_scripts_support_help() -> None:
    for path in SCRIPTS:
        if path.name in {"lxos-common", "lxos-test-common"}:
            continue
        result = subprocess.run(
            [str(path), "--help"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        assert result.returncode == 0, f"{path.name}: {result.stderr}"


def test_build_scripts_do_not_disable_security() -> None:
    for path in SCRIPTS + AUTO + HOOKS:
        text = path.read_text(encoding="utf-8", errors="replace")
        assert "--apt-secure false" not in text, path
        assert "apt-secure=false" not in text, path


def test_clean_script_uses_only_fixed_paths() -> None:
    text = (ROOT / "scripts" / "build" / "lxos-clean-build").read_text(encoding="utf-8")
    assert "realpath" in text
    for forbidden in ('rm -rf "$', "rm -rf ${", "find . -delete"):
        assert forbidden not in text
