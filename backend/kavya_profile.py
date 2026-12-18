"""
Mehfil Voice Studio - Kavya (काव्या) Clear Indian Soprano Voice Tone Profile
============================================================================
Single-timbre native Hindi soprano voice tone only:
  - Immutable single-timbre actor lock:
    `hi-IN-KavyaNeural` -> `hi-IN-AartiNeural` -> `hi-IN-SwaraNeural`
    (strictly excludes `en-IN-*` and `Multilingual` actors so timbre never flips)
  - Soprano prosody: `base_pitch=+3Hz`, `base_rate=-5%`, `base_volume=+2%`,
    expressive couplet contour (`Line 1 +2Hz lift -> +5Hz` / `Line 2 -1Hz drop -> +2Hz`),
    with per-poem pitch-preserving cadence equalization (`atempo` + 190ms max internal breath)
  - Waqfa & decay: `650 ms` inter-line / `1400 ms` inter-couplet pauses, `95 ms` room tail
  - Mastering chain: standardized 44.1 kHz mono PCM -> `-16.0 LUFS` pre-EQ normalization
    -> silky soprano EQ (`highpass=f=115,equalizer=f=220:t=q:w=1.2:g=-1.5,
       equalizer=f=3200:t=q:w=1.3:g=2.2,treble=g=3.0:f=6200,alimiter=limit=0.92`)
    + `+0.2 dB` post-norm gain
"""

from __future__ import annotations

import io
import re
import subprocess
import unicodedata
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

from pydub import AudioSegment

DEFAULT_KAVYA_MEHFIL_ID = "kavya-mehfil-poetess"

ACTOR_PRIORITY_CHAIN: Tuple[str, ...] = (
    "hi-IN-KavyaNeural",
    "hi-IN-AartiNeural",
    "hi-IN-SwaraNeural",
)

FORBIDDEN_SPEAKER_ACTORS: Tuple[str, ...] = ("en-IN-VeenaNeural",)

KAVYA_SOPRANO_EQ: str = (
    "highpass=f=115,"
    "equalizer=f=220:t=q:w=1.2:g=-1.5,"
    "equalizer=f=3200:t=q:w=1.3:g=2.2,"
    "treble=g=3.0:f=6200,"
    "alimiter=limit=0.92"
)
# Backward-compatible alias for downstream callers
KAVYA_MEHFIL_VELVET_EQ: str = KAVYA_SOPRANO_EQ

# No custom KAVYA_TALAFFUZ_MAP word overrides — keep voice tone only
KAVYA_TALAFFUZ_MAP: Dict[str, str] = {}

_BARE_TO_NUQTA_PREMAP: Dict[str, str] = {}

# Preserve decomposed nuqta sequences cleanly on normalization without turning base+nukta
# into anything inconsistent inside regex boundaries.
_PRECOMPOSED_NUQTA_CANON = {
    "\u0958": "\u0915\u093c",  # क़
    "\u0959": "\u0916\u093c",  # ख़
    "\u095a": "\u0917\u093c",  # ग़
    "\u095b": "\u091c\u093c",  # ज़
    "\u095c": "\u0921\u093c",  # ड़
    "\u095d": "\u0922\u093c",  # ढ़
    "\u095e": "\u092b\u093c",  # फ़
    "\u095f": "\u092f\u093c",  # य़
}

_DEV_WORD_CHAR_RE = re.compile(r"[\w\u0900-\u097F\u0600-\u06FF]")
_HAS_LATIN_RE = re.compile(r"[A-Za-z]")
_HAS_URDU_RE = re.compile(r"[\u0600-\u06FF]")
_HAS_DEV_RE = re.compile(r"[\u0900-\u097F]")


