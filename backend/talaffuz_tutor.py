"""
Mehfil Voice Studio - Universal Hindi & Urdu Poetry & Talaffuz Tutor (5-Stage Middleware)
=========================================================================================
Sits between raw user scripts and EVERY voice agent/actor in Mehfil Voice Studio
(male, female, local/cloned — strictly preserving Kavya's voice model, pitch, rate, and EQ).

5 Sequential Stages:
1. Canonical Unicode & Nuqta Shield (NFC + \\u093C, \\u0958-\\u095F, \\u094D, \\u0901-\\u0903, \\u0600-\\u06FF)
2. User-Trained Pronunciation Memory Override (longest-first Unicode word boundaries + dual-script sync)
3. Master 500+ Word Hindustani Poetic Lexicon & Nuqta/Izafat/Schwa Restorer (data/talaffuz_lexicon.json)
4. Voice-Specific Native Script & Diacritic Router (Vocalized Urdu Nastaliq / Dotted Devanagari / Hinglish)
5. Poetic Meter (Beher) & Emotional Breath-Pause Sculptor (250ms caesura, 750ms misra, 1400ms sher)
"""

from __future__ import annotations

import json
import re
import threading
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from backend.config import DATA_DIR
from backend.talaffuz_cleaner import COMBINING_NUQTA, DEFAULT_CLEANER, PRECOMPOSED_NUQTA_CHARS

TALAF_LEXICON_PATH = DATA_DIR / "talaffuz_lexicon.json"

_HAS_DEV_RE = re.compile(r"[\u0900-\u097F]")
_HAS_UR_RE = re.compile(r"[\u0600-\u06FF]")
_HAS_LAT_RE = re.compile(r"[A-Za-z]")
_UNICODE_WORD_CHAR = r"[\w\u0900-\u097F\u0600-\u06FF]"

_DEFAULT_CALIBRATION_SHER = (
    "क़यामत की ख़ामोशी में दर्द-ए-दिल की ग़ज़ल सुनाऊँ,\n"
    "इश्क़ की मंज़िल पर तह्त-उल-लफ़्ज़ फ़रियाद लिख जाऊँ।"
)

# Short diacritics (zabar/zer/pesh/tashdeed/jazm) added ONLY for vocalized Nastaliq display & compatible Urdu neural voices
_URDU_DIACRITIC_STRIP_RE = re.compile(r"[\u064B-\u065F\u0670]")

# Vocalized Urdu reinforcements for common frequent words beyond lexicon.entries
_URDU_EXTRA_VOCALIZED: Dict[str, str] = {
    "محبت": "مُحَبَّت",
    "غزل": "غَزَل",
    "مسلسل": "مُسَلْسَل",
    "زندگی": "زِنْدَگِی",
    "قیامت": "قَیامَت",
    "خاموشی": "خاموشِی",
    "فریاد": "فَرْیاد",
    "عشق": "عِشْق",
    "وقت": "وَقْت",
    "منزل": "مَنْزِل",
    "دل": "دِل",
    "درد": "دَرْد",
    "شام": "شام",
    "شب": "شَب",
    "غم": "غَم",
    "سفر": "سَفَر",
    "محفل": "مَحْفِل",
    "لفظ": "لَفْظ",
    "الفاظ": "اَلْفاظ",
    "زلف": "زُلْف",
    "ذکر": "ذِکْر",
    "فکر": "فِکْر",
    "زخم": "زَخْم",
    "خدا": "خُدا",
    "خیال": "خَیال",
    "خبر": "خَبَر",
    "خواب": "خْواب",
    "جوانی": "جَوانِی",
    "جنون": "جُنُون",
    "تحت": "تَحْت",
    "نظم": "نَظْم",
    "عکس": "عَکْس",
    "رقص": "رَقْص",
    "حرف": "حَرْف",
    "صبر": "صَبْر",
    "عمر": "عُمْر",
    "قبر": "قَبْر",
    "نظر": "نَظَر",
    "گزارش": "گُزارِش",
    "آواز": "آواز",
    "انتظار": "اِنْتِظار",
    "انداز": "اَنْداز",
    "قدم": "قَدَم",
    "قریب": "قَرِیب",
    "قسمت": "قِسْمَت",
    "قاتل": "قاتِل",
    "قبول": "قَبُول",
    "فرق": "فَرْق",
    "حق": "حَق",
    "مقدر": "مُقَدَّر",
    "افسوس": "اَفْسوس",
    "شخص": "شَخْص",
    "رخصت": "رُخْصَت",
    "غالب": "غالِب",
    "غبار": "غُبار",
    "غرور": "غُرُور",
    "غیر": "غَیْر",
    "غلط": "غَلَط",
    "پیغام": "پَیْغام",
    "کاغذ": "کاغَذ",
    "چراغ": "چِراغ",
    "فلک": "فَلَک",
    "فاصلہ": "فاصِلَہ",
    "افسانہ": "اَفْسانَہ",
    "تصور": "تَصَوُّر",
    "قافلہ": "قافِلہ",
    "کاش": "کاش",
    "سناؤں": "سُناؤں",
    "جاؤں": "جاؤں",
}

