"""
Mehfil Voice Studio - Deterministic Multi-Language Dictionary Sharding Contract
=============================================================================
Pure stdlib contract imported identically by BOTH the offline Windows R2 builder
(`scripts/build_and_upload_r2_dict.py`) and Vercel runtime lookup (`backend/services/rewrite_dictionary.py`)
so upload shard keys and live lookup shard keys can never diverge.
"""

from __future__ import annotations

import gzip
import json
import re
import unicodedata
from typing import Any, Dict, List, Optional

SUPPORTED_DICT_LANGS = ("hi", "ur", "en", "hinglish")
DICT_MANIFEST_KEY = "dict/manifest.json"
OWNER_OVERLAY_KEY = "dict/custom/owner_overlay.json"
AI_CACHE_PREFIX = "dict/ai_cache"

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_URDU_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
_URDU_AERAB_RE = re.compile(r"[\u064B-\u065F\u0670]")
_EDGE_PUNCT_CHARS = " \t\r\n।॥,.?!;:—–-\"'()[]{}،؛۔؟/\\«»“”‘’…`~@#$%^&*_+=|<>"


def _normalize_lang_code(lang: Optional[str], word: str = "") -> str:
    raw = str(lang or "").strip().lower()
    if raw in ("hi", "hindi", "hi-in", "devanagari"):
        return "hi"
    if raw in ("ur", "urdu", "ur-pk", "ur-in", "nastaliq"):
        return "ur"
    if raw in ("en", "english", "en-in", "en-us", "en-uk", "en-gb"):
        return "en"
    if raw in ("hinglish", "rom", "roman", "translit"):
        return "hinglish"
    det = detect_script(word)
    if det == "hi":
        return "hi"
    if det == "ur":
        return "ur"
    return "hinglish"


def detect_script(word: str) -> str:
    """Returns `'hi'`, `'ur'`, or `'latin'`."""
    w = unicodedata.normalize("NFC", str(word or "")).strip()
    if _URDU_RE.search(w):
        return "ur"
    if _DEVANAGARI_RE.search(w):
        return "hi"
    return "latin"


def strip_hindi_nuqta(text: str) -> str:
    """Strips combining/precomposed Hindi nuqta (U+093C) cleanly via NFD->NFC."""
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFD", str(text))
    no_nuqta = decomposed.replace("\u093c", "")
    return unicodedata.normalize("NFC", no_nuqta)


def strip_urdu_aerab(text: str) -> str:
    """Strips Urdu diacritics/aerab (U+064B..U+065F, U+0670)."""
    if not text:
        return ""
    return _URDU_AERAB_RE.sub("", unicodedata.normalize("NFC", str(text)))


def clean_display_word(word: str) -> str:
    return unicodedata.normalize("NFC", str(word or "")).strip(_EDGE_PUNCT_CHARS)


def normalize_lookup_key(word: str, lang: Optional[str] = None) -> str:
    """
    Unicode NFC, strips surrounding punctuation, lowercases Latin, and strips
    Hindi nuqta (U+093C) / Urdu aerab (U+064B..U+065F, U+0670) for base matching
    without modifying canonical display forms stored in values.
    """
    cleaned = clean_display_word(word)
    if not cleaned:
        return ""
    cleaned = re.sub(r"\s+", " ", cleaned)
    eff_lang = _normalize_lang_code(lang, cleaned)
    if eff_lang == "hi" or _DEVANAGARI_RE.search(cleaned):
        cleaned = strip_hindi_nuqta(cleaned)
    if eff_lang == "ur" or _URDU_RE.search(cleaned):
        cleaned = strip_urdu_aerab(cleaned)
    if eff_lang in ("en", "hinglish") or detect_script(cleaned) == "latin":
        cleaned = cleaned.lower()
    return unicodedata.normalize("NFC", cleaned)


def _first_script_hex_bucket(norm_key: str, target_lang: str) -> str:
    rx = _DEVANAGARI_RE if target_lang == "hi" else _URDU_RE
    for ch in norm_key:
        if unicodedata.category(ch) == "Mn":
            continue
        if rx.match(ch):
            return f"{ord(ch):04x}"
    return "other"


def _first_two_ascii_bucket(norm_key: str) -> str:
    letters = re.sub(r"[^a-z]", "", str(norm_key or "").lower())
    if len(letters) >= 2:
        return letters[:2]
    return "other"


def compute_shard_key(lang: str, word: str) -> str:
    """
    Computes a 100% pure-ASCII deterministic R2 shard key:
      - hi/ur: `dict/{lang}/{4hex}.json.gz` (fallback `other`)
      - en/hinglish: `dict/{lang}/{2letters}.json.gz` (fallback `other`)
    """
    eff_lang = _normalize_lang_code(lang, word)
    norm_key = normalize_lookup_key(word, lang=eff_lang)
    if eff_lang in ("hi", "ur"):
        bucket = _first_script_hex_bucket(norm_key, eff_lang)
    else:
        bucket = _first_two_ascii_bucket(norm_key)
    return f"dict/{eff_lang}/{bucket}.json.gz"


def phonetic_hinglish_shard_candidates(word: str) -> List[str]:
    """
    Returns up to 3 candidate `hinglish` shard keys covering opening phonetic
    swaps (`ph`<->`f`, `kh`<->`k`, `z`<->`j`, `q`<->`k`, `w`<->`v`, `sh`<->`s`)
    so common Hinglish first-letter typos still resolve in Tier 1 R2 shards.
    """
    norm = re.sub(r"[^a-z]", "", normalize_lookup_key(word, lang="hinglish"))
    primary = compute_shard_key("hinglish", norm or word)
    candidates: List[str] = [primary]

    if norm:
        swapped_forms: List[str] = []
        rules = (
            ("ph", "f"),
            ("f", "ph"),
            ("kh", "k"),
            ("k", "kh"),
            ("z", "j"),
            ("j", "z"),
            ("q", "k"),
            ("k", "q"),
            ("w", "v"),
            ("v", "w"),
            ("sh", "s"),
            ("s", "sh"),
        )
        for src, dst in rules:
            if norm.startswith(src):
                swapped_forms.append(dst + norm[len(src):])
        for form in swapped_forms:
            key = compute_shard_key("hinglish", form)
            if key not in candidates:
                candidates.append(key)
            if len(candidates) >= 3:
                break

    return candidates[:3]


def encode_gzip_json_bytes(payload: Any) -> bytes:
    """Deterministic UTF-8 gzipped JSON (`mtime=0`) for stable SHA-256 checks."""
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return gzip.compress(raw, compresslevel=6, mtime=0)


def decode_r2_json_bytes(raw: Optional[bytes]) -> Dict[str, Any]:
    """
    Safely decodes either gzipped (`\\x1f\\x8b`) or plain UTF-8 JSON bytes
    regardless of boto3 vs. HTTP transport behavior.
    """
    if not raw:
        return {}
    data = bytes(raw)
    if len(data) >= 2 and data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    text = data.decode("utf-8-sig", errors="replace").strip()
    if not text:
        return {}
    parsed = json.loads(text)
    return parsed if isinstance(parsed, dict) else {}
