"""
Mehfil Voice Studio - Gemini Emotion Calibrator & Live Poem/Story Flow Director
===============================================================================
Two complementary subsystems strictly locked to preserve each voice agent's
authentic acoustic signature (ZERO tone drift, ZERO forced pitch warping):

1. Offline 12-Mood Calibration Loop (`calibrate_mood_with_gemini`):
   Synthesizes 3 benchmark passages (couplet, story-with-dialogue, emotional monologue),
   grades via Gemini Audio Judge, and saves bounded refinements into
   `data/emotion_calibration.json` ONLY when composite naturalness improves.

2. Live Per-Poem & Per-Story "Auto Emotional Flow" Director (`direct_recitation_flow`):
   Produces a compact JSON Performance Score (`detected_format`, per-segment
   `micro_emotion`, clamped rate/pitch offsets, pre/post pause timings, and
   `<= 2` `punch_words` per segment) in < 3.8s (SHA-256 RAM cached), falling back
   instantly to a deterministic poetic/story contour analyzer when `GEMINI_API_KEY`
   is unset or unavailable.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import re
import tempfile
import time
import unicodedata
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from backend.config import DATA_DIR, IS_READONLY_FS
from backend.emotion_engine import (
    EMOTION_CALIBRATION_FILE,
    EMOTION_PROFILES,
    TONE_LOCK_BOUNDS,
    clamp_tone_locked_calibration,
    get_emotion_profile,
    get_emotion_sample_line,
    invalidate_emotion_calibration_cache,
    load_emotion_calibrations,
    resolve_emotion_key,
)
from backend.gemini_voice_coach import (
    ENGINE_GROUPS,
    REPRESENTATIVE_VOICE_BY_GROUP,
    call_gemini_generate_json,
    ensure_persistent_repo_writable,
)
from backend.processor import parse_into_recitation_units, resolve_content_mode
from backend.pronunciation_engine import resolve_engine_group
from backend.universal_phonetics import _atomic_write_json, get_path_lock

_FLOW_CACHE_MAX = 256
_FLOW_LRU_CACHE: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()

_EMOTION_FOCUS_WORDS = {
    "ख़ामोशी", "खामोशी", "राज़", "राज", "दर्द", "ज़ख़्म", "जख्म", "वक़्त", "वक्त",
    "इश्क़", "इश्क", "वफ़ा", "वफा", "तन्हाई", "सन्नाटा", "आँसू", "मुस्कान", "अफ़साना",
    "दास्तान", "ख़्वाब", "ख्वाब", "इंतज़ार", "इंतजार", "सुकून", "जुदाई", "मोहब्बत",
    "क़िस्मत", "किस्मत", "शब", "ग़म", "गम", "ख़ुदा", "खुदा", "आईना", "आइना",
    "ख़ुद", "खुद", "दुनिया", "रूह", "महफ़िल", "ज़माना", "नज़र", "लफ़्ज़", "ख़त",
    "خاموشی", "راز", "درد", "زخم", "وقت", "عشق", "وفا", "تنہائی", "سناٹا", "آنسو",
    "مسکان", "افسانہ", "داستان", "خواب", "انتظار", "سکون", "جدائی", "محبت",
    "khamoshi", "khaamoshi", "raaz", "dard", "zakhm", "waqt", "ishq", "wafa",
    "tanhai", "sannata", "muskaan", "khwaab", "intezaar", "sukoon", "mohabbat",
}

_BENCHMARK_STORIES: Dict[str, str] = {
    "neutral": 'कमरे में धीमी रोशनी थी। उसने डायरी बंद करते हुए कहा, "हर बात शब्दों में नहीं कही जाती।" बाहर हवा बस चलती रही।',
    "happy": 'सुबह की धूप खिड़की से अंदर आई। माँ ने मुस्कुराकर कहा, "आज का दिन सच में कुछ ख़ास है!" पूरे घर में चहल-पहल गूँज उठी।',
    "sad": 'बारिश थम चुकी थी, पर आँगन अभी भी भीगा था। उसने धीरे से कहा, "कुछ लोग लौटकर नहीं आते..." और फिर ख़ामोशी पसर गई।',
    "romantic": 'चाँदनी रात में छत पर हल्की हवा चल रही थी। उसने नज़रें झुकाकर कहा, "तुम्हारे बिना वक़्त भी ठहरा सा लगता है।"',
    "angry": 'अब सब्र का बाँध टूट चुका था। उसने मेज़ पर हाथ रखकर कहा, "झूठ की यह कहानी आज यहीं ख़त्म होगी!"',
    "narration": 'बरसों पुरानी उस हवेली के दरवाज़े पर आज फिर दस्तक हुई। बूढ़े चौकीदार ने लालटेन उठाकर पूछा, "कौन है इतनी रात गए..." सन्नाटे ने जवाब नहीं दिया।',
}

_BENCHMARK_MONOLOGUES: Dict[str, str] = {
    "neutral": "ज़िंदगी हमेशा तेज़ नहीं चलती। कभी-कभी रुककर सुनना पड़ता है कि दिल क्या कह रहा है।",
    "sad": "हमने सोचा था वक़्त हर ज़ख़्म भर देगा... मगर कुछ यादें वक़्त के साथ और गहरी हो जाती हैं।",
    "romantic": "न जाने क्या कशिश है तुम्हारी इन ख़ामोश बातों में, कि हर लफ़्ज़ सुनने को दिल बार-बार ठहर जाता है।",
    "narration": "अक्सर सबसे बड़े बदलते मौसम बाहर नहीं, इंसान के भीतर चुपचाप जन्म लेते हैं... और कहानी वहीं से शुरू होती है।",
}


def build_mood_benchmark_passages(mood_key: str) -> List[Dict[str, str]]:
    """Returns 3 representative calibration passages (couplet, story dialogue, emotional monologue)."""
    mk = resolve_emotion_key(mood_key)
    first_line = get_emotion_sample_line(mk)
    couplet = f"{first_line}\nऔर हर धड़कन में बस एक ही एहसास बाक़ी है।"
    story = _BENCHMARK_STORIES.get(mk, _BENCHMARK_STORIES["neutral"])
    monologue = _BENCHMARK_MONOLOGUES.get(mk, _BENCHMARK_MONOLOGUES["neutral"])
    return [
        {"kind": "couplet", "text": couplet, "content_mode": "poem"},
        {"kind": "story_dialogue", "text": story, "content_mode": "story"},
        {"kind": "monologue", "text": monologue, "content_mode": "paragraph"},
    ]


# ---------------------------------------------------------------------------
# Offline 12-Mood Calibration Loop (`calibrate_mood_with_gemini`)
# ---------------------------------------------------------------------------

async def _default_mood_benchmark_synthesizer(
    *,
    passages: Sequence[Dict[str, str]],
    voice_id: str,
    mood_key: str,
    override_params: Optional[Dict[str, Any]] = None,
) -> Tuple[bytes, str]:
    from pydub import AudioSegment
    from backend.tts_engine import synthesize_single_pass, resolve_voice_info, loudnorm_speech_to_lufs
    from backend.voice_profiles import get_voice_profile

    voice_info = resolve_voice_info(voice_id)
    actual_voice = str(voice_info.get("synthesis_voice_id") or voice_info.get("id") or voice_id)
    engine = str(voice_info.get("engine") or "edge_tts")
    locale = str(voice_info.get("locale") or "hi-IN")
    preset = get_emotion_profile(mood_key)
    if isinstance(override_params, dict):
        clamped = clamp_tone_locked_calibration(override_params)
        preset["rate"] = int(preset.get("rate", 0)) + clamped["rate_delta_pct"]
        preset["pitch"] = int(preset.get("pitch", 0)) + max(-2, min(2, int(round(clamped["pitch_delta_pct"]))))
        preset["misra_pause_ms"] = clamped["oola_sani_pause_ms"]
        preset["sher_pause_ms"] = clamped["couplet_waqfa_ms"]
        preset["post_gain"] = max(-5.5, min(2.5, round(float(preset.get("post_gain", 0.0)) + clamped["dsp_warmth_db"], 2)))
    profile = get_voice_profile(voice_id)

    combined = AudioSegment.silent(duration=180, frame_rate=44100).set_channels(1)
    sep = AudioSegment.silent(duration=650, frame_rate=44100).set_channels(1)
    for item in passages:
        units = parse_into_recitation_units(item["text"], is_auto_format=False, content_mode=item.get("content_mode", "poem"))
        seg, _, _, _, _ = await synthesize_single_pass(
            units=units,
            engine=engine,
            actual_voice=actual_voice,
            locale=locale,
            effective_speed=1.00,
            effective_pitch=0,
            preset=preset,
            profile=profile,
            voice_info=voice_info,
            emotion_key=mood_key,
            emotion_intensity="balanced",
            requested_voice_key=voice_id,
            pause_scale=1.00,
            content_mode=item.get("content_mode", "poem"),
        )
        combined = combined + seg.set_frame_rate(44100).set_channels(1) + sep

    combined = loudnorm_speech_to_lufs(combined, target_lufs=-16.0).set_frame_rate(22050).set_channels(1)
    with tempfile.TemporaryDirectory(prefix="mehfil_cal_") as tmp_dir:
        out_mp3 = Path(tmp_dir) / "cal.mp3"
        try:
            combined.export(str(out_mp3), format="mp3", bitrate="64k")
            return out_mp3.read_bytes(), "audio/mp3"
        except Exception:
            out_wav = Path(tmp_dir) / "cal.wav"
            combined.export(str(out_wav), format="wav")
            return out_wav.read_bytes(), "audio/wav"


def _gemini_grade_mood_audio(
    *,
    audio_bytes: bytes,
    mime_type: str,
    mood_key: str,
    engine_group: str,
    passages: Sequence[Dict[str, str]],
    current_params: Dict[str, Any],
    judge_fn: Optional[Callable[..., Any]] = None,
) -> Tuple[Dict[str, Any], str]:
    if judge_fn is not None:
        res = judge_fn(
            audio_bytes=audio_bytes,
            mime_type=mime_type,
            mood_key=mood_key,
            engine_group=engine_group,
            passages=list(passages),
            current_params=dict(current_params),
        )
        return dict(res or {}), "mock-judge"

    b64_audio = base64.b64encode(audio_bytes).decode("ascii")
    passages_txt = "\n".join(f"- ({p['kind']}): {p['text']}" for p in passages)
    prompt = (
        "You are an expert Hindustani voice director grading synthesized TTS audio for mood calibration.\n"
        f"Mood: {mood_key}. Engine Group: {engine_group}.\n"
        f"Current clamped deltas: {current_params}\n"
        f"Passages:\n{passages_txt}\n\n"
        "Grade the audio 1..10 on:\n"
        "- emotional_authenticity\n- pacing_flow\n- misra_arc\n- pause_naturalness\n- robotic_artifacts (10 = zero artifacts)\n\n"
        "And suggest refined numeric deltas strictly inside safe tone-lock bounds:\n"
        f"- rate_delta_pct: [-12, +8]\n- pitch_delta_pct: [-2.0, +2.0]\n"
        f"- oola_sani_pause_ms: [300, 900]\n- couplet_waqfa_ms: [650, 1400]\n"
        f"- pre_punchword_pause_ms: [150, 380]\n- dsp_warmth_db: [-2.0, +2.5]\n\n"
        "Return ONLY strict JSON:\n"
        '{"scores":{"emotional_authenticity":8,"pacing_flow":8,"misra_arc":8,"pause_naturalness":8,"robotic_artifacts":9},'
        '"composite_score":8.2,"critique":"...","proposed_adjustments":{"rate_delta_pct":0,"pitch_delta_pct":0.0,'
        '"oola_sani_pause_ms":540,"couplet_waqfa_ms":1150,"pre_punchword_pause_ms":230,"dsp_warmth_db":0.0}}'
    )
    parsed, model_used = call_gemini_generate_json(
        parts=[
            {"inlineData": {"mimeType": mime_type, "data": b64_audio}},
            {"text": prompt},
        ],
        temperature=0.15,
        max_output_tokens=1024,
        timeout_sec=24.0,
    )
    return (parsed if isinstance(parsed, dict) else {}), model_used


def _compute_composite_score(grade: Dict[str, Any]) -> float:
    scores = grade.get("scores") if isinstance(grade.get("scores"), dict) else {}
    keys = ("emotional_authenticity", "pacing_flow", "misra_arc", "pause_naturalness", "robotic_artifacts")
    vals = []
    for k in keys:
        if k in scores:
            try:
                vals.append(max(1.0, min(10.0, float(scores[k]))))
            except (TypeError, ValueError):
                pass
    if vals:
        return round(sum(vals) / len(vals), 3)
    try:
        return round(max(1.0, min(10.0, float(grade.get("composite_score", 7.0)))), 3)
    except (TypeError, ValueError):
        return 7.0


async def async_calibrate_mood_with_gemini(
    mood_key: str,
    engine_group: str = "hi-IN",
    sample_voice_id: Optional[str] = None,
    max_rounds: int = 3,
    *,
    cal_path: Optional[Path] = None,
    synthesizer_fn: Optional[Callable[..., Any]] = None,
    judge_fn: Optional[Callable[..., Any]] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """
    Runs up to `max_rounds` dry-synth + Gemini Audio Judge sweeps per mood,
    keeping ONLY bounded adjustments that strictly increase composite naturalness.
    """
    ensure_persistent_repo_writable()
    mk = resolve_emotion_key(mood_key)
    eg = engine_group if engine_group in ENGINE_GROUPS else resolve_engine_group(sample_voice_id or "")
    voice_id = (sample_voice_id or "").strip() or REPRESENTATIVE_VOICE_BY_GROUP.get(eg, "hi-IN-MadhurNeural")
    passages = build_mood_benchmark_passages(mk)
    rounds_cap = max(1, min(3, int(max_rounds or 3)))

    base_prof = EMOTION_PROFILES.get(mk, EMOTION_PROFILES["neutral"])
    best_params = clamp_tone_locked_calibration({
        "rate_delta_pct": 0,
        "pitch_delta_pct": 0.0,
        "oola_sani_pause_ms": base_prof.get("misra_pause_ms", 520),
        "couplet_waqfa_ms": base_prof.get("sher_pause_ms", 1150),
        "pre_punchword_pause_ms": 230,
        "dsp_warmth_db": 0.0,
    })

    async def _synth(params: Dict[str, Any]) -> Tuple[bytes, str]:
        if synthesizer_fn is not None:
            res = synthesizer_fn(passages=passages, voice_id=voice_id, mood_key=mk, override_params=params)
            return await res if asyncio.iscoroutine(res) else res
        return await _default_mood_benchmark_synthesizer(
            passages=passages,
            voice_id=voice_id,
            mood_key=mk,
            override_params=params,
        )

    def _judge(audio_bytes: bytes, mime: str, params: Dict[str, Any], rnd: int) -> Tuple[Dict[str, Any], str]:
        if dry_run and judge_fn is None:
            if rnd == 1:
                return {
                    "scores": {"emotional_authenticity": 8, "pacing_flow": 7, "misra_arc": 7, "pause_naturalness": 7, "robotic_artifacts": 9},
                    "composite_score": 7.6,
                    "critique": "Dry-run baseline: slightly deeper couplet waqfa recommended.",
                    "proposed_adjustments": {
                        **params,
                        "rate_delta_pct": -2,
                        "pitch_delta_pct": -0.5,
                        "oola_sani_pause_ms": min(900, max(300, int(params["oola_sani_pause_ms"]) + 40)),
                        "couplet_waqfa_ms": min(1400, max(650, int(params["couplet_waqfa_ms"]) + 50)),
                        "pre_punchword_pause_ms": 240,
                        "dsp_warmth_db": 0.4,
                    },
                }, "dry-run"
            return {
                "scores": {"emotional_authenticity": 9, "pacing_flow": 9, "misra_arc": 9, "pause_naturalness": 9, "robotic_artifacts": 9},
                "composite_score": 9.0,
                "critique": "Dry-run calibrated pass improved naturalness.",
                "proposed_adjustments": params,
            }, "dry-run"
        return _gemini_grade_mood_audio(
            audio_bytes=audio_bytes,
            mime_type=mime,
            mood_key=mk,
            engine_group=eg,
            passages=passages,
            current_params=params,
            judge_fn=judge_fn,
        )

    # Round 1: grade baseline
    raw_bytes, raw_mime = await _synth(best_params)
    baseline_grade, model_used = await asyncio.to_thread(_judge, raw_bytes, raw_mime, best_params, 1)
    baseline_score = _compute_composite_score(baseline_grade)
    best_score = baseline_score
    candidate_params = clamp_tone_locked_calibration(baseline_grade.get("proposed_adjustments"))

    improved = False
    rounds_run = 1
    for rnd in range(2, rounds_cap + 1):
        rounds_run = rnd
        if candidate_params == best_params:
            break
        cand_bytes, cand_mime = await _synth(candidate_params)
        cand_grade, model_used = await asyncio.to_thread(_judge, cand_bytes, cand_mime, candidate_params, rnd)
        cand_score = _compute_composite_score(cand_grade)
        if cand_score > best_score:
            best_score = cand_score
            best_params = dict(candidate_params)
            improved = True
            candidate_params = clamp_tone_locked_calibration(cand_grade.get("proposed_adjustments"))
            if best_score >= 9.2:
                break
        else:
            break

    target_cal_path = cal_path or EMOTION_CALIBRATION_FILE
    saved_record = None
    if improved:
        with get_path_lock(target_cal_path):
            doc = load_emotion_calibrations(target_cal_path)
            cals = dict(doc.get("calibrations") or {})
            eg_cals = dict(cals.get(eg) or {})
            saved_record = {
                **best_params,
                "mood_key": mk,
                "engine_group": eg,
                "baseline_score": baseline_score,
                "calibrated_score": best_score,
                "model_used": model_used,
                "calibrated_at": round(time.time(), 3),
            }
            eg_cals[mk] = saved_record
            cals[eg] = eg_cals
            doc["calibrations"] = cals
            doc["updated_at"] = round(time.time(), 3)
            _atomic_write_json(target_cal_path, doc)
        invalidate_emotion_calibration_cache()

    return {
        "success": True,
        "mood_key": mk,
        "engine_group": eg,
        "sample_voice_id": voice_id,
        "model_used": model_used,
        "rounds_run": rounds_run,
        "baseline_score": baseline_score,
        "calibrated_score": best_score,
        "improved": improved,
        "params": best_params,
        "saved_record": saved_record,
    }


def calibrate_mood_with_gemini(
    mood_key: str,
    engine_group: str = "hi-IN",
    sample_voice_id: Optional[str] = None,
    max_rounds: int = 3,
    *,
    cal_path: Optional[Path] = None,
    synthesizer_fn: Optional[Callable[..., Any]] = None,
    judge_fn: Optional[Callable[..., Any]] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Synchronous CLI wrapper around `async_calibrate_mood_with_gemini`."""
    return asyncio.run(
        async_calibrate_mood_with_gemini(
            mood_key=mood_key,
            engine_group=engine_group,
            sample_voice_id=sample_voice_id,
            max_rounds=max_rounds,
            cal_path=cal_path,
            synthesizer_fn=synthesizer_fn,
            judge_fn=judge_fn,
            dry_run=dry_run,
        )
    )