_LEXICON_LOCK = threading.RLock()
_LEXICON_STATE: Optional[Dict[str, Any]] = None


def _nfc(text: str) -> str:
    return unicodedata.normalize("NFC", str(text or ""))


def _load_lexicon_index() -> Dict[str, Any]:
    global _LEXICON_STATE
    with _LEXICON_LOCK:
        if _LEXICON_STATE is not None:
            return _LEXICON_STATE

        entries: List[Dict[str, Any]] = []
        if TALAF_LEXICON_PATH.exists():
            try:
                raw = json.loads(TALAF_LEXICON_PATH.read_text(encoding="utf-8"))
                entries = list(raw.get("entries") or [])
            except Exception:
                entries = []

        by_canonical_hi: Dict[str, Dict[str, Any]] = {}
        dev_replace_map: Dict[str, Tuple[str, Dict[str, Any]]] = {}
        dev_to_ur_voc_map: Dict[str, str] = {}
        lat_replace_map: Dict[str, Tuple[str, Dict[str, Any]]] = {}
        ur_vocalized_map: Dict[str, str] = dict(_URDU_EXTRA_VOCALIZED)

        for entry in entries:
            chi = _nfc(entry.get("canonical_hi", ""))
            thi = _nfc(entry.get("tts_hi") or chi)
            ur = _nfc(entry.get("ur", ""))
            ur_voc = _nfc(entry.get("ur_vocalized") or ur)
            cat = str(entry.get("category") or "classical")
            if chi:
                by_canonical_hi[chi] = entry
                if ur_voc:
                    dev_to_ur_voc_map[chi] = ur_voc
            if thi and ur_voc:
                dev_to_ur_voc_map[thi] = ur_voc
            if thi and chi and thi != chi:
                dev_replace_map[chi] = (thi, entry)
            for alias_hi in entry.get("aliases_hi") or []:
                ah = _nfc(alias_hi)
                if ah and thi and ah != thi:
                    dev_replace_map[ah] = (thi, entry)
                if ah and ur_voc:
                    dev_to_ur_voc_map[ah] = ur_voc
            for alias_lat in entry.get("aliases_lat") or []:
                al = str(alias_lat or "").strip().lower()
                if al and thi and (re.search(r"z", al) or not re.search(r"[\u095B\u091C\u093C]", thi) or cat == "nuqta"):
                    # Keep hard-J protection strict when transliterating Latin aliases
                    from backend.urdu_tutor import is_safe_hard_j_respecting_pair
                    if is_safe_hard_j_respecting_pair(al, thi):
                        lat_replace_map[al] = (thi, entry)
            if ur and ur_voc and ur_voc != ur:
                clean_ur_key = _URDU_DIACRITIC_STRIP_RE.sub("", ur)
                if clean_ur_key:
                    ur_vocalized_map[clean_ur_key] = ur_voc

        # Also enrich vocalized Nastaliq map with Urdu Tutor curated/auto-learned entries
        try:
            from backend.urdu_tutor import _RAW_CURATED_URDU_ENTRIES, _load_auto_learned_unlocked
            for hi_w, ur_w, ur_voc_w, *_ in _RAW_CURATED_URDU_ENTRIES:
                clean_k = _URDU_DIACRITIC_STRIP_RE.sub("", _nfc(ur_w))
                if clean_k and ur_voc_w:
                    ur_vocalized_map.setdefault(clean_k, _nfc(ur_voc_w))
                if hi_w and _nfc(hi_w) not in by_canonical_hi:
                    by_canonical_hi[_nfc(hi_w)] = {
                        "canonical_hi": _nfc(hi_w),
                        "tts_hi": _nfc(hi_w),
                        "ur": _nfc(ur_w),
                        "ur_vocalized": _nfc(ur_voc_w or ur_w),
                        "category": "nuqta",
                        "rule_note": "Classical Urdu Talaffuz",
                    }
            for _, rec in (_load_auto_learned_unlocked() or {}).items():
                ur_w = _nfc(rec.get("word_ur", ""))
                ur_voc_w = _nfc(rec.get("word_ur_vocalized", ""))
                clean_k = _URDU_DIACRITIC_STRIP_RE.sub("", ur_w)
                if clean_k and ur_voc_w:
                    ur_vocalized_map.setdefault(clean_k, ur_voc_w)
        except Exception:
            pass

        # Precompile fast longest-first regex for Devanagari and Latin replacement maps
        sorted_dev_keys = sorted(dev_replace_map.keys(), key=len, reverse=True)
        dev_pattern = (
            re.compile(
                rf"(?<!{_UNICODE_WORD_CHAR})(?:" + "|".join(re.escape(k) for k in sorted_dev_keys) + rf")(?!{_UNICODE_WORD_CHAR})"
            )
            if sorted_dev_keys
            else None
        )

        sorted_lat_keys = sorted(lat_replace_map.keys(), key=len, reverse=True)
        lat_pattern = (
            re.compile(
                rf"(?<!{_UNICODE_WORD_CHAR})(?:" + "|".join(re.escape(k) for k in sorted_lat_keys) + rf")(?!{_UNICODE_WORD_CHAR})",
                re.IGNORECASE,
            )
            if sorted_lat_keys
            else None
        )

        sorted_ur_keys = sorted(ur_vocalized_map.keys(), key=len, reverse=True)
        ur_voc_pattern = (
            re.compile(
                rf"(?<!{_UNICODE_WORD_CHAR})(?:" + "|".join(re.escape(k) for k in sorted_ur_keys) + rf")(?!{_UNICODE_WORD_CHAR})"
            )
            if sorted_ur_keys
            else None
        )

        sorted_dev_to_ur_keys = sorted(dev_to_ur_voc_map.keys(), key=len, reverse=True)
        dev_to_ur_pattern = (
            re.compile(
                rf"(?<!{_UNICODE_WORD_CHAR})(?:" + "|".join(re.escape(k) for k in sorted_dev_to_ur_keys) + rf")(?!{_UNICODE_WORD_CHAR})"
            )
            if sorted_dev_to_ur_keys
            else None
        )

        _LEXICON_STATE = {
            "count": len(entries),
            "entries": entries,
            "by_canonical_hi": by_canonical_hi,
            "dev_replace_map": dev_replace_map,
            "dev_to_ur_voc_map": dev_to_ur_voc_map,
            "lat_replace_map": lat_replace_map,
            "ur_vocalized_map": ur_vocalized_map,
            "dev_pattern": dev_pattern,
            "dev_to_ur_pattern": dev_to_ur_pattern,
            "lat_pattern": lat_pattern,
            "ur_voc_pattern": ur_voc_pattern,
        }
        return _LEXICON_STATE


