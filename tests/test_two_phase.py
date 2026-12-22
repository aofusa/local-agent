"""Thinking without the charset guard, the output with it (furry_agent.two_phase) through the router's API with a fake
child server."""

import json
from types import SimpleNamespace

import httpx
import pytest

from furry_agent import mlx_router as mr
from furry_agent import two_phase
from furry_agent.llm_client import _message_from_stream
from test_model_harness import _encode_gpt2, _write_fake_gguf

ASK = [{"role": "user", "content": "日本語で答えて"}]
THINK = {"enable_thinking": True}
TOOLS = [{"type": "function", "function": {"name": "write_file", "parameters": {"type": "object"}}}]


def sse(*chunks) -> bytes:
    return "".join(f"data: {json.dumps(c, ensure_ascii=False)}\n\n" for c in chunks).encode() + b"data: [DONE]\n\n"


def delta(finish=None, **d):
    return {"id": "x", "created": 1, "object": "chat.completion.chunk", "choices": [
        {"index": 0, "delta": d, "finish_reason": finish}]}


def usage(prompt, done):
    return {"choices": [], "usage": {"prompt_tokens": prompt, "completion_tokens": done, "total_tokens": prompt + done},
            "timings": {"prompt_n": prompt, "predicted_n": done, "predicted_ms": done * 100.0}}


THOUGHTS = [delta(role="assistant", content=None), delta(reasoning_content="这是"), delta(reasoning_content="猫 "),
            delta("stop"), usage(50, 20)]


@pytest.fixture
def ask(tmp_path, monkeypatch):
    """ask(request, *replies) -> (response, the bodies the child got)."""
    gguf = tmp_path / "q.gguf"
    _write_fake_gguf(gguf, [_encode_gpt2("日本".encode()), _encode_gpt2("这".encode())], [1, 1])

    async def run(body, *replies, **settings):
        section = mr.Section("qwen4", {"engine": "llamacpp-upstream", "model": str(gguf), "reasoning": "off",
                                       "harness-charset-guard": "cp932", "harness-charset-bias": "-20",
                                       "harness-structured-temp": "0.3", "harness-think-effort": "low",
                                       "harness-charset-answer-only": "true",
                                       **{k.replace("_", "-"): v for k, v in settings.items()}})
        router = mr.Router([section], llama_server="", mlx_python="", logs_dir=None)
        child = mr.Child(section, SimpleNamespace(poll=lambda: None, terminate=lambda: None, wait=lambda t=None: 0), 1)
        child.ready, router.child = True, child
        seen, queue = [], list(replies)

        def handler(request):
            seen.append(json.loads(request.content))
            reply = queue.pop(0)
            if isinstance(reply, httpx.Response):
                return reply
            if isinstance(reply, dict):
                return httpx.Response(200, json=reply)
            return httpx.Response(200, content=reply, headers={"content-type": "text/event-stream"})

        real = httpx.AsyncClient
        monkeypatch.setattr(mr, "httpx", SimpleNamespace(
            AsyncClient=lambda **kw: real(transport=httpx.MockTransport(handler)), Timeout=httpx.Timeout,
            Response=httpx.Response, HTTPError=httpx.HTTPError, TransportError=httpx.TransportError))
        async with real(transport=httpx.ASGITransport(mr.make_app(router)), base_url="http://r") as client:
            response = await client.post("/v1/chat/completions", json=body)
        assert router.active_requests == 0 and not queue
        return response, seen

    return run


def parsed(response):
    chunks = [json.loads(x[5:]) for x in response.text.splitlines() if x.startswith("data:") and "[DONE]" not in x]
    return (*_message_from_stream(chunks), chunks)


