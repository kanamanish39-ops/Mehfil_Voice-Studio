"""
Mehfil Voice Studio - Shared Shayarana Prosody & Talaffuz Training Layer
=========================================================================
Unified poetic delivery conditioning pipeline shared across all studio voices:
1. Canonical persona configuration (`data/voice_personas.json`)
2. Target-script & Nuqta alignment (Urdu Nastaliq vs NFC Dotted Devanagari vs Indian Hinglish)
3. Persistent Pronunciation Memory enforcement (Devanagari + Urdu + Hinglish)
4. Poetic Meter (Beher) & Breath-Pause parser (300ms caesura, 750ms misra, 1400ms sher)
5. Per-voice FFmpeg acoustic mastering delegation
"""

from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from pydub import AudioSegment

from backend.config import BASE_DIR
from backend.talaffuz_cleaner import DEFAULT_CLEANER

PERSONAS_JSON_PATH = BASE_DIR / "data" / "voice_personas.json"

DEFAULT_CAESURA_PAUSE_MS = 300
DEFAULT_MISRA_PAUSE_MS = 750
DEFAULT_SHER_PAUSE_MS = 1400


class VoiceWorkerOfflineError(RuntimeError):
    """Raised explicitly when a local/remote clone GPU worker is offline instead of silently substituting Madhur."""


@lru_cache(maxsize=1)
def _load_personas_doc() -> Dict[str, Any]:
    if not PERSONAS_JSON_PATH.exists():
        return {"canonical_sample_sher": "क़यामत की ख़ामोशी में एक ग़ज़ल सुनाऊँ,\nइश्क़ की मंज़िल पर फ़रियाद लिख जाऊँ।", "male_personas": []}
    with open(PERSONAS_JSON_PATH, "r", encoding="utf-8") as fh:
        return json.load(fh)


def reload_voice_personas() -> None:
    """Clears cached persona definitions (useful in tests)."""
    _load_personas_doc.cache_clear()


def get_canonical_sample_sher() -> str:
    """Returns the shared sample couplet used for dry-vocal side-by-side voice comparison."""
    doc = _load_personas_doc()
    return str(
        doc.get("canonical_sample_sher")
        or "क़यामत की ख़ामोशी में एक ग़ज़ल सुनाऊँ,\nइश्क़ की मंज़िल पर फ़रियाद लिख जाऊँ।"
    )


def get_male_personas() -> List[Dict[str, Any]]:
    """Returns copies of all registered distinct male poetry personas."""
    doc = _load_personas_doc()
    return [dict(item) for item in (doc.get("male_personas") or [])]


def get_female_personas() -> List[Dict[str, Any]]:
    """Returns copies of all registered distinct non-Kavya female poetry personas."""
    doc = _load_personas_doc()
    return [dict(item) for item in (doc.get("female_personas") or [])]


def get_all_personas() -> List[Dict[str, Any]]:
    """Returns both male and female curated poetry personas from voice_personas.json."""
    return get_male_personas() + get_female_personas()


def is_kavya_persona(persona: Union[str, Dict[str, Any], None]) -> bool:
    """
    CRITICAL GUARDRAIL: Identifies Kavya (veena-kavya) so the shared trainer
    strictly bypasses her text, prosody, pause, and mastering pipeline without altering her output.
    """
    if isinstance(persona, dict):
        vid = str(persona.get("id") or "").strip().lower()
        synth = str(persona.get("synthesis_voice_id") or "").strip().lower()
        eng = str(persona.get("engine") or "").strip().lower()
        return vid in ("veena-kavya", "kavya") or (eng == "local_veena" and synth == "kavya")
    clean = str(persona or "").strip().lower()
    return clean in ("veena-kavya", "kavya")


def get_persona_alias_map() -> Dict[str, str]:
    """Maps persona aliases and underlying engine IDs to their canonical persona ID."""
    mapping: Dict[str, str] = {}
    for item in get_all_personas():
        cid = str(item.get("id") or "").strip()
        if not cid:
            continue
        mapping[cid] = cid
        mapping[cid.lower()] = cid
        for alias in item.get("aliases") or []:
            a = str(alias).strip()
            if a:
                mapping[a] = cid
                mapping[a.lower()] = cid
    return mapping


