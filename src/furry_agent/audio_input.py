"""An attached audio file becomes text (docs/audio-input-design.md §4). Runs only when a message has audio.

    1. every model of this host's router is unloaded (confirmed)
    2. listen():      a one-shot child process (audio_worker.py) decodes the file and tags the sounds (CED-base, CPU);
                      it has ended, so its memory is free, before anything else is loaded
    3. transcribe():  only when somebody may be speaking: Qwen3-ASR on the router hears those stretches only, and is
                      unloaded again (confirmed)
    4. describe():    the transcript and the background sounds as the note the inference model reads

So at any time at most one model is loaded. The caller holds the job lock and cleans up (``unload``) when it fails or
is stopped. The recording itself never goes to the inference model, and never to a model on another host.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import io
import json
import logging
import re
import subprocess
import sys
import time
import wave
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path

import httpx

from furry_agent.audio_labels import japanese
from furry_agent.llm_client import LlamaRouter, LLMError
from furry_agent.model_catalog import AudioModels, tagger_paths

log = logging.getLogger("furry_agent.audio")

WORKER = Path(__file__).with_name("audio_worker.py")
WORKER_TIMEOUT_S = 600.0  # 5 minutes of audio take about 2 seconds
PAD_S = 5.0  # heard before and after a stretch with speech; in a longer one a single short sentence is missed
MAX_REGION_S = 300.0  # longer stretches are cut where it is quiet
HIGH, MIDDLE = 0.50, 0.25  # 高 / 中 / 低 (from the worker's 0.10)
MAX_SOUNDS = 6
VOICE = {"Speech", "Male speech, man speaking", "Female speech, woman speaking", "Narration, monologue", "Conversation",
         "Child speech, kid speaking", "Speech synthesizer", "Singing"}
# Reported while somebody speaks in a clean recording too, up to 0.84 (measured on 40 clips): never believed there. The
# other classes were at most 0.21 in those clips, so there a sound needs MIDDLE.
DOUBTFUL = {"Clicking", "Tick", "Typing", "Computer keyboard", "Typewriter", "Writing", "White noise", "Pink noise",
            "Static", "Noise", "Sound effect", "Field recording", "Inside, small room", "Inside, large room or hall",
            "Silence"}
LANGUAGES = {"japanese": "日本語", "english": "英語", "chinese": "中国語", "cantonese": "広東語", "korean": "韓国語",
             "french": "フランス語", "german": "ドイツ語", "spanish": "スペイン語", "italian": "イタリア語",
             "portuguese": "ポルトガル語", "russian": "ロシア語", "thai": "タイ語", "vietnamese": "ベトナム語",
             "indonesian": "インドネシア語", "arabic": "アラビア語", "hindi": "ヒンディー語"}
_LANGUAGE = re.compile(r"language\s+([A-Za-z]+)")
_ASR_PREFIX = re.compile(r"^\s*language\s+[A-Za-z]+\s*(<asr_text>)?\s*")


class AudioError(RuntimeError):
    """The audio cannot be handled; the message is shown to the user."""


# --- the child process: decoding and the sound tagger ------------------------------------------------------------------

_live: set[subprocess.Popen] = set()


def live_workers() -> list[int]:
    return [p.pid for p in _live if p.poll() is None]


def _start(argv: list[str]) -> subprocess.Popen:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               creationflags=flags)
    _live.add(process)
    return process


def _stop(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.kill()
    with contextlib.suppress(Exception):
        process.wait(timeout=10)
    _live.discard(process)


async def listen(source: Path, wav: Path, audio: AudioModels) -> dict:
    """{"seconds", "windows"} of the recording; ``wav`` is its 16 kHz mono copy. The child is gone on return."""
    model, labels = tagger_paths(audio)
    argv = [sys.executable, "-I", str(WORKER), "--input", str(source), "--wav", str(wav), "--model", str(model),
            "--labels", str(labels), "--window", f"{audio.window_seconds:g}", "--max-seconds", f"{audio.max_seconds:g}"]
    started = time.monotonic()
    # Shielded: a run stopped at this very moment must still know the process it has to kill.
    starting = asyncio.ensure_future(asyncio.to_thread(_start, argv))
    try:
        process = await asyncio.shield(starting)
    except asyncio.CancelledError:
        await asyncio.to_thread(_stop, await starting)
        raise
    try:
        out, err = await asyncio.to_thread(process.communicate, None, WORKER_TIMEOUT_S)
    except subprocess.TimeoutExpired as exc:
        raise AudioError("音の聞き分けが終わりませんでした") from exc
    finally:
        await asyncio.shield(asyncio.to_thread(_stop, process))
    try:
        result = json.loads(out.decode("ascii").strip().splitlines()[-1])
    except (IndexError, ValueError) as exc:
        log.error("audio worker failed code=%s: %s", process.returncode, err.decode("utf-8", "replace")[-600:])
        raise AudioError("音声を読み取れませんでした（ファイルが壊れている可能性があります）") from exc
    if result.get("error"):
        raise AudioError(result.get("message") or "音声を読み取れませんでした")
    log.info("audio listened: %.0fs of audio, %d windows, max speech %.2f, %.1fs", result["seconds"],
             len(result["windows"]), max((w["speech"] for w in result["windows"]), default=0.0),
             time.monotonic() - started)
    return result


# --- which stretches the recogniser hears ------------------------------------------------------------------------------


def speech_regions(heard: dict, threshold: float) -> list[tuple[float, float]]:
    """The stretches where somebody may speak: windows at or over ``threshold`` with PAD_S around them, joined where
    they overlap and cut at a quiet place when longer than MAX_REGION_S."""
    total, windows = heard["seconds"], heard["windows"]
    joined: list[list[float]] = []
    for window in windows:
        if window["speech"] < threshold:
            continue
        start, end = max(0.0, window["start"] - PAD_S), min(total, window["end"] + PAD_S)
        if joined and start <= joined[-1][1]:
            joined[-1][1] = max(joined[-1][1], end)
        else:
            joined.append([start, end])
    out = []
    for start, end in joined:
        while end - start > MAX_REGION_S:
            places = [w for w in windows if start + MAX_REGION_S / 2 < w["quiet"] <= start + MAX_REGION_S]
            cut = min(places, key=lambda w: w["speech"])["quiet"] if places else start + MAX_REGION_S
            out.append((start, cut))
            start = cut
        out.append((start, end))
    return out


def _slice(path: Path, start: float, end: float) -> bytes:
    with wave.open(str(path), "rb") as source:
        rate = source.getframerate()
        source.setpos(min(int(start * rate), source.getnframes()))
        frames = source.readframes(int((end - start) * rate))
    out = io.BytesIO()
    with wave.open(out, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(rate)
        target.writeframes(frames)
    return out.getvalue()


# --- the recogniser ------------------------------------------------------------------------------------------------------


async def unload(router: LlamaRouter) -> None:
    """Nothing of this host's router is loaded afterwards; otherwise the next model is not loaded either (D9)."""
    try:
        await router.unload_all()
        left = await router.loaded()
    except LLMError as exc:
        raise AudioError(str(exc)) from exc
    except httpx.HTTPError as exc:
        raise AudioError("LLM ルータに接続できません。起動しているか確かめてください") from exc
    if left:
        raise AudioError(f"前のモデルをメモリから外せませんでした: {left}")


