"""Per-model inference harness applied by furry_agent.mlx_router (Windows & macOS).

Each inference entry in ``config/host_models.json`` may carry an optional ``harness`` block.
``scripts/host_models.py preset`` writes those keys into ``tools/llm/models.ini`` prefixed with
``harness-``; ``mlx_router`` strips ``harness-*`` from the child ``llama-server`` argv and passes
the request body through ``apply_harness()``.

Models without ``harness-*`` keys are completely untouched, preserving existing behavior for
Qwen 3.8, Bonsai 2.5, etc.
"""

from __future__ import annotations

import functools
import logging
import re
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Any

log = logging.getLogger("furry_agent.harness")

# Explicit user requests for non-Japanese scripts / emojis / foreign languages that bypass the charset guard.
# Deliberately excludes country/topic words like "中国の歴史" or "韓国料理" so Japanese explanations of those
# topics remain strictly within Shift_JIS / CP932.
_BYPASS_RE = re.compile(
    r"(?:"
    r"中国語|簡体字|繁体字|北京語|広東語|ピンイン|拼音|"
    r"韓国語|朝鮮語|ハングル|"
    r"ロシア語|キリル文字|ウクライナ語|アラビア語|ヘブライ語|ペルシャ語|タイ語|ベトナム語|"
    r"ヒンディー語|ギリシャ語|ドイツ語|フランス語|スペイン語|イタリア語|ポルトガル語|"
    r"ポーランド語|チェコ語|トルコ語|スウェーデン語|ノルウェー語|フィンランド語|"
    r"絵文字|顔文字|多言語|外国語|原語表記|現地語|"
    r"\b(?:emoji|emojis|unicode|utf-?8|chinese|mandarin|cantonese|pinyin|korean|hangul|"
    r"russian|cyrillic|arabic|thai|vietnamese|greek|german|french|spanish|italian|portuguese|"
    r"hindi|turkish|polish)\b"
    r")",
    re.IGNORECASE,
)


@functools.lru_cache(maxsize=1)
def _gpt2_unicode_to_bytes() -> dict[str, int]:
    bs = (
        list(range(ord("!"), ord("~") + 1))
        + list(range(ord("¡"), ord("¬") + 1))
        + list(range(ord("®"), ord("ÿ") + 1))
    )
    cs = bs[:]
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return {chr(c): b for b, c in zip(bs, cs)}


def read_gguf_vocab(path: Path) -> tuple[list[str], list[int] | None, str]:
    """Read (tokens, token_types, tokenizer_model) from a GGUF header without touching tensor weights."""
    sizes = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
    with open(path, "rb") as f:
        if f.read(4) != b"GGUF":
            raise ValueError(f"Not a GGUF file: {path}")
        _ver, _n_tensors, n_kv = struct.unpack("<IQQ", f.read(20))

        def read_str() -> str:
            n = struct.unpack("<Q", f.read(8))[0]
            return f.read(n).decode("utf-8", "replace")

        def skip_val(t: int) -> None:
            if t == 8:
                n = struct.unpack("<Q", f.read(8))[0]
                f.seek(n, 1)
            elif t == 9:
                et, cnt = struct.unpack("<IQ", f.read(12))
                if et == 8:
                    for _ in range(cnt):
                        n = struct.unpack("<Q", f.read(8))[0]
                        f.seek(n, 1)
                else:
                    f.seek(sizes[et] * cnt, 1)
            else:
                f.seek(sizes[t], 1)

        tokens: list[str] = []
        token_types: list[int] | None = None
        tok_model = "gpt2"
        for _ in range(n_kv):
            key = read_str()
            val_type = struct.unpack("<I", f.read(4))[0]
            if key == "tokenizer.ggml.tokens":
                _et, cnt = struct.unpack("<IQ", f.read(12))
                tokens = [read_str() for _ in range(cnt)]
            elif key == "tokenizer.ggml.token_type":
                _et, cnt = struct.unpack("<IQ", f.read(12))
                token_types = list(struct.unpack(f"<{cnt}i", f.read(4 * cnt)))
            elif key == "tokenizer.ggml.model":
                tok_model = read_str()
            else:
                skip_val(val_type)
            if tokens and token_types is not None and tok_model:
                # Most GGUFs store tokenizer keys together near the end; stop once all 3 are found.
                pass
    return tokens, token_types, tok_model