@dataclass(frozen=True)
class KavyaVoiceProfile:
    voice_id: str = DEFAULT_KAVYA_MEHFIL_ID
    display_name: str = "Kavya (काव्या)"
    actor_priority: Tuple[str, ...] = ACTOR_PRIORITY_CHAIN
    forbidden_actors: Tuple[str, ...] = FORBIDDEN_SPEAKER_ACTORS
    base_rate: int = -5
    base_pitch: int = 3
    base_volume: int = 2
    misra_ula_pitch_lift: int = 2
    misra_sani_pitch_drop: int = -1
    inter_line_pause_ms: int = 650
    inter_couplet_pause_ms: int = 1400
    room_tail_preserve_ms: int = 95
    target_lufs: float = -16.0
    velvet_eq_filter: str = KAVYA_SOPRANO_EQ
    post_eq_gain_db: float = 0.2
    sample_rate_hz: int = 44100
    channels: int = 1

    @property
    def soprano_eq_filter(self) -> str:
        return self.velvet_eq_filter

    @property
    def base_rate_str(self) -> str:
        return f"{int(self.base_rate):+d}%"

    @property
    def base_pitch_str(self) -> str:
        return f"{int(self.base_pitch):+d}Hz"

    @property
    def base_volume_str(self) -> str:
        return f"{int(self.base_volume):+d}%"

    def rate_for_override(self, speed_override: Optional[float] = None) -> Tuple[int, str]:
        slider_delta = 0
        if speed_override is not None:
            slider_delta = int(round((float(speed_override) - 1.0) * 100.0))
        val = max(-35, min(20, int(self.base_rate) + slider_delta))
        return val, f"{val:+d}%"

    def pitch_for_misra(
        self,
        *,
        is_misra_e_sani: bool,
        pitch_override: Optional[int] = None,
    ) -> Tuple[int, str]:
        delta = self.misra_sani_pitch_drop if is_misra_e_sani else self.misra_ula_pitch_lift
        extra = int(pitch_override) if pitch_override is not None else 0
        val = max(-14, min(10, int(self.base_pitch) + int(delta) + extra))
        return val, f"{val:+d}Hz"


KAVYA_PROFILE = KavyaVoiceProfile()


def _normalize_nfc_preserve_nuqta(text: str) -> str:
    if not text:
        return ""
    cleaned = unicodedata.normalize("NFC", text)
    cleaned = re.sub(r"[\u200b\ufeff\u200e\u200f]", "", cleaned)
    cleaned = re.sub(r"\u093c+", "\u093c", cleaned)
    return cleaned


def _canon_for_lookup(text: str) -> str:
    nfc = _normalize_nfc_preserve_nuqta(text)
    for pre, decomp in _PRECOMPOSED_NUQTA_CANON.items():
        nfc = nfc.replace(pre, decomp)
    return nfc


def is_kavya_mehfil_voice(voice_or_meta: Any) -> bool:
    """
    Identifies the dedicated `kavya-mehfil-poetess` Mehfil Poetess profile strictly.
    Leaves `veena-kavya` untouched on its locked Signature Studio baseline.
    """
    if isinstance(voice_or_meta, dict):
        vid = str(voice_or_meta.get("id") or voice_or_meta.get("voice_id") or "").strip().lower()
    else:
        vid = str(voice_or_meta or "").strip().lower()
    return vid in ("kavya-mehfil-poetess", "kavya-mehfil", "kavya_mehfil_poetess")


KAVYA_LOCKED_VOICE_IDS = frozenset({
    "veena-kavya",
    "kavya",
    "kavya_clone_clean",
    "kavya-clone-clean",
    "kavya-mehfil-poetess",
    "kavya-mehfil",
    "kavya_mehfil_poetess",
    "hi-in-kavyaneural",
    "hi-in-kavyamultilingualneural",
    "en-in-veenaneural",
})


def is_owner_locked_kavya_voice(voice_or_meta: Any) -> bool:
    """
    Returns True when a voice identifier or metadata dictionary resolves to any
    Kavya persona/model (`veena-kavya`, `kavya_clone_clean`, `kavya-mehfil-poetess`,
    or aliases) so it stays locked strictly to the owner's Instagram account.
    """
    if not voice_or_meta:
        return False
    if isinstance(voice_or_meta, dict):
        candidates = (
            voice_or_meta.get("id"),
            voice_or_meta.get("voice_id"),
            voice_or_meta.get("slug"),
        )
        for cand in candidates:
            low_cand = str(cand or "").strip().lower()
            if low_cand in KAVYA_LOCKED_VOICE_IDS or low_cand.startswith(("kavya_clone", "kavya-clone")):
                return True
        eng = str(voice_or_meta.get("engine") or "").strip().lower()
        synth = str(voice_or_meta.get("synthesis_voice_id") or "").strip().lower()
        comp = str(voice_or_meta.get("compiler") or "").strip().lower()
        if eng == "local_veena" and synth == "kavya":
            return True
        if synth in ("kavya", "hi-in-kavyaneural", "hi-in-kavyamultilingualneural", "en-in-veenaneural"):
            return True
        if comp == "hi_in_kavya_mehfil":
            return True
        return False
    clean = str(voice_or_meta or "").strip().lower()
    return clean in KAVYA_LOCKED_VOICE_IDS or clean.startswith(("kavya_clone", "kavya-clone"))