def get_persona_spec(persona_or_id: Union[str, Dict[str, Any], None]) -> Optional[Dict[str, Any]]:
    """Looks up canonical persona spec from an ID, alias, or metadata dictionary."""
    if is_kavya_persona(persona_or_id):
        return None
    if isinstance(persona_or_id, dict):
        candidates = [
            persona_or_id.get("persona_id"),
            persona_or_id.get("id"),
            persona_or_id.get("synthesis_voice_id"),
        ]
    else:
        candidates = [persona_or_id]

    alias_map = get_persona_alias_map()
    by_id = {str(p["id"]): p for p in get_all_personas() if p.get("id")}
    for cand in candidates:
        c = str(cand or "").strip()
        if not c:
            continue
        canonical = alias_map.get(c) or alias_map.get(c.lower())
        if canonical and canonical in by_id:
            return dict(by_id[canonical])
    return None


def resolve_target_script(persona: Union[str, Dict[str, Any], None]) -> str:
    """
    Resolves whether a persona expects 'urdu' (Nastaliq), 'hinglish' (Roman),
    or 'devanagari' (NFC Dotted Devanagari).
    """
    if isinstance(persona, dict) and persona.get("target_script"):
        ts = str(persona["target_script"]).strip().lower()
        if ts in ("urdu", "devanagari"):
            return ts

    spec = get_persona_spec(persona)
    if spec and spec.get("target_script"):
        ts_spec = str(spec["target_script"]).strip().lower()
        if ts_spec in ("urdu", "devanagari"):
            return ts_spec

    meta = persona if isinstance(persona, dict) else {"id": str(persona or "")}
    if not isinstance(persona, dict) and str(persona or "").strip():
        try:
            from backend.voice_registry import resolve_voice_info
            resolved_meta = resolve_voice_info(str(persona).strip())
            if resolved_meta:
                meta = resolved_meta
        except Exception:
            pass

    vid = str(meta.get("synthesis_voice_id") or meta.get("id") or "")
    loc = str(meta.get("locale") or "")
    lang = str(meta.get("language") or "").lower()
    comp = str(meta.get("compiler") or "").lower()
    ts_m = str(meta.get("target_script") or "").strip().lower()

    if ts_m in ("urdu", "devanagari"):
        return ts_m
    if loc.startswith("ur") or vid.startswith("ur-") or comp == "ur_script" or lang == "urdu":
        return "urdu"
    if loc.startswith("en-IN") or vid.startswith("en-IN") or comp == "en_in_roman" or lang == "hinglish":
        return "urdu" if any(t in vid.lower() for t in ("kabir", "meera", "prabhat", "neerja", "ananya", "aarav")) else "devanagari"
    return "devanagari"


def _post_clean_urdu_nasal_hamza(urdu_text: str) -> str:
    """Repairs common Devanagari->Urdu hamza+noon-ghunna nasalization slips (e.g., جاؤن۔ -> جاؤں۔)."""
    if not urdu_text:
        return urdu_text
    urdu_letter = r"[\u0620-\u065F\u066E-\u06D3\u06D5-\u06FF]"
    fixed = re.sub(rf"جاؤن(?!{urdu_letter})", "جاؤں", urdu_text)
    fixed = re.sub(rf"سناؤن(?!{urdu_letter})", "سناؤں", fixed)
    fixed = re.sub(rf"آؤن(?!{urdu_letter})", "آؤں", fixed)
    fixed = re.sub(rf"پاؤن(?!{urdu_letter})", "پاؤں", fixed)
    fixed = re.sub(rf"لاؤن(?!{urdu_letter})", "لاؤں", fixed)
    fixed = re.sub(rf"بتاؤن(?!{urdu_letter})", "بتاؤں", fixed)
    return unicodedata.normalize("NFC", fixed)