def _decode_token(token: str, tok_model: str, u2b: dict[str, int]) -> str | None:
    """Decode a vocab entry into complete UTF-8 text, or None if it is an incomplete byte fragment."""
    if tok_model == "gpt2":
        try:
            raw = bytes(u2b[c] for c in token)
            return raw.decode("utf-8")
        except (KeyError, UnicodeDecodeError):
            return None
    # SentencePiece / other tokenizers store UTF-8 text directly (with U+2581 for leading space).
    if token.startswith("<0x") and token.endswith(">"):
        return None
    return token.replace("\u2581", " ")


def _is_cjk_or_hangul(text: str) -> bool:
    for ch in text:
        cp = ord(ch)
        if (
            0xAC00 <= cp <= 0xD7AF
            or 0x1100 <= cp <= 0x11FF
            or 0x3130 <= cp <= 0x318F
            or 0x4E00 <= cp <= 0x9FFF
            or 0x3400 <= cp <= 0x4DBF
            or 0x20000 <= cp <= 0x2FA1F
        ):
            return True
    return False


@functools.lru_cache(maxsize=8)
def _cached_disallowed_ids(path_str: str, mtime: float, charset: str, scope: str) -> tuple[int, ...]:
    tokens, token_types, tok_model = read_gguf_vocab(Path(path_str))
    u2b = _gpt2_unicode_to_bytes()
    disallowed: list[int] = []
    for idx, tok in enumerate(tokens):
        if token_types is not None and token_types[idx] != 1:
            continue
        decoded = _decode_token(tok, tok_model, u2b)
        if decoded is None:
            continue
        try:
            decoded.encode(charset)
        except UnicodeEncodeError:
            if scope == "cjk_hangul" and not _is_cjk_or_hangul(decoded):
                continue
            disallowed.append(idx)
    log.info("charset_guard(%s, scope=%s): cached %d / %d disallowed tokens from %s",
             charset, scope, len(disallowed), len(tokens), Path(path_str).name)
    return tuple(disallowed)


def build_charset_logit_bias(gguf_path: Path, *, charset: str = "cp932",
                             bias: float | bool = False, scope: str = "all") -> list[list[Any]]:
    """Return llama.cpp ``logit_bias`` pairs ``[[token_id, bias], ...]`` for tokens outside ``charset``."""
    stat = gguf_path.stat()
    ids = _cached_disallowed_ids(str(gguf_path), stat.st_mtime, charset, scope)
    return [[tid, bias] for tid in ids]


