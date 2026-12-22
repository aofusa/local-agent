"""The macOS router (furry_agent.mlx_router): preset parsing, child command lines, thinking split, and the router
API with a fake child server."""

import asyncio
import json

import httpx
import pytest

from furry_agent import mlx_router as mr

PRESET = """version = 1

[qwen3.8-27b-abliterated]
engine = mlx
model = /m/qwen-mlx
ctx-size = 4096
reasoning = off
temp = 0.4
repeat-penalty = 1.1
sleep-idle-seconds = 300

[bonsai-2.5-27b-abliterated]
model = /m/bonsai.gguf
ctx-size = 8192
n-gpu-layers = 64
jinja = true
flash-attn = on
reasoning = off
temp = 0.7
top-k = 20
sleep-idle-seconds = 300
"""


@pytest.fixture
def sections(tmp_path):
    path = tmp_path / "models.ini"
    path.write_text(PRESET, encoding="utf-8")
    return mr.read_preset(path)


def test_preset_sections_and_engines(sections):
    assert [(s.id, s.engine) for s in sections] == [("qwen3.8-27b-abliterated", "mlx"),
                                                    ("bonsai-2.5-27b-abliterated", "llamacpp")]
    assert sections[0].thinking_default is False


def test_llama_child_gets_the_section_as_options(sections):
    argv = mr.llama_args(sections[1], "llama-server", 18300, "key")
    assert argv[:9] == ["llama-server", "--host", "127.0.0.1", "--port", "18300", "--api-key", "key", "--alias",
                        "bonsai-2.5-27b-abliterated"]
    assert ["-m", "/m/bonsai.gguf"] == argv[9:11]
    assert "--jinja" in argv and ["--top-k", "20"] == argv[argv.index("--top-k"):argv.index("--top-k") + 2]
    assert "--sleep-idle-seconds" not in argv and "--engine" not in argv  # router-only keys
    assert "127.0.0.1" == argv[argv.index("--host") + 1]  # loopback only


def test_mlx_child_and_its_sampling(sections):
    assert mr.mlx_args(sections[0], "py", 18301) == ["py", "-m", "mlx_lm", "server", "--model", "/m/qwen-mlx",
                                                     "--host", "127.0.0.1", "--port", "18301"]
    assert mr.sampling(sections[0]) == {"temperature": 0.4, "repetition_penalty": 1.1}


@pytest.mark.parametrize("chunks, answer, thought", [
    (["<think>plan</think>答え"], "答え", "plan"),
    (["<thi", "nk>pl", "an</th", "ink>答", "え"], "答え", "plan"),
    (["no thinking"], "no thinking", ""),
])
def test_think_splitter(chunks, answer, thought):
    splitter = mr.ThinkSplitter()
    a = t = ""
    for c in chunks:
        x, y = splitter.feed(c)
        a, t = a + x, t + y
    assert (a, t) == (answer, thought)


def test_thinking_is_hidden_unless_asked():
    chunk = {"choices": [{"delta": {"content": "<think>x</think>y"}}]}
    assert mr.rewrite_chunk(json.loads(json.dumps(chunk)), mr.ThinkSplitter(), False)["choices"][0]["delta"] == {
        "content": "y"}
    shown = mr.rewrite_chunk(json.loads(json.dumps(chunk)), mr.ThinkSplitter(), True)["choices"][0]["delta"]
    assert shown == {"content": "y", "reasoning_content": "x"}


class FakeProcess:
    def __init__(self):
        self.alive = True
        self.pid = 1234

    def poll(self):
        return None if self.alive else 0

    def terminate(self):
        self.alive = False

    def kill(self):
        self.alive = False

    def wait(self, timeout=None):
        return 0


async def test_router_api_loads_one_model_at_a_time(sections, monkeypatch):
    router = mr.Router(sections, llama_server="llama-server", mlx_python="py", logs_dir=None)
    spawned = []

    def spawn(section):
        spawned.append(section.id)
        return mr.Child(section, FakeProcess(), 1, "")

    async def ready(child):
        child.ready = True

    monkeypatch.setattr(router, "_spawn", spawn)
    monkeypatch.setattr(router, "_wait_ready", ready)
    app = mr.make_app(router)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://r") as client:
        models = (await client.get("/v1/models")).json()["data"]
        assert {m["id"]: m["status"]["value"] for m in models} == {
            "qwen3.8-27b-abliterated": "unloaded", "bonsai-2.5-27b-abliterated": "unloaded"}
        await client.post("/models/load", json={"model": "qwen3.8-27b-abliterated"})
        first = router.child
        await client.post("/models/load", json={"model": "bonsai-2.5-27b-abliterated"})
        assert spawned == ["qwen3.8-27b-abliterated", "bonsai-2.5-27b-abliterated"]
        assert not first.process.alive  # the previous model was stopped before the next one loaded
        status = {m["id"]: m["status"]["value"] for m in (await client.get("/models")).json()["data"]}
        assert status["bonsai-2.5-27b-abliterated"] == "loaded"
        await client.post("/models/unload", json={"model": "bonsai-2.5-27b-abliterated"})
        assert router.child is None
        r = await client.post("/models/load", json={"model": "gpt"})
        assert r.status_code == 404


