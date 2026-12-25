"""State and helpers shared by the chat tab's nodes (chat_graph, write_nodes, code_nodes).

Dependencies can be replaced through ``config["configurable"]`` for tests (chat_settings, llm, server_factory,
search_factory, free_memory, ensure_tor, comfy_client, sandbox_runner).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import time
import uuid
from dataclasses import replace
from pathlib import Path
from typing import Annotated, Any

from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import MessagesState

from furry_agent import bonsai_worker, chat_media, claim_verify as cv
from furry_agent.bonsai_worker import Ledger, LlamaServer
from furry_agent.bonsai_select import Selection
from furry_agent.comfy_client import ComfyClient
from furry_agent.config import ChatSettings, env_float, env_int
from furry_agent.job_lock import JobLockBusy, job_lock
from furry_agent.llm_client import LlamaRouter, RemoteLLM
from furry_agent.model_catalog import CatalogError, InferenceModel, ModelChoiceError, load_catalog, requested_id, resolve_inference
from furry_agent.modes import THINK

log = logging.getLogger("furry_agent.chat")

RESET = "__reset__"
RENEW_EVERY_S = env_float("JOB_LOCK_RENEW_S", 60.0, 1.0)
HISTORY_CHARS = env_int("CHAT_HISTORY_CHARS", 12000, 100)  # one earlier turn sent back to the model
# The least room left for thinking before think mode turns it on (the rest of max_tokens is shared with the
# answer; when the thoughts use everything, _ask answers again without thinking).
THINK_RESERVE = env_int("CHAT_THINK_RESERVE", 512, 0)
_ledgers: dict[str, Ledger] = {}
_leaders: dict[str, tuple[LlamaServer, Selection]] = {}


def _append(old: list | None, new: list | None) -> list:
    """Parallel nodes append; [RESET] (from ingest) clears the run's data."""
    if new and new[0] == RESET:
        return [*new[1:]]
    return [*(old or []), *(new or [])]


class ChatState(MessagesState):
    progress_id: str
    error: str | None
    route: dict[str, Any]
    lock_token: str | None
    search: dict[str, Any]
    hits: Annotated[list[dict], _append]
    cards: Annotated[list[dict], _append]
    logs: Annotated[list[dict], _append]
    # fast | think (resolved from configurable.mode; auto picks one), and how it was chosen
    mode: str
    mode_info: dict[str, Any]
    # Thinking tokens of this run (shown apart from the answer, never in it)
    thinking: Annotated[list[dict], _append]
    # The thread's writing artifact: kept across turns so "続き" continues the draft (§4.1)
    artifact: dict[str, Any]
    # The code branch of this run (§5.2)
    code: dict[str, Any]
    # Claim verification (docs/claim-verification-design.md §5.4): the cards every claim is checked against
    # (the search cards, numbered once), the claims and their verdicts, the audit of the
    # final text, and why verification failed ("" when it did not).
    evidence: Annotated[list[dict], _append]
    claims: list[dict]
    claim_audit: list[dict]
    verify_error: str | None
    # The control loop (docs/autonomous-controller-design.md §6): active, steps, trace, decision, answer ...
    control: dict[str, Any]
    # The inference model of this run (kind, id, label, thinking), shown under the reply
    model_info: dict[str, Any]
    # When this message's work began (epoch seconds): set by ingest, and again when a run resumes after the
    # user's approval, so the response time under a reply never counts the time spent waiting for the user.
    started_at: float
    # Attached audio (docs/audio-input-design.md §5.1): the work of this run, its result (shown with the reply), and
    # every recording of the thread as text (message id -> note), so a later question needs no second pass.
    audio_job: dict[str, Any]
    audio_note: dict[str, Any] | None
    audio_notes: dict[str, str]


CONTROL_RECORD = "controller_record"


def controlled(state) -> bool:
    """This run is the control loop: the end of a tool goes back to controller_record instead of END."""
    return bool((state.get("control") or {}).get("active"))


def end_or_record(state) -> str:
    """END for the single-tool paths; controller_record when the control loop called the tool (§5.2)."""
    return CONTROL_RECORD if controlled(state) else "__end__"


class StageError(RuntimeError):
    def __init__(self, stage: str, message: str):
        super().__init__(message)
        self.stage = stage


def _conf(config: RunnableConfig | None) -> dict:
    return (config or {}).get("configurable", {})


