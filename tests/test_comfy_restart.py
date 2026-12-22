"""Replacing a ComfyUI whose GPU runtime keeps memory: the route in comfyui_nodes/furry_ja/restart.py, the client side
(ComfyClient.restart / held_gpu_gb), and the loop in scripts/start-comfyui.ps1."""

import re
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from furry_agent.comfy_client import ComfyClient, ComfyError

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "comfyui_nodes"))
from furry_ja import restart  # noqa: E402


class Routes:
    def __init__(self):
        self.handlers = {}

    def get(self, path):
        return lambda f: self.handlers.setdefault(("GET", path), f)

    def post(self, path):
        return lambda f: self.handlers.setdefault(("POST", path), f)


async def _post(monkeypatch, *, code="75", tasks=0):
    if code is None:
        monkeypatch.delenv(restart.CODE_ENV, raising=False)
    else:
        monkeypatch.setenv(restart.CODE_ENV, code)
    exits, web = [], SimpleNamespace(json_response=lambda data, status=200: (status, data))
    server = SimpleNamespace(routes=Routes(), prompt_queue=SimpleNamespace(get_tasks_remaining=lambda: tasks))
    restart.register(server, web, exits.append)
    loop = SimpleNamespace(call_later=lambda _delay, f, *args: f(*args))
    status, _ = await server.routes.handlers["POST", restart.ROUTE](SimpleNamespace(app=SimpleNamespace(loop=loop)))
    return status, exits


async def test_route_ends_an_idle_supervised_process_only(monkeypatch):
    assert await _post(monkeypatch) == (202, [75])
    assert await _post(monkeypatch, tasks=1) == (409, [])
    assert await _post(monkeypatch, code=None) == (409, [])  # nothing would start it again
    assert await _post(monkeypatch, code="0") == (409, [])


def _client(monkeypatch, handler):
    client = ComfyClient("http://c", 5)
    monkeypatch.setattr(client, "_http", lambda _t: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://c"))
    return client


async def test_client_waits_for_the_new_process(monkeypatch):
    replies = [{"pid": 1}, None, {"pid": 2}]  # still the old one, down, the new one

    def handler(request):
        if request.method == "POST":
            return httpx.Response(202, json={"pid": 1})
        reply = replies.pop(0)
        if reply is None:
            raise httpx.ConnectError("refused")
        return httpx.Response(200, json=reply)

    assert await _client(monkeypatch, handler).restart(poll_s=0) and not replies


@pytest.mark.parametrize("status", [404, 409, 405])
async def test_client_reports_a_comfyui_that_cannot_restart(monkeypatch, status):
    assert await _client(monkeypatch, lambda r: httpx.Response(status)).restart(poll_s=0) is False


async def test_client_gives_up_when_comfyui_does_not_come_back(monkeypatch):
    client = _client(monkeypatch, lambda r: httpx.Response(202 if r.method == "POST" else 200, json={"pid": 1}))
    with pytest.raises(ComfyError, match="start-comfyui"):
        await client.restart(timeout_s=0.05, poll_s=0.01)


@pytest.mark.parametrize("device, held", [
    ({"type": "cuda", "vram_total": 9 * 2 ** 30, "vram_free": 7 * 2 ** 30}, 2.0),
    ({"type": "mps", "vram_total": 9 * 2 ** 30, "vram_free": 2 * 2 ** 30}, 0.0),  # the whole Mac's memory
])
async def test_held_gpu_memory(monkeypatch, device, held):
    client = _client(monkeypatch, lambda r: httpx.Response(200, json={"devices": [device]}))
    assert await client.held_gpu_gb() == held


def test_start_script_loops_on_the_code_the_node_exits_with():
    text = (ROOT / "scripts" / "start-comfyui.ps1").read_text(encoding="utf-8-sig")
    assert re.search(r"\$env:%s = \"\$restartCode\"" % restart.CODE_ENV, text)
    assert "$LASTEXITCODE -eq $restartCode" in text