def reload_talaffuz_lexicon() -> Dict[str, Any]:
    """Reloads data/talaffuz_lexicon.json from disk and clears caches."""
    global _LEXICON_STATE
    with _LEXICON_LOCK:
        _LEXICON_STATE = None
    return _load_lexicon_index()


def get_lexicon_summary() -> Dict[str, Any]:
    """Returns summary counts and sample entries from the master lexicon."""
    lex = _load_lexicon_index()
    cats: Dict[str, int] = {}
    for e in lex["entries"]:
        c = str(e.get("category") or "classical")
        cats[c] = cats.get(c, 0) + 1
    return {
        "count": lex["count"],
        "categories": cats,
        "vocalized_urdu_count": len(lex["ur_vocalized_map"]),
        "nuqta_chars": list(PRECOMPOSED_NUQTA_CHARS),
    }


def _shield_izafat_devanagari(text: str) -> Tuple[str, List[Dict[str, str]]]:
    """
    Normalizes remaining dynamic Persian/Urdu `-ए-` / `-ओ-` izafat phrases into smooth
    TTS-friendly linked Devanagari (e.g., `दर्द-ए-दिल` -> `दर्दे-दिल`, `कत्ल-ए-आम` -> `क़त्ले-आम`).
    Leaves vowel-final `आ/ई/ऊ/ँ` stems intact with spaced `-ए-` glide (`दास्ताँ-ए-ग़म`).
    """
    notes: List[Dict[str, str]] = []
    # Match word1-ए-word2 where word1 ends in consonant (not matra) -> attach 'े-' directly
    _IZAFAT_DYN_RE = re.compile(
        r"(?<![\w\u0900-\u097F\u0600-\u06FF])"
        r"([\u0915-\u0939\u0958-\u095F\u093C\u094D\u0901-\u0903]{2,})"
        r"\s*-\s*ए\s*-\s*"
        r"([\u0905-\u0939\u0958-\u095F][\u0900-\u097F]*)"
        r"(?![\w\u0900-\u097F\u0600-\u06FF])"
    )
    _NO_LINK_FINAL = set("ािीुूेैोौृँंःअआइईउऊएऐओऔ")

    def _rep_iz(m: re.Match) -> str:
        full = m.group(0)
        left, right = m.group(1), m.group(2)
        if left[-1] in _NO_LINK_FINAL:
            return full
        linked = f"{left}े-{right}"
        if linked != full:
            notes.append({
                "original": full,
                "corrected": linked,
                "category": "izafat",
                "rule_note": "Dynamic Izafat (-ए- → -े-): Smooth poetic connector",
            })
        return linked

    return _IZAFAT_DYN_RE.sub(_rep_iz, text), notes


