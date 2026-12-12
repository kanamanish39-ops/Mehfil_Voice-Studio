"""
Mehfil Voice Studio - Hindustani Talaffuz Engine & Persistent Pronunciation Memory
===================================================================================
Manages:
1. Dual-synced persistent Pronunciation Memory (`data/pronunciation_memory.json` +
   SQLite `data/pronunciation_memory.db`) storing normalized `{id, original,
   phonetic_tts, rule_note, voice_locale, usage_count, updated_at}` rules.
2. Unicode-boundary-aware pre-synthesis normalization (`apply_pronunciation_memory`)
   called at the start of recitation synthesis and single-line preview, sorting
   longest-first and incrementing `usage_count`.
3. True TTS-Acoustic Candidate Generator (`suggest_phonetic_candidates`) returning
   4-5 native-script, TTS-playable respellings (Classical Nuqta + Izafat,
   Syllable-Segmented/Meter-Paced, Schwa/Virama-Corrected, Diacritized Urdu
   Nastaliq <-> Devanagari Cross-Script, and Hinglish Fallback) without IPA slashes.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import unicodedata
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.config import BASE_DIR, DATA_DIR, EXPORTS_DIR, OUTPUT_STATIC_DIR, STATIC_DIR

MEMORY_FILE = DATA_DIR / "pronunciation_memory.json"
MEMORY_DB_FILE = DATA_DIR / "pronunciation_memory.db"
DATA_DIR.mkdir(parents=True, exist_ok=True)

_MEMORY_LOCK = threading.RLock()
_MEMORY_CACHE: Optional[List[Dict[str, Any]]] = None

# Unicode-aware word boundary characters (letters, digits, underscore + Devanagari + Arabic/Urdu + nukta/matras)
_UNICODE_WORD_CHAR = r"[\w\u0900-\u097F\u0600-\u06FF]"
_HAS_DEV_RE = re.compile(r"[\u0900-\u097F]")
_HAS_URDU_RE = re.compile(r"[\u0600-\u06FF]")
_HAS_LATIN_RE = re.compile(r"[A-Za-z]")


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", re.sub(r"[\u200b\ufeff]", "", text or "")).strip()


def _detect_script(text: str) -> str:
    if _HAS_URDU_RE.search(text) and not _HAS_DEV_RE.search(text):
        return "urdu"
    if _HAS_DEV_RE.search(text):
        return "devanagari"
    if _HAS_LATIN_RE.search(text):
        return "latin"
    return "mixed"


def _detect_language(text: str) -> str:
    scr = _detect_script(text)
    if scr == "urdu":
        return "urdu"
    if scr == "devanagari":
        return "hindi"
    if scr == "latin":
        return "hinglish"
    return "hindi"


def _default_locale_for_text(text: str, language: Optional[str] = None) -> str:
    lang = (language or "").lower()
    if lang.startswith("ur") or _detect_script(text) == "urdu":
        return "ur-IN"
    if lang.startswith("en-in"):
        return "en-IN"
    return "hi-IN"


def _normalize_record(rec: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    orig = _nfc(str(rec.get("original") or rec.get("original_word") or rec.get("word") or ""))
    phon = _nfc(str(rec.get("phonetic_tts") or rec.get("verified_phonetic") or rec.get("pronunciation") or ""))
    if not orig or not phon:
        return None

    orig_script = _detect_script(orig)
    norm_key = orig.lower() if orig_script in ("latin", "mixed") else orig
    language = str(rec.get("language") or _detect_language(phon)).strip().lower()
    script = str(rec.get("script") or _detect_script(phon)).strip().lower()
    voice_locale = str(rec.get("voice_locale") or _default_locale_for_text(phon, language)).strip()
    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
    updated_at = str(rec.get("updated_at") or rec.get("created_at") or now_iso)
    created_at = str(rec.get("created_at") or updated_at)
    rule_note = str(rec.get("rule_note") or "").strip() or f"{script.capitalize()} Talaffuz"

    try:
        usage_count = max(0, int(rec.get("usage_count") or 0))
    except Exception:
        usage_count = 0

    paired_dev = _nfc(rec.get("paired_devanagari") or "")
    paired_ur = _nfc(rec.get("paired_urdu") or "")
    paired_ur_voc = _nfc(rec.get("paired_urdu_vocalized") or "")
    paired_orig_ur = _nfc(rec.get("paired_original_urdu") or "")

    return {
        "id": str(rec.get("id") or f"mem_{uuid.uuid4().hex[:10]}"),
        "original": orig,
        "phonetic_tts": phon,
        "rule_note": rule_note,
        "voice_locale": voice_locale,
        "usage_count": usage_count,
        "updated_at": updated_at,
        # Dual-script sync fields (Hindi + Urdu Nastaliq stored together for all agents)
        "paired_devanagari": paired_dev,
        "paired_urdu": paired_ur,
        "paired_urdu_vocalized": paired_ur_voc,
        "paired_original_urdu": paired_orig_ur,
        # Canonical / backward-compatible aliases
        "original_word": orig,
        "normalized_key": norm_key,
        "verified_phonetic": phon,
        "language": language,
        "script": script,
        "voice_engine": str(rec.get("voice_engine") or "edge_tts").strip(),
        "voice_id": str(rec.get("voice_id") or "").strip(),
        "created_at": created_at,
    }


def _derive_dual_script_pairs(original_word: str, verified_phonetic: str) -> Dict[str, str]:
    """
    Computes both dotted Devanagari and Urdu Nastaliq forms for any Pronunciation Memory rule
    so saving once immediately teaches Hindi, Urdu, Hinglish, and cloned voice agents.
    """
    orig = _nfc(original_word)
    phon = _nfc(verified_phonetic)
    phon_script = _detect_script(phon)
    orig_script = _detect_script(orig)

    paired_dev = ""
    paired_ur = ""
    paired_ur_voc = ""
    paired_orig_ur = ""

    try:
        from backend.talaffuz_tutor import _apply_vocalized_urdu_nastaliq, _convert_stage3_to_vocalized_urdu, _strip_diacritics_for_wire
        from backend.services.script_converter import convert_script
        from backend.urdu_tutor import get_tutor_entry

        if phon_script == "devanagari":
            paired_dev = phon
            clean_bare = phon.rstrip("।.!?").strip()
            entry = get_tutor_entry(clean_bare) or get_tutor_entry(orig)
            if entry and entry.get("word_ur"):
                paired_ur = _nfc(entry["word_ur"])
                paired_ur_voc = _nfc(entry.get("word_ur_vocalized") or paired_ur)
            else:
                voc_ur = _convert_stage3_to_vocalized_urdu(clean_bare)
                paired_ur_voc = voc_ur
                paired_ur = _strip_diacritics_for_wire(voc_ur)
        elif phon_script == "urdu":
            paired_ur_voc = _apply_vocalized_urdu_nastaliq(phon)
            paired_ur = _strip_diacritics_for_wire(paired_ur_voc)
            conv_hi = convert_script(paired_ur, target_mode="hindi", apply_memory_check=False)
            paired_dev = _nfc(conv_hi.get("converted_text") or "")
        else:
            conv_hi = convert_script(phon, target_mode="hindi", apply_memory_check=False)
            paired_dev = _nfc(conv_hi.get("converted_text") or "")
            voc_ur = _convert_stage3_to_vocalized_urdu(paired_dev or phon)
            paired_ur_voc = voc_ur
            paired_ur = _strip_diacritics_for_wire(voc_ur)

        if orig:
            if orig_script == "urdu":
                paired_orig_ur = _strip_diacritics_for_wire(orig)
            else:
                orig_voc = _convert_stage3_to_vocalized_urdu(orig)
                paired_orig_ur = _strip_diacritics_for_wire(orig_voc)
    except Exception:
        pass

    return {
        "paired_devanagari": paired_dev,
        "paired_urdu": paired_ur,
        "paired_urdu_vocalized": paired_ur_voc,
        "paired_original_urdu": paired_orig_ur,
    }


def _init_sqlite_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(MEMORY_DB_FILE), timeout=10)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS pronunciation_memory (
            id TEXT PRIMARY KEY,
            original TEXT NOT NULL,
            normalized_key TEXT NOT NULL UNIQUE,
            phonetic_tts TEXT NOT NULL,
            rule_note TEXT NOT NULL DEFAULT '',
            voice_locale TEXT NOT NULL DEFAULT 'hi-IN',
            voice_engine TEXT NOT NULL DEFAULT 'edge_tts',
            voice_id TEXT NOT NULL DEFAULT '',
            script TEXT NOT NULL DEFAULT 'devanagari',
            language TEXT NOT NULL DEFAULT 'hindi',
            usage_count INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL
        )
        """
    )
    conn.commit()
    return conn


