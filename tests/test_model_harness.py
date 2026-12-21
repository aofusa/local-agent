"""Unit tests for per-model harness (furry_agent.model_harness)."""

from __future__ import annotations

import struct
from pathlib import Path

from furry_agent import model_harness as mh


def _write_fake_gguf(path: Path, tokens: list[str], token_types: list[int]) -> None:
    """Write a minimal valid GGUF header containing only tokenizer.ggml.tokens/token_type/model."""
    def pack_str(s: str) -> bytes:
        b = s.encode("utf-8")
        return struct.pack("<Q", len(b)) + b

    buf = bytearray(b"GGUF")
    buf += struct.pack("<IQQ", 3, 0, 3)  # version=3, n_tensors=0, n_kv=3
    # 1. tokenizer.ggml.model = "gpt2"
    buf += pack_str("tokenizer.ggml.model") + struct.pack("<I", 8) + pack_str("gpt2")
    # 2. tokenizer.ggml.tokens
    buf += pack_str("tokenizer.ggml.tokens") + struct.pack("<IIQ", 9, 8, len(tokens))
    for tok in tokens:
        buf += pack_str(tok)
    # 3. tokenizer.ggml.token_type
    buf += pack_str("tokenizer.ggml.token_type") + struct.pack("<IIQ", 9, 5, len(token_types))
    for tt in token_types:
        buf += struct.pack("<i", tt)
    path.write_bytes(bytes(buf))


def _encode_gpt2(raw: bytes) -> str:
    b2u = {b: c for c, b in mh._gpt2_unicode_to_bytes().items()}
    return "".join(b2u[b] for b in raw)


def test_build_charset_logit_bias_filters_only_complete_non_cp932_normal_tokens(tmp_path):
    gguf = tmp_path / "tiny.gguf"
    tokens = [
        _encode_gpt2(b"<|im_end|>"),          # 0: special (type=3) -> keep
        _encode_gpt2(b"hello"),               # 1: ASCII -> keep
        _encode_gpt2("日本語".encode()),       # 2: CP932 Japanese -> keep
        _encode_gpt2("这".encode()),           # 3: Simplified Chinese (non-CP932) -> ban
        _encode_gpt2("한글".encode()),         # 4: Hangul (non-CP932) -> ban
        _encode_gpt2(b"\xe6\x97"),            # 5: incomplete UTF-8 fragment -> keep!
        _encode_gpt2("😀".encode()),          # 6: Emoji (non-CP932) -> ban in scope=all
    ]
    types = [3, 1, 1, 1, 1, 1, 1]
    _write_fake_gguf(gguf, tokens, types)

    bias_all = mh.build_charset_logit_bias(gguf, charset="cp932", bias=False, scope="all")
    assert bias_all == [[3, False], [4, False], [6, False]]

    bias_cjk = mh.build_charset_logit_bias(gguf, charset="cp932", bias=-20.0, scope="cjk_hangul")
    assert bias_cjk == [[3, -20.0], [4, -20.0]]


def test_should_bypass_charset_guard():
    # Japanese topics about China/Korea must NOT bypass
    assert not mh.should_bypass_charset_guard([{"role": "user", "content": "中国の三国時代と韓国のキムチについて日本語で教えて"}])
    assert not mh.should_bypass_charset_guard([{"role": "user", "content": "Pythonのコードを書いてください"}])
    # Explicit language / script requests MUST bypass
    assert mh.should_bypass_charset_guard([{"role": "user", "content": "こんにちはを中国語に翻訳してください"}])
    assert mh.should_bypass_charset_guard([{"role": "user", "content": "ハングルでありがとうと書いて"}])
    assert mh.should_bypass_charset_guard([{"role": "user", "content": "絵文字を使って挨拶して"}])
    # User input containing non-CP932 text MUST bypass
    assert mh.should_bypass_charset_guard([{"role": "user", "content": "これは何ですか: 你好"}])


def test_apply_harness_noop_when_unconfigured():
    body = {"model": "qwen3.8", "messages": [{"role": "user", "content": "hi"}], "temperature": 0.4}
    out = mh.apply_harness({"model": "/none"}, body, thinking=False)
    assert out == body


def test_apply_harness_qwen4_and_glimmer_profiles(tmp_path):
    gguf = tmp_path / "qwen4.gguf"
    _write_fake_gguf(gguf, [_encode_gpt2("日本".encode()), _encode_gpt2("这".encode())], [1, 1])

    qwen4_settings = {
        "model": str(gguf),
        "harness-charset-guard": "cp932",
        "harness-charset-bias": "false",
        "harness-prefer-preset-temp": "true",
        "harness-structured-temp": "0.4",
        "harness-think-effort": "low",
    }
    # Free-form chat with thinking=True -> drops caller temp, adds reasoning_effort=low, injects logit_bias
    body1 = {
        "messages": [{"role": "user", "content": "日本語で答えて"}],
        "temperature": 0.2,
        "chat_template_kwargs": {"enable_thinking": True},
    }
    out1 = mh.apply_harness(qwen4_settings, body1, thinking=True)
    assert "temperature" not in out1
    assert out1["chat_template_kwargs"] == {"enable_thinking": True, "reasoning_effort": "low"}
    assert out1["logit_bias"] == [[1, False]]

    # Structured request -> uses structured_temp=0.4, thinking=False -> does NOT add reasoning_effort
    body2 = {
        "messages": [{"role": "user", "content": "JSONで返して"}],
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "chat_template_kwargs": {"enable_thinking": False},
    }
    out2 = mh.apply_harness(qwen4_settings, body2, thinking=False)
    assert out2["temperature"] == 0.4
    assert out2["chat_template_kwargs"] == {"enable_thinking": False}

    # Glimmer profile: replaces enable_thinking with reasoning_effort (low for fast, medium for think)
    glimmer_settings = {
        "harness-prefer-preset-temp": "true",
        "harness-effort-replaces-enable-thinking": "true",
        "harness-fast-effort": "low",
        "harness-think-effort": "medium",
    }
    g_fast = mh.apply_harness(glimmer_settings, {"messages": [], "temperature": 0.6,
                                                 "chat_template_kwargs": {"enable_thinking": False}}, thinking=False)
    assert "temperature" not in g_fast
    assert g_fast["chat_template_kwargs"] == {"reasoning_effort": "low"}

    g_think = mh.apply_harness(glimmer_settings, {"messages": [], "temperature": 0.6,
                                                  "chat_template_kwargs": {"enable_thinking": True}}, thinking=True)
    assert "temperature" not in g_think
    assert g_think["chat_template_kwargs"] == {"reasoning_effort": "medium"}