def inference_choice(config: RunnableConfig | None) -> InferenceModel | None:
    """The run's inference model: configurable.inference_model, else DEFAULT_INFERENCE_MODEL; None when neither is
    set (the router's LLM_MODEL is used as before). Raises ModelChoiceError for an id the host does not offer."""
    requested = requested_id(_conf(config).get("inference_model"))
    if not requested and not os.environ.get("DEFAULT_INFERENCE_MODEL", "").strip():
        return None
    return resolve_inference(requested, _conf(config).get("host_catalog") or load_catalog(cached=True))


def with_inference(settings: ChatSettings, model: InferenceModel | None) -> ChatSettings:
    """Settings for one run on ``model``: its router section (or its server on another host), context window and
    thinking. A remote entry whose URL or model is not set is refused, never replaced by the local router."""
    if model is None:
        return settings
    if model.endpoint is not None:
        missing = model.endpoint.missing()
        if missing:
            raise ModelChoiceError(f"推論モデル {model.label}（{model.id}）は使えません: {missing}", "model_unavailable")
        url, name, key = model.endpoint.resolved()
        return replace(settings, llm_url=url, llm_model=name, llm_ctx=model.context, llm_thinking=model.thinks,
                       inference_model=model.id, inference_label=model.label,
                       llm_remote_kind=model.endpoint.kind, llm_api_key=key, llm_vision=model.vision,
                       llm_image_side=model.image_side)
    return replace(settings, llm_model=model.id, llm_ctx=model.context, llm_thinking=model.thinks,
                   inference_model=model.id, inference_label=model.label, llm_remote_kind="", llm_api_key="",
                   llm_vision=model.vision, llm_image_side=model.image_side)


def make_llm(settings: ChatSettings, timeout_s: float | None = None) -> LlamaRouter:
    """The client of the run's inference model: this host's router, or the server on another host."""
    timeout = settings.idle_timeout_s if timeout_s is None else timeout_s
    if settings.llm_remote_kind:
        return RemoteLLM(settings.llm_url, settings.llm_model, timeout, kind=settings.llm_remote_kind,
                         api_key=settings.llm_api_key)
    return LlamaRouter(settings.llm_url, settings.llm_model, timeout)


def leader_label(settings: ChatSettings) -> str:
    """The router's model as the search and control traces name it."""
    if settings.llm_remote_kind:  # the catalog label of a remote entry already says where it runs
        return settings.inference_label or settings.llm_model
    return f"{settings.inference_label or 'Qwen3.8 27B abliterated'}（llama.cpp）"


def model_info(settings: ChatSettings) -> dict:
    """additional_kwargs.model_info of a reply: the inference model that wrote it (UI: under the message)."""
    if not settings.inference_model:
        return {}
    info = {"kind": "inference", "id": settings.inference_model, "label": settings.inference_label,
            "thinking": settings.llm_thinking}
    if settings.llm_remote_kind:
        info["remote"] = True
    return info


async def check_router_model(config: RunnableConfig | None, settings: ChatSettings) -> None:
    """The picked model must be a section of the router's preset (scripts/setup-llm writes one per installed GGUF),
    or, for a model on another host, in that server's model list. A server that does not answer is not an error
    here: the first model call reports it."""
    if not settings.inference_model or _conf(config).get("llm") is not None:
        return
    if settings.llm_remote_kind:
        try:
            offered = await make_llm(settings, 5).model_ids()
        except Exception:
            return
        if settings.llm_model not in offered:
            raise ModelChoiceError(f"推論モデル {settings.inference_label}（{settings.inference_model}）: 接続先に"
                                   f"モデル {settings.llm_model} がありません", "model_unavailable")
        return
    try:
        offered = await LlamaRouter(settings.llm_url, "", 5).model_ids()
    except Exception:  # router down or an older router without /models
        return
    if settings.inference_model not in offered:
        raise ModelChoiceError(f"推論モデル {settings.inference_label}（{settings.inference_model}）は LLM ルータのプリセットに"
                               "ありません。scripts/setup-llm でモデルを導入してください", "model_unavailable")


def _settings(config: RunnableConfig | None) -> ChatSettings:
    base = _host_settings(config)
    model = inference_choice(config)
    if model is None and base.llm_model:
        # No model was picked: the router's LLM_MODEL answers, and the catalog knows whether it sees images.
        with contextlib.suppress(CatalogError):
            known = _host_catalog(config).inference.get(base.llm_model)
            if known is not None and not known.remote:
                return replace(base, llm_vision=known.vision, llm_image_side=known.image_side)
    return with_inference(base, model)