_PUA_DIGITS = ("\uE00A", "\uE00B", "\uE00C", "\uE00D")


def _pua_sentinel(prefix: str, idx: int) -> str:
    # Encodes index cleanly using only \uE000-\uE00F (survives both DEFAULT_CLEANER and script transliterators)
    n = int(idx)
    digits = []
    for _ in range(5):
        digits.append(_PUA_DIGITS[n & 3])
        n >>= 2
    return f"{prefix}{''.join(reversed(digits))}\uE00F"


def _apply_vocalized_urdu_nastaliq(urdu_text: str) -> str:
    """Enriches Nastaliq text with zabar/zer/pesh/tashdeed from the master lexicon."""
    if not urdu_text:
        return urdu_text
    lex = _load_lexicon_index()
    pat = lex.get("ur_voc_pattern")
    vmap = lex.get("ur_vocalized_map") or {}
    out = urdu_text
    # First protect multi-word izafat phrases already vocalized cleanly in lexicon
    izafat_ur_pairs = [
        ("جنونِ جوانی", "جُنُونِ جَوانِی"),
        ("دردِ دل", "دَرْدِ دِل"),
        ("شامِ غم", "شامِ غَم"),
        ("شبِ غم", "شَبِ غَم"),
        ("تحت اللفظ", "تَحْتُ اللَّفْظ"),
        ("اندازِ بیاں", "اَنْدازِ بَیاں"),
        ("محفلِ شب", "مَحْفِلِ شَب"),
        ("فریادِ دل", "فَرْیادِ دِل"),
        ("غمِ دل", "غَمِ دِل"),
        ("سفرِ زندگی", "سَفَرِ زِنْدَگِی"),
    ]
    shield: Dict[str, str] = {}
    for idx, (plain_u, voc_u) in enumerate(izafat_ur_pairs):
        if plain_u in out:
            tag = f"\uE006UV{idx}\uE007"
            shield[tag] = voc_u
            out = out.replace(plain_u, tag)

    if pat and vmap:
        out = pat.sub(lambda m: vmap.get(m.group(0), m.group(0)), out)

    for tag, voc_u in shield.items():
        out = out.replace(tag, voc_u)
    return _nfc(out)


def _convert_stage3_to_vocalized_urdu(stage3_text: str) -> str:
    """
    Translates Stage 3 Hindustani text to authentic vocalized Urdu Nastaliq:
    - First shields exact lexicon matches (including `مُحَبَّت`, `غَزَل`, `جُنُونِ جَوانِی`, `تَحْتُ اللَّفْظ`, `دَرْدِ دِل`, `شامِ غَم`)
      so letter-by-letter transliteration never corrupts Urdu orthography.
    - Converts remaining tokens via `convert_script(..., "urdu")` and enriches with vocalization marks.
    """
    from backend.poetry_voice_trainer import _post_clean_urdu_nasal_hamza
    from backend.services.script_converter import convert_script

    lex = _load_lexicon_index()
    d2u_pat = lex.get("dev_to_ur_pattern")
    d2u_map = lex.get("dev_to_ur_voc_map") or {}

    work = stage3_text
    ur_shield: Dict[str, str] = {}
    idx_counter = 0

    if d2u_pat and d2u_map and _HAS_DEV_RE.search(work):
        def _shield_ur(m: re.Match) -> str:
            nonlocal idx_counter
            tok = m.group(0)
            voc = d2u_map.get(tok)
            if not voc:
                return tok
            tag = _pua_sentinel("\uE008", idx_counter)
            idx_counter += 1
            ur_shield[tag] = voc
            return tag
        work = d2u_pat.sub(_shield_ur, work)

    if _HAS_DEV_RE.search(work) or _HAS_LAT_RE.search(work):
        conv = convert_script(work, target_mode="urdu", apply_memory_check=False)
        ur_base = conv.get("converted_text") or work
    else:
        ur_base = work

    for tag, voc in ur_shield.items():
        ur_base = ur_base.replace(tag, voc)

    ur_base = _post_clean_urdu_nasal_hamza(ur_base)
    ur_base = re.sub(r"(?<=[\u0600-\u06FF]),", "،", ur_base)
    return _apply_vocalized_urdu_nastaliq(ur_base)


def _strip_diacritics_for_wire(urdu_text: str) -> str:
    return _nfc(_URDU_DIACRITIC_STRIP_RE.sub("", urdu_text or ""))


