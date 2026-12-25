"""Media files the LangGraph server hands to and takes from a browser on another host (ComfyUI stays on the loopback).

    GET  /media/video/<name>.mp4   the videos the video tab made (docs/image-to-video-design.md §6.4)
    POST /media/audio?name=<file>  an audio file for the chat tab: the request body is the file; returns its URL
    GET  /media/audio/<name>       plays it back (docs/audio-input-design.md §5.2)

Mounted with /coder/turn and /models (langgraph.json ``http.app``). Only names of the form <32 hex>.<extension> under
outputs/video/ and outputs/audio/ are served: the name is never a path, and the host picks it. FileResponse answers
Range requests, so the player can seek. ``?download=1`` asks the browser to save the file (browsers ignore a cross-origin
``download`` attribute).
"""

from __future__ import annotations

import asyncio
import re
import uuid
from datetime import datetime
from pathlib import Path

from starlette.requests import ClientDisconnect, Request
from starlette.responses import FileResponse, JSONResponse

from furry_agent.config import Settings
from furry_agent.model_catalog import CatalogError, load_catalog

VIDEO_NAME = re.compile(r"[0-9a-f]{32}\.mp4")
# The extension only picks the content type of the playback; what the file is, the decoder finds out (audio_worker).
AUDIO_TYPES = {"m4a": "audio/mp4", "mp4": "audio/mp4", "mp3": "audio/mpeg", "wav": "audio/wav", "flac": "audio/flac",
               "ogg": "audio/ogg", "oga": "audio/ogg", "opus": "audio/ogg", "webm": "audio/webm", "aac": "audio/aac",
               "aif": "audio/aiff", "aiff": "audio/aiff", "caf": "audio/x-caf", "3gp": "audio/3gpp",
               "wma": "audio/x-ms-wma", "amr": "audio/amr"}
AUDIO_NAME = re.compile(r"[0-9a-f]{32}\.(?:" + "|".join(AUDIO_TYPES) + ")")
AUDIO_URL = "/media/audio/"
FLUSH_BYTES = 1 << 20


def videos_dir(outputs_dir: Path | None = None) -> Path:
    return (outputs_dir or Settings.from_env().outputs_dir) / "video"


def audio_dir(outputs_dir: Path | None = None) -> Path:
    return (outputs_dir or Settings.from_env().outputs_dir) / "audio"


def audio_file(url: str, folder: Path) -> Path | None:
    """The stored file behind a message's audio URL, or None for anything that is not one of ours."""
    name = str(url or "").split("?", 1)[0].rsplit(AUDIO_URL, 1)[-1]
    return Path(folder) / name if AUDIO_NAME.fullmatch(name) else None


def download_name(path: Path, kind: str = "video") -> str:
    """The file name a browser saves: when it was made, not the random name it is served under."""
    stamp = datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y%m%d-%H%M%S")
    return f"{kind}_{stamp}{path.suffix}"


async def video_endpoint(request: Request):
    name = request.path_params["name"]
    folder = getattr(request.app.state, "videos_dir", None) or videos_dir()
    path = Path(folder) / name
    if not VIDEO_NAME.fullmatch(name) or not path.is_file():
        return JSONResponse({"error": "動画が見つかりません", "code": "not_found"}, status_code=404)
    # Each name is written once, so the browser may keep it.
    headers = {"Cache-Control": "private, max-age=86400"}
    if request.query_params.get("download"):
        return FileResponse(path, media_type="video/mp4", headers=headers, filename=download_name(path))
    return FileResponse(path, media_type="video/mp4", headers=headers)


async def audio_endpoint(request: Request):
    name = request.path_params["name"]
    path = Path(getattr(request.app.state, "audio_dir", None) or audio_dir()) / name
    if not AUDIO_NAME.fullmatch(name) or not path.is_file():
        return JSONResponse({"error": "音声が見つかりません", "code": "not_found"}, status_code=404)
    headers = {"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"}
    media_type = AUDIO_TYPES[path.suffix[1:]]
    if request.query_params.get("download"):
        return FileResponse(path, media_type=media_type, headers=headers, filename=download_name(path, "audio"))
    return FileResponse(path, media_type=media_type, headers=headers)


async def audio_upload_endpoint(request: Request):
    stored = await receive_audio(request, Path(getattr(request.app.state, "audio_dir", None) or audio_dir()))
    if isinstance(stored, JSONResponse):
        return stored
    return JSONResponse({"url": f"{AUDIO_URL}{stored.name}", "mimeType": AUDIO_TYPES[stored.suffix[1:]],
                         "size": stored.stat().st_size})


async def receive_audio(request: Request, folder: Path) -> Path | JSONResponse:
    """Store the body as <folder>/<uuid>.<extension> (the extension of ``?name=``); a JSONResponse says why not. Over
    the limit it is refused, never cut."""
    try:
        catalog = getattr(request.app.state, "host_catalog", None) or await asyncio.to_thread(load_catalog)
    except CatalogError as exc:
        return JSONResponse({"error": str(exc), "code": "catalog"}, status_code=500)
    if catalog.audio is None:
        return JSONResponse({"error": "このホストは音声を受け付けません", "code": "unavailable"}, status_code=400)
    extension = request.query_params.get("name", "").rsplit(".", 1)[-1].lower()
    if extension not in AUDIO_TYPES:
        return JSONResponse({"error": f"対応していない形式です（{' / '.join(AUDIO_TYPES)}）", "code": "bad_type"},
                            status_code=415)
    limit = int(catalog.audio.max_mb * 1024 * 1024)
    too_large = JSONResponse({"error": f"音声ファイルが大きすぎます（{catalog.audio.max_mb:g} MB まで）",
                              "code": "too_large"}, status_code=413)
    if (request.headers.get("content-length") or "0").isdigit() and int(request.headers.get("content-length") or 0) > limit:
        return too_large
    await asyncio.to_thread(folder.mkdir, parents=True, exist_ok=True)
    name = f"{uuid.uuid4().hex}.{extension}"
    part = folder / f"{name}.part"
    size, kept = 0, False
    out = await asyncio.to_thread(open, part, "wb")
    try:
        buffer = bytearray()
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                return too_large
            buffer += chunk
            if len(buffer) >= FLUSH_BYTES:
                await asyncio.to_thread(out.write, bytes(buffer))
                buffer.clear()
        if not size:
            return JSONResponse({"error": "空のファイルです", "code": "empty"}, status_code=400)
        await asyncio.to_thread(out.write, bytes(buffer))
        await asyncio.to_thread(out.close)
        await asyncio.to_thread(part.replace, folder / name)
        kept = True
    except ClientDisconnect:
        return JSONResponse({"error": "送信が途中で切れました", "code": "disconnected"}, status_code=400)
    finally:
        await asyncio.to_thread(out.close)
        if not kept:
            await asyncio.to_thread(part.unlink, missing_ok=True)
    return folder / name