def _host_settings(config: RunnableConfig | None) -> ChatSettings:
    """The settings before a model is picked: llm_url is this host's router, also when the model is on another host."""
    return _conf(config).get("chat_settings") or ChatSettings.from_env()


def _host_catalog(config: RunnableConfig | None):
    return _conf(config).get("host_catalog") or load_catalog(cached=True)


def _host_router(config: RunnableConfig | None, model: str = "") -> LlamaRouter:
    """This host's router, whatever model answers: the audio models run there (tests: configurable.host_router)."""
    base = _host_settings(config)
    return _conf(config).get("host_router") or LlamaRouter(base.llm_url, model, base.idle_timeout_s)


def _llm(config: RunnableConfig | None, settings: ChatSettings) -> LlamaRouter:
    return _conf(config).get("llm") or make_llm(settings)


def _comfy(config: RunnableConfig | None, settings: ChatSettings) -> ComfyClient | None:
    conf = _conf(config)
    if "comfy_client" in conf:
        return conf["comfy_client"]
    return ComfyClient(settings.comfyui_url, 30)


_prompts: dict[Path, str] = {}


async def _prompt(settings: ChatSettings, name: str) -> str:
    """Prompt file text, read in a thread once (langgraph dev fails runs that block the event loop)."""
    path = Path(settings.prompts_dir) / name
    if path not in _prompts:
        _prompts[path] = (await asyncio.to_thread(path.read_text, encoding="utf-8")).strip()
    return _prompts[path]


def _text_of(message) -> tuple[str, bool]:
    content = message.content
    if isinstance(content, str):
        return content, False
    texts, media = [], False
    for block in content or []:
        if isinstance(block, dict):
            if block.get("type") == "text":
                texts.append(block.get("text") or "")
            elif block.get("type") in ("image", "image_url", "file", "video", "audio", "input_image"):
                media = True
        elif isinstance(block, str):
            texts.append(block)
    return "\n".join(texts).strip(), media


def with_material(state: ChatState, text: str) -> str:
    """A tool's request together with the recording it is about (nothing is added without one)."""
    material = (state.get("route") or {}).get("material")
    return f"{text}\n\n{material}" if material else text


def _last_human(state: ChatState):
    for message in reversed(state["messages"]):
        if isinstance(message, HumanMessage) or getattr(message, "type", None) == "human":
            return message
    return None


def _history(state: ChatState, turns: int, pictures: dict[str, list[str]] | None = None) -> list[dict]:
    """The human/ai turns of this thread (progress text, trace and thinking data are not sent back). A recording is
    the note it was turned into. ``pictures`` (message id -> data URLs, chat_media.pictures) are sent as images;
    without them an image is only named."""
    out = []
    progress = state.get("progress_id")
    notes = state.get("audio_notes") or {}
    for message in state["messages"]:
        kind = getattr(message, "type", None)
        if kind not in ("human", "ai") or (progress and getattr(message, "id", None) == progress):
            continue  # this run's own progress text is not a turn of the conversation
        text, _ = _text_of(message)
        shown: list[str] = []
        if kind == "human":
            note = notes.get(str(getattr(message, "id", "") or ""))
            if note:
                text = "\n\n".join(t for t in (text, note) if t)
            shown = (pictures or {}).get(str(getattr(message, "id", "") or ""), [])
            hidden = len(chat_media.image_blocks(message.content)) - len(shown)
            if hidden > 0:
                text = "\n".join(t for t in ("［画像］" * hidden, text) if t)
        if shown:
            out.append({"role": "user", "content": [*({"type": "image_url", "image_url": {"url": url}} for url in shown),
                                                    {"type": "text", "text": text[:HISTORY_CHARS]}]})
        elif text:
            out.append({"role": "user" if kind == "human" else "assistant", "content": text[:HISTORY_CHARS]})
    return out[-turns * 2:]


def search_history_context(state: ChatState, max_turns: int = 4, max_chars: int = 1200) -> str:
    """Compact summary of prior turns (excluding the current user message) for search routing/planning/critique."""
    turns = _history(state, max_turns + 1)
    if len(turns) <= 1:
        return ""
    prior = turns[:-1]
    lines: list[str] = []
    used = 0
    for item in prior[-max_turns * 2:]:
        role = "利用者" if item["role"] == "user" else "アシスタント"
        content = item["content"]
        if isinstance(content, list):
            content = " ".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
        snippet = " ".join(str(content).split())[:260]
        if not snippet:
            continue
        line = f"{role}: {snippet}"
        if used + len(line) + 1 > max_chars:
            break
        lines.append(line)
        used += len(line) + 1
    return "\n".join(lines)