def _is_forbidden_kavya_actor(actor_name: str, profile: KavyaVoiceProfile = KAVYA_PROFILE) -> bool:
    low = str(actor_name or "").strip().lower()
    if not low:
        return True
    if low.startswith("en-in") or "multilingual" in low:
        return True
    forbidden = {a.strip().lower() for a in profile.forbidden_actors}
    return low in forbidden


def resolve_kavya_single_actor(
    available_voices: Optional[Iterable[str]] = None,
    profile: KavyaVoiceProfile = KAVYA_PROFILE,
) -> str:
    """
    Locks Kavya onto a single-timbre native Hindi soprano actor:
      hi-IN-KavyaNeural -> hi-IN-AartiNeural -> hi-IN-SwaraNeural
    Strictly excludes `en-IN-*` and `Multilingual` actors to prevent mid-line flipping.
    """
    if available_voices is not None:
        avail_set = {
            str(v).strip()
            for v in available_voices
            if str(v).strip() and not _is_forbidden_kavya_actor(str(v), profile)
        }
        for candidate in profile.actor_priority:
            if candidate in avail_set and not _is_forbidden_kavya_actor(candidate, profile):
                return candidate
    # Default verified live Edge-TTS native Hindi actor when upstream omits Kavya/Aarti
    for fallback_pref in ("hi-IN-SwaraNeural", "hi-IN-KavyaNeural", "hi-IN-AartiNeural"):
        if not _is_forbidden_kavya_actor(fallback_pref, profile):
            return fallback_pref
    return "hi-IN-SwaraNeural"


def _boundary_replace(text: str, mapping: Dict[str, str]) -> Tuple[str, List[Dict[str, str]]]:
    if not text or not mapping:
        return text, []

    canon_text = _canon_for_lookup(text)
    canon_map = {_canon_for_lookup(k): _normalize_nfc_preserve_nuqta(v) for k, v in mapping.items()}
    keys = sorted(canon_map.keys(), key=len, reverse=True)
    pattern = re.compile(
        r"(?<![\w\u0900-\u097F\u0600-\u06FF])(?:"
        + "|".join(re.escape(k) for k in keys)
        + r")(?![\w\u0900-\u097F\u0600-\u06FF])"
    )
    applied: List[Dict[str, str]] = []

    def _sub(match: re.Match[str]) -> str:
        orig = match.group(0)
        repl = canon_map.get(orig, orig)
        if repl != orig:
            applied.append({"original": orig, "spoken": repl, "category": "kavya_talaffuz"})
        return repl

    out = pattern.sub(_sub, canon_text)
    return _normalize_nfc_preserve_nuqta(out), applied


def apply_kavya_talaffuz(text: str) -> str:
    """
    Preserves NFC Unicode and nuqta codepoints cleanly without overriding words.
    """
    return _normalize_nfc_preserve_nuqta(text or "")


def _ensure_hindi_devanagari_preserving_commas(text: str, *, apply_talaffuz: bool = True) -> str:
    """
    Ensures input poetry (whether Devanagari, Urdu Nastaliq, or Hinglish) is converted cleanly
    to NFC Devanagari for Kavya's single-timbre native Hindi actor so no line ever triggers
    a mid-sentence switch to English/Urdu speakers. Commas remain intact inside every misra.
    """
    clean = _normalize_nfc_preserve_nuqta(text)
    if not clean:
        return ""

    if _HAS_LATIN_RE.search(clean) or _HAS_URDU_RE.search(clean):
        try:
            from backend.services.script_converter import convert_script

            res = convert_script(clean, target_mode="hindi", apply_memory_check=False)
            converted = _normalize_nfc_preserve_nuqta(str(res.get("converted_text") or clean))
            if _HAS_DEV_RE.search(converted):
                clean = converted
        except Exception:
            pass

    if _HAS_LATIN_RE.search(clean):
        try:
            from backend.inference_preprocessor import map_hinglish_to_dotted_devanagari

            clean = _normalize_nfc_preserve_nuqta(
                map_hinglish_to_dotted_devanagari(clean, allow_single_word=True)
            )
        except Exception:
            pass

    return apply_kavya_talaffuz(clean) if apply_talaffuz else clean