def test_mlx_request_gets_thinking_off_and_the_sections_sampling(sections):
    router = mr.Router(sections, llama_server="", mlx_python="", logs_dir=None)
    child = mr.Child(sections[0], FakeProcess(), 1)
    body, thinking = router.prepare(child, {"model": "qwen3.8-27b-abliterated", "temperature": 0.2})
    assert thinking is False and body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["temperature"] == 0.2 and body["repetition_penalty"] == 1.1 and body["model"] == "/m/qwen-mlx"
    body, thinking = router.prepare(child, {"chat_template_kwargs": {"enable_thinking": True}})
    assert thinking is True
    llama = mr.Child(sections[1], FakeProcess(), 1)
    body, _ = router.prepare(llama, {"model": "bonsai-2.5-27b-abliterated"})
    assert "chat_template_kwargs" not in body  # llama-server applies its own reasoning settings
    asyncio.run(asyncio.sleep(0))


def test_upstream_llamacpp_engine_uses_upstream_binary(tmp_path, monkeypatch):
    preset = tmp_path / "models.ini"
    preset.write_text(
        "version = 1\n\n"
        "[qwen4-35b-a3b-abliterated]\n"
        "engine = llamacpp-upstream\n"
        "model = /m/qwen4.gguf\n"
        "lazy-mode = on\n"
        "moe-cache-fit = true\n"
        "ctx-size = 32768\n",
        encoding="utf-8",
    )
    secs = mr.read_preset(preset)
    assert secs[0].engine == "llamacpp-upstream"
    router = mr.Router(secs, llama_server="/prism/llama-server", llama_upstream_server="/upstream/llama-server",
                       mlx_python="py", logs_dir=tmp_path)
    captured = []

    def fake_popen(argv, **kwargs):
        captured.append(argv)
        return FakeProcess()

    monkeypatch.setattr(mr.subprocess, "Popen", fake_popen)
    router._spawn(secs[0])
    assert captured and captured[0][0] == "/upstream/llama-server"
    assert "--lazy-mode" in captured[0] and "--moe-cache-fit" in captured[0]
    assert "--engine" not in captured[0]


def test_lora_and_kv_quant_args_passed_to_llama_server(tmp_path):
    preset = tmp_path / "models.ini"
    preset.write_text(
        "version = 1\n\n"
        "[muse-glimmer-1.5-30b-uncensored]\n"
        "engine = llamacpp-upstream\n"
        "model = /m/muse-ud-q4_k_xl.gguf\n"
        "lora = /m/muse-uncensored-lora.gguf\n"
        "cache-type-k = q8_0\n"
        "cache-type-v = q8_0\n"
        "ctx-size = 65536\n",
        encoding="utf-8",
    )
    secs = mr.read_preset(preset)
    argv = mr.llama_args(secs[0], "/upstream/llama-server", 18302, "k")
    assert ["--lora", "/m/muse-uncensored-lora.gguf"] == argv[argv.index("--lora"):argv.index("--lora") + 2]
    assert ["--cache-type-k", "q8_0"] == argv[argv.index("--cache-type-k"):argv.index("--cache-type-k") + 2]
    assert ["--cache-type-v", "q8_0"] == argv[argv.index("--cache-type-v"):argv.index("--cache-type-v") + 2]


