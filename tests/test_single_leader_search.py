"""End-to-end tests for Phase 2 single_leader mode, mode priority, and onion_mode."""

from __future__ import annotations

import json
import re
from dataclasses import replace

import pytest
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.memory import InMemorySaver

from furry_agent import chat_graph
from furry_agent.config import ChatSettings
from furry_agent.html_text import SearchHit
from furry_agent.llm_client import ChatReply
from furry_agent.search_client import Page, SearchResult


class SingleLeaderFakeLLM:
    def __init__(self, *, zero_first_round: bool = False):
        self.unloaded = 0
        self.calls: list[str] = []
        self.zero_first_round = zero_first_round
        self.critiques = 0

    async def reachable(self) -> bool:
        return True

    async def loaded(self) -> list[str]:
        return ["qwen4-35b-a3b-abliterated"]

    async def unload_all(self) -> list[str]:
        self.unloaded += 1
        return ["qwen4-35b-a3b-abliterated"]

    async def chat(self, messages, **kw):
        system = messages[0]["content"] if messages else ""
        user = messages[-1]["content"] if messages else ""
        self.calls.append(system[:40])
        if "planner of a small web research team in deep mode" in system:
            return ChatReply(json.dumps({
                "goal": "ローカル検索の改善手法を比較する",
                "subquestions": [{"id": "q1", "question": "主要手法は何か"}],
                "intents": [{"tool": "web", "q": "local search reranker", "why": "調査", "subquestion_id": "q1"}],
                "keywords": ["reranker", "BM25", "リランカー"],
            }))
        if "planner of a small web research team" in system:
            return ChatReply(json.dumps({
                "intents": [{"tool": "web", "q": "local search reranker", "why": "調査"}],
                "keywords": ["reranker"],
            }))
        if "reader in a web research team" in system:
            urls = re.findall(r"URL: (\S+)", user)
            url = urls[0] if urls else "https://example.com/a"
            return ChatReply(json.dumps({"cards": [{
                "url": url,
                "claims": [{"claim": "BGEリランカーが有効である", "quote": "BGE reranker improves search recall"}],
                "date": "2026-05-01",
                "conflicts": [],
            }]}))
        if "critic of a web research team" in system:
            self.critiques += 1
            if self.zero_first_round and self.critiques == 1:
                return ChatReply(json.dumps({
                    "subquestions": [{"id": "q1", "status": "open", "evidence_card_ids": [], "note": "0件のため言い換え"}],
                    "contradictions": [],
                    "next_intents": [{"tool": "web", "q": "semantic search bge", "why": "言い換え", "subquestion_id": "q1"}],
                    "stop": False,
                    "stop_reason": "need_more",
                }))
            card_ids = re.findall(r"^- (\d+\.\d+) \[", user, re.MULTILINE)
            return ChatReply(json.dumps({
                "subquestions": [{"id": "q1", "status": "answered", "evidence_card_ids": card_ids[:1], "note": "確認"}],
                "contradictions": [],
                "next_intents": [],
                "stop": True,
                "stop_reason": "sufficient",
            }))
        if "調査チームの統合役" in system:
            return ChatReply("単一推論モデルで統合した回答です [1]")
        return ChatReply("ok")


class FakeSearchClient:
    def __init__(self, *, fail_first: bool = False):
        self.queries: list[tuple[str, str]] = []
        self.fetched: list[str] = []
        self.fail_first = fail_first
        self.calls = 0

    def allow(self, url: str) -> None:
        pass

    async def search(self, query: str, tool: str = "web", fetch_pages: int = 0) -> SearchResult:
        self.calls += 1
        self.queries.append((tool, query))
        if self.fail_first and self.calls == 1:
            return SearchResult(query, "ddg_lite", hits=[], error="ddg_lite: 0 件")
        if tool == "onion":
            url = "http://2gzyxa5ihm7nsggfxnu52rck2vv4rvmdlkiu3zzui5du4xyclen53wid.onion/doc"
            return SearchResult(query, "haystak", hits=[SearchHit("Onion Doc", url, "Onion snippet")])
        url = "https://example.com/reranker"
        return SearchResult(query, "ddg_lite", hits=[SearchHit("Reranker Guide", url, "BGE reranker improves search recall")])

    async def fetch(self, url: str) -> Page:
        self.fetched.append(url)
        return Page(url, "Reranker Guide", "Overview line.\nBGE reranker improves search recall significantly.\n")


@pytest.mark.asyncio
async def test_single_leader_is_default_and_never_spawns_small_servers(tmp_path):
    llm = SingleLeaderFakeLLM()
    search_client = FakeSearchClient()
    spawned: list = []

    def fail_if_spawned(selection, port):
        spawned.append(selection.model.id)
        raise AssertionError("single_leader must not spawn small llama-server")

    # Note: llama_server is intentionally empty to prove single_leader does not require small search models.
    settings = replace(
        ChatSettings(),
        llama_server="",
        claim_verify=False,
        logs_dir=tmp_path / "logs",
        job_lock_timeout_s=0.5,
    )
    graph = chat_graph.builder.compile(checkpointer=InMemorySaver())
    config = {
        "configurable": {
            "thread_id": "t-single-1",
            "mode": "think",
            "chat_settings": settings,
            "llm": llm,
            "server_factory": fail_if_spawned,
            "search_factory": lambda tag: search_client,
            "ensure_tor": lambda s: _ok(),
        }
    }
    state = await graph.ainvoke({"messages": [HumanMessage(content="/search ローカル検索のリランカーを比較して")]}, config)
    assert state["search"]["mode"] == "single_leader"
    assert spawned == []
    # Unloaded only once at the very end (never mid-search).
    assert llm.unloaded == 1
    assert "単一推論モデルで統合した回答です" in state["messages"][-1].content
    assert search_client.fetched == ["https://example.com/reranker"]


@pytest.mark.asyncio
async def test_single_leader_zero_hit_retries_once_and_onion_on_adds_onion_intent(tmp_path):
    llm = SingleLeaderFakeLLM(zero_first_round=True)
    search_client = FakeSearchClient(fail_first=True)
    settings = replace(
        ChatSettings(),
        search_engine_mode="multi_small",  # .env default is multi_small, overridden by UI configurable below
        llama_server="",
        claim_verify=False,
        logs_dir=tmp_path / "logs",
        job_lock_timeout_s=0.5,
    )
    graph = chat_graph.builder.compile(checkpointer=InMemorySaver())
    config = {
        "configurable": {
            "thread_id": "t-single-2",
            "mode": "think",
            "search_engine_mode": "single_leader",
            "onion_mode": "on",
            "chat_settings": settings,
            "llm": llm,
            "search_factory": lambda tag: search_client,
            "ensure_tor": lambda s: _ok(),
        }
    }
    state = await graph.ainvoke({"messages": [HumanMessage(content="/search リランカーを調べて")]}, config)
    assert state["search"]["mode"] == "single_leader"
    assert state["search"]["onion_mode"] == "on"
    tools_used = [t for t, _ in search_client.queries]
    assert "onion" in tools_used
    assert "単一推論モデルで統合した回答です" in state["messages"][-1].content


async def _ok():
    return "running"