def _resolve_agent_routing(agent_id: Union[str, Dict[str, Any], None]) -> Dict[str, Any]:
    """Resolves any persona/voice ID or metadata dict safely without silent Swara/Madhur collapses."""
    from backend.poetry_voice_trainer import is_kavya_persona, resolve_target_script
    from backend.voice_registry import resolve_voice_info

    if isinstance(agent_id, dict):
        meta = dict(agent_id)
    elif agent_id and str(agent_id).strip():
        try:
            meta = resolve_voice_info(str(agent_id).strip())
        except ValueError:
            meta = {"id": str(agent_id).strip(), "engine": "edge_tts"}
    else:
        meta = resolve_voice_info("pandit_madhur")

    kavya = is_kavya_persona(meta)
    vid = str(meta.get("id") or "pandit_madhur")
    target_script = "devanagari" if kavya else resolve_target_script(meta)
    engine_voice = str(meta.get("synthesis_voice_id") or meta.get("engine_voice") or vid)

    # Check Clone / Cloud Offline states cleanly
    if vid == "dhruv_cloned" or bool(meta.get("use_xtts")):
        try:
            from backend.voice_cloner import get_dhruv_clone_worker_status, resolve_dhruv_cloud_fallback_profile
            st = get_dhruv_clone_worker_status()
            if not st.get("online"):
                fb = resolve_dhruv_cloud_fallback_profile(meta)
                target_script = str(fb.get("target_script") or "urdu")
                engine_voice = str(fb.get("synthesis_voice_id") or "ur-IN-SalmanNeural")
        except Exception:
            pass
    elif meta.get("engine") in ("local_veena", "local_svara") and not kavya:
        try:
            from backend.local_indic_tts import is_local_indic_tts_available
            from backend.voice_registry import resolve_local_indic_cloud_fallback
            if not is_local_indic_tts_available():
                fb = resolve_local_indic_cloud_fallback(meta)
                engine_voice = str(fb.get("synthesis_voice_id") or engine_voice)
                if str(fb.get("locale") or "").startswith("ur"):
                    target_script = "urdu"
                elif str(fb.get("locale") or "").startswith("en-IN"):
                    target_script = "hinglish"
                else:
                    target_script = "devanagari"
        except Exception:
            pass

    return {
        "voice_meta": meta,
        "voice_id": vid,
        "kavya_locked": kavya,
        "target_script": target_script,
        "engine_voice": engine_voice,
    }


def _build_pause_sculpted_preview(units: List[Dict[str, Any]]) -> Tuple[str, Dict[str, int]]:
    """Formats Stage 5 Beher pauses into readable annotated script text and metrics."""
    caesura_n = 0
    misra_n = 0
    sher_n = 0
    parts: List[str] = []
    for u in units:
        if u.get("type") == "phrase":
            parts.append(str(u.get("text") or "").strip())
        elif u.get("type") == "pause":
            pt = str(u.get("pause_type") or "misra")
            dur = int(u.get("duration_ms") or 750)
            if pt == "caesura":
                caesura_n += 1
                parts.append(f" ... [{dur}ms] ")
            elif pt == "sher":
                sher_n += 1
                parts.append(f"\n\n[sher pause {dur}ms]\n")
            else:
                misra_n += 1
                parts.append(f" [breath {dur}ms]\n")
    return "".join(parts).strip(), {
        "caesura_count": caesura_n,
        "misra_count": misra_n,
        "sher_count": sher_n,
    }


