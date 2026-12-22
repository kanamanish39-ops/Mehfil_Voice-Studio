"""
Mehfil Voice Studio - Persistent Pronunciation Dictionary Store (Cloud TTS)
===========================================================================
Maintains owner-curated per-locale pronunciation overrides (`hi-IN`, `ur-IN`,
`en-IN`) across Supabase + Cloudflare R2 + local non-locked JSON without ever
modifying the locked `data/pronunciation_fixes.json` file.

Provides single-pass Unicode NFC + word-boundary replacement for:
  - Google Chirp 3: HD (`plain_text` + optional `customPronunciations` IPA for hi-IN/en-IN)
  - Microsoft Azure AI Speech F0 (`ssml_text` with inline `<phoneme alphabet="ipa">` + breaks)
  - edge-tts fallback (`plain_text` respellings only — zero IPA/SSML tags)
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import unicodedata
from html import escape as xml_escape
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.config import DATA_DIR, IS_READONLY_FS
from backend.services.security_logger import redact_sensitive_text

_log = logging.getLogger("mehfil.pronunciation_store")

_STORE_LOCAL_PATH = DATA_DIR / "studio_pronunciation_store.json"
_STORE_R2_KEY = "studio/pronunciation_store.json"
_STORE_SUPABASE_BUCKET = "__studio_pronunciation_store__"
_STORE_SUPABASE_ID = "studio_pronunciation_store_v1"

_WORD_CHAR_CLASS = (
    r"\u0900-\u0963\u0966-\u097F"
    r"\u0610-\u061A\u0620-\u065F\u066E-\u06D3\u06D5-\u06FF\u0750-\u077F\u08A0-\u08FF"
    r"\u200C\u200DA-Za-z0-9"
)
_BOUNDARY_LEFT = rf"(?<![{_WORD_CHAR_CLASS}])"
_BOUNDARY_RIGHT = rf"(?![{_WORD_CHAR_CLASS}])"

SUPPORTED_STORE_LOCALES = ("hi-IN", "ur-IN", "en-IN")
_STORE_LOCK = threading.RLock()
_MEMORY_STORE: Optional[Dict[str, Dict[str, Dict[str, Any]]]] = None
_MEMORY_STORE_TS: float = 0.0
_CACHE_TTL_SEC = 45.0


def _nfc(val: Any) -> str:
    return unicodedata.normalize("NFC", str(val or "")).strip()


def normalize_store_locale(locale: str) -> str:
    low = str(locale or "").strip().lower()
    if low.startswith("ur-") or low == "urdu" or low == "ur":
        return "ur-IN"
    if low.startswith("en-") or "hinglish" in low or "english" in low:
        return "en-IN"
    return "hi-IN"


def normalize_nuqtas(text: str) -> str:
    if not text:
        return ""
    s = unicodedata.normalize("NFC", text)
    return re.sub(r"\u093c+", "\u093c", s)


def _has_devanagari(text: str) -> bool:
    return bool(re.search(r"[\u0900-\u097F]", text or ""))


def _has_urdu(text: str) -> bool:
    return bool(re.search(r"[\u0600-\u06FF]", text or ""))


def _is_latin_only(text: str) -> bool:
    return bool(re.search(r"[A-Za-z]", text or "")) and not _has_devanagari(text) and not _has_urdu(text)


def _sanitize_ipa(ipa: str) -> str:
    clean = _nfc(ipa).strip("/[] ")
    if not clean or "<" in clean or ">" in clean:
        return ""
    return clean[:160]


def _normalize_store_doc(raw: Any) -> Dict[str, Dict[str, Dict[str, Any]]]:
    doc: Dict[str, Dict[str, Dict[str, Any]]] = {loc: {} for loc in SUPPORTED_STORE_LOCALES}
    if not isinstance(raw, dict):
        return doc
    for raw_loc, bucket in raw.items():
        if str(raw_loc).startswith("_") or not isinstance(bucket, dict):
            continue
        loc = normalize_store_locale(raw_loc)
        target = doc[loc]
        for k, entry in bucket.items():
            if not isinstance(entry, dict):
                continue
            word = normalize_nuqtas(_nfc(entry.get("word") or k))
            if not word:
                continue
            respelling = _nfc(entry.get("respelling") or entry.get("spoken") or "")
            if loc == "hi-IN":
                respelling = normalize_nuqtas(respelling)
                if _has_urdu(respelling):
                    respelling = ""
            elif loc == "ur-IN":
                if _has_devanagari(respelling):
                    respelling = ""
            elif loc == "en-IN":
                if _has_devanagari(respelling) or _has_urdu(respelling):
                    respelling = ""
            ipa = _sanitize_ipa(str(entry.get("ipa") or ""))
            notes = _nfc(entry.get("notes") or "")[:200]
            ts = int(entry.get("updated_at") or 0)
            key = word.lower() if _is_latin_only(word) else word
            prev = target.get(key)
            if prev is None or ts >= int(prev.get("updated_at") or 0):
                target[key] = {
                    "word": word,
                    "locale": loc,
                    "respelling": respelling,
                    "ipa": ipa,
                    "notes": notes,
                    "updated_at": ts,
                }
    return doc


def _merge_store_docs(*docs: Dict[str, Dict[str, Dict[str, Any]]]) -> Dict[str, Dict[str, Dict[str, Any]]]:
    merged: Dict[str, Dict[str, Dict[str, Any]]] = {loc: {} for loc in SUPPORTED_STORE_LOCALES}
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        norm = _normalize_store_doc(doc)
        for loc in SUPPORTED_STORE_LOCALES:
            for k, entry in norm[loc].items():
                prev = merged[loc].get(k)
                if prev is None or int(entry.get("updated_at") or 0) >= int(prev.get("updated_at") or 0):
                    merged[loc][k] = dict(entry)
    return merged


def _read_local_store_file() -> Dict[str, Dict[str, Dict[str, Any]]]:
    if not _STORE_LOCAL_PATH.is_file():
        return {loc: {} for loc in SUPPORTED_STORE_LOCALES}
    try:
        parsed = json.loads(_STORE_LOCAL_PATH.read_text(encoding="utf-8"))
        return _normalize_store_doc(parsed)
    except Exception:
        return {loc: {} for loc in SUPPORTED_STORE_LOCALES}


def _write_local_store_file(doc: Dict[str, Dict[str, Dict[str, Any]]]) -> None:
    if IS_READONLY_FS:
        return
    try:
        from backend.universal_phonetics import _atomic_write_json
        _atomic_write_json(_STORE_LOCAL_PATH, doc)
    except Exception as exc:
        _log.debug("Local pronunciation store write note: %s", redact_sensitive_text(exc))


def load_store_entries(*, force_refresh: bool = False) -> Dict[str, Dict[str, Dict[str, Any]]]:
    """Loads persisted owner dictionary entries merged across local file, Supabase, and R2."""
    global _MEMORY_STORE, _MEMORY_STORE_TS
    now = time.time()
    with _STORE_LOCK:
        if not force_refresh and _MEMORY_STORE is not None and (now - _MEMORY_STORE_TS) < _CACHE_TTL_SEC:
            return _MEMORY_STORE

        local_doc = _read_local_store_file()
        sb_doc: Dict[str, Dict[str, Dict[str, Any]]] = {}
        r2_doc: Dict[str, Dict[str, Dict[str, Any]]] = {}

        try:
            from backend.services.supabase_service import is_supabase_configured, list_saved_scripts
            if is_supabase_configured():
                rows = list_saved_scripts("studio_owner", bucket=_STORE_SUPABASE_BUCKET, limit=3)
                for row in rows:
                    if str(row.get("id") or "") == _STORE_SUPABASE_ID and row.get("script_text"):
                        sb_doc = _normalize_store_doc(json.loads(str(row["script_text"])))
                        break
        except Exception as exc:
            _log.debug("Supabase pronunciation store read skipped: %s", redact_sensitive_text(exc))

        try:
            from backend.services.r2_storage import download_media_bytes_by_key, is_r2_configured
            if is_r2_configured():
                raw_r2 = download_media_bytes_by_key(_STORE_R2_KEY, timeout=(1.5, 3.0))
                if raw_r2:
                    r2_doc = _normalize_store_doc(json.loads(raw_r2.decode("utf-8")))
        except FileNotFoundError:
            pass
        except Exception as exc:
            _log.debug("R2 pronunciation store read skipped: %s", redact_sensitive_text(exc))

        merged = _merge_store_docs(local_doc, sb_doc, r2_doc)
        _MEMORY_STORE = merged
        _MEMORY_STORE_TS = now
        return merged


def save_store_entry(
    *,
    word: str,
    locale: str = "hi-IN",
    respelling: str = "",
    ipa: str = "",
    notes: str = "",
) -> Dict[str, Any]:
    """
    Saves an owner-approved pronunciation rule globally without modifying
    locked `data/pronunciation_fixes.json`. Invalidates phonetic & audio caches.
    """
    global _MEMORY_STORE, _MEMORY_STORE_TS
    loc = normalize_store_locale(locale)
    clean_word = normalize_nuqtas(_nfc(word))
    if not clean_word or len(clean_word) > 80:
        raise ValueError("Word must be between 1 and 80 characters.")

    clean_resp = normalize_nuqtas(_nfc(respelling)) if loc == "hi-IN" else _nfc(respelling)
    clean_ipa = _sanitize_ipa(ipa)
    if loc == "hi-IN" and _has_urdu(clean_resp):
        raise ValueError("Hindi (hi-IN) respelling cannot contain Urdu Perso-Arabic characters.")
    if loc == "ur-IN" and _has_devanagari(clean_resp):
        raise ValueError("Urdu (ur-IN) respelling cannot contain Devanagari characters.")
    if loc == "en-IN" and (_has_devanagari(clean_resp) or _has_urdu(clean_resp)):
        raise ValueError("Hinglish (en-IN) respelling must use Latin characters.")
    if not clean_resp and not clean_ipa:
        raise ValueError("Provide a text respelling or IPA pronunciation to save.")

    key = clean_word.lower() if _is_latin_only(clean_word) else clean_word
    now_ts = int(time.time())
    entry = {
        "word": clean_word,
        "locale": loc,
        "respelling": clean_resp or clean_word,
        "ipa": clean_ipa,
        "notes": _nfc(notes)[:200],
        "updated_at": now_ts,
    }

    with _STORE_LOCK:
        doc = load_store_entries(force_refresh=True)
        doc[loc][key] = entry
        serialized = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
        _write_local_store_file(doc)
        _MEMORY_STORE = doc
        _MEMORY_STORE_TS = time.time()

    try:
        from backend.services.supabase_service import is_supabase_configured, save_script_record
        if is_supabase_configured():
            save_script_record(
                user_id="studio_owner",
                title="__studio_pronunciation_store__",
                script_text=serialized,
                bucket=_STORE_SUPABASE_BUCKET,
                script_id=_STORE_SUPABASE_ID,
            )
    except Exception as exc:
        _log.warning("Supabase pronunciation store save fallback: %s", redact_sensitive_text(exc))

    try:
        from backend.services.r2_storage import is_r2_configured, upload_media_bytes
        if is_r2_configured():
            upload_media_bytes(
                serialized.encode("utf-8"),
                key=_STORE_R2_KEY,
                content_type="application/json",
                timeout=(2.0, 5.0),
            )
    except Exception as exc:
        _log.warning("R2 pronunciation store save fallback: %s", redact_sensitive_text(exc))

    try:
        from backend.universal_phonetics import invalidate_phonetic_caches
        invalidate_phonetic_caches()
    except Exception:
        pass

    return {
        "success": True,
        "entry": entry,
        "store_revision": get_store_revision(),
        "total_in_locale": len(doc.get(loc) or {}),
    }


def list_store_entries_flat(locale: Optional[str] = None) -> List[Dict[str, Any]]:
    doc = load_store_entries()
    items: List[Dict[str, Any]] = []
    locs = [normalize_store_locale(locale)] if locale else list(SUPPORTED_STORE_LOCALES)
    for loc in locs:
        for entry in (doc.get(loc) or {}).values():
            items.append(dict(entry))
    items.sort(key=lambda x: (-int(x.get("updated_at") or 0), x.get("word") or ""))
    return items


def get_store_revision() -> str:
    """Fast SHA-256 fingerprint across all saved store rules for R2 cache busting."""
    try:
        doc = load_store_entries()
        raw = json.dumps(doc, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]
    except Exception:
        return "none"


def invalidate_store_memory_cache() -> None:
    global _MEMORY_STORE, _MEMORY_STORE_TS
    with _STORE_LOCK:
        _MEMORY_STORE = None
        _MEMORY_STORE_TS = 0.0


def apply_store_for_provider(
    text: str,
    *,
    locale: str = "hi-IN",
    provider: str = "edge-tts",
    voice_id: str = "",
    lexicon_entries: Optional[Sequence[Dict[str, Any]]] = None,
    voice_meta: Optional[Dict[str, Any]] = None,
    include_curated_defaults: bool = True,
) -> Dict[str, Any]:
    """
    Applies pronunciation store + curated phonetics for a specific cloud provider.
    Returns plain text, Google `customPronunciations` (`hi-IN`/`en-IN` only),
    and Azure inline `<phoneme>` SSML body.
    """
    from backend.pronunciation_engine import apply_pronunciation_rules

    raw = unicodedata.normalize("NFC", str(text or ""))
    loc = normalize_store_locale(locale)
    prov = str(provider or "edge-tts").strip().lower()
    if not raw.strip():
        return {
            "plain_text": raw,
            "ssml_inner": xml_escape(raw),
            "google_custom_pronunciations": [],
            "applied_rules": [],
        }

    # Layer 1: Owner persistent global store (highest priority per-locale word-boundary match)
    store_doc = load_store_entries()
    loc_bucket = store_doc.get(loc) or {}
    applied_store: List[Dict[str, str]] = []
    store_ipa_phrases: Dict[str, str] = {}

    working = raw
    if loc_bucket:
        ordered = sorted(loc_bucket.values(), key=lambda e: -len(e["word"]))
        parts = [
            f"(?i:{re.escape(e['word'])})" if _is_latin_only(e["word"]) else re.escape(e["word"])
            for e in ordered
        ]
        exact_lu = {e["word"]: e for e in ordered if not _is_latin_only(e["word"])}
        low_lu = {e["word"].lower(): e for e in ordered if _is_latin_only(e["word"])}
        store_re = re.compile(rf"{_BOUNDARY_LEFT}(?:{'|'.join(parts)}){_BOUNDARY_RIGHT}")

        out_parts: List[str] = []
        last = 0
        for m in store_re.finditer(working):
            s, e_idx = m.span()
            tok = m.group(0)
            out_parts.append(working[last:s])
            rule = exact_lu.get(tok) or low_lu.get(tok.lower())
            if rule:
                rep = rule["respelling"] or tok
                out_parts.append(rep)
                if rule.get("ipa"):
                    store_ipa_phrases[rep] = rule["ipa"]
                applied_store.append({
                    "display": tok,
                    "spoken": rep,
                    "ipa": rule.get("ipa") or "",
                    "mode": "ipa" if rule.get("ipa") else "respelling",
                    "source": f"owner_store_{loc}",
                })
            else:
                out_parts.append(tok)
            last = e_idx
        out_parts.append(working[last:])
        working = "".join(out_parts)

    # Layer 2: User lexicon + locked curated/Gemini rules (never overrides already-substituted store tokens)
    # Build merged lexicon with store tokens shielded via existing lexicon priority path if needed
    eng_res = apply_pronunciation_rules(
        display_text=working,
        voice_id=voice_id or loc,
        lexicon_entries=lexicon_entries,
        provider="ssml" if prov in ("azure", "azure-f0", "azure_speech") else "plain",
        include_curated_defaults=include_curated_defaults,
        voice_meta=voice_meta or {"locale": loc},
    )
    plain_text = eng_res["plain_text"] or working

    # Collect IPA overrides for Azure SSML & Google customPronunciations (hi-IN / en-IN only)
    ipa_map: Dict[str, str] = {}
    for r in (eng_res.get("applied_rules") or []):
        sp = _nfc(r.get("spoken") or r.get("display") or "")
        ip = _sanitize_ipa(str(r.get("ipa") or ""))
        if sp and ip and sp not in ipa_map:
            ipa_map[sp] = ip
    ipa_map.update(store_ipa_phrases)

    # Build Azure inner SSML cleanly with <phoneme alphabet="ipa" ph="..."> around matched IPA phrases
    ssml_inner = xml_escape(plain_text)
    if prov in ("azure", "azure-f0", "azure_speech") and ipa_map:
        ordered_phrases = sorted(ipa_map.keys(), key=len, reverse=True)
        ssml_pat = re.compile(
            rf"{_BOUNDARY_LEFT}({'|'.join(re.escape(p) for p in ordered_phrases)}){_BOUNDARY_RIGHT}"
        )
        chunks: List[str] = []
        cursor = 0
        for m in ssml_pat.finditer(plain_text):
            st, en = m.span()
            phrase = m.group(1)
            chunks.append(xml_escape(plain_text[cursor:st]))
            ph_ipa = ipa_map.get(phrase, "")
            if ph_ipa:
                chunks.append(
                    f'<phoneme alphabet="ipa" ph="{xml_escape(ph_ipa, quote=True)}">{xml_escape(phrase)}</phoneme>'
                )
            else:
                chunks.append(xml_escape(phrase))
            cursor = en
        chunks.append(xml_escape(plain_text[cursor:]))
        ssml_inner = "".join(chunks)

    google_custom: List[Dict[str, str]] = []
    if loc in ("hi-IN", "en-IN") and ipa_map:
        seen_g = set()
        for phrase, ph_ipa in ipa_map.items():
            if not phrase or not ph_ipa or phrase in seen_g:
                continue
            if re.search(rf"{_BOUNDARY_LEFT}{re.escape(phrase)}{_BOUNDARY_RIGHT}", plain_text):
                seen_g.add(phrase)
                google_custom.append({
                    "phrase": phrase,
                    "phoneticEncoding": "PHONETIC_ENCODING_IPA",
                    "pronunciation": ph_ipa,
                })
                if len(google_custom) >= 32:
                    break

    return {
        "plain_text": plain_text,
        "ssml_inner": ssml_inner,
        "google_custom_pronunciations": google_custom,
        "applied_rules": applied_store + list(eng_res.get("applied_rules") or []),
    }
