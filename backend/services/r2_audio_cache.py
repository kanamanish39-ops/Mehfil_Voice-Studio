"""
Mehfil Voice Studio - Deterministic Cloudflare R2 Audio Caching Layer
=====================================================================
Content-addressed R2 audio caching across:
  - Shared Previews:      cache/shared/previews/{voice_id}/{sha256}.mp3
  - Shared Word Auditions: cache/shared/words/{voice_id}/{sha256}.mp3
  - User-Scoped Masters:  cache/users/{user_hash}/masters/{sha256}.mp3 + .json
  - User-Scoped DryStems: cache/users/{user_hash}/dry_stems/{sha256}.flac + .json

Design guarantees:
  - Zero heavyweight top-level imports (COLD_START_HEAVY safe).
  - Strict privacy: user-authored recitations/stems and private clones are ALWAYS
    partitioned by `opaque_user_hash` and never shared across accounts.
  - Strict non-blocking / zero-crash fallback: short read (2.8s) / write (5.0s)
    timeouts; any R2 failure logs a redacted warning and falls through cleanly.
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from pydub import AudioSegment

from backend.config import DATA_DIR
from backend.services.r2_storage import (
    download_media_bytes_by_key,
    head_media_exists_by_key,
    is_r2_configured,
    opaque_user_hash,
    upload_media_bytes,
)
from backend.services.security_logger import redact_sensitive_text

_log = logging.getLogger("mehfil.r2_audio_cache")

# Bump this constant whenever global DSP, normalization, or flow behavior changes
# intentionally and needs a clean bucket-wide cache invalidation.
AUDIO_CACHE_VERSION = "v3"
# Quality & mastering version specifically for Google Chirp 3: HD & Azure F0 cache isolation
CHIRP_PIPELINE_VERSION = "chirp_studio_v4"
AZURE_PIPELINE_VERSION = "azure_studio_v4"
# Isolated cache-bust version token strictly for edge-tts pronunciation & diction
EDGE_TTS_DICTION_VERSION = "edge_ghazal_v5"
_EDGE_TTS_ENGINE_ALIASES = {
    "edge-tts",
    "edge_tts",
    "edge",
    "edge-tts-forced",
    "edge_tts_dict_neutral",
    "cloud_fallback",
}

IMMUTABLE_CACHE_CONTROL = "public, max-age=2592000, immutable"
R2_CACHE_READ_TIMEOUT = (1.5, 2.8)
R2_CACHE_WRITE_TIMEOUT = (2.0, 5.0)

_DRY_STEM_FORMATS = ("flac", "wav")


def _safe_segment_slug(val: Optional[str], fallback: str = "default") -> str:
    raw = str(val or "").strip()
    cleaned = re.sub(r"[^A-Za-z0-9_.\-]+", "_", raw).strip("._-")
    return (cleaned[:64] if cleaned else fallback) or fallback


def _canonical_json(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _sha256_hex(payload: Any) -> str:
    text = payload if isinstance(payload, str) else _canonical_json(payload)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def get_dsp_version_fingerprint() -> str:
    """
    Lightweight deterministic DSP version combining `AUDIO_CACHE_VERSION`,
    `VOCAL_CRISPNESS_PROFILE`, and any local `emotion_calibration.json` state.
    """
    from backend.processor import VOCAL_CRISPNESS_PROFILE

    cal_hash = "none"
    cal_path = DATA_DIR / "emotion_calibration.json"
    try:
        if cal_path.is_file():
            cal_hash = hashlib.sha256(cal_path.read_bytes()).hexdigest()[:16]
    except Exception:
        cal_hash = "err"

    return _sha256_hex({
        "audio_cache_version": AUDIO_CACHE_VERSION,
        "vocal_crispness_profile": VOCAL_CRISPNESS_PROFILE,
        "emotion_calibration_sha16": cal_hash,
    })[:20]


def _normalize_lexicon_entries(entries: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    norm: List[Dict[str, Any]] = []
    if not isinstance(entries, list):
        return norm
    for item in entries:
        if not isinstance(item, dict):
            continue
        word = str(item.get("word") or item.get("display_word") or item.get("display") or "").strip()
        spoken = str(
            item.get("spoken_hi")
            or item.get("spoken")
            or item.get("spokenHindi")
            or item.get("pronunciation")
            or ""
        ).strip()
        spoken_ur = str(item.get("spoken_ur") or "").strip()
        spoken_en = str(item.get("spoken_en") or "").strip()
        mode = str(item.get("mode") or item.get("pronunciationMode") or "").strip()
        breath = bool(item.get("softBreathAfter") or item.get("soft_breath_after"))
        pvo = item.get("perVoiceOverrides") or item.get("per_voice_overrides") or {}
        pvm = item.get("perVoiceModes") or item.get("per_voice_modes") or {}
        peo = item.get("perEngineOverrides") or item.get("per_engine_overrides") or {}
        if not (word or spoken or spoken_ur or spoken_en or pvo or pvm or peo):
            continue
        norm.append({
            "word": word,
            "spoken": spoken,
            "spoken_ur": spoken_ur,
            "spoken_en": spoken_en,
            "mode": mode,
            "softBreathAfter": breath,
            "lock_exact": bool(item.get("lock_exact", False)),
            "perVoiceOverrides": dict(sorted(pvo.items())) if isinstance(pvo, dict) else {},
            "perVoiceModes": dict(sorted(pvm.items())) if isinstance(pvm, dict) else {},
            "perEngineOverrides": dict(sorted(peo.items())) if isinstance(peo, dict) else {},
        })
    norm.sort(key=lambda r: (r["word"], r["spoken"], r["mode"]))
    return norm


def compute_lexicon_fingerprint(
    lexicon_entries: Optional[List[Dict[str, Any]]] = None,
    *,
    include_auto_learned: bool = True,
) -> str:
    """
    Computes a deterministic SHA-256 fingerprint across global stores and custom rules.
    Set `include_auto_learned=False` for Chirp 3: HD / Azure F0 master cache keys so
    auto-learned Edge-TTS respellings never bust cached Studio HD masters.
    """
    global_fixes_sha = "none"
    jay_mem_sha = "none"
    try:
        from backend.universal_phonetics import JAY_MEMORY_FILE, PRONUNCIATION_FIXES_FILE, get_path_lock

        if PRONUNCIATION_FIXES_FILE.is_file():
            with get_path_lock(PRONUNCIATION_FIXES_FILE):
                global_fixes_sha = hashlib.sha256(PRONUNCIATION_FIXES_FILE.read_bytes()).hexdigest()[:20]
        if JAY_MEMORY_FILE.is_file():
            with get_path_lock(JAY_MEMORY_FILE):
                jay_mem_sha = hashlib.sha256(JAY_MEMORY_FILE.read_bytes()).hexdigest()[:20]
    except Exception:
        pass

    store_rev = "none"
    auto_learned_rev = "none"
    try:
        from backend.pronunciation_store import get_auto_learned_revision, get_store_revision
        store_rev = get_store_revision()
        if include_auto_learned:
            auto_learned_rev = get_auto_learned_revision()
    except Exception:
        pass

    mehfil_pack_sha = "none"
    try:
        from backend.pronunciation_engine import get_mehfil_pack_sha20
        mehfil_pack_sha = get_mehfil_pack_sha20()
    except Exception:
        pass

    return _sha256_hex({
        "fixes_sha20": global_fixes_sha,
        "jay_sha20": jay_mem_sha,
        "mehfil_pack_sha20": mehfil_pack_sha,
        "auto_learned_rev": auto_learned_rev,
        "store_rev": store_rev,
        "user_lexicon": _normalize_lexicon_entries(lexicon_entries),
    })[:24]


def normalize_text_for_tts_and_cache(text: Any) -> str:
    """
    Pre-flight token trimmer: removes invisible zero-width chars (\u200b, \ufeff) while
    preserving Indic ZWNJ/ZWJ (\u200c, \u200d), collapses redundant intra-line whitespace
    and excessive blank lines so formatting noise never wastes cloud tokens or misses R2 cache.
    """
    import unicodedata

    raw = unicodedata.normalize("NFC", str(text or ""))
    raw = raw.replace("\u200b", "").replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    cleaned_lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in raw.split("\n")]
    joined = "\n".join(cleaned_lines)
    joined = re.sub(r"\n{3,}", "\n\n", joined)
    return joined.strip()


def _normalize_cache_engine_name(raw_engine: str) -> str:
    eng = str(raw_engine or "").strip().lower()
    if eng in ("chirp3_hd", "google-chirp3-hd", "google", "chirp3"):
        return "google-chirp3-hd"
    if eng in ("azure_f0", "azure-f0", "azure", "azure_speech"):
        return "azure-f0"
    if eng in ("edge_tts", "edge-tts"):
        return "edge-tts"
    return eng


def _poem_overrides_digest(poem_overrides: Any) -> str:
    if not poem_overrides:
        return ""
    try:
        from backend.pronunciation_engine import normalize_poem_overrides
        norm = normalize_poem_overrides(poem_overrides)
        if not norm:
            return ""
        canon = []
        for item in norm:
            canon.append({k: str(v or "").strip() for k, v in sorted(item.items()) if v is not None})
        canon.sort(key=lambda r: (r.get("word", ""), r.get("spoken_hi", ""), r.get("spoken", "")))
        return _sha256_hex(canon)[:24]
    except Exception:
        return _sha256_hex(str(poem_overrides))[:24]


def build_audio_cache_key(
    kind: str,
    *,
    voice_id: str,
    user_id: Optional[str] = None,
    user_hash: Optional[str] = None,
    owner_scoped: bool = False,
    runtime_mode: str = "cloud",
    engine: Optional[str] = None,
    tts_engine: str = "",
    preview_text: str = "",
    word: str = "",
    spoken_override: str = "",
    is_raw: bool = False,
    literal_spelling: bool = False,
    pronunciation_mode: str = "",
    text: str = "",
    script: str = "hindi",
    content_mode: str = "poem",
    is_sample: bool = False,
    mood: str = "neutral",
    emotion_intensity: str = "balanced",
    reciter_style: Optional[str] = None,
    tempo: Optional[float] = None,
    pitch: int = 0,
    pitch_hz: Optional[int] = None,
    pause_scale: float = 1.0,
    auto_emotional_flow: bool = False,
    voice_role: Optional[str] = None,
    intro_story: Optional[Dict[str, Any]] = None,
    soundscape_id: str = "none",
    soundscape_volume: float = 0.0,
    auto_duck: bool = True,
    add_ambient: bool = True,
    lexicon_hash: Optional[str] = None,
    lexicon_entries: Optional[List[Dict[str, Any]]] = None,
    pacing_preset_id: Optional[str] = None,
    poem_overrides: Optional[Any] = None,
    dsp_version: Optional[str] = None,
    stem_ext: str = "flac",
    studio_voice_id: Optional[str] = None,
    content_format: Optional[str] = None,
    pace_bias: Optional[str] = None,
) -> Tuple[str, Optional[str], str]:
    """
    Deterministically builds `(primary_object_key, metadata_object_key, sha256_hex)`.

    Supported `kind` values:
      - `"preview"`  -> `cache/shared/previews/{voice_id}/{sha256}.mp3`
      - `"word"`     -> `cache/shared/words/{voice_id}/{sha256}.mp3`
      - `"master"`   -> `cache/users/{user_hash}/masters/{sha256}.mp3` (+ `.json`)
      - `"dry_stem"` -> `cache/users/{user_hash}/dry_stems/{sha256}.flac` (+ `.json`)
    Private `owner_scoped` voices are always routed into `cache/users/{user_hash}/...`.
    """
    clean_kind = str(kind or "").strip().lower()
    if clean_kind not in ("preview", "word", "master", "dry_stem"):
        raise ValueError(f"Unsupported R2 audio cache kind: {kind!r}")

    safe_vid = _safe_segment_slug(voice_id, "default_voice")
    resolved_u_hash = str(user_hash or "").strip() or (opaque_user_hash(user_id) if user_id else "anonymous")
    resolved_lex = lexicon_hash or compute_lexicon_fingerprint(lexicon_entries)
    resolved_dsp = dsp_version or get_dsp_version_fingerprint()
    resolved_pitch = int(round(float(pitch_hz if pitch_hz is not None else (pitch if pitch is not None else 0))))
    resolved_tempo = round(float(tempo if tempo is not None else 0.96), 2)
    resolved_pacing_id = str(pacing_preset_id or "default").strip() or "default"
    poem_ov_sha = _poem_overrides_digest(poem_overrides)

    intro_norm: Optional[Dict[str, Any]] = None
    if isinstance(intro_story, dict) and intro_story.get("enabled") and str(intro_story.get("text") or "").strip():
        intro_norm = {
            "enabled": True,
            "text": str(intro_story.get("text") or "").strip(),
            "voice": str(intro_story.get("voice_id") or intro_story.get("voice") or voice_id).strip(),
            "handover_pause_ms": int(intro_story.get("handover_pause_ms") or 1200),
        }

    if clean_kind == "preview":
        prev_engine = _normalize_cache_engine_name(engine or tts_engine or runtime_mode or "edge-tts")
        payload: Dict[str, Any] = {
            "v": AUDIO_CACHE_VERSION,
            "kind": "preview",
            "voice_id": str(voice_id or "").strip(),
            "runtime_mode": str(runtime_mode or "cloud").strip(),
            "engine": prev_engine,
            "tts_engine": prev_engine,
            "preview_text": str(preview_text or "").strip(),
            "script": str(script or "").strip().lower(),
            "mood": f"{str(mood or 'neutral').strip().lower()}:{str(emotion_intensity or 'balanced').strip().lower()}",
            "tempo": resolved_tempo,
            "pitch": resolved_pitch,
            "pitch_hz": resolved_pitch,
            "dsp_version": resolved_dsp,
            "lexicon_hash": resolved_lex,
        }
        if prev_engine in _EDGE_TTS_ENGINE_ALIASES:
            payload["edge_diction_version"] = EDGE_TTS_DICTION_VERSION
        elif prev_engine == "google-chirp3-hd":
            payload["chirp_pipeline_version"] = CHIRP_PIPELINE_VERSION
        elif prev_engine == "azure-f0":
            payload["azure_pipeline_version"] = AZURE_PIPELINE_VERSION
        if studio_voice_id:
            payload["studio_voice_id"] = str(studio_voice_id).strip()
        if content_format:
            payload["content_format"] = str(content_format).strip().lower()
        if pace_bias:
            payload["pace_bias"] = str(pace_bias).strip().lower()
        if owner_scoped:
            payload["user_hash"] = resolved_u_hash
        digest = _sha256_hex(payload)
        base_dir = f"cache/users/{resolved_u_hash}/previews/{safe_vid}" if owner_scoped else f"cache/shared/previews/{safe_vid}"
        return f"{base_dir}/{digest}.mp3", None, digest

    if clean_kind == "word":
        word_engine = _normalize_cache_engine_name(engine or tts_engine or runtime_mode or "edge-tts")
        payload = {
            "v": AUDIO_CACHE_VERSION,
            "kind": "word",
            "voice_id": str(voice_id or "").strip(),
            "runtime_mode": str(runtime_mode or "cloud").strip(),
            "engine": word_engine,
            "tts_engine": word_engine,
            "word": str(word or "").strip(),
            "spoken_override": str(spoken_override or "").strip(),
            "is_raw": bool(is_raw),
            "literal_spelling": bool(literal_spelling),
            "pronunciation_mode": str(pronunciation_mode or "").strip(),
            "mood": str(mood or "neutral").strip().lower(),
            "intensity": str(emotion_intensity or "balanced").strip().lower(),
            "tempo": resolved_tempo,
            "pitch": resolved_pitch,
            "pitch_hz": resolved_pitch,
            "script": str(script or "").strip().lower(),
            "dsp_version": resolved_dsp,
            "lexicon_hash": "" if is_raw else resolved_lex,
            "pacing_preset_id": resolved_pacing_id,
            "poem_overrides_sha256": poem_ov_sha,
        }
        if word_engine in _EDGE_TTS_ENGINE_ALIASES:
            payload["edge_diction_version"] = EDGE_TTS_DICTION_VERSION
        elif word_engine == "google-chirp3-hd":
            payload["chirp_pipeline_version"] = CHIRP_PIPELINE_VERSION
        elif word_engine == "azure-f0":
            payload["azure_pipeline_version"] = AZURE_PIPELINE_VERSION
        if studio_voice_id:
            payload["studio_voice_id"] = str(studio_voice_id).strip()
        if content_format:
            payload["content_format"] = str(content_format).strip().lower()
        if pace_bias:
            payload["pace_bias"] = str(pace_bias).strip().lower()
        if owner_scoped:
            payload["user_hash"] = resolved_u_hash
        digest = _sha256_hex(payload)
        base_dir = f"cache/users/{resolved_u_hash}/words/{safe_vid}" if owner_scoped else f"cache/shared/words/{safe_vid}"
        return f"{base_dir}/{digest}.mp3", None, digest

    # Shared base payload for User-Scoped Dry Stem & Master Cache (always strictly user-partitioned)
    synth_engine = _normalize_cache_engine_name(engine or tts_engine or runtime_mode or "edge-tts")
    base_synthesis_payload: Dict[str, Any] = {
        "v": AUDIO_CACHE_VERSION,
        "user_hash": resolved_u_hash,
        "voice_id": str(voice_id or "").strip(),
        "runtime_mode": str(runtime_mode or "cloud").strip(),
        "engine": synth_engine,
        "tts_engine": synth_engine,
        "script": str(script or "").strip().lower(),
        "content_mode": str(content_mode or "poem").strip().lower(),
        "is_sample": bool(is_sample),
        "mood": str(mood or "neutral").strip().lower(),
        "emotion_intensity": str(emotion_intensity or "balanced").strip().lower(),
        "reciter_style": str(reciter_style or "").strip(),
        "tempo": resolved_tempo,
        "pitch": resolved_pitch,
        "pitch_hz": resolved_pitch,
        "pause_settings": round(float(pause_scale if pause_scale is not None else 1.0), 2),
        "auto_emotional_flow": bool(auto_emotional_flow),
        "voice_role": str(voice_role or "").strip(),
        "text": normalize_text_for_tts_and_cache(text),
        "intro_story": intro_norm,
        "lexicon_hash": resolved_lex,
        "pacing_preset_id": resolved_pacing_id,
        "poem_overrides_sha256": poem_ov_sha,
        "dsp_version": resolved_dsp,
    }
    if synth_engine in _EDGE_TTS_ENGINE_ALIASES:
        base_synthesis_payload["edge_diction_version"] = EDGE_TTS_DICTION_VERSION
    elif synth_engine == "google-chirp3-hd":
        base_synthesis_payload["chirp_pipeline_version"] = CHIRP_PIPELINE_VERSION
    elif synth_engine == "azure-f0":
        base_synthesis_payload["azure_pipeline_version"] = AZURE_PIPELINE_VERSION
    if studio_voice_id:
        base_synthesis_payload["studio_voice_id"] = str(studio_voice_id).strip()
    if content_format:
        base_synthesis_payload["content_format"] = str(content_format).strip().lower()
    if pace_bias:
        base_synthesis_payload["pace_bias"] = str(pace_bias).strip().lower()

    if clean_kind == "dry_stem":
        ext = stem_ext if stem_ext in _DRY_STEM_FORMATS else "flac"
        stem_payload = {**base_synthesis_payload, "kind": "dry_stem"}
        digest = _sha256_hex(stem_payload)
        prefix = f"cache/users/{resolved_u_hash}/dry_stems/{digest}"
        return f"{prefix}.{ext}", f"{prefix}.json", digest

    # kind == "master"
    master_payload = {
        **base_synthesis_payload,
        "kind": "master",
        "soundscape_id": str(soundscape_id or "none").strip().lower(),
        "soundscape_volume": round(float(soundscape_volume if soundscape_volume is not None else 0.0), 2),
        "auto_duck": bool(auto_duck),
        "add_ambient": bool(add_ambient),
    }
    digest = _sha256_hex(master_payload)
    prefix = f"cache/users/{resolved_u_hash}/masters/{digest}"
    return f"{prefix}.mp3", f"{prefix}.json", digest


def r2_cache_exists(key: str) -> bool:
    if not key or not is_r2_configured():
        return False
    try:
        return head_media_exists_by_key(key, timeout=R2_CACHE_READ_TIMEOUT)
    except Exception as exc:
        _log.warning("R2 cache HEAD skipped (%s): %s", key[:48], redact_sensitive_text(exc))
        return False


def r2_cache_get_bytes(key: str) -> Optional[bytes]:
    if not key or not is_r2_configured():
        return None
    try:
        data = download_media_bytes_by_key(key, timeout=R2_CACHE_READ_TIMEOUT)
        return data if data and len(data) >= 32 else None
    except FileNotFoundError:
        return None
    except Exception as exc:
        _log.warning("R2 cache GET skipped (%s): %s", key[:48], redact_sensitive_text(exc))
        return None


def r2_cache_get_json(key: str) -> Optional[Dict[str, Any]]:
    raw = r2_cache_get_bytes(key)
    if not raw:
        return None
    try:
        parsed = json.loads(raw.decode("utf-8"))
        return parsed if isinstance(parsed, dict) else None
    except Exception as exc:
        _log.warning("R2 cache JSON decode skipped (%s): %s", key[:48], redact_sensitive_text(exc))
        return None


def r2_cache_put_bytes(key: str, data: bytes, *, content_type: str) -> Optional[Dict[str, Any]]:
    if not key or not data or not is_r2_configured():
        return None
    try:
        return upload_media_bytes(
            data,
            key=key,
            content_type=content_type,
            cache_control=IMMUTABLE_CACHE_CONTROL,
            timeout=R2_CACHE_WRITE_TIMEOUT,
        )
    except Exception as exc:
        _log.warning("R2 cache PUT skipped (%s): %s", key[:48], redact_sensitive_text(exc))
        return None


def r2_cache_put_json(key: str, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if not key or not isinstance(payload, dict) or not is_r2_configured():
        return None
    try:
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return upload_media_bytes(
            raw,
            key=key,
            content_type="application/json",
            cache_control=IMMUTABLE_CACHE_CONTROL,
            timeout=R2_CACHE_WRITE_TIMEOUT,
        )
    except Exception as exc:
        _log.warning("R2 cache JSON PUT skipped (%s): %s", key[:48], redact_sensitive_text(exc))
        return None


def encode_dry_stem_bytes(segment: AudioSegment) -> Tuple[bytes, str, str]:
    """
    Encodes a crisp 44.1kHz PCM dry vocal stem losslessly as FLAC (falls back to WAV).
    Returns `(bytes, format_ext, content_type)`.
    """
    canon = segment.set_frame_rate(44100).set_sample_width(2)
    try:
        buf = io.BytesIO()
        canon.export(buf, format="flac")
        flac_bytes = buf.getvalue()
        if len(flac_bytes) >= 128:
            return flac_bytes, "flac", "audio/flac"
    except Exception as exc:
        _log.warning("FLAC dry-stem encode fallback to WAV: %s", redact_sensitive_text(exc))

    wav_buf = io.BytesIO()
    canon.export(wav_buf, format="wav")
    return wav_buf.getvalue(), "wav", "audio/wav"


def decode_dry_stem_bytes(raw_bytes: bytes, fmt_ext: str = "flac") -> AudioSegment:
    fmt = "wav" if str(fmt_ext or "").lower().endswith("wav") else "flac"
    return AudioSegment.from_file(io.BytesIO(raw_bytes), format=fmt).set_frame_rate(44100).set_sample_width(2)
