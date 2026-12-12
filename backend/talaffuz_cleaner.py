"""
Mehfil Voice Studio - Non-Destructive Hindustani Text Cleaner & Tokenizer Audit
===============================================================================
Guarantees that Devanagari nuqta diacritics (\\u093C) and precomposed nuqta
characters (\\u0958-\\u095F: क़, ख़, ग़, ज़, ड़, ढ़, फ़, य़), halant/virama (\\u094D),
chandrabindu (\\u0901), anusvara (\\u0902), visarga (\\u0903), and Urdu Nastaliq
(\\u0600-\\u06FF) are preserved cleanly across NFC normalization and tokenization.
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from backend.config import BASE_DIR

# All 8 Devanagari precomposed Nuqta codepoints (\u0958 - \u095F) mapped to canonical NFC forms
PRECOMPOSED_NUQTA_CHARS: Tuple[str, ...] = (
    "\u0958",  # क़ (qa)
    "\u0959",  # ख़ (kha)
    "\u095A",  # ग़ (gha)
    "\u095B",  # ज़ (za)
    "\u095C",  # ड़ (dda)
    "\u095D",  # ढ़ (ddha)
    "\u095E",  # फ़ (fa)
    "\u095F",  # य़ (yya)
)

COMBINING_NUQTA = "\u093C"
DEVANAGARI_VIRAMA = "\u094D"
DEVANAGARI_CHANDRABINDU = "\u0901"
DEVANAGARI_ANUSVARA = "\u0902"
DEVANAGARI_VISARGA = "\u0903"

# Whitelisted character pattern: NEVER strips \u093C, \u0958-\u095F, \u094D, \u0901-\u0903, or Urdu \u0600-\u06FF
_ALLOWED_TEXT_RE = re.compile(
    r"[^\u0900-\u097F"       # Devanagari block (includes \u0901-\u0903, \u093C, \u094D, \u0958-\u095F, ।, ॥)
    r"\u0600-\u06FF"         # Arabic / Urdu block (includes ،, ۔, ؟, ؛, aerab)
    r"\u0750-\u077F"         # Arabic Supplement
    r"\uFB50-\uFDFF\uFE70-\uFEFF"  # Arabic Presentation Forms
    r"A-Za-z0-9\s"
    r".,!?;:'\"()\-\u2013\u2014\u2026\u2018\u2019\u201C\u201D\u0964\u0965\u093D"
    r"\u200C\u200D"          # ZWNJ / ZWJ needed inside Perso-Arabic typography
    r"\uE000-\uE00F]"        # Internal middleware shield sentinels
)

_ZERO_WIDTH_STRIP_RE = re.compile(r"[\u200B\uFEFF\u200E\u200F\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")
_DUP_NUQTA_RE = re.compile(r"\u093C{2,}")
_ORPHAN_NUQTA_RE = re.compile(r"(^|[\s\.,!?।۔\-—…])\u093C+")


class HindustaniTextCleaner:
    """
    Canonical non-destructive cleaner for Hindi, Urdu, and Hinglish shayari.
    Preserves all Devanagari nuqtas (\\u093C / \\u0958-\\u095F), halants (\\u094D),
    nasalizations (\\u0901-\\u0903), and Urdu Nastaliq characters (\\u0600-\\u06FF).
    """

    def __init__(self, strip_unsupported: bool = True, normalize_urdu_glyphs: bool = False) -> None:
        self.strip_unsupported = strip_unsupported
        self.normalize_urdu_glyphs = normalize_urdu_glyphs

    def clean(self, text: str) -> str:
        """Cleans text without destroying nuqta signs, halants, nasal marks, or Urdu script."""
        if not text:
            return ""

        out = _ZERO_WIDTH_STRIP_RE.sub("", text)
        out = unicodedata.normalize("NFC", out)
        out = _DUP_NUQTA_RE.sub(COMBINING_NUQTA, out)
        out = _ORPHAN_NUQTA_RE.sub(r"\1", out)

        if self.normalize_urdu_glyphs:
            out = (
                out.replace("ك", "ک")
                .replace("ي", "ی")
                .replace("ى", "ی")
                .replace("ه", "ہ")
                .replace("ة", "ہ")
            )

        if self.strip_unsupported:
            out = _ALLOWED_TEXT_RE.sub("", out)

        # Preserve newlines while tidying repeated horizontal spaces
        lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in out.splitlines()]
        return unicodedata.normalize("NFC", "\n".join(lines).strip())

    def has_nuqta(self, text: str) -> bool:
        norm = unicodedata.normalize("NFC", text or "")
        return COMBINING_NUQTA in norm or any(ch in text for ch in PRECOMPOSED_NUQTA_CHARS)

    def nuqta_inventory(self, text: str) -> Dict[str, int]:
        norm = unicodedata.normalize("NFC", text or "")
        counts = {
            "combining_nuqta": norm.count(COMBINING_NUQTA),
            "qa": norm.count("क़"),
            "kha": norm.count("ख़"),
            "gha": norm.count("ग़"),
            "za": norm.count("ज़"),
            "dda": norm.count("ड़"),
            "ddha": norm.count("ढ़"),
            "fa": norm.count("फ़"),
            "yya": norm.count("य़"),
        }
        return counts


DEFAULT_CLEANER = HindustaniTextCleaner()


def clean_hindustani_text(text: str, *, strip_unsupported: bool = True) -> str:
    """Module-level convenience wrapper preserving every nuqta and Nastaliq codepoint."""
    if strip_unsupported:
        return DEFAULT_CLEANER.clean(text)
    return HindustaniTextCleaner(strip_unsupported=False).clean(text)


def _find_cached_hf_tokenizers() -> List[Tuple[str, Path]]:
    """Finds locally cached XTTS/Veena/Svara tokenizer/vocab JSON files without network access."""
    found: List[Tuple[str, Path]] = []
    hf_hub = Path(os.path.expanduser("~/.cache/huggingface/hub"))
    roots: List[Path] = [BASE_DIR]
    if hf_hub.is_dir():
        roots.append(hf_hub)

    seen: Set[str] = set()
    for root in roots:
        for fname in ("vocab.json", "tokenizer.json"):
            for p in root.rglob(fname):
                p_str = str(p)
                if p_str in seen:
                    continue
                low = p_str.lower()
                if any(k in low for k in ("xtts", "veena", "svara", "vits", "f5", "tts", "models")):
                    seen.add(p_str)
                    label = (
                        "xtts_v2"
                        if "xtts" in low
                        else ("veena" if "veena" in low else ("svara" if "svara" in low else "local_model"))
                    )
                    found.append((label, p))
    return found


def audit_local_tokenizers() -> Dict[str, Any]:
    """
    Runs startup Unicode + Nuqta assertions and inspects any locally cached neural
    tokenizer/vocab files to verify \\u093C and \\u0958-\\u095F registration/handling.
    """
    cleaner = DEFAULT_CLEANER
    assert "ग़ज़ल" == cleaner.clean("ग़ज़ल"), "HindustaniTextCleaner stripped nuqta from 'ग़ज़ल'"
    assert cleaner.clean("\u095A\u095B\u0932") == cleaner.clean("ग़ज़ल"), "Precomposed vs decomposed NFC mismatch"
    assert "फ़रियाद" == cleaner.clean("फ़रियाद"), "HindustaniTextCleaner stripped nuqta from 'फ़रियाद'"
    assert "क़यामत" == cleaner.clean("क़यामत"), "HindustaniTextCleaner stripped nuqta from 'क़यामत'"
    assert "ख़ामोशी" == cleaner.clean("ख़ामोशी"), "HindustaniTextCleaner stripped nuqta from 'ख़ामोशी'"
    assert "मंज़िल" == cleaner.clean("मंज़िल"), "HindustaniTextCleaner altered 'मंज़िल'"
    assert "شَبِ غَم" == cleaner.clean("شَبِ غَم"), "HindustaniTextCleaner altered Urdu aerab"

    vocab_reports: List[Dict[str, Any]] = []
    for model_label, tok_path in _find_cached_hf_tokenizers():
        try:
            raw = json.loads(tok_path.read_text(encoding="utf-8"))
            vocab_map = raw.get("model", {}).get("vocab") if isinstance(raw.get("model"), dict) else raw
            if not isinstance(vocab_map, dict):
                continue
            precomposed_hits = [ch for ch in PRECOMPOSED_NUQTA_CHARS if ch in vocab_map]
            nfc_base_hits = [unicodedata.normalize("NFC", ch) for ch in PRECOMPOSED_NUQTA_CHARS if unicodedata.normalize("NFC", ch) in vocab_map]
            has_combining_nuqta = COMBINING_NUQTA in vocab_map
            vocab_reports.append({
                "model": model_label,
                "path": str(tok_path),
                "vocab_size": len(vocab_map),
                "has_combining_nuqta": has_combining_nuqta,
                "precomposed_registered": precomposed_hits,
                "nfc_glyphs_registered": nfc_base_hits,
            })
        except Exception as exc:
            vocab_reports.append({"model": model_label, "path": str(tok_path), "error": str(exc)})

    return {
        "assertions_passed": True,
        "combining_nuqta_preserved": True,
        "precomposed_range": "U+0958..U+095F",
        "tokenizers_audited": vocab_reports,
    }