def prepare_text_for_voice(
    text: str,
    persona: Union[str, Dict[str, Any], None],
    *,
    apply_memory: bool = True,
    increment_memory_usage: bool = False,
    is_misra_e_sani: bool = False,
    retune_phonetics: bool = False,
) -> Tuple[str, Dict[str, Any]]:
    """
    Prepares raw poetic text cleanly for the selected persona:
    1. Canonical NFC & Nuqta cleanup via HindustaniTextCleaner
    2. Applies Pronunciation Memory (covering both Devanagari and Urdu entries)
    3. Converts to persona's native script (Urdu Nastaliq / Dotted Devanagari / Indian Hinglish)
    4. Runs shared Shayarana diction & talaffuz compiler (`prepare_professional_reading`)
    """
    from backend.phonetic_memory import apply_pronunciation_memory
    from backend.reader_accent import prepare_professional_reading
    from backend.services.script_converter import convert_script
    from backend.talaffuz_tutor import PoetryTalaffuzTutor, assert_native_recitation_script

    # Universal 5-Stage Talaffuz Tutor (Stage 1-3 normalize/memory/lexicon cleanly for ALL voices including Kavya)
    tutor_res = PoetryTalaffuzTutor.prepare(
        text or "",
        persona,
        apply_memory=apply_memory,
        increment_memory_usage=increment_memory_usage,
        is_misra_e_sani=is_misra_e_sani,
        retune_phonetics=retune_phonetics,
    )

    # Strictly preserve Kavya model/pitch/rate/EQ while feeding strictly NFC Dotted Devanagari
    if is_kavya_persona(persona):
        kavya_meta = dict(persona) if isinstance(persona, dict) else {
            "id": "veena-kavya", "engine": "local_veena", "synthesis_voice_id": "kavya", "compiler": "indic_veena", "locale": "hi-IN"
        }
        k_out, _ = assert_native_recitation_script(
            tutor_res.get("final_text") or tutor_res.get("stage3_text") or (text or ""),
            target_script="hindi",
            agent_id="veena-kavya",
        )
        return k_out, {
            "target_script": "kavya_locked",
            "kavya_locked": True,
            "persona_id": kavya_meta.get("id") or "veena-kavya",
            "memory_applied": tutor_res.get("memory_applied") or [],
            "phonetic_fixes": tutor_res.get("corrections") or [],
            "tutor_corrections": tutor_res.get("corrections") or [],
            "pause_sculpted_text": tutor_res.get("pause_sculpted_text") or "",
        }

    raw_cleaned = tutor_res.get("stage3_text") or DEFAULT_CLEANER.clean(text or "")
    if not raw_cleaned:
        return "", {"target_script": resolve_target_script(persona), "memory_applied": [], "phonetic_fixes": [], "tutor_corrections": []}

    spec = get_persona_spec(persona)
    if isinstance(persona, dict):
        voice_meta = dict(persona)
        if spec:
            for k in ("target_script", "compiler", "synthesis_voice_id", "locale", "language"):
                if not voice_meta.get(k) and spec.get(k):
                    voice_meta[k] = spec[k]
    elif spec:
        voice_meta = dict(spec)
    else:
        voice_meta = dict(tutor_res.get("voice_meta") or {"id": str(persona or ""), "engine": "edge_tts"})

    target_script = str(tutor_res.get("target_script") or resolve_target_script(voice_meta))
    memory_applied: List[Dict[str, Any]] = list(tutor_res.get("memory_applied") or [])

    work_text = raw_cleaned
    # Note: apply_memory already ran in Stage 2 of PoetryTalaffuzTutor; keep dual-script paired memory ready for post check
    pre_mem = memory_applied

    # Align script cleanly BEFORE professional compiler so mismatched voices never receive wrong script
    has_dev = bool(re.search(r"[\u0900-\u097F]", work_text))
    has_ur = bool(re.search(r"[\u0600-\u06FF]", work_text))
    has_lat = bool(re.search(r"[A-Za-z]", work_text))

    # Apply shared classical Urdu + Shuddh Hindi lehja upgrades (shielding User Memory outputs!)
    shared_lehja_fixes: List[Dict[str, Any]] = []
    if has_dev:
        from backend.kavya_talaffuz import apply_shared_hindustani_lehja
        from backend.talaffuz_tutor import _pua_sentinel

        _mem_shield: Dict[str, str] = {}
        for _mi, _mrec in enumerate(pre_mem or []):
            _mphon = str(_mrec.get("phonetic_tts") or _mrec.get("pronunciation") or "").strip()
            if _mphon and _mphon in work_text:
                _mtag = _pua_sentinel("\uE005", _mi)
                _mem_shield[_mtag] = _mphon
                work_text = work_text.replace(_mphon, _mtag)

        # For Urdu agents, restore nuqtas BEFORE Devanagari->Urdu conversion so ق/خ/غ/ز/ف map accurately;
        # keep izafat linking for Devanagari agents (Urdu script converter handles izafat natively in Nastaliq).
        work_text, shared_lehja_fixes = apply_shared_hindustani_lehja(
            work_text,
            apply_nuqta=True,
            apply_hindi_lehja=(target_script != "urdu"),
            apply_izafat=(target_script != "urdu"),
        )
        for _mtag, _mphon in _mem_shield.items():
            work_text = work_text.replace(_mtag, _mphon)

    if target_script == "urdu" and (has_dev or has_lat):
        conv = convert_script(work_text, target_mode="urdu", apply_memory_check=False)
        work_text = _post_clean_urdu_nasal_hamza(conv.get("converted_text") or work_text)
    elif target_script == "devanagari" and (has_ur or (has_lat and not has_dev)):
        conv = convert_script(work_text, target_mode="hindi", apply_memory_check=False)
        work_text = DEFAULT_CLEANER.clean(conv.get("converted_text") or work_text)
        if re.search(r"[\u0900-\u097F]", work_text):
            from backend.kavya_talaffuz import apply_shared_hindustani_lehja
            work_text, post_lehja = apply_shared_hindustani_lehja(work_text)
            shared_lehja_fixes.extend(post_lehja)

    if target_script == "urdu":
        voice_meta["compiler"] = "ur_script"
        voice_meta["language"] = "Urdu"
        if not str(voice_meta.get("locale") or "").startswith("ur"):
            voice_meta["locale"] = "ur-IN"
    else:
        if str(voice_meta.get("compiler") or "") == "en_in_roman":
            voice_meta["compiler"] = "hi_in_sahityik"
        voice_meta.setdefault("compiler", "hi_in_sahityik")
        voice_meta["language"] = "Hindi"
        if not str(voice_meta.get("locale") or "").startswith("hi"):
            voice_meta["locale"] = "hi-IN"

    prepared_text, phonetic_fixes = prepare_professional_reading(
        work_text,
        voice_meta,
        is_misra_e_sani=is_misra_e_sani,
        retune_phonetics=retune_phonetics,
    )

    if target_script == "urdu":
        prepared_text = _post_clean_urdu_nasal_hamza(prepared_text)

    if apply_memory:
        post_text, post_mem = apply_pronunciation_memory(
            prepared_text,
            increment_usage=increment_memory_usage and not bool(pre_mem),
            target_script=target_script,
        )
        if post_mem:
            prepared_text = post_text
            seen_ids = {m.get("id") for m in memory_applied}
            for rec in post_mem:
                if rec.get("id") not in seen_ids:
                    memory_applied.append(rec)

    final_text, gate_info = assert_native_recitation_script(
        prepared_text,
        target_script=("urdu" if target_script == "urdu" else "hindi"),
        agent_id=str(voice_meta.get("id") or ""),
        source_context=text or "",
    )
    return final_text, {
        "target_script": target_script,
        "persona_id": voice_meta.get("id"),
        "memory_applied": memory_applied,
        "phonetic_fixes": list(shared_lehja_fixes) + list(phonetic_fixes or []),
        "tutor_corrections": tutor_res.get("corrections") or [],
        "urdu_vocalized_text": tutor_res.get("vocalized_urdu_text") or "",
        "pause_sculpted_text": tutor_res.get("pause_sculpted_text") or "",
        "native_gate": gate_info,
    }