def reset_mood_calibration(
    mood_key: Optional[str] = None,
    engine_group: Optional[str] = None,
    *,
    cal_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Resets 1 mood calibration (or entire engine group / all moods) cleanly back to hardcoded baseline."""
    ensure_persistent_repo_writable()
    target = cal_path or EMOTION_CALIBRATION_FILE
    removed = 0
    with get_path_lock(target):
        doc = load_emotion_calibrations(target)
        cals = dict(doc.get("calibrations") or {})
        if engine_group and mood_key:
            mk = resolve_emotion_key(mood_key)
            eg_map = dict(cals.get(engine_group) or {})
            if mk in eg_map:
                del eg_map[mk]
                removed = 1
            if eg_map:
                cals[engine_group] = eg_map
            elif engine_group in cals:
                del cals[engine_group]
        elif engine_group:
            if engine_group in cals:
                removed = len(cals[engine_group] or {})
                del cals[engine_group]
        elif mood_key:
            mk = resolve_emotion_key(mood_key)
            for eg_k in list(cals.keys()):
                if isinstance(cals[eg_k], dict) and mk in cals[eg_k]:
                    del cals[eg_k][mk]
                    removed += 1
                    if not cals[eg_k]:
                        del cals[eg_k]
        else:
            removed = sum(len(v or {}) for v in cals.values() if isinstance(v, dict))
            cals = {}

        doc["calibrations"] = cals
        doc["updated_at"] = round(time.time(), 3)
        _atomic_write_json(target, doc)
    invalidate_emotion_calibration_cache()
    return {"success": True, "removed": removed, "calibrations": cals}


# ---------------------------------------------------------------------------
# Live Per-Poem & Per-Story "Auto Emotional Flow" Director
# ---------------------------------------------------------------------------

def _pick_punch_words(text: str, *, max_words: int = 2) -> List[str]:
    """
    Selects up to 2 emotionally heavy non-initial whole words for subtle
    anticipatory breath cueing, never splitting hyphenated compounds.
    """
    tokens = re.findall(r"[\u0900-\u097F\u0600-\u06FFA-Za-z0-9]+(?:-[\u0900-\u097F\u0600-\u06FFA-Za-z0-9]+)*", str(text or ""))
    if len(tokens) < 3:
        return []
    picks: List[str] = []
    # Skip index 0 (never insert pre-word pause on the very first token of a segment)
    for tok in tokens[1:]:
        clean = unicodedata.normalize("NFC", tok.strip())
        if len(clean) < 3:
            continue
        if clean in _EMOTION_FOCUS_WORDS or clean.lower() in _EMOTION_FOCUS_WORDS:
            if clean not in picks:
                picks.append(clean)
        if len(picks) >= max_words:
            break
    if not picks and len(tokens) >= 5:
        mid_tok = unicodedata.normalize("NFC", tokens[max(1, len(tokens) // 2)].strip())
        if len(mid_tok) >= 4:
            picks.append(mid_tok)
    return picks[:max_words]


def _sanitize_performance_segment(
    seg: Dict[str, Any],
    *,
    index: int,
    phrase_text: str,
) -> Dict[str, Any]:
    micro = str(seg.get("micro_emotion") or "warm_narration").strip()[:36] or "warm_narration"
    try:
        r_off = int(round(float(seg.get("rate_offset_pct", 0))))
    except (TypeError, ValueError):
        r_off = 0
    r_off = max(-8, min(6, r_off))

    try:
        p_off = round(float(seg.get("pitch_offset_pct", 0.0)), 2)
    except (TypeError, ValueError):
        p_off = 0.0
    p_off = max(-2.0, min(2.0, p_off))

    try:
        pre_ms = int(round(float(seg.get("pre_pause_ms", 0))))
    except (TypeError, ValueError):
        pre_ms = 0
    pre_ms = max(0, min(950, pre_ms))

    try:
        post_ms = int(round(float(seg.get("post_pause_ms", 500))))
    except (TypeError, ValueError):
        post_ms = 500
    post_ms = max(180, min(1300, post_ms))

    # Only accept punch words that actually exist as intact non-initial words in phrase_text
    raw_pw = seg.get("punch_words") if isinstance(seg.get("punch_words"), list) else []
    valid_pw: List[str] = []
    tokens = re.findall(r"[\u0900-\u097F\u0600-\u06FFA-Za-z0-9]+(?:-[\u0900-\u097F\u0600-\u06FFA-Za-z0-9]+)*", phrase_text)
    non_initial = {unicodedata.normalize("NFC", t) for t in tokens[1:]}
    for w in raw_pw:
        cw = unicodedata.normalize("NFC", str(w or "").strip())
        if cw and "-" not in cw and cw in non_initial and cw not in valid_pw:
            valid_pw.append(cw)
        if len(valid_pw) >= 2:
            break

    return {
        "index": index,
        "micro_emotion": micro,
        "rate_offset_pct": r_off,
        "pitch_offset_pct": p_off,
        "pre_pause_ms": pre_ms,
        "post_pause_ms": post_ms,
        "punch_words": valid_pw,
    }


def _build_deterministic_flow_score(
    *,
    phrase_units: List[Dict[str, Any]],
    detected_format: str,
    selected_mood: str,
) -> Dict[str, Any]:
    """Tier 2 zero-key deterministic performance score shaped by couplet/dialogue/punctuation cues."""
    n = len(phrase_units)
    segments: List[Dict[str, Any]] = []
    mood_low = resolve_emotion_key(selected_mood)

    for idx, unit in enumerate(phrase_units):
        txt = str(unit.get("text") or "").strip()
        is_dlg = bool(unit.get("is_dialogue")) or txt.startswith(('"', "“", "'"))
        is_sani = bool(unit.get("is_misra_e_sani"))
        is_last_stanza_line = bool(unit.get("is_last_line_in_stanza"))
        has_q = ("?" in txt or "؟" in txt)
        has_susp = txt.endswith(("...", "…"))
        has_excl = txt.endswith("!")

        if detected_format == "word":
            seg = {
                "index": idx,
                "micro_emotion": "crisp_word",
                "rate_offset_pct": 0,
                "pitch_offset_pct": 0.0,
                "pre_pause_ms": 0,
                "post_pause_ms": 180,
                "punch_words": [],
            }
        elif detected_format == "story":
            if is_dlg:
                micro = "dialogue_soft" if mood_low in ("sad", "romantic", "calm", "whispering") else "dialogue_expressive"
                seg = {
                    "index": idx,
                    "micro_emotion": micro,
                    "rate_offset_pct": -2,
                    "pitch_offset_pct": 1.2,
                    "pre_pause_ms": 260,
                    "post_pause_ms": 480 if not has_susp else 720,
                    "punch_words": _pick_punch_words(txt, max_words=1),
                }
            elif has_susp:
                seg = {
                    "index": idx,
                    "micro_emotion": "suspense",
                    "rate_offset_pct": -4,
                    "pitch_offset_pct": 0.5,
                    "pre_pause_ms": 0,
                    "post_pause_ms": 680,
                    "punch_words": _pick_punch_words(txt, max_words=1),
                }
            elif has_q:
                seg = {
                    "index": idx,
                    "micro_emotion": "curious_ask",
                    "rate_offset_pct": -1,
                    "pitch_offset_pct": 1.5,
                    "pre_pause_ms": 0,
                    "post_pause_ms": 540,
                    "punch_words": _pick_punch_words(txt, max_words=1),
                }
            elif idx == n - 1:
                seg = {
                    "index": idx,
                    "micro_emotion": "climax_resolve",
                    "rate_offset_pct": -3,
                    "pitch_offset_pct": -1.2,
                    "pre_pause_ms": 0,
                    "post_pause_ms": 860,
                    "punch_words": _pick_punch_words(txt, max_words=2),
                }
            else:
                seg = {
                    "index": idx,
                    "micro_emotion": "warm_narration",
                    "rate_offset_pct": 0,
                    "pitch_offset_pct": 0.0,
                    "pre_pause_ms": 0,
                    "post_pause_ms": 820 if is_last_stanza_line else 430,
                    "punch_words": _pick_punch_words(txt, max_words=1),
                }
        elif detected_format == "poem":
            if has_q:
                micro = "intimate"
                r_off, p_off = -2, 1.5
            elif is_sani or is_last_stanza_line:
                micro = "climax_resolve" if idx == n - 1 else "longing"
                r_off, p_off = -3, -1.2
            else:
                micro = "admiring" if mood_low in ("romantic", "happy", "neutral") else "intimate"
                r_off, p_off = 1, 1.0
            if has_excl:
                r_off = min(4, r_off + 2)
                p_off = min(2.0, p_off + 0.5)
            seg = {
                "index": idx,
                "micro_emotion": micro,
                "rate_offset_pct": r_off,
                "pitch_offset_pct": p_off,
                "pre_pause_ms": 0,
                "post_pause_ms": 1120 if is_last_stanza_line else 520,
                "punch_words": _pick_punch_words(txt, max_words=2),
            }
        else:
            # sentence / paragraph prose
            seg = {
                "index": idx,
                "micro_emotion": "curious_ask" if has_q else ("warm_narration" if idx < n - 1 else "climax_resolve"),
                "rate_offset_pct": -2 if idx == n - 1 else 0,
                "pitch_offset_pct": 1.2 if has_q else (-1.0 if idx == n - 1 else 0.0),
                "pre_pause_ms": 0,
                "post_pause_ms": 760 if is_last_stanza_line else 420,
                "punch_words": _pick_punch_words(txt, max_words=1),
            }

        segments.append(_sanitize_performance_segment(seg, index=idx, phrase_text=txt))

    return {
        "detected_format": detected_format,
        "selected_mood": mood_low,
        "tier_used": "deterministic",
        "segments": segments,
    }


def direct_recitation_flow(
    text: str,
    selected_mood: str = "neutral",
    content_mode: str = "auto",
    voice_id: str = "",
    *,
    use_gemini: bool = True,
    gemini_timeout_sec: float = 3.5,
) -> Dict[str, Any]:
    """
    Analyzes the poem, shayari, paragraph, or story and returns a bounded
    Performance Score matching phrase units strictly within safe voice bounds.
    SHA-256 cached in RAM (`max 256` entries); falls back instantaneously to
    the deterministic contour analyzer if `GEMINI_API_KEY` is missing or slow.
    """
    raw = unicodedata.normalize("NFC", str(text or "").strip())
    mood_key = resolve_emotion_key(selected_mood)
    mode_req = str(content_mode or "auto").strip().lower()
    detected_format = resolve_content_mode(raw, mode_req)
    eg = resolve_engine_group(voice_id)

    units = parse_into_recitation_units(raw, is_auto_format=False, content_mode=detected_format)
    phrase_units = [u for u in units if u.get("type") == "phrase" and str(u.get("text") or "").strip()]

    cache_key = hashlib.sha256(f"{raw}|{mood_key}|{detected_format}|{eg}".encode("utf-8")).hexdigest()
    cached = _FLOW_LRU_CACHE.get(cache_key)
    if cached is not None:
        _FLOW_LRU_CACHE.move_to_end(cache_key)
        return {**cached, "cached": True}

    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    if use_gemini and api_key and phrase_units and detected_format != "word":
        try:
            numbered = "\n".join(f"{i}. {u['text']}" for i, u in enumerate(phrase_units))
            prompt = (
                "You are an acclaimed Hindi/Urdu poetry & storytelling director.\n"
                f"Selected Mood: {mood_key}. Format: {detected_format}. Engine Group: {eg}.\n"
                "Analyze these segments and return a compact Performance Score JSON strictly:\n"
                '{"detected_format":"poem|story|paragraph|sentence","segments":[{"index":0,"micro_emotion":"admiring|intimate|longing|cautionary|suspense|warm_narration|dialogue_soft|climax_resolve","rate_offset_pct":-8..6,"pitch_offset_pct":-2..2,"pre_pause_ms":0..950,"post_pause_ms":180..1300,"punch_words":["word"]}]}\n'
                "Keep punch_words <= 2 exact whole non-initial words from that segment.\n\n"
                f"SEGMENTS:\n{numbered}\n"
            )
            parsed, model_used = call_gemini_generate_json(
                parts=[{"text": prompt}],
                temperature=0.25,
                max_output_tokens=1024,
                timeout_sec=min(3.8, float(gemini_timeout_sec or 3.5)),
                max_retries_per_model=1,
            )
            raw_segs = parsed.get("segments") if isinstance(parsed, dict) else None
            if isinstance(raw_segs, list) and raw_segs:
                det_fallback = _build_deterministic_flow_score(
                    phrase_units=phrase_units,
                    detected_format=detected_format,
                    selected_mood=mood_key,
                )
                seg_by_idx = {
                    int(s["index"]): s
                    for s in raw_segs
                    if isinstance(s, dict) and str(s.get("index", "")).isdigit()
                }
                sanitized_segs: List[Dict[str, Any]] = []
                for idx, unit in enumerate(phrase_units):
                    txt = str(unit.get("text") or "").strip()
                    src_seg = seg_by_idx.get(idx) or det_fallback["segments"][idx]
                    sanitized_segs.append(_sanitize_performance_segment(src_seg, index=idx, phrase_text=txt))

                gem_fmt = str(parsed.get("detected_format") or detected_format).strip().lower()
                if gem_fmt not in ("word", "sentence", "paragraph", "poem", "story"):
                    gem_fmt = detected_format
                plan = {
                    "detected_format": gem_fmt,
                    "selected_mood": mood_key,
                    "engine_group": eg,
                    "tier_used": f"gemini:{model_used}",
                    "segments": sanitized_segs,
                    "cached": False,
                }
                _FLOW_LRU_CACHE[cache_key] = plan
                while len(_FLOW_LRU_CACHE) > _FLOW_CACHE_MAX:
                    _FLOW_LRU_CACHE.popitem(last=False)
                return plan
        except Exception:
            pass

    plan = _build_deterministic_flow_score(
        phrase_units=phrase_units,
        detected_format=detected_format,
        selected_mood=mood_key,
    )
    plan["engine_group"] = eg
    plan["cached"] = False
    _FLOW_LRU_CACHE[cache_key] = plan
    while len(_FLOW_LRU_CACHE) > _FLOW_CACHE_MAX:
        _FLOW_LRU_CACHE.popitem(last=False)
    return plan


def build_flow_plan_summary(flow_plan: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Builds a compact UI/API-friendly emotional flow summary for `/api/synthesize` responses."""
    if not isinstance(flow_plan, dict):
        return None
    segs = flow_plan.get("segments") or []
    return {
        "enabled": True,
        "detected_format": flow_plan.get("detected_format", "poem"),
        "selected_mood": flow_plan.get("selected_mood", "neutral"),
        "engine_group": flow_plan.get("engine_group", "hi-IN"),
        "tier_used": flow_plan.get("tier_used", "deterministic"),
        "segment_count": len(segs),
        "mood_arc": [str(s.get("micro_emotion") or "warm_narration") for s in segs],
        "cached": bool(flow_plan.get("cached")),
    }
