"""Tests for Phase 3 lightweight semantic reranker integration."""

from __future__ import annotations

import pytest

from furry_agent import reranker


@pytest.mark.asyncio
async def test_rerank_hits_orders_by_semantic_score_and_applies_domain_diversity():
    hits = [
        {"intent_id": 0, "url": "https://a.example/1", "title": "Low", "snippet": "unrelated"},
        {"intent_id": 0, "url": "https://b.example/1", "title": "High 1", "snippet": "semantic match"},
        {"intent_id": 0, "url": "https://b.example/2", "title": "High 2 dup domain", "snippet": "semantic match"},
        {"intent_id": 0, "url": "https://c.example/1", "title": "High 3", "snippet": "another domain"},
    ]

    async def fake_rerank(query: str, docs: list[str]) -> list[float]:
        return [0.1, 0.95, 0.90, 0.85]

    ranked = await reranker.rerank_hits(hits, "テスト", fake_rerank)
    assert ranked[0]["url"] == "https://b.example/1"
    # c.example (0.85) beats b.example/2 (0.90 - 0.25 = 0.65) thanks to domain diversity
    assert ranked[1]["url"] == "https://c.example/1"
    assert ranked[2]["url"] == "https://b.example/2"


@pytest.mark.asyncio
async def test_rerank_focus_text_picks_paraphrased_chunk_in_original_order():
    chunks = [
        "Lead paragraph: Introduction to retrieval systems.",
        "Noise A: Recipes for baking bread and sourdough starters in home kitchens.",
        "Target chunk: Cross-encoder scoring aligns paraphrased queries with English technical passages.",
        "Noise B: Travel itinerary for mountain hiking trips in autumn.",
    ]
    text = "\n".join(chunks)

    async def fake_rerank(query: str, docs: list[str]) -> list[float]:
        return [0.2 if "Lead" in d else (0.98 if "Cross-encoder" in d else 0.05) for d in docs]

    out = await reranker.rerank_focus_text(text, "あいまい検索の言い換え対応", limit=180, rerank_fn=fake_rerank)
    assert "Cross-encoder scoring" in out
    assert "Lead paragraph:" in out
    assert out.index("Lead paragraph:") < out.index("Cross-encoder scoring")
    assert "Recipes for baking" not in out