def _soften_short_midline_comma_for_tts(text: str) -> str:
    """
    Edge-TTS adds ~450-550ms silence + excessive word prolongation right before short
    opening commas (e.g. 'फिसल जाए, तो...'). Soften only commas after <= 3-word
    opening clauses when sending to TTS while preserving display/caption text intact.
    Trailing end-of-line commas (misra-e-ula upward inflection) are never touched.
    """
    s = (text or "").strip()
    if not s or "," not in s:
        return s
    m = re.match(r"^([^,]{1,22}),\s+(.+)$", s)
    if m and len(m.group(1).split()) <= 3 and len(m.group(2).split()) >= 3:
        return f"{m.group(1)} {m.group(2)}"
    return s


def count_hindi_spoken_syllables(text: str) -> int:
    """Estimates spoken Devanagari syllable (akshar) count for cadence equalization."""
    clean = re.sub(r"[^\u0900-\u097F]", "", text or "")
    if not clean:
        return max(1, len(re.findall(r"[A-Za-z0-9\u0600-\u06FF]+", text or "")))
    chars = list(clean)
    count = 0
    for idx, ch in enumerate(chars):
        if "\u0904" <= ch <= "\u0914":
            count += 1
        elif ("\u0915" <= ch <= "\u0939") or ("\u0958" <= ch <= "\u095f"):
            nxt = chars[idx + 1] if idx + 1 < len(chars) else ""
            if nxt == "\u093c" and idx + 2 < len(chars):
                nxt = chars[idx + 2]
            if nxt != "\u094d":
                count += 1
    return max(1, count)


