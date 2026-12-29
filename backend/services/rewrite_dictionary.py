"""
Mehfil Voice Studio - 4-Tier Zero-Waste Multi-Language Rewrite & Pronunciation Engine
===================================================================================
Replaces automatic Gemini burning with an error-proof waterfall:
  - Tier 0 (0 quota, <5 ms): Caller's user-scoped pronunciation store + owner store + locked fixes.
  - Tier 1 (0 quota, <50 ms warm): Uploaded shared-shard R2 dictionary (`dict/{lang}/...`)
            + owner custom overlay (`dict/custom/owner_overlay.json`) with pure-Python fuzzy/phonetic matching.
  - Tier 2A (0 paid quota, miss-only): Keyless Datamuse (en) + FreeDictionaryAPI (hi/ur/en).
  - Tier 2B (explicit click only): Shared R2 AI cache (`dict/ai_cache/{sha256}.json`) -> Gemini
            (`X-Goog-Api-Key` header, never `?key=`), capped at 15/day for non-owners.
  - Tier 3 (scoped write-back): Saves strictly user-scoped for regular users; owners may
            additionally promote to shared owner overlay + global pronunciation_store (never locked JSON).
"""

from __future__ import annotations

from collections import OrderedDict
import csv
from datetime import datetime, timezone
import difflib
import hashlib
import io
import json
import logging
import os
import re
import threading
import time
import unicodedata
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

import requests

from backend.config import DATA_DIR, IS_READONLY_FS
from backend.gemini_voice_coach import get_gemini_model_chain
from backend.pronunciation_store import normalize_store_locale
from backend.services.dict_sharding import (
    AI_CACHE_PREFIX,
    DICT_MANIFEST_KEY,
    OWNER_OVERLAY_KEY,
    SUPPORTED_DICT_LANGS,
    clean_display_word,
    compute_shard_key,
    decode_r2_json_bytes,
    detect_script,
    normalize_lookup_key,
    phonetic_hinglish_shard_candidates,
    strip_hindi_nuqta,
    strip_urdu_aerab,
)
from backend.services.phonetic_guard import (
    is_cross_homograph_pair,
    is_protected_plain_homograph,
    normalize_devanagari_for_tts,
)
from backend.services.security_logger import redact_sensitive_text

_log = logging.getLogger("mehfil.rewrite_dictionary")

_GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
_SHARD_CACHE_MAX = 48
_SHARD_CACHE_TTL_SEC = 600.0
_META_CACHE_TTL_SEC = 60.0
_MAX_UPLOAD_BYTES = 2 * 1024 * 1024
MAX_USER_GEMINI_RESOLVES_PER_DAY = 15

_DEV_RE = re.compile(r"[\u0900-\u097F]")
_UR_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")
_IPA_ARTIFACT_RE = re.compile(r"(<[^>]+>|/[^\s/]{2,}/|\[[^\]]{2,}\]|[əɑːʃʒʔʕɡŋʈɖɾɲɪʊɛɔæˈˌʰʲ])")

_CACHE_LOCK = threading.RLock()
_SHARD_LRU: "OrderedDict[str, Tuple[float, Dict[str, Any]]]" = OrderedDict()
_OVERLAY_CACHE: Optional[Tuple[float, Dict[str, Any]]] = None
_MANIFEST_CACHE: Optional[Tuple[float, Dict[str, Any]]] = None
_LOCAL_QUOTA_PATH = DATA_DIR / "rewrite_ai_quota.json"


class RewriteQuotaError(RuntimeError):
    """Raised when non-owner user exhausts daily capped AI resolve allowance."""


class RewriteUnavailableError(RuntimeError):
    """Raised cleanly when GEMINI_API_KEY is unset for explicit AI fallback."""


def _nfc(val: Any) -> str:
    return unicodedata.normalize("NFC", str(val or "")).strip()


def _sanitize_ipa(ipa: Any) -> str:
    clean = _nfc(ipa).strip("/[] ")
    if not clean or "<" in clean or ">" in clean:
        return ""
    return clean[:160]


def _strip_hyphens_limit(text: str, max_hyphens: int = 1) -> str:
    s = _nfc(text)
    if not s or s.count("-") <= max_hyphens:
        return s
    parts = [p for p in s.split("-") if p]
    if len(parts) <= 1:
        return s.replace("-", "")
    if max_hyphens <= 0:
        return "".join(parts)
    return f"{parts[0]}-{''.join(parts[1:])}"


def _has_ipa_or_xml(text: str) -> bool:
    return bool(_IPA_ARTIFACT_RE.search(_nfc(text)))


def _resolve_target_lang(requested_script: Optional[str], word: str) -> str:
    sc = str(requested_script or "auto").strip().lower()
    if sc in ("hi", "hindi", "hi-in"):
        return "hi"
    if sc in ("ur", "urdu", "ur-pk", "ur-in"):
        return "ur"
    if sc in ("en", "english", "en-in", "en-uk", "en-us"):
        return "en"
    if sc in ("hinglish", "rom", "roman", "latin"):
        return "hinglish"
    det = detect_script(word)
    if det == "hi":
        return "hi"
    if det == "ur":
        return "ur"
    return "hinglish"


def _resolve_urdu_primary_display(
    clean_word: str,
    disp: str,
    spoken_ur: str = "",
    alt: str = "",
) -> Tuple[str, str]:
    """
    Ensures Urdu (`ur`) lookups always keep Urdu Perso-Arabic script as the primary
    `display_word`, demoting any Devanagari counterpart strictly into `alt_script`.
    """
    clean_disp = clean_display_word(disp)
    if _UR_RE.search(clean_disp):
        return clean_disp, _nfc(alt)

    alt_script_out = clean_disp if (_DEV_RE.search(clean_disp) or re.search(r"[A-Za-z]", clean_disp)) else _nfc(alt)
    ur_cand = _nfc(alt) if _UR_RE.search(alt) else _nfc(spoken_ur)
    if ur_cand:
        if _UR_RE.search(clean_word) and strip_urdu_aerab(clean_word) == strip_urdu_aerab(ur_cand):
            return clean_display_word(clean_word), alt_script_out
        return clean_display_word(strip_urdu_aerab(ur_cand)) or ur_cand, alt_script_out
    if _UR_RE.search(clean_word):
        return clean_display_word(clean_word), alt_script_out
    return clean_disp, _nfc(alt)


def _sanitize_spoken_triple(
    *,
    display_word: str,
    target_lang: str,
    spoken_hi: str = "",
    spoken_ur: str = "",
    spoken_en: str = "",
    rom: str = "",
    alt: str = "",
) -> Tuple[str, str, str]:
    from backend.services.dictionary_service import _sanitize_tri_forms

    disp = clean_display_word(display_word)
    raw_hi = _nfc(spoken_hi)
    raw_ur = _nfc(spoken_ur)
    raw_en = _nfc(spoken_en)

    if _has_ipa_or_xml(raw_hi) or _UR_RE.search(raw_hi):
        raw_hi = ""
    if _has_ipa_or_xml(raw_ur) or _DEV_RE.search(raw_ur) or re.search(r"[A-Za-z]", raw_ur):
        raw_ur = ""
    if _has_ipa_or_xml(raw_en) or _DEV_RE.search(raw_en) or _UR_RE.search(raw_en):
        raw_en = ""

    if not raw_hi and _DEV_RE.search(disp):
        raw_hi = disp
    elif not raw_hi and _DEV_RE.search(alt):
        raw_hi = alt

    if not raw_ur and _UR_RE.search(disp):
        raw_ur = disp
    elif not raw_ur and _UR_RE.search(alt):
        raw_ur = alt

    if not raw_en:
        if target_lang in ("en", "hinglish") and not _DEV_RE.search(disp) and not _UR_RE.search(disp):
            raw_en = disp
        elif rom and not _DEV_RE.search(rom) and not _UR_RE.search(rom):
            raw_en = rom

    forms = _sanitize_tri_forms(
        word=disp or raw_hi or raw_ur or raw_en,
        hi_form=raw_hi,
        ur_form=raw_ur,
        en_form=raw_en,
    )
    out_hi = _strip_hyphens_limit(forms.get("hi-IN") or "", 1)
    out_ur = _nfc(forms.get("ur-PK") or "")
    out_en = _strip_hyphens_limit(forms.get("en-IN") or "", 1)

    if _has_ipa_or_xml(out_hi) or _UR_RE.search(out_hi):
        out_hi = disp if _DEV_RE.search(disp) else ""
    if _has_ipa_or_xml(out_ur) or _DEV_RE.search(out_ur) or re.search(r"[A-Za-z]", out_ur):
        out_ur = disp if _UR_RE.search(disp) else ""
    if _has_ipa_or_xml(out_en) or _DEV_RE.search(out_en) or _UR_RE.search(out_en):
        out_en = disp if not _DEV_RE.search(disp) and not _UR_RE.search(disp) else ""

    return out_hi, out_ur, out_en


