"""Documentation consistency tests."""

from pathlib import Path

from tools import doc_check

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_repository_documentation_is_consistent() -> None:
    results = doc_check.run_doc_checks(REPO_ROOT)
    assert doc_check.overall_status(results) == "PASS"


def test_missing_required_file_is_detected(tmp_path: Path) -> None:
    assert doc_check.check_required_files(tmp_path).status == "FAIL"


def test_json_output_is_valid(tmp_path: Path, capsys) -> None:
    rc = doc_check.main(["--root", str(REPO_ROOT), "--json"])
    output = capsys.readouterr().out
    assert rc == 0
    assert doc_check.overall_status(doc_check.run_doc_checks(REPO_ROOT)) == "PASS"
    assert "Overall" not in output
