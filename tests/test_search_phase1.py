"""Tests for Phase 1B search improvements: query expansion, focus_text window, dynamic pivot, history."""

from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage

from furry_agent import chat_common, search_agent as sa


def test_focus_text_keeps_lead_lines_and_neighbor_window_with_extra_terms():
    lines = [
        "Overview: This document introduces local inference engines.",
        "It covers quantization and memory layout.",
        "Section 1: Unrelated cooking recipe for pasta.",
        "Section 2: Another unrelated paragraph about gardening.",
        "Section 3: Context before the key sentence explaining latency.",
        "Section 4: The semantic reranker improves recall for paraphrased queries.",
        "Section 5: Context after the key sentence showing 25% gain.",
        "Section 6: Trailing footer notes.",
    ]
    text = "\n".join(lines)
    # Query is in Japanese, extra_terms carries English synonym "reranker"
    out = sa.focus_text(text, "あいまい検索の精度改善", limit=360, extra_terms=["reranker"], window=1, lead_lines=1)
    assert "Overview:" in out
    assert "semantic reranker" in out
    assert "Context before" in out or "Context after" in out


def test_apply_reflect_allows_dynamic_pivot_with_new_subquestions():
    search = {
        "goal": "ローカル検索の改善方法を知る",
        "subquestions": [{"id": "q1", "question": "現状の課題は何か", "status": "open", "evidence_card_ids": [], "note": ""}],
        "intents": [{"id": 0, "tool": "web", "q": "local search issues", "why": "調査", "subquestion_id": "q1"}],
    }
    cards = [{"id": "0.1", "url": "https://example.com/1", "claims": [{"claim": "課題あり", "quote": "issue", "quote_ok": True}]}]
    reflect = sa.Reflect(
        subquestions=[sa.SubStatus(id="q1", status="answered", evidence_card_ids=["0.1"], note="判明")],
        new_subquestions=[sa.SubQuestion(id="q2", question="BGE-Reranker-v2-m3 の特徴は何か")],
        next_intents=[sa.DeepIntent(tool="web", q="bge-reranker-v2-m3 Japanese", why="新概念の調査", subquestion_id="q2")],
        stop=False,
        stop_reason="need_more",
    )
    updated = sa.apply_reflect(search, reflect, cards, next_id=1, width=3)
    assert len(updated["subquestions"]) == 2
    assert updated["subquestions"][1]["id"] == "q2"
    assert updated["open"] == ["q2"]
    assert len(updated["next_intents"]) == 1
    assert updated["next_intents"][0]["subquestion_id"] == "q2"


def test_next_round_allows_one_zero_hit_retry():
    base = {
        "round": 1,
        "max_rounds": 4,
        "round_hits": 0,
        "open": ["q1"],
        "next_intents": [{"id": 1, "tool": "web", "q": "broader query", "why": "言い換え", "subquestion_id": "q1"}],
        "zero_hit_retry_allowed": True,
        "zero_hit_retried": False,
    }
    go, reason = sa.next_round(base)
    assert go is True and reason == "need_more"

    go2, reason2 = sa.next_round({**base, "zero_hit_retried": True})
    assert go2 is False and reason2 == "no_hits"


def test_search_history_context_excludes_current_message():
    state = {
        "messages": [
            HumanMessage(content="ローカルLLMの高速化手法を教えて"),
            AIMessage(content="量子化やKVキャッシュ最適化があります。"),
            HumanMessage(content="それの比較を調べて"),
        ],
        "progress_id": "",
        "audio_notes": {},
    }
    ctx = chat_common.search_history_context(state)
    assert "ローカルLLMの高速化手法" in ctx
    assert "量子化やKVキャッシュ" in ctx
    assert "それの比較を調べて" not in ctx