def _pick_spoken_for_lang(
    target_lang: str,
    display_word: str,
    spoken_hi: str,
    spoken_ur: str,
    spoken_en: str,
) -> str:
    if target_lang == "ur":
        return spoken_ur or display_word
    if target_lang in ("en", "hinglish"):
        return spoken_en or display_word
    return spoken_hi or display_word


def invalidate_rewrite_caches() -> None:
    """Clears decoded R2 shard, owner overlay, and manifest LRU caches."""
    global _OVERLAY_CACHE, _MANIFEST_CACHE
    with _CACHE_LOCK:
        _SHARD_LRU.clear()
        _OVERLAY_CACHE = None
        _MANIFEST_CACHE = None


def _get_r2_json_raw(key: str, *, timeout: Tuple[float, float] = (1.5, 4.0)) -> Tuple[bool, Dict[str, Any]]:
    """Returns `(found_bool, decoded_dict)` safely from R2 without throwing."""
    from backend.services.r2_storage import download_media_bytes_by_key, is_r2_configured

    if not is_r2_configured():
        return False, {}
    try:
        raw = download_media_bytes_by_key(key, timeout=timeout)
        if not raw:
            return False, {}
        return True, decode_r2_json_bytes(raw)
    except FileNotFoundError:
        return False, {}
    except Exception as exc:
        _log.debug("R2 dictionary fetch skipped (%s): %s", key, redact_sensitive_text(exc))
        return False, {}


def _get_manifest_cached(*, force_refresh: bool = False) -> Tuple[bool, Dict[str, Any]]:
    global _MANIFEST_CACHE
    now = time.time()
    if not force_refresh:
        with _CACHE_LOCK:
            if _MANIFEST_CACHE is not None and (now - _MANIFEST_CACHE[0]) < _META_CACHE_TTL_SEC:
                doc = _MANIFEST_CACHE[1]
                return bool(doc and isinstance(doc.get("shards"), dict) or doc.get("total_words") is not None), doc
    found, doc = _get_r2_json_raw(DICT_MANIFEST_KEY, timeout=(1.5, 3.5))
    with _CACHE_LOCK:
        _MANIFEST_CACHE = (now, doc if found else {})
    return bool(found and doc), doc if found else {}


def _get_owner_overlay_cached(*, force_refresh: bool = False) -> Dict[str, Any]:
    global _OVERLAY_CACHE
    now = time.time()
    if not force_refresh:
        with _CACHE_LOCK:
            if _OVERLAY_CACHE is not None and (now - _OVERLAY_CACHE[0]) < _META_CACHE_TTL_SEC:
                return _OVERLAY_CACHE[1]
    found, doc = _get_r2_json_raw(OWNER_OVERLAY_KEY, timeout=(1.5, 3.5))
    out = doc if (found and isinstance(doc, dict)) else {"version": 1, "entries": {}}
    if not isinstance(out.get("entries"), dict):
        out["entries"] = {}
    with _CACHE_LOCK:
        _OVERLAY_CACHE = (now, out)
    return out


def _get_shard_cached(shard_key: str) -> Dict[str, Any]:
    now = time.time()
    with _CACHE_LOCK:
        cached = _SHARD_LRU.get(shard_key)
        if cached is not None and (now - cached[0]) < _SHARD_CACHE_TTL_SEC:
            _SHARD_LRU.move_to_end(shard_key)
            return cached[1]

    found, shard_doc = _get_r2_json_raw(shard_key, timeout=(2.0, 5.0))
    doc = shard_doc if found else {}
    with _CACHE_LOCK:
        _SHARD_LRU[shard_key] = (now, doc)
        _SHARD_LRU.move_to_end(shard_key)
        while len(_SHARD_LRU) > _SHARD_CACHE_MAX:
            _SHARD_LRU.popitem(last=False)
    return doc


def _vowel_fold_key(norm_key: str) -> str:
    """Folds common transliteration vowel-length variations (`aa`->`a`, `ee`->`i`, `oo`->`u`)."""
    s = str(norm_key or "")
    if re.search(r"[a-z]", s):
        s = s.replace("aa", "a").replace("ee", "i").replace("oo", "u").replace("uu", "u").replace("ii", "i")
        s = re.sub(r"([bcdfghjklmnpqrstvwxyz])\1+", r"\1", s)
    return s


def _bounded_levenshtein(a: str, b: str, max_dist: int = 2) -> int:
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if abs(la - lb) > max_dist:
        return max_dist + 1
    if la == 0 or lb == 0:
        return max(la, lb)
    prev = list(range(lb + 1))
    for i, ca in enumerate(a, 1):
        curr = [i] + [max_dist + 1] * lb
        row_min = curr[0]
        lo = max(1, i - max_dist)
        hi = min(lb, i + max_dist)
        for j in range(lo, hi + 1):
            cost = 0 if ca == b[j - 1] else 1
            val = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
            curr[j] = val
            if val < row_min:
                row_min = val
        if row_min > max_dist:
            return max_dist + 1
        prev = curr
    return prev[lb]


def _overlay_key(lang: str, norm_key: str) -> str:
    """Canonical owner_overlay.json key format (`lang:norm_key`, never legacy `|`)."""
    return f"{lang}:{norm_key}"


def _format_candidate(
    *,
    display_word: str,
    target_lang: str,
    entry_lang: str,
    source: str,
    source_label: str,
    ipa: str = "",
    meaning: str = "",
    spoken_hi: str = "",
    spoken_ur: str = "",
    spoken_en: str = "",
    alt: str = "",
    alt_script: str = "",
    rom: str = "",
) -> Dict[str, Any]:
    disp = clean_display_word(display_word)
    clean_ipa = _sanitize_ipa(ipa)
    sp_hi, sp_ur, sp_en = _sanitize_spoken_triple(
        display_word=disp,
        target_lang=entry_lang,
        spoken_hi=spoken_hi,
        spoken_ur=spoken_ur,
        spoken_en=spoken_en,
        rom=rom,
        alt=alt,
    )
    active_spoken = _pick_spoken_for_lang(target_lang, disp, sp_hi, sp_ur, sp_en)
    cue = _nfc(meaning)[:80]
    alt_val = _nfc(alt_script or alt)
    return {
        "display_word": disp,
        "ipa": clean_ipa,
        "spoken_hi": sp_hi,
        "spoken_ur": sp_ur,
        "spoken_en": sp_en,
        "spoken_override": active_spoken,
        "meaning": cue,
        "meaning_cue": cue,
        "alt": _nfc(alt),
        "alt_script": alt_val,
        "rom": _nfc(rom),
        "lang": entry_lang,
        "source": source,
        "source_label": source_label,
        "overrides": {
            "hi-IN": sp_hi,
            "ur-PK": sp_ur,
            "en-IN": sp_en,
        },
    }