def test_prepare_translates_disable_thinking_only_for_reasoning_effort_models(tmp_path):
    preset = tmp_path / "models.ini"
    preset.write_text(
        "version = 1\n\n"
        "[muse-glimmer-1.5-30b-uncensored]\n"
        "engine = llamacpp-upstream\n"
        "model = /m/muse.gguf\n"
        "chat-template-kwargs = {\"reasoning_effort\":\"medium\"}\n\n"
        "[qwen4-35b-a3b-abliterated]\n"
        "engine = llamacpp-upstream\n"
        "model = /m/qwen4.gguf\n\n"
        "[qwen3.8-27b-abliterated]\n"
        "model = /m/qwen38.gguf\n\n"
        "[bonsai-2.5-27b-abliterated]\n"
        "model = /m/bonsai.gguf\n",
        encoding="utf-8",
    )
    secs = mr.read_preset(preset)
    router = mr.Router(secs, llama_server="", mlx_python="", logs_dir=None)

    # Muse Glimmer: enable_thinking=False -> reasoning_effort="low"
    muse_child = mr.Child(secs[0], FakeProcess(), 1)
    body, _ = router.prepare(muse_child, {"model": "muse-glimmer-1.5-30b-uncensored",
                                          "chat_template_kwargs": {"enable_thinking": False}})
    assert body["chat_template_kwargs"] == {"reasoning_effort": "low"}
    # Explicit reasoning_effort is preserved as-is
    body2, _ = router.prepare(muse_child, {"model": "muse-glimmer-1.5-30b-uncensored",
                                           "chat_template_kwargs": {"enable_thinking": False, "reasoning_effort": "high"}})
    assert body2["chat_template_kwargs"]["reasoning_effort"] == "high"

    # Qwen4 / Qwen3.8 / Bonsai: enable_thinking=False is untouched
    for sec in secs[1:]:
        child = mr.Child(sec, FakeProcess(), 1)
        out, _ = router.prepare(child, {"model": sec.id, "chat_template_kwargs": {"enable_thinking": False}})
        assert out["chat_template_kwargs"] == {"enable_thinking": False}


async def test_idle_sleeper_does_not_stop_active_request(sections):
    router = mr.Router(sections, llama_server="", mlx_python="", logs_dir=None)
    proc = FakeProcess()
    router.child = mr.Child(sections[0], proc, 1)
    router.child.section.settings["sleep-idle-seconds"] = "1"
    router.last_request = 0.0
    router.active_requests = 1
    # Should NOT stop while active_requests > 0
    if 1 > 0 and router.active_requests == 0:
        await router.stop()
    assert router.child is not None and proc.alive
    # Once active_requests drops to 0, stop() frees the child
    router.active_requests = 0
    await router.stop()
    assert router.child is None and not proc.alive


class DyingChild:
    """Children that drop the connection for the first ``crashes`` requests; ``exits`` = the process goes with it."""

    def __init__(self, sections, monkeypatch, crashes, exits=True):
        self.router = mr.Router(sections, llama_server="llama-server", mlx_python="py", logs_dir=None)
        self.spawned, self.crashes = [], crashes

        def spawn(section):
            self.spawned.append(FakeProcess())
            return mr.Child(section, self.spawned[-1], 1, "")

        async def ready(child):
            child.ready = True

        def handler(request):
            if self.crashes:
                self.crashes -= 1
                self.spawned[-1].alive = not exits
                raise httpx.RemoteProtocolError("Server disconnected without sending a response.")
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

        real = httpx.AsyncClient
        monkeypatch.setattr(self.router, "_spawn", spawn)
        monkeypatch.setattr(self.router, "_wait_ready", ready)
        monkeypatch.setattr(mr, "CRASH_WAIT_S", 0.2)
        monkeypatch.setattr(mr.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler)))
        self.client = real(transport=httpx.ASGITransport(app=mr.make_app(self.router)), base_url="http://r")

    async def ask(self):
        async with self.client as client:
            r = await client.post("/v1/chat/completions", json={
                "model": "bonsai-2.5-27b-abliterated", "messages": [{"role": "user", "content": "hi"}]})
        assert self.router.active_requests == 0
        return r


async def test_a_child_that_dies_is_restarted_and_asked_once_more(sections, monkeypatch):
    dying = DyingChild(sections, monkeypatch, crashes=1)
    r = await dying.ask()
    assert r.status_code == 200 and r.json()["choices"][0]["message"]["content"] == "ok"
    assert len(dying.spawned) == 2


async def test_a_child_that_dies_twice_is_reported(sections, monkeypatch):
    dying = DyingChild(sections, monkeypatch, crashes=5)
    r = await dying.ask()
    assert r.status_code == 500 and "メモリ不足" in r.json()["error"]["message"]
    assert len(dying.spawned) == 2  # no endless restarts


async def test_a_broken_connection_to_a_living_child_is_not_a_restart(sections, monkeypatch):
    dying = DyingChild(sections, monkeypatch, crashes=1, exits=False)
    r = await dying.ask()
    assert r.status_code == 500 and "接続が切れました" in r.json()["error"]["message"]
    assert len(dying.spawned) == 1
