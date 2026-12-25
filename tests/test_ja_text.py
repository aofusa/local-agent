"""Tests for CP932 / Shift_JIS Japanese text utilities and Phase 1A bug fixes."""

from __future__ import annotations

import pytest

from furry_agent import claim_verify as cv
from furry_agent import ja_text, tor_service
from furry_agent.config import ChatSettings


def test_cp932_japanese_detection():
    assert ja_text.is_japanese_text("量子計算の基礎") is True
    assert ja_text.is_japanese_text("ローカルLLMの比較") is True
    assert ja_text.is_japanese_text("Python async tutorial 2026") is False
    # Simplified Chinese characters outside CP932 are not treated as Japanese.
    assert ja_text.is_cp932_char("汉") is False
    assert ja_text.is_cp932_char("语") is False
    assert ja_text.is_japanese_text("汉语") is False
    # Hangul is outside CP932.
    assert ja_text.is_japanese_text("한국어") is False


def test_cp932_kanji_words_excludes_non_cp932_and_stopwords():
    words = ja_text.cp932_kanji_words("東京大学の研究結果と汉语の比較")
    assert "東京大学" in words
    assert "研究結果" in words
    assert "比較" not in words  # stop word
    assert "汉语" not in words  # outside CP932


def test_claim_verify_names_and_gate_accept_cp932_kanji_anchors():
    assert "東京大学" in cv.names("東京大学が発表した")
    by_id = {
        "e1": {
            "evidence_id": "e1",
            "n": 1,
            "source_type": "web",
            "locator": "https://example.jp/a",
            "title": "発表",
            "quote": "東京大学の研究チームは新たな量子計算手法を発表した。",
            "note": "東京大学が新手法を発表",
            "verified": True,
        }
    }
    claim = {
        "claim_id": "c1",
        "text": "東京大学が量子計算の新手法を公開した[1]",
        "status": "supported",
        "evidence_ids": ["e1"],
        "contradict_ids": [],
        "quote": "",
    }
    status, reason = cv.gate(claim, by_id)
    assert status == "supported", reason


@pytest.mark.asyncio
async def test_ensure_tor_timeout_none_does_not_raise_typeerror(monkeypatch, tmp_path):
    """Regression test for tor_service.py:77 formatting None when timeout_s=None."""
    fake_exe = tmp_path / "tor"
    fake_exe.write_text("fake", encoding="utf-8")

    class FakeProc:
        pid = 12345

        def poll(self):
            return None

    monkeypatch.setattr(tor_service, "tor_listening", lambda *a, **k: False)
    monkeypatch.setattr(tor_service, "_spawn", lambda *a, **k: FakeProc())
    monkeypatch.setattr(tor_service, "_read", lambda *a, **k: "")
    monkeypatch.setattr(tor_service, "BOOTSTRAP_TIMEOUT_S", 0.01)

    settings = ChatSettings(tor_exe=str(fake_exe), tor_autostart=True, logs_dir=tmp_path)
    with pytest.raises(tor_service.TorUnavailable, match="完了しませんでした"):
        await tor_service.ensure_tor(settings, timeout_s=None)
