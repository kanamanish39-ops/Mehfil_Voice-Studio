import os
import io
import re
import html
import json
import time
import uuid
import hashlib
import asyncio
import subprocess
import unicodedata
from pathlib import Path
from typing import Optional, Tuple, Dict, Any, List
import requests
import edge_tts
from pydub import AudioSegment
from pydub.silence import detect_nonsilent
from pydub.effects import normalize

from backend.config import (
    setup_ffmpeg,
    FFMPEG_PATH,
    EXPORTS_DIR,
    OUTPUT_STATIC_DIR,
    STATIC_DIR,
    EMOTION_PRESETS
)

OUTPUT_STATIC_DIR.mkdir(parents=True, exist_ok=True)
from backend.emotion_engine import (
    apply_human_phrase_expression,
    apply_kavya_signature_mastering,
    calibrate_kavya_edge_tts_prosody,
    compute_emotion_prosody,
    compute_kavya_signature_prosody,
    create_emotional_pause_segment,
    get_emotion_acoustic_profile,
    get_emotion_pause_timings,
    get_emotion_profile,
    get_kavya_signature_pause_timings,
    resolve_emotion_key,
    shape_line_for_recitation_method,
)
from backend.audio_mixer import apply_warm_mehfil_acoustics
from backend.soundscapes import mix_voice_with_soundscape
from backend.processor import format_edge_prosody
from backend.voice_registry import resolve_voice_info
from backend.poetic_prosody import clamp_neural_safe_zone
from backend.rhythmic_learner import (
    get_voice_learned_profile,
    analyze_poetic_rhythm
)
from backend.talaffuz_tutor import (
    assert_native_recitation_script,
    assertNativeRecitationScript,
)

RECITER_STYLE_ACOUSTIC_MAP = {
    "late_night_mehfil": "classic_mehfil",
    "classic_mehfil": "classic_mehfil",
    "dard_tanhai": "dark_melancholy",
    "dark_melancholy": "dark_melancholy",
    "mushaira_stage": "mushaira_resonant",
    "mushaira_resonant": "mushaira_resonant",
    "sargoshi": "close_mic_intimate",
    "close_mic_intimate": "close_mic_intimate",
}


def get_azure_speech_credentials() -> Tuple[str, str]:
    """Reads optional Azure AI Speech credentials for commercial Clipchamp voices (e.g. hi-IN-ArjunNeural)."""
    key = (os.environ.get("AZURE_SPEECH_KEY") or os.environ.get("SPEECH_KEY") or "").strip()
    region = (os.environ.get("AZURE_SPEECH_REGION") or os.environ.get("SPEECH_REGION") or "").strip()
    return key, region


def is_azure_speech_available() -> bool:
    key, region = get_azure_speech_credentials()
    return bool(key and region)


def synthesize_phrase_azure_tts(
    text: str,
    voice: str = "hi-IN-ArjunNeural",
    rate_str: str = "+0%",
    pitch_str: str = "+0Hz",
    volume_str: str = "+0%",
    express_style: Optional[str] = None,
    ssml_override: Optional[str] = None,
) -> AudioSegment:
    """
    Synthesizes a phrase using official Azure AI Speech REST TTS (e.g. Clipchamp Arjun
    hi-IN-ArjunNeural / en-IN-ArjunNeural or Soprano hi-IN-SwaraNeural) when
    AZURE_SPEECH_KEY & AZURE_SPEECH_REGION are configured.
    """
    key, region = get_azure_speech_credentials()
    if not key or not region:
        raise ValueError("Azure Speech credentials (AZURE_SPEECH_KEY + AZURE_SPEECH_REGION) are not configured.")

    xml_lang = "en-IN" if str(voice).startswith("en-IN") else "hi-IN"
    escaped = html.escape(text or "")
    escaped = re.sub(r"(?:…|\.{3,})\s*", "<break time='380ms'/> ", escaped)
    escaped = re.sub(r"\s*[—–]\s*", " <break time='320ms'/> ", escaped)
    clean_style = re.sub(r"[^a-zA-Z0-9_-]", "", str(express_style or "").strip())
    use_style = bool(clean_style and str(voice) == "hi-IN-SwaraNeural")
    if ssml_override and ssml_override.strip().startswith("<speak"):
        ssml = ssml_override.strip()
    elif use_style:
        ssml = (
            f"<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' "
            f"xmlns:mstts='https://www.w3.org/2001/mstts' xml:lang='{xml_lang}'>"
            f"<voice name='{voice}'>"
            f"<mstts:express-as style='{clean_style}'>"
            f"<prosody rate='{rate_str}' pitch='{pitch_str}' volume='{volume_str}'>{escaped}</prosody>"
            f"</mstts:express-as>"
            f"</voice></speak>"
        )
    else:
        ssml = (
            f"<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='{xml_lang}'>"
            f"<voice name='{voice}'>"
            f"<prosody rate='{rate_str}' pitch='{pitch_str}' volume='{volume_str}'>{escaped}</prosody>"
            f"</voice></speak>"
        )
    endpoint = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
    headers = {
        "Ocp-Apim-Subscription-Key": key,
        "Content-Type": "application/ssml+xml",
        "X-Microsoft-OutputFormat": "audio-48khz-192kbitrate-mono-mp3",
        "User-Agent": "MehfilVoiceStudio/1.0",
    }
    resp = requests.post(endpoint, headers=headers, data=ssml.encode("utf-8"), timeout=25)
    if (use_style or ssml_override) and resp.status_code == 400:
        plain_ssml = (
            f"<speak version='1.0' xmlns='http://www.w3.org/2001/10/synthesis' xml:lang='{xml_lang}'>"
            f"<voice name='{voice}'>"
            f"<prosody rate='{rate_str}' pitch='{pitch_str}' volume='{volume_str}'>{escaped}</prosody>"
            f"</voice></speak>"
        )
        resp = requests.post(endpoint, headers=headers, data=plain_ssml.encode("utf-8"), timeout=25)
    if resp.status_code != 200 or not resp.content:
        raise RuntimeError(f"Azure Speech TTS failed ({resp.status_code}) for {voice}: {resp.text[:200]}")

    raw_segment = standardize_pcm_44100_mono(resp.content, input_format="mp3")
    return strip_dead_air_silence(raw_segment, keep_tail_ms=90, silence_thresh=-48)