async def test_stream_thinks_freely_and_answers_guarded(ask):
    r, (first, second) = await ask(
        {"messages": ASK, "max_tokens": 100, "stream": True, "stream_options": {"include_usage": True},
         "chat_template_kwargs": THINK}, sse(*THOUGHTS),
        sse(delta(role="assistant", content=None), delta(content="猫"), delta(content="です"), delta("stop"), usage(71, 5)))
    assert "logit_bias" not in first and first["stop"] == ["</think>"] and first["max_tokens"] == 100
    assert second["logit_bias"] == [[1, -20.0]] and second["max_tokens"] == 80 and "stop" not in second
    # The thoughts go back exactly as they came (a trimmed space would miss the KV cache).
    assert second["messages"] == [*ASK, {"role": "assistant", "reasoning_content": "这是猫 ", "content": ""}]
    assert second["continue_final_message"] == "content" and second["add_generation_prompt"] is False
    message, raw, chunks = parsed(r)
    assert message["reasoning_content"] == "这是猫 " and message["content"] == "猫です"
    assert raw["usage"] == {"prompt_tokens": 50, "completion_tokens": 25, "total_tokens": 75}
    assert raw["timings"]["predicted_per_second"] == 10.0
    assert [c["choices"][0]["finish_reason"] for c in chunks if c["choices"]].count("stop") == 1
    assert r.text.count("[DONE]") == 1 and len({c["id"] for c in chunks}) == 1


async def test_usage_is_only_sent_when_asked(ask):
    r, _ = await ask({"messages": ASK, "stream": True, "chat_template_kwargs": THINK}, sse(*THOUGHTS),
                     sse(delta(content="a"), delta("stop"), usage(1, 1)))
    assert "usage" not in parsed(r)[1]