def _split_caesura_clauses(line: str) -> List[str]:
    """
    Splits a long single misra at mid-line caesura breaks (',' / '،' / '—' / '–')
    only when both sides contain meaningful phrase content (>= 2 words on comma, >= 1 word on em-dash)
    so Edge-TTS breath pauses feel poetic rather than choppy.
    """
    clean_line = (line or "").strip()
    if not clean_line:
        return []

    parts = re.split(r"\s*([—–]|,|،)\s*", clean_line)
    if len(parts) < 3:
        return [clean_line]

    chunks: List[str] = []
    cur = parts[0].strip()
    idx = 1
    while idx < len(parts):
        sep = parts[idx]
        nxt = parts[idx + 1].strip() if idx + 1 < len(parts) else ""
        idx += 2
        if not nxt:
            cur = f"{cur}{sep}".strip()
            continue

        cur_words = len(re.findall(r"[\w\u0900-\u097F\u0600-\u06FF]+", cur))
        nxt_words = len(re.findall(r"[\w\u0900-\u097F\u0600-\u06FF]+", nxt))
        should_split = (sep in ("—", "–") and cur_words >= 1 and nxt_words >= 1) or (cur_words >= 2 and nxt_words >= 2)
        if should_split:
            chunks.append(cur)
            cur = nxt
        else:
            joiner = " — " if sep in ("—", "–") else f"{sep} "
            cur = f"{cur}{joiner}{nxt}".strip()

    if cur:
        chunks.append(cur)
    return [c for c in chunks if c.strip()]


