"""Tests for package artifact validation."""

import io
import tarfile
import zipfile
from pathlib import Path

from tools import package_check

VALID_METADATA = (
    "Metadata-Version: 2.1\nName: lx-os\nVersion: 0.1.0.dev0\nRequires-Python: >=3.12\n"
)


def _make_wheel(path: Path, metadata: str = VALID_METADATA) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("lx_os-0.1.0.dev0.dist-info/METADATA", metadata)
    return path


def test_valid_wheel_passes(tmp_path: Path) -> None:
    wheel = _make_wheel(tmp_path / "lx_os-0.1.0.dev0-py3-none-any.whl")
    assert package_check.check_wheel(wheel).status == "PASS"


def test_invalid_metadata_fails(tmp_path: Path) -> None:
    wheel = _make_wheel(
        tmp_path / "bad.whl",
        "Metadata-Version: 2.1\nName: unknown\nVersion: not-a-version\n",
    )
    assert package_check.check_wheel(wheel).status == "FAIL"


def _make_sdist(path: Path, root_metadata: str = VALID_METADATA) -> Path:
    """Create an sdist that also carries setuptools' egg-info PKG-INFO copy."""

    entries = {
        "lx_os-0.1.0.dev0/PKG-INFO": root_metadata,
        "lx_os-0.1.0.dev0/src/lx_os.egg-info/PKG-INFO": VALID_METADATA,
    }
    with tarfile.open(path, "w:gz") as archive:
        for name, text in entries.items():
            data = text.encode("utf-8")
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return path


def test_sdist_with_duplicate_pkg_info_passes(tmp_path: Path) -> None:
    sdist = _make_sdist(tmp_path / "lx_os-0.1.0.dev0.tar.gz")
    assert package_check.check_sdist(sdist).status == "PASS"


def test_sdist_with_invalid_metadata_fails(tmp_path: Path) -> None:
    sdist = _make_sdist(
        tmp_path / "bad.tar.gz",
        "Metadata-Version: 2.1\nName: wrong\nVersion: bad\nRequires-Python: >=3.12\n",
    )
    assert package_check.check_sdist(sdist).status == "FAIL"


def test_empty_dist_directory_fails(tmp_path: Path) -> None:
    results = package_check.run_checks(tmp_path)
    assert package_check.overall_status(results) == "FAIL"
