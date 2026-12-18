"""Source-language helpers: script statistics, cleanup and auto detection.

The pipeline OCRs with one model per run.  For "auto" we probe once with the
Japanese model and decide: if the text contains kana (or mostly CJK), it is
Japanese, otherwise we switch to the English model.  That probe costs one extra
OCR pass *once per session*, not per frame.
"""
from __future__ import annotations

import re

KANA = re.compile(r"[\u3040-\u30ff\u31f0-\u31ff]")
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff66-\uff9f]")
LATIN = re.compile(r"[A-Za-z]")
_HAN_KANA = r"\u3000-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uff00-\uffef"


def script_stats(text: str) -> tuple[int, int, int]:
    """(cjk, kana, latin) character counts."""
    text = text or ""
    return len(CJK.findall(text)), len(KANA.findall(text)), len(LATIN.findall(text))


def looks_japanese(text: str) -> bool:
    """True when the recognised text is Japanese rather than English.

    The Japanese OCR model also reads Latin script (it returns the English text
    unchanged), the English model on Japanese returns latin garbage.  So: kana
    always wins; otherwise a run of CJK without Latin is Japanese too.
    """
    cjk, kana, latin = script_stats(text)
    if kana >= 1:
        return True
    return cjk >= 3 and latin < cjk


def strip_cjk_spaces(text: str) -> str:
    """Remove spaces the OCR inserts between CJK characters.

    Only CJK<->CJK gaps are removed, so English words keep their spacing.
    """
    if not text:
        return ""
    prev = None
    while prev != text:
        prev = text
        text = re.sub(rf"(?<=[{_HAN_KANA}])[ \t\u3000]+(?=[{_HAN_KANA}])", "", text)
    return text


def clean_ja(text: str) -> str:
    """Normalise Japanese OCR output."""
    text = strip_cjk_spaces(text or "")
    text = text.replace("\u3000", "")
    text = re.sub(r"[ \t]{2,}", " ", text)
    # OCR 常在标点前留空格："大丈夫 ?" -> "大丈夫?"
    text = re.sub(r"\s+([、。，．！？：；）】」』?!,.:;)\]]+)", r"\1", text)
    text = re.sub(r"([（【「『(\[])\s+", r"\1", text)
    return text.strip()


def clean_en(text: str) -> str:
    return re.sub(r"\s{2,}", " ", (text or "").strip())


def clean(text: str, src: str = "en") -> str:
    return clean_ja(text) if src == "ja" else clean_en(text)


def norm_lang(value: str | None) -> str:
    """Map config/UI values to 'auto' | 'en' | 'ja'."""
    v = (value or "auto").strip().lower().replace("_", "-")
    if v.startswith("ja"):
        return "ja"
    if v.startswith("en"):
        return "en"
    return "auto"


def tess_lang(src: str) -> str:
    return "jpn" if src == "ja" else "eng"


def winocr_lang(src: str) -> str:
    return "ja-JP" if src == "ja" else "en-US"
