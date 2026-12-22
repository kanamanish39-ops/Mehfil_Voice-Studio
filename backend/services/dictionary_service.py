"""
Mehfil Voice Studio - 2-Tier Poetic Dictionary & Tri-Engine Pronunciation Sync (T2)
===================================================================================
- Tier 1 (< 50 ms): Instant lookup across `POETIC_PRONUNCIATION_SEED`, curated izafat
  rules, and `universal_phonetics` / `jay_memory`.
- Tier 2 (Gemini + Cache): On unseen words, calls Gemini via `get_gemini_model_chain()`
  using HTTP header `x-goog-api-key` (NEVER `?key=`) and caches JSON in Cloudflare R2
  or `DATA_DIR/dictionary_cache.json`.
- Tri-Engine Cross-Voice Sync: Builds strictly script-isolated user overrides:
    * `hi-IN`: Devanagari phonetic spelling (`<= 1` hyphen, zero IPA)
    * `ur-PK`: Urdu Nastaliq form ONLY (zero Devanagari/Latin bleed)
    * `en-IN`: Romanized phonetic Hinglish ONLY (zero Devanagari/Urdu bleed)
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
import unicodedata
from typing import Any, Dict, List, Optional

import requests

from backend.config import DATA_DIR
from backend.gemini_voice_coach import get_gemini_model_chain
from backend.poetic_pronunciation_seed import find_seed_entry
from backend.pronunciation_engine import CURATED_IZAFAT_RULES
from backend.services.security_logger import redact_sensitive_text

_log = logging.getLogger("mehfil.dictionary_service")

_DICT_CACHE_FILE = DATA_DIR / "dictionary_cache.json"
_GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


def _nfc(text: Any) -> str:
    return unicodedata.normalize("NFC", str(text or "")).strip()


def _detect_script(word: str) -> str:
    w = _nfc(word)
    if re.search(r"[\u0600-\u06FF]", w):
        return "urdu"
    if re.search(r"[\u0900-\u097F]", w):
        return "hindi"
    return "hinglish"


def _strip_excess_hyphens(text: str, max_hyphens: int = 1) -> str:
    s = _nfc(text)
    if not s or s.count("-") <= max_hyphens:
        return s
    parts = [p for p in s.split("-") if p]
    if len(parts) <= 1:
        return s.replace("-", "")
    if max_hyphens <= 0:
        return "".join(parts)
    # Keep single strongest hyphen join
    return f"{parts[0]}-{''.join(parts[1:])}"


def _sanitize_tri_forms(
    *,
    word: str,
    hi_form: str = "",
    ur_form: str = "",
    en_form: str = "",
) -> Dict[str, str]:
    """
    Produces strictly script-isolated forms across `hi-IN`, `ur-PK`, and `en-IN`
    with zero XML/IPA tags, <= 1 hyphen, and zero cross-script leakage.
    """
    src = _nfc(word)
    clean_hi = re.sub(r"<[^>]+>", "", _nfc(hi_form))
    clean_ur = re.sub(r"<[^>]+>", "", _nfc(ur_form))
    clean_en = re.sub(r"<[^>]+>", "", _nfc(en_form))

    # Strip non-target scripts strictly to prevent bleed
    if clean_hi and not re.search(r"[\u0900-\u097F]", clean_hi):
        clean_hi = ""
    if clean_ur and not re.search(r"[\u0600-\u06FF]", clean_ur):
        clean_ur = ""
    if clean_en:
        clean_en = re.sub(r"[\u0900-\u097F\u0600-\u06FF]", "", clean_en).strip()

    from backend.phonetic_trainer import compile_en_in_indian_romanizer
    from backend.script_sync import convert_poem_all_scripts

    if not clean_hi or not clean_ur:
        try:
            conv_src = clean_hi or src
            conv_src_script = "hindi" if clean_hi else None
            converted = convert_poem_all_scripts(conv_src, source_script=conv_src_script)
        except Exception:
            converted = {}
    else:
        converted = {}

    if not clean_hi:
        candidate = _nfc((converted or {}).get("hindi") or (src if _detect_script(src) == "hindi" else ""))
        if re.search(r"[\u0900-\u097F]", candidate):
            clean_hi = candidate

    if not clean_ur:
        candidate = _nfc((converted or {}).get("urdu") or (src if _detect_script(src) == "urdu" else ""))
        if re.search(r"[\u0600-\u06FF]", candidate):
            clean_ur = candidate

    if not clean_en:
        try:
            roman = _nfc(compile_en_in_indian_romanizer(clean_hi or src))
            clean_en = re.sub(r"[\u0900-\u097F\u0600-\u06FF]", "", roman).strip()
        except Exception:
            clean_en = ""
        if not clean_en and _detect_script(src) == "hinglish":
            clean_en = src.lower()

    clean_hi = _strip_excess_hyphens(clean_hi, max_hyphens=1)
    clean_ur = _strip_excess_hyphens(clean_ur, max_hyphens=1)
    clean_en = _strip_excess_hyphens(clean_en, max_hyphens=1)

    return {
        "hi-IN": clean_hi,
        "ur-PK": clean_ur,
        "en-IN": clean_en,
    }


def _read_local_dict_cache() -> Dict[str, Any]:
    if _DICT_CACHE_FILE.is_file():
        try:
            data = json.loads(_DICT_CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def _write_local_dict_cache(cache_key: str, entry: Dict[str, Any]) -> None:
    try:
        from backend.universal_phonetics import _atomic_write_json, get_path_lock
        with get_path_lock(_DICT_CACHE_FILE):
            doc = _read_local_dict_cache()
            doc[cache_key] = entry
            if len(doc) > 600:
                oldest = sorted(doc.keys())[:-500]
                for k in oldest:
                    doc.pop(k, None)
            _atomic_write_json(_DICT_CACHE_FILE, doc)
    except Exception:
        pass


def _lookup_tier1_local(clean_word: str) -> Optional[Dict[str, Any]]:
    seed = find_seed_entry(clean_word)
    if seed:
        hi = _nfc(seed.get("displayHindi") or seed.get("hindi") or clean_word)
        spoken_hi = _nfc(seed.get("spokenHindi") or hi)
        ur = _nfc(seed.get("urdu") or "")
        en = _nfc(seed.get("hinglish") or "")
        forms = _sanitize_tri_forms(word=clean_word, hi_form=spoken_hi or hi, ur_form=ur, en_form=en)
        return {
            "word": clean_word,
            "tier": "tier1_local",
            "found": True,
            "hindi": hi,
            "spokenHindi": forms["hi-IN"] or spoken_hi or hi,
            "urdu": forms["ur-PK"] or ur,
            "hinglish": forms["en-IN"] or en,
            "meaning": str(seed.get("meaning") or seed.get("note") or "Poetic / literary Hindustani form").strip(),
            "category": str(seed.get("category") or "poetic"),
            "engine_forms": forms,
        }

    low = clean_word.lower()
    for iz in CURATED_IZAFAT_RULES:
        m = _nfc(iz.get("match") or "")
        sp = _nfc(iz.get("spokenHindi") or "")
        if m == clean_word or m.lower() == low or sp == clean_word:
            forms = _sanitize_tri_forms(word=clean_word, hi_form=sp)
            return {
                "word": clean_word,
                "tier": "tier1_local",
                "found": True,
                "hindi": m or sp,
                "spokenHindi": forms["hi-IN"] or sp,
                "urdu": forms["ur-PK"],
                "hinglish": forms["en-IN"],
                "meaning": "Poetic izafat compound (smooth ezafe linking)",
                "category": "izafat",
                "engine_forms": forms,
            }

    from backend.universal_phonetics import load_all_pronunciation_fixes
    global_fixes = load_all_pronunciation_fixes()
    if clean_word in global_fixes:
        sp = _nfc(global_fixes[clean_word])
        forms = _sanitize_tri_forms(word=clean_word, hi_form=sp if _detect_script(sp) == "hindi" else "", ur_form=sp if _detect_script(sp) == "urdu" else "", en_form=sp if _detect_script(sp) == "hinglish" else "")
        return {
            "word": clean_word,
            "tier": "tier1_local",
            "found": True,
            "hindi": clean_word if _detect_script(clean_word) == "hindi" else forms["hi-IN"],
            "spokenHindi": forms["hi-IN"],
            "urdu": forms["ur-PK"],
            "hinglish": forms["en-IN"],
            "meaning": "Verified studio talaffuz entry",
            "category": "talaffuz",
            "engine_forms": forms,
        }
    return None


def _lookup_tier2_gemini(clean_word: str, *, context_line: str = "") -> Optional[Dict[str, Any]]:
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        return None

    prompt = (
        f"You are an authoritative Hindi/Urdu literary lexicographer & pronunciation coach.\n"
        f"For the word `{clean_word}`"
        + (f" (in poetic context: `{_nfc(context_line)[:120]}`)" if context_line else "")
        + ", return strictly valid JSON with these exact keys:\n"
        '{"hindi": "standard Devanagari with proper nuqta/chandrabindu", '
        '"spokenHindi": "natural phonetic Devanagari for TTS (halant schwa deletion if needed, max 1 hyphen)", '
        '"urdu": "standard Urdu Nastaliq script", '
        '"hinglish": "clean phonetic Latin Romanization (max 1 hyphen)", '
        '"meaning": "concise 4-10 word English meaning & poetic usage note"}'
    )
    payload = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.15,
            "maxOutputTokens": 260,
            "responseMimeType": "application/json",
        },
    }

    for model_name in get_gemini_model_chain():
        url = f"{_GEMINI_API_BASE}/{model_name}:generateContent"
        try:
            resp = requests.post(
                url,
                headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
                json=payload,
                timeout=8.5,
            )
            if resp.status_code != 200:
                continue
            body = resp.json()
            cands = body.get("candidates") or []
            if not cands:
                continue
            parts = ((cands[0].get("content") or {}).get("parts") or [])
            raw_txt = "".join(str(p.get("text") or "") for p in parts).strip()
            if not raw_txt:
                continue
            parsed = json.loads(raw_txt)
            if not isinstance(parsed, dict):
                continue
            forms = _sanitize_tri_forms(
                word=clean_word,
                hi_form=str(parsed.get("spokenHindi") or parsed.get("hindi") or ""),
                ur_form=str(parsed.get("urdu") or ""),
                en_form=str(parsed.get("hinglish") or ""),
            )
            return {
                "word": clean_word,
                "tier": "tier2_gemini",
                "found": True,
                "hindi": _nfc(parsed.get("hindi") or forms["hi-IN"] or clean_word),
                "spokenHindi": forms["hi-IN"] or _nfc(parsed.get("hindi") or clean_word),
                "urdu": forms["ur-PK"],
                "hinglish": forms["en-IN"],
                "meaning": str(parsed.get("meaning") or "Gemini-verified poetic Hindustani word").strip()[:120],
                "category": "gemini_lexicon",
                "engine_forms": forms,
                "model": model_name,
            }
        except Exception as exc:
            _log.debug("Tier-2 dictionary lookup skipped (%s): %s", model_name, redact_sensitive_text(str(exc)))
    return None


def _finalize_lookup_payload(res: Dict[str, Any], requested_script: str = "auto") -> Dict[str, Any]:
    ef = dict(res.get("engine_forms") or {})
    sc_low = str(requested_script or "auto").strip().lower()
    if "urdu" in sc_low or sc_low.startswith("ur"):
        script_code = "ur-PK"
        canonical = str(ef.get("ur-PK") or res.get("urdu") or res.get("word") or "")
    elif "hinglish" in sc_low or "english" in sc_low or sc_low.startswith("en"):
        script_code = "en-IN"
        canonical = str(ef.get("en-IN") or res.get("hinglish") or res.get("word") or "")
    elif "hindi" in sc_low or sc_low.startswith("hi"):
        script_code = "hi-IN"
        canonical = str(res.get("hindi") or res.get("spokenHindi") or ef.get("hi-IN") or res.get("word") or "")
    else:
        det = _detect_script(res.get("word") or "")
        if det == "urdu":
            script_code = "ur-PK"
            canonical = str(ef.get("ur-PK") or res.get("urdu") or res.get("word") or "")
        elif det == "hinglish":
            script_code = "en-IN"
            canonical = str(ef.get("en-IN") or res.get("hinglish") or res.get("word") or "")
        else:
            script_code = "hi-IN"
            canonical = str(res.get("hindi") or res.get("spokenHindi") or ef.get("hi-IN") or res.get("word") or "")

    variants: List[str] = []
    for cand in (canonical, res.get("hindi"), res.get("spokenHindi"), ef.get("hi-IN"), ef.get("ur-PK"), ef.get("en-IN")):
        c = _nfc(cand)
        if c and c not in variants:
            variants.append(c)

    out = dict(res)
    out["success"] = True
    out["script"] = script_code
    out["canonical"] = canonical
    out["overrides"] = ef
    out["variants"] = variants
    return out


def lookup_dictionary_word(
    word: str,
    *,
    script: str = "auto",
    context_line: str = "",
    allow_gemini: bool = True,
) -> Dict[str, Any]:
    """
    2-Tier fast dictionary lookup:
      - Tier 1: Local dictionary / seed / curated izafat (< 50 ms).
      - Tier 2: R2/JSON-cached Gemini lookup for unseen poetic terms.
    Always degrades deterministically if Gemini is absent or offline.
    """
    clean_word = _nfc(word).strip("।॥,.?!;:—–\"'()،؛۔؟ ")
    if not clean_word:
        raise ValueError("Word is required for dictionary lookup.")

    t1 = _lookup_tier1_local(clean_word)
    if t1:
        return _finalize_lookup_payload(t1, script)

    cache_key = hashlib.sha256(clean_word.lower().encode("utf-8")).hexdigest()[:24]
    local_cache = _read_local_dict_cache()
    if cache_key in local_cache and isinstance(local_cache[cache_key], dict):
        cached_entry = dict(local_cache[cache_key])
        cached_entry["tier"] = "tier2_cached"
        return _finalize_lookup_payload(cached_entry, script)

    r2_key = f"cache/shared/dictionary/{cache_key}.json"
    try:
        from backend.services.r2_audio_cache import r2_cache_get_json, r2_cache_put_json
        from backend.services.r2_storage import is_r2_configured
        if is_r2_configured():
            r2_hit = r2_cache_get_json(r2_key)
            if isinstance(r2_hit, dict) and r2_hit.get("word"):
                r2_hit["tier"] = "tier2_r2_cached"
                _write_local_dict_cache(cache_key, r2_hit)
                return _finalize_lookup_payload(r2_hit, script)
    except Exception:
        r2_hit = None

    if allow_gemini:
        t2 = _lookup_tier2_gemini(clean_word, context_line=context_line)
        if t2:
            _write_local_dict_cache(cache_key, t2)
            try:
                from backend.services.r2_audio_cache import r2_cache_put_json
                from backend.services.r2_storage import is_r2_configured
                if is_r2_configured():
                    r2_cache_put_json(r2_key, t2)
            except Exception:
                pass
            return _finalize_lookup_payload(t2, script)

    # Deterministic fallback across all 3 scripts
    forms = _sanitize_tri_forms(word=clean_word)
    return _finalize_lookup_payload(
        {
            "word": clean_word,
            "tier": "deterministic_fallback",
            "found": False,
            "hindi": forms["hi-IN"] or clean_word,
            "spokenHindi": forms["hi-IN"] or clean_word,
            "urdu": forms["ur-PK"],
            "hinglish": forms["en-IN"],
            "meaning": "Cross-script transliterated pronunciation",
            "category": "custom",
            "engine_forms": forms,
        },
        script,
    )


def build_tri_engine_sync_entry(
    *,
    word: str,
    chosen_word: Optional[str] = None,
    canonical: Optional[str] = None,
    script: str = "auto",
    overrides: Optional[Dict[str, str]] = None,
    hi_form: str = "",
    ur_form: str = "",
    en_form: str = "",
    meaning: str = "",
) -> Dict[str, Any]:
    """
    Constructs a strictly script-isolated user-scoped override record covering all
    3 active engine groups (`hi-IN`, `ur-PK`, `en-IN`) without mutating locked globals.
    """
    ov_map = overrides if isinstance(overrides, dict) else {}
    chosen_eff = canonical or chosen_word
    primary = _nfc(chosen_eff or word).strip("।॥,.?!;:—–\"'()،؛۔؟ ")
    raw_src = _nfc(word).strip("।॥,.?!;:—–\"'()،؛۔؟ ")
    target_word = primary or raw_src
    if not target_word:
        raise ValueError("Word cannot be empty.")

    # Seed from Tier-1 if caller didn't supply explicit script variants
    seed_hi, seed_ur, seed_en, seed_meaning = "", "", "", ""
    t1 = _lookup_tier1_local(target_word) or (_lookup_tier1_local(raw_src) if raw_src and raw_src != target_word else None)
    if t1:
        ef = t1.get("engine_forms") or {}
        seed_hi = ef.get("hi-IN") or t1.get("spokenHindi") or ""
        seed_ur = ef.get("ur-PK") or t1.get("urdu") or ""
        seed_en = ef.get("en-IN") or t1.get("hinglish") or ""
        seed_meaning = t1.get("meaning") or ""

    req_hi = _nfc(hi_form or ov_map.get("hi-IN") or "")
    req_ur = _nfc(ur_form or ov_map.get("ur-PK") or "")
    req_en = _nfc(en_form or ov_map.get("en-IN") or "")

    forms = _sanitize_tri_forms(
        word=target_word,
        hi_form=req_hi or (target_word if _detect_script(target_word) == "hindi" else seed_hi),
        ur_form=req_ur or (target_word if _detect_script(target_word) == "urdu" else seed_ur),
        en_form=req_en or (target_word if _detect_script(target_word) == "hinglish" else seed_en),
    )

    aliases: List[str] = []
    for a in (raw_src, target_word, seed_hi, seed_ur, seed_en, forms["hi-IN"], forms["ur-PK"], forms["en-IN"]):
        ac = _nfc(a)
        if ac and ac != target_word and ac not in aliases:
            aliases.append(ac)

    return {
        "word": target_word,
        "hindi": forms["hi-IN"] or target_word,
        "spoken": forms["hi-IN"] or target_word,
        "spokenHindi": forms["hi-IN"] or target_word,
        "urdu": forms["ur-PK"],
        "hinglish": forms["en-IN"],
        "aliases": aliases,
        "meaning": (meaning or seed_meaning or "").strip()[:120],
        "engine_forms": forms,
        "perEngineOverrides": {
            "hi-IN": forms["hi-IN"],
            "ur-PK": forms["ur-PK"],
            "en-IN": forms["en-IN"],
        },
        "updated_at": int(time.time()),
    }