def _is_think(state: ChatState) -> bool:
    return state.get("mode") == THINK


def response_time(state) -> dict | None:
    """additional_kwargs.response_time of a finished reply (UI: under the message): seconds since the work began."""
    started = state.get("started_at")
    if not started:
        return None
    return {"seconds": round(max(0.0, time.time() - float(started)), 1)}


def _kwargs(state: ChatState, trace: dict | None = None, *, thinking: bool = False, task: dict | None = None,
            done: bool = False) -> dict:
    """additional_kwargs of a chat message: the search trace, the run's mode, its thinking and task steps, and
    (``done``: the answer or the error that ends the work) its response time."""
    out: dict[str, Any] = {}
    if done and response_time(state):
        out["response_time"] = response_time(state)
    if trace:
        out["search_trace"] = trace
    if state.get("mode_info"):
        out["chat_mode"] = state["mode_info"]
    if state.get("model_info"):
        out["model_info"] = state["model_info"]
    if task:
        out["task_trace"] = task
    if state.get("audio_note"):
        out["audio_trace"] = chat_media.audio_trace(state["audio_note"])
    claims = claim_trace(state)
    if claims:
        out["claim_trace"] = claims
    if thinking and _is_think(state):
        thoughts = [t for t in state.get("thinking") or [] if t.get("text")]
        if thoughts:
            out["thinking"] = thoughts
    return out


def claim_trace(state) -> dict | None:
    """The progress table of claim verification (UI: claim_trace). None when verification did not run."""
    claims = state.get("claims") or []
    audit = state.get("claim_audit") or []
    error = state.get("verify_error")
    if not claims and not audit and not error:
        return None
    evidence = [c for c in state.get("evidence") or [] if c != RESET and c.get("evidence_id")]
    dropped = [a for a in audit if a.get("status") in cv.DROP]
    return {"claims": cv.table(claims, evidence), "error": error or "",
            "audit": {"checked": len(audit), "dropped": [{"text": a["text"][:120], "status": a["status"],
                                                          "note": a.get("note", "")} for a in dropped]},
            "evidence": [{"n": c["n"], "locator": c["locator"], "source_type": c.get("source_type", "web")}
                         for c in evidence][:30]}



def _progress(state: ChatState, text: str, trace: dict | None = None, *, task: dict | None = None) -> AIMessage:
    return AIMessage(id=state["progress_id"], content=text, additional_kwargs=_kwargs(state, trace, task=task))


def _final(state: ChatState, text: str, trace: dict | None = None, *, task: dict | None = None,
           thoughts: list[dict] | None = None, message_id: str | None = None) -> AIMessage:
    """The answer message: thinking goes to additional_kwargs.thinking (think mode only), never into content."""
    view = {**state, "thinking": [*(state.get("thinking") or []), *(thoughts or [])]}
    return AIMessage(id=message_id or state["progress_id"], content=text,
                     additional_kwargs=_kwargs(view, trace, thinking=True, task=task, done=True))


def _usage(reply) -> str:
    """Tokens of one reply for the log (completion, of which thinking) and the time it took."""
    usage = (getattr(reply, "raw", None) or {}).get("usage") or {}
    thinking = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
    return (f"tokens={usage.get('completion_tokens', '?')} thinking_tokens={thinking if thinking is not None else '?'} "
            f"seconds={getattr(reply, 'seconds', 0.0):.1f}")


def _thought(stage: str, reply) -> list[dict]:
    text = (getattr(reply, "reasoning", "") or "").strip()
    return [{"stage": stage, "text": text[-24000:]}] if text else []


def _fail(state: ChatState, exc: Exception | str, stage: str | None = None, trace: dict | None = None) -> dict:
    stage = getattr(exc, "stage", None) or stage
    log.error("chat failed stage=%s: %s", stage, exc)
    prefix = f"［{stage}］" if stage else ""
    message = AIMessage(id=state.get("progress_id") or f"error-{uuid.uuid4()}",
                        content=f"⚠️ 応答できませんでした{prefix}: {exc}",
                        additional_kwargs=_kwargs(state, trace, done=True))
    return {"messages": [message], "error": str(exc), "lock_token": None}