def _lookup_tier0_trained_store(
    clean_word: str,
    target_lang: str,
    *,
    user_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Tier 0 (`0` quota, `<5 ms`):
      1. Global owner `pronunciation_store` (so fresh Word Fixer saves win over stale client syncs)
      2. Caller's user-scoped overrides (`get_user_dictionary_syncs(user_id)`)
      3. Locked `data/pronunciation_fixes.json` + strong curated poetic bank
    """
    q_norm = normalize_lookup_key(clean_word, target_lang)
    results: List[Dict[str, Any]] = []
    seen_disp: set[str] = set()

    def _add(cand: Dict[str, Any]) -> None:
        d = cand.get("display_word") or ""
        k = d.lower()
        if not d or k in seen_disp:
            return
        seen_disp.add(k)
        results.append(cand)

    store_cand_ts = -1
    store_cand_obj: Optional[Dict[str, Any]] = None
    try:
        from backend.pronunciation_store import load_store_entries

        store_doc = load_store_entries()
        loc_pref = {
            "hi": ("hi-IN", "en-IN", "ur-IN"),
            "ur": ("ur-IN", "hi-IN", "en-IN"),
            "en": ("en-IN", "hi-IN", "ur-IN"),
            "hinglish": ("en-IN", "hi-IN", "ur-IN"),
        }.get(target_lang, ("hi-IN", "ur-IN", "en-IN"))

        matched_by_loc: Dict[str, Dict[str, Any]] = {}
        matched_word = ""
        for loc in loc_pref:
            bucket = store_doc.get(loc) or {}
            for s_key, s_entry in bucket.items():
                w_cand = str((s_entry or {}).get("word") or s_key)
                if normalize_lookup_key(w_cand, target_lang) == q_norm and not is_cross_homograph_pair(clean_word, w_cand):
                    matched_by_loc[loc] = s_entry
                    if not matched_word:
                        matched_word = w_cand
                    break
        if matched_by_loc:
            prim = matched_by_loc.get(loc_pref[0]) or next(iter(matched_by_loc.values()))
            store_cand_ts = int(prim.get("updated_at") or 0)
            prim_disp = str(prim.get("word") or matched_word or clean_word)
            sp_hi_v = str((matched_by_loc.get("hi-IN") or {}).get("respelling") or prim.get("spoken_hi") or "")
            sp_ur_v = str((matched_by_loc.get("ur-IN") or {}).get("respelling") or prim.get("spoken_ur") or "")
            sp_en_v = str((matched_by_loc.get("en-IN") or {}).get("respelling") or prim.get("spoken_en") or "")
            alt_v = ""
            if target_lang == "ur":
                prim_disp, alt_v = _resolve_urdu_primary_display(clean_word, prim_disp, sp_ur_v, "")
            store_cand_obj = _format_candidate(
                display_word=prim_disp,
                target_lang=target_lang,
                entry_lang=target_lang,
                source="trained_tts",
                source_label="Saved",
                ipa=str(prim.get("ipa") or ""),
                meaning=str(prim.get("notes") or "Saved studio TTS rule"),
                spoken_hi=sp_hi_v,
                spoken_ur=sp_ur_v,
                spoken_en=sp_en_v,
                alt=alt_v,
                alt_script=alt_v,
            )
    except Exception as exc:
        _log.debug("Tier-0 global store check skipped: %s", redact_sensitive_text(exc))

    user_cand_ts = -1
    user_cands: List[Dict[str, Any]] = []
    if user_id:
        try:
            from backend.services.supabase_service import get_user_dictionary_syncs

            sync_map = get_user_dictionary_syncs(user_id)
            for k, entry in sync_map.items():
                if not isinstance(entry, dict):
                    continue
                cand_keys = [
                    str(k),
                    str(entry.get("word") or ""),
                    str(entry.get("display_word") or ""),
                    str(entry.get("hindi") or ""),
                    *[str(a) for a in (entry.get("aliases") or [])],
                ]
                disp = str(entry.get("display_word") or entry.get("word") or entry.get("hindi") or clean_word).strip()
                if any(normalize_lookup_key(ck, target_lang) == q_norm for ck in cand_keys if ck) and not is_cross_homograph_pair(clean_word, disp):
                    sp_hi_v = str(entry.get("spoken_hi") or entry.get("spokenHindi") or "")
                    sp_ur_v = str(entry.get("spoken_ur") or entry.get("urdu") or "")
                    sp_en_v = str(entry.get("spoken_en") or entry.get("hinglish") or "")
                    alt_v = ""
                    if target_lang == "ur":
                        disp, alt_v = _resolve_urdu_primary_display(clean_word, disp, sp_ur_v, "")
                    user_cand_ts = max(user_cand_ts, int(entry.get("updated_at") or 0))
                    user_cands.append(
                        _format_candidate(
                            display_word=disp,
                            target_lang=target_lang,
                            entry_lang=str(entry.get("lang") or target_lang),
                            source="trained_tts",
                            source_label="Saved",
                            ipa=str(entry.get("ipa") or ""),
                            meaning=str(entry.get("meaning") or entry.get("meaning_cue") or ""),
                            spoken_hi=sp_hi_v,
                            spoken_ur=sp_ur_v,
                            spoken_en=sp_en_v,
                            alt=alt_v,
                            alt_script=alt_v,
                        )
                    )
        except Exception as exc:
            _log.debug("Tier-0 user store check skipped: %s", redact_sensitive_text(exc))

    if user_cand_ts > store_cand_ts:
        for uc in user_cands:
            _add(uc)
        if store_cand_obj:
            _add(store_cand_obj)
    else:
        if store_cand_obj:
            _add(store_cand_obj)
        for uc in user_cands:
            _add(uc)

    # 3. Locked data/pronunciation_fixes.json + curated poetic lexicon
    try:
        from backend.services.dictionary_service import _lookup_tier1_local

        t1 = _lookup_tier1_local(clean_word)
        if t1 and t1.get("found"):
            raw_disp = str(t1.get("display_word") or clean_word)
            sp_hi_v = str(t1.get("spoken_hi") or t1.get("spokenHindi") or "")
            sp_ur_v = str(t1.get("spoken_ur") or t1.get("urdu") or "")
            sp_en_v = str(t1.get("spoken_en") or t1.get("hinglish") or "")
            cue_v = str(t1.get("meaning_cue") or t1.get("meaning") or "")
            ipa_v = str(t1.get("ipa") or "")
            alt_v = ""
            if target_lang == "ur":
                raw_disp, alt_v = _resolve_urdu_primary_display(clean_word, raw_disp, sp_ur_v, "")
                # Pull verified IPA from R2 dict/ur shard when available (0 external HTTP requests)
                if not ipa_v:
                    try:
                        ur_doc = _get_shard_cached(compute_shard_key("ur", raw_disp))
                        for rec in ur_doc.get(normalize_lookup_key(raw_disp, "ur"), []):
                            if isinstance(rec, dict) and rec.get("ipa"):
                                ipa_v = str(rec.get("ipa") or "")
                                break
                    except Exception:
                        pass
            elif target_lang == "hinglish" and sp_ur_v:
                alt_v = clean_display_word(strip_urdu_aerab(sp_ur_v)) or _nfc(sp_ur_v)
            _add(
                _format_candidate(
                    display_word=raw_disp,
                    target_lang=target_lang,
                    entry_lang=target_lang,
                    source="trained_tts",
                    source_label="Saved",
                    ipa=ipa_v,
                    meaning=cue_v,
                    spoken_hi=sp_hi_v,
                    spoken_ur=sp_ur_v,
                    spoken_en=sp_en_v,
                    alt=alt_v,
                    alt_script=alt_v,
                )
            )
            if target_lang == "hinglish" and sp_ur_v:
                ur_disp = clean_display_word(strip_urdu_aerab(sp_ur_v)) or _nfc(sp_ur_v)
                if ur_disp and ur_disp.lower() != raw_disp.lower():
                    _add(
                        _format_candidate(
                            display_word=ur_disp,
                            target_lang=target_lang,
                            entry_lang="ur",
                            source="trained_tts",
                            source_label="Saved",
                            ipa=ipa_v,
                            meaning=cue_v,
                            spoken_hi=sp_hi_v,
                            spoken_ur=sp_ur_v,
                            spoken_en=sp_en_v,
                            alt=raw_disp,
                            alt_script=raw_disp,
                        )
                    )
    except Exception as exc:
        _log.debug("Tier-0 curated bank check skipped: %s", redact_sensitive_text(exc))

    return results[:5]


def _lookup_tier1_r2(clean_word: str, target_lang: str, *, requested_script: str = "auto") -> Tuple[List[Dict[str, Any]], bool]:
    """
    Tier 1 (`0` quota, `<50 ms` warm):
      - Checks R2 `dict/custom/owner_overlay.json` + matching R2 shard(s):
        * `hi` / `ur`: matching single shard
        * Latin (`en` / `hinglish` / `auto`): checks BOTH `dict/en/` and `dict/hinglish/` shards
          before ranking, guaranteeing exact `dict/en/` outranks fuzzy `dict/hinglish/`.
      - Pure-Python fuzzy rank with tightened edit-distance/similarity threshold, returning `<= 5`.
    """
    r2_ready, manifest = _get_manifest_cached()
    overlay = _get_owner_overlay_cached()
    overlay_entries = overlay.get("entries") if isinstance(overlay.get("entries"), dict) else {}

    q_norm = normalize_lookup_key(clean_word, target_lang)
    q_fold = _vowel_fold_key(q_norm)
    if not q_norm:
        return [], r2_ready

    is_latin_query = target_lang in ("en", "hinglish") or detect_script(clean_word) == "latin"
    manifest_shards = manifest.get("shards") if isinstance(manifest.get("shards"), dict) else {}
    manifest_counts = manifest.get("counts") if isinstance(manifest.get("counts"), dict) else {}

    scored: List[Tuple[Tuple[int, int, int, float, int], Dict[str, Any]]] = []

    def _score_and_collect(cand_key: str, recs: Any, entry_lang: str, *, is_overlay: bool = False) -> bool:
        exact_hit = False
        rec_list = recs if isinstance(recs, list) else ([recs] if isinstance(recs, dict) else [])
        c_norm = normalize_lookup_key(cand_key, entry_lang)
        c_fold = _vowel_fold_key(c_norm)
        is_exact = (c_norm == q_norm) or (c_fold == q_fold and len(q_fold) >= 3 and c_norm == q_norm)
        dist = 0 if c_norm == q_norm else min(
            _bounded_levenshtein(q_norm, c_norm, max_dist=2),
            _bounded_levenshtein(q_fold, c_fold, max_dist=2),
        )
        ratio = max(
            difflib.SequenceMatcher(None, q_norm, c_norm).ratio(),
            difflib.SequenceMatcher(None, q_fold, c_fold).ratio(),
        )
        len_diff = abs(len(q_norm) - len(c_norm))
        if not is_exact:
            if len(q_norm) <= 3:
                if dist > 1 or ratio < 0.65:
                    return False
            elif dist > 2:
                if len(q_norm) < 7 or len_diff > 2 or ratio < 0.80:
                    return False
            elif ratio < 0.55 or len_diff > 2:
                return False

        norm_clean_hi = normalize_devanagari_for_tts(clean_word)
        for rec in rec_list:
            if not isinstance(rec, dict):
                continue
            rec_lang = str(rec.get("lang") or entry_lang)
            disp = clean_display_word(str(rec.get("display_word") or rec.get("w") or cand_key))
            if not disp:
                continue
            if is_cross_homograph_pair(clean_word, disp):
                continue
            norm_disp_hi = normalize_devanagari_for_tts(disp)
            exact_raw = 0 if norm_disp_hi == norm_clean_hi else 1
            if target_lang == "hi" and is_protected_plain_homograph(clean_word) and exact_raw != 0:
                continue
            sp_hi_r = str(rec.get("spoken_hi") or "")
            sp_ur_r = str(rec.get("spoken_ur") or "")
            sp_en_r = str(rec.get("spoken_en") or "")
            alt_r = str(rec.get("alt") or "")
            alt_script_r = alt_r
            if target_lang == "ur":
                disp, alt_script_r = _resolve_urdu_primary_display(clean_word, disp, sp_ur_r, alt_r)

            cand_obj = _format_candidate(
                display_word=disp,
                target_lang=target_lang,
                entry_lang=rec_lang,
                source="r2_dict",
                source_label="Saved" if is_overlay else "Dict",
                ipa=str(rec.get("ipa") or ""),
                meaning=str(rec.get("meaning") or rec.get("m") or ""),
                spoken_hi=sp_hi_r,
                spoken_ur=sp_ur_r,
                spoken_en=sp_en_r,
                alt=alt_r,
                alt_script=alt_script_r,
                rom=str(rec.get("rom") or ""),
            )
            # Latin priority: exact en (0) beats exact hinglish (1); both beat any fuzzy match (exact_flag=1).
            lang_prio = 0 if (not is_latin_query or rec_lang == "en") else 1
            penalty = float(dist) - ratio
            sort_key = (exact_raw, 0 if is_exact else 1, 0 if is_overlay else 1, lang_prio, round(penalty, 5), len(disp))
            scored.append((sort_key, cand_obj))
            if is_exact:
                exact_hit = True
        return exact_hit

    # 1. Check owner_overlay.json entries first (supports canonical `lang:word` + legacy `lang|word` read migration)
    for okey, oentry in overlay_entries.items():
        if not isinstance(oentry, dict):
            continue
        o_lang = str(oentry.get("lang") or detect_script(oentry.get("word") or okey) or target_lang)
        if o_lang == "latin":
            o_lang = target_lang if target_lang in ("en", "hinglish") else "hinglish"
        raw_okey_word = okey.split(":", 1)[-1].split("|", 1)[-1]
        o_word = str(oentry.get("word") or raw_okey_word)
        _score_and_collect(o_word, oentry, o_lang, is_overlay=True)

    # 2. Fetch required shard(s) only
    shard_keys: List[Tuple[str, str]] = []
    if is_latin_query:
        en_count_ok = (not manifest_counts) or int(manifest_counts.get("en") or 0) > 0
        if en_count_ok:
            en_skey = compute_shard_key("en", clean_word)
            if not manifest_shards or en_skey in manifest_shards:
                shard_keys.append((en_skey, "en"))
        hl_cands = phonetic_hinglish_shard_candidates(clean_word)
        if hl_cands:
            if not manifest_shards or hl_cands[0] in manifest_shards:
                shard_keys.append((hl_cands[0], "hinglish"))
    else:
        skey = compute_shard_key(target_lang, clean_word)
        if not manifest_shards or skey in manifest_shards:
            shard_keys.append((skey, target_lang))

    found_exact_primary = False
    for skey, slang in shard_keys:
        sdoc = _get_shard_cached(skey)
        for cand_k, recs in sdoc.items():
            if _score_and_collect(cand_k, recs, slang):
                found_exact_primary = True

    # For Latin/Hinglish on primary miss, check up to 2 remaining phonetic candidate shards (3 total max)
    if is_latin_query and not found_exact_primary and not any(x[0][0] == 0 for x in scored):
        for skey in phonetic_hinglish_shard_candidates(clean_word)[1:]:
            if manifest_shards and skey not in manifest_shards:
                continue
            sdoc = _get_shard_cached(skey)
            for cand_k, recs in sdoc.items():
                _score_and_collect(cand_k, recs, "hinglish")

    if not scored:
        return [], r2_ready

    scored.sort(key=lambda item: item[0])
    out: List[Dict[str, Any]] = []
    final_seen: set[str] = set()
    for _, obj in scored:
        dk = obj["display_word"].lower()
        if dk in final_seen:
            continue
        final_seen.add(dk)
        out.append(obj)
        if len(out) >= 5:
            break
    return out, r2_ready


def _lookup_tier2a_online_free(clean_word: str, target_lang: str) -> List[Dict[str, Any]]:
    """
    Tier 2A (`0` paid quota, triggers ONLY on Tier 0 + Tier 1 miss):
      - English: Datamuse (`sug?s=`) + FreeDictionaryAPI (`en`)
      - Hindi / Urdu: FreeDictionaryAPI (`hi` / `ur`)
    """
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()

    fd_lang = "ur" if target_lang == "ur" else ("hi" if target_lang == "hi" else "en")
    q_word = clean_display_word(clean_word)
    if not q_word:
        return []

    # 1. FreeDictionaryAPI canonical entry & IPA
    try:
        fd_url = f"https://freedictionaryapi.com/api/v1/entries/{fd_lang}/{quote(q_word, safe='')}"
        resp = requests.get(fd_url, timeout=4.0, headers={"User-Agent": "MehfilVoiceStudio/1.0"})
        if resp.status_code == 200:
            body = resp.json()
            entries = body if isinstance(body, list) else (body.get("entries") if isinstance(body, dict) else [body])
            for ent in (entries or [])[:3]:
                if not isinstance(ent, dict):
                    continue
                word_txt = clean_display_word(str(ent.get("word") or q_word))
                if not word_txt or word_txt.lower() in seen:
                    continue
                ipa = ""
                for ph in (ent.get("pronunciations") or ent.get("phonetics") or []):
                    if isinstance(ph, dict) and ph.get("text"):
                        ipa = str(ph["text"])
                        break
                meaning = ""
                for m_blk in (ent.get("senses") or ent.get("meanings") or []):
                    if isinstance(m_blk, dict):
                        if m_blk.get("definition"):
                            meaning = str(m_blk["definition"])[:60]
                            break
                        defs = m_blk.get("definitions") or []
                        if defs and isinstance(defs[0], dict) and defs[0].get("definition"):
                            meaning = str(defs[0]["definition"])[:60]
                            break
                seen.add(word_txt.lower())
                out.append(
                    _format_candidate(
                        display_word=word_txt,
                        target_lang=target_lang,
                        entry_lang=fd_lang,
                        source="online_free",
                        source_label="Web",
                        ipa=ipa,
                        meaning=meaning or "Online dictionary match",
                    )
                )
    except Exception as exc:
        _log.debug("FreeDictionaryAPI lookup skipped: %s", redact_sensitive_text(exc))

    # 2. Datamuse English typo/spelling suggestions
    if target_lang in ("en", "hinglish") and len(out) < 5:
        try:
            dm_url = f"https://api.datamuse.com/sug?s={quote(q_word, safe='')}&max=5"
            resp = requests.get(dm_url, timeout=3.5, headers={"User-Agent": "MehfilVoiceStudio/1.0"})
            if resp.status_code == 200 and isinstance(resp.json(), list):
                for row in resp.json():
                    if not isinstance(row, dict):
                        continue
                    w_txt = clean_display_word(str(row.get("word") or ""))
                    if not w_txt or w_txt.lower() in seen:
                        continue
                    seen.add(w_txt.lower())
                    out.append(
                        _format_candidate(
                            display_word=w_txt,
                            target_lang=target_lang,
                            entry_lang="en",
                            source="online_free",
                            source_label="Web",
                            meaning="Suggested English spelling",
                        )
                    )
                    if len(out) >= 5:
                        break
        except Exception as exc:
            _log.debug("Datamuse lookup skipped: %s", redact_sensitive_text(exc))

    return out[:5]


def lookup_rewrite_free(
    word: str,
    *,
    script: str = "auto",
    user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Zero-waste free lookup waterfall: Tier 0 (trained store) -> Tier 1 (R2 shard) -> Tier 2A (online free).
    NEVER calls Gemini or Cartesia automatically.
    """
    clean_word = clean_display_word(word)
    if not clean_word:
        raise ValueError("Word is required for Rewrite lookup.")

    target_lang = _resolve_target_lang(script, clean_word)
    q_norm = normalize_lookup_key(clean_word, target_lang)

    # Tier 0
    t0 = _lookup_tier0_trained_store(clean_word, target_lang, user_id=user_id)
    if t0:
        top = t0[0]
        return {
            "success": True,
            "word": clean_word,
            "normalized_key": q_norm,
            "script": target_lang,
            "source": "trained_tts",
            "found": True,
            "r2_dict_ready": True,
            "suggestions": t0,
            "display_word": top["display_word"],
            "canonical": top["display_word"],
            "spoken_hi": top["spoken_hi"],
            "spoken_ur": top["spoken_ur"],
            "spoken_en": top["spoken_en"],
            "spoken_override": top["spoken_override"],
            "ipa": top["ipa"],
            "alt": top.get("alt", ""),
            "alt_script": top.get("alt_script", ""),
            "meaning": top["meaning"],
            "meaning_cue": top["meaning"],
            "overrides": top["overrides"],
        }

    # Tier 1
    t1, r2_ready = _lookup_tier1_r2(clean_word, target_lang, requested_script=script)
    if t1:
        top = t1[0]
        return {
            "success": True,
            "word": clean_word,
            "normalized_key": q_norm,
            "script": target_lang,
            "source": "r2_dict",
            "found": True,
            "r2_dict_ready": r2_ready,
            "suggestions": t1,
            "display_word": top["display_word"],
            "canonical": top["display_word"],
            "spoken_hi": top["spoken_hi"],
            "spoken_ur": top["spoken_ur"],
            "spoken_en": top["spoken_en"],
            "spoken_override": top["spoken_override"],
            "ipa": top["ipa"],
            "alt": top.get("alt", ""),
            "alt_script": top.get("alt_script", ""),
            "meaning": top["meaning"],
            "meaning_cue": top["meaning"],
            "overrides": top["overrides"],
        }

    # Tier 2A (miss-only keyless web lookup)
    t2a = _lookup_tier2a_online_free(clean_word, target_lang)
    if t2a:
        top = t2a[0]
        return {
            "success": True,
            "word": clean_word,
            "normalized_key": q_norm,
            "script": target_lang,
            "source": "online_free",
            "found": True,
            "r2_dict_ready": r2_ready,
            "suggestions": t2a,
            "display_word": top["display_word"],
            "canonical": top["display_word"],
            "spoken_hi": top["spoken_hi"],
            "spoken_ur": top["spoken_ur"],
            "spoken_en": top["spoken_en"],
            "spoken_override": top["spoken_override"],
            "ipa": top["ipa"],
            "alt": top.get("alt", ""),
            "alt_script": top.get("alt_script", ""),
            "meaning": top["meaning"],
            "meaning_cue": top["meaning"],
            "overrides": top["overrides"],
        }

    return {
        "success": True,
        "word": clean_word,
        "normalized_key": q_norm,
        "script": target_lang,
        "source": "miss",
        "found": False,
        "r2_dict_ready": r2_ready,
        "suggestions": [],
        "display_word": clean_word,
        "canonical": clean_word,
        "spoken_hi": clean_word if target_lang == "hi" else "",
        "spoken_ur": clean_word if target_lang == "ur" else "",
        "spoken_en": clean_word if target_lang in ("en", "hinglish") else "",
        "spoken_override": clean_word,
        "ipa": "",
        "alt": "",
        "alt_script": "",
        "meaning": "",
        "meaning_cue": "",
        "overrides": {},
    }


def _today_utc_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _ai_quota_r2_key(user_id: str, day_key: str) -> str:
    from backend.services.r2_storage import opaque_user_hash

    uh = opaque_user_hash(user_id or "anon")
    return f"dict/ai_quota/{uh}/{day_key}.json"


def _get_daily_ai_resolve_count(user_id: str) -> int:
    day_key = _today_utc_key()
    uid = str(user_id or "anon").strip() or "anon"
    from backend.services.r2_storage import is_r2_configured

    if is_r2_configured():
        found, doc = _get_r2_json_raw(_ai_quota_r2_key(uid, day_key), timeout=(1.5, 3.0))
        if found:
            return int(doc.get("count") or 0)

    try:
        if _LOCAL_QUOTA_PATH.is_file():
            data = json.loads(_LOCAL_QUOTA_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("day") == day_key:
                return int((data.get("counts") or {}).get(uid) or 0)
    except Exception:
        pass
    return 0


def _increment_daily_ai_resolve_count(user_id: str) -> int:
    day_key = _today_utc_key()
    uid = str(user_id or "anon").strip() or "anon"
    cur = _get_daily_ai_resolve_count(uid) + 1

    from backend.services.r2_storage import is_r2_configured, upload_media_bytes

    if is_r2_configured():
        try:
            upload_media_bytes(
                json.dumps({"day": day_key, "count": cur}, separators=(",", ":")).encode("utf-8"),
                key=_ai_quota_r2_key(uid, day_key),
                content_type="application/json",
                timeout=(1.5, 3.0),
            )
        except Exception as exc:
            _log.debug("R2 AI resolve quota write skipped: %s", redact_sensitive_text(exc))

    if not IS_READONLY_FS:
        try:
            from backend.universal_phonetics import _atomic_write_json

            data: Dict[str, Any] = {"day": day_key, "counts": {}}
            if _LOCAL_QUOTA_PATH.is_file():
                old = json.loads(_LOCAL_QUOTA_PATH.read_text(encoding="utf-8"))
                if isinstance(old, dict) and old.get("day") == day_key and isinstance(old.get("counts"), dict):
                    data = old
            data["counts"][uid] = cur
            _atomic_write_json(_LOCAL_QUOTA_PATH, data)
        except Exception:
            pass
    return cur


def _ai_cache_key(target_lang: str, norm_key: str) -> str:
    h = hashlib.sha256(f"v1|{target_lang}|{norm_key}".encode("utf-8")).hexdigest()[:32]
    return f"{AI_CACHE_PREFIX}/{h}.json"


def resolve_rewrite_capped(
    word: str,
    *,
    script: str = "auto",
    context_line: str = "",
    user_id: str = "anon",
    is_owner: bool = False,
) -> Dict[str, Any]:
    """
    Tier 2B (explicit user click ONLY):
      1. Checks shared R2 AI Cache (`dict/ai_cache/{sha256}.json`) FIRST (`0` Gemini calls).
      2. Enforces per-user daily limit (`15/day` for non-owners; owners exempt).
      3. Calls Gemini via `get_gemini_model_chain()` + `X-Goog-Api-Key` header, validates
         zero IPA in edge-tts fields & strict scripts, and persists to shared R2 AI Cache.
    """
    clean_word = clean_display_word(word)
    if not clean_word:
        raise ValueError("Word is required.")
    target_lang = _resolve_target_lang(script, clean_word)
    norm_key = normalize_lookup_key(clean_word, target_lang)
    ai_key = _ai_cache_key(target_lang, norm_key)

    from backend.services.r2_storage import is_r2_configured, upload_media_bytes

    if is_r2_configured():
        found, cached = _get_r2_json_raw(ai_key, timeout=(1.5, 3.5))
        if found and cached.get("display_word"):
            cand = _format_candidate(
                display_word=str(cached.get("display_word") or clean_word),
                target_lang=target_lang,
                entry_lang=str(cached.get("lang") or target_lang),
                source="ai_cache",
                source_label="AI",
                ipa=str(cached.get("ipa") or ""),
                meaning=str(cached.get("meaning") or ""),
                spoken_hi=str(cached.get("spoken_hi") or ""),
                spoken_ur=str(cached.get("spoken_ur") or ""),
                spoken_en=str(cached.get("spoken_en") or ""),
            )
            return {
                "success": True,
                "word": clean_word,
                "script": target_lang,
                "source": "ai_cache",
                "found": True,
                "quota_charged": False,
                "suggestions": [cand],
                **cand,
            }

    if not is_owner:
        used_today = _get_daily_ai_resolve_count(user_id)
        if used_today >= MAX_USER_GEMINI_RESOLVES_PER_DAY:
            raise RewriteQuotaError(
                f"Daily AI dictionary limit reached ({MAX_USER_GEMINI_RESOLVES_PER_DAY}/day). Free R2 dictionary lookups remain unlimited."
            )

    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if not api_key:
        raise RewriteUnavailableError("AI spelling assistant is not configured on this server.")

    from backend.services.dictionary_service import _is_valid_gemini_phonetic_payload

    base_prompt = (
        f"You are an authoritative Hindi, Urdu & English poetic lexicographer for Mehfil Voice Studio.\n"
        f"For `{clean_word}` (script={target_lang}"
        + (f", context=`{_nfc(context_line)[:100]}`" if context_line else "")
        + "), return accurate spelling, optional IPA, concise meaning, and script-pure TTS respellings.\n"
        "STRICT RULES:\n"
        "- ZERO IPA characters or XML/SSML inside spoken_hi, spoken_ur, spoken_en.\n"
        "- spoken_hi: Devanagari only, <= 1 hyphen, use explicit halant schwa drop & nuqtas.\n"
        "- spoken_ur: Urdu Nastaliq with aerab only (no Devanagari or Latin).\n"
        "- spoken_en: Clear phonetic Latin syllables only (no Devanagari or Urdu, <= 1 hyphen).\n"
        'Return strictly JSON: {"display_word":"...","ipa":"...","meaning":"<=60 chars",'
        '"spoken_hi":"...","spoken_ur":"...","spoken_en":"..."}'
    )

    resolved_payload: Optional[Dict[str, Any]] = None
    used_model = ""
    for model_name in get_gemini_model_chain():
        url = f"{_GEMINI_API_BASE}/{model_name}:generateContent"
        prompt_txt = base_prompt
        for attempt in range(2):
            try:
                resp = requests.post(
                    url,
                    headers={"Content-Type": "application/json", "X-Goog-Api-Key": api_key},
                    json={
                        "contents": [{"role": "user", "parts": [{"text": prompt_txt}]}],
                        "generationConfig": {
                            "temperature": 0.1 if attempt == 0 else 0.05,
                            "maxOutputTokens": 280,
                            "responseMimeType": "application/json",
                        },
                    },
                    timeout=8.5,
                )
                if resp.status_code != 200:
                    break
                body = resp.json()
                cands = body.get("candidates") or []
                if not cands:
                    break
                parts = ((cands[0].get("content") or {}).get("parts")) or []
                raw_txt = "".join(str(p.get("text") or "") for p in parts).strip()
                if not raw_txt:
                    continue
                parsed = json.loads(raw_txt)
                if not _is_valid_gemini_phonetic_payload(parsed, clean_word):
                    prompt_txt = base_prompt + "\nREJECTED: Keep spoken_hi/ur/en 100% free of IPA/XML/cross-script leaks."
                    continue
                resolved_payload = parsed
                used_model = model_name
                break
            except Exception as exc:
                _log.debug("Tier-2B Gemini failed (%s): %s", model_name, redact_sensitive_text(exc))
                break
        if resolved_payload is not None:
            break

    if not resolved_payload:
        raise RuntimeError("AI dictionary resolution returned no valid result.")

    disp = clean_display_word(str(resolved_payload.get("display_word") or clean_word))
    cand = _format_candidate(
        display_word=disp,
        target_lang=target_lang,
        entry_lang=target_lang,
        source="gemini",
        source_label="AI",
        ipa=str(resolved_payload.get("ipa") or ""),
        meaning=str(resolved_payload.get("meaning") or resolved_payload.get("meaning_cue") or ""),
        spoken_hi=str(resolved_payload.get("spoken_hi") or ""),
        spoken_ur=str(resolved_payload.get("spoken_ur") or ""),
        spoken_en=str(resolved_payload.get("spoken_en") or ""),
    )

    if not is_owner:
        _increment_daily_ai_resolve_count(user_id)

    if is_r2_configured():
        try:
            upload_media_bytes(
                json.dumps(
                    {
                        "word": clean_word,
                        "lang": target_lang,
                        "display_word": cand["display_word"],
                        "ipa": cand["ipa"],
                        "meaning": cand["meaning"],
                        "spoken_hi": cand["spoken_hi"],
                        "spoken_ur": cand["spoken_ur"],
                        "spoken_en": cand["spoken_en"],
                        "model": used_model,
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                ).encode("utf-8"),
                key=ai_key,
                content_type="application/json",
                timeout=(2.0, 4.0),
            )
        except Exception as exc:
            _log.debug("R2 AI cache write skipped: %s", redact_sensitive_text(exc))

    return {
        "success": True,
        "word": clean_word,
        "script": target_lang,
        "source": "gemini",
        "found": True,
        "quota_charged": not is_owner,
        "model": used_model,
        "suggestions": [cand],
        **cand,
    }


def _build_tts_store_entry(
    *,
    original_word: str,
    display_word: str,
    lang: str,
    ipa: str = "",
    spoken_hi: str = "",
    spoken_ur: str = "",
    spoken_en: str = "",
    meaning: str = "",
    lock_exact: bool = False,
) -> Dict[str, Any]:
    clean_disp = clean_display_word(display_word)
    clean_orig = clean_display_word(original_word) or clean_disp
    clean_ipa = _sanitize_ipa(ipa)
    explicit_hi = _nfc(spoken_hi)
    explicit_ur = _nfc(spoken_ur)
    explicit_en = _nfc(spoken_en)
    sp_hi, sp_ur, sp_en = _sanitize_spoken_triple(
        display_word=clean_disp,
        target_lang=lang,
        spoken_hi=spoken_hi,
        spoken_ur=spoken_ur,
        spoken_en=spoken_en,
    )
    if clean_ipa and not explicit_hi and sp_hi == clean_disp:
        sp_hi = ""
    if clean_ipa and not explicit_ur and sp_ur == clean_disp:
        sp_ur = ""
    if clean_ipa and not explicit_en and sp_en == clean_disp:
        sp_en = ""
    eff_hi = sp_hi or ("" if clean_ipa else clean_disp)
    orig_lang = _resolve_target_lang("auto", clean_orig) if clean_orig else lang
    disp_norm = normalize_lookup_key(clean_disp, lang)
    orig_norm = normalize_lookup_key(clean_orig, orig_lang)
    is_same_script_diff_prefix = (
        orig_lang == lang
        and bool(orig_norm)
        and bool(disp_norm)
        and orig_norm != disp_norm
        and len(orig_norm) < len(disp_norm)
        and disp_norm.startswith(orig_norm)
    )
    orig_cands = () if is_same_script_diff_prefix else (clean_orig, strip_hindi_nuqta(clean_orig))
    from backend.pronunciation_engine import PROTECTED_NUQTA_HOMOGRAPHS, normalize_indic_nfc
    aliases: List[str] = []
    for cand in (
        *orig_cands,
        clean_disp,
        strip_hindi_nuqta(clean_disp),
        strip_urdu_aerab(sp_ur),
        sp_ur,
        sp_en,
    ):
        ac = _nfc(cand)
        if not ac or ac == clean_disp or ac in aliases:
            continue
        if normalize_indic_nfc(ac) in PROTECTED_NUQTA_HOMOGRAPHS and normalize_indic_nfc(clean_disp) != normalize_indic_nfc(ac):
            continue
        aliases.append(ac)

    return {
        "word": clean_disp,
        "display_word": clean_disp,
        "lang": lang,
        "hindi": clean_disp,
        "spoken": eff_hi,
        "spokenHindi": eff_hi,
        "spoken_hi": eff_hi,
        "spoken_ur": sp_ur,
        "spoken_en": sp_en,
        "urdu": sp_ur,
        "hinglish": sp_en,
        "ipa": clean_ipa,
        "pronunciationMode": "ipa" if clean_ipa else "nuqta",
        "pronunciationTaught": True,
        "aliases": aliases,
        "meaning": _nfc(meaning)[:120],
        "meaning_cue": _nfc(meaning)[:120],
        "lock_exact": bool(lock_exact),
        "perEngineOverrides": {
            "hi-IN": eff_hi,
            "ur-PK": sp_ur,
            "en-IN": sp_en,
        },
        "updated_at": int(time.time()),
    }


def _upsert_owner_overlay_entries(records: List[Dict[str, Any]]) -> Tuple[int, int, int, bool]:
    """
    Upserts validated records into R2 `dict/custom/owner_overlay.json` returning
    `(added, updated, total, r2_persisted)`. Raises `R2PersistenceError` on `VERCEL=1`
    when R2 is unconfigured or upload fails so client UI never falsely reports success.
    """
    from backend.pronunciation_store import R2PersistenceError, _requires_durable_r2_persistence
    from backend.services.r2_storage import is_r2_configured, upload_media_bytes

    overlay = _get_owner_overlay_cached(force_refresh=True)
    entries = overlay.setdefault("entries", {})
    added = 0
    updated = 0
    for rec in records:
        norm_k = normalize_lookup_key(rec["word"], rec["lang"])
        okey = _overlay_key(rec["lang"], norm_k)
        legacy_okey = f"{rec['lang']}|{norm_k}"
        existed = (okey in entries) or (legacy_okey in entries)
        if legacy_okey != okey and legacy_okey in entries:
            entries.pop(legacy_okey, None)
        entries[okey] = rec
        if existed:
            updated += 1
        else:
            added += 1

    overlay["version"] = 1
    overlay["updated_at"] = int(time.time())
    vercel_rt = _requires_durable_r2_persistence()
    r2_ok = bool(is_r2_configured())
    if not r2_ok:
        if vercel_rt:
            raise R2PersistenceError("R2 persistence failed: Cloudflare R2 environment variables are not configured.")
        invalidate_rewrite_caches()
        return added, updated, len(entries), False

    try:
        res = upload_media_bytes(
            json.dumps(overlay, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
            key=OWNER_OVERLAY_KEY,
            content_type="application/json",
            timeout=(2.5, 6.0),
        )
        if isinstance(res, dict) and res.get("storage_provider") == "local_exports":
            raise RuntimeError("R2 owner_overlay upload returned local_exports.")
    except Exception as exc:
        err_txt = redact_sensitive_text(exc) or type(exc).__name__
        _log.warning("R2 owner_overlay PUT failed: %s", err_txt)
        if vercel_rt:
            raise R2PersistenceError(f"R2 persistence failed: {err_txt}") from exc
        invalidate_rewrite_caches()
        return added, updated, len(entries), False

    invalidate_rewrite_caches()
    return added, updated, len(entries), True


def apply_rewrite_entry(
    *,
    user_id: str,
    is_owner: bool,
    promote_global: Optional[bool] = None,
    word: str,
    display_word: Optional[str] = None,
    script: str = "auto",
    ipa: str = "",
    spoken_hi: str = "",
    spoken_ur: str = "",
    spoken_en: str = "",
    meaning: str = "",
    lock_exact: bool = False,
) -> Dict[str, Any]:
    """
    Tier 3 scoped write-back:
      - Always writes to the caller's user-scoped `pronunciation_store` (`save_user_dictionary_sync`).
      - ONLY when `is_owner` AND `promote_global` (defaults True for owner, forced False for non-owner),
        writes to shared R2 `owner_overlay.json` + global `pronunciation_store.save_store_entry()`.
      - NEVER touches locked `data/pronunciation_fixes.json`.
    """
    from backend.pronunciation_store import (
        R2PersistenceError,
        get_store_diagnostics,
        invalidate_store_memory_cache,
        save_store_entry,
    )
    from backend.services.r2_audio_cache import compute_lexicon_fingerprint
    from backend.services.supabase_service import save_user_dictionary_sync

    clean_orig = clean_display_word(word)
    clean_disp = clean_display_word(display_word or clean_orig)
    if not clean_disp:
        raise ValueError("Word cannot be empty.")

    target_lang = _resolve_target_lang(script, clean_disp)
    entry = _build_tts_store_entry(
        original_word=clean_orig,
        display_word=clean_disp,
        lang=target_lang,
        ipa=ipa,
        spoken_hi=spoken_hi,
        spoken_ur=spoken_ur,
        spoken_en=spoken_en,
        meaning=meaning,
        lock_exact=bool(lock_exact),
    )

    sync_map = save_user_dictionary_sync(user_id or "local", clean_disp, entry)
    promoted = False
    r2_persisted = False
    if is_owner and (True if promote_global is None else bool(promote_global)):
        promoted = True
        overlay_rec = {
            "word": clean_disp,
            "lang": target_lang,
            "display_word": clean_disp,
            "ipa": entry["ipa"],
            "spoken_hi": entry["spoken_hi"],
            "spoken_ur": entry["spoken_ur"],
            "spoken_en": entry["spoken_en"],
            "meaning": entry["meaning"],
            "lock_exact": bool(lock_exact),
            "updated_at": entry.get("updated_at"),
        }
        try:
            _, _, _, ov_persisted = _upsert_owner_overlay_entries([overlay_rec])
            r2_persisted = bool(ov_persisted)
        except R2PersistenceError:
            raise
        except Exception as exc:
            _log.warning("Owner overlay promote fallback: %s", redact_sensitive_text(exc))

        loc_pairs = [
            ("hi-IN", entry["spoken_hi"]),
            ("ur-IN", entry["spoken_ur"]),
            ("en-IN", entry["spoken_en"]),
        ]
        target_loc_code = normalize_store_locale(
            "ur-IN" if target_lang == "ur" else ("en-IN" if target_lang in ("en", "hinglish") else "hi-IN")
        )
        for loc_code, sp_val in loc_pairs:
            if not sp_val and not (entry["ipa"] and loc_code != "ur-IN"):
                continue
            key_word = clean_disp if (loc_code == target_loc_code or (loc_code == "hi-IN" and _DEV_RE.search(clean_disp))) else ""
            if not key_word and sp_val:
                key_word = clean_disp
            if not key_word:
                continue
            try:
                st_res = save_store_entry(
                    word=key_word,
                    locale=loc_code,
                    respelling=sp_val,
                    ipa="" if loc_code == "ur-IN" else entry["ipa"],
                    notes=entry["meaning"],
                    spoken_hi=entry["spoken_hi"],
                    spoken_ur=entry["spoken_ur"],
                    spoken_en=entry["spoken_en"],
                    sync_overlay=False,
                    lock_exact=bool(lock_exact),
                )
                r2_persisted = r2_persisted or bool(st_res.get("r2_persisted"))
            except R2PersistenceError:
                raise
            except Exception as exc:
                _log.debug("Global store promote skipped (%s): %s", loc_code, redact_sensitive_text(exc))
        invalidate_store_memory_cache()

    lex_list = list(sync_map.values())
    lex_fp = compute_lexicon_fingerprint(lex_list)
    invalidate_rewrite_caches()
    diag_loc = "ur-IN" if target_lang == "ur" else ("en-IN" if target_lang in ("en", "hinglish") else "hi-IN")
    diag = get_store_diagnostics(diag_loc)
    return {
        "success": True,
        "word": clean_orig,
        "display_word": clean_disp,
        "scope": "global" if promoted else "user",
        "promoted_global": promoted,
        "entry": entry,
        "saved_entry": entry,
        "lexicon_entries": lex_list,
        "lexicon_hash": lex_fp,
        "owner_overlay_count": diag["owner_overlay_count"],
        "r2_persisted": r2_persisted,
        "r2_status": diag["r2_status"],
        "message": "Rewritten & saved to TTS dictionary",
    }


def _parse_custom_dict_rows(raw_bytes: bytes, filename: str = "") -> List[Dict[str, Any]]:
    text = raw_bytes.decode("utf-8-sig")
    fname = str(filename or "").strip().lower()
    is_json = fname.endswith(".json") or text.lstrip().startswith(("{", "["))
    if is_json:
        parsed = json.loads(text)
        if isinstance(parsed, dict) and isinstance(parsed.get("entries"), (list, dict)):
            raw_entries = parsed["entries"]
            if isinstance(raw_entries, dict):
                return [dict(v) for v in raw_entries.values() if isinstance(v, dict)]
            return [dict(v) for v in raw_entries if isinstance(v, dict)]
        if isinstance(parsed, list):
            return [dict(v) for v in parsed if isinstance(v, dict)]
        if isinstance(parsed, dict):
            return [dict(v, word=v.get("word") or k) for k, v in parsed.items() if isinstance(v, dict)]
        raise ValueError("JSON upload must be an array of objects or {'entries': [...]}.")

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ValueError("CSV upload is missing header row.")
    rows: List[Dict[str, Any]] = []
    for row in reader:
        if row and any(str(v or "").strip() for v in row.values()):
            rows.append({str(k).strip().lower(): str(v or "").strip() for k, v in row.items() if k})
    return rows


def ingest_owner_custom_dictionary(
    raw_bytes: bytes,
    *,
    filename: str = "custom.csv",
    promote_global: bool = True,
) -> Dict[str, Any]:
    """
    Owner-only `.csv` / `.json` (`<= 2 MB`, UTF-8 BOM safe) ingestion into R2
    `dict/custom/owner_overlay.json` + global `pronunciation_store`, invalidating caches.
    """
    if not raw_bytes:
        raise ValueError("Uploaded file is empty.")
    if len(raw_bytes) > _MAX_UPLOAD_BYTES:
        raise ValueError("Custom dictionary file must be <= 2 MB.")

    from backend.pronunciation_store import save_store_entry
    from backend.services.r2_audio_cache import compute_lexicon_fingerprint

    raw_rows = _parse_custom_dict_rows(raw_bytes, filename=filename)
    valid_records: List[Dict[str, Any]] = []
    skipped = 0
    errors_preview: List[str] = []

    for idx, row in enumerate(raw_rows, 1):
        w = clean_display_word(str(row.get("word") or ""))
        disp = clean_display_word(str(row.get("display_word") or w))
        if not w or not disp or len(disp) > 80:
            skipped += 1
            if len(errors_preview) < 10:
                errors_preview.append(f"Row {idx}: missing or invalid 'word'/'display_word'.")
            continue

        raw_lang = str(row.get("lang") or "").strip().lower()
        lang = _resolve_target_lang(raw_lang or "auto", disp)
        if lang not in SUPPORTED_DICT_LANGS:
            skipped += 1
            if len(errors_preview) < 10:
                errors_preview.append(f"Row {idx} ({w}): invalid lang '{raw_lang}'.")
            continue

        raw_hi = _nfc(row.get("spoken_hi") or "")
        raw_ur = _nfc(row.get("spoken_ur") or "")
        raw_en = _nfc(row.get("spoken_en") or "")
        if _has_ipa_or_xml(raw_hi) or _has_ipa_or_xml(raw_ur) or _has_ipa_or_xml(raw_en):
            skipped += 1
            if len(errors_preview) < 10:
                errors_preview.append(f"Row {idx} ({w}): spoken_* fields cannot contain IPA/XML tags.")
            continue

        sp_hi, sp_ur, sp_en = _sanitize_spoken_triple(
            display_word=disp,
            target_lang=lang,
            spoken_hi=raw_hi,
            spoken_ur=raw_ur,
            spoken_en=raw_en,
        )
        clean_ipa = _sanitize_ipa(row.get("ipa") or "")
        meaning = _nfc(row.get("meaning") or "")[:120]

        valid_records.append(
            {
                "word": w,
                "lang": lang,
                "display_word": disp,
                "ipa": clean_ipa,
                "spoken_hi": sp_hi,
                "spoken_ur": sp_ur,
                "spoken_en": sp_en,
                "meaning": meaning,
            }
        )

    added, updated, total_custom, r2_persisted = _upsert_owner_overlay_entries(valid_records) if valid_records else (0, 0, len(_get_owner_overlay_cached().get("entries") or {}), False)

    if promote_global and valid_records:
        from backend.pronunciation_store import R2PersistenceError
        for rec in valid_records:
            loc = "ur-IN" if rec["lang"] == "ur" else ("en-IN" if rec["lang"] in ("en", "hinglish") else "hi-IN")
            sp_val = rec["spoken_ur"] if loc == "ur-IN" else (rec["spoken_en"] if loc == "en-IN" else rec["spoken_hi"])
            if sp_val or (rec["ipa"] and loc != "ur-IN"):
                try:
                    save_store_entry(
                        word=rec["display_word"],
                        locale=loc,
                        respelling=sp_val,
                        ipa="" if loc == "ur-IN" else rec["ipa"],
                        notes=rec["meaning"],
                        sync_overlay=False,
                    )
                except R2PersistenceError:
                    raise
                except Exception as exc:
                    _log.debug("CSV/JSON store sync skipped (%s): %s", rec["display_word"], redact_sensitive_text(exc))

    _, manifest = _get_manifest_cached()
    lex_fp = compute_lexicon_fingerprint()
    return {
        "success": True,
        "added": added,
        "updated": updated,
        "skipped": skipped,
        "errors_preview": errors_preview,
        "total_custom_entries": total_custom,
        "r2_persisted": r2_persisted,
        "r2_manifest": manifest,
        "lexicon_hash": lex_fp,
    }


def get_owner_dictionary_status() -> Dict[str, Any]:
    from backend.pronunciation_store import load_store_entries
    from backend.services.r2_storage import is_r2_configured

    r2_ready, manifest = _get_manifest_cached(force_refresh=True)
    overlay = _get_owner_overlay_cached(force_refresh=True)
    store_doc = load_store_entries()
    return {
        "r2_configured": bool(is_r2_configured()),
        "r2_dict_ready": bool(r2_ready),
        "manifest": {
            "version": manifest.get("version"),
            "built_at": manifest.get("built_at"),
            "counts": manifest.get("counts") or {},
            "shard_counts": manifest.get("shard_counts") or {},
            "total_words": int(manifest.get("total_words") or 0),
            "total_shards": int(manifest.get("total_shards") or 0),
        },
        "custom_entries_count": len(overlay.get("entries") or {}),
        "store_counts": {k: len(v) for k, v in (store_doc or {}).items()},
    }