def parse_poetic_meter_units(
    text: str,
    persona: Union[str, Dict[str, Any], None] = None,
    emotion_key: str = "neutral",
    intensity_key: str = "balanced",
) -> List[Dict[str, Any]]:
    """
    Parses poetry into phrase + calibrated Beher breath-pause units:
    - Caesura (mid-line ',' / '—'): 300ms baseline (sculpted dynamically per emotion)
    - Misra (single newline / line break): 750ms baseline
    - Sher (double newline '\n\n' or terminal '।'/'۔' stanza boundary): 1400ms baseline
    Kavya at neutral emotion retains the original parse_into_recitation_units baseline untouched.
    """
    from backend.emotion_engine import get_emotion_pause_timings, resolve_emotion_key

    resolved_em = resolve_emotion_key(emotion_key)
    if is_kavya_persona(persona) and resolved_em == "neutral":
        from backend.processor import parse_into_recitation_units
        return parse_into_recitation_units(text, is_auto_format=False)

    spec = get_persona_spec(persona) or (persona if isinstance(persona, dict) else {}) or {}
    if resolved_em != "neutral":
        caesura_ms, misra_ms, sher_ms = get_emotion_pause_timings(resolved_em, intensity_key)
    else:
        caesura_ms = int(spec.get("caesura_pause_ms") or DEFAULT_CAESURA_PAUSE_MS)
        misra_ms = int(spec.get("misra_pause_ms") or DEFAULT_MISRA_PAUSE_MS)
        sher_ms = int(spec.get("sher_pause_ms") or DEFAULT_SHER_PAUSE_MS)

    normalized = re.sub(r"[\u200b\ufeff\u200e\u200f]", "", (text or "").replace("\r\n", "\n")).strip()
    if not normalized:
        return []

    stanzas = [s.strip() for s in re.split(r"\n\s*\n+", normalized) if s.strip()]
    units: List[Dict[str, Any]] = []
    misra_counter = 1
    total_stanzas = len(stanzas)

    for s_idx, stanza_block in enumerate(stanzas):
        raw_lines = [l.strip() for l in stanza_block.splitlines() if l.strip()]
        n_lines = len(raw_lines)
        for l_idx, line in enumerate(raw_lines):
            is_misra_e_sani = (misra_counter % 2 == 0) if n_lines == 1 else (l_idx % 2 == 1)
            is_last_in_stanza = (l_idx == n_lines - 1)
            clauses = _split_caesura_clauses(line)

            for c_idx, clause in enumerate(clauses):
                units.append({
                    "type": "phrase",
                    "text": clause,
                    "misra_num": misra_counter,
                    "line_index": l_idx,
                    "clause_index": c_idx,
                    "clause_count": len(clauses),
                    "stanza_index": s_idx,
                    "total_stanzas": total_stanzas,
                    "is_odd_misra": not is_misra_e_sani,
                    "is_misra_e_sani": is_misra_e_sani,
                    "is_last_line_in_stanza": is_last_in_stanza,
                    "is_caesura_fragment": len(clauses) > 1,
                })
                if c_idx < len(clauses) - 1:
                    units.append({
                        "type": "pause",
                        "pause_type": "caesura",
                        "duration_ms": caesura_ms,
                        "phrase_hint": clause,
                        "description": f"सकता / अल्प-विराम (Caesura {caesura_ms}ms)",
                    })

            misra_counter += 1
            if not is_last_in_stanza:
                line_ends_sher = bool(re.search(r"[।۔]\s*$", line))
                p_type = "sher" if line_ends_sher else "misra"
                p_ms = sher_ms if line_ends_sher else misra_ms
                units.append({
                    "type": "pause",
                    "pause_type": p_type,
                    "duration_ms": p_ms,
                    "phrase_hint": line,
                    "description": f"मिसरा ठहराव ({p_ms}ms)",
                })

        if s_idx < total_stanzas - 1:
            units.append({
                "type": "pause",
                "pause_type": "sher",
                "duration_ms": sher_ms,
                "phrase_hint": stanza_block,
                "description": f"शेर वक़्फ़ा (Sher {sher_ms}ms)",
            })

    return units


def apply_persona_mastering(
    segment: AudioSegment,
    persona: Union[str, Dict[str, Any], None],
    *,
    using_xtts: bool = False,
) -> AudioSegment:
    """Applies the persona's clean FFmpeg vocal mastering chain (leaving Kavya untouched)."""
    if is_kavya_persona(persona):
        return segment
    from backend.voice_profiles import apply_ffmpeg_clean_eq

    if is_kavya_persona(persona):
        from backend.processor import parse_into_recitation_units
        return parse_into_recitation_units(text, is_auto_format=False)

    spec = get_persona_spec(persona) or (persona if isinstance(persona, dict) else {}) or {}
    eq_filter = str(spec.get("eq_filter") or "").strip()
    if using_xtts and spec.get("xtts_eq_filter"):
        eq_filter = str(spec.get("xtts_eq_filter")).strip()
    return apply_ffmpeg_clean_eq(segment, eq_filter)
