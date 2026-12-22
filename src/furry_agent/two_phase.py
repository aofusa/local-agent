"""Thinking without the charset guard, the output with it (docs/qwen4-free-thinking-design.md).

llama.cpp's ``logit_bias`` covers the whole completion, thoughts included. For a model whose harness has
``charset_answer_only`` the router therefore sends a thinking request to the child twice and returns one reply:

    1. the thoughts: no guard, no output grammar, stopped at ``</think>``
    2. the output (answer, tool calls, JSON): the same conversation plus those thoughts, continued with the guard

The prompt of 2 is what 1 left in the KV cache, so it costs about one token of prompt processing. ``max_tokens`` covers
both, and the usage is that of one request.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import httpx

from furry_agent.model_harness import HarnessProfile

log = logging.getLogger("furry_agent.two_phase")
END = "</think>"
# Sampling the harness may set for the thoughts only: harness key -> request field.
THINK_SAMPLING = {"harness-think-temp": "temperature", "harness-think-top-p": "top_p", "harness-think-top-k": "top_k",
                  "harness-think-min-p": "min_p", "harness-think-presence-penalty": "presence_penalty"}
Send = Callable[[dict], Awaitable[httpx.Response]]


class PhaseError(RuntimeError):
    """The output could not be generated after the thoughts were already sent."""


def applies(settings: dict[str, str], body: dict[str, Any], *, thinking: bool, path: str) -> bool:
    """Whether this (prepared) request is split. What cannot be continued or merged stays one request."""
    if not thinking or path != "/v1/chat/completions" or not HarnessProfile.from_settings(settings).charset_answer_only:
        return False
    if (body.get("chat_template_kwargs") or {}).get("reasoning_effort") == "off":
        return False
    if any(body.get(key) for key in ("grammar", "json_schema", "logprobs", "continue_final_message")):
        return False
    if (body.get("n") or 1) != 1:
        return False
    messages = body.get("messages")
    return bool(isinstance(messages, list) and messages and isinstance(messages[-1], dict)
                and messages[-1].get("role") != "assistant")


def thinking_body(settings: dict[str, str], guarded: dict[str, Any], original: dict[str, Any]) -> dict[str, Any]:
    """The first request. ``original`` is the client's body: its own ``logit_bias`` (not the guard's) is kept."""
    out = {k: v for k, v in guarded.items() if k not in ("logit_bias", "response_format", "tool_choice")}
    if original.get("logit_bias"):
        out["logit_bias"] = original["logit_bias"]
    if out.get("tools") and original.get("tool_choice") == "none":
        out["tool_choice"] = "none"  # changes the prompt; "required" or a named tool would put a grammar on the thoughts
    for key, name in THINK_SAMPLING.items():
        if settings.get(key, "").strip():
            out[name] = int(settings[key]) if name == "top_k" else float(settings[key])
    out["stop"] = [END]
    if out.get("stream"):
        out["stream_options"] = {**(out.get("stream_options") or {}), "include_usage": True}
    return out


def output_body(guarded: dict[str, Any], thoughts: str, spent: int) -> dict[str, Any] | None:
    """The second request, or None when the thoughts used up ``max_tokens``."""
    out = dict(guarded)
    for key in ("max_tokens", "max_completion_tokens", "n_predict"):
        limit = out.get(key)
        if isinstance(limit, int) and limit > 0:
            if limit - spent <= 0:
                return None
            out[key] = limit - spent
    # No thoughts at all (an agent often calls its next tool at once): the chat template drops an assistant message
    # that is empty throughout, and the model would then end the reply without any output.
    out["messages"] = [*guarded["messages"], {"role": "assistant", "reasoning_content": thoughts or "\n", "content": ""}]
    out["continue_final_message"] = "content"
    out["add_generation_prompt"] = False
    if out.get("stream"):
        out["stream_options"] = {**(out.get("stream_options") or {}), "include_usage": True}
    return out


def merge_usage(first: dict, second: dict) -> dict:
    prompt = int(first.get("prompt_tokens") or 0)
    done = int(first.get("completion_tokens") or 0) + int(second.get("completion_tokens") or 0)
    out = {**second, **first, "prompt_tokens": prompt, "completion_tokens": done, "total_tokens": prompt + done}
    return out


def merge_timings(first: dict, second: dict) -> dict:
    out = {**second, **first}
    for key in ("predicted_n", "predicted_ms"):
        out[key] = (first.get(key) or 0) + (second.get(key) or 0)
    if out["predicted_ms"]:
        out["predicted_per_second"] = out["predicted_n"] * 1000 / out["predicted_ms"]
        out["predicted_per_token_ms"] = out["predicted_ms"] / max(out["predicted_n"], 1)
    return out


def _log(first: dict, second: dict) -> None:
    t = second.get("timings") or {}
    log.info("free thinking: thoughts=%s output=%s tokens, output prompt recomputed=%s cached=%s",
             (first.get("usage") or {}).get("completion_tokens"), (second.get("usage") or {}).get("completion_tokens"),
             t.get("prompt_n"), t.get("cache_n"))


async def _refused(response: httpx.Response) -> PhaseError:
    detail = (await response.aread()).decode("utf-8", "replace")[:300]
    return PhaseError(f"思考の後の出力を生成できませんでした（HTTP {response.status_code}: {detail}）")


async def merged_reply(first: dict, guarded: dict[str, Any], send: Send) -> dict:
    """The non-streamed reply: ``first`` is the parsed reply to the thinking request."""
    choice = (first.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    if message.get("content") or message.get("tool_calls") or choice.get("finish_reason") == "length":
        return first
    thoughts = message.get("reasoning_content") or ""
    body = output_body(guarded, thoughts, int((first.get("usage") or {}).get("completion_tokens") or 0))
    if body is None:
        choice["finish_reason"] = "length"
        return first
    response = await send(body)
    try:
        if response.status_code != 200:
            raise await _refused(response)
        second = json.loads(await response.aread())
    finally:
        await response.aclose()
    _log(first, second)
    out = {**second, "id": first.get("id", second.get("id")),
           "usage": merge_usage(first.get("usage") or {}, second.get("usage") or {})}
    if second.get("timings"):
        out["timings"] = merge_timings(first.get("timings") or {}, second["timings"])
    if thoughts:
        out["choices"][0].setdefault("message", {})["reasoning_content"] = thoughts
    return out


async def merged_lines(response: httpx.Response, guarded: dict[str, Any], original: dict[str, Any],
                       send: Send) -> AsyncIterator[str]:
    """The streamed reply as SSE lines: the thoughts from ``response`` (closed by the caller), then the output.
    Raises PhaseError when the output fails, so the client sees a broken stream and not a finished empty reply."""
    want_usage = bool((original.get("stream_options") or {}).get("include_usage"))
    first: dict[str, Any] = {}
    thoughts, finish, passed_through = [], None, False
    async for line in response.aiter_lines():
        chunk = _parse(line)
        if chunk is None:
            if line and line.strip() != "data: [DONE]":
                yield line + "\n"  # keep-alive comments
            continue
        if chunk.get("error"):
            yield _sse(chunk)
            return
        for key in ("id", "created", "usage", "timings"):
            if chunk.get(key):
                first[key] = chunk[key]
        choice = (chunk.get("choices") or [{}])[0] if chunk.get("choices") else None
        if choice is None:
            continue
        delta = choice.get("delta") or {}
        thoughts.append(delta.get("reasoning_content") or "")
        passed_through = passed_through or bool(delta.get("content") or delta.get("tool_calls"))
        finish = choice.pop("finish_reason", None) or finish
        choice["finish_reason"] = None
        if any(delta.values()):
            yield _sse({k: v for k, v in chunk.items() if k not in ("usage", "timings")})
    if finish is None:
        raise PhaseError("思考の途中で応答が切れました")
    body = None
    if not passed_through and finish != "length":
        body = output_body(guarded, "".join(thoughts), int((first.get("usage") or {}).get("completion_tokens") or 0))
        finish = "length" if body is None else finish
    second: dict[str, Any] = {}
    if body is not None:
        finish = None
        upstream = await send(body)
        try:
            if upstream.status_code != 200:
                raise await _refused(upstream)
            async for line in upstream.aiter_lines():
                chunk = _parse(line)
                if chunk is None:
                    if line and line.strip() != "data: [DONE]":
                        yield line + "\n"
                    continue
                if chunk.get("error"):
                    raise PhaseError(f"思考の後の出力を生成できませんでした（{str(chunk['error'])[:300]}）")
                for key in ("usage", "timings"):
                    if chunk.get(key):
                        second[key] = chunk[key]
                choice = (chunk.get("choices") or [{}])[0] if chunk.get("choices") else None
                if choice is None:
                    continue
                finish = choice.get("finish_reason") or finish
                choice["finish_reason"] = None
                delta = choice.get("delta") or {}
                delta.pop("role", None)
                if any(delta.values()):
                    chunk = {k: v for k, v in chunk.items() if k not in ("usage", "timings")}
                    yield _sse({**chunk, **{k: first[k] for k in ("id", "created") if k in first}})
        finally:
            await upstream.aclose()
        if finish is None:
            raise PhaseError("出力の途中で応答が切れました")
        _log(first, second)
    last = {**{k: first[k] for k in ("id", "created") if k in first}, "object": "chat.completion.chunk",
            "model": original.get("model") or guarded.get("model") or ""}
    done = {**last, "choices": [{"index": 0, "delta": {}, "finish_reason": finish}]}
    timings = merge_timings(first.get("timings") or {}, second.get("timings") or {})
    if timings.get("predicted_n"):
        done["timings"] = timings
    yield _sse(done)
    if want_usage:
        yield _sse({**last, "choices": [], "usage": merge_usage(first.get("usage") or {}, second.get("usage") or {})})
    yield "data: [DONE]\n\n"


def _parse(line: str) -> dict | None:
    if not line.startswith("data:") or line[5:].strip() in ("", "[DONE]"):
        return None
    try:
        return json.loads(line[5:])
    except json.JSONDecodeError:
        return None


def _sse(chunk: dict) -> str:
    return "data: " + json.dumps(chunk, ensure_ascii=False) + "\n\n"
