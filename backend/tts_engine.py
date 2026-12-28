import io
import logging
import re
import html
import math
import time
import uuid
import array
import base64
import asyncio
import tempfile
import subprocess
import unicodedata
import weakref
from pathlib import Path
from typing import Optional, Tuple, Dict, Any, List, Sequence
import httpx
import requests
import edge_tts
from pydub import AudioSegment
from pydub.silence import detect_nonsilent
from pydub.effects import normalize
from backend.services.security_logger import redact_sensitive_text

_tts_log = logging.getLogger("mehfil.tts_engine")

from backend.config import (
    FFMPEG_PATH,
    EXPORTS_DIR,
    OUTPUT_STATIC_DIR,
)

OUTPUT_STATIC_DIR.mkdir(parents=True, exist_ok=True)
from backend.emotion_engine import (
    clamp_neural_safe_zone,
    compute_emotion_prosody,
    get_emotion_acoustic_profile,
    resolve_emotion_key,
    shape_line_for_recitation_method,
)
from backend.audio_mixer import apply_warm_mehfil_acoustics
from backend.soundscapes import mix_voice_with_soundscape
from backend.processor import format_edge_prosody
from backend.voice_registry import resolve_voice_info
from backend.rhythmic_learner import (
    DEFAULT_VOICE_PROFILE,
    get_voice_learned_profile,
    analyze_poetic_rhythm,
    update_learned_profile_success,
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


def get_azure_speech_credentials(*, force_refresh: bool = False) -> Tuple[str, str]:
    """Reads live Azure AI Speech credentials dynamically (`Vault -> Env -> Default`)."""
    from backend.services.owner_settings_vault import get_runtime_tts_config

    cfg = get_runtime_tts_config(force_refresh=force_refresh)
    key = str(cfg.get("azure_speech_key") or "").strip()
    region = str(cfg.get("azure_speech_region") or "centralindia").strip() or "centralindia"
    return key, region


def is_azure_speech_available() -> bool:
    key, region = get_azure_speech_credentials()
    return bool(key and region)


class CloudProviderFailover(RuntimeError):
    """Raised internally when a cloud TTS tier hits a quota cap, network error, or non-200 status."""

    def __init__(self, provider: str, reason: str, status_code: Optional[int] = None):
        super().__init__(reason)
        self.provider = provider
        self.reason = reason
        self.status_code = status_code


GOOGLE_TTS_ENDPOINT = "https://texttospeech.googleapis.com/v1/text:synthesize"
_CLOUD_HTTP_TIMEOUT = httpx.Timeout(connect=3.0, read=7.0, write=5.0, pool=3.0)
_CLOUD_FAILOVER_STATUSES = {400, 401, 402, 403, 429, 500, 502, 503}


def resolve_active_primary_cloud_engine(
    estimated_chars: int = 100,
    *,
    engine_override: Optional[str] = None,
    is_owner: bool = False,
) -> str:
    """
    Phase 1 router: defaults ALL recitations to `$0 edge-tts` first.
    Paid cloud engines (`google-chirp3-hd`, `azure-f0`) are used ONLY when an
    authenticated Owner explicitly requests an `engine_override` and quota allows.
    """
    req = str(engine_override or "").strip().lower()
    if not req or req in ("edge-tts", "edge_tts", "edge", "edge-tts-forced"):
        return "edge-tts"
    if not is_owner:
        return "edge-tts"

    from backend.quota_guard import can_spend

    n = max(1, int(estimated_chars or 100))
    if req in ("chirp3_hd", "google-chirp3-hd", "google", "chirp3"):
        if can_spend("google", n):
            return "google-chirp3-hd"
        return "edge-tts"
    if req in ("azure-f0", "azure", "azure_speech"):
        if can_spend("azure", n):
            return "azure-f0"
        return "edge-tts"
    return "edge-tts"


def compute_chirp3_speaking_rate(
    *,
    content_mode: str = "poem",
    style_hint: str = "",
    locale: str = "hi-IN",
    requested_speed: Optional[float] = None,
    pacing_preset: Optional[Dict[str, Any]] = None,
    pace_bias: str = "poetic",
) -> float:
    """
    Computes Chirp 3: HD's authentic poetic/narrative `speakingRate`:
      - `poem`: Hindi/Urdu in `[0.80, 0.85]` under Poetic (default `0.82`), English verse `[0.86, 0.89]` (`0.87`),
        with `slow_ghazal` (`-0.05`) / `brisk` (`+0.06`) clamped strictly inside `[0.75, 0.94]`.
      - `story`: natural narration `[0.92, 0.98]` (clamped `[0.88, 1.04]`).
    """
    from backend.voice_registry import normalize_studio_pace_bias

    cm = str(content_mode or "poem").strip().lower()
    hint = f"{style_hint} {(pacing_preset or {}).get('id', '')} {(pacing_preset or {}).get('name', '')}".strip().lower()
    loc_low = str(locale or "hi-IN").strip().lower()
    bias = normalize_studio_pace_bias(pace_bias)
    delta = -0.05 if bias == "slow_ghazal" else (0.06 if bias == "brisk" else 0.0)

    if cm == "story":
        lo, hi = 0.88, 1.04
        if any(k in hint for k in ("suspense", "slow", "noir")):
            base_rate = 0.93
        elif loc_low.startswith("en-") or any(k in hint for k in ("conversational", "fast", "bright", "crisp")):
            base_rate = 0.97
        else:
            base_rate = 0.95
    else:
        lo, hi = 0.75, 0.94
        if loc_low.startswith("en-"):
            if any(k in hint for k in ("ghalib", "slow", "dard", "deep", "melanch")):
                base_rate = 0.86
            elif any(k in hint for k in ("nazm", "crisp", "bright")):
                base_rate = 0.88
            else:
                base_rate = 0.87
        else:
            if any(k in hint for k in ("ghalib", "slow", "dard", "sufi", "deep", "melanch")):
                base_rate = 0.81
            elif any(k in hint for k in ("nazm", "crisp", "bright")):
                base_rate = 0.84
            elif any(k in hint for k in ("romantic", "midnight", "soft", "mehfil")):
                base_rate = 0.82
            else:
                base_rate = 0.82

    if requested_speed is not None:
        try:
            sp_val = float(requested_speed)
            if abs(sp_val - 0.96) > 0.01:
                base_rate = base_rate * (sp_val / 0.96)
        except Exception:
            pass
    return round(max(lo, min(hi, base_rate + delta)), 3)


def build_chirp_clean_text(full_script: str, units: Optional[Sequence[Dict[str, Any]]] = None) -> str:
    """
    Builds clean, natural UTF-8 text preserving stanza breaks (`\\n\\n`), punctuation, and lines.
    """
    raw = unicodedata.normalize("NFC", str(full_script or ""))
    raw = raw.replace("\u200b", "").replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    if not raw.strip() and units:
        lines: List[str] = []
        for u in units:
            if u.get("type") == "phrase":
                pt = str(u.get("text") or "").strip()
                if pt:
                    lines.append(pt)
            elif u.get("type") == "pause" and u.get("pause_type") in ("stanza", "scene_break", "sher"):
                if lines and lines[-1] != "":
                    lines.append("")
        raw = "\n".join(lines)
    cleaned_lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw.split("\n")]
    joined = "\n".join(cleaned_lines)
    joined = re.sub(r"\n{3,}", "\n\n", joined)
    return joined.strip()


def build_chirp_poetic_text(
    full_script: str,
    *,
    locale: str = "hi-IN",
    voice_id: str = "",
    lexicon_entries: Optional[List[Dict[str, Any]]] = None,
    poem_overrides: Optional[Any] = None,
    voice_meta: Optional[Dict[str, Any]] = None,
    units: Optional[Sequence[Dict[str, Any]]] = None,
    allow_urdu_ipa: bool = False,
) -> Tuple[str, Dict[str, str], List[Dict[str, str]]]:
    """Delegates to `backend.edge_tts_diction.build_chirp_poetic_text` (lazy zero-cold-start import)."""
    from backend.edge_tts_diction import build_chirp_poetic_text as _impl
    return _impl(
        full_script,
        locale=locale,
        voice_id=voice_id,
        lexicon_entries=lexicon_entries,
        poem_overrides=poem_overrides,
        voice_meta=voice_meta,
        units=list(units) if units is not None else None,
        allow_urdu_ipa=allow_urdu_ipa,
    )


def build_chirp3_ssml(
    clean_text: str,
    *,
    content_format: str = "poem",
    ipa_map: Optional[Dict[str, str]] = None,
    pace_bias: str = "poetic",
) -> str:
    """
    Builds ultra-lean synchronous Chirp 3: HD SSML (`<speak>`, `<break time="..."/>`,
    optional inline `<phoneme alphabet="ipa" ph="...">`).
    Zero bloated `<p>` or `<s>` tags; preserves story sentence flow.
    """
    from xml.sax.saxutils import escape as _xml_escape
    from backend.pronunciation_engine import INDIC_WORD_CHAR_CLASS, normalize_dashes_for_matching, normalize_indic_nfc
    from backend.services.phonetic_guard import sanitize_engine_ipa
    from backend.voice_registry import normalize_studio_pace_bias

    fmt = "story" if str(content_format or "").strip().lower() == "story" else "poem"
    bias = normalize_studio_pace_bias(pace_bias)
    if fmt == "poem":
        line_ms = 540 if bias == "slow_ghazal" else (360 if bias == "brisk" else 460)
        stanza_ms = 1120 if bias == "slow_ghazal" else (860 if bias == "brisk" else 980)
        ellipsis_ms = 380
    else:
        line_ms = 0
        stanza_ms = 900 if bias == "slow_ghazal" else (660 if bias == "brisk" else 760)
        ellipsis_ms = 400

    clean = build_chirp_clean_text(clean_text)
    if not clean:
        return "<speak></speak>"

    valid_ipa: Dict[str, str] = {}
    for k, v in (ipa_map or {}).items():
        ck = normalize_dashes_for_matching(normalize_indic_nfc(str(k or ""))).strip()
        cv = sanitize_engine_ipa(re.sub(r"[<>\r\n\"']", "", str(v or "")).strip().strip("/[] "), engine="google-chirp3-hd", allow_user_tilde=True)
        if ck and cv:
            valid_ipa[ck] = cv

    phoneme_re: Optional[re.Pattern] = None
    if valid_ipa:
        dash_alt = r"[-\u2010\u2011\u2012\u2013\u2014\u2015\u2212]"
        parts = [
            "".join(dash_alt if ch == "-" else re.escape(ch) for ch in pk)
            for pk in sorted(valid_ipa.keys(), key=len, reverse=True)
        ]
        phoneme_re = re.compile(rf"(?<![{INDIC_WORD_CHAR_CLASS}])(?:{'|'.join(parts)})(?![{INDIC_WORD_CHAR_CLASS}])")

    ellipsis_break = f'<break time="{ellipsis_ms}ms"/>'

    def _render_plain_span(span: str) -> str:
        chunks: List[str] = []
        last_e = 0
        for em in re.finditer(r"\s*(?:…|\.{3,})\s*", span):
            s_i, e_i = em.span()
            if s_i > last_e:
                chunks.append(_xml_escape(span[last_e:s_i]))
            chunks.append(ellipsis_break)
            last_e = e_i
        if last_e < len(span):
            chunks.append(_xml_escape(span[last_e:]))
        return "".join(chunks)

    def _render_line_ssml(line_txt: str) -> str:
        if phoneme_re is None:
            return _render_plain_span(line_txt)
        out_p: List[str] = []
        cur = 0
        for pm in phoneme_re.finditer(line_txt):
            st, en = pm.span()
            if st > cur:
                out_p.append(_render_plain_span(line_txt[cur:st]))
            tok = pm.group(0)
            ph_val = valid_ipa.get(normalize_dashes_for_matching(normalize_indic_nfc(tok)))
            if ph_val:
                attr_ph = _xml_escape(ph_val, {"\"": "&quot;", "'": "&apos;"})
                out_p.append(f'<phoneme alphabet="ipa" ph="{attr_ph}">{_xml_escape(tok)}</phoneme>')
            else:
                out_p.append(_xml_escape(tok))
            cur = en
        if cur < len(line_txt):
            out_p.append(_render_plain_span(line_txt[cur:]))
        return "".join(out_p)

    paragraphs = [p.strip() for p in re.split(r"\n{2,}", clean) if p.strip()]
    para_ssml: List[str] = []
    for para in paragraphs:
        if fmt == "story":
            joined_para = re.sub(r"[ \t]*\n[ \t]*", " ", para).strip()
            para_ssml.append(_render_line_ssml(joined_para))
        else:
            lines = [ln.strip() for ln in para.split("\n") if ln.strip()]
            line_joiner = f'<break time="{line_ms}ms"/>'
            para_ssml.append(line_joiner.join(_render_line_ssml(ln) for ln in lines))

    stanza_joiner = f'<break time="{stanza_ms}ms"/>'
    return f"<speak>{stanza_joiner.join(para_ssml)}</speak>"


def build_chirp3_markup(clean_text: str, *, content_format: str = "poem") -> str:
    """
    Fallback-1 Chirp 3: HD `input.markup` using ONLY Google's 3 documented pause tags:
    `[pause short]`, `[pause]`, `[pause long]` (NEVER invalid `[pause medium]`).
    """
    fmt = "story" if str(content_format or "").strip().lower() == "story" else "poem"
    clean = build_chirp_clean_text(clean_text)
    if not clean:
        return ""
    clean = re.sub(r"[ \t]*(?:…|\.{3,})[ \t]*", " [pause] ", clean)
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", clean) if p.strip()]
    if fmt == "story":
        body = "\n[pause long]\n".join(re.sub(r"[ \t]*\n[ \t]*", " ", p).strip() for p in paragraphs)
    else:
        body = "\n[pause long]\n".join(
            "\n[pause short]\n".join(ln.strip() for ln in p.split("\n") if ln.strip())
            for p in paragraphs
        )
    return "\n".join(re.sub(r"[ \t]+", " ", ln).strip() for ln in body.split("\n")).strip()


def master_clean_studio_hd_segment(
    segment: AudioSegment,
    *,
    target_rms_dbfs: float = -16.5,
    peak_ceiling_dbfs: float = -1.5,
    sample_rate: int = 48000,
) -> AudioSegment:
    """
    Headroom-safe pure linear gain normalization for Chirp 3: HD (`clean_hd_normalize_only`):
    zero pitch-shifting (`asetrate`), zero tempo-warping (`atempo`), zero multiband EQ coloration,
    and zero aggressive compressor/loudnorm pumping so native neural warmth stays intact.
    """
    sr = 48000 if int(sample_rate or 48000) >= 48000 else 44100
    clean = segment.set_frame_rate(sr).set_channels(1).set_sample_width(2)
    if len(clean) < 40:
        return clean
    cur_rms = float(clean.dBFS) if clean.dBFS != float("-inf") else -60.0
    cur_peak = float(clean.max_dBFS) if clean.max_dBFS != float("-inf") else -60.0
    if cur_rms <= -55.0:
        return clean
    needed_gain = float(target_rms_dbfs) - cur_rms
    max_safe_gain = float(peak_ceiling_dbfs) - cur_peak
    safe_gain = max(-12.0, min(12.0, min(needed_gain, max_safe_gain)))
    if abs(safe_gain) >= 0.25:
        clean = clean.apply_gain(safe_gain)
    return clean


def _decode_mp3_bytes_to_48k_pcm_seg(audio_bytes: bytes) -> AudioSegment:
    """
    Decodes uncompressed LINEAR16 WAV/PCM (or MP3 fallback) bytes inside
    `tempfile.TemporaryDirectory()` directly into canonical 48 kHz mono 16-bit PCM (zero `ffprobe`).
    """
    if not audio_bytes or len(audio_bytes) < 64:
        raise ValueError("Empty or corrupt audio bytes from cloud TTS provider")
    if audio_bytes[:4] == b"RIFF":
        try:
            wav_seg = AudioSegment.from_file(io.BytesIO(audio_bytes), format="wav")
            if len(wav_seg) >= 20:
                return wav_seg.set_frame_rate(48000).set_channels(1).set_sample_width(2)
        except Exception:
            pass
    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    ext = "wav" if audio_bytes[:4] == b"RIFF" else "mp3"
    with tempfile.TemporaryDirectory() as td:
        in_path = Path(td) / f"chunk.{ext}"
        out_path = Path(td) / "chunk_48k.wav"
        in_path.write_bytes(audio_bytes)
        cmd = [
            ffmpeg_bin, "-y",
            "-v", "error",
            "-i", str(in_path),
            "-ar", "48000",
            "-ac", "1",
            "-c:a", "pcm_s16le",
            str(out_path),
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=15)
            if proc.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 200:
                seg = AudioSegment.from_wav(str(out_path))
                if len(seg) >= 20:
                    return seg
        except Exception:
            pass
    # Safe in-memory fallback (e.g., synthetic mock WAV/MP3 bytes in tests)
    for fmt in ("wav", "mp3"):
        try:
            seg = AudioSegment.from_file(io.BytesIO(audio_bytes), format=fmt)
            if len(seg) >= 20:
                return seg.set_frame_rate(48000).set_channels(1).set_sample_width(2)
        except Exception:
            continue
    raise ValueError("Failed to decode cloud TTS audio payload")


def _join_48k_pcm_stanzas(segments: Sequence[AudioSegment], stanza_gap_ms: int = 500) -> AudioSegment:
    """Joins 48 kHz mono PCM chunks with 25 ms raised-cosine edge fades and stanza breath gaps."""
    out = AudioSegment.empty().set_frame_rate(48000).set_channels(1).set_sample_width(2)
    gap = _make_room_tone_segment(stanza_gap_ms, sample_rate=48000, channels=1) if stanza_gap_ms > 0 else None
    for idx, seg in enumerate(segments):
        norm = seg.set_frame_rate(48000).set_channels(1).set_sample_width(2)
        faded_pcm = _apply_edge_fades_pcm(norm.raw_data, sample_rate=48000, channels=1, fade_ms=25)
        faded_seg = norm._spawn(faded_pcm)
        if idx > 0 and gap is not None and len(gap) > 0:
            out = out + gap
        out = out + faded_seg
    return out


