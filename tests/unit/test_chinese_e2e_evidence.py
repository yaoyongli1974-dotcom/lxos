"""Tests for honest Chinese IME E2E evidence classification (P1-2)."""

from __future__ import annotations

import chinese_e2e_probe as cjk


def _observations(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "login_prompt": True,
        "shell_ready": True,
        "display_output": ":0",
        "focus_window": "mousepad /tmp/lxos-cjk.txt",
        "ime_environment": "GTK_IM_MODULE=fcitx XMODIFIERS=@im=fcitx",
        "editor_window": "lxos-cjk.txt",
        "pinyin_sent": True,
        "ocr_engine": True,
        "ocr_before": "中文候选",
        "ocr_after": "中文",
        "committed_text": "中文 input",
        "reopened_text": "中文 input",
        "shell_file_created": False,
    }
    base.update(overrides)
    return base


def _status(records: list, name: str) -> str:
    return next(record.status for record in records if record.name == name)


def test_full_real_ime_chain_passes() -> None:
    records = cjk.assess_evidence(_observations())
    assert all(_status(records, name) == cjk.PASS for name in cjk.EVIDENCE_CHECKS)


def test_shell_created_file_never_passes() -> None:
    records = cjk.assess_evidence(_observations(shell_file_created=True))
    assert _status(records, "no_shell_file_forgery") == cjk.FAIL
    assert _status(records, "text_committed") == cjk.NOT_VERIFIED
    assert _status(records, "pinyin_typed") == cjk.NOT_VERIFIED


def test_no_ocr_leaves_candidate_stages_not_verified() -> None:
    records = cjk.assess_evidence(_observations(ocr_engine=False, ocr_before="", ocr_after=""))
    assert _status(records, "candidate_window") == cjk.NOT_VERIFIED
    assert _status(records, "candidate_selected") == cjk.NOT_VERIFIED
    assert _status(records, "ocr_available") == cjk.NOT_VERIFIED


def test_missing_focus_means_pinyin_not_proven() -> None:
    records = cjk.assess_evidence(_observations(focus_window=""))
    assert _status(records, "pinyin_typed") == cjk.NOT_VERIFIED


def test_missing_ime_environment_means_pinyin_not_proven() -> None:
    records = cjk.assess_evidence(_observations(ime_environment=""))
    assert _status(records, "pinyin_typed") == cjk.NOT_VERIFIED


def test_reopened_content_mismatch_is_not_verified() -> None:
    records = cjk.assess_evidence(_observations(reopened_text="different"))
    assert _status(records, "save_reopen_compare") == cjk.NOT_VERIFIED


def test_all_thirteen_evidence_items_are_required() -> None:
    assert len(cjk.EVIDENCE_CHECKS) == 13
    records = cjk.assess_evidence(_observations())
    assert {record.name for record in records} == set(cjk.EVIDENCE_CHECKS)