def standardize_pcm_44100_mono(audio_input: Any, input_format: str = "mp3") -> AudioSegment:
    """
    Converts raw encoded audio bytes or AudioSegment directly into canonical
    44100 Hz 16-bit mono PCM WAV via FFmpeg before trimming or stitching.
    """
    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    if isinstance(audio_input, (bytes, bytearray)):
        in_bytes = bytes(audio_input)
        fmt = input_format
    else:
        buf = io.BytesIO()
        audio_input.export(buf, format="wav")
        in_bytes = buf.getvalue()
        fmt = "wav"

    try:
        cmd = [
            ffmpeg_bin, "-y",
            "-f", fmt, "-i", "pipe:0",
            "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le",
            "-f", "wav", "pipe:1"
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        out_bytes, err_bytes = proc.communicate(input=in_bytes)
        if proc.returncode == 0 and len(out_bytes) > 200:
            return AudioSegment.from_file(io.BytesIO(out_bytes), format="wav")
        print(f"[TTS-ERROR] standardize_pcm_44100_mono ffmpeg failed rc={proc.returncode}: {err_bytes.decode('utf-8', errors='ignore')[:200]}")
    except Exception as exc:
        print(f"[TTS-ERROR] standardize_pcm_44100_mono error: {exc}")

    seg = AudioSegment.from_file(io.BytesIO(in_bytes), format=fmt) if fmt != "wav" else AudioSegment.from_file(io.BytesIO(in_bytes), format="wav")
    return seg.set_frame_rate(44100).set_channels(1).set_sample_width(2)


def loudnorm_speech_to_lufs(segment: AudioSegment, target_lufs: float = -16.0) -> AudioSegment:
    """
    Masters assembled speech to canonical -16.0 LUFS (-1.5 dBTP) mono 44100 Hz
    via FFmpeg EBU R128 loudnorm BEFORE emotion EQ and relative gain staging.
    """
    if len(segment) < 150:
        return segment
    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    try:
        buf = io.BytesIO()
        segment.export(buf, format="wav")
        cmd = [
            ffmpeg_bin, "-y",
            "-f", "wav", "-i", "pipe:0",
            "-af", f"loudnorm=I={target_lufs:.1f}:TP=-1.5:LRA=11",
            "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le",
            "-f", "wav", "pipe:1"
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        out_bytes, err_bytes = proc.communicate(input=buf.getvalue())
        if proc.returncode == 0 and len(out_bytes) > 200:
            return AudioSegment.from_file(io.BytesIO(out_bytes), format="wav")
        print(f"[TTS-ERROR] loudnorm ffmpeg failed rc={proc.returncode}: {err_bytes.decode('utf-8', errors='ignore')[:200]}")
    except Exception as exc:
        print(f"[TTS-ERROR] loudnorm_speech_to_lufs error: {exc}")
    return normalize(segment, headroom=0.8)

def cleanup_stale_exports(exports_dir: Path = EXPORTS_DIR, max_age_seconds: int = 3600):
    """
    Auto-purges temporary rendered audio and video files older than max_age_seconds (default 60 minutes)
    to prevent disk bloat during long sessions.
    """
    try:
        now = time.time()
        for pat in ("*.mp3", "*.mp4"):
            for f in exports_dir.glob(pat):
                if f.is_file():
                    try:
                        if (now - f.stat().st_mtime) > max_age_seconds:
                            f.unlink(missing_ok=True)
                    except Exception:
                        pass
    except Exception as e:
        print(f"⚠️ Auto-purge note: {e}")

# Ensure ffmpeg
setup_ffmpeg()

def strip_dead_air_silence(segment: AudioSegment, keep_tail_ms: int = 90, silence_thresh: int = -48) -> AudioSegment:
    """
    Strips only true dead silence (below -48dB) while preserving a 90ms natural
    room tail at the end of every line so closing Hindi/Urdu consonants (ज़, फ़, स, हैं)
    and Kavya's delicate vocal decay never clip.
    """
    if len(segment) <= 100:
        return segment
    try:
        ranges = detect_nonsilent(segment, min_silence_len=60, silence_thresh=silence_thresh)
        if ranges:
            start_ms = max(0, ranges[0][0] - 25)
            end_ms = min(len(segment), ranges[-1][1] + keep_tail_ms)
            if end_ms > start_ms:
                trimmed = segment[start_ms:end_ms]
                fade_in_len = min(15, len(trimmed) // 4)
                fade_out_len = min(25, len(trimmed) // 4)
                if fade_in_len > 0 and fade_out_len > 0:
                    trimmed = trimmed.fade_in(fade_in_len).fade_out(fade_out_len)
                return trimmed
    except Exception:
        pass
    return segment

def _strip_edge_punct(tok: str) -> str:
    return re.sub(r'^[\s\u060c\u061b\u06d4.,!?;:"\'\-()]+|[\s\u060c\u061b\u06d4.,!?;:"\'\-()]+$', '', tok or '')


def _ind_word_re(*words: str) -> re.Pattern:
    return re.compile(r"(?<![\u0900-\u097fa-zA-Z])(" + "|".join(words) + r")(?![\u0900-\u097fa-zA-Z])", re.IGNORECASE)


# Unvowelled Urdu 'کھل*' stems default to /kʰɪl/ ("खिल") on some Azure Urdu voices
# (Salman, Asad, Uzma). Since Edge-TTS rejects SSML <phoneme>/<sub> tags and corrupts
# Arabic pesh (U+064F) into "kyali", we swap ONLY the crisp /kʰʊ/ onset from the same
# sentence spoken with unambiguous "کھلا" (khulaa) at exact WordBoundary timestamps.
URDU_KHUL_VOICES = {"ur-IN-SalmanNeural", "ur-PK-AsadNeural", "ur-PK-UzmaNeural", "ur-IN-GulNeural"}
URDU_KHUL_HOMOGRAPHS: Dict[str, Dict[str, Any]] = {
    "کھلی": {
        "donor": "کھلا",
        "donor_end_frac": 0.62,
        "target_keep_frac": 0.50,
        "khul_re": _ind_word_re("खुली", "khuli", "khulee"),
        "pair_re": _ind_word_re("खुली", "khuli", "khulee", "खिली", "khili", "khilee"),
    },
    "کھلے": {
        "donor": "کھلا",
        "donor_end_frac": 0.66,
        "target_keep_frac": 0.55,
        "khul_re": _ind_word_re("खुले", "khule"),
        "pair_re": _ind_word_re("खुले", "khule", "खिले", "khile"),
    },
    "کھلنا": {
        "donor": "کھلا",
        "donor_end_frac": 0.60,
        "target_keep_frac": 0.46,
        "khul_re": _ind_word_re("खुलना", "khulna", "khulnaa"),
        "pair_re": _ind_word_re("खुलना", "khulna", "khulnaa", "खिलना", "khilna", "khilnaa"),
    },
    "کھلنے": {
        "donor": "کھلا",
        "donor_end_frac": 0.60,
        "target_keep_frac": 0.46,
        "khul_re": _ind_word_re("खुलने", "khulne"),
        "pair_re": _ind_word_re("खुलने", "khulne", "खिलने", "khilne"),
    },
    "کھلتی": {
        "donor": "کھلا",
        "donor_end_frac": 0.62,
        "target_keep_frac": 0.52,
        "khul_re": _ind_word_re("खुलती", "khulti", "khultee"),
        "pair_re": _ind_word_re("खुलती", "khulti", "khultee", "खिलती", "khilti", "khiltee"),
    },
    "کھلتا": {
        "donor": "کھلا",
        "donor_end_frac": 0.62,
        "target_keep_frac": 0.52,
        "khul_re": _ind_word_re("खुलता", "khulta", "khultaa"),
        "pair_re": _ind_word_re("खुलता", "khulta", "khultaa", "खिलता", "khilta", "khiltaa"),
    },
    "کھلیں": {
        "donor": "کھلا",
        "donor_end_frac": 0.62,
        "target_keep_frac": 0.52,
        "khul_re": _ind_word_re("खुलें", "khulen", "khulein"),
        "pair_re": _ind_word_re("खुलें", "khulen", "khulein", "खिलें", "khilen", "khilein"),
    },
    "کھل": {
        "donor": "کھلا",
        "donor_end_frac": 0.70,
        "target_keep_frac": 0.58,
        "khul_re": _ind_word_re("खुल", "khul"),
        "pair_re": _ind_word_re("खुल", "khul", "खिल", "khil"),
    },
}


def _plan_urdu_khul_replacements(
    prepared_text: str,
    source_text: Optional[str],
    voice: str
) -> Tuple[str, List[Dict[str, Any]]]:
    """
    Identifies which occurrences of ambiguous Urdu 'کھل*' tokens in prepared_text
    came from intended /kʰʊl/ ("खुल/khul") words rather than /kʰɪl/ ("खिल/khil"),
    and returns (donor_text_with_khula, occurrence_plan).
    """
    if voice not in URDU_KHUL_VOICES or not prepared_text:
        return prepared_text, []

    src = source_text or ""
    has_non_urdu = bool(re.search(r"[\u0900-\u097fA-Za-z]", src))

    per_stem_mask: Dict[str, List[bool]] = {}
    if has_non_urdu:
        for urdu_tok, cfg in URDU_KHUL_HOMOGRAPHS.items():
            hits = [bool(cfg["khul_re"].fullmatch(m.group(0))) for m in cfg["pair_re"].finditer(src)]
            if any(hits):
                per_stem_mask[urdu_tok] = hits
    else:
        # Pure Urdu input: honor explicit pesh (U+064F) or unmistakable "کھلی کتاب" idiom
        if re.search(r"کھُل", src) or re.search(r"کھلی\s+کتاب", src):
            per_stem_mask["کھلی"] = [True] * len(re.findall(r"کھلی", prepared_text))

    if not per_stem_mask:
        return prepared_text, []

    stem_pattern = re.compile(
        r"(?<![\u0600-\u06FF])(" + "|".join(sorted(per_stem_mask.keys(), key=len, reverse=True)) + r")(?![\u0600-\u06FF])"
    )
    stem_counters: Dict[str, int] = {k: 0 for k in per_stem_mask}
    plan: List[Dict[str, Any]] = []

    def _replace_donor(match: re.Match) -> str:
        tok = match.group(1)
        idx = stem_counters.get(tok, 0)
        stem_counters[tok] = idx + 1
        mask = per_stem_mask.get(tok, [])
        should_fix = mask[idx] if idx < len(mask) else False
        if not should_fix:
            return tok
        cfg = URDU_KHUL_HOMOGRAPHS[tok]
        plan.append({"urdu_tok": tok, **cfg})
        return cfg["donor"]

    donor_text = stem_pattern.sub(_replace_donor, prepared_text)
    return donor_text, plan


async def _collect_edge_tts_stream(
    text: str,
    voice: str,
    rate_str: str,
    pitch_str: str,
    volume_str: str,
    want_wb: bool = False,
    max_retries: int = 4
) -> Tuple[bytearray, List[Dict[str, Any]]]:
    """Fetches MP3 audio bytes (and optional WordBoundary events) from Edge-TTS with resilient fallback."""
    last_err = None

    async def _run_comm(mode: str = "full", strip_aeraab: bool = False) -> Tuple[bytearray, List[Dict[str, Any]]]:
        send_text = text.replace("،", ",") if voice == "ur-PK-UzmaNeural" and "،" in text else text
        if strip_aeraab:
            send_text = re.sub(r"[\u064B-\u065F\u0670]", "", send_text)
        kwargs: Dict[str, Any] = {"text": send_text, "voice": voice}
        if mode == "full":
            kwargs.update({"rate": rate_str, "pitch": pitch_str, "volume": volume_str})
        elif mode == "rate_pitch":
            kwargs.update({"rate": rate_str, "pitch": pitch_str})
        if want_wb:
            kwargs["boundary"] = "WordBoundary"
        comm = edge_tts.Communicate(**kwargs)
        buf = bytearray()
        wbs: List[Dict[str, Any]] = []
        async for chunk in comm.stream():
            ctype = chunk.get("type")
            if ctype == "audio":
                buf.extend(chunk["data"])
            elif want_wb and ctype == "WordBoundary":
                wbs.append({
                    "text": _strip_edge_punct(chunk.get("text", "")),
                    "offset_ms": chunk.get("offset", 0) / 10000.0,
                    "duration_ms": chunk.get("duration", 0) / 10000.0,
                })
        return buf, wbs

    has_urdu_aeraab = voice.startswith("ur-") and bool(re.search(r"[\u064B-\u065F\u0670]", text or ""))
    for attempt in range(max_retries):
        for mode in ("full", "rate_pitch", "bare"):
            if mode == "bare" and attempt < 1:
                continue
            try:
                buf, wbs = await _run_comm(mode=mode, strip_aeraab=has_urdu_aeraab and attempt >= 1)
                if buf:
                    return buf, wbs
            except Exception as e:
                last_err = e
                print(f"[TTS-ERROR] edge-tts attempt={attempt+1} mode={mode} voice={voice}: {e}")
        await asyncio.sleep(0.5 * (attempt + 1))

    raise RuntimeError(f"Edge-TTS failed to synthesize line '{text[:30]}...' with voice '{voice}': {last_err}")


def _strip_urdu_hindi_diacritics_for_wb(token: str) -> str:
    s = re.sub(r"[\u064B-\u065F\u0670'\u2019\u02BC]", "", token or "")
    s = unicodedata.normalize("NFC", s)
    return re.sub(r"[^\w\u0900-\u097F\u0600-\u06FF]", "", s).strip().lower()


def _apply_emphasis_micro_breath_pcm(
    pcm: AudioSegment,
    wbs: List[Dict[str, Any]],
    emphasis_words: Optional[List[str]],
    breath_ms: int = 118,
) -> AudioSegment:
    """
    Inserts a delicate 115-120ms anticipation micro-breath cleanly at a low-energy word
    boundary right before the primary emphasis word (`emphasis_words[0]`) and adds a
    gentle +1.1dB organic focal lift, without ever slicing mid-vowel.
    """
    if not wbs or not emphasis_words or len(pcm) < 350:
        return pcm

    import numpy as np

    norm_targets = {_strip_urdu_hindi_diacritics_for_wb(w) for w in emphasis_words if _strip_urdu_hindi_diacritics_for_wb(w)}
    if not norm_targets:
        return pcm

    match_wb = None
    for wb in wbs:
        wtok = _strip_urdu_hindi_diacritics_for_wb(wb.get("text", ""))
        off = float(wb.get("offset_ms", 0.0) or 0.0)
        if wtok and wtok in norm_targets and off >= 95.0:
            match_wb = wb
            break

    if match_wb is None:
        return pcm

    sr = pcm.frame_rate
    raw = np.array(pcm.get_array_of_samples(), dtype=np.float64)
    total_ms = len(pcm)
    target_off_ms = int(round(float(match_wb["offset_ms"])))
    target_dur_ms = max(120, int(round(float(match_wb.get("duration_ms") or 220))))
    if target_off_ms >= total_ms - 80:
        return pcm

    # Search quietest 12ms energy valley inside [target_off_ms - 45, target_off_ms + 4]
    w_a = max(25, target_off_ms - 45)
    w_b = min(total_ms - 25, target_off_ms + 4)
    if w_b <= w_a + 12:
        return pcm

    win_n = max(64, int(sr * 0.012))
    best_split_ms = w_a
    best_rms = 1e18
    for ms_cand in range(w_a, w_b, 4):
        s_idx = int(ms_cand * sr / 1000.0)
        seg_slice = raw[max(0, s_idx - win_n // 2):min(len(raw), s_idx + win_n // 2)]
        if len(seg_slice) == 0:
            continue
        rms = float(np.sqrt(np.mean(seg_slice * seg_slice)))
        if rms < best_rms:
            best_rms = rms
            best_split_ms = ms_cand

    # Zero artificial silent gap mid-sentence: apply subtle focal presence lift smoothly
    # without chopping PCM or inserting unnatural millisecond pauses between connected words.
    pre = pcm[:best_split_ms]
    post = pcm[best_split_ms:]
    hl_end = min(len(post), target_dur_ms + 30)
    if hl_end > 40:
        post_head = post[:hl_end].apply_gain(0.9)
        post = post_head.append(post[hl_end:], crossfade=12) if len(post) > hl_end + 20 else post_head

    return pre.append(post, crossfade=10) if len(pre) > 25 and len(post) > 25 else (pre + post)


def _apply_kavya_word_boundary_cadence(
    pcm: AudioSegment,
    wbs: List[Dict[str, Any]],
    kavya_cadence: Optional[Dict[str, Any]],
) -> AudioSegment:
    """
    Applies Taht-ul-Lafz acoustic nuance seamlessly inside a single continuous neural phrase
    using WordBoundary timestamps (zero chopped splices or glottal restarts):
      1. Rule 3 (Emotional Restraint): Gently softens tender words (-1.3 dB) for intimate poise.
      2. Rule 2 (Qafiya + Radif Landing): Eases cadence (-5% to -8% via clean atempo) and
         lowers volume (-1.2 dB) entering the final rhyme/refrain on Misra-e-Sani.
    """
    if not kavya_cadence or len(pcm) < 350 or not wbs:
        return pcm

    out = pcm
    tender_targets = {
        _strip_urdu_hindi_diacritics_for_wb(w)
        for w in (kavya_cadence.get("tender_words") or [])
        if _strip_urdu_hindi_diacritics_for_wb(w)
    }
    if tender_targets:
        for wb in wbs:
            tok = _strip_urdu_hindi_diacritics_for_wb(wb.get("text", ""))
            if not tok or tok not in tender_targets:
                continue
            off = max(0, int(round(float(wb.get("offset_ms", 0.0) or 0.0))) - 8)
            dur = max(120, int(round(float(wb.get("duration_ms", 200.0) or 200.0))) + 16)
            end = min(len(out), off + dur)
            if end - off >= 110 and end <= len(out):
                pre = out[:off]
                mid = out[off:end].apply_gain(-1.3)
                post = out[end:]
                merged = pre.append(mid, crossfade=14) if len(pre) > 25 and len(mid) > 25 else (pre + mid)
                out = merged.append(post, crossfade=14) if len(post) > 25 and len(merged) > 25 else (merged + post)

    landing_txt = str(kavya_cadence.get("landing_clause") or "").strip()
    is_sani = bool(kavya_cadence.get("is_misra_e_sani"))
    tail_ratio = float(kavya_cadence.get("tail_rate_ratio") or 0.94)
    if is_sani and landing_txt and tail_ratio < 0.985 and len(wbs) >= 3:
        landing_tokens = [
            _strip_urdu_hindi_diacritics_for_wb(t)
            for t in landing_txt.split()
            if _strip_urdu_hindi_diacritics_for_wb(t)
        ]
        n_tail = min(len(landing_tokens), max(1, len(wbs) - 2))
        if n_tail >= 1 and len(wbs) > n_tail:
            split_wb = wbs[-n_tail]
            split_ms = max(0, int(round(float(split_wb.get("offset_ms", 0.0) or 0.0))) - 10)
            if 180 <= split_ms <= len(out) - 220:
                from backend.local_indic_tts import apply_clean_atempo
                head = out[:split_ms]
                tail = out[split_ms:]
                tail_slowed = apply_clean_atempo(tail, max(0.88, min(0.97, tail_ratio))).apply_gain(-1.2)
                if len(head) > 30 and len(tail_slowed) > 30:
                    out = head.append(tail_slowed, crossfade=18)
                else:
                    out = head + tail_slowed
    return out


async def synthesize_phrase_edge_tts(
    text: str,
    voice: str,
    target_speed: float = 0.85,
    target_pitch_semitones: float = 0.0,
    is_misra_e_sani: bool = False,
    ritardando_factor: float = 0.92,
    timbre_profile: str = "default",
    max_retries: int = 3,
    rate_str: Optional[str] = None,
    pitch_str: Optional[str] = None,
    volume_str: Optional[str] = None,
    source_text: Optional[str] = None,
    emphasis_words: Optional[List[str]] = None,
    enable_micro_breath: bool = False,
    kavya_cadence: Optional[Dict[str, Any]] = None,
) -> AudioSegment:
    """
    Safe-Zone Pure Neural Synthesis:
    1. Uses explicit prosody rate, pitch, and volume (within neural safe zone [-26%, +24%], [-12Hz, +12Hz], [-30%, +20%])
       to eliminate neural vocoder crackle, phoneme warble, and robotization.
    2. For Urdu voices with bare 'کھل*' vs 'کھل/خِل' homographs (Salman, Asad, Uzma), disambiguates
       intended /kʰʊl/ words via concurrent WordBoundary onset splicing from 'کھلا'.
    3. Optionally inserts gentle tender-word intimacy & qafiya+radif landing cadence for Kavya, or micro-breath lift.
    4. Strips dead air while preserving a 90ms room tail.
    """
    if rate_str is None or pitch_str is None:
        safe_rate_pct, safe_pitch_hz, _, _ = clamp_neural_safe_zone(target_speed, target_pitch_semitones)
        rate_str, pitch_str = format_edge_prosody(safe_rate_pct, safe_pitch_hz)

    safe_volume_str = volume_str or "+0%"

    # Hard Native Script Gate directly before any Edge-TTS synthesis (never allow Hinglish/Latin > 5%)
    _edge_target_lang = "urdu" if str(voice or "").startswith("ur-") else "hindi"
    text, _ = assert_native_recitation_script(
        text,
        target_script=_edge_target_lang,
        agent_id=voice,
        source_context=source_text or "",
    )

    want_emp_wb = bool(enable_micro_breath and emphasis_words)
    want_kavya_wb = bool(kavya_cadence and (kavya_cadence.get("tender_words") or kavya_cadence.get("landing_clause")))
    donor_text, khul_plan = _plan_urdu_khul_replacements(text, source_text, voice)
    if khul_plan and donor_text != text:
        (t_bytes, t_wbs), (d_bytes, d_wbs) = await asyncio.gather(
            _collect_edge_tts_stream(text, voice, rate_str, pitch_str, safe_volume_str, want_wb=True, max_retries=max_retries),
            _collect_edge_tts_stream(donor_text, voice, rate_str, pitch_str, safe_volume_str, want_wb=True, max_retries=max_retries),
        )
        target_pcm = standardize_pcm_44100_mono(t_bytes, input_format="mp3")
        donor_pcm = standardize_pcm_44100_mono(d_bytes, input_format="mp3")

        spliced = _splice_khul_onsets_pcm(target_pcm, donor_pcm, t_wbs, d_wbs, khul_plan)
        if spliced is not None:
            return strip_dead_air_silence(spliced, keep_tail_ms=90, silence_thresh=-48)
        if want_emp_wb:
            target_pcm = _apply_emphasis_micro_breath_pcm(target_pcm, t_wbs, emphasis_words or [])
        return strip_dead_air_silence(target_pcm, keep_tail_ms=90, silence_thresh=-48)

    audio_bytes, wbs = await _collect_edge_tts_stream(
        text, voice, rate_str, pitch_str, safe_volume_str, want_wb=(want_emp_wb or want_kavya_wb), max_retries=max_retries
    )
    raw_segment = standardize_pcm_44100_mono(audio_bytes, input_format="mp3")
    if want_kavya_wb and wbs:
        raw_segment = _apply_kavya_word_boundary_cadence(raw_segment, wbs, kavya_cadence)
    elif want_emp_wb and wbs:
        raw_segment = _apply_emphasis_micro_breath_pcm(raw_segment, wbs, emphasis_words or [])
    return strip_dead_air_silence(raw_segment, keep_tail_ms=90, silence_thresh=-48)


def _splice_khul_onsets_pcm(
    target_pcm: AudioSegment,
    donor_pcm: AudioSegment,
    t_wbs: List[Dict[str, Any]],
    d_wbs: List[Dict[str, Any]],
    khul_plan: List[Dict[str, Any]]
) -> Optional[AudioSegment]:
    """
    Splices /kʰʊ/ onsets from donor 'کھلا' WordBoundary windows into matching
    target 'کھل*' windows inside 44100 Hz mono PCM AudioSegments.
    """
    if not t_wbs or not d_wbs or not khul_plan:
        return None

    # Pair each planned target token in order with its WordBoundary entry and donor 'کھلا' entry
    matches: List[Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]] = []
    plan_idx = 0
    for idx, t_wb in enumerate(t_wbs):
        if plan_idx >= len(khul_plan):
            break
        cfg = khul_plan[plan_idx]
        if t_wb.get("text") != cfg["urdu_tok"]:
            continue
        # Find corresponding donor 'کھلا' near index idx
        d_match = None
        for offset in (0, -1, 1, -2, 2):
            j = idx + offset
            if 0 <= j < len(d_wbs) and d_wbs[j].get("text") == cfg["donor"]:
                d_match = d_wbs[j]
                break
        if d_match is None:
            return None
        matches.append((t_wb, d_match, cfg))
        plan_idx += 1

    if plan_idx != len(khul_plan) or not matches:
        return None

    out = target_pcm[:0]
    t_cursor = 0
    pending_tail_xfade = False

    def _append_xfade(base: AudioSegment, seg: AudioSegment, max_xf: int) -> AudioSegment:
        if len(base) == 0:
            return seg
        if len(seg) == 0:
            return base
        xf = min(max_xf, len(base) - 1, len(seg) - 1)
        return base.append(seg, crossfade=xf) if xf >= 4 else (base + seg)

    for t_wb, d_wb, cfg in matches:
        t_off = int(round(t_wb["offset_ms"]))
        t_dur = max(40, int(round(t_wb["duration_ms"])))
        d_off = int(round(d_wb["offset_ms"]))
        d_dur = max(40, int(round(d_wb["duration_ms"])))

        pre_cut = max(t_cursor, min(len(target_pcm), t_off))
        pre_seg = target_pcm[t_cursor:pre_cut]
        out = _append_xfade(out, pre_seg, 22 if pending_tail_xfade else 0) if pending_tail_xfade else (out + pre_seg)

        d_start = max(0, d_off - 8)
        d_end = min(len(donor_pcm), d_off + int(round(d_dur * cfg["donor_end_frac"])) + 11)
        donor_seg = donor_pcm[d_start:d_end]
        out = _append_xfade(out, donor_seg, 12)

        t_cursor = max(0, min(len(target_pcm), t_off + int(round(t_dur * cfg["target_keep_frac"])) - 11))
        pending_tail_xfade = True

    rest = target_pcm[t_cursor:]
    out = _append_xfade(out, rest, 22 if pending_tail_xfade else 0)
    return out

_LOCAL_ENJAMBMENT_LINK_WORDS = {
    "मैंने", "तुमने", "हमने", "उसने", "जिसने",
    "जब", "अगर", "गर", "कि", "और", "लेकिन", "मगर",
    "वरना", "क्योंकि", "चूंकि", "चूँकि", "जैसे", "जबकि",
    "हालाँकि", "हालांकि", "ताकि", "बिना", "बगैर", "बग़ैर",
    "करके", "हुए",
    "maine", "mainne", "tumne", "humne", "usne", "jisne",
    "jab", "agar", "lekin", "magar", "aur", "kyunki",
    "نے", "جب", "اگر", "مگر", "لیکن", "کہ", "اور", "کیونکہ",
}

_LOCAL_FINITE_END_WORDS = {
    "है", "हैं", "हूँ", "हूं", "था", "थी", "थे", "थीं",
    "हो", "होगा", "होगी", "होंगे",
    "गया", "गई", "गयी", "गए",
    "जाता", "जाती", "जाते", "आता", "आती", "आते",
    "पाता", "पाती", "पाते", "देता", "देती", "देते",
    "लेता", "लेती", "लेते", "सकता", "सकती", "सकते",
    "आया", "आई", "आए", "पाया", "पाई", "पाए", "कहा", "कही", "लगा", "लगी", "बना", "बनी",
    "रहा", "रही", "रहे", "करो", "सुनो", "देखो", "कहो", "चलो", "दो", "लो", "नहीं",
    "hai", "hain", "hoon", "tha", "thi", "the", "nahi", "naheen",
    "ہے", "ہیں", "ہوں", "تھا", "تھی", "تھے", "گیا", "گئی", "گئے",
    "جاتا", "جاتی", "جاتے", "آتا", "آتی", "آتے", "نہیں",
}


def _coalesce_local_enjambed_couplets(units: list[dict], source_script: Optional[str] = None) -> list[dict]:
    """
    Merges contiguous same-stanza couplet lines into a single comma-linked utterance
    for local Indic GGUF voices when line 1 ends mid-clause on a subordinator or
    non-finite phrase without terminal punctuation (so prosody rises cleanly into line 2).
    """
    src_lines = [re.sub(r"[\u200b\ufeff]", "", l).strip() for l in (source_script or "").splitlines() if l.strip()]
    orig_phrase_count = sum(1 for u in units if u.get("type") == "phrase" and u.get("text", "").strip())
    use_src = bool(src_lines) and (len(src_lines) == orig_phrase_count)

    coalesced: list[dict] = []
    i = 0
    phrase_cursor = 0
    n = len(units)
    while i < n:
        u_cur = units[i]
        cur_is_phrase = u_cur.get("type") == "phrase" and bool(u_cur.get("text", "").strip())
        if (
            cur_is_phrase
            and i + 2 < n
            and units[i + 1].get("type") == "pause"
            and units[i + 1].get("pause_type") != "stanza"
            and units[i + 2].get("type") == "phrase"
            and u_cur.get("stanza_index") == units[i + 2].get("stanza_index")
        ):
            raw_a = re.sub(r"[\u200b\ufeff]", "", u_cur.get("text", "")).strip()
            raw_b = re.sub(r"[\u200b\ufeff]", "", units[i + 2].get("text", "")).strip()
            src_a = src_lines[phrase_cursor] if use_src else raw_a
            # Ellipses ("..." / "…") added for odd misras are continuation marks, not full stops.
            is_ellipsis_a = src_a.endswith(("...", "…"))
            has_terminal_stop = (not is_ellipsis_a) and src_a.endswith(("।", ".", "!", "?", "۔", "؟", ";"))
            clean_a = re.sub(r"(?:\.{2,}|…|[,،;:\-–—।\.?!۔؟])+$", "", raw_a).strip()
            words_a = re.findall(r"[\w\u0900-\u097F\u0600-\u06FF]+", clean_a)
            last_tok = words_a[-1] if words_a else ""
            last_low = last_tok.lower()
            bare_no_punct = bool(src_a) and src_a[-1] not in ("।", ".", "!", "?", "۔", "؟", ";", ",", "،", "…")
            is_linked = (last_tok in _LOCAL_ENJAMBMENT_LINK_WORDS) or (last_low in _LOCAL_ENJAMBMENT_LINK_WORDS)
            is_bare_nonfinite = bare_no_punct and (last_tok not in _LOCAL_FINITE_END_WORDS) and (last_low not in _LOCAL_FINITE_END_WORDS)
            if (
                raw_a
                and raw_b
                and not has_terminal_stop
                and (is_linked or is_bare_nonfinite)
                and (len(clean_a) + 2 + len(raw_b)) <= 95
            ):
                merged = dict(units[i + 2])
                merged["text"] = f"{clean_a}, {raw_b}"
                merged["misra_num"] = u_cur.get("misra_num", merged.get("misra_num"))
                merged["is_odd_misra"] = False
                merged["is_misra_e_sani"] = bool(units[i + 2].get("is_misra_e_sani", True))
                coalesced.append(merged)
                i += 3
                phrase_cursor += 2
                continue
        coalesced.append(u_cur)
        if cur_is_phrase:
            phrase_cursor += 1
        i += 1
    return coalesced


_DRY_RHYTHM_SNAPSHOTS: Dict[str, Dict[str, Any]] = {}


def store_dry_rhythm_snapshot(filename: str, snapshot: Dict[str, Any]) -> None:
    if not filename:
        return
    if len(_DRY_RHYTHM_SNAPSHOTS) >= 40:
        oldest = next(iter(_DRY_RHYTHM_SNAPSHOTS), None)
        if oldest:
            _DRY_RHYTHM_SNAPSHOTS.pop(oldest, None)
    _DRY_RHYTHM_SNAPSHOTS[filename] = snapshot


def get_dry_rhythm_snapshot(filename: str) -> Optional[Dict[str, Any]]:
    return _DRY_RHYTHM_SNAPSHOTS.get(filename)


_SYNTH_AUDIO_CACHE: Dict[str, Tuple[Path, float, int, Dict[str, Any]]] = {}


def compute_tts_cache_key(
    script_text: str,
    voice_id: str,
    emotion_id: str,
    emotion_intensity: str = "balanced",
    speed: float = 1.0,
    pitch: int = 0,
    soundscape_id: Optional[str] = "none",
    soundscape_volume: float = 0.0,
    auto_duck: bool = True,
    script_mode: Optional[str] = None,
    is_sample: bool = False,
    retune_phonetics: bool = False,
    flow_director_enabled: bool = True,
    spelling_override_signature: str = "",
    reciter_style: Optional[str] = None,
    mehfil_emphasis: bool = False,
    performance_mode: Optional[str] = None,
    layer_pitch_speed_enabled: Optional[bool] = None,
    layer_ambient_enabled: Optional[bool] = None,
) -> str:
    """
    Deterministic cache key encompassing script text, voice, resolved emotion ID,
    intensity, speed, pitch, soundscape, recitation style, mehfil emphasis toggle,
    flow director toggle, and spelling overrides so controls never reuse stale audio.
    """
    resolved_em = resolve_emotion_key(emotion_id)
    _kavya_rvc_tag = "kavya_drycal_v12_fir"
    if "kavya" in str(voice_id or "").lower() and "kavya-mehfil" not in str(voice_id or "").lower():
        try:
            from backend.rvc_converter import is_kavya_rvc_available
            if is_kavya_rvc_available():
                _kavya_rvc_tag = "kavya_rvc_v2_lehja1"
        except Exception:
            pass
    payload = {
        "script": str(script_text or "").strip(),
        "voice_id": str(voice_id or "").strip(),
        "emotion_id": resolved_em,
        "intensity": str(emotion_intensity or "balanced").strip().lower(),
        "rate": round(float(speed), 3),
        "pitch": int(round(pitch)),
        "soundscape_id": str(soundscape_id or "none").strip().lower(),
        "soundscape_volume": round(float(soundscape_volume or 0.0), 1),
        "auto_duck": bool(auto_duck),
        "script_mode": str(script_mode or "").strip().lower(),
        "is_sample": bool(is_sample),
        "retune": bool(retune_phonetics),
        "flow_director": bool(flow_director_enabled),
        "spelling_sig": str(spelling_override_signature or ""),
        "reciter_style": str(reciter_style or "").strip().lower(),
        "mehfil_emphasis": bool(mehfil_emphasis),
        "performance_mode": str(performance_mode or "poetry").strip().lower(),
        "layer_pitch_speed": layer_pitch_speed_enabled,
        "layer_ambient": layer_ambient_enabled,
        "kavya_ver_tag": "kavya_soprano_v4" if "kavya-mehfil" in str(voice_id or "").lower() else (_kavya_rvc_tag if "kavya" in str(voice_id or "").lower() else ("kavya_clone_v2" if "clone" in str(voice_id or "").lower() else "human_v4_fluid")),
    }
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    return digest[:20]


def invalidate_tts_audio_cache(reason: str = "manual") -> int:
    """Clears server-side synthesized recitation cache entries."""
    count = len(_SYNTH_AUDIO_CACHE)
    _SYNTH_AUDIO_CACHE.clear()
    if count > 0:
        print(f"[TTS-CACHE] Invalidated {count} cached render(s) (reason={reason})")
    return count


async def synthesize_single_pass(
    units: list[dict],
    engine: str,
    actual_voice: str,
    locale: str,
    effective_speed: float,
    effective_pitch: int,
    preset: dict,
    profile: dict,
    voice_info: dict,
    emotion_key: str = "neutral",
    emotion_intensity: str = "balanced",
    source_script: Optional[str] = None,
    eq_voice_info: Optional[dict] = None,
    script_mode: Optional[str] = None,
    requested_voice_key: Optional[str] = None,
    retune_phonetics: bool = False,
    flow_director_enabled: bool = True,
    reciter_style: Optional[str] = None,
) -> Tuple[AudioSegment, List[AudioSegment], List[AudioSegment], List[Dict[str, str]], float]:
    """
    Renders one full recitation pass using the hard-wired voice profile & compiler,
    emitting a mandatory [RENDER-PROOF] log on every request.
    Returns (assembled_speech, odd_segments, even_segments, all_applied_phonetics, phonetic_ms).
    """
    assembled_audio = AudioSegment.silent(duration=60, frame_rate=44100).set_channels(1)
    odd_segments: List[AudioSegment] = []
    even_segments: List[AudioSegment] = []
    has_spoken_audio = False
    all_applied_phonetics: List[Dict[str, str]] = []
    phonetic_total_ms = 0.0
    last_pause_mult = compute_emotion_prosody(emotion_key, emotion_intensity).pause_mult

    from backend.poetry_voice_trainer import is_kavya_persona, prepare_text_for_voice
    from backend.kavya_profile import (
        KAVYA_PROFILE,
        _is_forbidden_kavya_actor,
        apply_kavya_talaffuz,
        equalize_kavya_segments_cadence,
        is_kavya_mehfil_voice,
        resolve_kavya_single_actor,
    )
    from backend.voice_profiles import get_voice_acoustic_profile

    synth_profile_info = voice_info
    is_kavya_mehfil = bool(
        is_kavya_mehfil_voice(synth_profile_info)
        or is_kavya_mehfil_voice(voice_info)
        or is_kavya_mehfil_voice(requested_voice_key)
    )
    is_kavya_voice = (not is_kavya_mehfil) and bool(
        is_kavya_persona(synth_profile_info)
        or is_kavya_persona(voice_info)
        or is_kavya_persona(requested_voice_key)
    )
    kavya_mehfil_timeline: List[Tuple[str, Any, Optional[str], bool]] = []
    if is_kavya_mehfil:
        assembled_audio = AudioSegment.silent(duration=80, frame_rate=44100).set_channels(1)
        if _is_forbidden_kavya_actor(actual_voice):
            actual_voice = resolve_kavya_single_actor(KAVYA_PROFILE.actor_priority)
    elif is_kavya_voice:
        assembled_audio = AudioSegment.silent(duration=200, frame_rate=44100).set_channels(1)
    if synth_profile_info.get("engine") in ("local_veena", "local_svara"):
        from backend.local_indic_tts import is_local_indic_tts_available

        if not is_local_indic_tts_available():
            from backend.voice_registry import resolve_local_indic_cloud_fallback

            synth_profile_info = resolve_local_indic_cloud_fallback(synth_profile_info, script_text=source_script or "")
            actual_voice = str(synth_profile_info.get("synthesis_voice_id") or actual_voice)
            locale = str(synth_profile_info.get("locale") or locale)

    resolved_synth_emotion = resolve_emotion_key(emotion_key)
    if (is_kavya_voice or resolved_synth_emotion == "neutral") and synth_profile_info.get("engine") in ("local_veena", "local_svara") and not (
        bool(synth_profile_info.get("use_xtts")) and actual_voice == "XTTS-v2-Clone"
    ):
        units = _coalesce_local_enjambed_couplets(units, source_script=source_script)
    acoustic_voice_info = eq_voice_info or voice_info
    voice_prof_sig = get_voice_acoustic_profile(acoustic_voice_info.get("id") or actual_voice)
    voice_waqfa_scale = float(voice_prof_sig.get("waqfa_scale", 1.0) or 1.0)
    use_retune_phonetics = bool(retune_phonetics or (profile or {}).get("retuned_phonetics", False))
    prof_waqfa_scale = max(0.85, min(1.30, float((profile or {}).get("waqfa_scale", 1.0) or 1.0)))
    prof_speed_bias = max(-0.05, min(0.05, float((profile or {}).get("speed_bias", 0.0) or 0.0)))
    src_lines = [l.strip() for l in (source_script or "").splitlines() if l.strip()]
    phrase_units_total = sum(1 for u in units if u.get("type") == "phrase" and u.get("text", "").strip())
    use_paired_src = bool(src_lines) and (len(src_lines) == phrase_units_total)
    phrase_idx = 0
    render_proof_logged = False
    last_affect: Optional[Dict[str, Any]] = None
    last_stanza_progress: Optional[float] = None
    last_phrase_hint: str = ""
    last_is_misra_e_sani: bool = False
    speech_timeline: List[Tuple[Any, ...]] = []
    edge_request_limit = asyncio.Semaphore(3)

    async def _synthesize_edge_limited(**kwargs: Any) -> AudioSegment:
        async with edge_request_limit:
            return await synthesize_phrase_edge_tts(**kwargs)

    def _split_kavya_midline_breaths(phrase_text: str) -> List[str]:
        """Splits Kavya lines only on explicit mid-line ellipses (... / …) or dashes (— / –) for 350ms breath breaks."""
        parts = [p.strip() for p in re.split(r"\s*(?:\.{3,}|…|[—–])\s*", phrase_text or "") if p.strip()]
        if len(parts) <= 1:
            return [phrase_text]
        out: List[str] = []
        for s_idx, part in enumerate(parts):
            if s_idx < len(parts) - 1 and not re.search(r"[,।?!…\.]$", part):
                out.append(f"{part},")
            else:
                out.append(part)
        return out

    async def _synthesize_kavya_or_standard_clause(
        clause_text: str,
        *,
        is_misra_e_sani: bool,
        hint_line: str,
        raw_bridge_line: str,
        line_speed: float,
        line_pitch: int,
        rate_str: str,
        pitch_str: str,
        vol_str: str,
        prosody_res: Any,
        log_voice_id: str,
        micro_breath_words: List[str],
        allow_micro_breath: bool,
        kavya_cadence: Optional[Dict[str, Any]] = None,
    ) -> Tuple[AudioSegment, bool]:
        nonlocal actual_voice, render_proof_logged
        use_xtts_runtime = bool(synth_profile_info.get("use_xtts")) and actual_voice == "XTTS-v2-Clone"
        _gate_target = "urdu" if (str(locale).startswith("ur-") or str(actual_voice).startswith("ur-")) else "hindi"
        clause_text, _ = assert_native_recitation_script(
            clause_text,
            target_script=_gate_target,
            agent_id=str(log_voice_id or actual_voice),
            source_context=raw_bridge_line or clause_text,
        )
        if use_xtts_runtime:
            raise RuntimeError("XTTS path handled by main phrase branch")
        if synth_profile_info.get("engine") in ("local_veena", "local_svara"):
            from backend.local_indic_tts import (
                apply_clean_atempo,
                is_local_indic_tts_available,
                synthesize_with_local_indic_llm,
            )
            if not is_local_indic_tts_available():
                raise RuntimeError("Local Indic runtime unavailable in clause branch")
            local_eng = str(synth_profile_info.get("engine"))
            family = "veena" if local_eng == "local_veena" else "svara"
            clause_text, _ = assert_native_recitation_script(
                clause_text,
                target_script="hindi",
                agent_id=str(log_voice_id or actual_voice),
                source_context=raw_bridge_line or clause_text,
            )
            if not render_proof_logged:
                print(
                    f"[RENDER-PROOF] voice_id={log_voice_id} -> "
                    f"actual_engine={local_eng} | actual_actor={actual_voice} | "
                    f"chars={len(clause_text)} | speed={effective_speed:.2f}x | emotion={emotion_key}"
                )
                render_proof_logged = True
            seg = await asyncio.to_thread(
                synthesize_with_local_indic_llm,
                family=family,
                speaker=actual_voice,
                text=clause_text,
                emotion_key=emotion_key,
            )
            # Keep local Veena at native 1.00x tempo when Speed slider is at Kavya's default (0.91x)
            # so zero atempo stretching distorts her dry-vocal timbre; still honor explicit slider changes.
            local_tempo = round(float(line_speed) / 0.91, 3) if is_kavya_voice else line_speed
            seg = apply_clean_atempo(seg, local_tempo)
            return strip_dead_air_silence(seg, keep_tail_ms=90, silence_thresh=-48), True

        if actual_voice.startswith("en-IN"):
            actual_voice = "ur-IN-GulNeural" if any(t in log_voice_id.lower() for t in ("meera", "neerja", "ananya", "female", "gul")) else "ur-IN-SalmanNeural"
        _edge_target = "urdu" if actual_voice.startswith("ur-") else "hindi"
        clause_text, _ = assert_native_recitation_script(
            clause_text,
            target_script=_edge_target,
            agent_id=actual_voice,
            source_context=raw_bridge_line or clause_text,
        )
        edge_rate_str, edge_pitch_str = (
            calibrate_kavya_edge_tts_prosody(rate_str, pitch_str)
            if is_kavya_voice
            else (rate_str, pitch_str)
        )
        if not render_proof_logged:
            print(
                f"[RENDER-PROOF] voice_id={log_voice_id} -> "
                f"actual_engine=edge-tts | actual_actor={actual_voice} | "
                f"chars={len(clause_text)} | rate={edge_rate_str} | pitch={edge_pitch_str} | vol={vol_str}"
            )
            render_proof_logged = True
        seg = await synthesize_phrase_edge_tts(
            text=clause_text,
            voice=actual_voice,
            rate_str=edge_rate_str,
            pitch_str=edge_pitch_str,
            volume_str=vol_str,
            is_misra_e_sani=is_misra_e_sani,
            source_text=hint_line or clause_text,
            emphasis_words=micro_breath_words,
            enable_micro_breath=allow_micro_breath,
            kavya_cadence=kavya_cadence,
        )
        return seg, False

    for unit in units:
        utype = unit.get("type")

        if utype == "phrase":
            text = unit.get("text", "").strip()
            if not text:
                continue

            hint_line = src_lines[phrase_idx] if use_paired_src else (source_script or "")
            phrase_idx += 1
            is_misra_e_sani = unit.get("is_misra_e_sani", False)
            last_is_misra_e_sani = bool(is_misra_e_sani)
            has_following_line = (phrase_idx < phrase_units_total)

            t_ph0 = time.perf_counter()
            if is_kavya_mehfil:
                from backend.phonetic_memory import apply_pronunciation_memory
                tts_candidate = str(unit.get("tts_text") or text)
                raw_clean = apply_kavya_talaffuz(re.sub(r"\s+", " ", tts_candidate).strip())
                prepared_text, mem_applied = apply_pronunciation_memory(
                    raw_clean,
                    increment_usage=False,
                    target_script="hindi",
                    vocalize_urdu=False,
                )
                applied_fixes = list(mem_applied or [])
            elif is_kavya_voice:
                # Taht-ul-Lafz Normalizer: deterministic NFC nuqta restoration, izafat smoothing,
                # preserved poetic punctuation, and zero voice/UI text mutation
                from backend.kavya_talaffuz import normalize_kavya_talaffuz
                tal_res = normalize_kavya_talaffuz(
                    text,
                    apply_memory=True,
                    increment_memory_usage=False,
                    is_misra_e_sani=is_misra_e_sani,
                    retune_phonetics=use_retune_phonetics,
                )
                k_text = re.sub(r"\s+", " ", (tal_res["normalized_text"] or "").strip())
                if k_text and not unit.get("is_caesura_fragment"):
                    if (not is_misra_e_sani) and has_following_line:
                        if not re.search(r"[?؟!…]$|\.{2,}$", k_text):
                            k_core = re.sub(r"[,،।\.۔]+$", "", k_text).strip()
                            k_text = f"{k_core},"
                    else:
                        if not re.search(r"[?؟!…]$|\.{2,}$", k_text):
                            k_core = re.sub(r"[,،।\.۔]+$", "", k_text).strip()
                            k_text = f"{k_core}।"
                prepared_text, _ = assert_native_recitation_script(
                    k_text,
                    target_script="hindi",
                    agent_id=str(synth_profile_info.get("id") or "veena-kavya"),
                    source_context=hint_line or text,
                )
                applied_fixes = tal_res.get("corrections") or []
            else:
                prepared_text, prep_meta = prepare_text_for_voice(
                    text,
                    synth_profile_info,
                    apply_memory=True,
                    increment_memory_usage=False,
                    is_misra_e_sani=is_misra_e_sani,
                    retune_phonetics=use_retune_phonetics,
                )
                applied_fixes = prep_meta.get("phonetic_fixes") or []
                if synth_profile_info.get("engine") not in ("local_veena", "local_svara") and not (
                    bool(synth_profile_info.get("use_xtts")) and actual_voice == "XTTS-v2-Clone"
                ):
                    prepared_text = shape_line_for_recitation_method(
                        prepared_text,
                        emotion_key=emotion_key,
                        is_misra_e_sani=is_misra_e_sani,
                        intensity_key=emotion_intensity
                    )
            phonetic_total_ms += (time.perf_counter() - t_ph0) * 1000.0
            if applied_fixes:
                all_applied_phonetics.extend(applied_fixes)

            v_rate = int(voice_prof_sig.get("rate_offset", acoustic_voice_info.get("rate_offset", acoustic_voice_info.get("base_rate", 0))) or 0)
            v_pitch = int(voice_prof_sig.get("pitch_offset", acoustic_voice_info.get("pitch_offset", acoustic_voice_info.get("base_pitch", 0))) or 0)
            line_speed = max(0.80, min(1.25, effective_speed + prof_speed_bias))
            raw_bias_delta = (
                (float((profile or {}).get("m2_pitch_bias", -2.0)) + 2.0)
                if is_misra_e_sani
                else (float((profile or {}).get("m1_pitch_bias", 1.5)) - 1.5)
            )
            extra_line_pitch = max(-3, min(3, int(round(raw_bias_delta * 2.0))))
            if is_kavya_persona(synth_profile_info) and resolved_synth_emotion == "neutral":
                line_pitch = max(-7, min(6, effective_pitch + extra_line_pitch))
            else:
                line_pitch = max(-10, min(10, effective_pitch + extra_line_pitch))
            flow_rate_off = int(unit.get("flow_rate_offset_pct", 0) or 0) if flow_director_enabled else 0
            flow_pitch_off = int(unit.get("flow_pitch_offset_hz", 0) or 0) if flow_director_enabled else 0
            if is_kavya_persona(synth_profile_info) and resolved_synth_emotion == "neutral" and not str(unit.get("flow_role") or "").startswith("story_"):
                flow_rate_off, flow_pitch_off = 0, 0

            raw_bridge_line = (
                hint_line
                if use_paired_src
                else (src_lines[min(phrase_idx - 1, len(src_lines) - 1)] if src_lines else text)
            )
            if is_kavya_mehfil:
                k_vol_val = int(unit["volume"]) if unit.get("volume") is not None else KAVYA_PROFILE.base_volume
                k_rate_val = int(unit["rate"]) if unit.get("rate") is not None else KAVYA_PROFILE.base_rate
                k_pitch_val = int(unit["pitch"]) if unit.get("pitch") is not None else KAVYA_PROFILE.base_pitch
                prosody_res = compute_emotion_prosody(
                    emotion_key=emotion_key,
                    intensity_key=emotion_intensity,
                    is_misra_e_sani=is_misra_e_sani,
                    base_rate=k_rate_val,
                    base_pitch=k_pitch_val,
                    manual_speed=1.0,
                    manual_pitch=0,
                    base_vol=k_vol_val,
                )
                rate_str_override_kavya_mehfil = None
            elif is_kavya_voice:
                rate_str_override_kavya_mehfil = None
                prosody_res = compute_kavya_signature_prosody(
                    emotion_key=emotion_key,
                    intensity_key=emotion_intensity,
                    is_misra_e_sani=is_misra_e_sani,
                    base_rate=v_rate,
                    base_pitch=v_pitch,
                    manual_speed=line_speed,
                    manual_pitch=line_pitch,
                    base_vol=0,
                    slider_centered_on_soprano=True,
                )
            else:
                rate_str_override_kavya_mehfil = None
                prosody_res = compute_emotion_prosody(
                    emotion_key=emotion_key,
                    intensity_key=emotion_intensity,
                    is_misra_e_sani=is_misra_e_sani,
                    base_rate=v_rate + flow_rate_off,
                    base_pitch=v_pitch + flow_pitch_off,
                    manual_speed=line_speed,
                    manual_pitch=line_pitch,
                    base_vol=0,
                    text_hint=raw_bridge_line or text,
                    clause_index=int(unit.get("clause_index", 0) or 0),
                    clause_count=int(unit.get("clause_count", 1) or 1),
                    stanza_index=int(unit.get("stanza_index", 0) or 0),
                    total_stanzas=int(unit.get("total_stanzas", 1) or 1),
                )
            micro_breath_words = list(unit.get("micro_breaths_before") or [])
            allow_micro_breath = bool(
                flow_director_enabled
                and micro_breath_words
                and not is_kavya_voice
                and not is_kavya_mehfil
            )
            rate_str = rate_str_override_kavya_mehfil[0] if rate_str_override_kavya_mehfil else (str(unit["rate_str"]) if (is_kavya_voice and unit.get("rate_str")) else prosody_res.rate_str)
            pitch_str = rate_str_override_kavya_mehfil[1] if rate_str_override_kavya_mehfil else (str(unit["pitch_str"]) if (is_kavya_voice and unit.get("pitch_str")) else prosody_res.pitch_str)
            vol_str = (
                rate_str_override_kavya_mehfil[2]
                if (rate_str_override_kavya_mehfil and len(rate_str_override_kavya_mehfil) > 2)
                else (str(unit["vol_str"]) if (is_kavya_voice and unit.get("vol_str")) else getattr(prosody_res, "vol_str", "+0%"))
            )
            kavya_cadence_ctx = (
                {
                    "is_misra_e_sani": bool(is_misra_e_sani),
                    "tender_words": list(unit.get("tender_words") or []),
                    "landing_clause": str(unit.get("landing_clause") or ""),
                    "tail_rate_ratio": float(unit.get("tail_rate_ratio") or 0.94),
                    "is_repeat_misra": bool(unit.get("is_repeat_misra")),
                }
                if is_kavya_voice
                else None
            )
            last_pause_mult = prosody_res.pause_mult
            last_affect = getattr(prosody_res, "affect", None) or None
            if last_affect is not None:
                last_stanza_progress = last_affect.get("stanza_progress")
            last_phrase_hint = raw_bridge_line or text

            use_xtts_runtime = bool(synth_profile_info.get("use_xtts")) and actual_voice == "XTTS-v2-Clone"
            log_voice_id = requested_voice_key or acoustic_voice_info.get("id") or actual_voice

            # Mandatory Pre-TTS Hard Gate: block any >5% Latin/Hinglish payload before ANY TTS engine runs
            _gate_target = "urdu" if (str(locale).startswith("ur-") or str(actual_voice).startswith("ur-")) else "hindi"
            prepared_text, _native_gate = assert_native_recitation_script(
                prepared_text,
                target_script=_gate_target,
                agent_id=str(log_voice_id or actual_voice),
                source_context=raw_bridge_line or text,
            )

            if use_xtts_runtime:
                from backend.crikk_voices import find_local_clone_reference
                from backend.voice_cloner import (
                    _prepare_xtts_terminal_text,
                    get_conditioned_voice_path,
                    get_clone_worker_status,
                    synthesize_via_remote_clone_worker,
                    synthesize_with_xtts_clone,
                )
                slug = synth_profile_info.get("slug") or synth_profile_info.get("id") or "custom"
                worker_stat = get_clone_worker_status(slug=slug)
                if worker_stat["backend"] == "remote_worker" and worker_stat["online"]:
                    print(f'[RENDER-PROOF] voice_id={log_voice_id} -> actual_engine=RemoteCloneWorker | text_sent={prepared_text[:60]}')
                    phrase_audio = await asyncio.to_thread(
                        synthesize_via_remote_clone_worker,
                        text=prepared_text,
                        slug=slug,
                        speed=prosody_res.xtts_speed,
                        pitch=prosody_res.final_pitch,
                        language="hi",
                    )
                else:
                    ref_clip = get_conditioned_voice_path(slug) or find_local_clone_reference(slug)
                    decode_cfg = synth_profile_info.get("xtts_decode_config") or {}
                    xtts_text = _prepare_xtts_terminal_text(prepared_text)
                    print(f'[HINGLISH-BRIDGE] voice={log_voice_id} | raw="{raw_bridge_line}" -> spoken="{xtts_text}"')
                    if not render_proof_logged:
                        print(
                            f"[RENDER-PROOF] voice_id={log_voice_id} -> "
                            f"actual_engine=XTTS-v2 | actual_actor={ref_clip.name if ref_clip else slug} | "
                            f"text_sent={xtts_text[:60]} | rate=speed:{prosody_res.xtts_speed} | pitch={pitch_str} | vol={vol_str}"
                        )
                        render_proof_logged = True
                    xtts_temp_eff = float(decode_cfg.get("temperature", prosody_res.xtts_temp)) if resolved_synth_emotion == "neutral" else prosody_res.xtts_temp
                    xtts_speed_eff = round(float(decode_cfg.get("speed", 1.0)) * float(prosody_res.xtts_speed), 3) if resolved_synth_emotion == "neutral" else round(float(decode_cfg.get("speed", 1.0)) * float(prosody_res.xtts_speed) / max(0.85, float(line_speed)), 3)
                    xtts_atempo_eff = round(float(decode_cfg.get("atempo", 1.0)) * float(line_speed), 3)
                    phrase_audio = synthesize_with_xtts_clone(
                        text=xtts_text,
                        latent_slug=slug,
                        wav_path=ref_clip,
                        temperature=xtts_temp_eff,
                        top_k=int(decode_cfg.get("top_k", 45)),
                        top_p=float(decode_cfg.get("top_p", 0.82)),
                        repetition_penalty=float(decode_cfg.get("repetition_penalty", 8.0)),
                        length_penalty=float(decode_cfg.get("length_penalty", 1.0)),
                        speed=xtts_speed_eff,
                        language=str(decode_cfg.get("language", "hi")),
                        atempo=xtts_atempo_eff,
                    )
                phrase_audio = standardize_pcm_44100_mono(phrase_audio, input_format="wav")
                phrase_audio = strip_dead_air_silence(phrase_audio, keep_tail_ms=90, silence_thresh=-48)
            elif synth_profile_info.get("engine") in ("local_veena", "local_svara"):
                from backend.local_indic_tts import (
                    apply_clean_atempo,
                    is_local_indic_tts_available,
                    synthesize_with_local_indic_llm,
                )

                if not is_local_indic_tts_available():
                    from backend.voice_registry import resolve_local_indic_cloud_fallback

                    fb_meta = resolve_local_indic_cloud_fallback(synth_profile_info, script_text=raw_bridge_line or text)
                    fb_voice = str(fb_meta["synthesis_voice_id"])
                    fb_target = "urdu" if fb_voice.startswith("ur-") else "hindi"
                    if is_kavya_voice and fb_target == "hindi":
                        fb_text = prepared_text
                    else:
                        fb_text, _ = prepare_text_for_voice(
                            raw_bridge_line or text,
                            fb_meta,
                            apply_memory=True,
                            increment_memory_usage=False,
                            is_misra_e_sani=is_misra_e_sani,
                            retune_phonetics=use_retune_phonetics,
                        )
                        fb_text = fb_text[0] if isinstance(fb_text, tuple) else fb_text
                        if not is_kavya_voice:
                            fb_text = shape_line_for_recitation_method(
                                fb_text,
                                emotion_key=emotion_key,
                                is_misra_e_sani=is_misra_e_sani,
                                intensity_key=emotion_intensity,
                            )
                    fb_text, _ = assert_native_recitation_script(
                        fb_text,
                        target_script=fb_target,
                        agent_id=fb_voice,
                        source_context=raw_bridge_line or text,
                    )
                    fb_subclauses = (
                        _split_kavya_midline_breaths(fb_text)
                        if (is_kavya_voice and not unit.get("is_caesura_fragment"))
                        else [fb_text]
                    )
                    if len(fb_subclauses) > 1:
                        if os.environ.get("MEHFIL_DEBUG_AUDIO_TEXT") == "1":
                            print(f'[HINGLISH-BRIDGE] voice={log_voice_id} | raw="{raw_bridge_line}" -> spoken="{" [350ms] ".join(fb_subclauses)}"')
                        stitched_fb = AudioSegment.empty()
                        for sub_i, sub_txt in enumerate(fb_subclauses):
                            sub_txt, _ = assert_native_recitation_script(
                                sub_txt,
                                target_script=fb_target,
                                agent_id=fb_voice,
                                source_context=raw_bridge_line or sub_txt,
                            )
                            fb_rate_str, fb_pitch_str = (
                                calibrate_kavya_edge_tts_prosody(rate_str, pitch_str)
                                if is_kavya_voice
                                else (rate_str, pitch_str)
                            )
                            if not render_proof_logged:
                                print(
                                    f"[RENDER-PROOF] voice_id={log_voice_id} -> "
                                    f"actual_engine=edge-tts | actual_actor={fb_voice} | "
                                    f"chars={len(sub_txt)} | rate={fb_rate_str} | pitch={fb_pitch_str} | vol={vol_str}"
                                )
                                render_proof_logged = True
                            sub_seg = await synthesize_phrase_edge_tts(
                                text=sub_txt,
                                voice=fb_voice,
                                rate_str=fb_rate_str,
                                pitch_str=fb_pitch_str,
                                volume_str=vol_str,
                                source_text=raw_bridge_line or sub_txt,
                                kavya_cadence=(kavya_cadence_ctx if (is_kavya_voice and sub_i == len(fb_subclauses) - 1) else None),
                            )
                            sub_seg = sub_seg.set_frame_rate(44100).set_channels(1)
                            stitched_fb = sub_seg if sub_i == 0 else (stitched_fb + sub_seg)
                            if sub_i < len(fb_subclauses) - 1:
                                stitched_fb = stitched_fb + AudioSegment.silent(duration=350, frame_rate=44100).set_channels(1)
                        phrase_audio = stitched_fb
                    else:
                        fb_rate_str, fb_pitch_str = (
                            calibrate_kavya_edge_tts_prosody(rate_str, pitch_str)
                            if is_kavya_voice
                            else (rate_str, pitch_str)
                        )
                        if os.environ.get("MEHFIL_DEBUG_AUDIO_TEXT") == "1":
                            print(f'[HINGLISH-BRIDGE] voice={log_voice_id} | raw="{raw_bridge_line}" -> spoken="{fb_text}"')
                        if not render_proof_logged:
                            print(
                                f"[RENDER-PROOF] voice_id={log_voice_id} -> "
                                f"actual_engine=edge-tts | actual_actor={fb_voice} | "
                                f"chars={len(fb_text)} | rate={fb_rate_str} | pitch={fb_pitch_str} | vol={vol_str}"
                            )
                            render_proof_logged = True
                        phrase_audio = await synthesize_phrase_edge_tts(
                            text=fb_text,
                            voice=fb_voice,
                            rate_str=fb_rate_str,
                            pitch_str=fb_pitch_str,
                            volume_str=vol_str,
                            source_text=raw_bridge_line,
                            kavya_cadence=kavya_cadence_ctx,
                        )
                    phrase_audio = strip_dead_air_silence(phrase_audio, keep_tail_ms=90, silence_thresh=-48)
                else:
                    kavya_subclauses = (
                        _split_kavya_midline_breaths(prepared_text)
                        if (is_kavya_voice and not unit.get("is_caesura_fragment"))
                        else [prepared_text]
                    )
                    if len(kavya_subclauses) > 1:
                        if os.environ.get("MEHFIL_DEBUG_AUDIO_TEXT") == "1":
                            print(f'[HINGLISH-BRIDGE] voice={log_voice_id} | raw="{raw_bridge_line}" -> spoken="{" [350ms] ".join(kavya_subclauses)}"')
                        stitched_sub = AudioSegment.empty()
                        for sub_i, sub_txt in enumerate(kavya_subclauses):
                            sub_seg, _ = await _synthesize_kavya_or_standard_clause(
                                sub_txt,
                                is_misra_e_sani=is_misra_e_sani,
                                hint_line=hint_line,
                                raw_bridge_line=raw_bridge_line,
                                line_speed=line_speed,
                                line_pitch=line_pitch,
                                rate_str=rate_str,
                                pitch_str=pitch_str,
                                vol_str=vol_str,
                                prosody_res=prosody_res,
                                log_voice_id=log_voice_id,
                                micro_breath_words=micro_breath_words,
                                allow_micro_breath=allow_micro_breath,
                                kavya_cadence=(kavya_cadence_ctx if (is_kavya_voice and sub_i == len(kavya_subclauses) - 1) else None),
                            )
                            sub_seg = sub_seg.set_frame_rate(44100).set_channels(1)
                            stitched_sub = sub_seg if sub_i == 0 else (stitched_sub + sub_seg)
                            if sub_i < len(kavya_subclauses) - 1:
                                stitched_sub = stitched_sub + AudioSegment.silent(duration=350, frame_rate=44100).set_channels(1)
                        phrase_audio = stitched_sub
                    else:
                        local_eng = str(synth_profile_info.get("engine"))
                        family = "veena" if local_eng == "local_veena" else "svara"
                        prepared_text, _ = assert_native_recitation_script(
                            prepared_text,
                            target_script="hindi",
                            agent_id=str(log_voice_id or actual_voice),
                            source_context=raw_bridge_line or text,
                        )
                        if os.environ.get("MEHFIL_DEBUG_AUDIO_TEXT") == "1":
                            print(f'[HINGLISH-BRIDGE] voice={log_voice_id} | raw="{raw_bridge_line}" -> spoken="{prepared_text}"')
                        if not render_proof_logged:
                            print(
                                f"[RENDER-PROOF] voice_id={log_voice_id} -> "
                                f"actual_engine={local_eng} | actual_actor={actual_voice} | "
                                f"chars={len(prepared_text)} | speed={effective_speed:.2f}x | emotion={emotion_key}"
                            )
                            render_proof_logged = True
                        phrase_audio = await asyncio.to_thread(
                            synthesize_with_local_indic_llm,
                            family=family,
                            speaker=actual_voice,
                            text=prepared_text,
                            emotion_key=emotion_key,
                        )
                        local_tempo = round(float(line_speed) / 0.91, 3) if is_kavya_voice else line_speed
                        phrase_audio = apply_clean_atempo(phrase_audio, local_tempo)
                        phrase_audio = strip_dead_air_silence(phrase_audio, keep_tail_ms=90, silence_thresh=-48)
            elif synth_profile_info.get("engine") == "azure_speech":
                if os.environ.get("MEHFIL_DEBUG_AUDIO_TEXT") == "1":
                    print(f'[HINGLISH-BRIDGE] voice={log_voice_id} | raw="{raw_bridge_line}" -> spoken="{prepared_text}"')
                if not render_proof_logged:
                    print(
                        f"[RENDER-PROOF] voice_id={log_voice_id} -> "
                        f"actual_engine=azure-tts | actual_actor={actual_voice} | "
                        f"chars={len(prepared_text)} | rate={rate_str} | pitch={pitch_str} | vol={vol_str}"
                    )
                    render_proof_logged = True
                _az_ssml = None
                if is_kavya_voice and unit.get("ssml_pitch_str"):
                    from backend.kavya_recitation_director import build_kavya_line_ssml
                    _az_ssml = build_kavya_line_ssml(
                        {**unit, "text": prepared_text, "rate_str": rate_str, "vol_str": vol_str},
                        voice_name=actual_voice,
                        express_style="empathetic",
                    )
                phrase_audio = synthesize_phrase_azure_tts(
                    text=prepared_text,
                    voice=actual_voice,
                    rate_str=rate_str,
                    pitch_str=pitch_str,
                    volume_str=vol_str,
                    express_style=("empathetic" if (is_kavya_voice and actual_voice == "hi-IN-SwaraNeural") else None),
                    ssml_override=_az_ssml,
                )
            else:
                if actual_voice in ("XTTS-v2-Clone", "jay-poetic-ai"):
                    raise RuntimeError(f"Unresolved symbolic actor '{actual_voice}' — refusing silent substitution")
                if actual_voice.startswith("en-IN"):
                    # Retire English-accented voices from poetry synthesis cleanly
                    actual_voice = "ur-IN-GulNeural" if any(t in log_voice_id.lower() for t in ("meera", "neerja", "ananya", "female", "gul")) else "ur-IN-SalmanNeural"
                _edge_target = "urdu" if actual_voice.startswith("ur-") else "hindi"
                prepared_text, _ = assert_native_recitation_script(
                    prepared_text,
                    target_script=_edge_target,
                    agent_id=actual_voice,
                    source_context=raw_bridge_line or text,
                )
                if os.environ.get("MEHFIL_DEBUG_AUDIO_TEXT") == "1":
                    print(f'[HINGLISH-BRIDGE] voice={log_voice_id} | raw="{raw_bridge_line}" -> spoken="{prepared_text}"')
                edge_rate_str, edge_pitch_str = (
                    calibrate_kavya_edge_tts_prosody(rate_str, pitch_str)
                    if is_kavya_voice
                    else (rate_str, pitch_str)
                )
                if not render_proof_logged:
                    print(
                        f"[RENDER-PROOF] voice_id={log_voice_id} -> "
                        f"actual_engine=edge-tts | actual_actor={actual_voice} | "
                        f"chars={len(prepared_text)} | rate={edge_rate_str} | pitch={edge_pitch_str} | vol={vol_str}"
                    )
                    render_proof_logged = True
                kavya_subclauses = (
                    _split_kavya_midline_breaths(prepared_text)
                    if (is_kavya_voice and not unit.get("is_caesura_fragment") and synth_profile_info.get("engine") not in ("local_veena", "local_svara") and synth_profile_info.get("engine") != "azure_speech")
                    else [prepared_text]
                )
                if len(kavya_subclauses) > 1:
                    stitched_sub = AudioSegment.empty()
                    for sub_i, sub_txt in enumerate(kavya_subclauses):
                        sub_seg, _ = await _synthesize_kavya_or_standard_clause(
                            sub_txt,
                            is_misra_e_sani=is_misra_e_sani,
                            hint_line=hint_line,
                            raw_bridge_line=raw_bridge_line,
                            line_speed=line_speed,
                            line_pitch=line_pitch,
                            rate_str=rate_str,
                            pitch_str=pitch_str,
                            vol_str=vol_str,
                            prosody_res=prosody_res,
                            log_voice_id=log_voice_id,
                            micro_breath_words=micro_breath_words,
                            allow_micro_breath=allow_micro_breath,
                            kavya_cadence=(kavya_cadence_ctx if (is_kavya_voice and sub_i == len(kavya_subclauses) - 1) else None),
                        )
                        sub_seg = sub_seg.set_frame_rate(44100).set_channels(1)
                        stitched_sub = sub_seg if sub_i == 0 else (stitched_sub + sub_seg)
                        if sub_i < len(kavya_subclauses) - 1:
                            stitched_sub = stitched_sub + AudioSegment.silent(duration=350, frame_rate=44100).set_channels(1)
                    phrase_audio = stitched_sub
                else:
                    edge_kwargs = {
                        "text": prepared_text,
                        "voice": actual_voice,
                        "rate_str": edge_rate_str,
                        "pitch_str": edge_pitch_str,
                        "volume_str": vol_str,
                        "is_misra_e_sani": is_misra_e_sani,
                        "source_text": hint_line or text,
                        "emphasis_words": micro_breath_words,
                        "enable_micro_breath": allow_micro_breath,
                        "kavya_cadence": kavya_cadence_ctx,
                    }
                    if not is_kavya_mehfil and not is_kavya_voice:
                        # Ordinary Edge voices are independent per line; run a small bounded
                        # batch concurrently and reassemble below in the original unit order.
                        phrase_audio = asyncio.create_task(_synthesize_edge_limited(**edge_kwargs))
                    else:
                        phrase_audio = await synthesize_phrase_edge_tts(**edge_kwargs)

            pending_edge_audio = isinstance(phrase_audio, asyncio.Future)
            if not pending_edge_audio:
                phrase_audio = standardize_pcm_44100_mono(phrase_audio)
            if is_kavya_voice and unit.get("is_repeat_misra"):
                repeat_gain = float(unit.get("repeat_gain_db", -2.0) or -2.0)
                phrase_audio = phrase_audio.apply_gain(repeat_gain)
            if is_kavya_mehfil:
                phrase_audio = strip_dead_air_silence(
                    phrase_audio,
                    keep_tail_ms=KAVYA_PROFILE.room_tail_preserve_ms,
                    silence_thresh=-48,
                )
            if resolved_synth_emotion != "neutral" and not pending_edge_audio and not is_kavya_voice and not is_kavya_mehfil:
                phrase_audio = apply_human_phrase_expression(
                    phrase_audio,
                    emotion_key=resolved_synth_emotion,
                    intensity_key=emotion_intensity,
                    is_misra_e_sani=is_misra_e_sani,
                    affect=last_affect,
                    seed_text=last_phrase_hint or text,
                )

            if is_kavya_mehfil:
                kavya_mehfil_timeline.append(("phrase", phrase_audio, prepared_text, bool(is_misra_e_sani)))
            else:
                if pending_edge_audio:
                    speech_timeline.append(("pending_phrase", phrase_audio, prepared_text, bool(is_misra_e_sani), last_affect, last_phrase_hint))
                else:
                    speech_timeline.append(("phrase", phrase_audio, bool(is_misra_e_sani)))
                has_spoken_audio = True

        elif utype == "pause":
            pause_type = unit.get("pause_type", "misra")
            explicit_dur = unit.get("duration_ms")
            preserve_flow = bool(unit.get("preserve_flow_duration") and explicit_dur is not None)
            prev_hint_s = str(unit.get("phrase_hint") or last_phrase_hint or "").strip()
            has_linger_punct = prev_hint_s.endswith(("...", "…", "—", "–"))
            if is_kavya_mehfil:
                dur = int(
                    explicit_dur
                    if explicit_dur is not None
                    else (
                        KAVYA_PROFILE.inter_couplet_pause_ms
                        if (last_is_misra_e_sani or pause_type == "sher")
                        else KAVYA_PROFILE.inter_line_pause_ms
                    )
                )
                if resolved_synth_emotion != "neutral":
                    _emo_caesura, _emo_misra, _emo_sher = get_emotion_pause_timings(
                        resolved_synth_emotion,
                        emotion_intensity,
                        stanza_progress=last_stanza_progress,
                        affect=last_affect,
                    )
                    dur = _emo_sher if (last_is_misra_e_sani or pause_type == "sher") else _emo_misra
                    pause_audio = create_emotional_pause_segment(
                        duration_ms=dur,
                        emotion_key=resolved_synth_emotion,
                        intensity_key=emotion_intensity,
                        pause_type=(
                            "sher"
                            if (last_is_misra_e_sani or pause_type == "sher")
                            else pause_type
                        ),
                        phrase_hint=prev_hint_s,
                    )
                else:
                    pause_audio = AudioSegment.silent(
                        duration=dur,
                        frame_rate=44100,
                    ).set_channels(1)
                kavya_mehfil_timeline.append(("pause", pause_audio, None, False))
                continue
            elif is_kavya_voice:
                k_c_ms, k_m_ms, k_s_ms = get_kavya_signature_pause_timings(
                    resolved_synth_emotion,
                    emotion_intensity,
                    style_key=reciter_style,
                )
                if explicit_dur is not None and bool(unit.get("preserve_flow_duration")):
                    dur = max(120, min(3000, int(explicit_dur)))
                elif pause_type == "repeat_breath":
                    dur = 450
                elif pause_type == "turning_word":
                    dur = int(explicit_dur or 220)
                elif pause_type == "qataa_anticipation":
                    dur = int(explicit_dur or 650)
                elif pause_type == "stanza":
                    dur = int(explicit_dur or 2000)
                elif pause_type in ("caesura", "enjambment"):
                    dur = k_c_ms
                elif last_is_misra_e_sani or pause_type == "sher":
                    dur = k_s_ms
                else:
                    dur = k_m_ms
                # Keep Kavya's poetic pauses studio-silent (zero synthetic breath/hiss artifacts)
                pause_seg = AudioSegment.silent(duration=dur, frame_rate=44100).set_channels(1)
            elif preserve_flow:
                dur = max(100, min(2900, int(explicit_dur)))
                # Subtract natural 45ms phrase edge tail/lead so enjambment/caesura don't stack extra silence
                if pause_type in ("caesura", "enjambment"):
                    dur = max(90, dur - 45)
                if pause_type not in ("caesura", "enjambment"):
                    dur = max(140, min(2900, int(round(dur * voice_waqfa_scale * prof_waqfa_scale))))
                if resolved_synth_emotion != "neutral" and pause_type not in ("caesura", "enjambment") and dur >= 400:
                    pause_seg = create_emotional_pause_segment(
                        duration_ms=dur,
                        emotion_key=resolved_synth_emotion,
                        intensity_key=emotion_intensity,
                        pause_type=pause_type,
                        phrase_hint=prev_hint_s,
                    )
                else:
                    pause_seg = AudioSegment.silent(duration=dur, frame_rate=44100).set_channels(1)
            elif resolved_synth_emotion != "neutral":
                emo_c_ms, emo_m_ms, emo_s_ms = get_emotion_pause_timings(
                    resolved_synth_emotion,
                    emotion_intensity,
                    stanza_progress=last_stanza_progress,
                    affect=last_affect,
                )
                if pause_type == "caesura":
                    dur = max(90, int(emo_c_ms) - 45)
                elif pause_type == "misra":
                    dur = emo_m_ms
                else:
                    dur = emo_s_ms
                if pause_type != "caesura":
                    dur = max(150, min(2900, int(round(dur * voice_waqfa_scale * prof_waqfa_scale))))
                pause_seg = create_emotional_pause_segment(
                    duration_ms=dur,
                    emotion_key=resolved_synth_emotion,
                    intensity_key=emotion_intensity,
                    pause_type=pause_type,
                    phrase_hint=prev_hint_s,
                )
            else:
                if pause_type == "caesura":
                    dur = max(90, int(explicit_dur or voice_prof_sig.get("caesura_pause_override") or 300) - 45)
                elif pause_type == "misra":
                    dur = int(explicit_dur or voice_prof_sig.get("misra_pause_override") or preset.get("misra_pause_ms", 750))
                    dur = max(180, min(2900, int(dur * last_pause_mult * voice_waqfa_scale * prof_waqfa_scale)))
                else:
                    dur = int(explicit_dur or voice_prof_sig.get("sher_pause_override") or preset.get("sher_pause_ms", 1400))
                    dur = max(180, min(2900, int(dur * last_pause_mult * voice_waqfa_scale * prof_waqfa_scale)))
                pause_seg = AudioSegment.silent(duration=dur, frame_rate=44100).set_channels(1)
            speech_timeline.append(("pause", pause_seg))

    if not is_kavya_mehfil and speech_timeline:
        pending_tasks = [event[1] for event in speech_timeline if event[0] == "pending_phrase"]
        batch_started_at = time.perf_counter()
        try:
            pending_results = await asyncio.gather(*pending_tasks) if pending_tasks else []
        except Exception:
            for task in pending_tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*pending_tasks, return_exceptions=True)
            raise
        if pending_tasks:
            print(
                f"[TTS-BATCH] engine=edge-tts | lines={len(pending_tasks)} | "
                f"max_concurrency=3 | elapsed_ms={int((time.perf_counter() - batch_started_at) * 1000)}"
            )
        pending_audio_by_task = dict(zip(pending_tasks, pending_results))
        assembled_audio = AudioSegment.silent(duration=60, frame_rate=44100).set_channels(1)
        assembled_has_audio = False
        for event in speech_timeline:
            if event[0] == "pause":
                assembled_audio = assembled_audio + event[1]
                continue
            if event[0] == "pending_phrase":
                _kind, task, phrase_text, is_sani, affect, phrase_hint = event
                phrase_audio = standardize_pcm_44100_mono(pending_audio_by_task[task])
                if resolved_synth_emotion != "neutral":
                    phrase_audio = apply_human_phrase_expression(
                        phrase_audio,
                        emotion_key=resolved_synth_emotion,
                        intensity_key=emotion_intensity,
                        is_misra_e_sani=is_sani,
                        affect=affect,
                        seed_text=phrase_hint or phrase_text,
                    )
            else:
                _kind, phrase_audio, is_sani = event
            if is_sani:
                even_segments.append(phrase_audio)
            else:
                odd_segments.append(phrase_audio)
            if assembled_has_audio and len(assembled_audio) > 80:
                assembled_audio = assembled_audio.append(phrase_audio, crossfade=15)
            else:
                assembled_audio = assembled_audio + phrase_audio
            assembled_has_audio = True

    if is_kavya_mehfil and kavya_mehfil_timeline:
        phrase_pairs = [
            (item[1], str(item[2] or ""))
            for item in kavya_mehfil_timeline
            if item[0] == "phrase"
        ]
        kavya_cadence_mult = max(0.80, min(1.30, float(effective_speed or 0.95) / 0.95))
        eq_segments = equalize_kavya_segments_cadence(
            phrase_pairs,
            speed_multiplier=kavya_cadence_mult,
        )
        eq_iter = iter(eq_segments)
        last_was_pause = True
        for kind, payload, _ptxt, is_sani_flag in kavya_mehfil_timeline:
            if kind == "phrase":
                seg_eq = next(eq_iter, payload)
                if is_sani_flag:
                    even_segments.append(seg_eq)
                else:
                    odd_segments.append(seg_eq)
                if has_spoken_audio and not last_was_pause and len(assembled_audio) > 80 and len(seg_eq) > 40:
                    assembled_audio = assembled_audio.append(seg_eq, crossfade=12)
                else:
                    assembled_audio = assembled_audio + seg_eq
                has_spoken_audio = True
                last_was_pause = False
            else:
                if isinstance(payload, AudioSegment):
                    assembled_audio = assembled_audio + payload
                else:
                    assembled_audio = assembled_audio + AudioSegment.silent(
                        duration=int(payload),
                        frame_rate=44100,
                    ).set_channels(1)
                last_was_pause = True

    # Final vocal decay and room settling tail
    if len(assembled_audio) > 100:
        assembled_audio = assembled_audio.fade_out(30)
    assembled_audio = assembled_audio + AudioSegment.silent(duration=400, frame_rate=44100).set_channels(1)
    try:
        from backend.hinglish_engine import flush_hinglish_engine_cache
        flush_hinglish_engine_cache()
    except Exception:
        pass
    return assembled_audio, odd_segments, even_segments, all_applied_phonetics, round(phonetic_total_ms, 2)

_DRY_LAYER_STEM_CACHE: Dict[str, Dict[str, Any]] = {}
_DRY_FILENAME_RE = re.compile(r"^dry_[a-f0-9]{12}\.mp3$")


def get_artist_native_baseline(
    voice_id: str,
    *,
    is_kavya_req: bool = False,
    is_kavya_mehfil_req: bool = False,
) -> Tuple[float, int]:
    """
    Returns each artist's untouched Layer 1 Dry Voice baseline `(speed, pitch_hz)`.
    When Layer 2 (Pitch & Speed) is skipped, Layer 1 renders strictly at this baseline.
    """
    vid = str(voice_id or "").strip().lower()
    if is_kavya_mehfil_req or vid in ("kavya-mehfil-poetess", "kavya-mehfil", "kavya_mehfil_poetess"):
        from backend.kavya_profile import KAVYA_PROFILE
        return 0.95, int(KAVYA_PROFILE.base_pitch)
    if is_kavya_req or vid in ("veena-kavya", "kavya", "kavya_clone_clean", "kavya-clone-clean") or vid.startswith(("kavya_clone", "kavya-clone")):
        return 0.91, 4
    return 1.00, 0


def _build_chained_atempo_filters(tempo: float) -> List[str]:
    """Safely chains FFmpeg `atempo` filters (each stage strictly within [0.5, 2.0])."""
    t = max(0.50, min(2.00, float(tempo)))
    stages: List[str] = []
    while t > 2.0:
        stages.append("atempo=2.0000")
        t /= 2.0
    while t < 0.5:
        stages.append("atempo=0.5000")
        t /= 0.5
    if abs(t - 1.0) >= 0.004:
        stages.append(f"atempo={t:.4f}")
    return stages


def apply_layer2_pitch_speed(
    dry_segment: AudioSegment,
    *,
    speed_ratio: float = 1.0,
    pitch_delta_hz: int = 0,
    target_speed: float = 1.0,
    target_pitch: int = 0,
) -> Tuple[AudioSegment, Dict[str, Any]]:
    """
    Layer 2 — Optional User Pitch & Speed Tuning applied cleanly on top of Layer 1 Dry Voice.
    - Pure speed change uses artifact-free WSOLA `atempo` (preserves artist formants 100%).
    - Pitch adjustment shifts musical pitch cleanly (~0.35 semitones per slider step) with
      compensated WSOLA `atempo` so tempo and pitch remain independently controllable on EVERY voice.
    """
    from backend.emotion_engine import _run_ffmpeg_wav_filter

    safe_ratio = max(0.75, min(1.35, float(speed_ratio)))
    safe_pitch_delta = max(-8, min(8, int(round(pitch_delta_hz))))

    if abs(safe_ratio - 1.0) < 0.005 and safe_pitch_delta == 0:
        return dry_segment, {
            "enabled": True,
            "applied": False,
            "skipped": False,
            "speed": round(float(target_speed), 2),
            "pitch": int(target_pitch),
            "speed_ratio": 1.0,
            "pitch_delta_hz": 0,
        }

    filters: List[str] = []
    if safe_pitch_delta != 0:
        # ~0.35 semitones per Hz-slider step -> audible, warm, musical without chipmunk/monster distortion
        semitones = safe_pitch_delta * 0.35
        pitch_factor = 2.0 ** (semitones / 12.0)
        filters.append(f"asetrate=44100*{pitch_factor:.5f}")
        filters.append("aresample=44100")
        compensated_tempo = safe_ratio / pitch_factor
    else:
        compensated_tempo = safe_ratio

    filters.extend(_build_chained_atempo_filters(compensated_tempo))
    filters.append("alimiter=limit=0.92:attack=5:release=50:asc=1")
    chain = ",".join(filters)

    processed = _run_ffmpeg_wav_filter(dry_segment, chain, "Layer2 Pitch & Speed")
    if processed is None or len(processed) < 100:
        processed = dry_segment

    return processed, {
        "enabled": True,
        "applied": True,
        "skipped": False,
        "speed": round(float(target_speed), 2),
        "pitch": int(target_pitch),
        "speed_ratio": round(safe_ratio, 3),
        "pitch_delta_hz": safe_pitch_delta,
        "dsp_chain": chain,
    }


def _describe_layer_mode(layer2_active: bool, layer3_active: bool) -> Tuple[str, str]:
    if layer2_active and layer3_active:
        return "all_3_layers", "L1 Dry Voice + L2 Pitch & Speed + L3 Ambient Mix"
    if layer2_active:
        return "dry_plus_pitch_speed", "L1 Dry Voice + L2 Pitch & Speed (No BGM)"
    if layer3_active:
        return "dry_plus_ambient", "L1 Dry Voice + L3 Ambient Mix (Native Pitch/Speed)"
    return "dry_only", "L1 Dry Voice Only"


def remix_layers_from_dry_stem(
    dry_filename: str,
    *,
    voice_key: str = "pandit_madhur",
    emotion_key: str = "neutral",
    layer_pitch_speed_enabled: bool = False,
    speed: float = 1.0,
    pitch: int = 0,
    layer_ambient_enabled: bool = False,
    soundscape_id: Optional[str] = "none",
    soundscape_volume: float = 45.0,
    auto_duck: bool = True,
    is_sample: bool = False,
) -> Tuple[Path, float, int, Dict[str, Any]]:
    """
    Non-destructive 3-layer instant remixer:
    Loads an existing Layer 1 Dry Vocal stem (`dry_<12hex>.mp3`) and applies
    optional Layer 2 (Pitch & Speed) and/or optional Layer 3 (Ambient Soundscape & Mix)
    without re-running TTS.
    """
    clean_dry = str(dry_filename or "").strip()
    if not _DRY_FILENAME_RE.match(clean_dry):
        raise ValueError("Invalid dry vocal stem filename.")
    dry_path = OUTPUT_STATIC_DIR / clean_dry
    if not dry_path.is_file() or dry_path.stat().st_size < 200:
        raise FileNotFoundError("Layer 1 dry vocal stem expired or not found. Please recite again.")

    dry_seg = (
        AudioSegment.from_file(str(dry_path))
        .set_frame_rate(44100)
        .set_channels(1)
        .set_sample_width(2)
    )
    stem_meta = dict(_DRY_LAYER_STEM_CACHE.get(clean_dry) or {})
    eff_voice = str(stem_meta.get("voice_id") or voice_key or "pandit_madhur")
    eff_emotion = str(stem_meta.get("emotion") or resolve_emotion_key(emotion_key))
    base_speed, base_pitch = get_artist_native_baseline(eff_voice)

    req_speed = max(0.80, min(1.25, round(float(speed), 2)))
    req_pitch = max(-5, min(6, int(round(pitch))))

    working = dry_seg
    if layer_pitch_speed_enabled:
        working, layer2_meta = apply_layer2_pitch_speed(
            working,
            speed_ratio=req_speed / base_speed,
            pitch_delta_hz=req_pitch - base_pitch,
            target_speed=req_speed,
            target_pitch=req_pitch,
        )
    else:
        layer2_meta = {
            "enabled": False,
            "applied": False,
            "skipped": True,
            "speed": base_speed,
            "pitch": base_pitch,
            "speed_ratio": 1.0,
            "pitch_delta_hz": 0,
        }

    eff_soundscape = (str(soundscape_id or "none").strip() or "none") if layer_ambient_enabled else "none"
    eff_vol = max(0.0, min(100.0, float(soundscape_volume))) if layer_ambient_enabled else 0.0
    layer3_active = bool(layer_ambient_enabled and eff_soundscape.lower() != "none" and eff_vol > 0.0)

    final_audio, bgm_mix_meta = mix_voice_with_soundscape(
        voice_audio=working,
        soundscape_id=eff_soundscape if layer3_active else "none",
        bgm_volume_pct=eff_vol,
        is_sample=is_sample,
        auto_duck=bool(auto_duck),
        duck_db=-17.0,
    )
    final_audio = (
        AudioSegment.silent(duration=100, frame_rate=44100)
        + final_audio
        + AudioSegment.silent(duration=250, frame_rate=44100)
    )

    out_uuid = uuid.uuid4().hex[:12]
    out_path = OUTPUT_STATIC_DIR / f"{out_uuid}.mp3"
    final_audio.export(str(out_path), format="mp3", bitrate="192k")
    cleanup_stale_exports(OUTPUT_STATIC_DIR, max_age_seconds=3600)

    mode_key, mode_label = _describe_layer_mode(bool(layer_pitch_speed_enabled), layer3_active)
    duration_sec = round(len(final_audio) / 1000.0, 2)
    file_size = out_path.stat().st_size
    playback_meta = {
        "voice_id": eff_voice,
        "voice_rendered": str(stem_meta.get("voice_rendered") or eff_voice),
        "emotion": eff_emotion,
        "speed": layer2_meta["speed"],
        "pitch": layer2_meta["pitch"],
        "soundscape_id": eff_soundscape if layer3_active else "none",
        "soundscape_volume": eff_vol if layer3_active else 0.0,
        "auto_duck": bool(auto_duck),
        "bgm_mixing": bgm_mix_meta,
        "dry_filename": clean_dry,
        "dry_audio_url": f"/static/output/{clean_dry}",
        "remixed_from_dry": True,
        "audio_layers": {
            "mode": mode_key,
            "label": mode_label,
            "layer1_dry_voice": {
                "enabled": True,
                "voice_id": eff_voice,
                "emotion": eff_emotion,
                "dry_filename": clean_dry,
                "dry_audio_url": f"/static/output/{clean_dry}",
            },
            "layer2_pitch_speed": layer2_meta,
            "layer3_ambient_mix": {
                "enabled": layer3_active,
                "skipped": not layer3_active,
                "soundscape_id": eff_soundscape if layer3_active else "none",
                "volume_pct": eff_vol if layer3_active else 0.0,
                "auto_duck": bool(auto_duck),
            },
        },
        "badge_text": f"{mode_label} | ⏱️ {layer2_meta['speed']:.2f}x | 🎵 {layer2_meta['pitch']:+d}Hz",
    }
    return out_path, duration_sec, file_size, playback_meta


async def synthesize_shayari_pipeline(
    units: list[dict],
    engine: str = "edge_tts",
    voice_key: str = "hi-IN-MadhurNeural",
    emotion_key: str = "neutral",
    emotion_intensity: str = "balanced",
    reciter_style: Optional[str] = None,
    speed: float = 0.90,
    pitch: int = -5,
    soundscape_id: Optional[str] = "khamoshi",
    soundscape_volume: Optional[float] = 45.0,
    auto_duck: bool = True,
    add_ambient: bool = True,
    ambient_volume_db: float = -20.0,
    full_script: str = "",
    bypass_cache: bool = False,
    is_sample: bool = False,
    source_script: Optional[str] = None,
    script_mode: Optional[str] = None,
    pre_applied_memory: Optional[List[Dict[str, Any]]] = None,
    retune_phonetics: bool = False,
    flow_director_enabled: bool = True,
    flow_plan: Optional[Dict[str, Any]] = None,
    spelling_healer: Optional[Dict[str, Any]] = None,
    spelling_override_signature: str = "",
    mehfil_emphasis: bool = False,
    kavya_director_meta: Optional[Dict[str, Any]] = None,
    performance_mode: Optional[str] = "auto",
    agent_style_profile: Optional[Dict[str, Any]] = None,
    layer_pitch_speed_enabled: Optional[bool] = None,
    layer_ambient_enabled: Optional[bool] = None,
) -> Tuple[Path, float, int, Dict[str, Any]]:
    """
    Pure Neural Shayari Recitation Pipeline:
    1. Resolves distinct Indian actor ID & zero-latency background phonetics.
    2. Synthesizes every phrase standardized to 44100 Hz mono PCM and trims dead air (85ms tail).
    3. Stages reciter acoustics & normalizes clean stitched speech to -16.0 LUFS FIRST.
    4. Applies Per-Emotion EQ + post-normalization relative gain + alimiter before BGM mix.
    5. Mixes Soundscape with interactive -4.5dB Auto-Ducking and emits telemetry log.
    """
    from backend.emotion_engine import get_emotion_profile
    from backend.crikk_voices import find_local_clone_reference
    from backend.poetry_voice_trainer import VoiceWorkerOfflineError
    from backend.voice_cloner import is_coqui_xtts_available

    preset = get_emotion_profile(emotion_key)
    voice_info = resolve_voice_info(voice_key)
    eq_voice_info = dict(voice_info)
    synth_voice_info = dict(voice_info)

    raw_vid = str(voice_key or "").strip()
    canonical_vid = str(voice_info.get("id", raw_vid)).strip()
    using_xtts = False
    using_local_indic = False
    is_cloned_req = False

    # Hard-wired direct voice router (Zero silent fallback to hi-IN-MadhurNeural!)
    if canonical_vid in ("arjun-clipchamp", "arjun", "hi-IN-ArjunNeural", "en-IN-ArjunNeural") or "arjun" in raw_vid.lower():
        ref_clip = find_local_clone_reference("arjun")
        if ref_clip:
            if not is_coqui_xtts_available():
                raise VoiceWorkerOfflineError("XTTS-v2 not installed in active venv for Arjun clone (no Madhur fallback).")
            using_xtts = True
            is_cloned_req = True
            actual_voice = "XTTS-v2-Clone"
            effective_engine_log = "XTTS-v2"
            locale = "hi-IN"
            synth_voice_info.update({
                "id": "arjun-clipchamp",
                "slug": "arjun",
                "use_xtts": True,
                "is_cloned": True,
                "engine": "XTTS-v2-Clone",
                "synthesis_voice_id": "XTTS-v2-Clone",
                "language": "Hindi",
                "locale": "hi-IN",
                "compiler": "xtts_v2",
            })
            script_routing = "Compiler A • XTTS-v2 Clipchamp Arjun Clone"
        elif is_azure_speech_available():
            azure_actor = "en-IN-ArjunNeural" if "en-IN" in raw_vid else "hi-IN-ArjunNeural"
            actual_voice = azure_actor
            effective_engine_log = f"azure_tts({azure_actor})"
            locale = "en-IN" if azure_actor.startswith("en-IN") else "hi-IN"
            comp = "en_in_roman" if locale == "en-IN" else "hi_in_sahityik"
            synth_voice_info.update({
                "id": "arjun-clipchamp",
                "use_xtts": False,
                "engine": "azure_speech",
                "synthesis_voice_id": azure_actor,
                "language": "Hinglish" if locale == "en-IN" else "Hindi",
                "locale": locale,
                "compiler": comp,
            })
            script_routing = f"Azure AI Speech • Clipchamp Arjun ({azure_actor})"
        else:
            raise ValueError(
                "Clipchamp Arjun requires either a local reference clip ('arjun.mp3' uploaded via + Add Your Voice "
                "or placed in backend/voices/) for XTTS-v2 cloning, or AZURE_SPEECH_KEY + AZURE_SPEECH_REGION in .env."
            )
    elif canonical_vid in ("kavya-mehfil-poetess", "kavya-mehfil", "kavya_mehfil_poetess", "en-IN-VeenaNeural"):
        from backend.kavya_profile import KAVYA_PROFILE, _is_forbidden_kavya_actor, resolve_kavya_single_actor

        actual_voice = str(voice_info.get("synthesis_voice_id") or "").strip()
        if not actual_voice or _is_forbidden_kavya_actor(actual_voice):
            actual_voice = resolve_kavya_single_actor(KAVYA_PROFILE.actor_priority)
        effective_engine_log = f"edge_tts({actual_voice}|kavya_mehfil_poetess)"
        locale = "hi-IN"
        synth_voice_info.update({
            "id": "kavya-mehfil-poetess",
            "use_xtts": False,
            "engine": "edge_tts",
            "synthesis_voice_id": actual_voice,
            "target_script": "devanagari",
            "language": "Hindi",
            "locale": "hi-IN",
            "compiler": "hi_in_kavya_mehfil",
        })
        script_routing = (
            f"Kavya Clear Indian Soprano • Single-Timbre {actual_voice} "
            f"({KAVYA_PROFILE.base_rate_str}, {KAVYA_PROFILE.base_pitch_str}, {KAVYA_PROFILE.base_volume_str}, +2Hz/-1Hz contour)"
        )
    elif canonical_vid in ("pandit_madhur", "hi-IN-MadhurNeural", "madhur"):
        actual_voice = "hi-IN-MadhurNeural"
        effective_engine_log = "edge_tts(hi-IN-MadhurNeural)"
        locale = "hi-IN"
        synth_voice_info.update({
            "id": canonical_vid,
            "use_xtts": False,
            "engine": "edge_tts",
            "synthesis_voice_id": "hi-IN-MadhurNeural",
            "target_script": "devanagari",
            "language": "Hindi",
            "locale": "hi-IN",
            "compiler": "hi_in_sahityik",
        })
        script_routing = "Compiler B • Crisp Sahitya Dotted Devanagari (hi-IN-MadhurNeural)"
    elif canonical_vid in ("jay-poetic-ai", "jay"):
        preferred_actor = str(voice_info.get("synthesis_voice_id") or "")
        if not preferred_actor or preferred_actor == "jay-poetic-ai":
            if is_azure_speech_available():
                preferred_actor = "hi-IN-ArjunNeural"
            else:
                print("[TTS-ROUTING-WARN] jay-poetic-ai requested without Azure Arjun key; using intentional hi-IN-MadhurNeural Sahityik backend.")
                preferred_actor = "hi-IN-MadhurNeural"
        actual_voice = preferred_actor
        effective_engine_log = f"Jay-DilliAwadhi({actual_voice})"
        locale = "hi-IN"
        synth_voice_info.update({
            "id": "jay-poetic-ai",
            "use_xtts": False,
            "engine": "azure_speech" if actual_voice == "hi-IN-ArjunNeural" else "edge_tts",
            "synthesis_voice_id": actual_voice,
            "target_script": "devanagari",
            "language": "Hindi",
            "locale": "hi-IN",
            "compiler": "hi_in_jay",
        })
        script_routing = f"Compiler B • Dilli-Awadhi Nuqta/Schwa ({actual_voice})"
    elif canonical_vid in ("mirza_asad", "kabir-dramatic-narrator", "kabir-dramatic", "ur-PK-AsadNeural", "asad"):
        actual_voice = "ur-PK-AsadNeural"
        effective_engine_log = "edge_tts(ur-PK-AsadNeural)"
        locale = "ur-PK"
        synth_voice_info.update({
            "id": canonical_vid,
            "use_xtts": False,
            "engine": "edge_tts",
            "synthesis_voice_id": "ur-PK-AsadNeural",
            "target_script": "urdu",
            "language": "Urdu",
            "locale": "ur-PK",
            "compiler": "ur_script",
        })
        script_routing = "Compiler C • Deep Baritone Urdu Nastaliq (ur-PK-AsadNeural)"
    elif canonical_vid in ("ustad_salman", "ur-IN-SalmanNeural", "salman"):
        actual_voice = "ur-IN-SalmanNeural"
        effective_engine_log = "edge_tts(ur-IN-SalmanNeural)"
        locale = "ur-IN"
        synth_voice_info.update({
            "id": canonical_vid,
            "use_xtts": False,
            "engine": "edge_tts",
            "synthesis_voice_id": "ur-IN-SalmanNeural",
            "target_script": "urdu",
            "language": "Urdu",
            "locale": "ur-IN",
            "compiler": "ur_script",
        })
        script_routing = "Compiler C • Velvet Ghazal Urdu Nastaliq (ur-IN-SalmanNeural)"
    elif canonical_vid in ("kabir_mehfil", "kabir", "en-IN-PrabhatNeural", "rohan", "prabhat", "en-IN-AaravNeural", "aarav"):
        # Retired en-IN voice -> route seamlessly to native Ustad Salman Urdu ghazal actor
        actual_voice = "ur-IN-SalmanNeural"
        effective_engine_log = f"edge_tts({actual_voice}|retired_en_in:{canonical_vid})"
        locale = "ur-IN"
        synth_voice_info.update({
            "id": "ustad_salman",
            "use_xtts": False,
            "engine": "edge_tts",
            "synthesis_voice_id": actual_voice,
            "target_script": "urdu",
            "language": "Urdu",
            "locale": "ur-IN",
            "compiler": "ur_script",
        })
        script_routing = f"Compiler C • Retired en-IN Migrated to Urdu Nastaliq ({actual_voice})"
    elif canonical_vid in ("begum_gul", "ur-IN-GulNeural", "gul", "begum-gul", "begum"):
        actual_voice = "ur-IN-GulNeural"
        effective_engine_log = "edge_tts(ur-IN-GulNeural)"
        locale = "ur-IN"
        synth_voice_info.update({
            "id": canonical_vid,
            "use_xtts": False,
            "engine": "edge_tts",
            "synthesis_voice_id": "ur-IN-GulNeural",
            "target_script": "urdu",
            "language": "Urdu",
            "locale": "ur-IN",
            "compiler": "ur_script",
        })
        script_routing = "Compiler C • Velvet Ghazal Urdu Nastaliq (ur-IN-GulNeural)"
    elif canonical_vid in ("uzma_dehlavi", "ur-PK-UzmaNeural", "uzma"):
        actual_voice = "ur-PK-UzmaNeural"
        effective_engine_log = "edge_tts(ur-PK-UzmaNeural)"
        locale = "ur-PK"
        synth_voice_info.update({
            "id": canonical_vid,
            "use_xtts": False,
            "engine": "edge_tts",
            "synthesis_voice_id": "ur-PK-UzmaNeural",
            "target_script": "urdu",
            "language": "Urdu",
            "locale": "ur-PK",
            "compiler": "ur_script",
        })
        script_routing = "Compiler C • Deep Alto Nazm Urdu Nastaliq (ur-PK-UzmaNeural)"
    elif canonical_vid in ("devi_swara", "hi-IN-SwaraNeural", "swara"):
        actual_voice = "hi-IN-SwaraNeural"
        effective_engine_log = "edge_tts(hi-IN-SwaraNeural)"
        locale = "hi-IN"
        synth_voice_info.update({
            "id": canonical_vid,
            "use_xtts": False,
            "engine": "edge_tts",
            "synthesis_voice_id": "hi-IN-SwaraNeural",
            "target_script": "devanagari",
            "language": "Hindi",
            "locale": "hi-IN",
            "compiler": "hi_in_sahityik",
        })
        script_routing = "Compiler B • Crisp Sahitya Dotted Devanagari (hi-IN-SwaraNeural)"
    elif canonical_vid in ("meera_raat", "en-IN-NeerjaNeural", "neerja", "meera", "meera-classical", "hi-IN-KavyaNeural", "hi-IN-AartiNeural", "en-IN-AnanyaNeural", "ananya", "hi-IN-AnanyaNeural", "en-IN-NeerjaExpressiveNeural"):
        # Retired en-IN voice -> route seamlessly to native Begum Gul Urdu ghazal actor (Kavya remains untouched)
        actual_voice = "ur-IN-GulNeural"
        effective_engine_log = f"edge_tts({actual_voice}|retired_en_in:{canonical_vid})"
        locale = "ur-IN"
        synth_voice_info.update({
            "id": "begum_gul",
            "use_xtts": False,
            "engine": "edge_tts",
            "synthesis_voice_id": actual_voice,
            "target_script": "urdu",
            "language": "Urdu",
            "locale": "ur-IN",
            "compiler": "ur_script",
        })
        script_routing = f"Compiler C • Retired en-IN Migrated to Urdu Nastaliq ({actual_voice})"
    elif voice_info.get("engine") in ("local_veena", "local_svara"):
        from backend.local_indic_tts import is_local_indic_tts_available

        if not is_local_indic_tts_available():
            from backend.voice_registry import resolve_local_indic_cloud_fallback

            cloud_fb = resolve_local_indic_cloud_fallback(synth_voice_info, script_text=full_script)
            actual_voice = str(cloud_fb["synthesis_voice_id"])
            locale = str(cloud_fb["locale"])
            using_local_indic = False
            effective_engine_log = f"edge_tts({actual_voice}|cloud_fallback:{canonical_vid})"
            synth_voice_info.update({
                "id": canonical_vid,
                "use_xtts": False,
                "engine": "edge_tts",
                "synthesis_voice_id": actual_voice,
                "locale": locale,
                "language": cloud_fb["language"],
                "compiler": cloud_fb["compiler"],
            })
            script_routing = f"Cloud Neural Fallback • {canonical_vid} ({actual_voice})"
            print(f"[TTS-CLOUD-FALLBACK] Local Indic GGUF unavailable; routing {canonical_vid} -> {actual_voice}")
        else:
            local_eng = str(voice_info.get("engine"))
            actual_voice = str(voice_info.get("synthesis_voice_id") or "")
            if not actual_voice:
                raise ValueError(f"Missing speaker identifier for local voice '{canonical_vid}'")
            using_local_indic = True
            locale = str(voice_info.get("locale") or "hi-IN")
            comp = "indic_veena" if local_eng == "local_veena" else "indic_svara"
            effective_engine_log = f"{local_eng}({actual_voice})"
            synth_voice_info.update({
                "id": canonical_vid,
                "use_xtts": False,
                "engine": local_eng,
                "synthesis_voice_id": actual_voice,
                "locale": locale,
                "compiler": comp,
            })
            label = "Veena 24kHz" if local_eng == "local_veena" else "Svara RASA"
            script_routing = f"Compiler E • Local GPU {label} ({actual_voice})"
    else:
        is_cloned_req = bool(voice_info.get("is_cloned")) or voice_info.get("engine") in ("cloned", "XTTS-v2-Clone")
        is_kavya_clone_req = is_cloned_req and (
            "kavya" in canonical_vid.lower()
            or "kavya" in str(voice_info.get("slug") or "").lower()
            or "kavya" in str(voice_info.get("id") or "").lower()
        )
        if is_kavya_clone_req:
            from backend.local_indic_tts import is_local_indic_tts_available
            from backend.rvc_converter import is_kavya_rvc_available

            if is_kavya_rvc_available() or not is_coqui_xtts_available():
                is_cloned_req = False
                using_xtts = False
                if is_local_indic_tts_available():
                    using_local_indic = True
                    actual_voice = "kavya"
                    locale = "hi-IN"
                    effective_engine_log = f"local_veena(kavya|kavya_clone:{canonical_vid})"
                    synth_voice_info.update({
                        "id": "veena-kavya",
                        "use_xtts": False,
                        "is_cloned": False,
                        "engine": "local_veena",
                        "synthesis_voice_id": "kavya",
                        "target_script": "devanagari",
                        "language": "Hindi",
                        "locale": "hi-IN",
                        "compiler": "indic_veena",
                    })
                    script_routing = "Compiler E • Kavya Cloned Voice via Veena + Kavya RVC v2"
                else:
                    from backend.voice_registry import resolve_local_indic_cloud_fallback

                    cloud_fb = resolve_local_indic_cloud_fallback(
                        {"id": "veena-kavya", "engine": "local_veena", "synthesis_voice_id": "kavya", "locale": "hi-IN"},
                        script_text=full_script,
                    )
                    actual_voice = str(cloud_fb["synthesis_voice_id"])
                    locale = str(cloud_fb["locale"])
                    using_local_indic = False
                    effective_engine_log = f"edge_tts({actual_voice}|kavya_clone_cloud:{canonical_vid})"
                    synth_voice_info.update({
                        "id": "veena-kavya",
                        "use_xtts": False,
                        "is_cloned": False,
                        "engine": "edge_tts",
                        "synthesis_voice_id": actual_voice,
                        "target_script": "devanagari",
                        "language": cloud_fb["language"],
                        "locale": locale,
                        "compiler": cloud_fb["compiler"],
                    })
                    script_routing = f"Kavya Cloned Voice • Calibrated Cloud Soprano ({actual_voice})"
                    print(f"[TTS-CLOUD-FALLBACK] XTTS-v2 unavailable for Kavya clone '{canonical_vid}'; routing -> veena-kavya calibrated cloud ({actual_voice})")
                eq_voice_info = dict(synth_voice_info)
            else:
                using_xtts = True
                actual_voice = "XTTS-v2-Clone"
                effective_engine_log = "XTTS-v2"
                locale = voice_info.get("locale", "hi-IN")
                synth_voice_info.update({"use_xtts": True, "engine": "XTTS-v2-Clone", "compiler": "xtts_v2"})
                script_routing = "Compiler A • XTTS-v2 Phonetics"
        elif is_cloned_req:
            if not is_coqui_xtts_available():
                raise VoiceWorkerOfflineError("XTTS-v2 not installed in active venv (refusing silent Madhur fallback).")
            using_xtts = True
            actual_voice = "XTTS-v2-Clone"
            effective_engine_log = "XTTS-v2"
            locale = voice_info.get("locale", "hi-IN")
            synth_voice_info.update({"use_xtts": True, "engine": "XTTS-v2-Clone", "compiler": "xtts_v2"})
            script_routing = "Compiler A • XTTS-v2 Phonetics"
        else:
            actual_voice = str(voice_info.get("synthesis_voice_id") or "").strip()
            if not actual_voice:
                raise ValueError(f"Voice '{canonical_vid}' has no active synthesis actor configured — refusing silent Madhur fallback.")
            if actual_voice.startswith("en-IN"):
                raise ValueError(f"English-accented voice '{actual_voice}' is retired from poetry recitation — select a hi-IN or ur-IN/ur-PK voice.")
            locale = voice_info.get("locale", "hi-IN")
            effective_engine_log = f"edge_tts({actual_voice})"
            if locale.startswith("ur-") or actual_voice.startswith("ur-"):
                script_routing = f"Compiler C • Perso-Arabic Urdu ({actual_voice})"
            else:
                script_routing = f"Compiler B • Sahityik Nuqta Devanagari ({actual_voice})"

    norm_script_mode = (script_mode or "").strip().lower()

    effective_soundscape = soundscape_id
    effective_volume = float(soundscape_volume) if soundscape_volume is not None else 45.0
    if layer_ambient_enabled is False:
        effective_soundscape = "none"
    elif (not add_ambient) and soundscape_id != "none" and layer_ambient_enabled is not True:
        effective_soundscape = "none"

    current_profile = get_voice_learned_profile(voice_key)

    resolved_emotion = resolve_emotion_key(emotion_key)
    effective_speed = max(0.80, min(1.25, round(float(speed), 2)))
    effective_pitch = max(-5, min(6, int(round(pitch))))
    effective_style = resolved_emotion
    acoustic_profile = get_emotion_acoustic_profile(resolved_emotion)
    effective_duck = bool(auto_duck)

    from backend.emotion_engine import apply_emotion_dsp
    from backend.kavya_profile import KAVYA_PROFILE, is_kavya_mehfil_voice
    from backend.poetry_voice_trainer import is_kavya_persona
    from backend.voice_profiles import get_voice_acoustic_profile
    is_kavya_mehfil_req = bool(
        is_kavya_mehfil_voice(synth_voice_info)
        or is_kavya_mehfil_voice(voice_info)
        or is_kavya_mehfil_voice(voice_key)
    )
    is_kavya_req = (not is_kavya_mehfil_req) and bool(
        is_kavya_persona(synth_voice_info)
        or is_kavya_persona(voice_info)
        or is_kavya_persona(voice_key)
    )

    # 3-Layer Recitation Pipeline gating:
    # When explicit 3-layer mode is active (`layer_pitch_speed_enabled is not None`),
    # Layer 1 ALWAYS synthesizes pure Dry Voice & Artist Tone at the artist's untouched
    # native baseline, and Layer 2 applies user Speed & Pitch cleanly on top if enabled.
    explicit_layered_mode = layer_pitch_speed_enabled is not None
    artist_base_speed, artist_base_pitch = get_artist_native_baseline(
        canonical_vid,
        is_kavya_req=is_kavya_req,
        is_kavya_mehfil_req=is_kavya_mehfil_req,
    )
    layer1_speed = artist_base_speed if explicit_layered_mode else effective_speed
    layer1_pitch = artist_base_pitch if explicit_layered_mode else effective_pitch

    vp_sig = get_voice_acoustic_profile(eq_voice_info.get("id") or actual_voice)
    v_rate = int(vp_sig.get("rate_offset", voice_info.get("rate_offset", 0)) or 0)
    v_pitch = int(vp_sig.get("pitch_offset", voice_info.get("pitch_offset", 0)) or 0)
    if is_kavya_mehfil_req:
        overall_prosody = compute_emotion_prosody(
            emotion_key=resolved_emotion,
            intensity_key=emotion_intensity,
            is_misra_e_sani=False,
            base_rate=KAVYA_PROFILE.base_rate,
            base_pitch=KAVYA_PROFILE.base_pitch,
            manual_speed=1.0 + (layer1_speed - 0.95),
            manual_pitch=layer1_pitch - KAVYA_PROFILE.base_pitch,
            base_vol=KAVYA_PROFILE.base_volume,
        )
        overall_prosody.ffmpeg_profile = "kavya_soprano_lufs16_eq"
        overall_prosody.eq_profile = "kavya_soprano_eq"
        overall_prosody.post_gain = KAVYA_PROFILE.post_eq_gain_db
        overall_prosody.caesura_pause_ms = 350
        overall_prosody.misra_pause_ms = KAVYA_PROFILE.inter_line_pause_ms
        overall_prosody.sher_pause_ms = KAVYA_PROFILE.inter_couplet_pause_ms
        acoustic_profile = "kavya_soprano_eq"
    elif is_kavya_req:
        overall_prosody = compute_kavya_signature_prosody(
            emotion_key=resolved_emotion,
            intensity_key=emotion_intensity,
            base_rate=v_rate,
            base_pitch=v_pitch,
            manual_speed=layer1_speed,
            manual_pitch=layer1_pitch,
            slider_centered_on_soprano=True,
        )
        if reciter_style:
            kc, km, ks = get_kavya_signature_pause_timings(
                resolved_emotion,
                emotion_intensity,
                style_key=reciter_style,
            )
            overall_prosody.caesura_pause_ms = kc
            overall_prosody.misra_pause_ms = km
            overall_prosody.sher_pause_ms = ks
        acoustic_profile = overall_prosody.acoustic_profile
    else:
        overall_prosody = compute_emotion_prosody(
            emotion_key=resolved_emotion,
            intensity_key=emotion_intensity,
            base_rate=v_rate,
            base_pitch=v_pitch,
            manual_speed=layer1_speed,
            manual_pitch=layer1_pitch
        )

    render_uuid = uuid.uuid4().hex[:12]
    output_path = OUTPUT_STATIC_DIR / f"{render_uuid}.mp3"

    from backend.agent_style_learner import (
        detect_performance_genre,
        evaluate_agent_performance,
        get_agent_style_profile,
        record_and_learn_agent_performance,
    )

    genre_info = (flow_plan or {}).get("genre_info") or detect_performance_genre(
        full_script or (source_script or ""),
        requested_mode=performance_mode or "auto",
    )
    resolved_perf_mode = str(genre_info.get("mode") or "poetry")
    active_style_profile = agent_style_profile or get_agent_style_profile(canonical_vid, mode=resolved_perf_mode)

    use_retune = bool(retune_phonetics or current_profile.get("retuned_phonetics", False))
    cache_key = compute_tts_cache_key(
        script_text=full_script or (source_script or ""),
        voice_id=canonical_vid,
        emotion_id=resolved_emotion,
        emotion_intensity=emotion_intensity,
        speed=effective_speed,
        pitch=effective_pitch,
        soundscape_id=effective_soundscape or "none",
        soundscape_volume=effective_volume,
        auto_duck=effective_duck,
        script_mode=norm_script_mode,
        is_sample=is_sample,
        retune_phonetics=use_retune,
        flow_director_enabled=flow_director_enabled,
        spelling_override_signature=spelling_override_signature,
        reciter_style=reciter_style,
        mehfil_emphasis=mehfil_emphasis,
        performance_mode=resolved_perf_mode,
        layer_pitch_speed_enabled=layer_pitch_speed_enabled,
        layer_ambient_enabled=layer_ambient_enabled,
    )

    emotion_prof_meta = get_emotion_profile(resolved_emotion)
    emotion_engine_log = {
        "voice_id": canonical_vid,
        "emotion": resolved_emotion,
        "emotion_requested": emotion_key,
        "intensity": emotion_intensity,
        "final_rate": overall_prosody.rate_str,
        "final_pitch": overall_prosody.pitch_str,
        "final_volume": overall_prosody.vol_str,
        "ffmpeg_profile": overall_prosody.ffmpeg_profile or "bypass(neutral)",
        "pauses_ms": {
            "caesura": overall_prosody.caesura_pause_ms,
            "misra": overall_prosody.misra_pause_ms,
            "sher": overall_prosody.sher_pause_ms,
        },
        "cache_key": cache_key,
    }
    print(f"[EMOTION-ENGINE] {json.dumps(emotion_engine_log, ensure_ascii=False)}")

    if not bypass_cache and not retune_phonetics and cache_key in _SYNTH_AUDIO_CACHE:
        c_path, c_dur, c_size, c_meta = _SYNTH_AUDIO_CACHE[cache_key]
        if c_path.exists() and c_path.stat().st_size > 200:
            hit_meta = dict(c_meta)
            hit_meta["cache_hit"] = True
            return c_path, c_dur, c_size, hit_meta

    playback_meta = {
        "voice_rendered": f"{voice_info.get('name', actual_voice)}",
        "voice_id": canonical_vid,
        "actual_voice": actual_voice,
        "engine_used": effective_engine_log,
        "requested_voice": voice_key,
        "reciter_style": effective_style,
        "speed": effective_speed,
        "pitch": effective_pitch,
        "emotion": resolved_emotion,
        "emotion_requested": emotion_key,
        "emotion_intensity": emotion_intensity,
        "emotion_readout": str(emotion_prof_meta.get("readout_badge") or ""),
        "emotion_profile": emotion_engine_log,
        "cache_key": cache_key,
        "cache_hit": False,
        "script_routing": script_routing,
        "script_mode": script_mode,
        "soundscape_id": effective_soundscape or "none",
        "soundscape_volume": effective_volume,
        "auto_duck": effective_duck,
        "flow_director_enabled": bool(flow_director_enabled),
        "poem_structure": (flow_plan or {}).get("poem_structure"),
        "flow_plan": flow_plan,
        "spelling_healer": spelling_healer,
        "mehfil_emphasis": bool(mehfil_emphasis),
        "kavya_director": kavya_director_meta,
        "badge_text": f"Voice: {voice_info.get('name', actual_voice)} | 🎭 {emotion_prof_meta.get('name', resolved_emotion)} ({emotion_intensity}) | ⏱️ {effective_speed:.2f}x | 🎵 {effective_pitch:+d}Hz"
    }

    # Synthesize Layer 1 (Dry Voice & Artist Tone) line-by-line with active emotion prosody & pause shaping
    assembled_speech, odd_segs, even_segs, applied_phonetics, phonetic_ms = await synthesize_single_pass(
        units=units,
        engine=engine,
        actual_voice=actual_voice,
        locale=locale,
        effective_speed=layer1_speed,
        effective_pitch=layer1_pitch,
        preset=preset,
        profile=current_profile,
        voice_info=synth_voice_info,
        emotion_key=emotion_key,
        emotion_intensity=emotion_intensity,
        source_script=source_script,
        eq_voice_info=eq_voice_info,
        script_mode=norm_script_mode,
        requested_voice_key=voice_key,
        retune_phonetics=use_retune,
        flow_director_enabled=flow_director_enabled,
        reciter_style=reciter_style,
    )

    # De-duplicate applied phonetics (merging upstream Pronunciation Memory middleware records)
    seen_words = set()
    unique_phonetics = []
    combined_fixes = list(pre_applied_memory or []) + list(applied_phonetics)
    for fix in combined_fixes:
        w = fix.get("word", "").lower()
        cat = fix.get("category", "")
        dedupe_key = f"{cat}:{w}" if cat == "pronunciation_memory" else w
        if dedupe_key not in seen_words:
            seen_words.add(dedupe_key)
            unique_phonetics.append(fix)
    playback_meta["applied_phonetics"] = unique_phonetics
    trained_mem_applied = [f for f in unique_phonetics if f.get("category") == "pronunciation_memory"]
    try:
        from backend.phonetic_memory import list_memory_rules
        total_mem_count = len(list_memory_rules())
    except Exception:
        total_mem_count = 0
    playback_meta["trained_memory_applied"] = trained_mem_applied
    playback_meta["trained_memory_applied_count"] = len(trained_mem_applied)
    playback_meta["trained_memory_total_count"] = total_mem_count

    critique = analyze_poetic_rhythm(
        audio_segment=assembled_speech,
        full_text=full_script,
        odd_segments=odd_segs,
        even_segments=even_segs
    )
    critique["pass_count"] = int(current_profile.get("retune_count", 0)) + 1 if use_retune else 1
    critique["retuned_phonetics"] = use_retune
    playback_meta["retuned_phonetics"] = use_retune

    is_jay_recitation = (voice_key == "jay-poetic-ai" or voice_info.get("id") == "jay-poetic-ai" or actual_voice == "jay-poetic-ai" or engine in ["jay", "Jay Self-Learning"])
    if is_jay_recitation:
        from backend.jay_learner import jay_instance, count_syllables_hindi_urdu
        sylls = count_syllables_hindi_urdu(full_script)
        speech_dur = sum(len(s) for s in (odd_segs + even_segs)) / 1000.0
        total_dur = len(assembled_speech) / 1000.0
        silence_dur = max(0.0, total_dur - speech_dur)
        jay_instance.record_synthesis(
            style_key=emotion_key,
            speech_duration_sec=speech_dur,
            silence_duration_sec=silence_dur,
            syllable_count=sylls
        )
        jay_p = jay_instance.get_profile()
        learned_score = float(jay_p.get("style_profiles", {}).get(emotion_key, {}).get("confidence_score", critique.get("score", 94.0)))
        blended_score = round((float(critique.get("score", learned_score)) * 0.65) + (learned_score * 0.35), 1)
        critique["score"] = blended_score
        critique["rhythm_score"] = blended_score
        if use_retune:
            critique["flaws"] = [f"Jay Retuned Phonetics & Cadence (Lvl {jay_p['level']})"]
        from backend.jay_scripts import detect_scripts
        detected_scripts = detect_scripts(full_script)
        playback_meta["detected_scripts"] = detected_scripts
        playback_meta["jay"] = {
            "level": jay_p["level"],
            "total_recitations": jay_p["total_recitations"],
            "preferred_register": jay_p["preferred_register"],
            "detected_scripts": detected_scripts,
            "confidence_score": learned_score,
            "retuned_phonetics": use_retune,
        }

    playback_meta["rhythm_critique"] = critique
    # Universal Closed-Loop Self-Learning for EVERY voice agent (Poetry & Storytelling)
    try:
        agent_eval = evaluate_agent_performance(
            assembled_speech,
            full_script or (source_script or ""),
            mode=resolved_perf_mode,
            odd_segments=odd_segs,
            even_segments=even_segs,
        )
        lock_kavya_neutral = bool(is_kavya_req and resolved_emotion == "neutral" and resolved_perf_mode == "poetry")
        agent_mastery = record_and_learn_agent_performance(
            canonical_vid,
            agent_eval,
            genre_info=genre_info,
            emotion_key=resolved_emotion,
            lock_prosody_mutation=lock_kavya_neutral,
        )
        playback_meta["agent_mastery"] = agent_mastery
        playback_meta["performance_mode"] = resolved_perf_mode
        playback_meta["detected_genre"] = genre_info.get("genre")
        playback_meta["detected_register"] = genre_info.get("register")
        critique["mode"] = resolved_perf_mode
        critique["grade"] = agent_eval.get("grade")
        if resolved_perf_mode == "storytelling":
            critique["score"] = agent_eval["score"]
            critique["rhythm_score"] = agent_eval["score"]
            critique["flaws"] = agent_eval.get("flaws") or critique.get("flaws")
    except Exception as learn_err:
        print(f"[AGENT-LEARNER-WARN] Self-learning step skipped for {canonical_vid}: {learn_err}")

    store_dry_rhythm_snapshot(
        output_path.name,
        {
            "critique": critique,
            "voice_id": canonical_vid,
            "voice_meta": synth_voice_info,
            "full_script": full_script,
        },
    )

    # 1. Apply clean per-voice 44.1kHz vocal warmth EQ (skipped for pure uncolored actors),
    #    subtle room staging, and normalize speech to -16.0 LUFS FIRST.
    from backend.voice_profiles import apply_voice_profile_acoustic_signature
    is_cloned_voice = bool(is_cloned_req or using_local_indic)
    if is_kavya_mehfil_req:
        from backend.kavya_profile import KAVYA_PROFILE, apply_kavya_mehfil_mastering
        assembled_audio = apply_kavya_mehfil_mastering(
            assembled_speech,
            profile=KAVYA_PROFILE,
            emotion_key=resolved_emotion,
            intensity_key=emotion_intensity,
        )
    else:
        assembled_speech = apply_voice_profile_acoustic_signature(
            assembled_speech,
            synth_voice_info,
            using_xtts=using_xtts
        )
        if is_kavya_req:
            # Taht-ul-Lafz mastering:
            # - When local trained Kavya RVC v2 (`data/rvc_models/kavya/kavya.pth`) is available:
            #   convert dry speech through Kavya RVC v2 (e90) and keep mastering transparent.
            # - On local Veena GPU without RVC: luminous room acoustics -> -16.0 LUFS loudnorm -> dry-vocal EQ.
            # - On Vercel Edge-TTS (`hi-IN-SwaraNeural`): dry-vocal spectral compensation EQ (~1.0 dB MAE) + limiter.
            from backend.local_indic_tts import is_local_indic_tts_available
            from backend.rvc_converter import (
                convert_kavya_segment_with_rvc,
                is_kavya_rvc_available,
                load_kavya_rvc_config,
            )

            _kavya_on_edge = not using_local_indic
            _kavya_master_backend = "edge_tts" if _kavya_on_edge else "local_veena"

            if is_kavya_rvc_available():
                try:
                    t_rvc = time.perf_counter()
                    assembled_speech = await asyncio.to_thread(
                        convert_kavya_segment_with_rvc,
                        assembled_speech,
                        source_backend=_kavya_master_backend,
                    )
                    rvc_ms = int((time.perf_counter() - t_rvc) * 1000)
                    rvc_cfg = load_kavya_rvc_config()
                    _kavya_master_backend = "local_rvc"
                    playback_meta["rvc_applied"] = True
                    playback_meta["rvc_checkpoint"] = str(rvc_cfg.get("checkpoint", "kavya.pth"))
                    playback_meta["rvc_ms"] = rvc_ms
                    _ckpt_label = str(rvc_cfg.get("model_name") or "kavya_v2")
                    effective_engine_log = f"{effective_engine_log}+RVC({_ckpt_label})"
                    playback_meta["engine_used"] = effective_engine_log
                    print(
                        f"[KAVYA-RVC] Converted dry Kavya speech ({'edge_tts' if _kavya_on_edge else 'local_veena'} -> "
                        f"{playback_meta['rvc_checkpoint']}) in {rvc_ms}ms"
                    )
                except Exception as rvc_exc:
                    playback_meta["rvc_applied"] = False
                    playback_meta["rvc_error"] = str(rvc_exc)[:200]
                    print(f"[KAVYA-RVC] Warning: conversion failed ({rvc_exc}); using dry Kavya speech.")

            assembled_audio = apply_kavya_signature_mastering(
                segment=assembled_speech,
                emotion_key=resolved_emotion,
                intensity_key=emotion_intensity,
                pitch_hz=effective_pitch,
                apply_loudnorm=True,
                reciter_style=reciter_style,
                engine_backend=_kavya_master_backend,
            )
        else:
            if acoustic_profile != "close_mic_intimate" and not is_cloned_req:
                assembled_speech = apply_warm_mehfil_acoustics(
                    assembled_speech,
                    acoustic_profile=acoustic_profile,
                    pitch_hz=effective_pitch
                )
            if resolved_emotion == "neutral":
                # Neutral: normalize cleanly and bypass emotion filter chain (preserves persona baseline 100%)
                assembled_audio = loudnorm_speech_to_lufs(assembled_speech, target_lufs=-16.0)
                assembled_audio = apply_emotion_dsp(
                    segment=assembled_audio,
                    emotion_key="neutral",
                    intensity_key=emotion_intensity,
                    is_cloned=is_cloned_voice,
                    pitch_delta_hz=overall_prosody.final_pitch,
                    apply_loudnorm=False,
                )
            else:
                # Layer 3: Apply emotion-specific FFmpeg filter chain first, followed by loudnorm=I=-16:TP=-1.5:LRA=11 & limiter
                assembled_audio = apply_emotion_dsp(
                    segment=assembled_speech,
                    emotion_key=resolved_emotion,
                    intensity_key=emotion_intensity,
                    is_cloned=is_cloned_voice,
                    pitch_delta_hz=overall_prosody.final_pitch,
                    apply_loudnorm=True,
                )

    # Preserve Layer 1 Dry Vocal Stem (before Layer 2 Pitch/Speed & Layer 3 Ambient Mix)
    # so the user can keep Dry Voice Only OR instantly remix Layer 2 / Layer 3 without re-calling TTS.
    dry_stem_filename = f"dry_{render_uuid}.mp3"
    dry_stem_path = OUTPUT_STATIC_DIR / dry_stem_filename
    try:
        assembled_audio.export(str(dry_stem_path), format="mp3", bitrate="192k")
        if len(_DRY_LAYER_STEM_CACHE) >= 32:
            _DRY_LAYER_STEM_CACHE.pop(next(iter(_DRY_LAYER_STEM_CACHE)))
        _DRY_LAYER_STEM_CACHE[dry_stem_filename] = {
            "voice_id": canonical_vid,
            "voice_rendered": str(voice_info.get("name", actual_voice)),
            "emotion": resolved_emotion,
        }
        playback_meta["dry_filename"] = dry_stem_filename
        playback_meta["dry_audio_url"] = f"/static/output/{dry_stem_filename}"
    except Exception as dry_exc:
        print(f"[AUDIO-LAYER1] Dry stem export note: {dry_exc}")
        dry_stem_filename = ""

    # 2. Layer 2 — Optional Pitch & Speed Tuning applied cleanly on top of Layer 1 Dry Voice
    if explicit_layered_mode:
        if layer_pitch_speed_enabled:
            assembled_audio, layer2_meta = apply_layer2_pitch_speed(
                assembled_audio,
                speed_ratio=effective_speed / artist_base_speed,
                pitch_delta_hz=effective_pitch - artist_base_pitch,
                target_speed=effective_speed,
                target_pitch=effective_pitch,
            )
            layer2_active = True
        else:
            layer2_meta = {
                "enabled": False,
                "applied": False,
                "skipped": True,
                "speed": artist_base_speed,
                "pitch": artist_base_pitch,
                "speed_ratio": 1.0,
                "pitch_delta_hz": 0,
            }
            layer2_active = False
    else:
        layer2_applied = (abs(effective_speed - artist_base_speed) >= 0.005) or (effective_pitch != artist_base_pitch)
        layer2_meta = {
            "enabled": True,
            "applied": layer2_applied,
            "skipped": False,
            "speed": effective_speed,
            "pitch": effective_pitch,
            "speed_ratio": round(effective_speed / artist_base_speed, 3),
            "pitch_delta_hz": effective_pitch - artist_base_pitch,
        }
        layer2_active = layer2_applied

    # 3. Layer 3 — Optional Ambient Soundscape & Mix with smooth -17 dB Auto-Ducking
    layer3_active = bool(
        effective_soundscape
        and str(effective_soundscape).strip().lower() != "none"
        and effective_volume > 0.0
        and layer_ambient_enabled is not False
    )
    final_audio, bgm_mix_meta = mix_voice_with_soundscape(
        voice_audio=assembled_audio,
        soundscape_id=effective_soundscape if layer3_active else "none",
        bgm_volume_pct=effective_volume if layer3_active else 0.0,
        is_sample=is_sample,
        auto_duck=effective_duck,
        duck_db=-17.0,
    )
    playback_meta["bgm_mixing"] = bgm_mix_meta
    playback_meta["speed"] = layer2_meta["speed"]
    playback_meta["pitch"] = layer2_meta["pitch"]
    playback_meta["soundscape_id"] = effective_soundscape if layer3_active else "none"
    playback_meta["soundscape_volume"] = effective_volume if layer3_active else 0.0
    mode_key, mode_label = _describe_layer_mode(layer2_active, layer3_active)
    playback_meta["audio_layers"] = {
        "mode": mode_key,
        "label": mode_label,
        "layer1_dry_voice": {
            "enabled": True,
            "voice_id": canonical_vid,
            "emotion": resolved_emotion,
            "dry_filename": dry_stem_filename,
            "dry_audio_url": f"/static/output/{dry_stem_filename}" if dry_stem_filename else "",
        },
        "layer2_pitch_speed": layer2_meta,
        "layer3_ambient_mix": {
            "enabled": layer3_active,
            "skipped": not layer3_active,
            "soundscape_id": effective_soundscape if layer3_active else "none",
            "volume_pct": effective_volume if layer3_active else 0.0,
            "auto_duck": effective_duck,
        },
    }

    print(
        f"[AUDIO] voice={voice_key} | actor={actual_voice} | engine={effective_engine_log} | emotion={emotion_key} ({emotion_intensity}) | "
        f"final_rate={overall_prosody.rate_str} | final_pitch={overall_prosody.pitch_str} | "
        f"vol={overall_prosody.vol_str} | post_gain={overall_prosody.post_gain:+.1f}dB | "
        f"bgm={effective_soundscape or 'none'}@{effective_volume:.0f}% | sr=44100Hz | phonetic_ms={phonetic_ms:.2f}"
    )

    # Ensure clean intro/outro room silence on final exported track
    final_audio = AudioSegment.silent(duration=100, frame_rate=44100) + final_audio + AudioSegment.silent(duration=250, frame_rate=44100)

    # Export MP3 to unique /static/output/<uuid>.mp3 and purge stale renders (> 60 minutes)
    final_audio.export(str(output_path), format="mp3", bitrate="192k")
    cleanup_stale_exports(OUTPUT_STATIC_DIR, max_age_seconds=3600)
    cleanup_stale_exports(EXPORTS_DIR, max_age_seconds=3600)

    duration_sec = round(len(final_audio) / 1000.0, 2)
    file_size = output_path.stat().st_size

    if len(_SYNTH_AUDIO_CACHE) >= 64:
        oldest_key = next(iter(_SYNTH_AUDIO_CACHE), None)
        if oldest_key:
            _SYNTH_AUDIO_CACHE.pop(oldest_key, None)
    _SYNTH_AUDIO_CACHE[cache_key] = (output_path, duration_sec, file_size, dict(playback_meta))

    return output_path, duration_sec, file_size, playback_meta