async def _cleanup(token: str | None, llm: LlamaRouter | None = None, unload: bool = False) -> None:
    """Kill every llama-server (the proxy leader included), optionally unload the LLM router, release the lock."""
    try:
        leader = _leaders.pop(token, None) if token else None
        if leader is not None:
            await leader[0].stop()
        left = await bonsai_worker.kill_all()
        if left:
            log.info("stopped llama-server pids=%s", left)
        if unload and llm is not None:
            try:
                await llm.unload_all()
            except Exception as exc:  # router down: nothing is loaded there anyway
                log.warning("LLM router unload failed: %s", exc)
    finally:
        if bonsai_worker.live_pids():
            log.error("llama-server still alive after cleanup: %s", bonsai_worker.live_pids())
        if token:
            _ledgers.pop(token, None)
            job_lock.release(token)


RESUME_POLL_S = 1.0


async def _image_tab_busy(config: RunnableConfig | None, settings: ChatSettings) -> bool:
    comfy = _comfy(config, settings)
    if comfy is None:
        return False
    try:
        return await comfy.queue_busy()
    except Exception:  # ComfyUI not running: the image tab cannot be busy
        return False


async def _lock(state: ChatState, config: RunnableConfig | None, settings: ChatSettings) -> str:
    """The run's job lock (taken once, by the first node that loads a model)."""
    if job_lock.holds(state.get("lock_token")):
        job_lock.renew(state["lock_token"])
        return state["lock_token"]
    # The other tab's job is waited for while it works: its holder renews the lease, and a holder that died frees
    # the lock when the lease runs out. JOB_LOCK_TIMEOUT_S, when set, bounds the wait instead.
    limit = settings.job_lock_timeout_s
    started = time.monotonic()
    token = await job_lock.acquire("chat", limit, limit)
    # The image tab releases the lock after queueing; ComfyUI may still be generating (LLM + checkpoint). While
    # ComfyUI answers and its queue is busy, the chat run waits (the image run has its own idle timeout).
    waited = False
    while await _image_tab_busy(config, settings):
        if limit is not None and time.monotonic() - started >= limit:
            job_lock.release(token)
            raise JobLockBusy("image")
        if not waited:
            log.info("chat waits for the image tab's ComfyUI run")
            waited = True
        job_lock.renew(token)
        await asyncio.sleep(2.0)
    return token


async def _keep_lock(token: str | None, config: RunnableConfig | None, settings: ChatSettings) -> None:
    """Every later node of the run starts here: renew the lease, or take the lock back when this process does not know
    the token (a run resumed after a LangGraph restart, or a lease that ran out). Otherwise cirka or another tab would
    load its model under the running search. Parallel nodes share the token, so the first one takes it for all.
    JOB_LOCK_TIMEOUT_S does not apply: the run was already admitted."""
    if not token:
        return
    waited = False
    while not job_lock.holds(token):
        # ComfyUI first: the image tab gives the lock back once its prompt is queued.
        if not await _image_tab_busy(config, settings) and job_lock.adopt(token, "chat"):
            log.info("job lock taken back for a resumed run")
            break
        if not waited:
            log.info("resumed run waits for the job lock (%s)", job_lock.holder or "ComfyUI")
            waited = True
        await asyncio.sleep(RESUME_POLL_S)
    job_lock.renew(token)


@contextlib.asynccontextmanager
async def _held(token: str | None):
    """Renew the job lock's lease while a long model call runs (a long call outlives the 15-minute lease)."""
    async def beat():
        while True:
            await asyncio.sleep(RENEW_EVERY_S)
            job_lock.renew(token)

    task = asyncio.get_running_loop().create_task(beat()) if token else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task


IMAGE_TOKENS = 1024  # a cautious estimate of one shrunk image (Gemma about 280, Qwen about 600 at 768 px)


def _parts(content) -> tuple[str, int]:
    """(text, number of images) of a message's content."""
    if not isinstance(content, list):
        return str(content or ""), 0
    return ("\n".join(p.get("text") or "" for p in content if p.get("type") == "text"),
            sum(1 for p in content if p.get("type") == "image_url"))


def prompt_tokens(messages: list[dict]) -> int:
    """A cautious token estimate: ~1 token per Japanese character, ~1 per 3.5 ASCII characters."""
    total = 0
    for message in messages:
        text, images = _parts(message.get("content"))
        total += images * IMAGE_TOKENS
        ascii_ = sum(1 for ch in text if ord(ch) < 128)
        total += (len(text) - ascii_) + ascii_ // 3 + 8
    return total


# Measured generation speed per server (tokens/s), updated from every reply of a long enough call (logged only).
_speeds: dict[str, float] = {}