async def synthesize_google_chirp3_hd(
    *,
    text: str,
    voice_id: str,
    voice_meta: Optional[Dict[str, Any]] = None,
    speaking_rate: Optional[float] = None,
    content_mode: str = "poem",
    style_hint: str = "",
    pacing_preset: Optional[Dict[str, Any]] = None,
    lexicon_entries: Optional[List[Dict[str, Any]]] = None,
    include_curated_defaults: bool = False,
    poem_overrides: Optional[Any] = None,
    pace_bias: str = "poetic",
    telemetry_out: Optional[Dict[str, Any]] = None,
    api_key: Optional[str] = None,
    allow_quota_debit: bool = True,
) -> Tuple[AudioSegment, List[Dict[str, str]], str]:
    """
    Synthesizes poem/story stanzas in full context via Google Cloud TTS Chirp 3: HD (`X-Goog-Api-Key`):
      - Structural Firewall: requires explicit `api_key` resolved by `credential_resolver.py`
        (NEVER reads Owner Vault or `os.getenv` fallback inside the synthesizer).
      - Applies Chirp-safe orthography only (`build_chirp_poetic_text`: nuqta fixes, izafat/wao-e-atf,
        safe अह->एह glides, Urdu spacing; strictly excludes Edge-TTS `ज़ख़म`/`वक़त`/`guh-zul`/`ग़ ज़ल` hacks)
      - Keeps entire poem/story inside 1 coherent request whenever SSML UTF-8 <= 4,800 bytes
      - Requests uncompressed `LINEAR16` with calibrated poetic/narrative `speakingRate` and NO `pitch`
      - 3-tier synchronous fallback on HTTP 400:
          1) Primary: ultra-lean `input.ssml` (`<speak>`, `<break time="..."/>`, `<phoneme>` — NO `customPronunciations`)
          2) Fallback 1: `input.markup` (`[pause short]`, `[pause]`, `[pause long]` — NEVER `[pause medium]`) + `customPronunciations` (`hi-IN`/`en-IN`)
          3) Fallback 2: clean punctuated `input.text`
      - Charges `quota_guard` ONLY after HTTP 200 with valid non-empty audio when `allow_quota_debit=True`.
    """
    del include_curated_defaults  # Chirp 3 uses Chirp-safe orthography, never curated Edge hacks
    from backend.processor import split_utf8_stanza_chunks
    from backend.pronunciation_engine import INDIC_WORD_CHAR_CLASS, normalize_indic_nfc
    from backend.quota_guard import can_spend, record_usage
    from backend.services.credential_resolver import scrub_secrets
    from backend.voice_registry import normalize_studio_pace_bias, resolve_cloud_voice_mapping

    clean_api_key = str(api_key or "").strip()
    if not clean_api_key:
        raise CloudProviderFailover("google-chirp3-hd", "Google Cloud TTS API key is not configured for caller")

    cmap = resolve_cloud_voice_mapping(voice_id, voice_meta)
    g_lang = cmap["google_language_code"]
    g_voice = cmap["google_voice_name"]
    cm_low = "story" if str(content_mode or "poem").strip().lower() == "story" else "poem"
    norm_pace = normalize_studio_pace_bias(pace_bias)

    plain_text, ipa_map, chirp_applied = build_chirp_poetic_text(
        text,
        locale=g_lang,
        voice_id=voice_id,
        lexicon_entries=lexicon_entries,
        poem_overrides=poem_overrides,
        voice_meta=voice_meta,
    )
    plain_text = (plain_text or build_chirp_clean_text(text) or "").strip()
    all_custom_prons = (
        [
            {
                "phrase": phr,
                "phoneticEncoding": "PHONETIC_ENCODING_IPA",
                "pronunciation": ph_val,
            }
            for phr, ph_val in list(ipa_map.items())[:50]
        ]
        if g_lang in ("hi-IN", "en-IN")
        else []
    )
    _bnd_left = rf"(?<![{INDIC_WORD_CHAR_CLASS}])"
    _bnd_right = rf"(?![{INDIC_WORD_CHAR_CLASS}])"

    # Keep entire piece in 1 single coherent Chirp API call whenever <= 4,400 plain bytes & <= 4,800 SSML bytes
    single_ssml = build_chirp3_ssml(plain_text, content_format=cm_low, ipa_map=ipa_map, pace_bias=norm_pace)
    if plain_text and len(plain_text.encode("utf-8")) <= 4400 and len(single_ssml.encode("utf-8")) <= 4800:
        chunks = [plain_text]
    else:
        chunks = split_utf8_stanza_chunks(plain_text, max_bytes=3200)
    if not chunks:
        raise CloudProviderFailover("google-chirp3-hd", "Empty text after clean normalization")

    total_chars = sum(len(c) for c in chunks)
    if allow_quota_debit and not can_spend("google", total_chars):
        raise CloudProviderFailover("google-chirp3-hd", "Monthly Google Chirp 3 character cap reached", status_code=429)

    if speaking_rate is not None:
        lo_r, hi_r = (0.88, 1.04) if cm_low == "story" else (0.75, 0.94)
        safe_rate = round(max(lo_r, min(hi_r, float(speaking_rate))), 3)
    else:
        safe_rate = compute_chirp3_speaking_rate(
            content_mode=cm_low,
            style_hint=style_hint,
            locale=g_lang,
            pacing_preset=pacing_preset,
            pace_bias=norm_pace,
        )
    headers = {
        "X-Goog-Api-Key": clean_api_key,
        "Content-Type": "application/json",
    }

    decoded_chunks: List[AudioSegment] = []
    billed_chars = 0
    last_input_mode = "ssml"
    async with httpx.AsyncClient(timeout=_CLOUD_HTTP_TIMEOUT) as client:
        for chunk_txt in chunks:
            norm_chunk = normalize_indic_nfc(chunk_txt)
            chunk_ipa: Dict[str, str] = {}
            chunk_custom: List[Dict[str, str]] = []
            if g_lang in ("hi-IN", "en-IN"):
                for cp in all_custom_prons:
                    phr = str(cp.get("phrase") or "")
                    if phr and re.search(rf"{_bnd_left}{re.escape(phr)}{_bnd_right}", norm_chunk):
                        chunk_ipa[phr] = str(cp["pronunciation"])
                        chunk_custom.append(cp)
                        if len(chunk_custom) >= 50:
                            break

            ssml_payload = build_chirp3_ssml(chunk_txt, content_format=cm_low, ipa_map=chunk_ipa, pace_bias=norm_pace)
            markup_payload = build_chirp3_markup(chunk_txt, content_format=cm_low)
            attempts: List[Tuple[str, Dict[str, Any]]] = [("ssml", {"ssml": ssml_payload})]
            markup_input: Dict[str, Any] = {"markup": markup_payload}
            if chunk_custom:
                markup_input["customPronunciations"] = {"pronunciations": chunk_custom}
            attempts.append(("markup", markup_input))
            attempts.append(("text", {"text": chunk_txt}))

            resp = None
            chunk_mode = "ssml"
            for mode_name, input_obj in attempts:
                chunk_mode = mode_name
                body: Dict[str, Any] = {
                    "input": input_obj,
                    "voice": {"languageCode": g_lang, "name": g_voice},
                    "audioConfig": {
                        "audioEncoding": "LINEAR16",
                        "sampleRateHertz": 24000,
                        "speakingRate": safe_rate,
                    },
                }
                try:
                    resp = await client.post(GOOGLE_TTS_ENDPOINT, headers=headers, json=body)
                except (httpx.TimeoutException, httpx.ConnectError) as net_exc:
                    raise CloudProviderFailover(
                        "google-chirp3-hd",
                        f"Google Chirp 3 network error: {scrub_secrets(net_exc, [clean_api_key])}",
                    )
                except Exception as exc:
                    raise CloudProviderFailover(
                        "google-chirp3-hd",
                        f"Google Chirp 3 request failed: {scrub_secrets(exc, [clean_api_key])}",
                    )
                if resp.status_code == 400 and mode_name != "text":
                    _tts_log.warning(
                        "Google Chirp 3 HTTP 400 on mode=%s (ipa_tokens=%d) — falling back (%s)",
                        mode_name,
                        len(chunk_ipa),
                        scrub_secrets((resp.text or "")[:120], [clean_api_key]),
                    )
                    continue
                break

            if resp is None or resp.status_code != 200:
                code = resp.status_code if resp is not None else None
                err_txt = scrub_secrets((resp.text if resp is not None else "")[:180], [clean_api_key])
                raise CloudProviderFailover(
                    "google-chirp3-hd",
                    f"Google Chirp 3 HTTP {code}: {err_txt}",
                    status_code=code,
                )

            try:
                audio_b64 = str((resp.json() or {}).get("audioContent") or "").strip()
                raw_audio_bytes = base64.b64decode(audio_b64) if audio_b64 else b""
                pcm_seg = _decode_mp3_bytes_to_48k_pcm_seg(raw_audio_bytes)
            except Exception as dec_exc:
                raise CloudProviderFailover(
                    "google-chirp3-hd",
                    f"Google Chirp 3 invalid audio payload: {scrub_secrets(dec_exc, [clean_api_key])}",
                )

            last_input_mode = chunk_mode
            # Charge strictly on verified HTTP 200 + valid non-empty audio (Owner only)
            if allow_quota_debit:
                record_usage("google", len(chunk_txt))
                billed_chars += len(chunk_txt)
            decoded_chunks.append(pcm_seg)

    if isinstance(telemetry_out, dict):
        telemetry_out["chars_billed"] = billed_chars
        telemetry_out["custom_pronunciations_count"] = len(all_custom_prons)
        telemetry_out["chirp_voice"] = g_voice
        telemetry_out["speaking_rate"] = safe_rate
        telemetry_out["chunk_count"] = len(chunks)
        telemetry_out["audio_encoding"] = "LINEAR16"
        telemetry_out["dsp_mode"] = "clean_hd_normalize_only"
        telemetry_out["spoken_text_sent"] = plain_text
        telemetry_out["chirp_input_mode"] = last_input_mode
        telemetry_out["studio_pace_bias"] = norm_pace
    joined = decoded_chunks[0] if len(decoded_chunks) == 1 else _join_48k_pcm_stanzas(decoded_chunks, stanza_gap_ms=420)
    cleaned = strip_dead_air_silence(joined, keep_tail_ms=115, silence_thresh=-54, keep_lead_ms=65)
    return cleaned, chirp_applied, g_voice


async def synthesize_azure_f0(
    *,
    text: str,
    voice_id: str,
    voice_meta: Optional[Dict[str, Any]] = None,
    rate_str: str = "+0%",
    pitch_str: str = "+0%",
    content_mode: str = "poem",
    ssml_style: Optional[str] = None,
    lexicon_entries: Optional[List[Dict[str, Any]]] = None,
    include_curated_defaults: bool = False,
    poem_overrides: Optional[Any] = None,
    telemetry_out: Optional[Dict[str, Any]] = None,
    api_key: Optional[str] = None,
    azure_region: Optional[str] = None,
    allow_quota_debit: bool = True,
) -> Tuple[AudioSegment, List[Dict[str, str]], str]:
    """
    Synthesizes poem/story text cleanly via Microsoft Azure AI Speech F0 SSML (`riff-24khz-16bit-mono-pcm`):
      - Structural Firewall: requires explicit `api_key` & allowlisted `azure_region`
        resolved by `credential_resolver.py` (never falls back to Owner Vault/env inside).
      - Preserves clean original wording (`preserve_clean_text=True`; never injects Edge-TTS respelling hacks)
      - Emits clean `<prosody rate="..." pitch="...">`, optional `<mstts:express-as style="empathetic">`
        on `hi-IN-SwaraNeural` / `en-IN-NeerjaNeural` (with automatic HTTP 400 fallback to plain `<prosody>`),
        format-aware `<break>` cadence, and inline `<phoneme alphabet="ipa">` across `hi-IN`/`ur-PK`/`ur-IN`/`en-IN`
      - Decodes to 48 kHz mono 16-bit PCM and charges `quota_guard` ONLY on HTTP 200 valid audio when `allow_quota_debit=True`.
    """
    del include_curated_defaults  # Azure F0 routes through build_chirp_poetic_text(..., allow_urdu_ipa=True)
    from backend.processor import split_utf8_stanza_chunks
    from backend.pronunciation_engine import INDIC_WORD_CHAR_CLASS, normalize_indic_nfc
    from backend.pronunciation_store import _build_azure_ipa_ssml
    from backend.quota_guard import can_spend, record_usage
    from backend.services.byok_vault import ALLOWED_AZURE_SPEECH_REGIONS, DEFAULT_AZURE_BYOK_REGION
    from backend.services.credential_resolver import scrub_secrets
    from backend.voice_registry import resolve_cloud_voice_mapping

    key = str(api_key or "").strip()
    region = str(azure_region or DEFAULT_AZURE_BYOK_REGION).strip().lower()
    if not key or not region:
        raise CloudProviderFailover("azure-f0", "Azure Speech API key/region not configured for caller")
    if region not in ALLOWED_AZURE_SPEECH_REGIONS:
        raise CloudProviderFailover("azure-f0", f"Invalid Azure Speech region '{region}'")

    cmap = resolve_cloud_voice_mapping(voice_id, voice_meta)
    az_voice = cmap["azure_voice_name"]
    az_loc = cmap["locale"] or ("ur-PK" if az_voice.startswith("ur-PK") else ("ur-IN" if az_voice.startswith("ur-") else ("en-IN" if az_voice.startswith("en-") else "hi-IN")))

    clean_in = build_chirp_clean_text(text)
    source_clean = clean_in or (text or "").strip()
    az_clean, az_ipa_map, az_rules = build_chirp_poetic_text(
        source_clean,
        locale=az_loc,
        voice_id=az_voice,
        lexicon_entries=lexicon_entries,
        poem_overrides=poem_overrides,
        voice_meta=voice_meta,
        allow_urdu_ipa=True,
    )
    az_clean = (az_clean or source_clean).strip()
    chunks = split_utf8_stanza_chunks(az_clean, max_bytes=2800)
    if not chunks:
        raise CloudProviderFailover("azure-f0", "Empty text for Azure synthesis")

    total_chars = sum(len(c) for c in chunks)
    if allow_quota_debit and not can_spend("azure", total_chars):
        raise CloudProviderFailover("azure-f0", "Monthly Azure F0 character cap reached", status_code=429)

    endpoint = f"https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
    headers = {
        "Ocp-Apim-Subscription-Key": key,
        "Content-Type": "application/ssml+xml",
        "X-Microsoft-OutputFormat": "riff-24khz-16bit-mono-pcm",
        "User-Agent": "MehfilVoiceStudio/1.0",
    }

    cm_low = str(content_mode or "poem").strip().lower()
    stanza_break = '<break time="750ms"/>' if cm_low == "story" else '<break time="850ms"/>'
    line_break = '<break time="380ms"/>' if cm_low == "story" else '<break time="450ms"/>'
    allow_empathetic = (
        str(ssml_style or "").strip().lower() == "empathetic"
        and az_voice in ("hi-IN-SwaraNeural", "en-IN-NeerjaNeural")
    )
    used_style: Optional[str] = "empathetic" if allow_empathetic else None

    _bnd_left = rf"(?<![{INDIC_WORD_CHAR_CLASS}])"
    _bnd_right = rf"(?![{INDIC_WORD_CHAR_CLASS}])"
    az_ipa_items = sorted(
        ((normalize_indic_nfc(k), str(v)) for k, v in (az_ipa_map or {}).items() if k and v),
        key=lambda kv: len(kv[0]),
        reverse=True,
    )
    decoded_chunks: List[AudioSegment] = []
    billed_chars = 0
    async with httpx.AsyncClient(timeout=_CLOUD_HTTP_TIMEOUT) as client:
        for chunk_txt in chunks:
            norm_chunk = normalize_indic_nfc(chunk_txt)
            chunk_ipa: Dict[str, str] = {}
            for phr, ph_val in az_ipa_items:
                if re.search(rf"{_bnd_left}{re.escape(phr)}{_bnd_right}", norm_chunk):
                    chunk_ipa[phr] = ph_val
            inner_with_ipa = _build_azure_ipa_ssml(norm_chunk, chunk_ipa)
            # Apply stanza and line breath breaks cleanly without touching inside XML tags
            inner_with_ipa = re.sub(r"[ \t]*\n\s*\n+[ \t]*", stanza_break, inner_with_ipa)
            inner_with_ipa = re.sub(r"[ \t]*\n+[ \t]*", line_break, inner_with_ipa)

            inner_plain_xml = _build_azure_ipa_ssml(norm_chunk, {})
            inner_plain_xml = re.sub(r"[ \t]*\n\s*\n+[ \t]*", stanza_break, inner_plain_xml)
            inner_plain_xml = re.sub(r"[ \t]*\n+[ \t]*", line_break, inner_plain_xml)

            ssml_variants: List[Tuple[bool, str, str]] = []
            if allow_empathetic:
                ssml_variants.append((True, "empathetic+ipa" if chunk_ipa else "empathetic", inner_with_ipa))
            ssml_variants.append((False, "prosody+ipa" if chunk_ipa else "prosody", inner_with_ipa))
            if chunk_ipa:
                ssml_variants.append((False, "plain_nfc", inner_plain_xml))

            resp = None
            for idx_var, (use_exp, var_label, body_inner) in enumerate(ssml_variants):
                prosody_xml = f"<prosody rate='{html.escape(rate_str, quote=True)}' pitch='{html.escape(pitch_str, quote=True)}'>{body_inner}</prosody>"
                if use_exp:
                    ns_attr = "xmlns='http://www.w3.org/2001/10/synthesis' xmlns:mstts='https://www.w3.org/2001/mstts'"
                    body_xml = f"<mstts:express-as style='empathetic'>{prosody_xml}</mstts:express-as>"
                else:
                    ns_attr = "xmlns='http://www.w3.org/2001/10/synthesis'"
                    body_xml = prosody_xml
                    if allow_empathetic:
                        used_style = None
                ssml_doc = (
                    f"<speak version='1.0' {ns_attr} xml:lang='{az_loc}'>"
                    f"<voice name='{az_voice}'>{body_xml}</voice></speak>"
                )
                try:
                    resp = await client.post(endpoint, headers=headers, content=ssml_doc.encode("utf-8"))
                except (httpx.TimeoutException, httpx.ConnectError) as net_exc:
                    raise CloudProviderFailover(
                        "azure-f0",
                        f"Azure F0 timeout/connection error: {redact_sensitive_text(net_exc)}",
                    )
                except Exception as exc:
                    raise CloudProviderFailover(
                        "azure-f0",
                        f"Azure F0 request failed: {scrub_secrets(exc, [key])}",
                    )
                if resp.status_code == 400 and idx_var < len(ssml_variants) - 1:
                    _tts_log.warning(
                        "Azure F0 HTTP 400 on variant=%s (ipa_tokens=%d) — falling back (%s)",
                        var_label,
                        len(chunk_ipa),
                        scrub_secrets((resp.text or "")[:120], [key]),
                    )
                    continue
                break

            if resp is None or resp.status_code != 200 or not resp.content:
                code = resp.status_code if resp is not None else None
                err_txt = scrub_secrets(((resp.text if resp is not None else "") or "")[:180], [key])
                raise CloudProviderFailover(
                    "azure-f0",
                    f"Azure F0 HTTP {code}: {err_txt}",
                    status_code=code,
                )

            try:
                pcm_seg = _decode_mp3_bytes_to_48k_pcm_seg(resp.content)
            except Exception as dec_exc:
                raise CloudProviderFailover(
                    "azure-f0",
                    f"Azure F0 invalid audio payload: {scrub_secrets(dec_exc, [key])}",
                )

            # Charge strictly on verified HTTP 200 + valid non-empty audio (Owner only)
            if allow_quota_debit:
                record_usage("azure", len(chunk_txt))
                billed_chars += len(chunk_txt)
            decoded_chunks.append(pcm_seg)

    if isinstance(telemetry_out, dict):
        telemetry_out["chars_billed"] = billed_chars
        telemetry_out["azure_voice"] = az_voice
        telemetry_out["ssml_rate"] = rate_str
        telemetry_out["ssml_pitch"] = pitch_str
        telemetry_out["ssml_style"] = used_style
        telemetry_out["chunk_count"] = len(chunks)
        telemetry_out["audio_encoding"] = "riff-24khz-16bit-mono-pcm"
        telemetry_out["dsp_mode"] = "clean_hd_normalize_only"
        telemetry_out["spoken_text_sent"] = az_clean

    joined = decoded_chunks[0] if len(decoded_chunks) == 1 else _join_48k_pcm_stanzas(decoded_chunks, stanza_gap_ms=420)
    cleaned = strip_dead_air_silence(joined, keep_tail_ms=115, silence_thresh=-54, keep_lead_ms=65)
    return cleaned, az_rules, az_voice


def synthesize_phrase_azure_tts(
    text: str,
    voice: str = "hi-IN-ArjunNeural",
    rate_str: str = "+0%",
    pitch_str: str = "+0Hz",
    volume_str: str = "+0%",
    ssml_body: Optional[str] = None,
    keep_tail_ms: int = 90,
    api_key: Optional[str] = None,
    azure_region: Optional[str] = None,
) -> AudioSegment:
    """
    Synthesizes a phrase using official Azure AI Speech REST TTS (e.g. Clipchamp Arjun
    hi-IN-ArjunNeural / en-IN-ArjunNeural). Requires explicit `api_key` and
    allowlisted `azure_region` (zero implicit env/vault fallback).
    """
    from backend.services.byok_vault import ALLOWED_AZURE_SPEECH_REGIONS, DEFAULT_AZURE_BYOK_REGION
    from backend.services.credential_resolver import scrub_secrets

    key = str(api_key or "").strip()
    region = str(azure_region or DEFAULT_AZURE_BYOK_REGION).strip().lower()
    if not key or not region or region not in ALLOWED_AZURE_SPEECH_REGIONS:
        raise ValueError("Azure Speech credentials (api_key + allowlisted azure_region) are not configured.")

    xml_lang = "en-IN" if str(voice).startswith("en-IN") else "hi-IN"
    escaped = ssml_body if ssml_body else html.escape(text or "")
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
    if resp.status_code != 200 or not resp.content:
        raise RuntimeError(f"Azure Speech TTS failed ({resp.status_code}) for {voice}: {scrub_secrets((resp.text or '')[:200], [key])}")

    raw_segment = standardize_pcm_44100_mono(resp.content, input_format="mp3")
    return strip_dead_air_silence(raw_segment, keep_tail_ms=keep_tail_ms, silence_thresh=-48)


