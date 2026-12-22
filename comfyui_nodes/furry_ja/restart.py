"""``/furry_ja/restart``: end an idle ComfyUI so scripts/start-comfyui.ps1 starts it again.

ROCm on Windows keeps about 2 GB of GPU memory for the life of a process that has generated once: ``/free`` and
``empty_cache`` do not return it. On a shared-memory iGPU the video tab's LLM then pages. Only a new process has the
memory back, so the video tab asks for one before it queues (docs/image-to-video-design.md).

    GET   {"supervised": bool, "pid": int}
    POST  202 and the process ends with the code the start script waits for; 409 when nothing would start it again or
          when a prompt is running or queued
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger("furry_ja")
CODE_ENV = "FURRY_JA_RESTART_CODE"  # set by the start script that restarts ComfyUI on this exit code
ROUTE = "/furry_ja/restart"


def restart_code() -> int | None:
    value = os.environ.get(CODE_ENV, "")
    return int(value) if value.isdigit() and int(value) else None


def refusal(queue) -> str | None:
    """Why the process must not end now, or None."""
    if restart_code() is None:
        return "ComfyUI was not started by a script that restarts it"
    if queue.get_tasks_remaining():
        return "a prompt is running or queued"
    return None


def register(server, web, exit_process=os._exit) -> None:
    async def state(_request):
        return web.json_response({"supervised": restart_code() is not None, "pid": os.getpid()})

    async def restart(request):
        reason = refusal(server.prompt_queue)
        if reason:
            return web.json_response({"error": reason}, status=409)
        log.info("[furry_ja] restarting ComfyUI to return its GPU memory")
        # After the reply is out. os._exit: a clean shutdown would wait for the prompt worker thread.
        request.app.loop.call_later(0.5, exit_process, restart_code())
        return web.json_response({"pid": os.getpid()}, status=202)

    server.routes.get(ROUTE)(state)
    server.routes.post(ROUTE)(restart)
