"""Japanese text helpers based on the CP932 (Shift_JIS) character range.

In this project, "Japanese characters" are defined as non-ASCII characters representable in CP932 / Shift_JIS.
Non-CP932 CJK (simplified Chinese-only hanzi, Hangul, Cyrillic, emoji, etc.) are excluded so language detection,
relevance scoring, and claim-verification anchors stay consistent with the model charset guard.
"""

from __future__ import annotations

import re
import unicodedata

# Common Japanese functional / generic kanji compounds that carry little proper-noun signal in claim anchoring.
_KANJI_STOP = frozenset({
    "以上", "以下", "以内", "以前", "以後", "以降", "一方", "一部", "一般", "一定",
    "場合", "可能", "必要", "現在", "確認", "情報", "結果", "方法", "利用", "使用",
    "対応", "理由", "問題", "内容", "目的", "比較", "関係", "説明", "記載", "発表",
    "公開", "提供", "開始", "終了", "変更", "追加", "削除", "実行", "作成", "取得",
    "検索", "質問", "回答", "出典", "引用", "記事", "公式", "最新", "詳細", "概要",
    "特徴", "影響", "原因", "対策", "対象", "条件", "基準", "状況", "状態", "程度",
    "複数", "単一", "全体", "中心", "主要", "基本", "通常", "特別", "具体", "実際",
    "日本", "世界", "国内", "海外", "地域", "時代", "時期", "期間", "今回", "今後",
    "発売", "販売", "登場", "実装", "開発", "採用", "搭載", "予定", "報告", "調査",
})

_KANJI_RUN = re.compile(r"[\u4E00-\u9FFF々ヶ]+")
_JP_LETTER_RUN = re.compile(r"[\u3041-\u309F\u30A1-\u30FF\u4E00-\u9FFF々ヶー]+")


def is_cp932_char(ch: str) -> bool:
    """True when ``ch`` can be encoded in CP932 (Shift_JIS superset)."""
    if not ch:
        return False
    try:
        ch.encode("cp932")
        return True
    except UnicodeEncodeError:
        return False


def is_cp932_japanese_char(ch: str) -> bool:
    """True when ``ch`` is a non-ASCII CP932 character (kana, CP932 kanji, Japanese punctuation)."""
    return bool(ch) and ord(ch) >= 0x80 and is_cp932_char(ch)


def is_cp932_japanese_letter(ch: str) -> bool:
    """True when ``ch`` is a CP932 kana or kanji letter."""
    if not ch or ord(ch) < 0x80:
        return False
    cp = ord(ch)
    if not (0x3041 <= cp <= 0x309F or 0x30A1 <= cp <= 0x30FF or 0x4E00 <= cp <= 0x9FFF or ch in ("々", "ヶ", "ー")):
        return False
    return is_cp932_char(ch)


def is_japanese_text(text: str) -> bool:
    """True when ``text`` contains at least one CP932 Japanese kana or kanji letter."""
    return any(is_cp932_japanese_letter(ch) for ch in (text or ""))


def cp932_kanji_words(text: str, min_len: int = 2) -> set[str]:
    """Extract runs of 2+ CP932 kanji characters (excluding generic stop words)."""
    normalized = unicodedata.normalize("NFKC", text or "")
    out: set[str] = set()
    for run in _KANJI_RUN.findall(normalized):
        # Split on any non-CP932 character inside a CJK run.
        buf: list[str] = []
        for ch in run:
            if is_cp932_char(ch):
                buf.append(ch)
            else:
                if len(buf) >= min_len:
                    word = "".join(buf)
                    if word not in _KANJI_STOP:
                        out.add(word)
                buf.clear()
        if len(buf) >= min_len:
            word = "".join(buf)
            if word not in _KANJI_STOP:
                out.add(word)
    return out


def cp932_bigrams(text: str) -> set[str]:
    """Extract 2-character bigrams over CP932 Japanese kana/kanji runs."""
    normalized = unicodedata.normalize("NFKC", text or "")
    out: set[str] = set()
    for run in _JP_LETTER_RUN.findall(normalized):
        buf: list[str] = []
        for ch in run:
            if is_cp932_char(ch):
                buf.append(ch)
            else:
                if len(buf) >= 2:
                    s = "".join(buf)
                    out.update(s[i:i + 2] for i in range(len(s) - 1))
                buf.clear()
        if len(buf) >= 2:
            s = "".join(buf)
            out.update(s[i:i + 2] for i in range(len(s) - 1))
    return out
