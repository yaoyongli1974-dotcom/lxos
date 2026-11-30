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


def test_reopened_content_mismatch_is_a_real_failure() -> None:
    records = cjk.assess_evidence(_observations(reopened_text="different", reopen_failed=True))
    assert _status(records, "save_reopen_compare") == cjk.FAIL


def test_explicit_stage_failures_are_never_downgraded() -> None:
    cases = (
        ("editor_launched", "editor_failed"),
        ("candidate_window", "candidate_window_failed"),
        ("candidate_selected", "candidate_selection_failed"),
        ("text_committed", "commit_failed"),
        ("save_reopen_compare", "reopen_failed"),
        ("live_login", "login_failed"),
    )
    for name, flag in cases:
        records = cjk.assess_evidence(_observations(**{flag: True}))
        assert _status(records, name) == cjk.FAIL


def test_ime_environment_blocked_is_classified() -> None:
    records = cjk.assess_evidence(_observations(ime_environment="", ime_blocked=True))
    assert _status(records, "ime_environment") == cjk.BLOCKED


def test_timeout_is_classified() -> None:
    records = cjk.assess_evidence(_observations(timeouts=["candidate_window"]))
    assert _status(records, "candidate_window") == cjk.TIMEOUT


def test_identity_mismatch_invalidates_every_stage() -> None:
    records = cjk.assess_evidence(_observations(evidence_identity_mismatch=True))
    assert all(
        record.status == cjk.INVALID_EVIDENCE
        for record in records
        if record.name in cjk.EVIDENCE_CHECKS
    )


def test_probe_timeout_is_not_a_generic_not_verified() -> None:
    records = cjk.assess_evidence(
        _observations(login_prompt=False, probe_error="live boot timeout")
    )
    assert _status(records, "probe_execution") == cjk.TIMEOUT


def test_all_thirteen_evidence_items_are_required() -> None:
    assert len(cjk.EVIDENCE_CHECKS) == 13
    records = cjk.assess_evidence(_observations())
    assert {record.name for record in records} == set(cjk.EVIDENCE_CHECKS)
