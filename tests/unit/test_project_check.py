"""Tests for the read-only project health checker."""

import json
import subprocess
from pathlib import Path

from tools import project_check

DOCS = project_check.REQUIRED_DOCS
KEY_TESTS = project_check.REQUIRED_TESTS


def _write(root: Path, relative: str, content: str = "") -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _valid_project(root: Path) -> Path:
    """Build a minimal but complete fake repository in a temporary directory."""

    _write(root, "VERSION", "0.1.0-dev\n")
    _write(root, "README.md", "# LX OS\n")
    _write(root, "pyproject.toml", "[project]\nname = 'lx-os'\n")
    _write(root, "src/lx_os/__init__.py", "")
    _write(root, "src/lx_os/project_info.py", "def get_version():\n    return '0.1.0-dev'\n")
    for doc in DOCS:
        _write(root, doc, "# placeholder\n")
    for test in KEY_TESTS:
        _write(root, test, "")
    _write(root, ".github/workflows/ci.yml", "name: CI\n")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True, capture_output=True)
    return root


def test_normal_project_passes_all_checks(tmp_path: Path) -> None:
    results = project_check.run_checks(_valid_project(tmp_path))
    assert project_check.overall_status(results) == "PASS"
    assert all(result.status == "PASS" for result in results)


def test_missing_version_is_detected(tmp_path: Path) -> None:
    root = _valid_project(tmp_path)
    (root / "VERSION").unlink()
    assert project_check.check_version_file(root).status == "FAIL"
    assert project_check.overall_status(project_check.run_checks(root)) == "FAIL"


def test_invalid_version_format_is_detected(tmp_path: Path) -> None:
    root = _valid_project(tmp_path)
    _write(root, "VERSION", "not-a-version\n")
    assert project_check.check_version_format(root).status == "FAIL"


def test_missing_readme_is_detected(tmp_path: Path) -> None:
    root = _valid_project(tmp_path)
    (root / "README.md").unlink()
    assert project_check.check_readme(root).status == "FAIL"


def test_missing_key_config_is_detected(tmp_path: Path) -> None:
    root = _valid_project(tmp_path)
    (root / "pyproject.toml").unlink()
    assert project_check.check_pyproject(root).status == "FAIL"


def test_json_output_is_valid_and_plain(tmp_path: Path, capsys) -> None:
    root = _valid_project(tmp_path)
    rc = project_check.main(["--root", str(root), "--json"])
    output = capsys.readouterr().out
    payload = json.loads(output)
    assert rc == 0
    assert payload["status"] == "PASS"
    assert len(payload["checks"]) == len(project_check.run_checks(root))
    assert "\x1b[" not in output


def test_checks_do_not_modify_files(tmp_path: Path) -> None:
    root = _valid_project(tmp_path)

    def snapshot() -> dict[str, tuple[int, int, bytes]]:
        return {
            str(path.relative_to(root)): (
                path.stat().st_mtime_ns,
                path.stat().st_size,
                path.read_bytes(),
            )
            for path in root.rglob("*")
            if path.is_file() and ".git" not in path.parts
        }

    before = snapshot()
    project_check.run_checks(root)
    assert snapshot() == before
