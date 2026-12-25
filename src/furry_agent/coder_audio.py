"""An audio file becomes text for the cirka CUI (docs/audio-input-design.md §6): ``POST /coder/audio?name=audio.m4a``.

The request body is the file. The answer is a stream of server-sent events:

    event: status    {"state": "waiting", "holder": "image", "waited_s": 5}   as in /coder/turn
    event: progress  {"stage": "listening"}  |  {"stage": "transcribing", "seconds": 42}
    event: result    {"name", "seconds", "languages", "segments", "sounds", "text"}   ``text`` is what a model reads
    event: error     {"message": "...", "code": "audio" | "busy"}
    : keepalive                                                               while a model works

It takes the same steps as the chat tab (furry_agent.audio_input), one model at a time, under the job lock (tab
"coder"). No inference model is asked here: cirka shows the text and sends it with a later /coder/turn. Unlike the chat
tab's uploads the recording is removed when the work ends, and nothing of it is logged or remembered: cirka's files do
not stay on the host. For the same reason the file's name comes in the X-Audio-Name header (percent-encoded UTF-8) and
not in the URL, which an access log would keep.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from urllib.parse import unquote

from starlette.requests import Request
from starlette.responses import JSONResponse, StreamingResponse

from furry_agent import audio_input, coder_gate
from furry_agent.chat_common import _cleanup, _held
from furry_agent.config import ChatSettings
from furry_agent.llm_client import LlamaRouter
from furry_agent.media_api import audio_dir, receive_audio
from furry_agent.model_catalog import AudioModels, CatalogError, audio_unavailable, load_catalog

log = logging.getLogger("furry_agent.coder")

WORK_FOLDER = "cirka"  # under outputs/audio/; empty while no request is running
POLL_S = 1.0  # how soon a stopped cirka is noticed
KEEPALIVE_S = 5.0

_requests = 0  # running ones: without any, whatever is in the work folder was left by a process that died
_tasks: set[asyncio.Task] = set()  # asyncio itself keeps only a weak reference


def _refused(message: str, code: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": message, "code": code}, status_code=status)


def _drop_leftovers(folder: Path) -> None:
    for path in folder.glob("*"):
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("old audio file not removed: %s", exc)


def _drop(*paths: Path) -> None:
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("audio file not removed: %s", exc)


async def audio_text_endpoint(request: Request):
    global _requests
    state = request.app.state
    settings: ChatSettings = coder_gate._settings(request)
    try:
        catalog = getattr(state, "host_catalog", None) or await asyncio.to_thread(load_catalog)
    except CatalogError as exc:
        return _refused(str(exc), "catalog", 500)
    model = catalog.audio.asr.id if catalog.audio else ""
    router = getattr(state, "host_router", None) or LlamaRouter(settings.llm_url, model, settings.idle_timeout_s)
    try:
        offered = await router.model_ids()
    except Exception:  # the router is down: the files decide, and the work itself says so
        offered = None
    reason = await asyncio.to_thread(audio_unavailable, catalog, offered)
    if reason:
        return _refused(reason, "unavailable")
    folder = Path(getattr(state, "audio_dir", None) or audio_dir()) / WORK_FOLDER
    if not _requests:
        await asyncio.to_thread(_drop_leftovers, folder)
    _requests += 1
    handed_over = False
    try:
        source = await receive_audio(request, folder)
        if isinstance(source, JSONResponse):
            return source
        name = audio_input.display_name(unquote(request.headers.get("x-audio-name", "")))
        events: asyncio.Queue[tuple[str, dict]] = asyncio.Queue()
        # A task of its own, not the body of the response: it removes the file also when the response never starts.
        task = asyncio.create_task(_hear(source, name, catalog.audio, settings, router,
                                         getattr(state, "comfy_config", None), getattr(state, "audio_listener", None),
                                         lambda event, data: events.put_nowait((event, data))))
        _tasks.add(task)
        task.add_done_callback(_finished)
        handed_over = True
    finally:
        if not handed_over:
            _requests -= 1
    return StreamingResponse(_stream(request, task, events), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _finished(task: asyncio.Task) -> None:
    global _requests
    _requests -= 1
    _tasks.discard(task)
    if not task.cancelled() and task.exception():
        log.error("coder audio failed", exc_info=task.exception())


async def _stream(request: Request, task: asyncio.Task, events: asyncio.Queue) -> AsyncIterator[bytes]:
    """The events of ``task``; cirka going away (Ctrl-C) stops it, also while nothing is being sent."""
    sent = time.monotonic()
    ended = False
    try:
        while True:
            try:
                event, data = await asyncio.wait_for(events.get(), POLL_S)
            except TimeoutError:
                if not events.empty():  # it came at the same moment
                    continue
                if task.done():
                    break
                if await request.is_disconnected():
                    log.info("coder audio stopped by the client")
                    break
                if time.monotonic() - sent >= KEEPALIVE_S:
                    sent = time.monotonic()
                    yield b": keepalive\n\n"
                continue
            sent = time.monotonic()
            yield coder_gate.sse(event, data)
            if event in ("result", "error"):
                ended = True
                return
        if task.done() and not ended:
            yield coder_gate.sse("error", {"message": "音声の処理が途中で止まりました", "code": "audio"})
    finally:
        if not ended:
            task.cancel()


async def _hear(source: Path, name: str, audio: AudioModels, settings: ChatSettings, router: LlamaRouter,
                comfy_config: dict | None, listener: Callable | None, emit: Callable[[str, dict], None]) -> None:
    """listen -> transcribe -> describe. The recording and its copy are gone, and nothing is loaded, before the last
    event is sent."""
    wav = source.with_suffix(".16k.wav")
    token = None
    done: tuple[str, dict] = ("error", {"message": "音声の処理が途中で止まりました", "code": "audio"})
    started = time.monotonic()
    try:
        async for item in coder_gate._acquire(settings, comfy_config):
            if isinstance(item, str):
                token = item
            else:
                emit("status", item)
        async with _held(token):
            emit("progress", {"stage": "listening"})
            await audio_input.unload(router)
            heard = await (listener or audio_input.listen)(source, wav, audio)
            regions = audio_input.speech_regions(heard, audio.speech_threshold)
            segments = []
            if regions:
                emit("progress", {"stage": "transcribing", "seconds": round(sum(e - s for s, e in regions))})
                segments = await audio_input.transcribe(wav, regions, router, audio)
                await audio_input.unload(router)  # confirmed: the next /coder/turn loads another model
        note = audio_input.describe(name, heard, segments)
        done = ("result", {k: note[k] for k in ("name", "seconds", "languages", "segments", "sounds", "text")})
        # Sizes only, as for a turn: what was said is never logged on the host.
        log.info("coder audio seconds=%.0f stretches=%d chars=%d sounds=%d took=%.1fs", heard["seconds"], len(regions),
                 len(note["transcript"]), len(note["sounds"]), time.monotonic() - started)
    except coder_gate.GateError as exc:
        done = ("error", {"message": str(exc), "code": exc.code})
    except (audio_input.AudioError, OSError) as exc:
        log.info("coder audio failed: %s", exc)
        done = ("error", {"message": str(exc), "code": "audio"})
    finally:
        # Stopped or not: first the files, then the recogniser out of memory, then the lock.
        await asyncio.shield(asyncio.ensure_future(_end(token, router, source, wav)))
        emit(*done)


async def _end(token: str | None, router: LlamaRouter, *files: Path) -> None:
    await asyncio.to_thread(_drop, *files)
    if token:
        await _cleanup(token, router, unload=True)