class PoetryTalaffuzTutor:
    """
    Universal 5-Stage Hindi & Urdu Poetry & Talaffuz Tutor Middleware.
    Call `PoetryTalaffuzTutor.prepare(text, agent_id)` (on class or instance).
    """

    @staticmethod
    def run_nuqta_shield_assertions() -> Dict[str, Any]:
        """Stage 1 startup/runtime assertion guaranteeing nuqtas never get stripped."""
        samples = (
            "क़यामत",
            "ख़ामोशी",
            "ग़ज़ल",
            "ज़िंदगी",
            "तड़प",
            "चढ़ना",
            "फ़रियाद",
            "य़ार",
        )
        for sample in samples:
            cleaned = DEFAULT_CLEANER.clean(sample)
            assert cleaned == _nfc(sample), f"Stage 1 Nuqta Shield failed on {sample!r} -> {cleaned!r}"
        # Decomposed ज + \u093C vs precomposed ज़ (\u095B) must unify identically
        assert DEFAULT_CLEANER.clean("ग\u093Cज\u093Cल") == DEFAULT_CLEANER.clean("ग़ज़ल"), "NFC Nuqta unification failed"
        assert DEFAULT_CLEANER.clean("\u091c\u093c") == DEFAULT_CLEANER.clean("\u095b"), "Decomposed vs precomposed ज़ NFC mismatch"
        return {
            "ok": True,
            "verified_words": list(samples),
            "protected_codepoints": list(PRECOMPOSED_NUQTA_CHARS) + [COMBINING_NUQTA],
        }

    @classmethod
    def prepare(
        cls,
        text: str,
        agent_id: Union[str, Dict[str, Any]] = "",
        *,
        apply_memory: bool = True,
        increment_memory_usage: bool = False,
        is_misra_e_sani: bool = False,
        retune_phonetics: bool = False,
        allow_single_word_hinglish: bool = True,
    ) -> Dict[str, Any]:
        """
        Runs all 5 sequential Talaffuz Tutor stages for `text` and `agent_id`:
        1. Canonical Unicode & Nuqta Shield
        2. User-Trained Pronunciation Memory Override
        3. Master 500+ Word Hindustani Poetic Lexicon & Nuqta/Izafat Restorer
        4. Voice-Specific Native Script & Diacritic Router (Kavya model params left untouched)
        5. Poetic Meter (Beher) & Emotional Breath-Pause Sculptor
        """
        from backend.phonetic_memory import apply_pronunciation_memory
        from backend.poetry_voice_trainer import _post_clean_urdu_nasal_hamza, parse_poetic_meter_units
        from backend.reader_accent import calibrate_hinglish_for_indian_english, prepare_professional_reading
        from backend.services.script_converter import convert_script

        routing = _resolve_agent_routing(agent_id)
        voice_meta = routing["voice_meta"]
        target_script = routing["target_script"]
        kavya_locked = routing["kavya_locked"]
        engine_voice = routing["engine_voice"]

        # --- STAGE 1: Canonical Unicode & Nuqta Shield ---
        stage1_text = DEFAULT_CLEANER.clean(text or "")
        if not stage1_text:
            return {
                "raw_text": text or "",
                "stage1_text": "",
                "stage2_text": "",
                "stage3_text": "",
                "final_text": "",
                "wire_tts_text": "",
                "vocalized_urdu_text": "",
                "unvocalized_urdu_text": "",
                "pause_sculpted_text": "",
                "pause_units": [],
                "pause_summary": {"caesura_count": 0, "misra_count": 0, "sher_count": 0},
                "agent_id": routing["voice_id"],
                "engine_voice": engine_voice,
                "target_script": target_script,
                "kavya_locked": kavya_locked,
                "corrections": [],
                "memory_applied": [],
                "nuqta_inventory": DEFAULT_CLEANER.nuqta_inventory(""),
            }

        # --- STAGE 2: User-Trained Pronunciation Memory Override ---
        memory_applied: List[Dict[str, Any]] = []
        shield_map: Dict[str, str] = {}
        stage2_text = stage1_text
        if apply_memory:
            stage2_text, memory_applied = apply_pronunciation_memory(
                stage1_text,
                increment_usage=increment_memory_usage,
                target_script=target_script,
                vocalize_urdu=False,
            )
            if memory_applied:
                for idx, rec in enumerate(memory_applied):
                    phon = rec.get("phonetic_tts") or rec.get("pronunciation") or ""
                    if phon and phon in stage2_text:
                        tag = _pua_sentinel("\uE004", idx)
                        shield_map[tag] = phon
                        stage2_text = stage2_text.replace(phon, tag)

        # --- STAGE 3: Master Hindustani Poetic Lexicon & Nuqta/Izafat Restorer ---
        lex = _load_lexicon_index()
        corrections: List[Dict[str, str]] = []
        seen_corr: Set[Tuple[str, str]] = set()
        work_s3 = stage2_text

        dev_pat = lex.get("dev_pattern")
        dev_map = lex.get("dev_replace_map") or {}
        if dev_pat and _HAS_DEV_RE.search(work_s3):
            def _sub_dev(m: re.Match) -> str:
                orig = m.group(0)
                pair = dev_map.get(orig)
                if not pair:
                    return orig
                repl, ent = pair
                if repl != orig and (orig, repl) not in seen_corr:
                    seen_corr.add((orig, repl))
                    corrections.append({
                        "original": orig,
                        "corrected": repl,
                        "category": str(ent.get("category") or "nuqta"),
                        "rule_note": str(ent.get("rule_note") or "Hindustani Talaffuz"),
                    })
                return repl
            work_s3 = dev_pat.sub(_sub_dev, work_s3)

        # Convert remaining Hinglish tokens ONLY on non-Hinglish voice targets (or capture roots safely)
        lat_pat = lex.get("lat_pattern")
        lat_map = lex.get("lat_replace_map") or {}
        if lat_pat and _HAS_LAT_RE.search(work_s3) and target_script != "hinglish":
            def _sub_lat(m: re.Match) -> str:
                orig = m.group(0)
                pair = lat_map.get(orig.lower())
                if not pair:
                    return orig
                repl, ent = pair
                if repl != orig and (orig, repl) not in seen_corr:
                    seen_corr.add((orig, repl))
                    corrections.append({
                        "original": orig,
                        "corrected": repl,
                        "category": str(ent.get("category") or "nuqta"),
                        "rule_note": str(ent.get("rule_note") or "Hinglish -> Nuqta Devanagari"),
                    })
                return repl
            work_s3 = lat_pat.sub(_sub_lat, work_s3)

        # Smooth any remaining `-ए-` izafat compounds dynamically
        if _HAS_DEV_RE.search(work_s3):
            work_s3, dyn_iz = _shield_izafat_devanagari(work_s3)
            for item in dyn_iz:
                key = (item["original"], item["corrected"])
                if key not in seen_corr:
                    seen_corr.add(key)
                    corrections.append(item)

        # Unshield Stage 2 user memory overrides before Stage 4
        for tag, phon in shield_map.items():
            work_s3 = work_s3.replace(tag, phon)

        stage3_text = DEFAULT_CLEANER.clean(work_s3)

        # --- STAGE 4: Voice-Specific Native Script & Diacritic Router ---
        vocalized_urdu = ""
        unvocalized_urdu = ""
        if kavya_locked:
            # STRICT GUARDRAIL: Pass normalized Stage 1-3 text into untouched Kavya compiler
            kavya_meta = dict(voice_meta)
            final_text, _ = prepare_professional_reading(
                stage3_text,
                kavya_meta,
                is_misra_e_sani=is_misra_e_sani,
                retune_phonetics=retune_phonetics,
            )
            wire_tts_text = final_text
        elif target_script == "urdu":
            vocalized_urdu = _convert_stage3_to_vocalized_urdu(stage3_text)
            unvocalized_urdu = _strip_diacritics_for_wire(vocalized_urdu)
            final_text = vocalized_urdu
            # Wire-safe Urdu retains clean Nastaliq without crashing unstable ur-PK edge accents
            wire_tts_text, _ = prepare_professional_reading(
                stage3_text,
                dict(voice_meta, target_script="urdu", compiler="ur_script", locale=voice_meta.get("locale") or "ur-IN"),
                is_misra_e_sani=is_misra_e_sani,
                retune_phonetics=retune_phonetics,
            )
            wire_tts_text = _post_clean_urdu_nasal_hamza(wire_tts_text)
        elif target_script == "hinglish":
            roman_text = calibrate_hinglish_for_indian_english(stage3_text)
            final_text = re.sub(r"\s+", " ", roman_text).strip()
            wire_tts_text, _ = prepare_professional_reading(
                stage3_text,
                dict(voice_meta, target_script="hinglish", compiler="en_in_roman", locale="en-IN"),
                is_misra_e_sani=is_misra_e_sani,
                retune_phonetics=retune_phonetics,
            )
        else:
            # Devanagari Hindi / Veena / XTTS voices
            dev_work = stage3_text
            if _HAS_UR_RE.search(dev_work) or (_HAS_LAT_RE.search(dev_work) and not _HAS_DEV_RE.search(dev_work)):
                conv = convert_script(dev_work, target_mode="hindi", apply_memory_check=False)
                dev_work = DEFAULT_CLEANER.clean(conv.get("converted_text") or dev_work)
            elif allow_single_word_hinglish and _HAS_LAT_RE.search(dev_work):
                from backend.inference_preprocessor import map_hinglish_to_dotted_devanagari
                dev_work = map_hinglish_to_dotted_devanagari(dev_work, allow_single_word=True)
            final_text = DEFAULT_CLEANER.clean(dev_work)
            wire_tts_text, _ = prepare_professional_reading(
                final_text,
                dict(voice_meta, target_script="devanagari", compiler=voice_meta.get("compiler") or "hi_in_sahityik"),
                is_misra_e_sani=is_misra_e_sani,
                retune_phonetics=retune_phonetics,
            )

        # Ensure Stage 2 memory replacements remain logged first in X-Ray corrections if modified
        for rec in memory_applied:
            orig_m = str(rec.get("original") or "")
            corr_m = str(rec.get("phonetic_tts") or "")
            if orig_m and corr_m and (orig_m, corr_m) not in seen_corr:
                seen_corr.add((orig_m, corr_m))
                corrections.insert(0, {
                    "original": orig_m,
                    "corrected": corr_m,
                    "category": "pronunciation_memory",
                    "rule_note": str(rec.get("rule_note") or "User Pronunciation Memory"),
                })

        # --- STAGE 5: Poetic Meter (Beher) & Emotional Breath-Pause Sculptor ---
        pause_units = parse_poetic_meter_units(final_text, voice_meta)
        pause_sculpted_text, pause_summary = _build_pause_sculpted_preview(pause_units)

        return {
            "raw_text": text or "",
            "stage1_text": stage1_text,
            "stage2_text": stage2_text,
            "stage3_text": stage3_text,
            "final_text": final_text,
            "wire_tts_text": wire_tts_text,
            "vocalized_urdu_text": vocalized_urdu,
            "unvocalized_urdu_text": unvocalized_urdu,
            "pause_sculpted_text": pause_sculpted_text,
            "pause_units": pause_units,
            "pause_summary": pause_summary,
            "agent_id": routing["voice_id"],
            "engine_voice": engine_voice,
            "target_script": target_script,
            "kavya_locked": kavya_locked,
            "corrections": corrections,
            "memory_applied": memory_applied,
            "nuqta_inventory": DEFAULT_CLEANER.nuqta_inventory(stage3_text),
        }

    @classmethod
    def calibrate_all_voices(
        cls,
        benchmark_sher: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Runs a standard nuqta + izafat benchmark sher through every active male, female,
        and local/cloned voice persona and validates script routing, nuqta/izafat/vocalization,
        and Kavya lock status.
        """
        from backend.poetry_voice_trainer import get_female_personas, get_male_personas
        from backend.voice_registry import CURATED_POETIC_METADATA

        sher = (benchmark_sher or "").strip() or _DEFAULT_CALIBRATION_SHER
        candidates: List[Dict[str, Any]] = []
        seen_ids: Set[str] = set()

        # Priority ordered roster: Locked Kavya + 4 Females + 5 Males + remaining curated models
        ordered_entries: List[Dict[str, Any]] = []
        if "veena-kavya" in CURATED_POETIC_METADATA:
            ordered_entries.append({"id": "veena-kavya", **CURATED_POETIC_METADATA["veena-kavya"]})
        ordered_entries.extend(get_female_personas())
        ordered_entries.extend(get_male_personas())
        for vid, meta in CURATED_POETIC_METADATA.items():
            ordered_entries.append({"id": vid, **meta})

        for meta in ordered_entries:
            vid = str(meta.get("id") or "").strip()
            if not vid or vid in seen_ids:
                continue
            seen_ids.add(vid)
            candidates.append(meta)

        results: List[Dict[str, Any]] = []
        passed_count = 0
        for meta in candidates:
            vid = meta["id"]
            res = cls.prepare(sher, meta, apply_memory=True, increment_memory_usage=False)
            ts = res["target_script"]
            ft = res["final_text"]
            wire = res["wire_tts_text"]

            if res["kavya_locked"]:
                # Kavya keeps her locked Veena anchors ('ghazal', 'manzil') while Stage 3 preserves dotted Devanagari + izafat
                s3 = res["stage3_text"]
                has_script_ok = bool(_HAS_DEV_RE.search(ft)) and not bool(_HAS_UR_RE.search(ft))
                has_nuqta_ok = ("क़यामत" in s3 and "ग़ज़ल" in s3 and "फ़रियाद" in s3) and ("क़यामत" in ft and ("फ़रियाद" in ft or "fariyaad" in ft))
            elif ts == "urdu":
                has_script_ok = bool(_HAS_UR_RE.search(ft)) and not bool(_HAS_DEV_RE.search(ft)) and not bool(_HAS_LAT_RE.search(ft))
                has_nuqta_ok = ("غَزَل" in ft or "غزل" in ft) and ("فَرْیاد" in ft or "فریاد" in ft)
            elif ts == "hinglish":
                has_script_ok = bool(_HAS_LAT_RE.search(ft)) and not bool(_HAS_DEV_RE.search(ft)) and not bool(_HAS_UR_RE.search(ft))
                has_nuqta_ok = "ghazal" in ft.lower() and ("fariyaad" in ft.lower() or "fariyad" in ft.lower())
            else:
                has_script_ok = bool(_HAS_DEV_RE.search(ft)) and not bool(_HAS_UR_RE.search(ft))
                has_nuqta_ok = ("ग़ज़ल" in ft and "क़यामत" in ft and "ख़ामोशी" in ft and "फ़रियाद" in ft)

            passed = bool(has_script_ok and has_nuqta_ok and wire)
            if passed:
                passed_count += 1
            results.append({
                "voice_id": vid,
                "name": meta.get("short_name") or meta.get("name") or vid,
                "gender": str(meta.get("gender") or "female").capitalize(),
                "engine_voice": res["engine_voice"],
                "target_script": ts,
                "kavya_locked": res["kavya_locked"],
                "passed": passed,
                "preview_snippet": ft,
                "wire_snippet": wire,
                "corrections_count": len(res["corrections"]),
                "pause_summary": res["pause_summary"],
            })

        return {
            "success": True,
            "benchmark_sher": sher,
            "total_voices": len(results),
            "passed_count": passed_count,
            "failed_count": len(results) - passed_count,
            "kavya_locked": True,
            "results": results,
        }


DEFAULT_TUTOR = PoetryTalaffuzTutor()