def _words(reply) -> tuple[str, str]:
    """(text, language) of the recogniser's answer; ("", "") when it heard no words."""
    text = _ASR_PREFIX.sub("", reply.content or "").strip()
    found = _LANGUAGE.search(f"{reply.reasoning} {reply.content}")
    language = found.group(1).lower() if found else ""
    if not any(ch.isalnum() for ch in text) or language == "none":
        return "", ""
    if ((reply.raw.get("choices") or [{}])[0]).get("finish_reason") == "length":
        text += "…（長すぎるため、ここで打ち切り）"
    return text, language


async def transcribe(wav: Path, regions: list[tuple[float, float]], client, audio: AudioModels,
                     keep: Callable[[], None] = lambda: None) -> list[dict]:
    """[{"start", "end", "text", "language"}] of the stretches that hold words (the others are left out)."""
    out = []
    for start, end in regions:
        keep()
        data = base64.b64encode(await asyncio.to_thread(_slice, wav, start, end)).decode("ascii")
        heard = [{"role": "user", "content": [{"type": "input_audio", "input_audio": {"data": data, "format": "wav"}}]}]
        tokens = min(5000, 200 + int((end - start) * 15))
        text = language = ""
        # With the hints (names it should spell right) a short sentence in noise can come back as "no words": the
        # stretch is heard once more without them before it counts as empty.
        for hints in dict.fromkeys((" ".join(audio.hints), "")):
            messages = [{"role": "system", "content": hints}, *heard] if hints else heard
            try:
                reply = await client.chat(messages, max_tokens=tokens, temperature=0.0)
            except LLMError as exc:
                raise AudioError(f"文字起こしに失敗しました（{exc}）") from exc
            text, language = _words(reply)
            if text:
                out.append({"start": round(start, 1), "end": round(end, 1), "text": text, "language": language})
                break
    log.info("audio transcribed: %d of %d stretches hold words, %d chars", len(out), len(regions),
             sum(len(s["text"]) for s in out))
    return out