def _last_user_text(messages: Any) -> str:
    if not isinstance(messages, list):
        return ""
    for msg in reversed(messages):
        if not isinstance(msg, dict) or msg.get("role") != "user":
            continue
        content = msg.get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            parts = [p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text"]
            return "\n".join(parts)
    return ""


def should_bypass_charset_guard(messages: Any, charset: str = "cp932") -> bool:
    """True when the user explicitly asked for foreign scripts/emojis or already sent non-charset text."""
    text = _last_user_text(messages)
    if not text:
        return False
    if _BYPASS_RE.search(text):
        return True
    try:
        text.encode(charset)
    except UnicodeEncodeError:
        return True
    return False


def _parse_bool(raw: str | None) -> bool:
    return str(raw or "").strip().lower() in ("1", "true", "yes", "on")


def _parse_bias(raw: str | None) -> float | bool:
    val = str(raw or "").strip().lower()
    if not val or val in ("false", "ban", "-inf", "inf"):
        return False
    return float(val)


@dataclass(frozen=True)
class HarnessProfile:
    charset_guard: str = ""
    charset_bias: float | bool = False
    charset_scope: str = "all"
    # The guard covers the output only; the thoughts are generated without it (furry_agent.two_phase).
    charset_answer_only: bool = False
    prefer_preset_temp: bool = False
    structured_temp: float | None = None
    think_effort: str = ""
    fast_effort: str = ""
    effort_replaces_enable_thinking: bool = False

    @property
    def active(self) -> bool:
        return bool(
            self.charset_guard
            or self.prefer_preset_temp
            or self.structured_temp is not None
            or self.think_effort
            or self.fast_effort
        )

    @classmethod
    def from_settings(cls, settings: dict[str, str]) -> HarnessProfile:
        st_raw = settings.get("harness-structured-temp", "").strip()
        structured_temp = float(st_raw) if st_raw else None
        return cls(
            charset_guard=settings.get("harness-charset-guard", "").strip().lower(),
            charset_bias=_parse_bias(settings.get("harness-charset-bias")),
            charset_scope=settings.get("harness-charset-scope", "all").strip().lower() or "all",
            charset_answer_only=_parse_bool(settings.get("harness-charset-answer-only")),
            prefer_preset_temp=_parse_bool(settings.get("harness-prefer-preset-temp")),
            structured_temp=structured_temp,
            think_effort=settings.get("harness-think-effort", "").strip().lower(),
            fast_effort=settings.get("harness-fast-effort", "").strip().lower(),
            effort_replaces_enable_thinking=_parse_bool(settings.get("harness-effort-replaces-enable-thinking")),
        )


def _is_structured_request(body: dict[str, Any]) -> bool:
    return bool(body.get("response_format") or body.get("tools"))


def apply_harness(settings: dict[str, str], body: dict[str, Any], *, thinking: bool) -> dict[str, Any]:
    """Apply per-model harness rules to a ``/v1/chat/completions`` request body (non-destructive copy)."""
    profile = HarnessProfile.from_settings(settings)
    if not profile.active:
        return body

    out = dict(body)

    # 1. Sampling policy: let the model's preset temperature win on free-form calls (or apply structured_temp).
    if _is_structured_request(out):
        if profile.structured_temp is not None:
            out["temperature"] = profile.structured_temp
    elif profile.prefer_preset_temp:
        out.pop("temperature", None)

    # 2. Thinking / reasoning_effort policy.
    kwargs = dict(out.get("chat_template_kwargs") or {})
    if profile.effort_replaces_enable_thinking:
        if "reasoning_effort" not in kwargs:
            effort = profile.think_effort if thinking else profile.fast_effort
            if effort:
                kwargs.pop("enable_thinking", None)
                kwargs["reasoning_effort"] = effort
                out["chat_template_kwargs"] = kwargs
    else:
        if thinking and profile.think_effort and "reasoning_effort" not in kwargs:
            kwargs["reasoning_effort"] = profile.think_effort
            out["chat_template_kwargs"] = kwargs
        elif not thinking and profile.fast_effort and "reasoning_effort" not in kwargs:
            kwargs["reasoning_effort"] = profile.fast_effort
            out["chat_template_kwargs"] = kwargs

    # 3. Dynamic Shift_JIS / CP932 charset guard via llama.cpp logit_bias.
    if profile.charset_guard in ("cp932", "shift_jis"):
        model_path_str = settings.get("model", "").strip()
        if model_path_str and not should_bypass_charset_guard(out.get("messages"), profile.charset_guard):
            model_path = Path(model_path_str)
            if model_path.exists():
                bias_entries = build_charset_logit_bias(
                    model_path,
                    charset=profile.charset_guard,
                    bias=profile.charset_bias,
                    scope=profile.charset_scope,
                )
                existing = out.get("logit_bias")
                if isinstance(existing, list):
                    out["logit_bias"] = [*bias_entries, *existing]
                elif isinstance(existing, dict):
                    merged = list(bias_entries)
                    for k, v in existing.items():
                        try:
                            merged.append([int(k), v])
                        except (TypeError, ValueError):
                            pass
                    out["logit_bias"] = merged
                else:
                    out["logit_bias"] = bias_entries

    return out