def smooth_internal_speech_gaps(
    segment: AudioSegment,
    *,
    max_gap_ms: int = 190,
    min_silence_len: int = 70,
    silence_thresh: int = -45,
) -> AudioSegment:
    """
    Compresses oversized mid-line pauses (like sudden >400ms comma stalls) cleanly down
    to `max_gap_ms` while preserving natural onset/decay tails with smooth fades.
    """
    if len(segment) < 300:
        return segment
    from pydub.silence import detect_nonsilent

    sr = segment.frame_rate or 44100
    ch = segment.channels or 1
    nonsilent = detect_nonsilent(segment, min_silence_len=min_silence_len, silence_thresh=silence_thresh)
    if len(nonsilent) <= 1:
        return segment

    out = segment[: nonsilent[0][1]]
    prev_end = nonsilent[0][1]
    for st, en in nonsilent[1:]:
        gap = st - prev_end
        chunk = segment[st:en]
        if gap > max_gap_ms:
            lead = min(75, gap // 2)
            tail = min(65, gap // 2)
            mid_dur = max(25, max_gap_ms - lead - tail)
            pre_tail = segment[prev_end : prev_end + lead].fade_out(min(25, lead)) if lead > 0 else AudioSegment.empty()
            post_head = segment[st - tail : st].fade_in(min(20, tail)) if tail > 0 else AudioSegment.empty()
            mid_sil = AudioSegment.silent(duration=mid_dur, frame_rate=sr).set_channels(ch)
            out = out + pre_tail + mid_sil + post_head + chunk
        else:
            out = out + segment[prev_end:en]
        prev_end = en

    if prev_end < len(segment):
        out = out + segment[prev_end:]
    return out


def equalize_kavya_segments_cadence(
    phrase_items: List[Tuple[AudioSegment, str]],
    *,
    speed_multiplier: float = 1.0,
    base_target_sps: float = 6.35,
    max_internal_gap_ms: int = 190,
) -> List[AudioSegment]:
    """
    Smooths fast/slow speaking-rate swings across Kavya's lines without changing pitch:
      1. Compresses oversized internal mid-line gaps (>190ms) to avoid choppy stalls.
      2. Measures each line's active speech rate (syllables/sec excluding silences).
      3. Uses pitch-preserving FFmpeg `atempo` (clamped safely to [0.84, 1.15]) so
         rushed lines (~7.5 syl/s) and sluggish lines (~6.0 syl/s) converge calmly.
    """
    if not phrase_items:
        return []
    import statistics
    from pydub.silence import detect_nonsilent

    smoothed: List[Tuple[AudioSegment, str, int, float]] = []
    valid_rates: List[float] = []

    for seg, txt in phrase_items:
        clean_seg = smooth_internal_speech_gaps(seg, max_gap_ms=max_internal_gap_ms)
        syl = count_hindi_spoken_syllables(txt)
        ns = detect_nonsilent(clean_seg, min_silence_len=70, silence_thresh=-45)
        speech_ms = sum(e - s for s, e in ns) if ns else len(clean_seg)
        sps = (syl / max(0.25, speech_ms / 1000.0)) if speech_ms >= 250 else 0.0
        smoothed.append((clean_seg, txt, syl, sps))
        if syl >= 4 and len(clean_seg) >= 350 and 2.5 <= sps <= 14.0:
            valid_rates.append(sps)

    if not valid_rates:
        return [item[0] for item in smoothed]

    safe_mult = max(0.80, min(1.30, float(speed_multiplier or 1.0)))
    anchor_sps = base_target_sps * safe_mult
    poem_med = statistics.median(valid_rates)
    target_sps = max(5.8 * safe_mult, min(6.6 * safe_mult, 0.5 * poem_med + 0.5 * anchor_sps))

    out_segments: List[AudioSegment] = []
    for clean_seg, _txt, syl, sps in smoothed:
        if syl < 4 or len(clean_seg) < 350 or not (2.5 <= sps <= 14.0):
            out_segments.append(clean_seg)
            continue
        ratio = target_sps / sps
        if abs(ratio - 1.0) < 0.025:
            out_segments.append(clean_seg)
            continue
        clamped_ratio = max(0.84, min(1.15, ratio))
        stretched = _run_ffmpeg_pcm_pipe(
            clean_seg,
            f"atempo={clamped_ratio:.3f}",
            sample_rate_hz=KAVYA_PROFILE.sample_rate_hz,
            channels=KAVYA_PROFILE.channels,
        )
        out_segments.append(stretched if stretched is not None else clean_seg)

    return out_segments


def build_kavya_recitation_plan(
    text: str,
    profile: KavyaVoiceProfile = KAVYA_PROFILE,
    *,
    speed_override: Optional[float] = None,
    pitch_override: Optional[int] = None,
    available_voices: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """
    Builds Kavya's Clear Indian Soprano voice-tone recitation plan:
      - Keeps every misra intact across commas (zero comma splitting)
      - Keeps user words unmodified (no custom KAVYA_TALAFFUZ_MAP word overrides)
      - Locks single actor from hi-IN-KavyaNeural -> hi-IN-AartiNeural -> hi-IN-SwaraNeural
      - Assigns couplet pitch contour: ula (+3 + 2 = +5Hz) vs sani (+3 - 1 = +2Hz)
      - Sets -5% base rate, +2% base volume, 650ms inter-line / 1400ms inter-couplet pauses, 95ms tail preserve
      - Specifies 44100 Hz mono PCM -> -16.0 LUFS pre-EQ loudnorm -> soprano EQ + +0.2 dB
    """
    actor = resolve_kavya_single_actor(available_voices=available_voices, profile=profile)
    normalized_text = _normalize_nfc_preserve_nuqta(text or "")

    raw_stanzas = [s.strip() for s in normalized_text.split("\n\n") if s.strip()]
    if not raw_stanzas:
        flat = [ln.strip() for ln in normalized_text.splitlines() if ln.strip()]
        stanzas = [flat[i : i + 2] for i in range(0, len(flat), 2)]
    else:
        stanzas = []
        for st in raw_stanzas:
            st_lines = [ln.strip() for ln in st.splitlines() if ln.strip()]
            if len(st_lines) <= 2:
                if st_lines:
                    stanzas.append(st_lines)
            else:
                for i in range(0, len(st_lines), 2):
                    stanzas.append(st_lines[i : i + 2])

    rate_val, rate_str = profile.rate_for_override(speed_override)
    units: List[Dict[str, Any]] = []
    spoken_lines: List[str] = []
    talaffuz_fixes: List[Dict[str, str]] = []
    misra_counter = 1
    total_stanzas = len(stanzas)

    for s_idx, stanza_lines in enumerate(stanzas):
        n_lines = len(stanza_lines)
        for l_idx, raw_line in enumerate(stanza_lines):
            # Convert script if needed while keeping words & commas intact inside every misra
            spoken_line = _ensure_hindi_devanagari_preserving_commas(raw_line, apply_talaffuz=False)

            if not spoken_line.strip():
                continue

            is_sani = (misra_counter % 2 == 0) if n_lines == 1 else (l_idx % 2 == 1)
            pitch_val, pitch_str = profile.pitch_for_misra(
                is_misra_e_sani=is_sani,
                pitch_override=pitch_override,
            )

            spoken_lines.append(spoken_line)
            units.append(
                {
                    "type": "phrase",
                    "text": spoken_line,
                    "tts_text": _soften_short_midline_comma_for_tts(spoken_line),
                    "raw_text": raw_line,
                    "actor": actor,
                    "locale": "hi-IN",
                    "misra_num": misra_counter,
                    "line_index": l_idx,
                    "stanza_index": s_idx,
                    "total_stanzas": total_stanzas,
                    "is_misra_e_sani": is_sani,
                    "is_last_line_in_stanza": l_idx == (n_lines - 1),
                    "rate": rate_val,
                    "rate_str": rate_str,
                    "pitch": pitch_val,
                    "pitch_str": pitch_str,
                    "volume": profile.base_volume,
                    "volume_str": profile.base_volume_str,
                    "keep_tail_ms": profile.room_tail_preserve_ms,
                }
            )
            misra_counter += 1

            if l_idx < n_lines - 1:
                units.append(
                    {
                        "type": "pause",
                        "pause_type": "misra",
                        "duration_ms": profile.inter_line_pause_ms,
                        "preserve_flow_duration": True,
                    }
                )

        if s_idx < total_stanzas - 1:
            units.append(
                {
                    "type": "pause",
                    "pause_type": "sher",
                    "duration_ms": profile.inter_couplet_pause_ms,
                    "preserve_flow_duration": True,
                }
            )

    return {
        "voice_id": profile.voice_id,
        "display_name": profile.display_name,
        "actor": actor,
        "actor_priority": list(profile.actor_priority),
        "forbidden_actors": list(profile.forbidden_actors),
        "commas_preserved": True,
        "single_timbre_locked": True,
        "base_rate": rate_val,
        "rate_str": rate_str,
        "base_pitch": profile.base_pitch,
        "base_volume": profile.base_volume,
        "volume_str": profile.base_volume_str,
        "ula_pitch_hz": profile.base_pitch + profile.misra_ula_pitch_lift + int(pitch_override or 0),
        "sani_pitch_hz": profile.base_pitch + profile.misra_sani_pitch_drop + int(pitch_override or 0),
        "inter_line_pause_ms": profile.inter_line_pause_ms,
        "inter_couplet_pause_ms": profile.inter_couplet_pause_ms,
        "room_tail_preserve_ms": profile.room_tail_preserve_ms,
        "target_lufs": profile.target_lufs,
        "soprano_eq_filter": profile.velvet_eq_filter,
        "velvet_eq_filter": profile.velvet_eq_filter,
        "post_eq_gain_db": profile.post_eq_gain_db,
        "sample_rate_hz": profile.sample_rate_hz,
        "channels": profile.channels,
        "spoken_script": "\n".join(spoken_lines),
        "talaffuz_fixes": talaffuz_fixes,
        "units": units,
        "phrase_count": sum(1 for u in units if u.get("type") == "phrase"),
        "stanza_count": total_stanzas,
    }


def standardize_kavya_pcm(
    segment: AudioSegment,
    profile: KavyaVoiceProfile = KAVYA_PROFILE,
) -> AudioSegment:
    """Standardizes audio to 44100 Hz mono 16-bit PCM."""
    return (
        segment.set_frame_rate(profile.sample_rate_hz)
        .set_channels(profile.channels)
        .set_sample_width(2)
    )


def _run_ffmpeg_pcm_pipe(
    segment: AudioSegment,
    filter_chain: str,
    *,
    sample_rate_hz: int = 44100,
    channels: int = 1,
) -> Optional[AudioSegment]:
    if not filter_chain or len(segment) < 120:
        return segment
    from backend.config import FFMPEG_PATH

    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    try:
        buf = io.BytesIO()
        segment.export(buf, format="wav")
        proc = subprocess.Popen(
            [
                ffmpeg_bin,
                "-y",
                "-f", "wav",
                "-i", "pipe:0",
                "-af", filter_chain,
                "-ar", str(sample_rate_hz),
                "-ac", str(channels),
                "-c:a", "pcm_s16le",
                "-f", "wav",
                "pipe:1",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        out_bytes, err = proc.communicate(input=buf.getvalue())
        if proc.returncode == 0 and len(out_bytes) > 200:
            return AudioSegment.from_file(io.BytesIO(out_bytes), format="wav")
        print(f"[KAVYA-MEHFIL-WARN] FFmpeg pipeline fallback (rc={proc.returncode}): {err.decode('utf-8', errors='ignore')[:180]}")
    except Exception as exc:
        print(f"[KAVYA-MEHFIL-WARN] FFmpeg pipe error: {exc}")
    return None


def apply_kavya_mehfil_mastering(
    segment: AudioSegment,
    profile: KavyaVoiceProfile = KAVYA_PROFILE,
    emotion_key: str = "neutral",
    intensity_key: str = "balanced",
) -> AudioSegment:
    """
    Applies Kavya's Clear Indian Soprano mastering chain:
      1. Standardize to 44100 Hz mono PCM
      2. EBU R128 loudness normalization to -16.0 LUFS FIRST
      3. Silky top-end soprano EQ (`highpass=f=115,equalizer=f=220:t=q:w=1.2:g=-1.5,
         equalizer=f=3200:t=q:w=1.3:g=2.2,treble=g=3.0:f=6200`) + post-norm gain `+0.2 dB`
         + transparent `alimiter=limit=0.92`
    """
    pcm = standardize_kavya_pcm(segment, profile=profile)
    if len(pcm) < 120:
        return pcm

    normed = _run_ffmpeg_pcm_pipe(
        pcm,
        f"loudnorm=I={profile.target_lufs:.1f}:TP=-1.5:LRA=11",
        sample_rate_hz=profile.sample_rate_hz,
        channels=profile.channels,
    )
    staged = normed if normed is not None else pcm

    eq_base = re.sub(r",?\s*alimiter=[^,]+$", "", profile.velvet_eq_filter).strip(",")
    eq_chain_parts = [eq_base]
    resolved_emotion = str(emotion_key or "neutral").strip().lower()
    if resolved_emotion != "neutral":
        from backend.emotion_engine import (
            EMOTION_INTENSITY_SCALES,
            get_emotion_ffmpeg_profile,
            get_emotion_profile,
            resolve_emotion_key,
        )
        resolved_emotion = resolve_emotion_key(resolved_emotion)
        emotion_filter = get_emotion_ffmpeg_profile(resolved_emotion)
        if emotion_filter:
            eq_chain_parts.append(emotion_filter)
        emotion_prof = get_emotion_profile(resolved_emotion)
        intensity_scale = EMOTION_INTENSITY_SCALES.get((intensity_key or "balanced").strip().lower(), 1.0)
        emotion_gain = float(emotion_prof.get("post_gain", 0.0)) * intensity_scale
    else:
        emotion_gain = 0.0
    total_gain = profile.post_eq_gain_db + emotion_gain
    if abs(total_gain) > 0.05:
        eq_chain_parts.append(f"volume={total_gain:+.2f}dB")
    eq_chain_parts.append("alimiter=limit=0.92")
    eq_chain = ",".join(part for part in eq_chain_parts if part)
    mastered = _run_ffmpeg_pcm_pipe(
        staged,
        eq_chain,
        sample_rate_hz=profile.sample_rate_hz,
        channels=profile.channels,
    )
    if mastered is not None:
        return standardize_kavya_pcm(mastered, profile=profile)
    return staged + float(profile.post_eq_gain_db)


if __name__ == "__main__":
    p = KAVYA_PROFILE
    assert p.voice_id == "kavya-mehfil-poetess"
    assert p.actor_priority == ("hi-IN-KavyaNeural", "hi-IN-AartiNeural", "hi-IN-SwaraNeural")
    assert p.base_rate == -5 and p.base_rate_str == "-5%"
    assert p.base_pitch == 3 and p.base_pitch_str == "+3Hz"
    assert p.base_volume == 2 and p.base_volume_str == "+2%"
    assert p.misra_ula_pitch_lift == 2
    assert p.misra_sani_pitch_drop == -1
    assert p.inter_line_pause_ms == 650
    assert p.inter_couplet_pause_ms == 1400
    assert p.room_tail_preserve_ms == 95
    assert p.target_lufs == -16.0
    assert p.post_eq_gain_db == 0.2
    assert KAVYA_TALAFFUZ_MAP == {}
    assert p.soprano_eq_filter == (
        "highpass=f=115,equalizer=f=220:t=q:w=1.2:g=-1.5,"
        "equalizer=f=3200:t=q:w=1.3:g=2.2,treble=g=3.0:f=6200,alimiter=limit=0.92"
    )

    assert resolve_kavya_single_actor(["en-IN-VeenaNeural", "hi-IN-KavyaMultilingualNeural", "hi-IN-AartiNeural", "hi-IN-SwaraNeural"]) == "hi-IN-AartiNeural"
    assert resolve_kavya_single_actor(["hi-IN-SwaraNeural", "hi-IN-AartiNeural"]) == "hi-IN-AartiNeural"
    assert resolve_kavya_single_actor(["hi-IN-KavyaNeural", "hi-IN-AartiNeural"]) == "hi-IN-KavyaNeural"
    assert resolve_kavya_single_actor(["en-IN-VeenaNeural", "hi-IN-SwaraMultilingualNeural"]) == "hi-IN-SwaraNeural"

    VIDEO_1_POEM = (
        "गुज़ारिशों से कहाँ वक़्त हाथ आता है,\n"
        "फिसल जाए तो बस राख ही छोड़ जाता है।\n\n"
        "यादों की परछाइयाँ बस रह जाती हैं,\n"
        "जो बीत गया, वो पल फिर कहाँ आता है?\n\n"
        "जुनून-ए-जवानी में जो खोए रहते हैं,\n"
        "उनका ज़िक्र भी महफ़िलों में नहीं आता है।\n\n"
        "आज के वक़्त की नब्ज़ जो समझता है,\n"
        "कल वो ही तारीख़ बनाता है।\n\n"
        "सजदा करो रब को या मोहताज की ख़िदमत,\n"
        "सुकून दोनों में एक ही पाया जाता है।\n\n"
        "बदल कर देखा ख़ुद को जब मैंने,\n"
        "एहसास अंदर का वही नज़र आता है।"
    )
    plan = build_kavya_recitation_plan(VIDEO_1_POEM, available_voices=["hi-IN-SwaraNeural"])
    assert plan["phrase_count"] == 12, f"Expected 12 intact misras (no comma split), got {plan['phrase_count']}"
    assert plan["stanza_count"] == 6
    assert plan["actor"] == "hi-IN-SwaraNeural"
    assert plan["talaffuz_fixes"] == []
    phrase_units = [u for u in plan["units"] if u["type"] == "phrase"]
    assert len({u["actor"] for u in phrase_units}) == 1
    assert "जो बीत गया, वो पल फिर कहाँ आता है?" in phrase_units[3]["text"]
    assert phrase_units[0]["rate_str"] == "-5%"
    assert phrase_units[0]["volume_str"] == "+2%"
    assert phrase_units[0]["pitch_str"] == "+5Hz"
    assert phrase_units[1]["pitch_str"] == "+2Hz"
    assert _soften_short_midline_comma_for_tts("फिसल जाए, तो बस राख ही छोड़ जाता है।") == "फिसल जाए तो बस राख ही छोड़ जाता है।"
    assert _soften_short_midline_comma_for_tts("गुज़ारिशों से कहाँ वक़्त हाथ आता है,") == "गुज़ारिशों से कहाँ वक़्त हाथ आता है,"
    for untouched_tok in ("वक़्त", "महफ़िलों", "नब्ज़", "तारीख़", "मोहताज", "ख़िदमत", "एहसास"):
        assert untouched_tok in plan["spoken_script"], f"Word unexpectedly mutated: {untouched_tok}"
    pauses = [u for u in plan["units"] if u["type"] == "pause"]
    assert sum(1 for x in pauses if x["duration_ms"] == 650) == 6
    assert sum(1 for x in pauses if x["duration_ms"] == 1400) == 5

    print("[KAVYA-PROFILE] All Clear Indian Soprano voice-tone-only assertions PASSED!")