def standardize_pcm_48000_mono(audio_input: Any, input_format: str = "mp3") -> AudioSegment:
    """
    Converts raw encoded audio bytes or AudioSegment directly into canonical
    48000 Hz 16-bit mono PCM WAV via FFmpeg before trimming, fades, or DSP.
    """
    if isinstance(audio_input, (bytes, bytearray)):
        if input_format == "mp3":
            try:
                return _decode_mp3_bytes_to_48k_pcm_seg(bytes(audio_input))
            except Exception:
                pass
        in_bytes = bytes(audio_input)
        fmt = input_format
    else:
        buf = io.BytesIO()
        audio_input.export(buf, format="wav")
        in_bytes = buf.getvalue()
        fmt = "wav"

    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    try:
        cmd = [
            ffmpeg_bin, "-y",
            "-f", fmt, "-i", "pipe:0",
            "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le",
            "-f", "wav", "pipe:1"
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            out_bytes, _ = proc.communicate(input=in_bytes, timeout=25)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            out_bytes = b""
        if proc.returncode == 0 and len(out_bytes) > 200:
            return AudioSegment.from_file(io.BytesIO(out_bytes), format="wav")
    except Exception:
        pass

    seg = AudioSegment.from_file(io.BytesIO(in_bytes), format=fmt)
    return seg.set_frame_rate(48000).set_channels(1).set_sample_width(2)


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
        try:
            out_bytes, err_bytes = proc.communicate(input=in_bytes, timeout=25)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            print("[TTS-ERROR] standardize_pcm_44100_mono ffmpeg timed out after 25s")
            out_bytes, err_bytes = b"", b"timeout"
        if proc.returncode == 0 and len(out_bytes) > 200:
            return AudioSegment.from_file(io.BytesIO(out_bytes), format="wav")
        print(f"[TTS-ERROR] standardize_pcm_44100_mono ffmpeg failed rc={proc.returncode}: {err_bytes.decode('utf-8', errors='ignore')[:200]}")
    except Exception as exc:
        print(f"[TTS-ERROR] standardize_pcm_44100_mono error: {exc}")

    seg = AudioSegment.from_file(io.BytesIO(in_bytes), format=fmt) if fmt != "wav" else AudioSegment.from_file(io.BytesIO(in_bytes), format="wav")
    return seg.set_frame_rate(44100).set_channels(1).set_sample_width(2)


def loudnorm_speech_to_lufs(
    segment: AudioSegment,
    target_lufs: float = -16.0,
    target_sample_rate: Optional[int] = None,
) -> AudioSegment:
    """
    Masters assembled speech to canonical -16.0 LUFS (-1.5 dBTP) mono PCM
    (48 kHz for cloud Chirp 3/Azure renders, 44.1 kHz for Edge-TTS)
    via FFmpeg EBU R128 loudnorm.
    """
    if len(segment) < 150:
        return segment
    out_sr = int(target_sample_rate or (48000 if int(getattr(segment, "frame_rate", 44100) or 44100) >= 48000 else 44100))
    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    try:
        buf = io.BytesIO()
        segment.export(buf, format="wav")
        cmd = [
            ffmpeg_bin, "-y",
            "-f", "wav", "-i", "pipe:0",
            "-af", f"loudnorm=I={target_lufs:.1f}:TP=-1.5:LRA=11",
            "-ar", str(out_sr), "-ac", "1", "-c:a", "pcm_s16le",
            "-f", "wav", "pipe:1"
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            out_bytes, err_bytes = proc.communicate(input=buf.getvalue(), timeout=25)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            print("[TTS-ERROR] loudnorm ffmpeg timed out after 25s; using headroom normalize fallback")
            return normalize(segment, headroom=0.8)
        if proc.returncode == 0 and len(out_bytes) > 200:
            return AudioSegment.from_file(io.BytesIO(out_bytes), format="wav")
        print(f"[TTS-ERROR] loudnorm ffmpeg failed rc={proc.returncode}: {err_bytes.decode('utf-8', errors='ignore')[:200]}")
    except Exception as exc:
        print(f"[TTS-ERROR] loudnorm_speech_to_lufs error: {exc}")
    return normalize(segment, headroom=0.8)


def apply_clean_atempo(segment: AudioSegment, speed_factor: float) -> AudioSegment:
    """Pure-FFmpeg pitch-preserving atempo adjustment (zero numpy/torch dependencies)."""
    if len(segment) < 120 or abs(speed_factor - 1.0) < 0.015:
        return segment
    safe_tempo = max(0.75, min(1.35, float(speed_factor)))
    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    target_sr = int(getattr(segment, "frame_rate", 44100) or 44100)
    target_sr = 48000 if target_sr >= 48000 else 44100
    try:
        buf = io.BytesIO()
        segment.export(buf, format="wav")
        cmd = [
            ffmpeg_bin, "-y",
            "-f", "wav", "-i", "pipe:0",
            "-af", f"atempo={safe_tempo:.3f}",
            "-ar", str(target_sr), "-ac", "1", "-c:a", "pcm_s16le",
            "-f", "wav", "pipe:1",
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            out_bytes, err_bytes = proc.communicate(input=buf.getvalue(), timeout=20)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            print("[TTS-WARN] atempo timed out; returning unscaled segment")
            return segment
        if proc.returncode == 0 and len(out_bytes) > 200:
            return AudioSegment.from_file(io.BytesIO(out_bytes), format="wav")
        print(f"[TTS-WARN] atempo fallback rc={proc.returncode}: {err_bytes.decode('utf-8', errors='ignore')[:160]}")
    except Exception as exc:
        print(f"[TTS-WARN] atempo error: {redact_sensitive_text(exc)}")
    return segment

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

def strip_dead_air_silence(
    segment: AudioSegment,
    keep_tail_ms: int = 115,
    silence_thresh: int = -54,
    keep_lead_ms: int = 65,
) -> AudioSegment:
    """
    Strips only true dead silence while strictly preserving breathing margins
    at the start (`keep_lead_ms >= 65ms`) and end (`keep_tail_ms >= 115ms`) so initial/closing Hindi/Urdu
    consonants (क़, ज़, फ़, ख, स, हैं) are never clipped.
    """
    if len(segment) <= 100:
        return segment
    try:
        eff_thresh = min(silence_thresh, -54) if keep_tail_ms >= 140 else silence_thresh
        eff_lead = max(65, min(95, int(keep_lead_ms)))
        ranges = detect_nonsilent(segment, min_silence_len=45 if keep_tail_ms >= 140 else 60, silence_thresh=eff_thresh)
        if ranges:
            start_ms = max(0, ranges[0][0] - eff_lead)
            end_ms = min(len(segment), ranges[-1][1] + keep_tail_ms)
            if end_ms > start_ms:
                trimmed = segment[start_ms:end_ms]
                fade_in_len = min(6, len(trimmed) // 10)
                fade_out_len = min(18, len(trimmed) // 5)
                if fade_in_len > 0 and fade_out_len > 0:
                    trimmed = trimmed.fade_in(fade_in_len).fade_out(fade_out_len)
                return trimmed
    except Exception:
        pass
    return segment

def _strip_edge_punct(tok: str) -> str:
    return re.sub(r'^[\s\u060c\u061b\u06d4.,!?;:"\'\-()]+|[\s\u060c\u061b\u06d4.,!?;:"\'\-()]+$', '', tok or '')


_SPOKEN_PIVOT_RE = re.compile(
    r"(?<![,،;:\-–—])\s+(पर|लेकिन|मगर|क्योंकि|कि|परंतु|जबकि|Magar|Lekin|Kyunki)(?=\s+)",
)


_INTRO_CLOSER_SUFFIX_RE = re.compile(
    r"(?P<body>.+?)(?:[।\.\!\?…\s]+)?(?P<cue>(?:यह\s+कलाम\s+सुनिए|ये\s+कलाम\s+सुनिए|یہ\s+کلام\s+سنیے|Yeh\s+kalam\s+suniye)[।\.\!\?\s]*)$",
    re.IGNORECASE,
)
_INTRO_CLOSER_EXACT_RE = re.compile(
    r"^\s*(?:यह\s+कलाम\s+सुनिए|ये\s+कलाम\s+सुनिए|یہ\s+کلام\s+سنیے|Yeh\s+kalam\s+suniye)[।\.\!\?\s]*$",
    re.IGNORECASE,
)


def _split_intro_closing_cue(clause_txt: str) -> Optional[Tuple[str, str]]:
    s = unicodedata.normalize("NFC", str(clause_txt or "").strip())
    m = _INTRO_CLOSER_SUFFIX_RE.match(s)
    if not m:
        return None
    body = m.group("body").strip()
    cue = m.group("cue").strip()
    if len(body.split()) < 3 or not cue:
        return None
    if not body.endswith(("।", "۔", ".", "!", "?", "…")):
        sep = "۔" if re.search(r"[\u0600-\u06FF]", body) else ("।" if re.search(r"[\u0900-\u097F]", body) else ".")
        body = body.rstrip(",،;:-— ") + sep
    return body, cue


def _is_intro_closing_cue(clause_txt: str) -> bool:
    return bool(_INTRO_CLOSER_EXACT_RE.match(unicodedata.normalize("NFC", str(clause_txt or "").strip())))


_FFMPEG_DEESSER_CACHE: Optional[bool] = None


def _ffmpeg_supports_deesser() -> bool:
    global _FFMPEG_DEESSER_CACHE
    if _FFMPEG_DEESSER_CACHE is not None:
        return _FFMPEG_DEESSER_CACHE
    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    try:
        out = subprocess.check_output([ffmpeg_bin, "-hide_banner", "-filters"], text=True, errors="ignore", timeout=6)
        _FFMPEG_DEESSER_CACHE = " deesser " in out
    except Exception:
        _FFMPEG_DEESSER_CACHE = False
    return _FFMPEG_DEESSER_CACHE


def build_crisp_warmth_dsp_chain(
    voice_meta: Optional[Dict[str, Any]] = None,
    *,
    is_voice1: bool = False,
    pitch_hz: int = 0,
    tts_engine: str = "",
    sample_rate: int = 44100,
) -> Tuple[str, str]:
    """
    Compiles the single-pass broadcast crispness, intimate warmth, sibilance guard,
    pitch-adaptive tonal balance, and transient leveling FFmpeg chain from
    `backend.processor.VOCAL_CRISPNESS_PROFILE`.
    For Google Chirp 3: HD (`tts_engine == "google-chirp3-hd"`) with `pitch_hz != 0`,
    applies a subtle natural micro-pitch shift (~0.18 semitones/Hz, max +/-1.08 st)
    via `asetrate/aresample/atempo` BEFORE EQ/limiter in the same single pass.
    Returns `(voice_family, ffmpeg_filter_chain)`.
    """
    from backend.processor import VOCAL_CRISPNESS_PROFILE, build_pitch_adaptive_eq_params

    gender = str((voice_meta or {}).get("gender") or "").strip().lower()
    is_female = gender == "female" or (
        gender != "male"
        and any(k in str((voice_meta or {}).get("id") or "").lower() for k in ("swara", "meera", "gul", "uzma", "ananya", "neerja", "kavya", "maitri", "vinaya", "female"))
    )
    family = "female_soprano" if is_female else "male_baritone"
    vp = build_pitch_adaptive_eq_params(
        family,
        pitch_hz=pitch_hz,
        voice_id=(voice_meta or {}).get("id"),
        voice_meta=voice_meta,
    )
    sib = VOCAL_CRISPNESS_PROFILE["sibilance"]
    dyn = VOCAL_CRISPNESS_PROFILE["dynamics"]
    sibilance_filter = sib["deesser_filter"] if _ffmpeg_supports_deesser() else sib["fallback_notch_filter"]

    micro_pitch_prefix = ""
    safe_pitch_hz = max(-6, min(6, int(round(float(pitch_hz or 0)))))
    if str(tts_engine or "").strip().lower() == "google-chirp3-hd" and safe_pitch_hz != 0:
        sr = 48000
        semitones = float(safe_pitch_hz) * 0.18
        ratio = 2.0 ** (semitones / 12.0)
        inv_ratio = 1.0 / ratio
        micro_pitch_prefix = f"aresample={sr},asetrate={sr}*{ratio:.6f},aresample={sr},atempo={inv_ratio:.6f},"

    chain = (
        f"{micro_pitch_prefix}"
        f"highpass=f={vp['highpass_hz']},"
        f"equalizer=f={vp['mud_hz']}:t=q:w={vp['mud_q']}:g={vp['mud_db']},"
        f"equalizer=f={vp['body_hz']}:t=q:w={vp['body_q']}:g={vp['body_db']},"
        f"equalizer=f={vp['presence_hz']}:t=q:w={vp['presence_q']}:g={vp['presence_db']},"
        f"treble=g={vp['air_db']}:f={vp['air_hz']},"
        f"{sibilance_filter},"
        f"acompressor=threshold={dyn['comp_threshold_db']}dB:ratio={dyn['comp_ratio']}:attack={dyn['comp_attack_ms']}:release={dyn['comp_release_ms']}:makeup={dyn['comp_makeup_db']}dB,"
        f"alimiter=limit={dyn['limiter_limit_linear']}:attack={dyn['limiter_attack_ms']}:release={dyn['limiter_release_ms']}:level=0"
    )
    return family, chain


def master_short_word_clip_mp3(
    segment: AudioSegment,
    *,
    voice_meta: Optional[Dict[str, Any]] = None,
    pitch_hz: int = 0,
    tts_engine: str = "",
    lead_ms: int = 220,
    tail_ms: int = 240,
    sample_rate: int = 48000,
    apply_eq: bool = True,
) -> Tuple[bytes, int, str]:
    """
    Lightweight single-pass FFmpeg filtergraph for isolated short-word / < 2.5s previews:
      - Generates `lead_ms` (220 ms) of -60 dBFS pink comfort noise (with 10 ms fade-in)
        so Bluetooth earbuds & OS DACs wake up cleanly before opening consonants.
      - Bypasses EBU R128 `loudnorm` (which requires >= 3s and pumps word attacks).
      - Applies presence clarity EQ + soft -2 dBFS peak limiter (`alimiter=limit=0.794:attack=3:release=40`).
      - Concatenates `[comfort_lead][trimmed_word][silent_tail]` and encodes 192k MP3 in ONE pass.
    Zero `ffprobe` calls; keeps `COLD_START_HEAVY` strictly `False`.
    """
    from backend.processor import build_pitch_adaptive_eq_params

    sr = 48000 if int(sample_rate or 48000) >= 48000 else 44100
    safe_lead_ms = max(0, int(lead_ms or 0))
    safe_tail_ms = max(0, int(tail_ms or 0))
    lead_s = safe_lead_ms / 1000.0
    tail_s = safe_tail_ms / 1000.0

    gender = str((voice_meta or {}).get("gender") or "").strip().lower()
    is_female = gender == "female" or (
        gender != "male"
        and any(k in str((voice_meta or {}).get("id") or "").lower() for k in ("swara", "meera", "gul", "uzma", "ananya", "neerja", "kavya", "maitri", "vinaya", "female"))
    )
    family = "female_soprano" if is_female else "male_baritone"
    vp = build_pitch_adaptive_eq_params(
        family,
        pitch_hz=pitch_hz,
        voice_id=(voice_meta or {}).get("id"),
        voice_meta=voice_meta,
    )

    micro_pitch_prefix = ""
    safe_pitch_hz = max(-6, min(6, int(round(float(pitch_hz or 0)))))
    if str(tts_engine or "").strip().lower() == "google-chirp3-hd" and safe_pitch_hz != 0:
        semitones = float(safe_pitch_hz) * 0.18
        ratio = 2.0 ** (semitones / 12.0)
        inv_ratio = 1.0 / ratio
        micro_pitch_prefix = f"aresample={sr},asetrate={sr}*{ratio:.6f},aresample={sr},atempo={inv_ratio:.6f},"

    if apply_eq:
        sp_chain = (
            f"{micro_pitch_prefix}"
            f"highpass=f={vp['highpass_hz']},"
            f"equalizer=f={vp['mud_hz']}:t=q:w={vp['mud_q']}:g={round(float(vp['mud_db']) * 0.8, 2)},"
            f"equalizer=f={vp['presence_hz']}:t=q:w={vp['presence_q']}:g={round(float(vp['presence_db']), 2)},"
            f"treble=g={round(max(0.8, float(vp['air_db'])), 2)}:f={vp['air_hz']},"
            "alimiter=limit=0.794:attack=3:release=40:level=0"
        )
    else:
        sp_chain = f"{micro_pitch_prefix}alimiter=limit=0.794:attack=3:release=40:level=0"

    fc_parts: List[str] = []
    concat_inputs: List[str] = []
    if safe_lead_ms > 0:
        # Pink noise amplitude 0.0028 produces ~-66 to -61 dBFS RMS after 48k MP3 encode (always > 0 and <= -50 dBFS)
        fc_parts.append(
            f"anoisesrc=color=pink:r={sr}:d={lead_s:.3f}:a=0.0028,"
            "aformat=sample_fmts=fltp:channel_layouts=mono,"
            "afade=t=in:st=0:d=0.010[lead]"
        )
        concat_inputs.append("[lead]")
    fc_parts.append(
        f"[0:a]aresample={sr},aformat=sample_fmts=fltp:channel_layouts=mono,{sp_chain}[sp]"
    )
    concat_inputs.append("[sp]")
    if safe_tail_ms > 0:
        fc_parts.append(
            f"anullsrc=r={sr}:cl=mono,atrim=duration={tail_s:.3f},"
            "aformat=sample_fmts=fltp:channel_layouts=mono[tail]"
        )
        concat_inputs.append("[tail]")
    fc_parts.append(f"{''.join(concat_inputs)}concat=n={len(concat_inputs)}:v=0:a=1[out]")
    filter_complex = ";".join(fc_parts)

    in_seg = segment.set_frame_rate(sr).set_channels(1).set_sample_width(2)
    est_dur_ms = int(safe_lead_ms + len(in_seg) + safe_tail_ms)
    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    try:
        in_buf = io.BytesIO()
        in_seg.export(in_buf, format="wav")
        cmd = [
            ffmpeg_bin,
            "-y",
            "-f", "wav",
            "-i", "pipe:0",
            "-filter_complex", filter_complex,
            "-map", "[out]",
            "-ar", str(sr),
            "-ac", "1",
            "-c:a", "libmp3lame",
            "-b:a", "192k",
            "-f", "mp3",
            "pipe:1",
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            out_bytes, err = proc.communicate(input=in_buf.getvalue(), timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            out_bytes, err = b"", b"timeout"
        if proc.returncode == 0 and len(out_bytes) > 200:
            return out_bytes, est_dur_ms, filter_complex
        print(f"[TTS-WARN] short-word DSP fallback rc={proc.returncode}: {err.decode('utf-8', errors='ignore')[:160]}")
    except Exception as exc:
        print(f"[TTS-WARN] short-word DSP skipped: {redact_sensitive_text(exc)}")

    # Pure-stdlib deterministic fallback preserving ~-63 dBFS wake-up floor if FFmpeg fails
    lead_seg = AudioSegment.empty().set_frame_rate(sr).set_channels(1).set_sample_width(2)
    if safe_lead_ms > 0:
        frames = max(1, int(round(sr * safe_lead_ms / 1000.0)))
        rng_val = 7861
        noise_arr = array.array("h")
        fade_frames = max(1, int(round(sr * 0.010)))
        for idx in range(frames):
            rng_val = (rng_val * 1664525 + 1013904223) & 0xFFFFFFFF
            sample = ((rng_val >> 16) % 35) - 17
            if idx < fade_frames:
                sample = int(round(sample * ((idx + 1) / fade_frames)))
            noise_arr.append(sample)
        lead_seg = in_seg._spawn(noise_arr.tobytes())
    tail_seg = AudioSegment.silent(duration=safe_tail_ms, frame_rate=sr).set_channels(1).set_sample_width(2)
    full_seg = lead_seg + in_seg + tail_seg
    mp3_buf = io.BytesIO()
    full_seg.export(mp3_buf, format="mp3", bitrate="192k")
    return mp3_buf.getvalue(), len(full_seg), filter_complex


def apply_universal_crisp_warmth_dsp(
    segment: AudioSegment,
    *,
    voice_meta: Optional[Dict[str, Any]] = None,
    is_voice1: bool = False,
    pitch_hz: int = 0,
    tts_engine: str = "",
    sample_rate: Optional[int] = None,
) -> Tuple[AudioSegment, str, str]:
    """
    Applies a single-pass studio crispness, warmth, pitch-adaptive tonal balance,
    and velvet dynamic-leveling chain BEFORE -16.0 LUFS normalization.
    Uses 48 kHz mono PCM for cloud Chirp 3 / Azure renders and 44.1 kHz for Edge-TTS.
    Returns `(processed_segment, voice_family, filter_chain)`.
    """
    eng_low = str(tts_engine or "").strip().lower()
    if eng_low in ("google-chirp3-hd", "azure-f0"):
        target_sr = 48000
    else:
        target_sr = int(
            sample_rate
            or (48000 if int(getattr(segment, "frame_rate", 44100) or 44100) >= 48000 else 44100)
        )
    family, filter_chain = build_crisp_warmth_dsp_chain(
        voice_meta,
        is_voice1=is_voice1,
        pitch_hz=pitch_hz,
        tts_engine=eng_low,
        sample_rate=target_sr,
    )
    if len(segment) < 120:
        return segment.set_frame_rate(target_sr).set_channels(1).set_sample_width(2), family, filter_chain

    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    try:
        in_seg = segment.set_frame_rate(target_sr).set_channels(1).set_sample_width(2)
        in_buf = io.BytesIO()
        in_seg.export(in_buf, format="wav")
        cmd = [
            ffmpeg_bin,
            "-y",
            "-f", "wav",
            "-i", "pipe:0",
            "-af", filter_chain,
            "-ar", str(target_sr),
            "-ac", "1",
            "-c:a", "pcm_s16le",
            "-f", "wav",
            "pipe:1",
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            out_bytes, err = proc.communicate(input=in_buf.getvalue(), timeout=25)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            print("[TTS-WARN] Crisp/warmth DSP timed out after 25s; returning dry segment.")
            return segment, family, filter_chain
        if proc.returncode == 0 and len(out_bytes) > 200:
            return AudioSegment.from_file(io.BytesIO(out_bytes), format="wav"), family, filter_chain
        print(f"[TTS-WARN] Crisp/warmth DSP returned rc={proc.returncode}: {err.decode('utf-8', errors='ignore')[:180]}")
    except Exception as exc:
        print(f"[TTS-WARN] Crisp/warmth DSP skipped: {exc}")
    return segment, family, filter_chain


def apply_voice1_storyteller_dsp(segment: AudioSegment, voice_meta: Optional[Dict[str, Any]] = None) -> AudioSegment:
    """Compatibility wrapper running the single-pass Voice 1 crisp storyteller chain once."""
    processed, _, _ = apply_universal_crisp_warmth_dsp(segment, voice_meta=voice_meta, is_voice1=True)
    return processed


def _generate_room_tone_pcm(
    duration_ms: int,
    sample_rate: int = 44100,
    channels: int = 1,
    target_dbfs: float = -58.0,
    seed: int = 786,
) -> bytes:
    """
    Emits clean zero-filled 16-bit PCM silence for pause gaps.
    Combined with 25 ms raised-cosine chunk fades, joins stay 100% click-free
    with a pure -inf dBFS background (zero synthetic hiss or compressor pumping).
    """
    dur = max(0, int(duration_ms or 0))
    sr = max(8000, int(sample_rate or 44100))
    ch = max(1, int(channels or 1))
    frames = int(round(sr * dur / 1000.0))
    if frames <= 0:
        return b""
    return b"\x00" * (frames * ch * 2)


def _make_room_tone_segment(
    duration_ms: int,
    sample_rate: int = 44100,
    channels: int = 1,
    target_dbfs: float = -58.0,
) -> AudioSegment:
    dur = max(0, int(duration_ms or 0))
    sr = max(8000, int(sample_rate or 44100))
    ch = max(1, int(channels or 1))
    if dur <= 0:
        return AudioSegment.empty().set_frame_rate(sr).set_channels(ch).set_sample_width(2)
    return AudioSegment.silent(duration=dur, frame_rate=sr).set_channels(ch).set_sample_width(2)


def _apply_edge_fades_pcm(
    pcm_bytes: bytes,
    sample_rate: int = 44100,
    channels: int = 1,
    fade_ms: int = 25,
) -> bytes:
    """
    Pure-Python stdlib raised-cosine edge fades (clamped <= 25% of short chunks)
    eliminating boundary clicks and pops across spliced speech chunks.
    """
    if not pcm_bytes:
        return b""
    ch = max(1, int(channels or 1))
    sr = max(8000, int(sample_rate or 44100))
    arr = array.array("h")
    arr.frombytes(pcm_bytes)
    total_frames = len(arr) // ch
    if total_frames < 8:
        return pcm_bytes

    req_frames = max(1, int(round(sr * max(1, int(fade_ms)) / 1000.0)))
    fade_frames = min(req_frames, max(1, total_frames // 4))
    inv_f = 1.0 / fade_frames

    for i in range(fade_frames):
        gain_in = 0.5 * (1.0 - math.cos(math.pi * (i + 0.5) * inv_f))
        gain_out = 0.5 * (1.0 + math.cos(math.pi * (i + 0.5) * inv_f))
        out_frame = total_frames - fade_frames + i
        in_base = i * ch
        out_base = out_frame * ch
        for c in range(ch):
            arr[in_base + c] = int(round(arr[in_base + c] * gain_in))
            if out_base + c != in_base + c:
                arr[out_base + c] = int(round(arr[out_base + c] * gain_out))
    return arr.tobytes()


def _apply_edge_fades_segment(seg: AudioSegment, fade_ms: int = 25, sample_rate: Optional[int] = None) -> AudioSegment:
    if len(seg) < 8:
        return seg
    sr = int(sample_rate or (48000 if int(getattr(seg, "frame_rate", 44100) or 44100) >= 48000 else 44100))
    norm_seg = seg.set_frame_rate(sr).set_channels(1).set_sample_width(2)
    faded_pcm = _apply_edge_fades_pcm(norm_seg.raw_data, sample_rate=sr, channels=1, fade_ms=fade_ms)
    return norm_seg._spawn(faded_pcm)


def _shape_spoken_punctuation(text: str, content_mode: str = "poem") -> str:
    """
    Spoken-only TTS punctuation shaper (never alters visible display text or Reel cards):
    - Normalizes Indic sentence endings (`।`) for crisp falling cadence on declarative lines.
    - Preserves `?` rising inflection and `!` emphasis.
    - Inserts subtle clause-breath commas before long-line pivots (> 9 words without commas).
    """
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if not s or str(content_mode or "").strip().lower() == "word":
        return s

    has_dev = bool(re.search(r"[\u0900-\u097F]", s))
    has_ur = bool(re.search(r"[\u0600-\u06FF]", s))

    # Collapse doubled Indic danda / purna viram into a single crisp ।
    s = re.sub(r"॥+", "।", s)
    s = re.sub(r"।{2,}", "।", s)

    # Normalize declarative ASCII period to Indic danda on pure Devanagari lines (preserving ...)
    if has_dev and not has_ur:
        s = re.sub(r"(?<!\.)\.(?!\.)\s*$", "।", s)
        s = re.sub(r"(?<!\.)\.(?!\.)\s+(?=[\u0900-\u097F])", "। ", s)

    # Subtle clause-breath comma before natural pivot words on long unpunctuated lines (> 9 words)
    words = s.split()
    has_mid_pause = bool(re.search(r"[,،;:\-–—]", s))
    if len(words) > 9 and not has_mid_pause:
        m_pivot = _SPOKEN_PIVOT_RE.search(s)
        if m_pivot and len(s[:m_pivot.start()].split()) >= 3 and len(s[m_pivot.end():].split()) >= 2:
            s = s[:m_pivot.start()] + ", " + m_pivot.group(1) + s[m_pivot.end():]

    return s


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


_EDGE_TTS_LOOP_SEMS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = weakref.WeakKeyDictionary()


def _get_edge_tts_semaphore() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    sem = _EDGE_TTS_LOOP_SEMS.get(loop)
    if sem is None:
        sem = asyncio.Semaphore(4)
        _EDGE_TTS_LOOP_SEMS[loop] = sem
    return sem


def _is_neutral_edge_prosody(pitch_str: Optional[str], volume_str: Optional[str] = "+0%") -> bool:
    p_norm = re.sub(r"[\s+Hzhz]", "", str(pitch_str or ""))
    v_norm = re.sub(r"[\s+%]", "", str(volume_str or ""))
    return p_norm in ("", "0", "-0") and v_norm in ("", "0", "-0")


async def _collect_edge_tts_stream(
    text: str,
    voice: str,
    rate_str: str,
    pitch_str: str,
    volume_str: str,
    want_wb: bool = False,
    max_retries: int = 4,
    per_try_timeout_s: float = 12.0,
    mode_timeouts: Optional[Dict[str, float]] = None,
    neutral_pitch: Optional[bool] = None,
    append_terminal_stop: bool = False,
    mode_out: Optional[Dict[str, Any]] = None,
    modes: Optional[Sequence[str]] = None,
) -> Tuple[bytearray, List[Dict[str, Any]]]:
    """Fetches MP3 audio bytes (and optional WordBoundary events) from Edge-TTS with resilient fallback."""
    from backend.edge_tts_diction import append_native_terminal_stop, sanitize_edge_tts_text

    safe_text = sanitize_edge_tts_text(text, voice)
    if not safe_text:
        safe_text = re.sub(r"\s+", " ", str(text or "")).strip()
    if append_terminal_stop:
        safe_text = append_native_terminal_stop(safe_text, voice=voice)

    _INDIC_HYPHEN_ADJ_RE = re.compile(
        r"(?:(?<=[\u0900-\u097F\u0600-\u06FF])[-–—]+|[-–—]+(?=[\u0900-\u097F\u0600-\u06FF]))"
    )

    last_err: Optional[Exception] = None
    sem = _get_edge_tts_semaphore()
    is_neutral = (
        bool(neutral_pitch)
        if neutral_pitch is not None
        else _is_neutral_edge_prosody(pitch_str, volume_str)
    )

    def _fmt_exc(exc_obj: Optional[Exception]) -> str:
        if exc_obj is None:
            return "NoAudioReceived"
        txt_e = str(exc_obj).strip()
        return f"{type(exc_obj).__name__}: {txt_e}" if txt_e else type(exc_obj).__name__

    async def _run_comm(mode: str = "full", candidate_text: str = "") -> Tuple[bytearray, List[Dict[str, Any]]]:
        txt_to_send = candidate_text or safe_text
        kwargs: Dict[str, Any] = {"text": txt_to_send, "voice": voice}
        if mode == "rate_only":
            kwargs.update({"rate": rate_str})
        elif mode == "full":
            kwargs.update({"rate": rate_str, "pitch": pitch_str, "volume": volume_str})
        elif mode == "rate_pitch":
            kwargs.update({"rate": rate_str, "pitch": pitch_str})
        if want_wb:
            kwargs["boundary"] = "WordBoundary"
        async with sem:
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

    modes_order = tuple(modes) if modes else (("rate_only", "bare") if is_neutral else ("full", "rate_pitch", "bare"))
    indic_hyphen_fallback = re.sub(r"\s+", " ", _INDIC_HYPHEN_ADJ_RE.sub(" ", safe_text)).strip()
    has_indic_hyphen = bool(indic_hyphen_fallback and indic_hyphen_fallback != safe_text)
    used_hyphen_fallback = False

    total_attempts = max(2, int(max_retries or 1)) if has_indic_hyphen else max(1, int(max_retries or 1))
    cur_text = safe_text
    for attempt in range(total_attempts):
        for mode in modes_order:
            if not is_neutral and mode == "bare" and attempt < 1 and total_attempts > 1:
                continue
            try:
                t_lim = float((mode_timeouts or {}).get(mode, per_try_timeout_s))
                buf, wbs = await asyncio.wait_for(_run_comm(mode=mode, candidate_text=cur_text), timeout=t_lim)
                if buf and len(buf) > 0:
                    if isinstance(mode_out, dict):
                        mode_out["mode"] = mode
                        mode_out["rate_applied"] = "0%" if mode == "bare" else (rate_str or "0%")
                        mode_out["tts_spoken"] = cur_text
                    return buf, wbs
                last_err = RuntimeError("NoAudioReceived: 0-byte audio stream")
            except Exception as e:
                last_err = e
                print(f"[TTS-ERROR] edge-tts attempt={attempt+1} mode={mode} voice={voice}: {_fmt_exc(e)}")
        if attempt + 1 < total_attempts:
            await asyncio.sleep(0.35)
            if has_indic_hyphen and not used_hyphen_fallback:
                cur_text = indic_hyphen_fallback
                used_hyphen_fallback = True

    raise RuntimeError(
        f"Edge-TTS failed to synthesize line '{safe_text[:30]}...' with voice '{voice}': {_fmt_exc(last_err)}"
    )


async def _synth_single_edge_phrase_48k(
    text: str,
    voice: str,
    rate_str: str,
    pitch_str: str,
    safe_volume_str: str,
    source_text: Optional[str],
    keep_tail_ms: int,
    max_retries: int,
    per_try_timeout_s: float = 12.0,
    mode_timeouts: Optional[Dict[str, float]] = None,
    neutral_pitch: Optional[bool] = None,
    append_terminal_stop: bool = False,
    mode_out: Optional[Dict[str, Any]] = None,
) -> AudioSegment:
    donor_text, khul_plan = _plan_urdu_khul_replacements(text, source_text, voice)
    if khul_plan and donor_text != text:
        (t_bytes, t_wbs), (d_bytes, d_wbs) = await asyncio.gather(
            _collect_edge_tts_stream(
                text, voice, rate_str, pitch_str, safe_volume_str,
                want_wb=True, max_retries=max_retries, per_try_timeout_s=per_try_timeout_s,
                mode_timeouts=mode_timeouts, neutral_pitch=neutral_pitch,
                append_terminal_stop=append_terminal_stop, mode_out=mode_out,
            ),
            _collect_edge_tts_stream(
                donor_text, voice, rate_str, pitch_str, safe_volume_str,
                want_wb=True, max_retries=max_retries, per_try_timeout_s=per_try_timeout_s,
                mode_timeouts=mode_timeouts, neutral_pitch=neutral_pitch,
                append_terminal_stop=append_terminal_stop,
            ),
        )
        target_pcm = standardize_pcm_48000_mono(t_bytes, input_format="mp3")
        donor_pcm = standardize_pcm_48000_mono(d_bytes, input_format="mp3")

        spliced = _splice_khul_onsets_pcm(target_pcm, donor_pcm, t_wbs, d_wbs, khul_plan)
        if spliced is not None:
            return strip_dead_air_silence(spliced, keep_tail_ms=keep_tail_ms, silence_thresh=-48)
        return strip_dead_air_silence(target_pcm, keep_tail_ms=keep_tail_ms, silence_thresh=-48)

    audio_bytes, _ = await _collect_edge_tts_stream(
        text, voice, rate_str, pitch_str, safe_volume_str,
        want_wb=False, max_retries=max_retries, per_try_timeout_s=per_try_timeout_s,
        mode_timeouts=mode_timeouts, neutral_pitch=neutral_pitch,
        append_terminal_stop=append_terminal_stop, mode_out=mode_out,
    )
    raw_segment = standardize_pcm_48000_mono(audio_bytes, input_format="mp3")
    return strip_dead_air_silence(raw_segment, keep_tail_ms=keep_tail_ms, silence_thresh=-48)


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
    keep_tail_ms: int = 90,
    per_try_timeout_s: float = 12.0,
    mode_timeouts: Optional[Dict[str, float]] = None,
    neutral_pitch: Optional[bool] = None,
    append_terminal_stop: bool = False,
    mode_out: Optional[Dict[str, Any]] = None,
) -> AudioSegment:
    """
    Safe-Zone Pure Neural Synthesis (48 kHz mono PCM):
    1. Enforces hard edge-tts text contract (0 SSML, 0 IPA, <= 1 hyphen, 0 cross-script bleed).
    2. For multi-line ghazals passed directly, splits per misra & joins at 48 kHz PCM
       with 25 ms raised-cosine fades and ~400 ms / ~950 ms room-tone pauses.
    3. For Urdu voices with bare 'کھل*' vs 'کھل/خِل' homographs, preserves WordBoundary onset splicing.
    """
    if rate_str is None or pitch_str is None:
        safe_rate_pct, safe_pitch_hz, _, _ = clamp_neural_safe_zone(target_speed, target_pitch_semitones)
        rate_str, pitch_str = format_edge_prosody(safe_rate_pct, safe_pitch_hz)

    safe_volume_str = volume_str or "+0%"

    if "\n" in str(text or ""):
        from backend.edge_tts_diction import prepare_edge_tts_spoken_text
        from backend.processor import parse_into_recitation_units

        parsed = parse_into_recitation_units(str(text), is_auto_format=False, content_mode="poem")
        phrase_units = [u for u in parsed if u.get("type") in ("phrase", "pause")]
        if sum(1 for u in phrase_units if u.get("type") == "phrase") > 1:
            out_48k = AudioSegment.empty().set_frame_rate(48000).set_channels(1).set_sample_width(2)
            for u in phrase_units:
                if u.get("type") == "pause":
                    p_ms = 950 if u.get("pause_type") in ("sher", "stanza") else 400
                    out_48k = out_48k + _make_room_tone_segment(p_ms, sample_rate=48000, channels=1)
                else:
                    line_txt, _ = prepare_edge_tts_spoken_text(
                        u.get("text", ""),
                        voice=voice,
                        content_mode="poem",
                        is_misra_e_sani=bool(u.get("is_misra_e_sani")),
                        source_text=source_text,
                    )
                    seg_line = await _synth_single_edge_phrase_48k(
                        line_txt, voice, rate_str, pitch_str, safe_volume_str, source_text,
                        keep_tail_ms, max_retries, per_try_timeout_s,
                        mode_timeouts=mode_timeouts, neutral_pitch=neutral_pitch,
                        append_terminal_stop=append_terminal_stop, mode_out=mode_out,
                    )
                    out_48k = out_48k + _apply_edge_fades_segment(seg_line, fade_ms=25, sample_rate=48000)
            return out_48k

    return await _synth_single_edge_phrase_48k(
        text, voice, rate_str, pitch_str, safe_volume_str, source_text,
        keep_tail_ms, max_retries, per_try_timeout_s,
        mode_timeouts=mode_timeouts, neutral_pitch=neutral_pitch,
        append_terminal_stop=append_terminal_stop, mode_out=mode_out,
    )


_MAX_PAID_PREVIEW_FALLBACK_CHARS = 220


def _speaking_rate_from_rate_str(rate_str: Optional[str]) -> float:
    m = re.match(r"^\s*([+-]?\d+(?:\.\d+)?)\s*%\s*$", str(rate_str or ""))
    if not m:
        return 1.0
    return max(0.65, min(1.50, round(1.0 + float(m.group(1)) / 100.0, 3)))


async def synthesize_short_preview_with_fallback(
    *,
    text: str,
    voice_id: str,
    edge_voice: str,
    voice_meta: Optional[Dict[str, Any]] = None,
    rate_str: str = "+0%",
    pitch_str: str = "+0Hz",
    volume_str: str = "+0%",
    source_text: Optional[str] = None,
    speaking_rate: Optional[float] = None,
    lexicon_entries: Optional[List[Dict[str, Any]]] = None,
    include_curated_defaults: bool = True,
    keep_tail_ms: int = 90,
    edge_max_retries: int = 1,
    edge_timeout_s: float = 14.0,
    append_terminal_stop: bool = False,
    edge_mode_timeouts: Optional[Dict[str, float]] = None,
    meta_out: Optional[Dict[str, Any]] = None,
    allow_paid_fallback: bool = False,
    google_api_key: Optional[str] = None,
    azure_api_key: Optional[str] = None,
    azure_region: Optional[str] = None,
    allow_quota_debit: bool = True,
) -> Tuple[AudioSegment, str, str]:
    """
    Shared resilient short-preview synthesizer (`edge-tts` $0 primary -> Azure F0 -> Google Chirp 3: HD).
    Paid cloud fallback is strictly bounded to short preview/word strings (`<= 220` chars)
    and delegates quota enforcement + Charge-on-200 accounting to `synthesize_azure_f0` /
    `synthesize_google_chirp3_hd`.
    """
    clean_text = str(text or "").strip()
    if not clean_text:
        raise ValueError("Preview text is empty.")

    failures: List[str] = []
    is_neutral = _is_neutral_edge_prosody(pitch_str, volume_str)
    if edge_mode_timeouts is not None:
        resolved_mode_timeouts = edge_mode_timeouts
    elif edge_timeout_s <= 8.0 and is_neutral:
        resolved_mode_timeouts = {"rate_only": 2.2, "bare": 2.0}
    elif is_neutral:
        resolved_mode_timeouts = {"rate_only": 12.0, "bare": 12.0}
    else:
        resolved_mode_timeouts = None
    edge_mode_info: Dict[str, Any] = {}

    # Tier 1 ($0 free): Edge-TTS via module global lookup so unit test mocks intercept cleanly
    try:
        edge_fn = synthesize_phrase_edge_tts
        edge_kwargs: Dict[str, Any] = dict(
            text=clean_text,
            voice=edge_voice,
            rate_str=rate_str,
            pitch_str=pitch_str,
            volume_str=volume_str,
            source_text=source_text,
            keep_tail_ms=keep_tail_ms,
            max_retries=edge_max_retries,
            per_try_timeout_s=2.2 if edge_timeout_s <= 8.0 else 12.0,
            mode_timeouts=resolved_mode_timeouts,
            neutral_pitch=is_neutral,
            append_terminal_stop=append_terminal_stop,
            mode_out=edge_mode_info,
        )
        try:
            seg = await asyncio.wait_for(edge_fn(**edge_kwargs), timeout=float(edge_timeout_s))
        except TypeError:
            for extra_k in ("per_try_timeout_s", "mode_timeouts", "neutral_pitch", "append_terminal_stop", "mode_out"):
                edge_kwargs.pop(extra_k, None)
            seg = await asyncio.wait_for(edge_fn(**edge_kwargs), timeout=float(edge_timeout_s))
        if seg is not None and len(seg) >= 20:
            if isinstance(meta_out, dict):
                meta_out["edge_mode"] = edge_mode_info.get("mode") or ("rate_only" if is_neutral else "full")
                meta_out["rate_applied"] = edge_mode_info.get("rate_applied") or (rate_str or "+0%")
                if edge_mode_info.get("tts_spoken"):
                    meta_out["tts_spoken"] = edge_mode_info["tts_spoken"]
            return seg, "edge-tts", edge_voice
        failures.append("edge-tts=empty audio")
    except Exception as exc:
        msg = redact_sensitive_text(exc) or type(exc).__name__
        failures.append(f"edge-tts={msg}")
        print(f"[PREVIEW-FALLBACK] edge-tts unavailable for {edge_voice}: {msg}")

    if not allow_paid_fallback:
        raise RuntimeError(f"Edge-TTS audio unavailable ({'; '.join(failures)})")

    if len(clean_text) > _MAX_PAID_PREVIEW_FALLBACK_CHARS:
        raise RuntimeError(f"Preview text exceeds safe fallback cap ({len(clean_text)} chars): {'; '.join(failures)}")

    # Tier 2: Microsoft Azure AI Speech F0 (quota-guarded for Owner)
    from backend.services.credential_resolver import scrub_secrets
    _secret_bag = [s for s in (azure_api_key, google_api_key) if s]
    try:
        az_seg, _, az_actor = await synthesize_azure_f0(
            text=clean_text,
            voice_id=voice_id,
            voice_meta=voice_meta,
            rate_str=rate_str or "+0%",
            pitch_str=pitch_str or "+0Hz",
            lexicon_entries=lexicon_entries,
            include_curated_defaults=include_curated_defaults,
            api_key=azure_api_key,
            azure_region=azure_region,
            allow_quota_debit=allow_quota_debit,
        )
        if az_seg is not None and len(az_seg) >= 20:
            if isinstance(meta_out, dict):
                meta_out["edge_mode"] = "azure-f0"
                meta_out["rate_applied"] = rate_str or "+0%"
            return az_seg, "azure-f0", az_actor
        failures.append("azure-f0=empty audio")
    except CloudProviderFailover as az_fail:
        failures.append(f"azure-f0={scrub_secrets(az_fail.reason, _secret_bag)}")
    except Exception as exc:
        failures.append(f"azure-f0={scrub_secrets(exc, _secret_bag)}")

    # Tier 3: Google Cloud Chirp 3: HD (quota-guarded for Owner)
    eff_rate = (
        max(0.65, min(1.50, float(speaking_rate)))
        if speaking_rate is not None
        else _speaking_rate_from_rate_str(rate_str)
    )
    try:
        g_seg, _, g_actor = await synthesize_google_chirp3_hd(
            text=clean_text,
            voice_id=voice_id,
            voice_meta=voice_meta,
            speaking_rate=eff_rate,
            lexicon_entries=lexicon_entries,
            include_curated_defaults=include_curated_defaults,
            api_key=google_api_key,
            allow_quota_debit=allow_quota_debit,
        )
        if g_seg is not None and len(g_seg) >= 20:
            if isinstance(meta_out, dict):
                meta_out["edge_mode"] = "google-chirp3-hd"
                meta_out["rate_applied"] = f"{int(round((eff_rate - 1.0) * 100)):+d}%"
            return g_seg, "google-chirp3-hd", g_actor
        failures.append("google-chirp3-hd=empty audio")
    except CloudProviderFailover as g_fail:
        failures.append(f"google-chirp3-hd={scrub_secrets(g_fail.reason, _secret_bag)}")
    except Exception as exc:
        failures.append(f"google-chirp3-hd={scrub_secrets(exc, _secret_bag)}")

    raise RuntimeError("Audio preview providers exhausted (" + "; ".join(failures) + ")")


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
    protected_terms: Optional[List[str]] = None,
    pronunciation_lexicon: Optional[List[Dict[str, Any]]] = None,
    pause_scale: float = 1.00,
    content_mode: str = "auto",
    flow_plan: Optional[Dict[str, Any]] = None,
    engine_group: Optional[str] = None,
    voice_role: Optional[str] = None,
    telemetry_out: Optional[Dict[str, Any]] = None,
    auto_emotional_flow: bool = False,
    poem_overrides: Optional[Any] = None,
    pacing_preset: Optional[Dict[str, Any]] = None,
    azure_api_key: Optional[str] = None,
    azure_region: Optional[str] = None,
) -> Tuple[AudioSegment, List[AudioSegment], List[AudioSegment], List[Dict[str, str]], float]:
    """
    Renders one full recitation pass using the hard-wired voice profile & compiler,
    emitting a mandatory [RENDER-PROOF] log on every request.
    Returns (assembled_speech, odd_segments, even_segments, all_applied_phonetics, phonetic_ms).
    """
    resolved_content_mode = str(content_mode or "auto").strip().lower()
    if resolved_content_mode == "auto":
        resolved_content_mode = next(
            (str(u.get("content_mode")) for u in units if u.get("content_mode")),
            "poem",
        )
    use_clone_runtime = bool(
        voice_info.get("use_xtts")
        or voice_info.get("is_cloned")
        or actual_voice in ("XTTS-v2-Clone", "local_indicf5", "local_chatterbox", "cloud_clone", "elevenlabs", "cartesia", "remote_gpu")
    )
    is_edge_tts_pass = (not use_clone_runtime) and (voice_info.get("engine") not in ("local_veena", "local_svara", "azure_speech"))
    stitch_sr = 48000 if is_edge_tts_pass else 44100

    # Ensure multi-line ghazal phrases passed to edge-tts are synthesized cleanly per misra
    if is_edge_tts_pass and resolved_content_mode == "poem" and any(
        u.get("type") == "phrase" and "\n" in str(u.get("text") or "")
        for u in units
    ):
        from backend.processor import parse_into_recitation_units
        expanded_units: list[dict] = []
        for u in units:
            if u.get("type") == "phrase" and "\n" in str(u.get("text") or ""):
                sub = parse_into_recitation_units(str(u["text"]), is_auto_format=False, content_mode="poem")
                if sub:
                    expanded_units.extend(sub)
                    continue
            expanded_units.append(u)
        units = expanded_units

    lead_silence_ms = 60 if resolved_content_mode == "word" else 200
    assembled_audio = _make_room_tone_segment(lead_silence_ms, sample_rate=stitch_sr, channels=1)
    odd_segments: List[AudioSegment] = []
    even_segments: List[AudioSegment] = []
    all_applied_phonetics: List[Dict[str, str]] = []
    phonetic_total_ms = 0.0
    last_pause_mult = (
        compute_emotion_prosody(emotion_key, emotion_intensity, engine_group=engine_group).pause_mult
        if bool(auto_emotional_flow)
        else 1.0
    )

    from backend.reader_accent import prepare_professional_reading
    from backend.voice_profiles import get_voice_acoustic_profile

    user_pause_scale = max(0.55, min(1.80, float(pause_scale if pause_scale is not None else 1.00)))
    phrase_keep_tail_ms = (
        max(55, min(110, int(round(75 * user_pause_scale))))
        if resolved_content_mode == "word"
        else max(65, min(145, int(round(90 * user_pause_scale))))
    )

    def _split_deep_clause_breath(clause_txt: str) -> Optional[Tuple[str, str]]:
        if user_pause_scale < 1.25:
            return None
        for m in re.finditer(r"[,،]\s+", clause_txt or ""):
            left_s = (clause_txt[:m.start()] + m.group(0).rstrip()).strip()
            right_s = clause_txt[m.end():].strip()
            if len(left_s) >= 18 and len(right_s) >= 14:
                return left_s, right_s
        return None

    def _split_punch_word_breath(clause_txt: str, punch_words: Sequence[str]) -> Optional[Tuple[str, str]]:
        if not clause_txt or not punch_words or resolved_content_mode == "word":
            return None
        for pw in punch_words:
            clean_pw = unicodedata.normalize("NFC", str(pw or "").strip())
            if not clean_pw or "-" in clean_pw:
                continue
            pat = re.compile(rf"(?<![\u0900-\u097F\u0600-\u06FF\w\-]){re.escape(clean_pw)}(?![\u0900-\u097F\u0600-\u06FF\w\-])")
            m = pat.search(clause_txt)
            if m and m.start() >= 4:
                left_s = clause_txt[:m.start()].strip()
                right_s = clause_txt[m.start():].strip()
                if (
                    len(left_s.split()) >= 2
                    and right_s
                    and re.search(r"[\w\u0900-\u097F\u0600-\u06FF]", right_s)
                ):
                    return left_s, right_s
        return None

    flow_segments: List[Dict[str, Any]] = (
        list(flow_plan.get("segments") or [])
        if isinstance(flow_plan, dict) and resolved_content_mode != "word"
        else []
    )
    last_flow_seg: Optional[Dict[str, Any]] = None
    pre_punch_ms = max(180, min(320, int(round(float(preset.get("pre_punchword_pause_ms", 240) or 240) * user_pause_scale))))
    spliced_pauses_log: List[Dict[str, Any]] = []

    synth_profile_info = voice_info
    if (
        resolved_content_mode == "poem"
        and abs(user_pause_scale - 1.0) < 0.05
        and synth_profile_info.get("engine") in ("local_veena", "local_svara")
        and not (bool(synth_profile_info.get("use_xtts")) and actual_voice == "XTTS-v2-Clone")
    ):
        units = _coalesce_local_enjambed_couplets(units, source_script=source_script)
    acoustic_voice_info = eq_voice_info or voice_info
    voice_prof_sig = (
        dict(voice_info)
        if (voice_info or {}).get("_override_voice_tone")
        else get_voice_acoustic_profile(
            acoustic_voice_info.get("id") or actual_voice,
            is_cloud_fallback=bool((eq_voice_info or voice_info or {}).get("is_cloud_fallback")),
        )
    )
    voice_accent_style = str(voice_prof_sig.get("accent_style") or "standard").strip().lower()
    voice_waqfa_scale = float(voice_prof_sig.get("waqfa_scale", 1.0) or 1.0)

    is_jay_voice = (
        synth_profile_info.get("id") == "jay-poetic-ai"
        or requested_voice_key == "jay-poetic-ai"
        or synth_profile_info.get("compiler") == "hi_in_jay"
    )
    learned_prof = profile or {}
    has_learned_rhythm = (
        not is_jay_voice
        and (
            int(learned_prof.get("sample_count", 0) or 0) > 0
            or abs(float(learned_prof.get("waqfa_scale", 1.0) or 1.0) - 1.0) > 0.005
            or abs(float(learned_prof.get("speed_bias", 0.0) or 0.0)) > 0.002
        )
    )
    learned_waqfa = (
        max(0.80, min(1.30, float(learned_prof.get("waqfa_scale", 1.0) or 1.0)))
        if has_learned_rhythm
        else 1.0
    )
    learned_speed_delta = (
        max(-0.08, min(0.08, float(learned_prof.get("speed_bias", 0.0) or 0.0)))
        if has_learned_rhythm
        else 0.0
    )
    learned_m1_pitch = (
        max(-2, min(2, int(round(float(learned_prof.get("m1_pitch_bias", DEFAULT_VOICE_PROFILE["m1_pitch_bias"])) - DEFAULT_VOICE_PROFILE["m1_pitch_bias"]))))
        if has_learned_rhythm
        else 0
    )
    learned_m2_pitch = (
        max(-2, min(2, int(round(float(learned_prof.get("m2_pitch_bias", DEFAULT_VOICE_PROFILE["m2_pitch_bias"])) - DEFAULT_VOICE_PROFILE["m2_pitch_bias"]))))
        if has_learned_rhythm
        else 0
    )

    jay_learner_ref = None
    jay_default_style = None
    jay_learned_style = None
    if is_jay_voice:
        try:
            from backend.jay_learner import DEFAULT_STYLE_PROFILES, jay_instance as _jay_inst

            jay_learner_ref = _jay_inst
            norm_j_emo = resolve_emotion_key(emotion_key)
            jay_default_style = DEFAULT_STYLE_PROFILES.get(norm_j_emo, DEFAULT_STYLE_PROFILES["neutral"])
            j_profiles = _jay_inst.state.get("style_profiles", DEFAULT_STYLE_PROFILES)
            jay_learned_style = j_profiles.get(norm_j_emo, jay_default_style)
        except Exception:
            jay_learner_ref = None

    src_lines = [l.strip() for l in (source_script or "").splitlines() if l.strip()]
    phrase_units_total = sum(1 for u in units if u.get("type") == "phrase" and u.get("text", "").strip())
    use_paired_src = bool(src_lines) and (len(src_lines) == phrase_units_total)
    phrase_idx = 0
    render_proof_logged = False
    last_unit_was_pause = False
    punch_windows_used: set[int] = set()
    spoken_lines_meta: List[str] = []
    override_events_meta: List[Dict[str, str]] = []

    from backend.voice_profiles import get_accent_pause_multiplier

    is_local_gpu_synth = use_clone_runtime or (synth_profile_info.get("engine") in ("local_veena", "local_svara"))

    async def _synth_clause_audio(
        clause_txt: str,
        *,
        job_rate_str: str,
        job_pitch_str: str,
        job_vol_str: str,
        job_is_misra: bool,
        job_hint: str,
        job_residual_atempo: float,
        job_xtts_temp: float,
        job_xtts_speed: float,
        job_line_eff_speed: float,
        job_base_rate: float,
        job_log_proof: bool,
    ) -> AudioSegment:
        if use_clone_runtime:
            from backend.voice_cloner import synthesize_with_clone_router

            clone_meta = {**synth_profile_info, "use_xtts": True}
            clone_eff_spd = round(max(0.75, min(1.35, job_xtts_speed * job_line_eff_speed)), 2)
            if job_log_proof:
                print(
                    f"[RENDER-PROOF] voice_id={requested_voice_key or acoustic_voice_info.get('id')} -> "
                    f"actual_engine={clone_meta.get('engine', 'clone')} | actual_actor={clone_meta.get('slug', actual_voice)} | "
                    f"text_sent={clause_txt[:60]} | rate=speed:{clone_eff_spd} | pitch={job_pitch_str} | vol={job_vol_str}"
                )
            seg = await asyncio.to_thread(
                synthesize_with_clone_router,
                text=clause_txt,
                voice_meta=clone_meta,
                temperature=job_xtts_temp,
                speed=clone_eff_spd,
            )
            seg = await asyncio.to_thread(standardize_pcm_44100_mono, seg, "wav")
            return strip_dead_air_silence(seg, keep_tail_ms=phrase_keep_tail_ms, silence_thresh=-48)
        if synth_profile_info.get("engine") in ("local_veena", "local_svara"):
            from backend.local_indic_tts import (
                is_local_indic_tts_available,
                synthesize_with_local_indic_llm,
            )
            if not is_local_indic_tts_available():
                raise ValueError("Local Indic GGUF runtime (llama_cpp + snac) is not installed in active venv.")
            local_eng = str(synth_profile_info.get("engine"))
            family = "veena" if local_eng == "local_veena" else "svara"
            emo_pace = max(0.90, min(1.12, 1.0 + (job_base_rate * 0.55) / 100.0))
            local_tempo = max(0.75, min(1.35, emo_pace * job_line_eff_speed))
            if job_log_proof:
                print(
                    f"[RENDER-PROOF] voice_id={requested_voice_key or acoustic_voice_info.get('id')} -> "
                    f"actual_engine={local_eng} | actual_actor={actual_voice} | "
                    f"text_sent={clause_txt[:60]} | speed={local_tempo:.2f}x | emotion={emotion_key}"
                )
            seg = await asyncio.to_thread(
                synthesize_with_local_indic_llm,
                family=family,
                speaker=actual_voice,
                text=clause_txt,
                emotion_key=emotion_key,
            )
            seg = await asyncio.to_thread(apply_clean_atempo, seg, local_tempo)
            return strip_dead_air_silence(seg, keep_tail_ms=phrase_keep_tail_ms, silence_thresh=-48)
        if synth_profile_info.get("engine") == "azure_speech":
            from backend.pronunciation_engine import apply_pronunciation_rules as _apply_ssml_rules

            ssml_line_res = _apply_ssml_rules(
                display_text=clause_txt,
                voice_id=str(requested_voice_key or acoustic_voice_info.get("id") or actual_voice),
                lexicon_entries=pronunciation_lexicon,
                provider="ssml",
                include_curated_defaults=True,
            )
            ssml_body = ssml_line_res.get("ssml_text")
            if ssml_body and abs(user_pause_scale - 1.0) >= 0.05:
                scaled_ms = max(90, min(320, int(round(160 * user_pause_scale))))
                ssml_body = ssml_body.replace('time="160ms"', f'time="{scaled_ms}ms"')
            if job_log_proof:
                print(
                    f"[RENDER-PROOF] voice_id={requested_voice_key or acoustic_voice_info.get('id')} -> "
                    f"actual_engine=azure-tts | actual_actor={actual_voice} | "
                    f"text_sent={clause_txt[:60]} | rate={job_rate_str} | pitch={job_pitch_str} | vol={job_vol_str}"
                )
            seg = await asyncio.to_thread(
                synthesize_phrase_azure_tts,
                text=clause_txt,
                voice=actual_voice,
                rate_str=job_rate_str,
                pitch_str=job_pitch_str,
                volume_str=job_vol_str,
                ssml_body=ssml_body,
                keep_tail_ms=phrase_keep_tail_ms,
                api_key=azure_api_key,
                azure_region=azure_region,
            )
            if abs(job_residual_atempo - 1.0) >= 0.015:
                seg = await asyncio.to_thread(apply_clean_atempo, seg, job_residual_atempo)
            return seg

        if actual_voice in ("XTTS-v2-Clone", "jay-poetic-ai"):
            raise RuntimeError(f"Unresolved symbolic actor '{actual_voice}' — refusing silent substitution")
        clause_out = clause_txt
        if is_edge_tts_pass:
            from backend.edge_tts_diction import sanitize_edge_tts_text
            clause_out = sanitize_edge_tts_text(clause_out, actual_voice)
        elif actual_voice.startswith("en-IN") and re.search(r"[\u0900-\u097F\u0600-\u06FF]", clause_out):
            from backend.phonetic_trainer import compile_en_in_indian_romanizer
            clause_out = compile_en_in_indian_romanizer(clause_out)
        if job_log_proof:
            print(
                f"[RENDER-PROOF] voice_id={requested_voice_key or acoustic_voice_info.get('id')} -> "
                f"actual_engine=edge-tts | actual_actor={actual_voice} | "
                f"text_sent={clause_out[:60]} | rate={job_rate_str} | pitch={job_pitch_str} | vol={job_vol_str}"
            )
        seg = await synthesize_phrase_edge_tts(
            text=clause_out,
            voice=actual_voice,
            rate_str=job_rate_str,
            pitch_str=job_pitch_str,
            volume_str=job_vol_str,
            is_misra_e_sani=job_is_misra,
            source_text=job_hint,
            keep_tail_ms=phrase_keep_tail_ms,
        )
        if abs(job_residual_atempo - 1.0) >= 0.015:
            seg = await asyncio.to_thread(apply_clean_atempo, seg, job_residual_atempo)
        return seg

    clause_jobs: List[Dict[str, Any]] = []
    assembly_ops: List[Tuple[Any, ...]] = []
    is_voice1_storyteller = str(voice_role or "").strip() == "voice1_narrator"
    pre_closer_ms = max(600, min(800, int(round(700 * user_pause_scale))))

    for u_idx, unit in enumerate(units):
        utype = unit.get("type")

        if utype == "phrase":
            text = unit.get("text", "").strip()
            if not text:
                continue

            hint_line = src_lines[phrase_idx] if use_paired_src else (source_script or "")
            flow_seg = flow_segments[phrase_idx] if phrase_idx < len(flow_segments) else None
            last_flow_seg = flow_seg
            cur_phrase_idx = phrase_idx
            phrase_idx += 1
            is_misra_e_sani = unit.get("is_misra_e_sani", False)

            if (not last_unit_was_pause) and flow_seg and int(flow_seg.get("pre_pause_ms") or 0) > 0:
                pre_gap = max(120, min(950, int(round(int(flow_seg["pre_pause_ms"]) * user_pause_scale))))
                assembly_ops.append(("gap", "flow_pre", pre_gap))
            last_unit_was_pause = False

            t_ph0 = time.perf_counter()
            unit_input_text = text
            if jay_learner_ref is not None:
                if protected_terms:
                    _j_shields: List[Tuple[str, str]] = []
                    for _term in sorted({str(t).strip() for t in protected_terms if str(t or "").strip()}, key=len, reverse=True):
                        _tok_re = re.compile(r"(?<![\u0900-\u097F\w])" + re.escape(_term) + r"(?![\u0900-\u097F\w])")
                        if _tok_re.search(unit_input_text):
                            _ph = f"\uE0F0{chr(0xE150 + len(_j_shields))}\uE0F1"
                            _j_shields.append((_ph, _term))
                            unit_input_text = _tok_re.sub(lambda _m, s=_ph: s, unit_input_text)
                    unit_input_text = jay_learner_ref.apply_talaffuz(unit_input_text)
                    for _ph, _term in _j_shields:
                        unit_input_text = unit_input_text.replace(_ph, _term)
                else:
                    unit_input_text = jay_learner_ref.apply_talaffuz(unit_input_text)

            if is_edge_tts_pass:
                from backend.edge_tts_diction import prepare_edge_tts_spoken_text
                prep_res = prepare_edge_tts_spoken_text(
                    unit_input_text,
                    voice=actual_voice,
                    voice_meta=synth_profile_info,
                    lexicon_entries=pronunciation_lexicon,
                    protected_terms=protected_terms,
                    content_mode=resolved_content_mode,
                    is_misra_e_sani=is_misra_e_sani,
                    source_text=hint_line or text,
                    poem_overrides=poem_overrides,
                    return_meta=True,
                )
                prepared_text = str(prep_res.get("spoken_text_sent") or "")
                applied_fixes = list(prep_res.get("applied_rules") or [])
                if prepared_text:
                    spoken_lines_meta.append(prepared_text)
                if prep_res.get("overrides_applied"):
                    override_events_meta.extend(prep_res["overrides_applied"])
            else:
                prepared_text, applied_fixes = prepare_professional_reading(
                    unit_input_text,
                    synth_profile_info,
                    is_misra_e_sani=is_misra_e_sani,
                    protected_terms=protected_terms,
                )
                if (
                    bool(auto_emotional_flow)
                    and synth_profile_info.get("engine") not in ("local_veena", "local_svara")
                    and not (bool(synth_profile_info.get("use_xtts")) and actual_voice == "XTTS-v2-Clone")
                ):
                    prepared_text = shape_line_for_recitation_method(
                        prepared_text,
                        emotion_key=emotion_key,
                        is_misra_e_sani=is_misra_e_sani,
                        intensity_key=emotion_intensity
                    )
                if not (bool(synth_profile_info.get("use_xtts")) and actual_voice == "XTTS-v2-Clone"):
                    prepared_text = _shape_spoken_punctuation(prepared_text, content_mode=resolved_content_mode)
                    if resolved_content_mode != "word" and voice_accent_style != "standard":
                        from backend.voice_profiles import shape_accent_delivery
                        prepared_text = shape_accent_delivery(
                            prepared_text,
                            voice_accent_style,
                            is_misra_e_sani=is_misra_e_sani,
                            content_mode=resolved_content_mode,
                        )
            phonetic_total_ms += (time.perf_counter() - t_ph0) * 1000.0
            if applied_fixes:
                all_applied_phonetics.extend(applied_fixes)

            v_rate = int(voice_prof_sig.get("rate_offset", acoustic_voice_info.get("rate_offset", acoustic_voice_info.get("base_rate", 0))) or 0)
            v_pitch = int(voice_prof_sig.get("pitch_offset", acoustic_voice_info.get("pitch_offset", acoustic_voice_info.get("base_pitch", 0))) or 0)
            line_effective_speed = effective_speed
            if bool(auto_emotional_flow) and is_jay_voice and jay_learner_ref is not None and jay_default_style is not None:
                try:
                    jr, jp, _, _, _, _ = jay_learner_ref.get_style_prosody(
                        emotion_key,
                        is_misra_e_sani=is_misra_e_sani,
                        intensity_key=emotion_intensity,
                    )
                    rk = "line2_rate" if is_misra_e_sani else "line1_rate"
                    pk = "line2_pitch" if is_misra_e_sani else "line1_pitch"
                    from backend.emotion_engine import EMOTION_INTENSITY_SCALES as _EIS
                    _sc = _EIS.get((emotion_intensity or "balanced").lower(), 1.0)
                    _d_base_r = int(round(jay_default_style.get(rk, 0) * _sc))
                    _d_base_p = int(round(jay_default_style.get(pk, 0) * _sc))
                    v_rate += max(-6, min(6, jr - _d_base_r))
                    v_pitch += max(-3, min(3, jp - _d_base_p))
                except Exception:
                    pass
            elif has_learned_rhythm:
                line_effective_speed = max(0.80, min(1.20, effective_speed + learned_speed_delta))
                v_pitch += (learned_m2_pitch if is_misra_e_sani else learned_m1_pitch)

            canonical_vid = str(
                (voice_info or {}).get("id")
                or requested_voice_key
                or actual_voice
                or ""
            ).strip()
            if bool(auto_emotional_flow):
                base_prosody = compute_emotion_prosody(
                    emotion_key=emotion_key,
                    intensity_key=emotion_intensity,
                    is_misra_e_sani=is_misra_e_sani,
                    base_rate=v_rate,
                    base_pitch=v_pitch,
                    manual_speed=1.00,
                    manual_pitch=effective_pitch,
                    engine_group=engine_group,
                    voice_id=canonical_vid,
                    voice_role=voice_role,
                )
                flow_rate_off = max(-16, min(6, int(flow_seg.get("rate_offset_pct", 0)))) if flow_seg else 0
                flow_pitch_pct = max(-3.0, min(2.0, float(flow_seg.get("pitch_offset_pct", 0.0)))) if flow_seg else 0.0
                flow_pitch_hz = max(-2, min(2, int(round(flow_pitch_pct * 0.67)))) if flow_seg else 0
                seg_vol_db = (
                    max(-2.5, min(1.0, float(flow_seg.get("segment_volume_db", 0.0))))
                    if flow_seg
                    else max(-2.5, min(1.0, float(preset.get("segment_volume_db", 0.0) or 0.0)))
                )

                base_rate_mult = max(0.72, 1.0 + ((base_prosody.final_rate + flow_rate_off) / 100.0))
                desired_rate_mult = max(0.66, min(1.42, base_rate_mult * line_effective_speed))
                edge_rate_pct = max(-26, min(24, int(round((desired_rate_mult - 1.0) * 100))))
                if is_voice1_storyteller and effective_speed >= 0.95:
                    # Prevent Voice 1 Storyteller from dragging like a sleepy slow monologue
                    desired_rate_mult = max(0.95, desired_rate_mult)
                    edge_rate_pct = max(-5, edge_rate_pct)
                rate_str = f"{edge_rate_pct:+d}%"
                edge_rate_mult = max(0.5, 1.0 + (edge_rate_pct / 100.0))
                residual_atempo = round(desired_rate_mult / edge_rate_mult, 4)
                clamped_pitch_val = max(-10, min(10, int(base_prosody.final_pitch) + flow_pitch_hz))
                pitch_str = f"{clamped_pitch_val:+d}Hz"
                vol_str = getattr(base_prosody, "vol_str", "+0%")
                last_pause_mult = base_prosody.pause_mult
                job_xtts_temp = base_prosody.xtts_temp
                job_xtts_speed = base_prosody.xtts_speed
                job_base_rate = base_prosody.final_rate
            else:
                # Deterministic Pitch (-6..+6Hz) + Tempo (0.80x..1.20x) + Optional Pacing Preset
                seg_vol_db = 0.0
                if is_edge_tts_pass and isinstance(pacing_preset, dict) and pacing_preset.get("rate_pct") is not None:
                    preset_rate_pct = max(-15, min(5, int(round(float(pacing_preset["rate_pct"])))))
                    preset_base_mult = max(0.75, 1.0 + (preset_rate_pct / 100.0))
                    # When slider sits at default 0.96x, honor preset's exact rate_pct; still scale with user slider
                    slider_rel = line_effective_speed / 0.96 if abs(effective_speed - 0.96) > 0.01 else 1.0
                    desired_rate_mult = max(0.72, min(1.32, preset_base_mult * slider_rel))
                else:
                    base_v_rate_mult = max(0.75, 1.0 + (v_rate / 100.0))
                    desired_rate_mult = max(0.72, min(1.32, base_v_rate_mult * line_effective_speed))
                    if is_edge_tts_pass and resolved_content_mode == "poem" and not is_voice1_storyteller and is_misra_e_sani:
                        # Gentle organic native edge-tts thehraav deceleration on misra-e-sani landing
                        desired_rate_mult = max(0.72, desired_rate_mult * 0.97)
                edge_rate_pct = max(-24, min(24, int(round((desired_rate_mult - 1.0) * 100))))
                if is_voice1_storyteller and effective_speed >= 0.95:
                    desired_rate_mult = max(0.95, desired_rate_mult)
                    edge_rate_pct = max(-5, edge_rate_pct)
                rate_str = f"{edge_rate_pct:+d}%"
                edge_rate_mult = max(0.5, 1.0 + (edge_rate_pct / 100.0))
                residual_atempo = round(desired_rate_mult / edge_rate_mult, 4)
                clamped_pitch_val = max(-10, min(10, int(v_pitch) + int(effective_pitch)))
                pitch_str = f"{clamped_pitch_val:+d}Hz"
                vol_str = "+0%"
                last_pause_mult = 1.0
                job_xtts_temp = 0.65
                job_xtts_speed = max(0.75, min(1.35, round(line_effective_speed, 2)))
                job_base_rate = int(round((desired_rate_mult - 1.0) * 100))

            common_kw = dict(
                job_rate_str=rate_str,
                job_pitch_str=pitch_str,
                job_vol_str=vol_str,
                job_is_misra=is_misra_e_sani,
                job_hint=hint_line or text,
                job_residual_atempo=residual_atempo,
                job_xtts_temp=job_xtts_temp,
                job_xtts_speed=job_xtts_speed,
                job_line_eff_speed=line_effective_speed,
                job_base_rate=job_base_rate,
            )

            closer_halves = _split_intro_closing_cue(prepared_text) if is_voice1_storyteller else None
            deep_halves = None if closer_halves else _split_deep_clause_breath(prepared_text)
            if closer_halves:
                idx_a = len(clause_jobs)
                clause_jobs.append({"clause_txt": closer_halves[0], "job_log_proof": not render_proof_logged, **common_kw})
                render_proof_logged = True
                idx_b = len(clause_jobs)
                closer_kw = dict(common_kw)
                closer_kw["job_rate_str"] = "-2%"
                closer_kw["job_pitch_str"] = "-1Hz"
                clause_jobs.append({"clause_txt": closer_halves[1], "job_log_proof": False, **closer_kw})
                assembly_ops.append(("phrase_split", idx_a, idx_b, "pre_closer", pre_closer_ms, seg_vol_db, is_misra_e_sani))
            elif deep_halves:
                idx_a = len(clause_jobs)
                clause_jobs.append({"clause_txt": deep_halves[0], "job_log_proof": not render_proof_logged, **common_kw})
                render_proof_logged = True
                idx_b = len(clause_jobs)
                clause_jobs.append({"clause_txt": deep_halves[1], "job_log_proof": False, **common_kw})
                breath_gap_ms = max(140, min(290, int(round(165 * user_pause_scale))))
                assembly_ops.append(("phrase_split", idx_a, idx_b, "deep_clause", breath_gap_ms, seg_vol_db, is_misra_e_sani))
            else:
                couple_win = cur_phrase_idx // 2
                punch_halves = (
                    _split_punch_word_breath(prepared_text, (flow_seg or {}).get("punch_words") or [])
                    if couple_win not in punch_windows_used
                    else None
                )
                if punch_halves:
                    punch_windows_used.add(couple_win)
                    idx_a = len(clause_jobs)
                    clause_jobs.append({"clause_txt": punch_halves[0], "job_log_proof": not render_proof_logged, **common_kw})
                    render_proof_logged = True
                    idx_b = len(clause_jobs)
                    clause_jobs.append({"clause_txt": punch_halves[1], "job_log_proof": False, **common_kw})
                    assembly_ops.append(("phrase_split", idx_a, idx_b, "pre_punchword", pre_punch_ms, seg_vol_db, is_misra_e_sani))
                else:
                    idx_s = len(clause_jobs)
                    clause_jobs.append({"clause_txt": prepared_text, "job_log_proof": not render_proof_logged, **common_kw})
                    render_proof_logged = True
                    assembly_ops.append(("phrase_single", idx_s, seg_vol_db, is_misra_e_sani))

        elif utype == "pause":
            pause_type = str(unit.get("pause_type", "misra") or "misra").strip().lower()
            if pause_type == "word":
                dur = 180.0
            elif pause_type == "comma":
                dur = 220.0
            elif pause_type == "quote_beat":
                dur = 280.0
            elif pause_type == "sentence":
                if is_edge_tts_pass and isinstance(pacing_preset, dict) and pacing_preset.get("intra_sher_ms"):
                    dur = float(max(320, min(680, int(round(float(pacing_preset["intra_sher_ms"]) * 1.05)))))
                else:
                    dur = 460.0
            elif pause_type == "suspense":
                dur = 540.0
            elif pause_type == "scene_break":
                if is_edge_tts_pass and isinstance(pacing_preset, dict) and pacing_preset.get("inter_sher_ms"):
                    dur = float(max(700, min(1300, int(pacing_preset["inter_sher_ms"]))))
                else:
                    dur = 860.0
            elif pause_type == "misra":
                if is_edge_tts_pass and isinstance(pacing_preset, dict) and pacing_preset.get("intra_sher_ms"):
                    dur = float(max(280, min(650, int(pacing_preset["intra_sher_ms"]))))
                elif is_edge_tts_pass and not bool(auto_emotional_flow):
                    dur = 400.0
                else:
                    preset_ms = float(preset.get("misra_pause_ms", 520))
                    v_ov = voice_prof_sig.get("misra_pause_override")
                    v_ratio = (float(v_ov) / 520.0) if v_ov else 1.0
                    dur = preset_ms * v_ratio
                    if is_jay_voice and jay_learned_style and jay_default_style:
                        dur += float(jay_learned_style.get("line_pause_ms", 550) - jay_default_style.get("line_pause_ms", 550))
            else:
                if is_edge_tts_pass and isinstance(pacing_preset, dict) and pacing_preset.get("inter_sher_ms"):
                    dur = float(max(700, min(1300, int(pacing_preset["inter_sher_ms"]))))
                elif is_edge_tts_pass and not bool(auto_emotional_flow):
                    dur = 950.0
                else:
                    preset_ms = float(preset.get("sher_pause_ms", 1150))
                    v_ov = voice_prof_sig.get("sher_pause_override")
                    v_ratio = (float(v_ov) / 1150.0) if v_ov else 1.0
                    dur = preset_ms * v_ratio
                    if is_jay_voice and jay_learned_style and jay_default_style:
                        dur += float(jay_learned_style.get("sher_pause_ms", 1250) - jay_default_style.get("sher_pause_ms", 1250))

            accent_p_mult = get_accent_pause_multiplier(voice_accent_style, pause_type) if resolved_content_mode != "word" else 1.0
            if is_edge_tts_pass and not bool(auto_emotional_flow) and pause_type in ("misra", "sher", "stanza"):
                eff_w_scale = max(0.92, min(1.08, voice_waqfa_scale))
                dur = max(140, min(3600, int(round(dur * eff_w_scale * user_pause_scale))))
            else:
                dur = max(140, min(3600, int(round(dur * last_pause_mult * voice_waqfa_scale * learned_waqfa * user_pause_scale * accent_p_mult))))
            if last_flow_seg and int(last_flow_seg.get("post_pause_ms") or 0) > 0:
                flow_post = int(round(int(last_flow_seg["post_pause_ms"]) * user_pause_scale))
                if pause_type in ("sher", "scene_break", "stanza"):
                    dur = max(900, min(1350, int(round((dur * 0.45) + (flow_post * 0.55)))))
                elif pause_type == "misra":
                    dur = max(450, min(850, int(round((dur * 0.45) + (flow_post * 0.55)))))
                elif pause_type == "quote_beat":
                    dur = max(240, min(340, flow_post if 240 <= flow_post <= 340 else 285))
                elif pause_type == "suspense":
                    dur = max(420, min(650, flow_post if 420 <= flow_post <= 650 else 540))
                elif pause_type == "sentence":
                    dur = max(220, min(1350, int(round((dur * 0.45) + (flow_post * 0.55)))))
            if is_voice1_storyteller and u_idx + 1 < len(units):
                nxt_u = units[u_idx + 1]
                if nxt_u.get("type") == "phrase" and _is_intro_closing_cue(str(nxt_u.get("text") or "")):
                    pause_type = "pre_closer"
                    dur = pre_closer_ms
            assembly_ops.append(("gap", pause_type, int(dur)))
            last_unit_was_pause = True

    rendered_clauses: List[AudioSegment] = []
    if clause_jobs:
        if is_local_gpu_synth or len(clause_jobs) == 1:
            for job in clause_jobs:
                rendered_clauses.append(await _synth_clause_audio(**job))
        else:
            sem = asyncio.Semaphore(5)

            async def _run_bounded(job: Dict[str, Any]) -> AudioSegment:
                async with sem:
                    return await _synth_clause_audio(**job)

            rendered_clauses = list(await asyncio.gather(*(_run_bounded(job) for job in clause_jobs)))

    for op in assembly_ops:
        kind = op[0]
        if kind == "gap":
            _, g_type, g_ms = op
            spliced_pauses_log.append({"type": g_type, "ms": g_ms})
            assembled_audio = assembled_audio + _make_room_tone_segment(g_ms, sample_rate=stitch_sr, channels=1)
        elif kind == "phrase_split":
            _, idx_a, idx_b, g_type, g_ms, p_vol_db, p_misra = op
            seg_a = _apply_edge_fades_segment(rendered_clauses[idx_a], fade_ms=25, sample_rate=stitch_sr)
            seg_b = _apply_edge_fades_segment(rendered_clauses[idx_b], fade_ms=25, sample_rate=stitch_sr)
            phrase_audio = (seg_a + _make_room_tone_segment(g_ms, sample_rate=stitch_sr, channels=1) + seg_b).set_frame_rate(stitch_sr).set_channels(1)
            spliced_pauses_log.append({"type": g_type, "ms": g_ms})
            if abs(p_vol_db) >= 0.05 and len(phrase_audio) > 40:
                phrase_audio = phrase_audio + p_vol_db
            (even_segments if p_misra else odd_segments).append(phrase_audio)
            assembled_audio = assembled_audio + phrase_audio
        elif kind == "phrase_single":
            _, idx_s, p_vol_db, p_misra = op
            phrase_audio = _apply_edge_fades_segment(rendered_clauses[idx_s], fade_ms=25, sample_rate=stitch_sr).set_frame_rate(stitch_sr).set_channels(1)
            if abs(p_vol_db) >= 0.05 and len(phrase_audio) > 40:
                phrase_audio = phrase_audio + p_vol_db
            (even_segments if p_misra else odd_segments).append(phrase_audio)
            assembled_audio = assembled_audio + phrase_audio

    # Final vocal decay and room settling tail
    if len(assembled_audio) > 100:
        assembled_audio = assembled_audio.fade_out(15 if resolved_content_mode == "word" else 30)
    tail_silence_ms = 120 if resolved_content_mode == "word" else 400
    assembled_audio = assembled_audio + _make_room_tone_segment(tail_silence_ms, sample_rate=stitch_sr, channels=1)
    if isinstance(telemetry_out, dict):
        telemetry_out["spliced_pauses"] = spliced_pauses_log
        telemetry_out["spliced_pause_count"] = len(spliced_pauses_log)
        telemetry_out["spliced_pause_total_ms"] = sum(int(p.get("ms", 0)) for p in spliced_pauses_log)
        pre_closer_hits = [int(p.get("ms", 0)) for p in spliced_pauses_log if p.get("type") == "pre_closer"]
        if pre_closer_hits:
            telemetry_out["pre_closer_pause_ms"] = pre_closer_hits[-1]
        telemetry_out["spoken_text_sent"] = "\n".join(spoken_lines_meta).strip()
        dedup_ov: List[Dict[str, str]] = []
        seen_ov = set()
        for ov in override_events_meta:
            ok = (str(ov.get("from") or ""), str(ov.get("to") or ""), str(ov.get("source") or ""))
            if ok not in seen_ov and any(ok):
                seen_ov.add(ok)
                dedup_ov.append({"from": ok[0], "to": ok[1], "source": ok[2]})
        telemetry_out["overrides_applied"] = dedup_ov
    return assembled_audio, odd_segments, even_segments, all_applied_phonetics, round(phonetic_total_ms, 2)

async def synthesize_shayari_pipeline(
    units: list[dict],
    engine: str = "edge_tts",
    voice_key: str = "hi-IN-MadhurNeural",
    emotion_key: str = "neutral",
    emotion_intensity: str = "balanced",
    reciter_style: Optional[str] = None,
    speed: float = 0.96,
    pitch: int = 0,
    pitch_hz: Optional[int] = None,
    tempo: Optional[float] = None,
    pause_scale: float = 1.00,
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
    protected_terms: Optional[List[str]] = None,
    pronunciation_lexicon: Optional[List[Dict[str, Any]]] = None,
    content_mode: str = "auto",
    return_dry_master: bool = False,
    capture_dry_stem: bool = False,
    skip_self_learning: bool = False,
    auto_emotional_flow: bool = False,
    voice_role: Optional[str] = None,
    extra_voices: Optional[List[Dict[str, Any]]] = None,
    strict_provider: bool = False,
    include_rhythm_critique: bool = False,
    poem_overrides: Optional[Any] = None,
    pacing_preset: Optional[Dict[str, Any]] = None,
    pacing_preset_id: Optional[str] = None,
    studio_profile: Optional[Dict[str, Any]] = None,
    pace_bias: str = "poetic",
    google_api_key: Optional[str] = None,
    azure_api_key: Optional[str] = None,
    azure_region: Optional[str] = None,
    allow_quota_debit: bool = True,
    allow_owner_learning: bool = True,
    key_source: str = "owner",
) -> Tuple[Path, float, int, Dict[str, Any]]:
    """
    100% Cloud Neural Shayari Recitation Pipeline:
      1. Resolves verified Google Chirp 3: HD + Azure F0 + Edge-TTS fallback actor mapping (zero local GPU/XTTS execution).
      2. Routes full poetry through: Quota Guard -> Google Chirp 3: HD -> Azure AI Speech F0 -> edge-tts fallback.
      3. Joins PCM stanzas at 48 kHz (cloud) or 44.1 kHz (edge-tts) with micro-pitch shaping on Chirp 3,
         single-pass broadcast crispness DSP, and -16.0 LUFS mastering.
      4. Mixes Soundscape with -4.5 dB auto-ducking and attaches `tts_engine` telemetry.
    """
    from backend.emotion_engine import get_emotion_profile
    from backend.voice_registry import resolve_cloud_voice_mapping

    preset = get_emotion_profile(emotion_key)
    voice_info = resolve_voice_info(voice_key, extra_voices=extra_voices)
    eq_voice_info = dict(voice_info)
    synth_voice_info = dict(voice_info)

    raw_vid = str(voice_key or "").strip()
    canonical_vid = str(voice_info.get("id", raw_vid)).strip()
    cloud_map = resolve_cloud_voice_mapping(canonical_vid, voice_info)
    edge_actor = cloud_map["edge_voice_name"]
    locale = cloud_map["locale"] or str(voice_info.get("locale") or "hi-IN")
    actual_voice = edge_actor
    using_xtts = False
    using_local_indic = False
    is_cloned_req = False

    # Preserve each studio voice's exact target compiler/script family while executing strictly in the cloud
    compiler_name = str(voice_info.get("compiler") or "").strip().lower()
    if canonical_vid == "jay-poetic-ai" or compiler_name == "hi_in_jay":
        target_compiler = "hi_in_jay"
    elif locale.startswith("ur-") or compiler_name == "ur_script":
        target_compiler = "ur_script"
    elif locale.startswith("en-") or compiler_name == "en_in_roman":
        target_compiler = "en_in_roman"
    else:
        target_compiler = "hi_in_sahityik"

    synth_voice_info.update({
        "id": canonical_vid,
        "use_xtts": False,
        "is_cloned": False,
        "is_cloud_fallback": bool(voice_info.get("engine") in ("local_veena", "local_svara", "cloned", "XTTS-v2-Clone")),
        "engine": "edge_tts",
        "synthesis_voice_id": edge_actor,
        "locale": locale,
        "language": voice_info.get("language") or ("Urdu" if locale.startswith("ur-") else ("Hinglish" if locale.startswith("en-") else "Hindi")),
        "compiler": target_compiler,
        "google_language_code": cloud_map["google_language_code"],
        "google_voice_name": cloud_map["google_voice_name"],
        "azure_voice_name": cloud_map["azure_voice_name"],
        "edge_fallback_voice_id": edge_actor,
    })
    if synth_voice_info["is_cloud_fallback"]:
        eq_voice_info["is_cloud_fallback"] = True
    script_routing = f"100% Cloud Neural • {cloud_map['google_voice_name']} → {cloud_map['azure_voice_name']} → {edge_actor}"

    norm_script_mode = (script_mode or "").strip().lower()

    effective_soundscape = soundscape_id
    effective_volume = float(soundscape_volume) if soundscape_volume is not None else 45.0
    if not add_ambient and soundscape_id != "none":
        effective_soundscape = "none"

    current_profile = get_voice_learned_profile(voice_key)

    resolved_emotion = resolve_emotion_key(emotion_key) if bool(auto_emotional_flow) else "neutral"
    if not bool(auto_emotional_flow):
        emotion_intensity = "balanced"
    from backend.pitch_delivery import clamp_pitch_hz, clamp_tempo, get_pitch_delivery_profile
    from backend.pronunciation_engine import resolve_engine_group
    from backend.gemini_emotion_director import build_flow_plan_summary, direct_recitation_flow

    engine_group = resolve_engine_group(voice_key, synth_voice_info)
    canonical_vid = str(voice_info.get("id") or voice_key or "").strip()
    preset = get_emotion_profile(
        resolved_emotion,
        engine_group=engine_group,
        voice_id=canonical_vid,
        voice_role=voice_role,
    )
    effective_speed = clamp_tempo(tempo if tempo is not None else speed)
    effective_pitch = clamp_pitch_hz(pitch_hz if pitch_hz is not None else pitch)
    effective_pause_scale = max(0.55, min(1.80, round(float(pause_scale if pause_scale is not None else 1.00), 2)))
    delivery_profile = get_pitch_delivery_profile(
        pitch_hz=effective_pitch,
        voice_id=canonical_vid,
        tempo=effective_speed,
        voice_meta=synth_voice_info,
    )
    effective_style = delivery_profile["style_label"] if not bool(auto_emotional_flow) else resolved_emotion
    acoustic_profile = get_emotion_acoustic_profile(resolved_emotion) if bool(auto_emotional_flow) else "neutral"
    effective_duck = bool(auto_duck)

    from backend.emotion_engine import apply_emotion_dsp
    from backend.voice_profiles import get_voice_acoustic_profile
    vp_sig = get_voice_acoustic_profile(
        eq_voice_info.get("id") or actual_voice,
        is_cloud_fallback=bool(eq_voice_info.get("is_cloud_fallback")),
    )
    v_rate = int(vp_sig.get("rate_offset", voice_info.get("rate_offset", 0)) or 0)
    v_pitch = int(vp_sig.get("pitch_offset", voice_info.get("pitch_offset", 0)) or 0)
    if bool(auto_emotional_flow):
        base_overall_prosody = compute_emotion_prosody(
            emotion_key=resolved_emotion,
            intensity_key=emotion_intensity,
            base_rate=v_rate,
            base_pitch=v_pitch,
            manual_speed=1.00,
            manual_pitch=effective_pitch,
            engine_group=engine_group,
            voice_id=canonical_vid,
            voice_role=voice_role,
        )
        overall_desired_mult = max(0.68, min(1.42, max(0.75, 1.0 + (base_overall_prosody.final_rate / 100.0)) * effective_speed))
        overall_pitch_val = int(base_overall_prosody.final_pitch)
        overall_pitch_str = base_overall_prosody.pitch_str
    else:
        overall_desired_mult = max(0.72, min(1.32, max(0.75, 1.0 + (v_rate / 100.0)) * effective_speed))
        overall_pitch_val = max(-10, min(10, int(v_pitch) + int(effective_pitch)))
        overall_pitch_str = f"{overall_pitch_val:+d}Hz"
    overall_rate_pct = int(round((overall_desired_mult - 1.0) * 100))
    overall_rate_str = f"{overall_rate_pct:+d}%"

    render_uuid = uuid.uuid4().hex[:12]
    output_path = OUTPUT_STATIC_DIR / f"{render_uuid}.mp3"

    from backend.pacing_presets import detect_content_format, record_auto_studio_cadence, resolve_pacing_preset

    flow_source_text = full_script or "\n".join(str(u.get("text") or "") for u in units if u.get("type") == "phrase")
    detected_format = detect_content_format(flow_source_text, requested_mode=content_mode)
    resolved_content_mode = str(content_mode or "auto").strip().lower()
    if resolved_content_mode == "auto":
        resolved_content_mode = next(
            (str(u.get("content_mode")) for u in units if u.get("content_mode")),
            detected_format,
        )

    flow_plan = None
    if bool(auto_emotional_flow) and resolved_content_mode != "word" and flow_source_text.strip():
        flow_plan = await asyncio.to_thread(
            direct_recitation_flow,
            text=flow_source_text,
            selected_mood=resolved_emotion,
            content_mode=resolved_content_mode,
            voice_id=voice_key,
            script_mode=norm_script_mode or script_mode,
            voice_role=voice_role,
            reciter_style=reciter_style,
        )
    flow_plan_summary = build_flow_plan_summary(flow_plan) if flow_plan else {
        "enabled": False,
        "detected_format": resolved_content_mode,
        "selected_mood": resolved_emotion,
        "engine_group": engine_group,
        "tier_used": "off",
        "segment_count": sum(1 for u in units if u.get("type") == "phrase"),
        "mood_arc": [],
    }

    # Build stanza/line text cleanly from units for full-poem cloud synthesis (Google Chirp 3 / Azure F0)
    stanza_lines: List[str] = []
    for u in units:
        ut = u.get("type")
        if ut == "phrase":
            pt = str(u.get("text") or "").strip()
            if pt:
                stanza_lines.append(pt)
        elif ut == "pause" and u.get("pause_type") in ("stanza", "scene_break", "sher"):
            if stanza_lines and stanza_lines[-1] != "":
                stanza_lines.append("")
    cloud_raw_text = "\n".join(stanza_lines).strip() or (full_script or "").strip()
    resolved_pacing_preset: Optional[Dict[str, Any]] = dict(pacing_preset) if isinstance(pacing_preset, dict) else None
    if resolved_pacing_preset is None and pacing_preset_id and str(pacing_preset_id).strip() not in ("", "default"):
        try:
            resolved_pacing_preset, _, _ = resolve_pacing_preset(
                str(pacing_preset_id).strip(),
                text=cloud_raw_text or flow_source_text,
                content_mode=detected_format,
                emotion=resolved_emotion,
            )
        except Exception:
            resolved_pacing_preset = None

    override_protected: List[str] = list(protected_terms or [])
    if poem_overrides:
        from backend.pronunciation_engine import normalize_poem_overrides
        for _po in normalize_poem_overrides(poem_overrides):
            _pw = str(_po.get("word") or "").strip()
            if _pw and _pw not in override_protected:
                override_protected.append(_pw)

    studio_prof = dict(studio_profile) if isinstance(studio_profile, dict) else None
    from backend.voice_registry import normalize_studio_pace_bias
    eff_pace_bias = normalize_studio_pace_bias((studio_prof or {}).get("pace_bias") or pace_bias)
    chirp_clean_text = build_chirp_clean_text(full_script, units=units)
    chirp_speaking_rate = (
        float(studio_prof["speaking_rate"])
        if (studio_prof and studio_prof.get("engine") == "google-chirp3-hd" and studio_prof.get("speaking_rate"))
        else compute_chirp3_speaking_rate(
            content_mode=detected_format,
            style_hint=effective_style,
            locale=cloud_map["google_language_code"],
            requested_speed=effective_speed,
            pacing_preset=resolved_pacing_preset,
            pace_bias=eff_pace_bias,
        )
    )
    cloud_prepared_text = chirp_clean_text

    # Phase 1 + Auto Studio Mode Router
    req_eng_low = str(engine or "").strip().lower()
    if resolved_content_mode == "word" and not strict_provider and not studio_prof:
        provider_chain = ["edge-tts"]
    elif studio_prof and studio_prof.get("engine") in ("google-chirp3-hd", "azure-f0"):
        st_eng = str(studio_prof["engine"])
        st_fb = str(studio_prof.get("fallback_engine") or "edge-tts")
        if strict_provider:
            provider_chain = [st_eng]
        else:
            provider_chain = []
            for cand in (st_eng, st_fb, "edge-tts"):
                if cand and cand not in provider_chain:
                    provider_chain.append(cand)
    elif req_eng_low in ("chirp3_hd", "google-chirp3-hd", "google", "chirp3"):
        provider_chain = ["google-chirp3-hd"] if strict_provider else ["google-chirp3-hd", "azure-f0", "edge-tts"]
    elif req_eng_low in ("azure-f0", "azure", "azure_speech"):
        provider_chain = ["azure-f0"] if strict_provider else ["azure-f0", "edge-tts"]
    else:
        provider_chain = ["edge-tts"]

    assembled_speech: Optional[AudioSegment] = None
    odd_segs: List[AudioSegment] = []
    even_segs: List[AudioSegment] = []
    applied_phonetics: List[Dict[str, str]] = []
    flow_telemetry: Dict[str, Any] = {}
    actual_tts_engine = "edge-tts"
    cloud_actor_used = edge_actor
    failover_trace: List[Dict[str, Any]] = []
    extracted_pacing_preset: Optional[Dict[str, Any]] = None
    chirp_telemetry: Dict[str, Any] = {}
    azure_telemetry: Dict[str, Any] = {}

    for candidate_engine in provider_chain:
        if candidate_engine == "google-chirp3-hd" and chirp_clean_text:
            g_target_vid = canonical_vid
            g_target_rate = chirp_speaking_rate
            if studio_prof:
                if studio_prof.get("engine") == "google-chirp3-hd":
                    g_target_vid = str(studio_prof.get("voice_id") or canonical_vid)
                    g_target_rate = float(studio_prof.get("speaking_rate") or chirp_speaking_rate)
                elif studio_prof.get("fallback_engine") == "google-chirp3-hd" and studio_prof.get("fallback_voice_id"):
                    g_target_vid = str(studio_prof["fallback_voice_id"])
            try:
                g_seg, g_rules, g_voice = await synthesize_google_chirp3_hd(
                    text=chirp_clean_text,
                    voice_id=g_target_vid,
                    voice_meta=synth_voice_info,
                    speaking_rate=g_target_rate,
                    content_mode=detected_format,
                    style_hint=effective_style,
                    pacing_preset=resolved_pacing_preset,
                    lexicon_entries=pronunciation_lexicon,
                    poem_overrides=poem_overrides,
                    pace_bias=eff_pace_bias,
                    telemetry_out=chirp_telemetry,
                    api_key=google_api_key,
                    allow_quota_debit=bool(allow_quota_debit),
                )
                # Extract ghazal/story cadence immediately from dry pre-music PCM (Owner learning only)
                try:
                    from backend.pacing_presets import extract_ghazal_pacing_from_dry_pcm
                    extracted_pacing_preset = extract_ghazal_pacing_from_dry_pcm(
                        g_seg,
                        text=chirp_clean_text or full_script,
                    )
                    if allow_owner_learning:
                        record_auto_studio_cadence(
                            g_seg,
                            text=chirp_clean_text or full_script,
                            content_mode=detected_format,
                            emotion=resolved_emotion,
                            source="chirp3_hd",
                        )
                except Exception:
                    extracted_pacing_preset = None
                assembled_speech = g_seg
                odd_segs = [g_seg]
                even_segs = []
                applied_phonetics = [
                    {
                        "word": str(r.get("display") or r.get("word") or ""),
                        "spoken": str(r.get("to") or r.get("spoken") or ""),
                        "to": str(r.get("to") or r.get("spoken") or ""),
                        "ipa": str(r.get("ipa") or ""),
                        "source": str(r.get("source") or "base"),
                    }
                    for r in g_rules
                    if r.get("display") or r.get("spoken") or r.get("to")
                ]
                actual_tts_engine = "google-chirp3-hd"
                cloud_actor_used = g_voice
                break
            except CloudProviderFailover as g_fail:
                failover_trace.append({"provider": "google-chirp3-hd", "reason": g_fail.reason, "status": g_fail.status_code})
                if strict_provider:
                    raise ValueError(g_fail.reason)
                continue
        elif candidate_engine == "azure-f0" and chirp_clean_text:
            az_target_vid = canonical_vid
            az_rate_use = "-4%" if detected_format == "story" else "-8%"
            az_pitch_use = "-1%" if detected_format == "story" else "-2%"
            az_style_use: Optional[str] = None
            if studio_prof:
                if studio_prof.get("engine") == "azure-f0":
                    az_target_vid = str(studio_prof.get("voice_id") or canonical_vid)
                    az_rate_use = str(studio_prof.get("ssml_rate") or az_rate_use)
                    az_pitch_use = str(studio_prof.get("ssml_pitch") or az_pitch_use)
                    az_style_use = studio_prof.get("ssml_style")
                elif studio_prof.get("fallback_engine") == "azure-f0" and studio_prof.get("fallback_voice_id"):
                    az_target_vid = str(studio_prof["fallback_voice_id"])
                    if az_target_vid in ("hi-IN-SwaraNeural", "en-IN-NeerjaNeural"):
                        az_style_use = "empathetic"
            else:
                az_target_vid = str(cloud_map.get("azure_voice_name") or canonical_vid)
                az_rate_use = overall_rate_str if abs(overall_rate_pct) > 0 else az_rate_use
                az_pitch_use = f"{overall_pitch_val:+d}%" if abs(overall_pitch_val) > 0 else az_pitch_use
                if az_target_vid in ("hi-IN-SwaraNeural", "en-IN-NeerjaNeural"):
                    az_style_use = "empathetic"
            try:
                az_seg, az_rules, az_voice = await synthesize_azure_f0(
                    text=chirp_clean_text,
                    voice_id=az_target_vid,
                    voice_meta=synth_voice_info,
                    rate_str=az_rate_use,
                    pitch_str=az_pitch_use,
                    content_mode=detected_format,
                    ssml_style=az_style_use,
                    lexicon_entries=pronunciation_lexicon,
                    poem_overrides=poem_overrides,
                    telemetry_out=azure_telemetry,
                    api_key=azure_api_key,
                    azure_region=azure_region,
                    allow_quota_debit=bool(allow_quota_debit),
                )
                try:
                    from backend.pacing_presets import extract_ghazal_pacing_from_dry_pcm
                    extracted_pacing_preset = extract_ghazal_pacing_from_dry_pcm(
                        az_seg,
                        text=chirp_clean_text or full_script,
                    )
                    if allow_owner_learning:
                        record_auto_studio_cadence(
                            az_seg,
                            text=chirp_clean_text or full_script,
                            content_mode=detected_format,
                            emotion=resolved_emotion,
                            source="azure_f0",
                        )
                except Exception:
                    extracted_pacing_preset = None
                assembled_speech = az_seg
                odd_segs = [az_seg]
                even_segs = []
                applied_phonetics = [
                    {
                        "word": str(r.get("display") or r.get("word") or ""),
                        "spoken": str(r.get("to") or r.get("spoken") or ""),
                        "to": str(r.get("to") or r.get("spoken") or ""),
                        "ipa": str(r.get("ipa") or ""),
                        "source": str(r.get("source") or "base"),
                    }
                    for r in az_rules
                    if r.get("display") or r.get("spoken") or r.get("to")
                ]
                actual_tts_engine = "azure-f0"
                cloud_actor_used = az_voice
                break
            except CloudProviderFailover as az_fail:
                failover_trace.append({"provider": "azure-f0", "reason": az_fail.reason, "status": az_fail.status_code})
                if strict_provider:
                    raise ValueError(az_fail.reason)
                continue
        elif candidate_engine == "edge-tts":
            assembled_speech, odd_segs, even_segs, applied_phonetics, phonetic_ms = await synthesize_single_pass(
                units=units,
                engine="edge_tts",
                actual_voice=edge_actor,
                locale=locale,
                effective_speed=effective_speed,
                effective_pitch=effective_pitch,
                preset=preset,
                profile=current_profile,
                voice_info=synth_voice_info,
                emotion_key=resolved_emotion,
                emotion_intensity=emotion_intensity,
                source_script=source_script,
                eq_voice_info=eq_voice_info,
                script_mode=norm_script_mode,
                requested_voice_key=voice_key,
                protected_terms=protected_terms,
                pronunciation_lexicon=pronunciation_lexicon,
                pause_scale=effective_pause_scale,
                content_mode=resolved_content_mode,
                flow_plan=flow_plan,
                engine_group=engine_group,
                voice_role=voice_role,
                telemetry_out=flow_telemetry,
                auto_emotional_flow=bool(auto_emotional_flow),
                poem_overrides=poem_overrides,
                pacing_preset=resolved_pacing_preset,
                azure_api_key=azure_api_key,
                azure_region=azure_region,
            )
            actual_tts_engine = "edge-tts"
            cloud_actor_used = edge_actor
            break

    if assembled_speech is None:
        raise RuntimeError("All cloud TTS providers failed to synthesize audio.")

    studio_fallback_reason = (
        "; ".join(f"{t.get('provider')}: {t.get('reason')}" for t in failover_trace)
        if failover_trace and studio_prof and actual_tts_engine != studio_prof.get("engine")
        else None
    )
    studio_quota_exhausted = bool(
        (studio_prof or req_eng_low in ("chirp3_hd", "google-chirp3-hd", "google", "chirp3", "azure-f0", "azure", "azure_speech"))
        and actual_tts_engine == "edge-tts"
        and failover_trace
    )
    effective_engine_log = f"{actual_tts_engine}({cloud_actor_used})"
    actual_tempo = float(effective_speed)
    actual_pitch_hz = int(effective_pitch)
    actual_delivery_meta = delivery_profile
    actual_badge_voice = str(voice_info.get("name", cloud_actor_used))
    actual_rate_str: Optional[str] = None
    actual_pitch_log = f"{effective_pitch:+d}Hz"
    if actual_tts_engine == "google-chirp3-hd":
        raw_chirp_rate = chirp_telemetry.get("speaking_rate") or (studio_prof or {}).get("speaking_rate") or chirp_speaking_rate
        actual_tempo = round(float(raw_chirp_rate), 3)
        pct_delta = int(round((actual_tempo - 1.0) * 100))
        actual_rate_str = f"{pct_delta:+d}%"
        actual_pitch_hz = 0
        actual_pitch_log = "0Hz"
        studio_role = str(
            (studio_prof or {}).get("role_tag")
            or (studio_prof or {}).get("label")
            or "Chirp 3: HD Studio"
        )
        actual_badge_voice = str((studio_prof or {}).get("label") or voice_info.get("name", cloud_actor_used))
        actual_delivery_meta = {
            **delivery_profile,
            "style_label": studio_role,
            "pitch_hz": 0,
            "recommended_tempo": actual_tempo,
        }
    elif actual_tts_engine == "azure-f0":
        from backend.voice_registry import _ssml_pct_to_rate

        az_rate_s = str(azure_telemetry.get("ssml_rate") or (studio_prof or {}).get("ssml_rate") or "0%")
        az_pitch_s = str(azure_telemetry.get("ssml_pitch") or (studio_prof or {}).get("ssml_pitch") or "0%")
        actual_tempo = round(float(_ssml_pct_to_rate(az_rate_s)), 3)
        actual_rate_str = az_rate_s
        actual_pitch_hz = 0
        actual_pitch_log = f"SSML {az_pitch_s}" if az_pitch_s not in ("0%", "+0%", "-0%", "0Hz") else "0Hz"
        studio_role = str(
            (studio_prof or {}).get("role_tag")
            or (studio_prof or {}).get("label")
            or "Azure F0 Studio"
        )
        actual_badge_voice = str((studio_prof or {}).get("label") or voice_info.get("name", cloud_actor_used))
        actual_delivery_meta = {
            **delivery_profile,
            "style_label": studio_role,
            "pitch_hz": 0,
            "recommended_tempo": actual_tempo,
        }
    playback_meta = {
        "voice_rendered": f"{(studio_prof or {}).get('label') if (studio_prof and actual_tts_engine == studio_prof.get('engine')) else voice_info.get('name', cloud_actor_used)}",
        "voice_id": canonical_vid,
        "actual_voice": cloud_actor_used,
        "cloud_voice_id": cloud_actor_used,
        "studio_voice_selected": cloud_actor_used if actual_tts_engine in ("google-chirp3-hd", "azure-f0") else None,
        "tuning_summary": (studio_prof or {}).get("tuning_summary") if (studio_prof and actual_tts_engine == studio_prof.get("engine")) else None,
        "studio_fallback_reason": studio_fallback_reason,
        "tts_engine": actual_tts_engine,
        "engine_used": effective_engine_log,
        "chars_billed": int(
            (chirp_telemetry.get("chars_billed") or 0)
            if actual_tts_engine == "google-chirp3-hd"
            else ((azure_telemetry.get("chars_billed") or 0) if actual_tts_engine == "azure-f0" else 0)
        ),
        "extracted_pacing_preset": extracted_pacing_preset,
        "pacing_preset_applied": resolved_pacing_preset,
        "detected_format": detected_format,
        "studio_quota_exhausted": studio_quota_exhausted,
        "failover_trace": failover_trace,
        "engine_group": engine_group,
        "requested_voice": voice_key,
        "reciter_style": effective_style,
        "speed": actual_tempo,
        "tempo": actual_tempo,
        "pitch": actual_pitch_hz,
        "pitch_hz": actual_pitch_hz,
        "delivery_meta": actual_delivery_meta,
        "pause_scale": effective_pause_scale,
        "emotion": resolved_emotion,
        "emotion_intensity": emotion_intensity,
        "script_routing": script_routing,
        "script_mode": script_mode,
        "content_mode": resolved_content_mode,
        "auto_emotional_flow": bool(auto_emotional_flow),
        "flow_plan_summary": flow_plan_summary,
        "soundscape_id": effective_soundscape or "none",
        "soundscape_volume": effective_volume,
        "auto_duck": effective_duck,
        "badge_text": (
            f"Voice: {actual_badge_voice} | 🎭 {actual_delivery_meta['style_label']} | "
            f"⏱️ {actual_tempo:.2f}x | ⏸️ {effective_pause_scale:.2f}x | 🎵 {actual_pitch_log}"
        ),
    }
    playback_meta["flow_pauses_telemetry"] = flow_telemetry
    if actual_tts_engine == "edge-tts":
        playback_meta["spoken_text_sent"] = str(flow_telemetry.get("spoken_text_sent") or "").strip()
        playback_meta["overrides_applied"] = list(flow_telemetry.get("overrides_applied") or [])
        playback_meta["dsp_mode"] = "edge_dsp"
    elif actual_tts_engine in ("google-chirp3-hd", "azure-f0"):
        is_az = actual_tts_engine == "azure-f0"
        tel_ref = azure_telemetry if is_az else chirp_telemetry
        playback_meta["chirp_voice" if not is_az else "azure_voice"] = str(tel_ref.get("azure_voice" if is_az else "chirp_voice") or cloud_actor_used)
        if not is_az:
            playback_meta["speaking_rate"] = float(tel_ref.get("speaking_rate") or chirp_speaking_rate)
        else:
            from backend.voice_registry import _ssml_pct_to_rate
            playback_meta["speaking_rate"] = _ssml_pct_to_rate(str(tel_ref.get("ssml_rate") or "0%"))
            playback_meta["ssml_rate"] = tel_ref.get("ssml_rate")
            playback_meta["ssml_pitch"] = tel_ref.get("ssml_pitch")
            playback_meta["ssml_style"] = tel_ref.get("ssml_style")
        playback_meta["chunk_count"] = int(tel_ref.get("chunk_count") or 1)
        playback_meta["dsp_mode"] = "clean_hd_normalize_only"
        playback_meta["studio_pace_bias"] = str(tel_ref.get("studio_pace_bias") or eff_pace_bias)
        if not is_az and tel_ref.get("chirp_input_mode"):
            playback_meta["chirp_input_mode"] = str(tel_ref["chirp_input_mode"])
        playback_meta["spoken_text_sent"] = str(tel_ref.get("spoken_text_sent") or chirp_clean_text or "").strip()
        raw_ov_cloud = [
            {
                "from": str(r.get("display") or r.get("word") or ""),
                "to": str(r.get("to") or r.get("spoken") or ""),
                "source": str(r.get("source") or "base"),
            }
            for r in applied_phonetics
            if r.get("display") or r.get("word") or r.get("spoken") or r.get("to")
        ]
        seen_cloud_ov = set()
        dedup_ov_cloud: List[Dict[str, str]] = []
        for ev in raw_ov_cloud:
            k_ev = (ev["from"], ev["to"], ev["source"])
            if k_ev not in seen_cloud_ov and (ev["from"] or ev["to"]):
                seen_cloud_ov.add(k_ev)
                dedup_ov_cloud.append(ev)
        playback_meta["overrides_applied"] = dedup_ov_cloud

    # De-duplicate applied phonetics
    seen_words = set()
    unique_phonetics = []
    for fix in applied_phonetics:
        w = fix.get("word", "").lower()
        if w not in seen_words:
            seen_words.add(w)
            unique_phonetics.append(fix)
    playback_meta["applied_phonetics"] = unique_phonetics

    critique: Optional[Dict[str, Any]] = None
    if bool(include_rhythm_critique):
        critique = await asyncio.to_thread(
            analyze_poetic_rhythm,
            audio_segment=assembled_speech,
            full_text=full_script,
            odd_segments=odd_segs,
            even_segments=even_segs,
        )
        critique["pass_count"] = 1

    is_baseline_manual_knobs = (
        not is_sample
        and (0.92 <= effective_speed <= 1.08)
        and (0.90 <= effective_pause_scale <= 1.10)
        and effective_pitch == 0
    )
    is_jay_recitation = (
        not skip_self_learning
        and (voice_key == "jay-poetic-ai" or voice_info.get("id") == "jay-poetic-ai" or actual_voice == "jay-poetic-ai" or engine in ["jay", "Jay Self-Learning"])
    )
    if is_jay_recitation:
        from backend.jay_learner import jay_instance, count_syllables_hindi_urdu
        if is_baseline_manual_knobs:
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
        learned_score = float(jay_p.get("style_profiles", {}).get(emotion_key, {}).get("confidence_score", 94.0))
        if critique is not None:
            critique["score"] = learned_score
            critique["rhythm_score"] = learned_score
            critique["flaws"] = [f"Jay Learned Cadence (Lvl {jay_p['level']}) locked"]
        from backend.jay_scripts import detect_scripts
        detected_scripts = detect_scripts(full_script)
        playback_meta["detected_scripts"] = detected_scripts
        playback_meta["jay"] = {
            "level": jay_p["level"],
            "total_recitations": jay_p["total_recitations"],
            "preferred_register": jay_p["preferred_register"],
            "detected_scripts": detected_scripts,
            "confidence_score": learned_score
        }
    elif critique is not None and not skip_self_learning and is_baseline_manual_knobs and float(critique.get("score", 0.0) or 0.0) >= 86.0:
        try:
            update_learned_profile_success(voice_key, current_profile, float(critique["score"]))
        except Exception:
            pass

    if critique is not None:
        playback_meta["rhythm_critique"] = critique

    from backend.voice_profiles import apply_voice_profile_acoustic_signature
    is_cloned_voice = bool(is_cloned_req or using_local_indic)
    cloud_sr = 48000 if actual_tts_engine in ("google-chirp3-hd", "azure-f0", "edge-tts") else 44100

    def _run_speech_mastering_sync(speech_seg: AudioSegment) -> Tuple[AudioSegment, Dict[str, Any], Optional[Dict[str, Any]]]:
        is_v1 = str(voice_role or "").strip() == "voice1_narrator"
        shaped = speech_seg
        if actual_tts_engine in ("google-chirp3-hd", "azure-f0"):
            # Bypass edge-tts pitch-shifting, formant EQ, compressor & loudnorm pumping so Studio HD engines breathe cleanly
            is_az_m = actual_tts_engine == "azure-f0"
            if return_dry_master:
                shaped = strip_dead_air_silence(shaped, keep_tail_ms=80, silence_thresh=-52)
            normed = master_clean_studio_hd_segment(shaped, sample_rate=48000)
            dbfs_val = round(float(normed.dBFS), 2) if normed.dBFS != float("-inf") else -60.0
            max_dbfs_val = round(float(normed.max_dBFS), 2) if normed.max_dBFS != float("-inf") else -60.0
            clean_meta = {
                "enabled": True,
                "dsp_mode": "clean_hd_normalize_only",
                "voice_family": "azure_f0_native" if is_az_m else "chirp3_hd_native",
                "tts_engine": actual_tts_engine,
                ("azure_voice" if is_az_m else "chirp_voice"): str(
                    (azure_telemetry.get("azure_voice") if is_az_m else chirp_telemetry.get("chirp_voice")) or cloud_actor_used
                ),
                "speaking_rate": float(playback_meta.get("speaking_rate") or chirp_speaking_rate),
                "ssml_pitch": playback_meta.get("ssml_pitch"),
                "ssml_style": playback_meta.get("ssml_style"),
                "sample_rate": 48000,
                "target_lufs": -16.5,
                "measured_rms_dbfs": dbfs_val,
                "measured_peak_dbfs": max_dbfs_val,
                "double_eq_prevented": True,
            }
            v1_clean_meta = {**clean_meta, "pre_closer_pause_ms": flow_telemetry.get("pre_closer_pause_ms", 700)} if is_v1 else None
            return normed, clean_meta, v1_clean_meta

        if actual_tts_engine == "edge-tts":
            shaped = apply_voice_profile_acoustic_signature(
                shaped,
                synth_voice_info,
                using_xtts=using_xtts,
            )
            if not is_v1 and acoustic_profile != "close_mic_intimate" and not is_cloned_req:
                shaped = apply_warm_mehfil_acoustics(
                    shaped,
                    acoustic_profile=acoustic_profile,
                    pitch_hz=effective_pitch,
                )
            if int(getattr(shaped, "frame_rate", 44100) or 44100) != 48000:
                shaped = shaped.set_frame_rate(48000).set_channels(1)
        # Single-pass broadcast crispness + pitch-adaptive EQ (and micro-pitch filter on Chirp 3: HD)
        shaped, voice_family, crisp_chain = apply_universal_crisp_warmth_dsp(
            shaped,
            voice_meta=synth_voice_info,
            is_voice1=is_v1,
            pitch_hz=effective_pitch,
            tts_engine=actual_tts_engine,
            sample_rate=cloud_sr,
        )
        if return_dry_master:
            shaped = strip_dead_air_silence(shaped, keep_tail_ms=80, silence_thresh=-50)
        normed = loudnorm_speech_to_lufs(shaped, target_lufs=-16.0, target_sample_rate=cloud_sr)
        dbfs_val = round(float(normed.dBFS), 2) if normed.dBFS != float("-inf") else -60.0
        max_dbfs_val = round(float(normed.max_dBFS), 2) if normed.max_dBFS != float("-inf") else -60.0
        vocal_master_meta = {
            "enabled": True,
            "voice_family": voice_family,
            "tts_engine": actual_tts_engine,
            "sample_rate": cloud_sr,
            "deesser_mode": "native_deesser" if _ffmpeg_supports_deesser() else "eq_notch_fallback",
            "filter_chain": crisp_chain,
            "pitch_dsp_trim": dict(delivery_profile.get("dsp_trim") or {}),
            "target_lufs": -16.0,
            "measured_rms_dbfs": dbfs_val,
            "measured_peak_dbfs": max_dbfs_val,
            "double_eq_prevented": True,
        }
        v1_dsp_meta: Optional[Dict[str, Any]] = None
        if is_v1:
            v1_dsp_meta = {
                **vocal_master_meta,
                "pre_closer_pause_ms": flow_telemetry.get("pre_closer_pause_ms", 700),
            }
        if bool(auto_emotional_flow) and actual_tts_engine == "edge-tts":
            mastered = apply_emotion_dsp(
                segment=normed,
                emotion_key=resolved_emotion,
                intensity_key=emotion_intensity,
                is_cloned=is_cloned_voice,
                pitch_delta_hz=overall_pitch_val,
                engine_group=engine_group,
                voice_id=canonical_vid,
                voice_role=voice_role,
            )
        else:
            mastered = normed
        return mastered, vocal_master_meta, v1_dsp_meta

    assembled_audio, vocal_master_meta, v1_dsp_meta = await asyncio.to_thread(_run_speech_mastering_sync, assembled_speech)
    playback_meta["vocal_mastering"] = vocal_master_meta
    if v1_dsp_meta is not None:
        playback_meta["voice1_storyteller_dsp"] = v1_dsp_meta

    if return_dry_master:
        playback_meta["_dry_audio_segment"] = assembled_audio
        dry_dur = round(len(assembled_audio) / 1000.0, 3)
        return output_path, dry_dur, 0, playback_meta

    if capture_dry_stem:
        playback_meta["_dry_stem_segment"] = assembled_audio
        playback_meta["_dry_stem_content_mode"] = resolved_content_mode

    # Soundscape Audio Mixing with Continuous Envelope Auto-Ducking (-4.5dB)
    has_active_bgm = (effective_soundscape and effective_soundscape != "none" and float(effective_volume or 0) > 0)
    mix_kwargs: Dict[str, Any] = {}
    if has_active_bgm:
        mix_kwargs = {
            "custom_intro_ms": 60 if resolved_content_mode == "word" else 220,
            "custom_outro_ms": 700 if resolved_content_mode == "word" else (1100 if is_sample else 1350),
            "custom_intro_fade_ms": 60 if resolved_content_mode == "word" else 160,
        }
    final_audio, bgm_mix_meta = await asyncio.to_thread(
        mix_voice_with_soundscape,
        voice_audio=assembled_audio,
        soundscape_id=effective_soundscape,
        bgm_volume_pct=effective_volume,
        is_sample=is_sample,
        auto_duck=effective_duck,
        **mix_kwargs,
    )
    playback_meta["bgm_mixing"] = bgm_mix_meta

    print(
        f"[AUDIO] voice={voice_key} | tts_engine={actual_tts_engine} | actor={cloud_actor_used} | "
        f"style={actual_delivery_meta['style_label']} | rate={actual_rate_str or overall_rate_str} | pitch={actual_pitch_log} | "
        f"bgm={effective_soundscape or 'none'}@{effective_volume:.0f}% | sr={cloud_sr}Hz"
    )

    if not has_active_bgm:
        out_sr = int(getattr(final_audio, "frame_rate", cloud_sr) or cloud_sr)
        if resolved_content_mode == "word":
            final_audio = AudioSegment.silent(duration=50, frame_rate=out_sr) + final_audio + AudioSegment.silent(duration=100, frame_rate=out_sr)
        else:
            final_audio = AudioSegment.silent(duration=100, frame_rate=out_sr) + final_audio + AudioSegment.silent(duration=250, frame_rate=out_sr)

    await asyncio.to_thread(final_audio.export, str(output_path), format="mp3", bitrate="192k")
    cleanup_stale_exports(OUTPUT_STATIC_DIR, max_age_seconds=3600)
    cleanup_stale_exports(EXPORTS_DIR, max_age_seconds=3600)

    duration_sec = round(len(final_audio) / 1000.0, 2)
    file_size = output_path.stat().st_size

    return output_path, duration_sec, file_size, playback_meta


async def synthesize_dual_voice_master(
    *,
    intro_text: str,
    intro_voice_key: Optional[str],
    handover_pause_ms: int = 1200,
    poem_units: list[dict],
    poem_voice_key: str = "hi-IN-MadhurNeural",
    emotion_key: str = "neutral",
    emotion_intensity: str = "balanced",
    reciter_style: Optional[str] = None,
    speed: float = 0.96,
    pitch: int = 0,
    pitch_hz: Optional[int] = None,
    tempo: Optional[float] = None,
    pause_scale: float = 1.00,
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
    protected_terms: Optional[List[str]] = None,
    pronunciation_lexicon: Optional[List[Dict[str, Any]]] = None,
    content_mode: str = "auto",
    auto_emotional_flow: bool = False,
    voice_role: Optional[str] = None,
    capture_dry_stem: bool = False,
    extra_voices: Optional[List[Dict[str, Any]]] = None,
    include_rhythm_critique: bool = False,
    engine: str = "edge_tts",
    strict_provider: bool = False,
    poem_overrides: Optional[Any] = None,
    pacing_preset: Optional[Dict[str, Any]] = None,
    pacing_preset_id: Optional[str] = None,
    studio_profile: Optional[Dict[str, Any]] = None,
    pace_bias: str = "poetic",
    google_api_key: Optional[str] = None,
    azure_api_key: Optional[str] = None,
    azure_region: Optional[str] = None,
    allow_quota_debit: bool = True,
    allow_owner_learning: bool = True,
    key_source: str = "owner",
) -> Tuple[Path, float, int, Dict[str, Any]]:
    """
    Unified Intro Story + Shayari Seamless Audio Master Pipeline:
      1. Renders dry Intro Story track (storyteller cadence, soundscape='none', normalized to -16 LUFS).
      2. Renders dry Poem track with user Pitch/Tempo/Pronunciation/Pauses (soundscape='none', -16 LUFS).
      3. Defaults Intro Story to poem_voice_key while preserving explicit intro_voice_key when supplied.
      4. Stitches [0.40s bright cover lead-in] + Intro Story + [handover_pause_ms silence] + Poem.
      5. Computes exact millisecond timeline from sample lengths (ZERO ffprobe) and mixes
         ONE continuous Soundscape across the combined master ending cleanly at -1.5 dBFS ceiling.
    """
    from backend.processor import parse_into_recitation_units
    from backend.pronunciation_engine import apply_pronunciation_rules

    poem_voice_key = str(poem_voice_key or "").strip() or str(intro_voice_key or "").strip() or "hi-IN-MadhurNeural"
    v1_voice = str(intro_voice_key or "").strip() or poem_voice_key

    v1_info = resolve_voice_info(v1_voice, extra_voices=extra_voices)
    v2_info = resolve_voice_info(poem_voice_key, extra_voices=extra_voices)
    intro_pron = apply_pronunciation_rules(
        display_text=(intro_text or "").strip(),
        voice_id=v1_voice,
        lexicon_entries=pronunciation_lexicon,
        provider="plain",
        include_curated_defaults=True,
        voice_meta=v1_info,
    )
    spoken_intro = intro_pron["plain_text"] or (intro_text or "").strip()
    intro_protected = [
        r["spoken"]
        for r in (intro_pron.get("applied_rules") or [])
        if r.get("spoken")
        and (
            r.get("source") in ("per_voice_override", "learned_global", "user_per_voice", "user_global")
            or str(r.get("source") or "").startswith("user_engine_")
            or r.get("mode") in ("syllable_break", "soft_breath", "ipa")
        )
    ]
    intro_units = parse_into_recitation_units(spoken_intro, is_auto_format=False, content_mode="story")
    if not intro_units:
        raise ValueError("Intro story contains no readable spoken words.")

    resolved_poem_emo = resolve_emotion_key(emotion_key)
    v1_story_emotion = "friendly" if resolved_poem_emo in ("happy", "excited", "friendly") else "narration"
    _has_local_gpu = False
    if v1_info.get("engine") in ("local_veena", "local_svara") or v2_info.get("engine") in ("local_veena", "local_svara"):
        from backend.local_indic_tts import is_local_indic_tts_available
        _has_local_gpu = is_local_indic_tts_available()
    local_sync_dual = (
        _has_local_gpu
        or bool(v1_info.get("use_xtts") or v1_info.get("is_cloned") or v2_info.get("use_xtts") or v2_info.get("is_cloned"))
    )
    resolved_poem_role = (
        str(voice_role).strip()
        if voice_role and str(voice_role).strip() and str(voice_role).strip() != "voice1_narrator"
        else "voice2_poet"
    )

    from backend.pitch_delivery import clamp_pitch_hz, clamp_tempo
    resolved_poem_tempo = clamp_tempo(tempo if tempo is not None else speed)
    resolved_poem_pitch = clamp_pitch_hz(pitch_hz if pitch_hz is not None else pitch)

    v1_studio_profile: Optional[Dict[str, Any]] = None
    if isinstance(studio_profile, dict):
        v1_studio_profile = dict(studio_profile)
        try:
            from backend.voice_registry import resolve_studio_voice_profile
            v1_sp = resolve_studio_voice_profile(
                str(v1_studio_profile.get("voice_id") or v1_voice or "smart_auto"),
                language=str(v1_info.get("locale") or v1_studio_profile.get("lang") or "hi"),
                content_format="story",
                mood=v1_story_emotion,
                has_chirp_key=True,
                has_azure_key=True,
                gender_hint=str(v1_info.get("gender") or v1_studio_profile.get("gender") or ""),
                pace_bias=pace_bias,
            )
            if str(v1_sp.get("voice_id") or "") == str(v1_studio_profile.get("voice_id") or ""):
                v1_studio_profile = v1_sp
            else:
                v1_studio_profile["content_format"] = "story"
                v1_studio_profile["speaking_rate"] = v1_studio_profile.get("story_rate") or v1_studio_profile.get("speaking_rate")
        except Exception:
            v1_studio_profile["content_format"] = "story"
            if v1_studio_profile.get("story_rate") is not None:
                v1_studio_profile["speaking_rate"] = v1_studio_profile.get("story_rate")

    v1_coro = synthesize_shayari_pipeline(
        units=intro_units,
        engine=engine,
        voice_key=v1_voice,
        emotion_key=v1_story_emotion,
        emotion_intensity="balanced",
        speed=1.00,
        pitch=0,
        pause_scale=1.00,
        soundscape_id="none",
        soundscape_volume=0.0,
        auto_duck=False,
        add_ambient=False,
        full_script=spoken_intro,
        bypass_cache=True,
        is_sample=is_sample,
        script_mode=script_mode,
        protected_terms=intro_protected,
        pronunciation_lexicon=pronunciation_lexicon,
        content_mode="story",
        return_dry_master=True,
        skip_self_learning=True,
        auto_emotional_flow=bool(auto_emotional_flow),
        voice_role="voice1_narrator",
        extra_voices=extra_voices,
        strict_provider=strict_provider,
        include_rhythm_critique=False,
        poem_overrides=poem_overrides,
        pacing_preset=pacing_preset,
        pacing_preset_id=pacing_preset_id,
        studio_profile=v1_studio_profile,
        pace_bias=pace_bias,
        google_api_key=google_api_key,
        azure_api_key=azure_api_key,
        azure_region=azure_region,
        allow_quota_debit=allow_quota_debit,
        allow_owner_learning=False,
        key_source=key_source,
    )

    v2_coro = synthesize_shayari_pipeline(
        units=poem_units,
        engine=engine,
        voice_key=poem_voice_key,
        emotion_key=emotion_key,
        emotion_intensity=emotion_intensity,
        reciter_style=reciter_style,
        speed=resolved_poem_tempo,
        pitch=resolved_poem_pitch,
        pitch_hz=resolved_poem_pitch,
        tempo=resolved_poem_tempo,
        pause_scale=pause_scale,
        soundscape_id="none",
        soundscape_volume=0.0,
        auto_duck=False,
        add_ambient=False,
        full_script=full_script,
        bypass_cache=bypass_cache,
        is_sample=is_sample,
        source_script=source_script,
        script_mode=script_mode,
        protected_terms=protected_terms,
        pronunciation_lexicon=pronunciation_lexicon,
        content_mode=content_mode,
        return_dry_master=True,
        skip_self_learning=False,
        auto_emotional_flow=bool(auto_emotional_flow),
        voice_role=resolved_poem_role,
        extra_voices=extra_voices,
        strict_provider=strict_provider,
        include_rhythm_critique=bool(include_rhythm_critique),
        poem_overrides=poem_overrides,
        pacing_preset=pacing_preset,
        pacing_preset_id=pacing_preset_id,
        studio_profile=studio_profile,
        pace_bias=pace_bias,
        google_api_key=google_api_key,
        azure_api_key=azure_api_key,
        azure_region=azure_region,
        allow_quota_debit=allow_quota_debit,
        allow_owner_learning=allow_owner_learning,
        key_source=key_source,
    )

    if local_sync_dual:
        _, _, _, meta_v1 = await v1_coro
        _, _, _, meta_v2 = await v2_coro
    else:
        (_, _, _, meta_v1), (_, _, _, meta_v2) = await asyncio.gather(v1_coro, v2_coro)

    # Both dry masters were already normalized to -16.0 LUFS in return_dry_master=True
    v1_seg: AudioSegment = meta_v1.pop("_dry_audio_segment").set_frame_rate(44100).set_channels(2)
    v2_seg: AudioSegment = meta_v2.pop("_dry_audio_segment").set_frame_rate(44100).set_channels(2)

    cover_ms = 400
    handover_ms = max(600, min(1600, int(handover_pause_ms or 1200)))

    cover_pad = AudioSegment.silent(duration=cover_ms, frame_rate=44100).set_channels(2)
    handover_pad = AudioSegment.silent(duration=handover_ms, frame_rate=44100).set_channels(2)
    combined_dry = cover_pad + v1_seg + handover_pad + v2_seg

    # Exact timestamps computed from PCM sample counts (zero ffprobe)
    v1_ms = len(v1_seg)
    cover_end_sec = round(cover_ms / 1000.0, 3)
    intro_start_sec = cover_end_sec
    intro_end_sec = round((cover_ms + v1_ms) / 1000.0, 3)
    handover_start_sec = intro_end_sec
    poem_start_sec = round((cover_ms + v1_ms + handover_ms) / 1000.0, 3)

    effective_soundscape = soundscape_id if add_ambient else "none"
    effective_volume = float(soundscape_volume) if soundscape_volume is not None else 45.0

    final_audio, bgm_mix_meta = await asyncio.to_thread(
        mix_voice_with_soundscape,
        voice_audio=combined_dry,
        soundscape_id=effective_soundscape,
        bgm_volume_pct=effective_volume,
        is_sample=is_sample,
        auto_duck=bool(auto_duck),
        custom_intro_ms=0,
        custom_outro_ms=1350,
        custom_intro_fade_ms=150,
    )

    total_duration_sec = round(len(final_audio) / 1000.0, 3)
    render_uuid = uuid.uuid4().hex[:12]
    output_path = OUTPUT_STATIC_DIR / f"dual_{render_uuid}.mp3"
    await asyncio.to_thread(final_audio.export, str(output_path), format="mp3", bitrate="192k")
    cleanup_stale_exports(OUTPUT_STATIC_DIR, max_age_seconds=3600)
    cleanup_stale_exports(EXPORTS_DIR, max_age_seconds=3600)

    timeline = {
        "dual_voice": True,
        "same_voice_dual": bool(v1_voice == poem_voice_key),
        "cover_end_sec": cover_end_sec,
        "intro_start_sec": intro_start_sec,
        "intro_end_sec": intro_end_sec,
        "handover_start_sec": handover_start_sec,
        "handover_pause_ms": handover_ms,
        "poem_start_sec": poem_start_sec,
        "total_duration_sec": total_duration_sec,
        "intro_voice_id": v1_voice,
        "poem_voice_id": poem_voice_key,
    }

    playback_meta = dict(meta_v2)
    intro_spoken = str(meta_v1.get("spoken_text_sent") or "").strip()
    poem_spoken = str(meta_v2.get("spoken_text_sent") or "").strip()
    if intro_spoken and poem_spoken:
        playback_meta["spoken_text_sent"] = f"{intro_spoken}\n\n{poem_spoken}"
    elif intro_spoken:
        playback_meta["spoken_text_sent"] = intro_spoken
    merged_dual_ov: List[Dict[str, str]] = []
    seen_dual_ov = set()
    for ov in list(meta_v1.get("overrides_applied") or []) + list(meta_v2.get("overrides_applied") or []):
        ok = (str(ov.get("from") or ""), str(ov.get("to") or ""), str(ov.get("source") or ""))
        if ok not in seen_dual_ov and any(ok):
            seen_dual_ov.add(ok)
            merged_dual_ov.append({"from": ok[0], "to": ok[1], "source": ok[2]})
    playback_meta["overrides_applied"] = merged_dual_ov
    playback_meta["bgm_mixing"] = bgm_mix_meta
    playback_meta["dual_voice"] = True
    playback_meta["same_voice_dual"] = bool(v1_voice == poem_voice_key)
    playback_meta["voice1_resolved"] = v1_voice
    playback_meta["voice2_resolved"] = poem_voice_key
    playback_meta["intro_voice_id"] = v1_voice
    playback_meta["intro_voice_rendered"] = meta_v1.get("voice_rendered", v1_voice)
    if meta_v1.get("vocal_mastering"):
        playback_meta["voice1_vocal_mastering"] = meta_v1["vocal_mastering"]
    if meta_v1.get("voice1_storyteller_dsp"):
        playback_meta["voice1_storyteller_dsp"] = meta_v1["voice1_storyteller_dsp"]
    playback_meta["timeline"] = timeline
    d_meta = meta_v2.get("delivery_meta") or {}
    d_style = str(d_meta.get("style_label") or f"{emotion_key.capitalize()}")
    eff_engine_lbl = str(meta_v2.get("engine_used") or engine or "edge-tts")
    is_studio_eng = eff_engine_lbl in ("google-chirp3-hd", "azure-f0")
    disp_rate = float(meta_v2.get("speaking_rate") or meta_v2.get("speed") or 0.96) if is_studio_eng else float(meta_v2.get("speed", 0.96))
    disp_pitch_lbl = "0Hz · clean HD" if (is_studio_eng or "clean" in str(meta_v2.get("dsp_mode") or "")) else f"{int(meta_v2.get('pitch_hz', resolved_poem_pitch)):+d}Hz"
    playback_meta["badge_text"] = (
        f"🎙️ {meta_v2.get('voice_rendered', poem_voice_key)} (Story + Poem) | "
        f"🎭 {d_style} | ⏱️ {disp_rate:.2f}x | 🎵 {disp_pitch_lbl}"
    )

    print(
        f"[AUDIO] dual_voice={v1_voice}->{poem_voice_key} | tts_engine={eff_engine_lbl} | "
        f"actor={meta_v2.get('voice_rendered', poem_voice_key)} | intro_ms={v1_ms} | "
        f"duration={total_duration_sec:.2f}s | bgm={effective_soundscape}@{int(effective_volume)}% | sr=44100Hz"
    )

    file_size = output_path.stat().st_size
    if capture_dry_stem:
        playback_meta["_dry_stem_segment"] = combined_dry
        playback_meta["_dry_stem_content_mode"] = content_mode
    return output_path, round(total_duration_sec, 2), file_size, playback_meta


async def master_from_dry_stem_segment(
    *,
    dry_segment: AudioSegment,
    dry_meta: Dict[str, Any],
    soundscape_id: Optional[str] = "khamoshi",
    soundscape_volume: Optional[float] = 45.0,
    auto_duck: bool = True,
    add_ambient: bool = True,
    is_sample: bool = False,
    is_dual_voice: bool = False,
    content_mode: str = "poem",
) -> Tuple[Path, float, int, Dict[str, Any]]:
    """
    Re-masters an already synthesized & crisp dry vocal stem with a different
    soundscape or volume setting without re-running TTS or vocal DSP.
    """
    effective_soundscape = (soundscape_id or "none") if add_ambient else "none"
    effective_volume = float(soundscape_volume) if soundscape_volume is not None else 45.0
    resolved_cm = str(dry_meta.get("_dry_stem_content_mode") or content_mode or "poem").strip().lower()
    has_active_bgm = bool(
        effective_soundscape
        and effective_soundscape != "none"
        and float(effective_volume or 0) > 0
    )

    if is_dual_voice:
        mix_kwargs: Dict[str, Any] = {
            "custom_intro_ms": 0,
            "custom_outro_ms": 1350,
            "custom_intro_fade_ms": 150,
        }
    elif has_active_bgm:
        mix_kwargs = {
            "custom_intro_ms": 60 if resolved_cm == "word" else 220,
            "custom_outro_ms": 700 if resolved_cm == "word" else (1100 if is_sample else 1350),
            "custom_intro_fade_ms": 60 if resolved_cm == "word" else 160,
        }
    else:
        mix_kwargs = {}

    final_audio, bgm_mix_meta = await asyncio.to_thread(
        mix_voice_with_soundscape,
        voice_audio=dry_segment,
        soundscape_id=effective_soundscape,
        bgm_volume_pct=effective_volume,
        is_sample=is_sample,
        auto_duck=bool(auto_duck),
        **mix_kwargs,
    )

    if not is_dual_voice and not has_active_bgm:
        if resolved_cm == "word":
            final_audio = AudioSegment.silent(duration=50, frame_rate=44100) + final_audio + AudioSegment.silent(duration=100, frame_rate=44100)
        else:
            final_audio = AudioSegment.silent(duration=100, frame_rate=44100) + final_audio + AudioSegment.silent(duration=250, frame_rate=44100)

    render_uuid = uuid.uuid4().hex[:12]
    prefix = "dual_" if is_dual_voice else ""
    output_path = OUTPUT_STATIC_DIR / f"{prefix}{render_uuid}.mp3"
    await asyncio.to_thread(final_audio.export, str(output_path), format="mp3", bitrate="192k")
    cleanup_stale_exports(OUTPUT_STATIC_DIR, max_age_seconds=3600)
    cleanup_stale_exports(EXPORTS_DIR, max_age_seconds=3600)

    playback_meta = dict(dry_meta)
    playback_meta.pop("_dry_stem_segment", None)
    playback_meta["soundscape_id"] = effective_soundscape or "none"
    playback_meta["soundscape_volume"] = effective_volume
    playback_meta["auto_duck"] = bool(auto_duck)
    playback_meta["bgm_mixing"] = bgm_mix_meta

    if is_dual_voice:
        total_sec = round(len(final_audio) / 1000.0, 3)
        if isinstance(playback_meta.get("timeline"), dict):
            tl = dict(playback_meta["timeline"])
            tl["total_duration_sec"] = total_sec
            playback_meta["timeline"] = tl
        dur_out = round(total_sec, 2)
    else:
        dur_out = round(len(final_audio) / 1000.0, 2)

    file_size = output_path.stat().st_size
    return output_path, dur_out, file_size, playback_meta