# --- the note ------------------------------------------------------------------------------------------------------------


def clock(seconds: float) -> str:
    total = int(seconds)
    hours, rest = divmod(total, 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60}:{rest % 60:02d}"


def length(seconds: float) -> str:
    return f"{max(1, round(seconds))} 秒" if seconds < 90 else f"約 {round(seconds / 60)} 分"


def display_name(name: str) -> str:
    """A file name that cannot break out of the note it is written in."""
    clean = re.sub(r"[\x00-\x1f\x7f【】\[\]`<>]", " ", str(name or ""))
    return " ".join(clean.split())[:80] or "音声"


def _when(spans: list[tuple[float, float]], total: float) -> str:
    joined: list[list[float]] = []
    for start, end in spans:
        if joined and start <= joined[-1][1] + 0.1:
            joined[-1][1] = end
        else:
            joined.append([start, end])
    if sum(end - start for start, end in joined) >= total * 0.8:
        return "全体"
    parts = [f"{clock(s)}〜{clock(e)}" if e - s > 11 else f"{clock(s)} ごろ" for s, e in joined[:3]]
    return "・".join(parts) + ("ほか" if len(joined) > 3 else "")


def background(heard: dict, segments: list[dict]) -> list[dict]:
    """[{"label", "level", "when"}], the surest first. In a window whose words were transcribed the voice itself is not
    a background sound, and the classes the tagger mistakes a voice for are left out."""
    found: dict[str, dict] = {}
    for window in heard["windows"]:
        # The windows next to the words count too: the last syllables there are tagged as clicks.
        worded = any(s["start"] < window["end"] and window["start"] < s["end"] for s in segments)
        # In a silent stretch the other classes are the tagger's guesses about nothing.
        silent = any(label == "Silence" and prob >= HIGH for label, prob in window["tags"])
        for label, prob in window["tags"]:
            if label == "Silence" and segments or silent and label != "Silence":
                continue
            if worded and (label in (VOICE | DOUBTFUL) - {"Singing"}
                           or prob < (HIGH if label == "Singing" else MIDDLE)):
                continue
            entry = found.setdefault(label, {"prob": 0.0, "spans": []})
            entry["prob"] = max(entry["prob"], prob)
            entry["spans"].append((window["start"], window["end"]))
    ranked = sorted(found.items(), key=lambda item: -item[1]["prob"])[:MAX_SOUNDS]
    return [{"label": japanese(label),
             "level": "高" if e["prob"] >= HIGH else "中" if e["prob"] >= MIDDLE else "低",
             "when": _when(e["spans"], heard["seconds"])} for label, e in ranked]


def describe(name: str, heard: dict, segments: list[dict]) -> dict:
    """What the graph keeps of a recording: the parts the UI shows and ``text``, the note the model reads."""
    sounds = background(heard, segments)
    languages = list(dict.fromkeys(LANGUAGES.get(s["language"], s["language"]) for s in segments if s["language"]))
    lines = [f"【音声ファイル: {display_name(name)}、{clock(heard['seconds'])}】"]
    if segments:
        lines.append("文字起こし（自動。誤りを含むことがある"
                     + (f"。言語: {'・'.join(languages)}" if languages else "") + "）:")
        lines += [f"[{clock(s['start'])}] {s['text']}" for s in segments]
    else:
        lines.append("文字起こし: 聞き取れる言葉はなかった")
    if sounds:
        lines.append(("背景音" if segments else "聞こえた音") + "（自動判定。確かさと時間帯）: "
                     + "、".join(f"{s['label']}（{s['level']}、{s['when']}）" for s in sounds))
    elif not segments:
        lines.append("聞こえた音: はっきりした音は判定できなかった（何の音かを推測しない）")
    return {"name": display_name(name), "seconds": heard["seconds"], "languages": languages,
            "segments": [{k: s[k] for k in ("start", "end", "text")} for s in segments], "sounds": sounds,
            "transcript": "\n".join(s["text"] for s in segments), "text": "\n".join(lines)}


# --- results of this process ---------------------------------------------------------------------------------------------

# A regenerated reply starts from the state before the audio was heard: the stored file never changes, so its result
# is reused instead of loading the models again.
_results: OrderedDict[str, dict] = OrderedDict()
KEEP_RESULTS = 32


def remembered(file_name: str, name: str) -> dict | None:
    note = _results.get(file_name)
    return note if note and note["name"] == display_name(name) else None


def remember(file_name: str, note: dict) -> None:
    _results[file_name] = note
    _results.move_to_end(file_name)
    while len(_results) > KEEP_RESULTS:
        _results.popitem(last=False)