def _speed_key(client) -> str:
    return getattr(client, "base_url", "") or type(client).__name__


def record_speed(client, reply) -> None:
    usage = (getattr(reply, "raw", None) or {}).get("usage") or {}
    tokens, seconds = usage.get("completion_tokens") or 0, getattr(reply, "seconds", 0.0) or 0.0
    if tokens >= 64 and seconds > 1:
        # The first call includes loading the model, so this errs on the slow side.
        key = _speed_key(client)
        measured = tokens / seconds
        _speeds[key] = measured if key not in _speeds else 0.5 * _speeds[key] + 0.5 * measured


def capped(settings: ChatSettings, client, max_tokens: int) -> int:
    """The max_tokens of a call. Model calls have an idle timeout (AGENT_IDLE_TIMEOUT_S), not a total one, so a
    slow server is not given fewer tokens; only the context window limits a reply (see _ask)."""
    return max_tokens


def fit_messages(messages: list[dict], budget: int) -> list[dict]:
    """Drop the oldest turns (never the system prompt or the last message) until the prompt fits ``budget``
    tokens; a last message that is still too long keeps its end."""
    out = list(messages)
    while prompt_tokens(out) > budget and len(out) > 2:
        del out[1]
    if prompt_tokens(out) > budget and out:
        last = dict(out[-1])
        over = prompt_tokens(out) - budget
        text, _ = _parts(last.get("content"))
        kept = text[min(len(text), over + 16):]
        if isinstance(last.get("content"), list):
            last["content"] = [*(p for p in last["content"] if p.get("type") != "text"), {"type": "text", "text": kept}]
        else:
            last["content"] = kept
        out[-1] = last
    return out


async def _ask(state: ChatState, settings: ChatSettings, client, messages: list[dict], *, base: int,
               answer_min: int, temperature: float, stage: str, thinking: bool = True,
               context: int | None = None) -> tuple[Any, list[dict]]:
    """One free-text model call that fits the model's context window.

    The router loads the 27B with LLM_CONTEXT tokens (32768 from scripts/setup-llm.ps1 / config/host_models.json),
    and thinking tokens count against max_tokens. Thinking is used only in think mode
    and only when the window still leaves ``answer_min`` tokens plus a thinking budget; when the thoughts used
    everything and no answer came, the call is made once more without thinking (the thoughts are kept).
    """
    window = context or settings.llm_ctx
    # A model without visible thinking (catalog "thinking": "off") answers without it in think mode too.
    want_think = thinking and _is_think(state) and settings.llm_thinking
    messages = fit_messages(messages, window - answer_min - (THINK_RESERVE if want_think else 0) - 48)
    room = capped(settings, client, max(256, window - prompt_tokens(messages) - 48))
    think = want_think and room >= answer_min + THINK_RESERVE
    max_tokens = min(room, base + settings.think_tokens) if think else min(room, base)
    reply = await client.chat(messages, max_tokens=max_tokens, temperature=temperature,
                              timeout_s=settings.idle_timeout_s, thinking=think)
    record_speed(client, reply)
    log.info("%s: thinking=%s max_tokens=%d %s", stage, think, max_tokens, _usage(reply))
    thoughts = _thought(stage, reply)
    if think and not (reply.content or "").strip():
        log.info("%s: thinking used the whole budget; answering again without thinking", stage)
        reply = await client.chat(messages, max_tokens=min(room, base), temperature=temperature,
                                  timeout_s=settings.idle_timeout_s, thinking=False)
        log.info("%s: retry %s", stage, _usage(reply))
    return reply, thoughts


def _hitl(name: str, args: dict, description: str) -> dict:
    """The agent-chat-ui HITL card, the same contract as the image tab's role confirmation."""
    return {"action_requests": [{"name": name, "args": args, "description": description}],
            "review_configs": [{"action_name": name, "allowed_decisions": ["approve", "edit", "reject"]}]}


def _decision(response) -> dict:
    """The first decision of a HITL resume value; anything unreadable counts as reject (never runs code)."""
    decisions = response.get("decisions") if isinstance(response, dict) else response
    if isinstance(decisions, list) and decisions and isinstance(decisions[0], dict):
        return decisions[0]
    return {"type": "reject"}


def _edited_args(decision: dict) -> dict:
    edited = decision.get("edited_action") or {}
    args = edited.get("args") if isinstance(edited, dict) else None
    return args if isinstance(args, dict) else {}
