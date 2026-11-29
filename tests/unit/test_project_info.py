"""Unit tests for the project metadata interface."""

import importlib.metadata
from pathlib import Path

from lx_os import project_info

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_project_name_is_correct() -> None:
    assert project_info.PROJECT_NAME == "LX OS"


def test_version_is_retrievable() -> None:
    assert project_info.get_version()


def test_version_format_is_valid() -> None:
    assert project_info.is_valid_version(project_info.get_version())


def test_project_stage_is_correct() -> None:
    assert project_info.PROJECT_STAGE == "DEVELOPMENT"
    assert project_info.PROJECT_STAGE in project_info.VALID_STAGES


def test_metadata_fields_are_complete() -> None:
    info = project_info.get_project_info()
    assert info.name == "LX OS"
    assert info.version == project_info.get_version()
    assert info.stage == "DEVELOPMENT"
    assert info.debian_release == "13"
    assert info.debian_codename == "trixie"
    assert info.debian_baseline == "Debian Stable 13 (trixie)"
    assert info.architecture == "amd64"
    assert info.desktop_environment == "XFCE"
    assert info.python_min_version == "3.12"


def test_no_unknown_version_value() -> None:
    value = project_info.get_version()
    assert value not in {"unknown", "0.0.0", ""}
    assert value == (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()


def test_metadata_interface_can_be_imported() -> None:
    assert project_info.__name__ == "lx_os.project_info"
    assert callable(project_info.get_project_info)
    assert callable(project_info.get_version)


def test_package_is_installed() -> None:
    installed_version = importlib.metadata.version("lx-os")
    assert project_info.is_valid_version(installed_version)
