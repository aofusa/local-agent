"""Minimal async client for the ComfyUI HTTP API (design doc §5).

POST /upload/image -> POST /prompt -> WebSocket /ws -> GET /history/{id} -> GET /view.
ComfyUI listens on 127.0.0.1 only; this runs on the same machine as LangGraph.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import httpx
import websockets

log = logging.getLogger("furry_agent.comfy")
_OBJECT_INFO_CACHE: dict[str, tuple[float, dict]] = {}


class ComfyError(RuntimeError):
    """ComfyUI rejected the prompt or the run failed."""


@dataclass
class WaitResult:
    done: bool
    outputs: dict[str, dict] = field(default_factory=dict)
    events: list[str] = field(default_factory=list)


def _queue_busy(queue: dict) -> bool:
    return bool(queue.get("queue_running")) or bool(queue.get("queue_pending"))


def _history_error(entry: dict) -> str | None:
    status = entry.get("status") or {}
    if status.get("status_str") != "error":
        return None
    for kind, data in status.get("messages") or []:
        if kind == "execution_error":
            return f"{data.get('node_type')} ({data.get('node_id')}): {data.get('exception_message', '').strip()}"
    return "ComfyUI reported an execution error"


def summarize_prompt_error(body: dict) -> str:
    """One line per failing node from a /prompt rejection; the full JSON stays in the log."""
    lines = []
    error = body.get("error") or {}
    if isinstance(error, dict) and error.get("message"):
        lines.append(str(error["message"]))
    for node_id, info in (body.get("node_errors") or {}).items():
        reasons = "; ".join(
            f"{e.get('message', '')} {e.get('details', '')}".strip() for e in info.get("errors") or []
        )
        lines.append(f"{node_id} ({info.get('class_type', '?')}): {reasons}"[:300])
    return " / ".join(lines)


class ComfyClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8188", timeout_s: float = 1200.0):
        self.base_url = base_url.rstrip("/")
        self.ws_url = self.base_url.replace("http://", "ws://").replace("https://", "wss://") + "/ws"
        self.timeout_s = timeout_s

    def _http(self, timeout: float = 60.0) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=self.base_url, timeout=timeout, trust_env=False)

    async def system_stats(self) -> dict:
        async with self._http(10) as http:
            r = await http.get("/system_stats")
            r.raise_for_status()
            return r.json()

    async def held_gpu_gb(self) -> float:
        """GPU memory (GiB) in use on ComfyUI's device. After ``free`` this is what the runtime itself keeps."""
        devices = (await self.system_stats()).get("devices") or [{}]
        if devices[0].get("type") in (None, "cpu", "mps"):
            return 0.0
        return max(0, devices[0].get("vram_total", 0) - devices[0].get("vram_free", 0)) / 1024 ** 3

    async def restart(self, timeout_s: float = 180.0, poll_s: float = 1.0) -> bool:
        """Have an idle ComfyUI replaced by a new process (comfyui_nodes/furry_ja/restart.py). False when this
        ComfyUI cannot be restarted; raises when it went away and did not come back."""
        async with self._http(10) as http:
            r = await http.post("/furry_ja/restart")
            if r.status_code != 202:
                log.warning("ComfyUI refuses to restart (%s): %s", r.status_code, r.text[:200])
                return False
            old = r.json().get("pid")
            deadline = time.monotonic() + timeout_s
            while time.monotonic() < deadline:
                await asyncio.sleep(poll_s)
                try:
                    r = await http.get("/furry_ja/restart")
                    if r.status_code == 200 and r.json().get("pid") != old:
                        return True
                except httpx.HTTPError:  # not listening yet
                    continue
        raise ComfyError(f"ComfyUI が {timeout_s:.0f} 秒以内に起動し直しませんでした。scripts の start-comfyui で起動してください")

    async def object_info(self, max_age_s: float = 300.0) -> dict:
        """Full /object_info, cached per base URL (it is large and rarely changes)."""
        cached = _OBJECT_INFO_CACHE.get(self.base_url)
        if cached and time.monotonic() - cached[0] < max_age_s:
            return cached[1]
        async with self._http(60) as http:
            r = await http.get("/object_info")
            r.raise_for_status()
            info = r.json()
        _OBJECT_INFO_CACHE[self.base_url] = (time.monotonic(), info)
        return info

    async def node_types(self) -> set[str]:
        return set(await self.object_info())

    async def loras(self) -> list[str]:
        info = await self.object_info()
        return list(info.get("LoraLoader", {}).get("input", {}).get("required", {}).get("lora_name", [[]])[0])

    async def input_exists(self, name: str) -> bool:
        """True when ComfyUI already has ``subfolder/name`` in its input folder."""
        subfolder, _, filename = name.rpartition("/")
        async with self._http(30) as http:
            r = await http.get("/view", params={"filename": filename, "subfolder": subfolder, "type": "input"})
        return r.status_code == 200

    async def interrupt(self, prompt_id: str) -> None:
        """Stop ``prompt_id`` if it is running and drop it from the pending queue (FR-12)."""
        async with self._http(10) as http:
            await http.post("/queue", json={"delete": [prompt_id]})
            await http.post("/interrupt", json={"prompt_id": prompt_id})

    async def checkpoints(self, node_class: str = "FurryJaCheckpointLoaderAfterEject", field: str = "ckpt_name") -> list[str]:
        """Choices of a model-file input (fresh, so newly placed files are seen)."""
        async with self._http(30) as http:
            r = await http.get(f"/object_info/{node_class}")
            r.raise_for_status()
            return list(r.json()[node_class]["input"]["required"][field][0])

    async def queue_busy(self) -> bool:
        async with self._http(10) as http:
            r = await http.get("/queue")
            r.raise_for_status()
            return _queue_busy(r.json())

    async def wait_queue_idle(self, timeout_s: float | None = None, poll_s: float = 2.0) -> None:
        """Wait until the queue is empty. The job in front is waited for while ComfyUI answers (that job has its
        own idle timeout); ``timeout_s``, when given, bounds the wait. A ComfyUI that stops answering raises."""
        deadline = time.monotonic() + timeout_s if timeout_s else None
        while await self.queue_busy():
            if deadline is not None and time.monotonic() > deadline:
                raise ComfyError("ComfyUI のキューが空きませんでした（前の生成が終わっていません）")
            await asyncio.sleep(poll_s)

    async def free(self) -> None:
        """Unload ComfyUI models and drop its cache so the next LLM load has the memory."""
        async with self._http(10) as http:
            r = await http.post("/free", json={"unload_models": True, "free_memory": True})
            r.raise_for_status()

    async def upload_image(self, data: bytes, filename: str, mime: str, subfolder: str = "furry_ja") -> str:
        files = {"image": (filename, data, mime)}
        form = {"type": "input", "subfolder": subfolder, "overwrite": "true"}
        async with self._http(60) as http:
            r = await http.post("/upload/image", files=files, data=form)
            r.raise_for_status()
            body = r.json()
        name = body["name"]
        return f"{body['subfolder']}/{name}" if body.get("subfolder") else name

    async def submit(self, prompt: dict, client_id: str) -> str:
        async with self._http(60) as http:
            r = await http.post("/prompt", json={"prompt": prompt, "client_id": client_id})
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if r.status_code != 200 or body.get("node_errors"):
            log.error("/prompt rejected (%s): %s", r.status_code, r.text[:20000])
            raise ComfyError(f"キュー投入を ComfyUI が拒否しました（{r.status_code}）: {summarize_prompt_error(body) or r.text[:300]}")
        return body["prompt_id"]

    async def history(self, prompt_id: str) -> dict | None:
        async with self._http(30) as http:
            r = await http.get(f"/history/{prompt_id}")
            r.raise_for_status()
            return r.json().get(prompt_id)

    async def view(self, filename: str, subfolder: str = "", folder_type: str = "output") -> bytes:
        params = {"filename": filename, "subfolder": subfolder, "type": folder_type}
        async with self._http(60) as http:
            r = await http.get("/view", params=params)
            r.raise_for_status()
            return r.content

    async def wait(
        self,
        prompt_id: str,
        client_id: str,
        until_node: str | None = None,
        deadline: float | None = None,
        on_event: Callable[[str, dict], None] | None = None,
        idle_s: float | None = None,
    ) -> WaitResult:
        """Wait on /ws until ``until_node`` has executed or the prompt finished.

        ``idle_s`` (default: the client's timeout) is an idle timeout: every event of this prompt (executing,
        progress of each sampler step, executed ...) restarts it, so a long run that keeps reporting is waited for.
        ``deadline`` (monotonic), when given, is a hard limit as well. Raises ComfyError on execution errors and on
        either limit. History is polled as a fallback so events missed between connections are not lost.
        """
        idle_s = idle_s or self.timeout_s
        last_event = time.monotonic()
        result = WaitResult(done=False)

        async def check_history() -> bool:
            entry = await self.history(prompt_id)
            if not entry:
                return False
            error = _history_error(entry)
            if error:
                raise ComfyError(error)
            result.outputs.update(entry.get("outputs") or {})
            result.done = bool((entry.get("status") or {}).get("completed", True))
            return True

        async with websockets.connect(
            f"{self.ws_url}?clientId={client_id}", max_size=None, proxy=None, open_timeout=10
        ) as ws:
            if await check_history():
                return result
            while True:
                now = time.monotonic()
                if deadline is not None and now >= deadline:
                    raise ComfyError("ComfyUI の完了待ちがタイムアウトしました")
                if now - last_event >= idle_s:
                    raise ComfyError(f"ComfyUI の完了待ちがタイムアウトしました（{idle_s:.0f} 秒間進捗がありません）")
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
                except TimeoutError:
                    if await check_history():
                        return result
                    continue
                if isinstance(raw, bytes):
                    continue  # preview frames
                msg = json.loads(raw)
                kind, data = msg.get("type"), msg.get("data") or {}
                if data.get("prompt_id") not in (None, prompt_id):
                    continue
                if kind not in ("status", "progress_state") or data.get("prompt_id") == prompt_id:
                    last_event = time.monotonic()  # this prompt reported progress
                if kind not in ("status", "progress_state"):
                    if on_event:
                        on_event(kind, data)
                if kind == "executed":
                    node = data.get("node")
                    result.outputs[node] = data.get("output") or {}
                    result.events.append(f"executed:{node}")
                    if until_node and node == until_node:
                        return result
                elif kind == "executing":
                    node = data.get("node")
                    if node is None and data.get("prompt_id") == prompt_id:
                        await check_history()
                        result.done = True
                        return result
                    result.events.append(f"executing:{node}")
                elif kind == "execution_success":
                    await check_history()
                    result.done = True
                    return result
                elif kind == "execution_error":
                    raise ComfyError(
                        f"{data.get('node_type')} ({data.get('node_id')}): {str(data.get('exception_message', '')).strip()}"
                    )
                elif kind == "execution_interrupted":
                    raise ComfyError("ComfyUI の実行が中断されました")
