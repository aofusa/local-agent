"""Lightweight local semantic reranker via llama-server ``--reranking`` (/v1/rerank).

Uses an existing upstream llama-server binary with a small cross-encoder GGUF (default: bge-reranker-v2-m3 Q8_0,
~605 MB). The server binds only to 127.0.0.1 with a random per-process API key, runs short-lived during the
search stage, and is killed immediately afterward. When the GGUF or binary is absent or fails, callers fall back
to lexical scoring without aborting the search.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
import subprocess
import time
from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx

from furry_agent import search_agent as sa
from furry_agent.bonsai_worker import free_port


def _stop_proc(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    else:
        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3.0)

log = logging.getLogger("furry_agent.reranker")

RerankFn = Callable[[str, list[str]], Awaitable[list[float]]]


class RerankerError(RuntimeError):
    pass


class RerankerServer:
    """Short-lived llama-server process running ``--reranking`` on 127.0.0.1."""

    def __init__(self, exe: str, model_path: Path, port: int, *, ngl: int = 0, ctx: int = 2048,
                 logs_dir: Path | None = None):
        self.exe = exe
        self.model_path = Path(model_path)
        self.port = port
        self.ngl = ngl
        self.ctx = ctx
        self.logs_dir = logs_dir
        self.api_key = secrets.token_hex(16)
        self.proc: subprocess.Popen | None = None
        self._log_file = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    async def start(self, timeout_s: float = 30.0) -> None:
        if not self.exe or not Path(self.exe).is_file():
            raise RerankerError(f"llama-server がありません: {self.exe}")
        if not self.model_path.is_file():
            raise RerankerError(f"リランカーモデルがありません: {self.model_path}")
        cmd = [
            self.exe,
            "-m", str(self.model_path),
            "--host", "127.0.0.1",
            "--port", str(self.port),
            "--api-key", self.api_key,
            "--reranking",
            "--pooling", "rank",
            "-c", str(self.ctx),
            "-ub", "512",
            "-b", "512",
            "-ngl", str(self.ngl),
        ]
        if self.logs_dir:
            self.logs_dir.mkdir(parents=True, exist_ok=True)
            self._log_file = open(self.logs_dir / "reranker.log", "ab")
        out = self._log_file if self._log_file else subprocess.DEVNULL
        self.proc = await asyncio.to_thread(
            subprocess.Popen, cmd, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL
        )
        deadline = time.monotonic() + timeout_s
        headers = {"Authorization": f"Bearer {self.api_key}"}
        async with httpx.AsyncClient(timeout=2.0, trust_env=False) as http:
            while time.monotonic() < deadline:
                if self.proc.poll() is not None:
                    raise RerankerError(f"reranker サーバが終了しました (rc={self.proc.returncode})")
                try:
                    resp = await http.get(f"{self.base_url}/health", headers=headers)
                    if resp.status_code == 200:
                        return
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.25)
        await self.stop()
        raise RerankerError(f"reranker サーバが {timeout_s:.0f}s 以内に起動しませんでした")

    async def score(self, query: str, documents: list[str], *, timeout_s: float = 30.0) -> list[float]:
        """Return relevance scores aligned 1:1 with ``documents``."""
        if not documents:
            return []
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        payload = {"model": self.model_path.stem, "query": query[:512], "documents": [d[:1200] for d in documents]}
        async with httpx.AsyncClient(timeout=timeout_s, trust_env=False) as http:
            resp = await http.post(f"{self.base_url}/v1/rerank", headers=headers, json=payload)
            if resp.status_code >= 400:
                raise RerankerError(f"rerank HTTP {resp.status_code}: {resp.text[:200]}")
            data = resp.json()
        scores = [0.0] * len(documents)
        for item in data.get("results") or []:
            idx = item.get("index")
            val = item.get("relevance_score")
            if isinstance(idx, int) and 0 <= idx < len(scores) and isinstance(val, (int, float)):
                scores[idx] = float(val)
        return scores

    async def stop(self) -> None:
        proc = self.proc
        self.proc = None
        if proc is not None:
            await asyncio.to_thread(_stop_proc, proc)
        if self._log_file is not None:
            try:
                self._log_file.close()
            except OSError:
                pass
            self._log_file = None

    async def __aenter__(self) -> "RerankerServer":
        await self.start()
        return self

    async def __aexit__(self, *exc) -> None:
        await self.stop()


def make_chunks(text: str, chunk_chars: int = 360) -> list[str]:
    """Split page text into coherent ~360-char paragraph chunks for semantic reranking."""
    lines = [line.strip() for line in re.split(r"\n|(?<=[。．!?！？])\s*", text or "") if line.strip()]
    chunks: list[str] = []
    buf: list[str] = []
    used = 0
    for line in lines:
        piece = line[:chunk_chars]
        if buf and used + len(piece) + 1 > chunk_chars:
            chunks.append("\n".join(buf))
            buf, used = [piece], len(piece)
        else:
            buf.append(piece)
            used += len(piece) + (1 if len(buf) > 1 else 0)
    if buf:
        chunks.append("\n".join(buf))
    return chunks


async def rerank_hits(hits: list[dict], query: str, rerank_fn: RerankFn, *,
                      extra_terms: list[str] | None = None) -> list[dict]:
    """Rank search hits by semantic reranker score + mild domain-diversity penalty."""
    if len(hits) <= 1:
        return list(hits)
    docs = [f"{h.get('title', '')}\n{h.get('snippet', '')[:300]}".strip() for h in hits]
    scores = await rerank_fn(query, docs)
    if len(scores) != len(hits):
        return sa.rank_hits_lexical(hits, query, extra_terms=extra_terms)
    seen_domains: dict[str, int] = {}
    ranked: list[tuple[float, int, dict]] = []
    for idx, (hit, score) in enumerate(zip(hits, scores)):
        dom = sa.domain(hit.get("url", ""))
        penalty = seen_domains.get(dom, 0) * 0.25
        seen_domains[dom] = seen_domains.get(dom, 0) + 1
        ranked.append((float(score) - penalty, idx, hit))
    return [h for _, _, h in sorted(ranked, key=lambda item: (-item[0], item[1]))]


async def rerank_focus_text(text: str, query: str, limit: int, rerank_fn: RerankFn, *,
                            extra_terms: list[str] | None = None, lead_chunks: int = 1) -> str:
    """Select the semantically most relevant chunks of a page, preserving original page order."""
    chunks = make_chunks(text, chunk_chars=min(360, max(120, limit // 2)))
    if sum(len(c) for c in chunks) <= limit:
        return "\n".join(chunks)
    if len(chunks) <= 1:
        chunks = [line.strip() for line in re.split(r"\n|(?<=[。．!?！？])\s*", text or "") if line.strip()]
    if len(chunks) <= 1:
        return sa.focus_text(text, query, limit, extra_terms=extra_terms)
    scores = await rerank_fn(query, chunks)
    if len(scores) != len(chunks):
        return sa.focus_text(text, query, limit, extra_terms=extra_terms)
    selected: dict[int, str] = {}
    used = 0

    def _add(idx: int) -> bool:
        nonlocal used
        if idx in selected or idx < 0 or idx >= len(chunks):
            return False
        piece = chunks[idx]
        if used + len(piece) + (1 if selected else 0) > limit:
            return False
        selected[idx] = piece
        used += len(piece) + (1 if len(selected) > 1 else 0)
        return True

    # Pick highest-scoring chunks first, then keep the lead chunk for context if room remains.
    for score, idx in sorted(((s, i) for i, s in enumerate(scores)), key=lambda item: (-item[0], item[1])):
        _add(idx)
    for idx in range(min(lead_chunks, len(chunks))):
        _add(idx)
    return "\n".join(selected[i] for i in sorted(selected))


def reranker_available(exe: str, model_path: Path | None) -> bool:
    return bool(exe and Path(exe).is_file() and model_path and Path(model_path).is_file())


async def start_reranker(exe: str, model_path: Path, base_port: int, *, ngl: int = 0,
                         logs_dir: Path | None = None) -> RerankerServer:
    port = await asyncio.to_thread(free_port, base_port)
    server = RerankerServer(exe, model_path, port, ngl=ngl, logs_dir=logs_dir)
    await server.start()
    return server