async def test_plain_reply_is_merged(ask):
    def reply(message, prompt, done, finish="stop"):
        return {"id": "x", "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                "usage": {"prompt_tokens": prompt, "completion_tokens": done, "total_tokens": prompt + done}}
    r, seen = await ask({"messages": ASK, "chat_template_kwargs": THINK},
                        reply({"role": "assistant", "content": "", "reasoning_content": "想"}, 50, 20),
                        reply({"role": "assistant", "content": "猫"}, 71, 3))
    choice = r.json()["choices"][0]
    assert choice["message"] == {"role": "assistant", "content": "猫", "reasoning_content": "想"}
    assert r.json()["usage"]["completion_tokens"] == 23 and r.json()["usage"]["prompt_tokens"] == 50
    assert len(seen) == 2


async def test_tools_stay_in_both_prompts_and_calls_are_guarded(ask):
    call = {"index": 0, "id": "c", "function": {"name": "write_file", "arguments": "{}"}}
    r, (first, second) = await ask(
        {"messages": ASK, "tools": TOOLS, "tool_choice": "required", "stream": True, "chat_template_kwargs": THINK},
        sse(*THOUGHTS), sse(delta(tool_calls=[call]), delta("tool_calls"), usage(71, 5)))
    assert first["tools"] == second["tools"] == TOOLS
    assert "tool_choice" not in first and second["tool_choice"] == "required" and second["logit_bias"]
    message, raw, _ = parsed(r)
    assert message["tool_calls"][0]["function"]["name"] == "write_file"
    assert raw["choices"][0]["finish_reason"] == "tool_calls"


@pytest.mark.parametrize("stream", [True, False])
async def test_a_tool_call_without_any_thought_is_kept(ask, stream):
    """The chat template drops an assistant message with nothing in it, and the model then ends the reply (seen with
    cirka on 2026-12-22): empty thoughts go back as a line break, which the client never sees."""
    call = {"index": 0, "id": "c", "function": {"name": "write_file", "arguments": "{}"}}
    if stream:
        replies = (sse(delta(role="assistant", content=None), delta("stop"), usage(50, 1)),
                   sse(delta(tool_calls=[call]), delta("tool_calls"), usage(52, 5)))
    else:
        replies = ({"choices": [{"message": {"role": "assistant", "content": ""}, "finish_reason": "stop"}]},
                   {"choices": [{"message": {"role": "assistant", "content": "", "tool_calls": [call]},
                                 "finish_reason": "tool_calls"}]})
    r, (_, second) = await ask(
        {"messages": ASK, "tools": TOOLS, "stream": stream, "chat_template_kwargs": THINK}, *replies)
    assert second["messages"][-1] == {"role": "assistant", "reasoning_content": "\n", "content": ""}
    message = parsed(r)[0] if stream else r.json()["choices"][0]["message"]
    assert message["tool_calls"][0]["function"]["name"] == "write_file" and not message.get("reasoning_content")


async def test_json_schema_and_images(ask):
    image = [{"role": "user", "content": [{"type": "text", "text": "何"}, {"type": "image_url", "image_url": {"url": "data:"}}]}]
    _, (first, second) = await ask(
        {"messages": image, "response_format": {"type": "json_object"}, "stream": True, "chat_template_kwargs": THINK},
        sse(*THOUGHTS), sse(delta(content="{}"), delta("stop"), usage(71, 1)))
    assert "response_format" not in first and second["response_format"] == {"type": "json_object"}
    assert first["messages"] == image and second["messages"][:-1] == image


async def test_thinking_sampling_applies_to_the_thoughts_only(ask):
    _, (first, second) = await ask(
        {"messages": ASK, "presence_penalty": 0.5, "stream": True, "chat_template_kwargs": THINK}, sse(*THOUGHTS),
        sse(delta(content="a"), delta("stop"), usage(1, 1)),
        harness_think_temp="1.0", harness_think_top_k="20", harness_think_presence_penalty="0")
    assert (first["temperature"], first["top_k"], first["presence_penalty"]) == (1.0, 20, 0.0)
    assert "temperature" not in second and second["presence_penalty"] == 0.5


@pytest.mark.parametrize("finish, spent", [("length", 100), ("stop", 100)])
async def test_thoughts_that_use_up_the_budget_end_with_length(ask, finish, spent):
    r, seen = await ask({"messages": ASK, "max_tokens": 100, "stream": True, "chat_template_kwargs": THINK},
                        sse(delta(reasoning_content="a"), delta(finish), usage(50, spent)))
    message, raw, _ = parsed(r)
    assert len(seen) == 1 and raw["choices"][0]["finish_reason"] == "length" and message["content"] == ""


async def test_an_explicit_foreign_language_request_lifts_the_output_guard(ask):
    _, (first, second) = await ask(
        {"messages": [{"role": "user", "content": "韓国語に翻訳して"}], "stream": True, "chat_template_kwargs": THINK},
        sse(*THOUGHTS), sse(delta(content="a"), delta("stop"), usage(1, 1)))
    assert "logit_bias" not in first and "logit_bias" not in second


async def test_the_clients_own_bias_is_kept(ask):
    _, (first, second) = await ask(
        {"messages": ASK, "logit_bias": [[7, 1]], "stream": True, "chat_template_kwargs": THINK}, sse(*THOUGHTS),
        sse(delta(content="a"), delta("stop"), usage(1, 1)))
    assert first["logit_bias"] == [[7, 1]] and second["logit_bias"] == [[1, -20.0], [7, 1]]


@pytest.mark.parametrize("second", [httpx.Response(400, json={"error": "no"}), sse({"error": {"message": "oom"}}),
                                    sse(delta(content="途中"))])
async def test_a_failed_output_breaks_the_stream(ask, second):
    with pytest.raises(two_phase.PhaseError):
        await ask({"messages": ASK, "stream": True, "chat_template_kwargs": THINK}, sse(*THOUGHTS), second)


async def test_a_failed_output_is_a_500_without_streaming(ask):
    first = {"choices": [{"message": {"reasoning_content": "a"}, "finish_reason": "stop"}], "usage": {}}
    r, _ = await ask({"messages": ASK, "chat_template_kwargs": THINK}, first, httpx.Response(503, text="busy"))
    assert r.status_code == 500 and "busy" in r.json()["error"]["message"]


@pytest.mark.parametrize("extra, settings", [
    ({"chat_template_kwargs": {"enable_thinking": False}}, {}),                               # fast mode
    ({"chat_template_kwargs": THINK}, {"harness_charset_answer_only": "false"}),              # not asked for
    ({"chat_template_kwargs": THINK, "grammar": "root ::= \"a\""}, {}),
    ({"chat_template_kwargs": THINK, "n": 2}, {}),
    ({"chat_template_kwargs": THINK, "messages": [*ASK, {"role": "assistant", "content": "続"}]}, {}),
])
async def test_other_requests_are_sent_once_and_unchanged(ask, extra, settings):
    reply = sse(delta(content="猫"), delta("stop"))
    r, seen = await ask({"messages": ASK, "stream": True, **extra}, reply, **settings)
    assert len(seen) == 1 and "stop" not in seen[0] and seen[0]["logit_bias"] == [[1, -20.0]]
    # The relay itself is untouched: every line of the child's reply, in order.
    assert [x for x in r.text.splitlines() if x] == [x for x in reply.decode().splitlines() if x]