def _sync_sqlite_unlocked(items: List[Dict[str, Any]]) -> None:
    try:
        with _init_sqlite_conn() as conn:
            conn.execute("DELETE FROM pronunciation_memory")
            conn.executemany(
                """
                INSERT INTO pronunciation_memory (
                    id, original, normalized_key, phonetic_tts, rule_note,
                    voice_locale, voice_engine, voice_id, script, language,
                    usage_count, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        it["id"],
                        it["original"],
                        it["normalized_key"],
                        it["phonetic_tts"],
                        it["rule_note"],
                        it["voice_locale"],
                        it["voice_engine"],
                        it["voice_id"],
                        it["script"],
                        it["language"],
                        int(it.get("usage_count", 0)),
                        it["updated_at"],
                    )
                    for it in items
                ],
            )
            conn.commit()
    except Exception as exc:
        print(f"[PHONETIC-MEMORY] SQLite sync warning: {exc}")


def _load_memory_unlocked() -> List[Dict[str, Any]]:
    global _MEMORY_CACHE
    if _MEMORY_CACHE is not None:
        return _MEMORY_CACHE

    items: List[Dict[str, Any]] = []
    seen_keys: set[str] = set()
    migrated = False

    if MEMORY_FILE.exists():
        try:
            raw = json.loads(MEMORY_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                for rec in raw:
                    if not isinstance(rec, dict):
                        continue
                    norm = _normalize_record(rec)
                    if not norm:
                        continue
                    nk = norm["normalized_key"]
                    if nk in seen_keys:
                        continue
                    seen_keys.add(nk)
                    if "phonetic_tts" not in rec or "usage_count" not in rec or "original" not in rec:
                        migrated = True
                    items.append(norm)
        except Exception as exc:
            print(f"[PHONETIC-MEMORY] Warning reading {MEMORY_FILE.name}: {exc}")
    elif MEMORY_DB_FILE.exists():
        try:
            with _init_sqlite_conn() as conn:
                conn.row_factory = sqlite3.Row
                rows = conn.execute("SELECT * FROM pronunciation_memory ORDER BY updated_at ASC").fetchall()
                for row in rows:
                    norm = _normalize_record(dict(row))
                    if norm and norm["normalized_key"] not in seen_keys:
                        seen_keys.add(norm["normalized_key"])
                        items.append(norm)
            migrated = bool(items)
        except Exception as exc:
            print(f"[PHONETIC-MEMORY] Warning reading SQLite store: {exc}")

    if migrated:
        MEMORY_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    _sync_sqlite_unlocked(items)

    _MEMORY_CACHE = items
    return _MEMORY_CACHE


def _persist_memory_unlocked(items: List[Dict[str, Any]]) -> None:
    global _MEMORY_CACHE
    _MEMORY_CACHE = list(items)
    MEMORY_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
    _sync_sqlite_unlocked(items)


def _invalidate_runtime_caches(clear_audio_cache: bool = True) -> None:
    """
    Clears compiler caches, Hinglish caches, and cached single-word audio previews
    immediately after any Pronunciation Memory mutation.
    """
    try:
        from backend.phonetic_trainer import clear_compiler_caches
        clear_compiler_caches()
    except Exception:
        pass
    try:
        from backend.hinglish_engine import flush_hinglish_engine_cache
        flush_hinglish_engine_cache()
    except Exception:
        pass
    try:
        from backend.universal_phonetics import sync_all_phonetic_agents
        sync_all_phonetic_agents(flush_disk=True)
    except Exception:
        pass
    try:
        from backend.ime_predictor import invalidate_ime_predictor_cache
        invalidate_ime_predictor_cache()
    except Exception:
        pass

    if clear_audio_cache:
        for folder, pattern in ((EXPORTS_DIR, "word_preview_*.mp3"),):
            try:
                if folder.exists():
                    for f in folder.glob(pattern):
                        f.unlink(missing_ok=True)
            except Exception:
                pass
        try:
            from backend.tts_engine import invalidate_tts_audio_cache
            invalidate_tts_audio_cache("phonetic_memory_updated")
        except Exception:
            pass


def list_memory_rules() -> List[Dict[str, Any]]:
    """Returns persisted pronunciation memory items ordered newest-first."""
    with _MEMORY_LOCK:
        items = list(_load_memory_unlocked())
    return list(reversed(items))


def save_memory_rule(
    original_word: str,
    verified_phonetic: str,
    *,
    rule_note: Optional[str] = None,
    voice_locale: Optional[str] = None,
    language: Optional[str] = None,
    script: Optional[str] = None,
    voice_engine: Optional[str] = None,
    voice_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Saves or updates a verified pronunciation mapping in JSON + SQLite and clears caches."""
    orig = _nfc(original_word)
    phon = _nfc(verified_phonetic)
    if not orig or not phon:
        raise ValueError("Both original word and verified phonetic spelling are required.")

    orig_script = _detect_script(orig)
    norm_key = orig.lower() if orig_script in ("latin", "mixed") else orig
    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
    resolved_script = (script or _detect_script(phon)).strip().lower()
    resolved_lang = (language or _detect_language(phon)).strip().lower()
    resolved_locale = (voice_locale or _default_locale_for_text(phon, resolved_lang)).strip()
    resolved_note = (rule_note or "").strip() or f"{resolved_script.capitalize()} Talaffuz"
    dual_pairs = _derive_dual_script_pairs(orig, phon)

    with _MEMORY_LOCK:
        items = list(_load_memory_unlocked())
        existing_idx = next(
            (idx for idx, it in enumerate(items) if it.get("normalized_key") == norm_key),
            None,
        )
        prev_usage = int(items[existing_idx].get("usage_count", 0)) if existing_idx is not None else 0
        prev_created = items[existing_idx].get("created_at", now_iso) if existing_idx is not None else now_iso
        record = {
            "id": items[existing_idx]["id"] if existing_idx is not None else f"mem_{uuid.uuid4().hex[:10]}",
            "original": orig,
            "phonetic_tts": phon,
            "rule_note": resolved_note,
            "voice_locale": resolved_locale,
            "usage_count": prev_usage,
            "updated_at": now_iso,
            "paired_devanagari": dual_pairs["paired_devanagari"],
            "paired_urdu": dual_pairs["paired_urdu"],
            "paired_urdu_vocalized": dual_pairs["paired_urdu_vocalized"],
            "paired_original_urdu": dual_pairs["paired_original_urdu"],
            "original_word": orig,
            "normalized_key": norm_key,
            "verified_phonetic": phon,
            "language": resolved_lang,
            "script": resolved_script,
            "voice_engine": (voice_engine or "edge_tts").strip(),
            "voice_id": (voice_id or "").strip(),
            "created_at": prev_created,
        }
        if existing_idx is not None:
            items[existing_idx] = record
        else:
            items.append(record)
        _persist_memory_unlocked(items)

    _invalidate_runtime_caches(clear_audio_cache=True)
    return {
        "success": True,
        "item": record,
        "dual_script_synced": True,
        "count": len(items),
        "message": "Saved to Pronunciation Memory (Devanagari & Urdu Nastaliq synced across all agents)",
    }


def update_memory_rule(
    rule_id: str,
    *,
    phonetic_tts: str,
    original: Optional[str] = None,
    rule_note: Optional[str] = None,
    voice_locale: Optional[str] = None,
    voice_engine: Optional[str] = None,
    voice_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Edits an existing Pronunciation Memory record in place and busts caches."""
    target = _nfc(rule_id)
    new_phon = _nfc(phonetic_tts)
    if not target or not new_phon:
        raise ValueError("Rule ID and phonetic_tts are required.")

    now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
    updated_rec: Optional[Dict[str, Any]] = None

    with _MEMORY_LOCK:
        items = list(_load_memory_unlocked())
        idx = next((i for i, it in enumerate(items) if it.get("id") == target), None)
        if idx is None:
            return {"success": False, "updated": False, "id": rule_id, "count": len(items)}

        cur = dict(items[idx])
        orig = _nfc(original) if original and _nfc(original) else cur["original"]
        orig_script = _detect_script(orig)
        norm_key = orig.lower() if orig_script in ("latin", "mixed") else orig
        new_script = _detect_script(new_phon)
        new_lang = _detect_language(new_phon)
        dual_pairs = _derive_dual_script_pairs(orig, new_phon)

        cur.update({
            "original": orig,
            "original_word": orig,
            "normalized_key": norm_key,
            "phonetic_tts": new_phon,
            "verified_phonetic": new_phon,
            "paired_devanagari": dual_pairs["paired_devanagari"],
            "paired_urdu": dual_pairs["paired_urdu"],
            "paired_urdu_vocalized": dual_pairs["paired_urdu_vocalized"],
            "paired_original_urdu": dual_pairs["paired_original_urdu"],
            "script": new_script,
            "language": new_lang,
            "rule_note": (rule_note if rule_note is not None else cur.get("rule_note", "")).strip() or f"{new_script.capitalize()} Talaffuz",
            "voice_locale": (voice_locale or cur.get("voice_locale") or _default_locale_for_text(new_phon, new_lang)).strip(),
            "voice_engine": (voice_engine or cur.get("voice_engine") or "edge_tts").strip(),
            "voice_id": (voice_id if voice_id is not None else cur.get("voice_id") or "").strip(),
            "updated_at": now_iso,
        })
        items[idx] = cur
        updated_rec = cur
        _persist_memory_unlocked(items)
        count = len(items)

    _invalidate_runtime_caches(clear_audio_cache=True)
    return {
        "success": True,
        "updated": True,
        "item": updated_rec,
        "count": count,
    }


def delete_memory_rule(rule_id: str) -> Dict[str, Any]:
    """Deletes a pronunciation memory record by id (or normalized key) and clears caches."""
    target = _nfc(rule_id)
    if not target:
        return {"success": False, "deleted": False, "id": rule_id, "count": len(list_memory_rules())}

    removed_item: Optional[Dict[str, Any]] = None
    with _MEMORY_LOCK:
        items = list(_load_memory_unlocked())
        kept: List[Dict[str, Any]] = []
        for it in items:
            if removed_item is None and (
                it.get("id") == target
                or it.get("normalized_key") == target.lower()
                or it.get("original") == target
            ):
                removed_item = it
                continue
            kept.append(it)
        if removed_item is not None:
            _persist_memory_unlocked(kept)
        count = len(kept)

    if removed_item is not None:
        _invalidate_runtime_caches(clear_audio_cache=True)

    return {
        "success": removed_item is not None,
        "deleted": removed_item is not None,
        "id": rule_id,
        "removed": removed_item,
        "count": count,
    }


def apply_pronunciation_memory(
    script_text: str,
    *,
    increment_usage: bool = True,
    target_script: Optional[str] = None,
    vocalize_urdu: bool = False,
) -> Tuple[str, List[Dict[str, Any]]]:
    """
    Replaces matched Pronunciation Memory entries across Devanagari, Urdu, and Latin text
    using Unicode-aware word boundaries (`(?<![\\w\\u0900-\\u097F\\u0600-\\u06FF])`)
    ordered longest-first, honoring optional `target_script` dual-script pairs
    (`devanagari` <-> `urdu` Nastaliq) and optionally incrementing `usage_count`.
    """
    if not script_text or not script_text.strip():
        return script_text, []

    ts = (target_script or "").strip().lower()
    with _MEMORY_LOCK:
        items = list(_load_memory_unlocked())
        if not items:
            return unicodedata.normalize("NFC", script_text), []

        work = unicodedata.normalize("NFC", script_text)
        applied: List[Dict[str, Any]] = []
        matched_ids: set[str] = set()

        # Longest phrases/words first (e.g., "तह्त-उल-लफ़्ज़" before "लफ़्ज़")
        sorted_items = sorted(items, key=lambda rec: len(rec["original"]), reverse=True)
        for rec in sorted_items:
            orig = rec["original"]
            phon = rec["phonetic_tts"]
            if ts == "urdu":
                if vocalize_urdu:
                    chosen_phon = rec.get("paired_urdu_vocalized") or rec.get("paired_urdu") or ""
                else:
                    chosen_phon = rec.get("paired_urdu") or rec.get("paired_urdu_vocalized") or ""
                if not chosen_phon:
                    derived = _derive_dual_script_pairs(orig, phon)
                    chosen_phon = (
                        (derived["paired_urdu_vocalized"] or derived["paired_urdu"])
                        if vocalize_urdu
                        else (derived["paired_urdu"] or derived["paired_urdu_vocalized"])
                    ) or phon
                phon = chosen_phon
            elif ts == "devanagari" and _detect_script(phon) == "urdu":
                chosen_phon = rec.get("paired_devanagari") or ""
                if not chosen_phon:
                    derived = _derive_dual_script_pairs(orig, phon)
                    chosen_phon = derived["paired_devanagari"] or phon
                phon = chosen_phon

            candidates_to_match = [orig]
            orig_ur = _nfc(rec.get("paired_original_urdu") or "")
            if orig_ur and orig_ur != orig and ts == "urdu":
                candidates_to_match.append(orig_ur)

            for cand_orig in candidates_to_match:
                flags = re.IGNORECASE if _detect_script(cand_orig) in ("latin", "mixed") else 0
                pat = re.compile(
                    rf"(?<!{_UNICODE_WORD_CHAR})" + re.escape(cand_orig) + rf"(?!{_UNICODE_WORD_CHAR})",
                    flags=flags,
                )
                m = pat.search(work)
                if m:
                    matched_str = m.group(0)
                    work, hits = pat.subn(lambda _: phon, work)
                    if hits > 0:
                        matched_ids.add(rec["id"])
                        next_usage = int(rec.get("usage_count", 0)) + (1 if increment_usage else 0)
                        applied.append({
                            "id": rec["id"],
                            "word": cand_orig,
                            "original": orig,
                            "matched": matched_str,
                            "pronunciation": phon,
                            "phonetic_tts": phon,
                            "rule_note": rec.get("rule_note", ""),
                            "voice_locale": rec.get("voice_locale", ""),
                            "usage_count": next_usage,
                            "category": "pronunciation_memory",
                            "language": rec.get("language", ""),
                            "script": rec.get("script", ""),
                        })
                        break

        if increment_usage and matched_ids:
            now_iso = datetime.now().astimezone().isoformat(timespec="seconds")
            changed = False
            for rec in items:
                if rec["id"] in matched_ids:
                    rec["usage_count"] = int(rec.get("usage_count", 0)) + 1
                    rec["updated_at"] = now_iso
                    changed = True
            if changed:
                _persist_memory_unlocked(items)

    return work, applied


# ---------------------------------------------------------------------------
# True Hindustani Talaffuz Engine (4-5 Native-Script Acoustic Candidates)
# ---------------------------------------------------------------------------
# tuple format: (tts_text, display_label, linguistic_rule)

_CURATED_TALAFUZ_CANDIDATES: Dict[str, List[Tuple[str, str, str]]] = {
    "गजल": [
        ("ग़ज़ल", "ग़ज़ल (Nuqta Uvular 'Gh' + 'Z')", "Restores Urdu nuqta (ग़ / ज़) for authentic ghazal diction"),
        ("ग़-ज़ल", "ग़-ज़ल (Syllable-Paced)", "Gently paces the uvular 'ग़' onset before 'ज़ल'"),
        ("ग़ज़ल्", "ग़ज़ल् (Schwa-Dropped Coda)", "Crisp final 'ल्' consonant closure without trailing '-uh'"),
        ("غَزَل", "غَزَل (Diacritized Urdu Nastaliq)", "Native Nastaliq with zabar aerab for ur-IN neural voices"),
        ("ghazal", "ghazal (Roman Phonetic Cue)", "Vowel-clear Hinglish cue for Roman/en-IN synthesis"),
    ],
    "ग़ज़ल": [
        ("ग़ज़ल", "ग़ज़ल (Nuqta Uvular 'Gh' + 'Z')", "Canonical Urdu nuqta spelling for native Hindi TTS"),
        ("ग़-ज़ल", "ग़-ज़ल (Syllable-Paced)", "Prevents slurring 'ग़' and 'ज़ल' in fast meter"),
        ("ग़ज़ल्", "ग़ज़ल् (Schwa-Dropped Coda)", "Crisp closing 'ल्' articulation via terminal virama"),
        ("غَزَل", "غَزَل (Diacritized Urdu Nastaliq)", "Native Nastaliq with zabar aerab for ur-IN neural voices"),
        ("गज़ल", "गज़ल (Nuqta-Light Hindi)", "Relaxes guttural 'ग़' on local engines while keeping crisp 'ज़'"),
    ],
    "कयामत": [
        ("क़यामत", "क़यामत (Nuqta Uvular 'Q')", "Restores uvular 'क़' stop for authentic classical diction"),
        ("क़या-मत", "क़या-मत (Syllable-Segmented)", "Separates stressed long 'या' from closing 'मत'"),
        ("क़यामत्", "क़यामत् (Schwa-Dropped Coda)", "Prevents neural TTS from adding an extra vowel after 'त'"),
        ("قَیَامَت", "قَیَامَت (Diacritized Urdu Nastaliq)", "Full zabar Nastaliq spelling for ur-IN voices"),
        ("कयामत", "कयामत (Plain Hindi Devanagari)", "Clean un-nuqta Devanagari fallback for local Hindi models"),
    ],
    "क़यामत": [
        ("क़यामत", "क़यामत (Nuqta Uvular 'Q')", "Canonical uvular 'क़' spelling for native Hindi neural TTS"),
        ("क़या-मत", "क़या-मत (Syllable-Segmented)", "Meter-paced syllable boundary around long 'या'"),
        ("क़यामत्", "क़यामत् (Schwa-Dropped Coda)", "Explicit terminal halant for crisp final 'त्'"),
        ("قَیَامَت", "قَیَامَت (Diacritized Urdu Nastaliq)", "Full zabar Nastaliq spelling for ur-IN voices"),
        ("कयामत", "कयामत (Nuqta-Light Hindi)", "Relaxes uvular 'क़' on cloned/local engines"),
    ],
    "खुदा": [
        ("ख़ुदा", "ख़ुदा (Nuqta Breathy 'Kh')", "Restores Perso-Arabic fricative 'ख़' instead of aspirated 'ख'"),
        ("ख़ु-दा", "ख़ु-दा (Syllable-Segmented)", "Prevents swallowing the short 'उ' vowel before 'दा'"),
        ("ख़ुदाऽ", "ख़ुदाऽ (Meter-Elongated 'Aa')", "Holds final open 'आ' syllable in dramatic emotional couplets"),
        ("خُدَا", "خُدَا (Diacritized Urdu Nastaliq)", "Includes pesh diacritic so Urdu TTS hits exact /xʊdɑː/"),
        ("खुदा", "खुदा (Soft Hindi Fallback)", "Plain Hindi Devanagari fallback for softer local articulation"),
    ],
    "ख़ुदा": [
        ("ख़ुदा", "ख़ुदा (Nuqta Breathy 'Kh')", "Canonical fricative 'ख़' spelling"),
        ("ख़ु-दा", "ख़ु-दा (Syllable-Segmented)", "Paces short 'ख़ु' onset before long 'दा'"),
        ("خُدَا", "خُدَا (Diacritized Urdu Nastaliq)", "Includes pesh diacritic for exact Urdu /xʊdɑː/ cadence"),
        ("खुदा", "खुदा (Plain Hindi Devanagari)", "Standard Devanagari fallback"),
        ("ख़ुदाऽ", "ख़ुदाऽ (Meter-Elongated 'Aa')", "Sustained final vowel hold for emotional poetry"),
    ],
    "जुनून-ए-जवानी": [
        ("जुनूने-जवानी", "जुनूने-जवानी (Connected Izafat '-e-')", "Smoothly blends '-ए-' izafat onto 'जुनून' so TTS doesn't say 'ay'"),
        ("जुनून-ए-जवानी", "जुनून-ए-जवानी (Hyphenated Izafat)", "Explicit rhythmic izafat pause between words"),
        ("जुनूने जवानी", "जुनूने जवानी (Spaced Izafat Flow)", "Natural lyrical flow without hyphenated staccato"),
        ("جُنُونِ جَوَانِی", "جُنُونِ جَوَانِی (Urdu Zer-e-Izafat)", "Exact Arabic zer below نِ for authentic Urdu izafat"),
        ("junoon-e-jawaani", "junoon-e-jawaani (Roman Flow)", "Indian-phonetic Roman spelling preserving long vowels"),
    ],
    "मुसलसल": [
        ("मुसलसल", "मुसलसल (Fluent Devanagari)", "Standard Devanagari for natural rhythmic reading"),
        ("मुसल-सल", "मुसल-सल (Syllable-Segmented)", "Prevents neural TTS from swallowing medial 'ल' schwa"),
        ("मु-सल-सल", "मु-सल-सल (Meter-Paced Three-Beat)", "Even 3-beat syllable pacing across fast verses"),
        ("मुसलसल्", "मुसलसल् (Schwa-Dropped Coda)", "Crisp final 'ल्' closure without trailing vowel"),
        ("مُسَلْسَل", "مُسَلْسَل (Diacritized Urdu Nastaliq)", "Full pesh+zabar+jazm aerab for crisp ur-IN delivery"),
    ],
    "तह्त-उल-लफ़्ज़": [
        ("तहतुल-लफ़्ज़", "तहतुल-लफ़्ज़ (Sandhi Compound Flow)", "Connects '-उल-' smoothly to match classical stage delivery"),
        ("तह्त-उल-लफ़्-ज़", "तह्त-उल-लफ़्-ज़ (Cluster-Segmented)", "Prevents swallowing half 'ह्' or closing 'फ़्-ज़' cluster"),
        ("तह्तुल लफ़्ज़", "तह्तुल लफ़्ज़ (Spaced Compound)", "Separates 'तह्तुल' and 'लफ़्ज़' for effortless breath pacing"),
        ("تَحْتُ اللَّفْظ", "تَحْتُ اللَّفْظ (Diacritized Urdu Nastaliq)", "Native Arabic definite article + tashdeed for ur-IN voices"),
        ("तह्-तुल-लफ़्-ज़", "तह्-तुल-लफ़्-ज़ (Explicit Virama Split)", "Separates every heavy conjunct with virama+hyphen cues"),
    ],
    "नज़्म": [
        ("नज़्म", "नज़्म (Nuqta Conjunct Devanagari)", "Authentic 'ज़' + 'म' conjunct spelling"),
        ("नज़्-म", "नज़्-म (Virama Cluster-Split)", "Explicit 'ज़्-म' break stops Edge-TTS from dropping final 'म'"),
        ("नज़म", "नज़म (Anaptyctic Epenthetic Form)", "Slight vocalic release when cluster sounds clipped"),
        ("نَظْم", "نَظْم (Diacritized Urdu Nastaliq)", "Zabar + jazm Nastaliq spelling for ur-IN voices"),
        ("नज्म", "नज्म (Nuqta-Light Conjunct)", "Soft 'ज्' fallback when 'ज़्' distorts on clones"),
    ],
    "नज्म": [
        ("नज़्म", "नज़्म (Nuqta Conjunct Devanagari)", "Restores 'ज़' alveolar fricative in 'नज़्म'"),
        ("नज़्-म", "नज़्-म (Virama Cluster-Split)", "Explicit 'ज़्-म' break prevents clipped final 'म'"),
        ("नज़म", "नज़म (Clear Medial Release)", "Avoids rushed consonant cluster"),
        ("نَظْم", "نَظْم (Diacritized Urdu Nastaliq)", "Native Nastaliq with jazm for ur-IN neural TTS"),
        ("नज्म", "नज्म (Plain Devanagari)", "Plain un-nuqta Hindi spelling"),
    ],
    "वक्त": [
        ("वक़्त", "वक़्त (Nuqta Uvular 'Q')", "Restores classical 'क़्' stop in 'वक़्त'"),
        ("वक़्-त", "वक़्-त (Virama Coda-Split)", "Explicit 'क़्-त' hyphen stops 'त' from being clipped"),
        ("वक़त्", "वक़त् (Balanced Coda Closure)", "Releases medial cluster cleanly while keeping crisp 'त्'"),
        ("وَقْت", "وَقْت (Diacritized Urdu Nastaliq)", "Native Urdu spelling with zabar + jazm aerab"),
        ("वक्-त", "वक्-त (Nuqta-Light Split)", "Smooth 'क्-त' articulation for local Indic models"),
    ],
    "वक़्त": [
        ("वक़्त", "वक़्त (Nuqta Uvular 'Q')", "Canonical classical 'वक़्त' spelling"),
        ("वक़्-त", "वक़्-त (Virama Coda-Split)", "Explicit 'क़्-त' split stops Edge-TTS clipping final 'त'"),
        ("वक़त्", "वक़त् (Balanced Coda Closure)", "Prevents heavy 'क़्त' cluster rush"),
        ("وَقْت", "وَقْت (Diacritized Urdu Nastaliq)", "Native Urdu Nastaliq with aerab"),
        ("वक्-त", "वक्-त (Nuqta-Light Split)", "Local-engine-friendly 'क' + explicit 'त'"),
    ],
    "अक्स": [
        ("अक्स", "अक्स (Standard Devanagari)", "Clean native Devanagari spelling"),
        ("अक्-स", "अक्-स (Virama Cluster-Split)", "Explicit 'क्-स' break ensures final 'स' is not swallowed"),
        ("अकस्", "अकस् (Schwa-Timed Coda)", "Balances 'क' and crisp final 'स्'"),
        ("عَکْس", "عَکْس (Diacritized Urdu Nastaliq)", "Native Urdu spelling with ain + zabar + jazm"),
        ("अक़्स", "अक़्स (Deep Guttural Variant)", "Slightly deeper 'क़्' stop if preferred in classic recitation"),
    ],
    "इश्क": [
        ("इश्क़", "इश्क़ (Nuqta Uvular 'Q')", "Restores classical uvular 'क़' ending in 'इश्क़'"),
        ("इश्-क़", "इश्-क़ (Syllable-Segmented)", "Prevents fusing 'श्क़' so both 'श' and 'क़' ring cleanly"),
        ("इशक़", "इशक़ (Full-Schwa Articulation)", "Gives 'श' brief breathing room before 'क़'"),
        ("عِشْق", "عِشْق (Diacritized Urdu Nastaliq)", "Zer + jazm Nastaliq spelling for ur-IN voices"),
        ("इश्क", "इश्क (Local Veena/XTTS Form)", "Relaxes 'क़' into 'क' for clean local neural articulation"),
    ],
    "इश्क़": [
        ("इश्क़", "इश्क़ (Nuqta Uvular 'Q')", "Canonical classical 'इश्क़' spelling"),
        ("इश्-क़", "इश्-क़ (Syllable-Segmented)", "Clear 'इश्' + 'क़' separation prevents rushed coda"),
        ("इशक़", "इशक़ (Full-Schwa Articulation)", "Prevents swallowed medial sibilant"),
        ("عِشْق", "عِشْق (Diacritized Urdu Nastaliq)", "Zer + jazm Nastaliq spelling for ur-IN voices"),
        ("इश्क", "इश्क (Local Veena/XTTS Form)", "Local-model-friendly ending without harsh glottal clip"),
    ],
    "ख़ामोशी": [
        ("ख़ामोशी", "ख़ामोशी (Nuqta Breathy 'Kh')", "Authentic Urdu fricative 'ख़' for poetic hush"),
        ("ख़ा-मो-शी", "ख़ा-मो-शी (Meter-Paced Syllables)", "Slows each long syllable for dramatic melancholic meter"),
        ("ख़ामोशीऽ", "ख़ामोशीऽ (Lingering Vowel Ending)", "Extends final '-ई' softly at the end of a misra"),
        ("خَامُوشِی", "خَامُوشِی (Diacritized Urdu Nastaliq)", "Native Nastaliq with pesh aerab for ur-IN voices"),
        ("खामोशी", "खामोशी (Plain Devanagari)", "Smooth Hindi/XTTS Devanagari without guttural friction"),
    ],
    "khamoshi": [
        ("ख़ामोशी", "ख़ामोशी (Nuqta Devanagari)", "Primary native Devanagari with breathy 'ख़'"),
        ("ख़ा-मो-शी", "ख़ा-मो-शी (Syllable-Paced)", "Evens out 'ख़ा • मो • शी' pacing in Hindi TTS"),
        ("खामोशी", "खामोशी (Local Veena/Hindi Form)", "Smooth Devanagari for Veena/XTTS models"),
        ("خَامُوشِی", "خَامُوشِی (Diacritized Urdu Nastaliq)", "Native Nastaliq with aerab for ur-IN voices"),
        ("khaamoshee", "khaamoshee (Hinglish Long-Vowel)", "Prevents English 'kh/i' clipping on en-IN voices"),
    ],
    "ज़िंदगी": [
        ("ज़िंदगी", "ज़िंदगी (Nuqta Sahityik Devanagari)", "Authentic 'ज़' poetic Hindi spelling"),
        ("ज़िन्-द-गी", "ज़िन्-द-गी (Half-Na Syllable Split)", "Replaces anusvara with explicit half 'न्' + slow meter split"),
        ("ज़िन्दगी", "ज़िन्दगी (Half-Letter Conjunct)", "Crisp nasal hold on 'न्-द' without dragging vowels"),
        ("زِنْدَگِی", "زِنْدَگِی (Diacritized Urdu Nastaliq)", "Full zer + jazm + zabar Nastaliq form"),
        ("जिंदगी", "जिंदगी (Hard-J Hindi Variant)", "Plain 'ज' variant when crisp colloquial Hindi is wanted"),
    ],
    "zindagi": [
        ("ज़िंदगी", "ज़िंदगी (Nuqta Devanagari)", "Primary native Hindi neural spelling"),
        ("ज़िन्-द-गी", "ज़िन्-द-गी (Half-Na Syllable Split)", "Prevents swallowed middle syllable 'द'"),
        ("ज़िन्दगी", "ज़िन्दगी (Half-Letter Conjunct)", "Explicit nasal hold before 'द'"),
        ("زِنْدَگِی", "زِنْدَگِی (Diacritized Urdu Nastaliq)", "Native Nastaliq spelling for ur-IN voices"),
        ("zindagee", "zindagee (Hinglish Long-Vowel)", "Prevents clipped final '-ee' on en-IN voices"),
    ],
    "humare": [
        ("हमारे", "हमारे (Clean Devanagari)", "Standard native Devanagari for Hindi/Veena/XTTS TTS"),
        ("ह-मा-रे", "ह-मा-रे (Syllable-Segmented)", "Prevents fast skipping of initial short 'ह'"),
        ("हमारेऽ", "हमारेऽ (Sustained Cadence)", "Gently sustains long '-ए' at line endings"),
        ("ہَمَارَے", "ہَمَارَے (Diacritized Urdu Nastaliq)", "Native Nastaliq spelling for ur-IN voices"),
        ("hamaare", "hamaare (Hinglish Acoustic Cue)", "Fixes 'hum...' -> /həm/ instead of English 'hyoo-mair'"),
    ],
    "हमारे": [
        ("हमारे", "हमारे (Clean Devanagari)", "Canonical Devanagari spelling"),
        ("ह-मा-रे", "ह-मा-रे (Syllable-Segmented)", "Clear onset on short 'ह' before long 'मा'"),
        ("हमारै", "हमारै (Awadhi/Poetic Inflection)", "Slightly broader poetic diphthong"),
        ("ہَمَارَے", "ہَمَارَے (Diacritized Urdu Nastaliq)", "Native Nastaliq for Urdu voices"),
        ("hamaare", "hamaare (Hinglish Roman Fallback)", "Long-vowel Roman respelling for en-IN"),
    ],
    "मंज़िल": [
        ("मंज़िल", "मंज़िल (Nuqta 'ज़' = English 'z' Buzz: zoo/zebra/zero)", "With dot: ज़ loses the hard stop and becomes a smooth, continuous 'z' buzz like zoo, zebra, zero"),
        ("मन्-ज़िल", "मन्-ज़िल (Separated 'न्-ज़ि' Buzz)", "Prevents 'ंज' fusion on local models so 'ज़' keeps its smooth 'z' buzz"),
        ("मंज़िल्", "मंज़िल् (Schwa-Dropped Closing 'ल्')", "Smooth continuous 'z' buzz with crisp terminal 'ल्'"),
        ("مَنْزِل", "مَنْزِل (Diacritized Urdu Nastaliq)", "Native zay (ز) continuous buzz for ur-IN neural voices"),
        ("manzil", "manzil (Continuous 'z' Buzz Cue)", "Explicit English 'z' buzz (like zoo/zebra/zero) for Veena/Svara/en-IN voices"),
    ],
    "मंजिल": [
        ("मंज़िल", "मंज़िल (Restore 'ज़' = English 'z' Buzz: zoo/zero)", "Adds dot (nuqta): ज़ becomes smooth continuous 'z' buzz instead of hard 'j' stop"),
        ("मन्-ज़िल", "मन्-ज़िल (Separated 'न्-ज़ि' Buzz)", "Crisp 'न्-ज़ि' separation forcing smooth continuous 'z' buzz"),
        ("मंजिल", "मंजिल (Keep Hard 'ज' = English 'j': jug/jam)", "Without dot: ज keeps the hard stop sound like jug or jam"),
        ("مَنْزِل", "مَنْزِل (Diacritized Urdu Nastaliq)", "Native zay (ز) continuous buzz for ur-IN neural voices"),
        ("manzil", "manzil (Continuous 'z' Buzz Cue)", "Explicit 'z' (like zoo/zebra/zero) vs 'j' (jug/jam)"),
    ],
    "manzil": [
        ("मंज़िल", "मंज़िल (Nuqta 'ज़' = English 'z' Buzz: zoo/zebra/zero)", "Smooth continuous 'z' buzz on 'ज़' for Hindi neural TTS"),
        ("मन्-ज़िल", "मन्-ज़िल (Separated 'न्-ज़ि' Buzz)", "Avoids 'ंज' hard-J merge on local BPE voices"),
        ("مَنْزِل", "مَنْزِل (Diacritized Urdu Nastaliq)", "Native zay (ز) buzz for ur-IN voices"),
        ("manzil", "manzil (Continuous 'z' Buzz Cue)", "Explicit English 'z' buzz (zoo/zebra/zero) for Veena/Svara/en-IN"),
        ("man-zil", "man-zil (Syllable-Paced 'z' Cue)", "Gives explicit pause before smooth 'z' buzz"),
    ],
    "ज़ू": [
        ("ज़ू", "ज़ू (English 'z' Buzz: zoo)", "With dot: ज़ sounds like smooth continuous 'z' in zoo/zebra/zero"),
        ("ज़ूऽ", "ज़ूऽ (Sustained 'z' Vowel)", "Holds the smooth 'z' onset + 'oo' vowel cleanly"),
        ("زو", "زو (Native Urdu زو)", "Continuous Urdu zay (ز) buzz for ur-IN voices"),
        ("zoo", "zoo (Reference Continuous 'z' Buzz)", "Direct English 'z' continuous buzz benchmark"),
    ],
    "ज़ेबरा": [
        ("ज़ेबरा", "ज़ेबरा (English 'z' Buzz: zebra)", "With dot: ज़ sounds like smooth continuous 'z' in zoo/zebra/zero"),
        ("ज़े-बरा", "ज़े-बरा (Syllable-Paced 'z')", "Crisp onset on smooth 'ज़े' buzz"),
        ("زیبرا", "زیبرا (Native Urdu Nastaliq)", "Continuous Urdu zay (ز) buzz for ur-IN voices"),
        ("zebra", "zebra (Reference Continuous 'z' Buzz)", "Direct English 'z' continuous buzz benchmark"),
    ],
    "ज़ीरो": [
        ("ज़ीरो", "ज़ीरो (English 'z' Buzz: zero)", "With dot: ज़ sounds like smooth continuous 'z' in zoo/zebra/zero"),
        ("ज़ी-रो", "ज़ी-रो (Syllable-Paced 'z')", "Smooth continuous 'ज़' onset before 'रो'"),
        ("زیرو", "زیرو (Native Urdu Nastaliq)", "Continuous Urdu zay (ز) buzz for ur-IN voices"),
        ("zero", "zero (Reference Continuous 'z' Buzz)", "Direct English 'z' continuous buzz benchmark"),
    ],
    "जग": [
        ("जग", "जग (Hard 'ज' Stop: jug/jam)", "Without dot: ज keeps crisp hard stop like English 'j' in jug or jam"),
        ("जग्", "जग् (Crisp Coda)", "Hard 'ज' onset with crisp closing 'ग्'"),
        ("جگ", "جگ (Native Urdu ج)", "Hard Urdu jeem (ج) stop for ur-IN voices"),
        ("jug", "jug (Reference Hard 'j' Stop)", "Direct English 'j' hard stop benchmark"),
    ],
    "जैम": [
        ("जैम", "जैम (Hard 'ज' Stop: jug/jam)", "Without dot: ज keeps crisp hard stop like English 'j' in jug or jam"),
        ("जैम्", "जैम् (Crisp Coda)", "Hard 'ज' onset with crisp closing 'म्'"),
        ("جیم", "جیم (Native Urdu ج)", "Hard Urdu jeem (ج) stop for ur-IN voices"),
        ("jam", "jam (Reference Hard 'j' Stop)", "Direct English 'j' hard stop benchmark"),
    ],
    "बेरहम": [
        ("बेरेह्म", "बेरेह्म (Poetic Bay-rehm Flow)", "Replaces mechanical 'बे-र-हम': 'बे' as Bay + fused smooth '-रेह्म'"),
        ("बेरेहेम", "बेरेहेम (Bay + ra(n) + hem(lock) Glide)", "Explicit front vowels avoiding flat schwa stops"),
        ("बेरैह्म", "बेरैह्म (Open Front 'रै' + 'ह्म')", "Open front '/ɛ/' vowel on 'ra' (like ran) closing into 'hem'"),
        ("بے رحم", "بے رحم (Native Urdu Nastaliq)", "Native Urdu بے + رحم poetic cadence for ur-IN voices"),
        ("bayrehem", "bayrehem (En-IN Bay-reh-hem Cue)", "Be='Bay', ra='ran', hem='hemlock' for en-IN / Hinglish reciters"),
    ],
    "बे-रहम": [
        ("बेरेह्म", "बेरेह्म (Poetic Bay-rehm Flow)", "Smooth non-mechanical poetic cadence instead of separated 'बे-र-हम'"),
        ("बेरेहेम", "बेरेहेम (Bay + ra(n) + hem(lock) Glide)", "Smooth front vowels without chopped pauses"),
        ("बेरैह्म", "बेरैह्म (Open Front 'रै' + 'ह्म')", "Open front vowel on 'ra' (like ran) + 'hem'"),
        ("بے رحم", "بے رحم (Native Urdu Nastaliq)", "Native Urdu بے + رحم cadence for ur-IN voices"),
        ("bayrehem", "bayrehem (En-IN Bay-reh-hem Cue)", "Be='Bay', ra='ran', hem='hemlock' for en-IN reciters"),
    ],
    "berahem": [
        ("बेरेह्म", "बेरेह्म (Poetic Bay-rehm Flow)", "Avoids 3 even beats 'बे-र-हम'; 'बे'=Bay + fused '-रेह्म'"),
        ("बेरेहेम", "बेरेहेम (Bay + ra(n) + hem(lock) Glide)", "Smooth poetic Hinglish-to-Hindi cadence"),
        ("बेरैह्म", "बेरैह्म (Open Front 'रै' + 'ह्म')", "Open front vowel on 'ra' (like ran)"),
        ("بے رحم", "بے رحم (Native Urdu Nastaliq)", "Native Urdu بے + رحم cadence for ur-IN voices"),
        ("bayrehem", "bayrehem (En-IN Bay-reh-hem Cue)", "Be='Bay', ra='ran', hem='hemlock' for en-IN reciters"),
    ],
    "beraham": [
        ("बेरेह्म", "बेरेह्म (Poetic Bay-rehm Flow)", "Avoids mechanical 'बे-र-हम'; fused flowing cadence"),
        ("बेरैह्म", "बेरैह्म (Open Front 'रै' + 'ह्म')", "Open front vowel on 'ra' (like ran)"),
        ("بے رحم", "بے رحم (Native Urdu Nastaliq)", "Native Urdu بے + رحم cadence"),
        ("bayrehem", "bayrehem (En-IN Bay-reh-hem Cue)", "Be='Bay', ra='ran', hem='hemlock' for en-IN reciters"),
    ],
}

_NASAL_ANUSVARA_TO_HALF: Tuple[Tuple[re.Pattern, str], ...] = (
    (re.compile(r"ं(ज\u093c|ज़)"), r"न्\1"),
    (re.compile(r"ं([कखगघ])"), r"ङ्\1"),
    (re.compile(r"ं([चछजझ])"), r"ञ्\1"),
    (re.compile(r"ं([टठडढण])"), r"ण्\1"),
    (re.compile(r"ं([तथदधन])"), r"न्\1"),
    (re.compile(r"ं([पफबभम])"), r"म्\1"),
)

_DEV_TO_PLAIN_NUQTA = str.maketrans({
    "\u0958": "क",
    "\u0959": "ख",
    "\u095a": "ग",
    "\u095b": "ज",
    "\u095e": "फ",
    "\u095c": "ड",
    "\u095d": "ढ",
})


def _strip_all_nuqtas(text: str) -> str:
    return unicodedata.normalize("NFC", text).translate(_DEV_TO_PLAIN_NUQTA).replace("\u093c", "")


def _strip_kqg_nuqtas_keep_zf(text: str) -> str:
    """Keeps ज़ and फ़ crisp while relaxing क़/ख़/ग़ for clones that distort gutturals."""
    out = unicodedata.normalize("NFC", text)
    out = re.sub(r"([\u0915\u0916\u0917])\u093c", r"\1", out)
    out = out.translate(str.maketrans({"\u0958": "क", "\u0959": "ख", "\u095a": "ग"}))
    return unicodedata.normalize("NFC", out)


def _expand_anusvara_half_letters(dev: str) -> str:
    out = unicodedata.normalize("NFC", dev)
    for pat, repl in _NASAL_ANUSVARA_TO_HALF:
        out = pat.sub(repl, out)
    return unicodedata.normalize("NFC", out)


def _collapse_half_letters_to_anusvara(dev: str) -> str:
    out = unicodedata.normalize("NFC", dev)
    out = re.sub(r"न्(?=[तथदध])|म्(?=[पफबभ])", "ं", out)
    return unicodedata.normalize("NFC", out)


def _acoustic_syllable_respell(dev: str) -> str:
    """
    Produces TTS-readable syllable-segmented / meter-paced respellings:
    splits conjunct clusters (`C्C` -> `C्-C`) or groups longer words cleanly (`मुसलसल` -> `मुसल-सल`).
    """
    norm = _nfc(dev)
    if "-" in norm or " " in norm:
        # Also fix raw Devanagari izafat '-ई-' -> '-ए-' or smooth connected form
        return re.sub(r"\s+", " ", norm)

    # First try splitting conjunct clusters cleanly (`नज़्म` -> `नज़्-म`)
    cluster_split = re.sub(
        r"([\u0915-\u0939\u0958-\u095F]\u093c?\u094d)(?=[\u0915-\u0939\u0958-\u095F])",
        r"\1-",
        norm,
    )
    if cluster_split != norm:
        return cluster_split

    # Otherwise split balanced 2+ akshara runs (e.g. `मुसलसल` -> `मुसल-सल`, `बेक़रारी` -> `बे-क़रारी`)
    aksharas = re.findall(
        r"[\u0915-\u0939\u0958-\u095F]\u093c?[\u093e-\u094c\u0901\u0902\u0903]?|[\u0905-\u0914][\u0901\u0902\u0903]?",
        norm,
    )
    if len(aksharas) >= 4:
        mid = len(aksharas) // 2
        return "".join(aksharas[:mid]) + "-" + "".join(aksharas[mid:])
    if len(aksharas) == 3:
        return aksharas[0] + "-" + "".join(aksharas[1:])
    if len(aksharas) == 2:
        return aksharas[0] + "-" + aksharas[1]
    return norm


def _schwa_virama_respell(dev: str, edge_schwa_rules: Any) -> str:
    """
    Applies broadcast schwa retention/deletion corrections using explicit halant (`्`)
    cluster splits or terminal coda halant so neural TTS doesn't insert/drop vowels wrongly.
    """
    norm = _nfc(dev)
    for pat, repl in edge_schwa_rules:
        norm = pat.sub(repl, norm)

    # Explicit halant cluster separation (`C्C` -> `C्-C`) fixes over-deleted final schwa
    virama_split = re.sub(
        r"([\u0915-\u0939\u0958-\u095F]\u093c?\u094d)(?=[\u0915-\u0939\u0958-\u095F])",
        r"\1-",
        norm,
    )
    if virama_split != norm:
        return virama_split

    # Word ending in inherent-schwa consonant (`ग़ज़ल` -> `ग़ज़ल्`, `मगर` -> `मगर्`)
    if _HAS_DEV_RE.search(norm) and len(norm) >= 3 and re.search(r"[\u0915-\u0939\u0958-\u095F]\u093c?$", norm):
        return norm + "\u094d"
    return norm


def _format_candidate_entry(
    idx: int,
    tts_text: str,
    display_label: str,
    linguistic_rule: str,
    script_tag: str,
) -> Dict[str, str]:
    clean = _nfc(tts_text)
    return {
        "id": f"cand_{idx}",
        "tts_text": clean,
        "display_label": display_label,
        "linguistic_rule": linguistic_rule,
        # Aliases preserved cleanly
        "phonetic": clean,
        "label": display_label,
        "syllable_hint": clean,
        "script": script_tag,
        "reason": linguistic_rule,
    }


def suggest_phonetic_candidates(
    word: str,
    context_line: str = "",
    voice_engine: str = "",
    voice_id: str = "",
) -> Dict[str, Any]:
    """
    Script-Aware Hindustani Talaffuz Engine returning 4-5 TTS-playable acoustic
    pronunciation candidates tailored to active voice locale (`hi-IN` vs `ur-IN`).
    Never emits raw IPA slashes (`/ɣəzəl/`) that edge neural voices spell out literally.
    """
    raw_word = _nfc(word)
    if not raw_word:
        return {"success": True, "word": "", "script": "unknown", "voice_engine": voice_engine, "candidates": []}

    from backend.hinglish_engine import _syllabic_word_to_devanagari, transliterate_hinglish_line
    from backend.phonetic_trainer import (
        compile_en_in_indian_romanizer,
        compile_hi_in_neural_script,
        compile_local_indic_script,
        compile_urdu_script,
    )
    from backend.reader_accent import (
        EDGE_HINDI_SCHWA_RULES,
        NUQTA_CANONICAL_PATTERNS,
        canonicalize_poetic_devanagari,
    )

    eng_low = f"{voice_engine} {voice_id}".lower()
    is_urdu_voice = ("ur-" in eng_low) or ("urdu" in eng_low) or any(u in eng_low for u in ("salman", "asad", "gul", "uzma", "kabir_mehfil", "meera_raat"))
    is_en_in_voice = False  # English-accented/Hinglish TTS voices retired from poetry recitation
    is_local_or_xtts = any(k in eng_low for k in ("local_veena", "local_svara", "veena", "svara", "xtts"))

    input_script = _detect_script(raw_word)
    allow_z_nuqta = bool(
        "\u095b" in raw_word
        or "\u091c\u093c" in raw_word
        or "z" in raw_word.lower()
        or _HAS_URDU_RE.search(raw_word)
        or any(ch in raw_word for ch in ("ز", "ذ", "ض", "ظ"))
    )

    # Also compute base Devanagari first so we can check curated entries via base_dev as well
    if input_script == "latin":
        trans = transliterate_hinglish_line(raw_word, target_script="hindi", use_cache=False, poetic_pauses=False)
        if _HAS_LATIN_RE.search(trans) and context_line:
            ctx_trans = transliterate_hinglish_line(
                f"{raw_word} {context_line}".strip(), target_script="hindi", use_cache=False, poetic_pauses=False
            )
            toks = re.findall(r"[^\s,।\.!?…]+", ctx_trans)
            if toks:
                trans = toks[0]
        if _HAS_LATIN_RE.search(trans):
            trans = _syllabic_word_to_devanagari(raw_word)
        base_dev = canonicalize_poetic_devanagari(trans)
    elif input_script == "urdu":
        from backend.jay_scripts import urdu_to_jay_devanagari
        base_dev = canonicalize_poetic_devanagari(urdu_to_jay_devanagari(raw_word))
    else:
        base_dev = canonicalize_poetic_devanagari(raw_word)

    # Nuqta Devanagari canonical form
    nuqta_dev = base_dev
    for pat, repl in NUQTA_CANONICAL_PATTERNS:
        nuqta_dev = pat.sub(repl, nuqta_dev)
    # Restore izafat Devanagari '-ई-' -> '-ए-' if typed awkwardly
    nuqta_dev = re.sub(r"-ई-", "-ए-", nuqta_dev)
    if not allow_z_nuqta and ("\u095b" in nuqta_dev or "\u091c\u093c" in nuqta_dev):
        nuqta_dev = base_dev

    pool: List[Tuple[int, str, str, str, str]] = []  # (priority, tts_text, display_label, linguistic_rule, script_tag)
    seen_lower: set[str] = set()

    def _add_candidate(
        tts_text: str,
        display_label: str,
        linguistic_rule: str,
        script_tag: str,
        priority: int,
        from_curated: bool = False,
    ) -> None:
        cleaned = _nfc(tts_text)
        # Never allow IPA slash syntax OR Roman/Hinglish Latin-only candidates inside TTS-playable auditions
        if not cleaned or not re.search(r"[\u0900-\u097F\u0600-\u06FF]", cleaned):
            return
        if re.search(r"[A-Za-z]", cleaned):
            # Enforce <= 5% Latin ratio for any TTS-auditionable candidate
            lat_c = len(re.findall(r"[A-Za-z]", cleaned))
            alp_c = sum(1 for c in cleaned if c.isalpha())
            if alp_c == 0 or (lat_c / alp_c) > 0.05:
                return
        dedupe_key = cleaned.lower()
        if dedupe_key in seen_lower:
            return
        # Guard hard-J words without explicit Z/ज़ from invented ज़, AND guard explicit Z/ज़ words from collapsing back to hard-J ज
        if not from_curated and not allow_z_nuqta and (
            "\u095b" in cleaned or "\u091c\u093c" in cleaned or ("z" in cleaned.lower() and script_tag == "latin")
        ):
            return
        if not from_curated and allow_z_nuqta and script_tag == "devanagari":
            has_hi_z = ("\u095b" in cleaned) or ("\u091c\u093c" in cleaned)
            if not has_hi_z and "\u091c" in cleaned:
                return
        seen_lower.add(dedupe_key)
        pool.append((priority, cleaned, display_label, linguistic_rule, script_tag))

    # 1. Curated Hindustani Talaffuz candidates if known
    curated = (
        _CURATED_TALAFUZ_CANDIDATES.get(raw_word)
        or _CURATED_TALAFUZ_CANDIDATES.get(raw_word.lower())
        or _CURATED_TALAFUZ_CANDIDATES.get(nuqta_dev)
    )
    if curated:
        for idx, (tts_txt, disp, rule) in enumerate(curated):
            scr = _detect_script(tts_txt)
            prio = 2 + idx
            if is_urdu_voice and scr == "urdu":
                prio = 0
            elif is_en_in_voice and scr == "latin":
                prio = 0
            elif not is_urdu_voice and not is_en_in_voice and scr == "devanagari" and idx == 0:
                prio = 0
            _add_candidate(tts_txt, disp, rule, scr, prio, from_curated=True)

    # 1b. Consult Classical & Online Auto-Learned Urdu Tutor Knowledge
    tutor_info: Optional[Dict[str, Any]] = None
    try:
        from backend.urdu_tutor import get_tutor_entry, is_safe_hard_j_respecting_pair

        t_rec = get_tutor_entry(raw_word) or get_tutor_entry(nuqta_dev)
        if t_rec and is_safe_hard_j_respecting_pair(raw_word, t_rec.get("word_hi", "")):
            # When Perso-Arabic Urdu lacks short diacritics (e.g., تغافل), prefer Urdu Tutor's vowel-accurate Devanagari
            if input_script == "urdu" and t_rec.get("word_hi") and _HAS_DEV_RE.search(t_rec["word_hi"]):
                nuqta_dev = t_rec["word_hi"]
            tutor_info = {
                "word_hi": t_rec.get("word_hi", ""),
                "word_ur": t_rec.get("word_ur", ""),
                "word_ur_vocalized": t_rec.get("word_ur_vocalized", ""),
                "ipa": t_rec.get("ipa", ""),
                "en_in": t_rec.get("en_in", ""),
                "tutor_rule": t_rec.get("tutor_rule", ""),
                "source": t_rec.get("source", "curated_urdu_tutor"),
            }
            if t_rec.get("word_hi"):
                _add_candidate(
                    t_rec["word_hi"],
                    f"{t_rec['word_hi']} (Urdu Tutor Precision)",
                    t_rec.get("tutor_rule") or "Classical Urdu Talaffuz Nuqta Form",
                    "devanagari",
                    1 if (not is_urdu_voice and not is_en_in_voice) else 12,
                    from_curated=True,
                )
            if t_rec.get("word_ur_vocalized"):
                _add_candidate(
                    t_rec["word_ur_vocalized"],
                    f"{t_rec['word_ur_vocalized']} (Vocalized Aeraab Nastaliq)",
                    f"Urdu Nastaliq with diacritics ({t_rec.get('ipa', '')})".strip(),
                    "urdu",
                    1 if is_urdu_voice else 16,
                    from_curated=True,
                )
            if t_rec.get("veena") and t_rec["veena"] != t_rec.get("word_hi"):
                v_scr = _detect_script(t_rec["veena"])
                _add_candidate(
                    t_rec["veena"],
                    f"{t_rec['veena']} (Kavya / Acoustic Cue)",
                    t_rec.get("tutor_rule") or "Tokenizer-safe acoustic form",
                    v_scr,
                    1 if is_local_or_xtts else 18,
                    from_curated=True,
                )
    except Exception:
        tutor_info = None

    # 2. Algorithmic 5-Category Talaffuz Engine (fills remaining slots when < 5 curated)
    # Tier 1: Classical Nuqta / Izafat precision
    if len(pool) >= 5:
        pool.sort(key=lambda row: row[0])
        chosen = pool[:5]
        return {
            "success": True,
            "word": raw_word,
            "script": input_script,
            "voice_engine": voice_engine or "edge_tts",
            "voice_id": voice_id or "",
            "tutor_info": tutor_info,
            "candidates": [
                _format_candidate_entry(idx + 1, row[1], row[2], row[3], row[4])
                for idx, row in enumerate(chosen)
            ],
        }
    if "-" in nuqta_dev and "-ए-" in nuqta_dev:
        izafat_fused = re.sub(r"([\u0900-\u097F]+)-ए-([\u0900-\u097F]+)", r"\1े-\2", nuqta_dev)
        _add_candidate(
            izafat_fused,
            f"{izafat_fused} (Connected Izafat '-e-')",
            "Connects izafat vowel directly so TTS avoids 'ay' break",
            "devanagari",
            3 if not is_urdu_voice else 16,
        )
    nuqta_desc = (
        "ज़ = smooth continuous 'z' buzz (like English zoo, zebra, zero) — distinct from hard-stop ज"
        if allow_z_nuqta and ("\u091c\u093c" in nuqta_dev or "\u095b" in nuqta_dev)
        else (
            "Without dot: ज keeps crisp hard stop 'j' (like English jug, jam); add nuqta ज़ only for 'z' buzz"
            if "\u091c" in nuqta_dev
            else "Restores Urdu nuqta (क़/ख़/ग़/ज़/फ़) for native Hindi neural voices"
        )
    )
    _add_candidate(
        nuqta_dev,
        f"{nuqta_dev} (Nuqta Precision Devanagari)",
        nuqta_desc,
        "devanagari",
        4 if not (is_urdu_voice or is_en_in_voice) else 14,
    )

    # Tier 2: Syllable-Segmented / Meter-Paced Respelling
    syll_paced = _acoustic_syllable_respell(nuqta_dev)
    if syll_paced != nuqta_dev:
        _add_candidate(
            syll_paced,
            f"{syll_paced} (Syllable-Paced Respelling)",
            "Splits tricky clusters with hyphens so neural TTS paces every syllable",
            "devanagari",
            8,
        )

    # Tier 3: Schwa-Retention / Virama (्) Corrected Form
    schwa_corr = _schwa_virama_respell(nuqta_dev, EDGE_HINDI_SCHWA_RULES)
    if schwa_corr != nuqta_dev:
        _add_candidate(
            schwa_corr,
            f"{schwa_corr} (Virama / Schwa-Corrected)",
            "Uses explicit halant (्) to stop vowel swallowing or trailing '-uh'",
            "devanagari",
            12,
        )

    # Half-letter nasal form when applicable (`ज़िंदगी` -> `ज़िन्दगी`)
    half_letter = _expand_anusvara_half_letters(nuqta_dev)
    if half_letter == nuqta_dev:
        half_letter = _collapse_half_letters_to_anusvara(nuqta_dev)
    if half_letter != nuqta_dev:
        _add_candidate(
            half_letter,
            f"{half_letter} (Explicit Half-Nasal Conjunct)",
            "Converts anusvara into explicit half-consonant hold (न्/म्)",
            "devanagari",
            15,
        )

    # Tier 4: Cross-Script Native Hint (Urdu Nastaliq <-> Devanagari)
    urdu_form = raw_word if input_script == "urdu" else compile_urdu_script(nuqta_dev).rstrip("۔.")
    if urdu_form:
        _add_candidate(
            urdu_form,
            f"{urdu_form} (Native Urdu Nastaliq)",
            "Perso-Arabic Nastaliq orthography for ur-IN neural voices",
            "urdu",
            2 if is_urdu_voice else 20,
        )

    # Local / nuqta-light Devanagari for local Veena/XTTS or softer diction
    if is_local_or_xtts:
        veena_form = compile_local_indic_script(nuqta_dev, add_terminal_stop=False)
        _add_candidate(
            veena_form,
            f"{veena_form} (Local Veena / XTTS Form)",
            "Tuned for local Kavya/Agastya & XTTS articulation",
            _detect_script(veena_form),
            5 if nuqta_dev == veena_form else 6,
        )
    else:
        relaxed_dev = _strip_kqg_nuqtas_keep_zf(nuqta_dev)
        if relaxed_dev != nuqta_dev:
            _add_candidate(
                relaxed_dev,
                f"{relaxed_dev} (Nuqta-Light Hindi)",
                "Softens क़/ख़/ग़ gutturals while keeping crisp ज़/फ़",
                "devanagari",
                22,
            )

    # Tier 5: Native Hindi Fallback & Poetic Hold (no Hinglish Roman TTS candidates)
    plain_dev = _strip_kqg_nuqtas_keep_zf(nuqta_dev) if allow_z_nuqta else _strip_all_nuqtas(nuqta_dev)
    if plain_dev != nuqta_dev:
        _add_candidate(
            plain_dev,
            f"{plain_dev} (Standard Hindi Form)" if not allow_z_nuqta else f"{plain_dev} (Smooth-Z Hindi Form)",
            "Un-nuqta Hindi fallback if engine clips uvular stops" if not allow_z_nuqta else "Softens क़/ख़/ग़ while strictly keeping ज़ buzz",
            "devanagari",
            25,
        )
    if len(pool) < 4:
        sahityik = compile_hi_in_neural_script(nuqta_dev, lehja="sahityik")
        _add_candidate(
            sahityik,
            f"{sahityik} (Sahityik Literary Hindi)",
            "Classical literary Hindi cadence form",
            "devanagari",
            29,
        )
    if len(pool) < 4 and _HAS_DEV_RE.search(nuqta_dev) and not nuqta_dev.endswith(("ऽ", "।")):
        elong = f"{nuqta_dev}ऽ"
        _add_candidate(
            elong,
            f"{elong} (Poetic Vowel Hold)",
            "Gentle avagraha hold for expressive line-ending cadence",
            "devanagari",
            30,
        )

    pool.sort(key=lambda row: row[0])
    chosen = pool[:5]
    candidates = [
        _format_candidate_entry(idx + 1, row[1], row[2], row[3], row[4])
        for idx, row in enumerate(chosen)
    ]

    return {
        "success": True,
        "word": raw_word,
        "script": input_script,
        "voice_engine": voice_engine or "edge_tts",
        "voice_id": voice_id or "",
        "tutor_info": tutor_info,
        "candidates": candidates,
    }
