"""
Mehfil Voice Studio - Voice Cloner & Reference Audio Conditioner
===============================================================
Manages user-provided custom reference voices in backend/voices/:
1. Auto-Invalidation: Computes SHA-256 file_hash on every scan; invalidates stale
   data/conditioned_voices/<voice_id>.wav and deletes stale data/voice_latents/<voice_id>.pt
   whenever reference audio changes.
2. Gentle Conditioning Mode: Bypasses mid-clip pause slicing for clean clips (named *_clean
   or with <20% long dead/sigh gaps >0.6s) and applies only studio mastering
   (24000 Hz, mono, 16-bit PCM, highpass=f=75, gentle silence trim at -45dB, loudnorm I=-18).
3. Manifest persistence in backend/voices/manifest.json.
4. Serving conditioned preview files for POST /api/voices/preview.
"""

import os
import io
import re
import json
import shutil
import hashlib
import importlib.util
import logging
import subprocess
import threading
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple

from pydub import AudioSegment
from pydub.silence import detect_silence, detect_leading_silence

from backend.config import FFMPEG_PATH

logger = logging.getLogger("mehfil.voice_cloner")

DHRUV_CANONICAL_ID = "dhruv-indian-narrator"
ARJUN_CANONICAL_ID = "arjun-clipchamp"
DHRUV_NON_MADHUR_FALLBACK = "ur-PK-AsadNeural"
XTTS_LATENT_VERSION = 2
DHRUV_XTTS_DECODE_DEFAULTS = {
    "temperature": 0.52,
    "top_k": 45,
    "top_p": 0.82,
    "repetition_penalty": 8.0,
    "length_penalty": 1.0,
    "speed": 0.98,
    "language": "hi",
}

_XTTS_MODEL_SINGLETON = None
_XTTS_LOAD_FAILED = False
_MANIFEST_LOCK = threading.RLock()


def is_coqui_xtts_available() -> bool:
    """Checks whether Coqui TTS (XTTS-v2) and PyTorch are importable in this Python runtime."""
    return (
        importlib.util.find_spec("TTS") is not None
        and importlib.util.find_spec("torch") is not None
    )


def _canonical_clone_identity(file_path: Path) -> Tuple[str, str, str]:
    """
    Maps discovered reference clips (including *dhruv* / *druv* and *arjun* variants)
    to their canonical studio ID, latent slug, and clean display label.
    """
    stem = file_path.stem.strip()
    parent_name = file_path.parent.name.strip().lower()
    combined = f"{stem.lower()} {parent_name}"

    if re.search(r"d\s*h?\s*r\s*u\s*v", combined):
        return DHRUV_CANONICAL_ID, "dhruv", "Dhruv"

    if re.search(r"\barjun\b|arjun", combined):
        return ARJUN_CANONICAL_ID, "arjun", "Arjun"

    slug = re.sub(r"[^a-z0-9_]+", "_", stem.lower()).strip("_") or "custom_voice"
    clean_name = re.sub(r"(_clean|_voice|_sample)$", "", stem, flags=re.IGNORECASE).replace("_", " ").title()
    return slug, slug, clean_name


def _register_xtts_torch_safe_globals():
    """PyTorch 2.6+ compatibility: allowlists Coqui XTTS config classes and enforces weights_only=False when loading local checkpoints."""
    try:
        import torch
        if hasattr(torch.serialization, "add_safe_globals"):
            safe_objs = []
            try:
                from TTS.tts.configs.xtts_config import XttsConfig
                safe_objs.append(XttsConfig)
            except Exception:
                pass
            try:
                from TTS.tts.models.xtts import XttsAudioConfig, XttsArgs
                safe_objs.extend([XttsAudioConfig, XttsArgs])
            except Exception:
                pass
            try:
                from TTS.config.shared_configs import BaseDatasetConfig
                safe_objs.append(BaseDatasetConfig)
            except Exception:
                pass
            if safe_objs:
                torch.serialization.add_safe_globals(safe_objs)
    except Exception as exc:
        print(f"[TTS-ERROR] PyTorch safe_globals registration note: {exc}")


def _build_dry_xtts_conditioning_wav(slug: str, src_wav: Path) -> Path:
    """
    Produces a speech-only dry reference WAV for XTTS-v2 speaker embedding extraction
    by lightly attenuating stationary background hum and stripping >0.25s silent pauses
    so ambient noise/music is never baked into gpt_cond_latent.
    """
    ensure_directories()
    dry_path = CONDITIONED_DIR / f"_cond_dry_{slug}.wav"
    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    af = (
        "highpass=f=80,"
        "afftdn=nf=-28,"
        "silenceremove=stop_periods=-1:stop_duration=0.25:stop_threshold=-38dB,"
        "loudnorm=I=-18:TP=-1.5:LRA=7"
    )
    try:
        proc = subprocess.run(
            [ffmpeg_bin, "-y", "-i", str(src_wav), "-af", af, "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(dry_path)],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode == 0 and dry_path.exists() and dry_path.stat().st_size > 2000:
            return dry_path
    except Exception as exc:
        logger.warning(f"⚠️ [voice_cloner] Dry conditioning wav note for {slug}: {exc}")
    return src_wav


def ensure_xtts_speaker_latent(slug: str, wav_path: Path, force: bool = False) -> Tuple[Optional[Path], str]:
    """
    Generates and caches data/voice_latents/<slug>.pt when coqui-tts + torch are available.
    Uses dry speech-only conditioning + extended gpt_cond_len=24, sound_norm_refs=True.
    Returns (latent_path_or_none, status_message).
    """
    latent_path = LATENTS_DIR / f"{slug}.pt"
    if not is_coqui_xtts_available():
        return None, "XTTS-v2 not installed in active venv"

    if latent_path.exists() and latent_path.stat().st_size > 1000 and not force:
        try:
            import torch
            ckpt = torch.load(latent_path, map_location="cpu", weights_only=False)
            if isinstance(ckpt, dict) and int(ckpt.get("latent_version", 1)) >= XTTS_LATENT_VERSION:
                return latent_path, "cached"
        except Exception:
            pass

    try:
        global _XTTS_MODEL_SINGLETON, _XTTS_LOAD_FAILED
        import torch
        from TTS.api import TTS as CoquiTTS

        os.environ.setdefault("COQUI_TOS_AGREED", "1")
        _register_xtts_torch_safe_globals()
        if _XTTS_MODEL_SINGLETON is None and not _XTTS_LOAD_FAILED:
            device = "cuda" if torch.cuda.is_available() else "cpu"
            orig_load = torch.load
            torch.load = lambda *args, **kwargs: orig_load(*args, **{**kwargs, "weights_only": False})
            try:
                _XTTS_MODEL_SINGLETON = CoquiTTS("tts_models/multilingual/multi-dataset/xtts_v2").to(device)
            finally:
                torch.load = orig_load

        if _XTTS_MODEL_SINGLETON is None:
            return None, "XTTS-v2 model load failed"

        cond_ref = _build_dry_xtts_conditioning_wav(slug, wav_path)
        xtts_model = _XTTS_MODEL_SINGLETON.synthesizer.tts_model
        gpt_cond_latent, speaker_embedding = xtts_model.get_conditioning_latents(
            audio_path=str(cond_ref),
            gpt_cond_len=24,
            gpt_cond_chunk_len=4,
            max_ref_length=30,
            sound_norm_refs=True,
        )
        if cond_ref != wav_path and cond_ref.exists():
            cond_ref.unlink(missing_ok=True)
        LATENTS_DIR.mkdir(parents=True, exist_ok=True)
        torch.save(
            {
                "latent_version": XTTS_LATENT_VERSION,
                "gpt_cond_latent": gpt_cond_latent,
                "speaker_embedding": speaker_embedding,
                "source_wav": str(wav_path),
            },
            latent_path,
        )
        return latent_path, "generated"
    except Exception as exc:
        _XTTS_LOAD_FAILED = True
        print(f"[TTS-ERROR] XTTS latent extraction failed for {slug}: {exc}")
        return None, f"error: {exc}"


def _prepare_xtts_terminal_text(text: str) -> str:
    """
    Prevents XTTS-v2 EOS hallucinations by replacing dangling ellipses/commas
    with a crisp sentence stop (। / ? / !) so decoding ends cleanly.
    """
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if not clean:
        return clean
    clean = re.sub(r"\.{2,}|…", ",", clean)
    clean = re.sub(r"[,،;:\-–—]+$", "", clean).strip()
    if not clean.endswith(("।", "?", "!", ".")):
        clean = f"{clean}।"
    return clean


def synthesize_with_xtts_clone(
    text: str,
    latent_slug: str,
    wav_path: Optional[Path],
    temperature: float = 0.52,
    top_k: int = 45,
    top_p: float = 0.82,
    repetition_penalty: float = 8.0,
    length_penalty: float = 1.0,
    speed: float = 0.98,
    language: str = "hi",
) -> AudioSegment:
    """
    Executes true local XTTS-v2 zero-shot clone synthesis from data/voice_latents/<slug>.pt.
    Never falls back silently to Edge-TTS / Madhur — raises explicit errors if unavailable.
    """
    if not is_coqui_xtts_available():
        raise ValueError("XTTS-v2 not installed in active venv")

    latent_path = LATENTS_DIR / f"{latent_slug}.pt"
    if wav_path and wav_path.exists():
        latent_path, status = ensure_xtts_speaker_latent(latent_slug, wav_path)
        if not latent_path:
            raise RuntimeError(f"XTTS-v2 latent extraction failed for {latent_slug}: {status}")
    elif not latent_path.exists():
        raise RuntimeError(f"Missing reference clip/latent for cloned voice '{latent_slug}'")

    try:
        global _XTTS_MODEL_SINGLETON, _XTTS_LOAD_FAILED
        import numpy as np
        import scipy.io.wavfile as wavfile
        import torch
        from TTS.api import TTS as CoquiTTS

        os.environ.setdefault("COQUI_TOS_AGREED", "1")
        _register_xtts_torch_safe_globals()
        if _XTTS_MODEL_SINGLETON is None and not _XTTS_LOAD_FAILED:
            device = "cuda" if torch.cuda.is_available() else "cpu"
            orig_load = torch.load
            torch.load = lambda *args, **kwargs: orig_load(*args, **{**kwargs, "weights_only": False})
            try:
                _XTTS_MODEL_SINGLETON = CoquiTTS("tts_models/multilingual/multi-dataset/xtts_v2").to(device)
            finally:
                torch.load = orig_load

        if _XTTS_MODEL_SINGLETON is None:
            raise RuntimeError("XTTS-v2 model failed to initialize")

        xtts_model = _XTTS_MODEL_SINGLETON.synthesizer.tts_model
        if latent_path and latent_path.exists():
            ckpt = torch.load(latent_path, map_location="cpu", weights_only=False)
            gpt_cond_latent = ckpt["gpt_cond_latent"].to(xtts_model.device)
            speaker_embedding = ckpt["speaker_embedding"].to(xtts_model.device)
        elif wav_path and wav_path.exists():
            gpt_cond_latent, speaker_embedding = xtts_model.get_conditioning_latents(
                audio_path=str(wav_path),
                gpt_cond_len=24,
                gpt_cond_chunk_len=4,
                max_ref_length=30,
                sound_norm_refs=True,
            )
        else:
            raise RuntimeError(f"Missing reference clip/latent for cloned voice '{latent_slug}'")

        safe_text = _prepare_xtts_terminal_text(text)
        out = xtts_model.inference(
            text=safe_text,
            language=language,
            gpt_cond_latent=gpt_cond_latent,
            speaker_embedding=speaker_embedding,
            temperature=max(0.46, min(0.68, float(temperature))),
            top_k=int(top_k),
            top_p=float(top_p),
            repetition_penalty=max(6.0, min(10.0, float(repetition_penalty))),
            length_penalty=float(length_penalty),
            speed=max(0.94, min(1.08, float(speed))),
            enable_text_splitting=False,
        )
        wav_arr = np.asarray(out["wav"], dtype=np.float32)
        pcm16 = np.clip(wav_arr * 32767.0, -32768, 32767).astype(np.int16)
        buf = io.BytesIO()
        wavfile.write(buf, 24000, pcm16)
        buf.seek(0)
        return AudioSegment.from_file(buf, format="wav").set_frame_rate(44100).set_channels(1).set_sample_width(2)
    except ValueError:
        raise
    except Exception as exc:
        print(f"[TTS-ERROR] XTTS synthesis failed for {latent_slug}: {exc}")
        raise RuntimeError(f"XTTS-v2 synthesis failed for {latent_slug}: {exc}") from exc

# Directories
from backend.config import DATA_DIR as _CFG_DATA_DIR, PREVIEWS_DIR as _CFG_PREVIEWS_DIR, VOICES_DIR as _CFG_VOICES_DIR
VOICES_DIR = _CFG_VOICES_DIR
MANIFEST_PATH = VOICES_DIR / "manifest.json"
DATA_DIR = _CFG_DATA_DIR
CONDITIONED_DIR = DATA_DIR / "conditioned_voices"
LATENTS_DIR = DATA_DIR / "voice_latents"
PREVIEWS_DIR = _CFG_PREVIEWS_DIR

# Supported input audio extensions (including browser MediaRecorder .webm)
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac", ".webm"}

TELEPROMPTER_CARDS: List[Dict[str, Any]] = [
    {
        "id": "card_1",
        "step": 1,
        "title": "Core Tone & Vowels",
        "titleHi": "मूल स्वर और सहज उच्चारण",
        "targetSec": 12,
        "language": "Hindi",
        "text": (
            "नमस्ते, मेरी आवाज़ आज बिल्कुल शांत, स्वाभाविक और साफ़ है। "
            "सुबह की हल्की धूप और ख़ामोशी में, हर शब्द धीरे-धीरे अपनी जगह बना रहा है।"
        ),
    },
    {
        "id": "card_2",
        "step": 2,
        "title": "Urdu Nuqta & Consonants",
        "titleHi": "नुक़्ता और नाज़ुक व्यंजन",
        "targetSec": 14,
        "language": "Urdu / Hindustani",
        "text": (
            "इस ख़ामोश ज़माने में तेरी नज़र का इंतज़ार ही मेरा सुकून है। "
            "हर लफ़्ज़ में वफ़ा का ज़िक्र है, और हर ख़्वाब में बस तेरा ही ख़याल।"
        ),
    },
    {
        "id": "card_3",
        "step": 3,
        "title": "Emotional Range & Schwa",
        "titleHi": "कथा-वाचन, संवाद और उतार-चढ़ाव",
        "targetSec": 14,
        "language": "Hindi Storytelling",
        "text": (
            '"सुनो, वक़्त कभी रुकता नहीं," उसने धीरे से कहा... '
            "और फिर कहानी की धड़कन, उम्मीदें और साँसें सब एक साथ बदल गईं।"
        ),
    },
    {
        "id": "card_4",
        "step": 4,
        "title": "Sibilants, Nasals & Long Vowels",
        "titleHi": "अनुनासिक, दीर्घ स्वर और ठहराव",
        "targetSec": 12,
        "language": "Poetic Hindi",
        "text": (
            "आँखों के आँसू, चाँदनी रातों की बातें और गुज़रती हवाएँ — "
            "कभी कभी एक छोटी सी प्रार्थना भी पूरी ज़िंदगी की तस्वीर बदल देती है।"
        ),
    },
]

TELEPROMPTER_BONUS_STRIP = (
    "ज़माना, ज़िंदगी, फ़र्क़, वक़्त, ग़ज़ल, ख़्वाब, आँखें, सुकून, धड़कन, इश्क़।"
)


def get_teleprompter_payload() -> Dict[str, Any]:
    """Returns the 4-stage Hindi/Urdu phonetic teleprompter script for HD voice cloning."""
    combined = "\n".join(c["text"] for c in TELEPROMPTER_CARDS)
    return {
        "cards": TELEPROMPTER_CARDS,
        "bonus_strip": TELEPROMPTER_BONUS_STRIP,
        "combined_transcript": combined,
        "target_total_sec": sum(int(c.get("targetSec", 12)) for c in TELEPROMPTER_CARDS),
    }


def validate_audio_magic_bytes(raw_bytes: bytes, ext: str) -> Tuple[bool, str]:
    """
    Validates uploaded audio container magic headers before passing bytes to FFmpeg/storage.
    Prevents spoofed non-audio uploads while cleanly supporting .webm MediaRecorder blobs.
    """
    ext_low = str(ext or "").strip().lower()
    if ext_low not in AUDIO_EXTENSIONS:
        return False, f"Unsupported audio format '{ext_low}'."
    if not raw_bytes or len(raw_bytes) < 16:
        return False, "Audio payload is too short or empty."

    head = raw_bytes[:32]
    if ext_low == ".wav":
        if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
            return True, "wav"
        return False, "Invalid WAV header (expected RIFF/WAVE)."
    if ext_low == ".mp3":
        if head[:3] == b"ID3" or (head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
            return True, "mp3"
        return False, "Invalid MP3 container signature."
    if ext_low == ".m4a":
        if b"ftyp" in head[:16]:
            return True, "m4a"
        return False, "Invalid M4A/MP4 container signature."
    if ext_low == ".ogg":
        if head[:4] == b"OggS":
            return True, "ogg"
        return False, "Invalid OGG container signature."
    if ext_low == ".flac":
        if head[:4] == b"fLaC":
            return True, "flac"
        return False, "Invalid FLAC container signature."
    if ext_low == ".aac":
        if head[:4] == b"ADIF" or (head[0] == 0xFF and (head[1] & 0xF0) == 0xF0):
            return True, "aac"
        return False, "Invalid AAC stream signature."
    if ext_low == ".webm":
        # EBML header used by WebM / Matroska MediaRecorder outputs (1A 45 DF A3)
        if head[:4] == b"\x1a\x45\xdf\xa3":
            return True, "webm"
        return False, "Invalid WebM container header."
    return False, f"Unsupported extension '{ext_low}'."


def _decode_audio_to_wav_ffmpeg(input_path: Path, dst_wav: Path, *, sample_rate: int = 44100) -> Path:
    """Decodes any supported audio file to uncompressed mono PCM WAV via FFmpeg (ZERO ffprobe)."""
    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    proc = subprocess.run(
        [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(input_path),
            "-ar", str(int(sample_rate)),
            "-ac", "1",
            "-c:a", "pcm_s16le",
            str(dst_wav),
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if proc.returncode != 0 or not dst_wav.exists() or dst_wav.stat().st_size < 1000:
        raise RuntimeError(f"FFmpeg decode failed: {(proc.stderr or '')[:260]}")
    return dst_wav

def ensure_directories():
    """Ensures all required storage directories exist."""
    VOICES_DIR.mkdir(parents=True, exist_ok=True)
    CONDITIONED_DIR.mkdir(parents=True, exist_ok=True)
    LATENTS_DIR.mkdir(parents=True, exist_ok=True)
    PREVIEWS_DIR.mkdir(parents=True, exist_ok=True)

def compute_file_hash(file_path: Path) -> str:
    """Computes SHA-256 hex digest for an input reference audio file."""
    sha = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(65536):
            sha.update(chunk)
    return sha.hexdigest()

def calculate_dead_gap_ratio(
    audio_path: Path,
    min_gap_sec: float = 0.6,
    silence_thresh_db: float = -60.0
) -> Tuple[float, int, float]:
    """
    Analyzes silent and unvoiced gap ratio across a reference clip.
    Uses direct WAV decode via FFmpeg when input is compressed (ZERO ffprobe dependency).
    Returns:
        (gap_ratio, gap_count, total_gap_seconds)
    """
    tmp_wav: Optional[Path] = None
    try:
        if audio_path.suffix.lower() == ".wav":
            seg = AudioSegment.from_wav(str(audio_path))
        else:
            ensure_directories()
            tmp_wav = CONDITIONED_DIR / f"_gap_{os.getpid()}_{threading.get_ident()}.wav"
            _decode_audio_to_wav_ffmpeg(audio_path, tmp_wav, sample_rate=24000)
            seg = AudioSegment.from_wav(str(tmp_wav))

        total_len_ms = len(seg)
        if total_len_ms == 0:
            return 0.0, 0, 0.0

        min_gap_ms = int(min_gap_sec * 1000)
        thresh = min(silence_thresh_db, seg.dBFS - 35.0) if seg.dBFS > -50 else silence_thresh_db

        gaps = detect_silence(seg, min_silence_len=min_gap_ms, silence_thresh=thresh)
        total_gap_ms = sum(end - start for start, end in gaps)
        gap_ratio = round(total_gap_ms / total_len_ms, 4)

        return gap_ratio, len(gaps), round(total_gap_ms / 1000.0, 2)
    except Exception as e:
        logger.warning(f"⚠️ [voice_cloner] Gap ratio calculation note for {audio_path.name}: {e}")
        return 0.0, 0, 0.0
    finally:
        if tmp_wav and tmp_wav.exists():
            try:
                tmp_wav.unlink(missing_ok=True)
            except Exception:
                pass


def compute_recording_quality_score(raw_wav_path: Path, gap_ratio: float = 0.0) -> Dict[str, Any]:
    """
    Evaluates reference voice recording quality purely from PCM WAV frames (ZERO ffprobe/numpy):
      - Duration target (15-75s ideal, <6s low)
      - Peak headroom / clipping check (peak >= -0.4 dBFS)
      - Low input level check (mean < -34 dBFS)
      - Speech-to-noise-floor estimate (250ms quietest slices vs overall speech RMS)
    """
    try:
        seg = AudioSegment.from_wav(str(raw_wav_path))
        dur_sec = round(len(seg) / 1000.0, 2)
        raw_peak_dbfs = round(float(seg.max_dBFS) if seg.max_dBFS != float("-inf") else -90.0, 1)
        raw_mean_dbfs = round(float(seg.dBFS) if seg.dBFS != float("-inf") else -90.0, 1)
    except Exception as exc:
        logger.warning(f"⚠️ [voice_cloner] Quality analysis note: {exc}")
        return {
            "score": 60,
            "grade": "Acceptable",
            "badge": "RECORDED SAMPLE",
            "duration_sec": 0.0,
            "peak_dbfs": -12.0,
            "speech_dbfs": -24.0,
            "snr_estimate_db": 20.0,
            "clipping_detected": False,
            "too_quiet": False,
            "warnings": [],
        }

    # Estimate background floor from quietest non-zero 80ms micro-windows (catches inter-word room noise)
    window_dbs: List[float] = []
    step_ms = 80
    for pos in range(0, max(0, len(seg) - step_ms + 1), step_ms):
        sl = seg[pos:pos + step_ms]
        db = sl.dBFS
        if db != float("-inf") and db > -88.0:
            window_dbs.append(float(db))

    if len(window_dbs) >= 6:
        window_dbs.sort()
        floor_idx = max(0, len(window_dbs) // 20)
        noise_floor_db = window_dbs[floor_idx]
        active_idx = min(len(window_dbs) - 1, max(0, int(len(window_dbs) * 0.82)))
        speech_db = max(raw_mean_dbfs, window_dbs[active_idx])
    else:
        noise_floor_db = max(-68.0, raw_mean_dbfs - 22.0)
        speech_db = raw_mean_dbfs

    snr_db = round(max(0.0, min(60.0, speech_db - noise_floor_db)), 1)
    clipping_detected = raw_peak_dbfs >= -0.4
    too_quiet = raw_mean_dbfs < -35.0

    # Score components (0-100)
    score = 0
    warnings: List[str] = []

    # 1. Duration (35 pts)
    if dur_sec >= 25.0:
        score += 35
    elif dur_sec >= 12.0:
        score += 29
    elif dur_sec >= 6.0:
        score += 20
        warnings.append(f"Short sample ({dur_sec:.1f}s) — 20-60s guided teleprompter yields richer clone timbre.")
    else:
        score += 8
        warnings.append(f"Very short sample ({dur_sec:.1f}s) — recommend recording at least 15s.")

    # 2. SNR / room quietness (30 pts)
    if snr_db >= 24.0:
        score += 30
    elif snr_db >= 16.0:
        score += 22
    else:
        score += 11
        warnings.append(f"Elevated room noise detected (~{snr_db:.0f} dB SNR). Quieter room improves clone clarity.")

    # 3. Level / Headroom (25 pts)
    if clipping_detected:
        score += 8
        warnings.append("Input peak is clipping (>= -0.4 dBFS) — step slightly back from microphone.")
    elif too_quiet:
        score += 10
        warnings.append("Input level is very quiet — move slightly closer to microphone.")
    else:
        score += 25

    # 4. Pacing density (10 pts)
    if gap_ratio <= 0.25:
        score += 10
    elif gap_ratio <= 0.45:
        score += 6
    else:
        score += 2
        warnings.append("Large silent gaps detected — trimmed gently during HD conditioning.")

    score = max(10, min(100, int(round(score))))
    if score >= 82 and not clipping_detected and not too_quiet:
        grade = "Studio HD Ready"
        badge = "STUDIO HD READY"
    elif score >= 62:
        grade = "Good (Conditioned HD)"
        badge = "HD CONDITIONED"
    else:
        grade = "Low Quality — Re-record Recommended"
        badge = "NEEDS CLEANER TAKE"

    return {
        "score": score,
        "grade": grade,
        "badge": badge,
        "duration_sec": dur_sec,
        "peak_dbfs": raw_peak_dbfs,
        "speech_dbfs": round(speech_db, 1),
        "noise_floor_dbfs": round(noise_floor_db, 1),
        "snr_estimate_db": snr_db,
        "clipping_detected": clipping_detected,
        "too_quiet": too_quiet,
        "warnings": warnings,
    }


def condition_reference_audio(
    input_path: Path,
    output_path: Optional[Path] = None,
    voice_id: Optional[str] = None
) -> Tuple[Path, str, Dict[str, Any]]:
    """
    Studio HD Voice Reference Conditioner (ZERO ffprobe dependency):
    1. Decodes uploaded/recorded audio cleanly via FFmpeg to temp mono PCM WAV for analysis.
    2. Applies HD vocal conditioning filter chain preserving natural vocal warmth:
       - Clean trim leading/trailing dead silence (keeping 150ms natural breath headroom)
       - highpass=f=80 (sub-bass/rumble cleanup)
       - afftdn=nf=-25 (light broadband room noise reduction without robotic pumping)
       - gentle de-ess / warmth preservation + acompressor (2.5:1 soft knee)
       - loudnorm=I=-16:TP=-1.0:LRA=8
    3. Emits BOTH canonical 24 kHz mono WAV (`out_path` for cloning) AND 44.1 kHz mono WAV (`*_hd44k.wav` archival master).
    4. Computes objective Recording Quality Score (`0-100`).
    """
    ensure_directories()

    v_id = voice_id or input_path.stem.lower().replace(" ", "_")
    out_path = output_path or (CONDITIONED_DIR / f"{v_id}.wav")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    hd_44k_path = out_path.with_name(f"{out_path.stem}_hd44k.wav")

    tmp_raw_wav = CONDITIONED_DIR / f"_raw_{v_id}_{os.getpid()}_{threading.get_ident()}.wav"
    tmp_gated_wav = CONDITIONED_DIR / f"_gated_{v_id}_{os.getpid()}_{threading.get_ident()}.wav"
    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"

    try:
        # Step 1: Safe FFmpeg decode to 44.1kHz mono WAV (zero ffprobe)
        if input_path.suffix.lower() == ".wav":
            try:
                _decode_audio_to_wav_ffmpeg(input_path, tmp_raw_wav, sample_rate=44100)
            except Exception:
                shutil.copy2(input_path, tmp_raw_wav)
        else:
            _decode_audio_to_wav_ffmpeg(input_path, tmp_raw_wav, sample_rate=44100)

        gap_ratio, gap_count, total_gap_sec = calculate_dead_gap_ratio(tmp_raw_wav, min_gap_sec=0.6)
        quality_report = compute_recording_quality_score(tmp_raw_wav, gap_ratio=gap_ratio)

        has_clean_tag = ("_clean" in input_path.stem.lower())
        is_gentle = has_clean_tag or (gap_ratio < 0.25)
        conditioning_mode = "Studio HD Master" if is_gentle else "Studio HD Pause-Gate"

        # Step 2: Trim leading/trailing silence while retaining 150ms natural breath headroom
        src_for_filter = tmp_raw_wav
        raw_seg = AudioSegment.from_wav(str(tmp_raw_wav))
        if not is_gentle:
            try:
                from pydub.silence import split_on_silence
                chunks = split_on_silence(
                    raw_seg,
                    min_silence_len=650,
                    silence_thresh=min(-48.0, raw_seg.dBFS - 26.0),
                    keep_silence=220,
                )
                if chunks:
                    combined = chunks[0]
                    pad = AudioSegment.silent(duration=220, frame_rate=raw_seg.frame_rate).set_channels(1)
                    for ch in chunks[1:]:
                        combined += pad + ch
                    raw_seg = combined
            except Exception:
                pass

        # Leading/trailing breath headroom trim (preserving 150ms lead + 150ms tail)
        try:
            sil_thresh = min(-44.0, raw_seg.dBFS - 28.0) if raw_seg.dBFS > -50 else -46.0
            lead_ms = detect_leading_silence(raw_seg, silence_threshold=sil_thresh)
            tail_ms = detect_leading_silence(raw_seg.reverse(), silence_threshold=sil_thresh)
            trim_start = max(0, lead_ms - 150)
            trim_end = max(trim_start + 500, len(raw_seg) - max(0, tail_ms - 150))
            if trim_end <= len(raw_seg):
                raw_seg = raw_seg[trim_start:trim_end]
        except Exception:
            pass

        raw_seg.set_channels(1).export(str(tmp_gated_wav), format="wav")
        src_for_filter = tmp_gated_wav

        # Step 3: Studio HD FFmpeg filter chain (warmth + afftdn + gentle 2.5:1 comp + loudnorm)
        hd_filter = (
            "highpass=f=80,"
            "afftdn=nf=-25,"
            "equalizer=f=6800:t=q:w=1.8:g=-1.5,"
            "acompressor=threshold=-20dB:ratio=2.5:attack=15:release=180,"
            "loudnorm=I=-16:TP=-1.0:LRA=8"
        )
        # Emit archival 44.1 kHz mono WAV
        proc_44k = subprocess.run(
            [
                ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(src_for_filter),
                "-af", hd_filter,
                "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le",
                str(hd_44k_path),
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc_44k.returncode != 0:
            # Simpler safe fallback if optional filter params aren't supported
            subprocess.run(
                [
                    ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(src_for_filter),
                    "-af", "highpass=f=80,loudnorm=I=-16:TP=-1.0:LRA=8",
                    "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le",
                    str(hd_44k_path),
                ],
                check=True,
                timeout=60,
            )

        # Downsample cleanly from the mastered 44.1kHz file to canonical 24 kHz mono PCM WAV
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
                "-i", str(hd_44k_path),
                "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le",
                str(out_path),
            ],
            check=True,
            timeout=60,
        )

        try:
            cond_seg = AudioSegment.from_wav(str(out_path))
            duration_sec = round(len(cond_seg) / 1000.0, 2)
        except Exception:
            duration_sec = quality_report.get("duration_sec", 0.0)
        quality_report["conditioned_duration_sec"] = duration_sec

        meta = {
            "voice_id": v_id,
            "conditioning_mode": conditioning_mode,
            "silent_gap_ratio": gap_ratio,
            "gap_count": gap_count,
            "total_gap_sec": total_gap_sec,
            "has_clean_tag": has_clean_tag,
            "duration_sec": duration_sec,
            "sample_rate": 24000,
            "hd_archival_sample_rate": 44100,
            "hd_archival_path": str(hd_44k_path),
            "channels": 1,
            "conditioned_path": str(out_path),
            "quality_score": quality_report["score"],
            "quality_report": quality_report,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        print(
            f"🎙️ [voice_cloner] [{v_id}] {conditioning_mode} | Quality={quality_report['score']}/100 ({quality_report['grade']}) | "
            f"Duration={duration_sec}s -> {out_path.name}"
        )
        logger.info(f"🎙️ [voice_cloner] [{v_id}] {conditioning_mode}: {out_path.name} ({duration_sec}s, Q={quality_report['score']})")
        return out_path, conditioning_mode, meta
    finally:
        for tmp in (tmp_raw_wav, tmp_gated_wav):
            if tmp.exists():
                try:
                    tmp.unlink(missing_ok=True)
                except Exception:
                    pass

def load_manifest() -> Dict[str, Any]:
    """Loads backend/voices/manifest.json if it exists."""
    with _MANIFEST_LOCK:
        ensure_directories()
        if MANIFEST_PATH.exists():
            try:
                with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.warning(f"⚠️ [voice_cloner] Error reading manifest.json: {e}")
        return {}

def save_manifest(manifest: Dict[str, Any]):
    """Persists voice manifest to backend/voices/manifest.json atomically."""
    with _MANIFEST_LOCK:
        ensure_directories()
        tmp_file = MANIFEST_PATH.with_name(f".{MANIFEST_PATH.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        try:
            with open(tmp_file, "w", encoding="utf-8") as f:
                json.dump(manifest, f, indent=2, ensure_ascii=False)
            os.replace(tmp_file, MANIFEST_PATH)
        except Exception as e:
            logger.error(f"❌ [voice_cloner] Failed to save manifest.json: {e}")
            try:
                tmp_file.unlink(missing_ok=True)
            except Exception:
                pass

def create_preview_audio(conditioned_path: Path, voice_id: str) -> Path:
    """
    Creates an MP3 preview from the conditioned 24kHz reference audio
    cached under data/previews/<voice_id>.mp3.
    """
    ensure_directories()
    out_preview = PREVIEWS_DIR / f"{voice_id}.mp3"
    try:
        seg = AudioSegment.from_file(conditioned_path)
        # Cap preview to first 12 seconds with natural fade if very long
        if len(seg) > 12000:
            seg = seg[:12000].fade_out(250)
        seg.export(str(out_preview), format="mp3", bitrate="192k")
    except Exception as e:
        logger.warning(f"⚠️ [voice_cloner] Preview export note for {voice_id}: {e}")
        # Copy as wav if mp3 export fails
        out_preview = PREVIEWS_DIR / f"{voice_id}.wav"
        shutil.copy2(conditioned_path, out_preview)
    return out_preview

def scan_and_condition_voices(force_refresh: bool = False) -> Dict[str, Any]:
    """
    Scans backend/voices/ for reference clips:
    1. Computes SHA-256 file_hash on every scan.
    2. Auto-Invalidation: If file_hash changes or conditioned file is missing:
       - Automatically regenerates data/conditioned_voices/<voice_id>.wav
       - Deletes stale data/voice_latents/<voice_id>.pt
       - Deletes stale audition preview
    3. Respects 'Gentle Master' mode for clean clips.
    4. Updates backend/voices/manifest.json.
    
    Returns:
        Dict mapping voice_id to voice entry metadata.
    """
    ensure_directories()
    manifest = load_manifest()
    updated_manifest = manifest.copy()
    
    active_voices: Dict[str, Any] = {}
    
    # 1. Scan reference clips in backend/voices/:
    #    - top-level (shared studio clones like backend/voices/arjun.mp3)
    #    - 1-level subfolders (e.g. backend/voices/arjun/)
    #    - user-scoped subfolders: backend/voices/users/<owner_hash>/<slug>.<ext>
    found_items: List[Tuple[Path, str]] = []
    for f in VOICES_DIR.iterdir():
        if f.is_file() and f.suffix.lower() in AUDIO_EXTENSIONS:
            found_items.append((f, ""))
        elif f.is_dir():
            if f.name == "users":
                for u_dir in f.iterdir():
                    if u_dir.is_dir():
                        for uf in u_dir.iterdir():
                            if uf.is_file() and uf.suffix.lower() in AUDIO_EXTENSIONS:
                                found_items.append((uf, u_dir.name))
            else:
                for sub_f in f.iterdir():
                    if sub_f.is_file() and sub_f.suffix.lower() in AUDIO_EXTENSIONS:
                        found_items.append((sub_f, ""))

    xtts_available = is_coqui_xtts_available()
    runtime_status = get_clone_runtime_status()

    for file_path, path_owner_hash in sorted(found_items, key=lambda it: it[0].name.lower()):
        voice_id, latent_slug, clean_name = _canonical_clone_identity(file_path)
        # Skip Dhruv reference clips so Dhruv uses its clean original Edge-TTS neural voice
        if voice_id == DHRUV_CANONICAL_ID or latent_slug == "dhruv":
            continue
        if voice_id in active_voices:
            continue

        file_hash = compute_file_hash(file_path)
        file_size = file_path.stat().st_size

        cond_wav = CONDITIONED_DIR / f"{latent_slug}.wav"
        latents_pt = LATENTS_DIR / f"{latent_slug}.pt"
        preview_mp3 = PREVIEWS_DIR / f"{latent_slug}.mp3"

        prev_entry = manifest.get(voice_id) or manifest.get(latent_slug) or {}
        prev_hash = prev_entry.get("file_hash", "")
        owner_hash = str(path_owner_hash or prev_entry.get("owner_hash") or "").strip()

        needs_regeneration = (
            force_refresh or
            (file_hash != prev_hash) or
            not cond_wav.exists() or
            cond_wav.stat().st_size < 1000
        )

        if needs_regeneration:
            if prev_hash and file_hash != prev_hash:
                print(f"🔄 [voice_cloner] Hash changed for '{file_path.name}' ({prev_hash[:8]} -> {file_hash[:8]}). Invalidating cache...")

            if file_hash != prev_hash and latents_pt.exists():
                try:
                    latents_pt.unlink()
                    print(f"🗑️ [voice_cloner] Deleted stale latents: {latents_pt.name}")
                except Exception as e:
                    logger.warning(f"Could not delete {latents_pt}: {e}")

            if preview_mp3.exists():
                preview_mp3.unlink(missing_ok=True)

            cond_path, cond_mode, cond_meta = condition_reference_audio(
                input_path=file_path,
                output_path=cond_wav,
                voice_id=latent_slug
            )
            create_preview_audio(cond_path, latent_slug)
            latent_ready_path, latent_status = ensure_xtts_speaker_latent(latent_slug, cond_path, force=(file_hash != prev_hash))
            is_dhruv = (voice_id == DHRUV_CANONICAL_ID)
            is_arjun = (voice_id == ARJUN_CANONICAL_ID)
            fallback_voice = DHRUV_NON_MADHUR_FALLBACK if is_dhruv else "hi-IN-MadhurNeural"

            if is_dhruv:
                v_name = "Dhruv (ध्रुव)"
                v_short = "Dhruv"
                v_disp = "Dhruv (ध्रुव) — Close-Mic Intimate Baritone"
                v_langs = ["hindi", "urdu"]
                v_timbre = "Close-Mic Intimate Baritone • XTTS-v2"
                v_tags = ["dhruv", "cloned", "reference", "hindi", "urdu", "xtts", "poetic_pick"]
                v_group = "Native Poetic Voices"
            elif is_arjun:
                v_name = "Arjun (अर्जुन) — Clipchamp Clone"
                v_short = "Arjun"
                v_disp = "Arjun (अर्जुन) — Clipchamp Voice Clone"
                v_langs = ["hindi", "hinglish"]
                v_timbre = "Warm Clipchamp Narrator • XTTS-v2"
                v_tags = ["arjun", "clipchamp", "cloned", "reference", "hindi", "hinglish", "xtts", "poetic_pick"]
                v_group = "My Cloned Voices"
            else:
                v_name = prev_entry.get("name") or f"{clean_name} (Cloned Voice)"
                v_short = prev_entry.get("short_name") or clean_name
                v_disp = prev_entry.get("display_name") or f"🎙️ {clean_name} (HD Clone)"
                v_langs = prev_entry.get("languages") or ["hindi"]
                v_timbre = f"HD Reference Clone • {cond_mode}"
                v_tags = ["cloned", "my_cloned_voices", "reference", "hindi", "urdu", "custom"]
                v_group = "My Cloned Voices"

            q_report = cond_meta.get("quality_report") or {}
            can_cloud = bool(runtime_status.get("cloud_provider"))
            active_clone_engine = (
                "XTTS-v2-Clone" if (xtts_available and latent_ready_path)
                else (runtime_status.get("local_fallback_engine") or ("cloud_clone" if can_cloud else "cloned"))
            )
            entry = {
                "id": voice_id,
                "voice_id": voice_id,
                "slug": latent_slug,
                "name": v_name,
                "short_name": v_short,
                "display_name": v_disp,
                "group": v_group,
                "owner_hash": owner_hash,
                "owner_scoped": bool(owner_hash),
                "source_file": file_path.name,
                "source_path": str(file_path.resolve()),
                "file_hash": file_hash,
                "file_size": file_size,
                "conditioned_path": str(cond_path.resolve()),
                "hd_archival_path": cond_meta.get("hd_archival_path", ""),
                "latent_path": str(latent_ready_path.resolve()) if latent_ready_path else str(latents_pt),
                "reference_transcript": prev_entry.get("reference_transcript", ""),
                "r2_conditioned_url": prev_entry.get("r2_conditioned_url", ""),
                "r2_raw_url": prev_entry.get("r2_raw_url", ""),
                "cloud_provider": prev_entry.get("cloud_provider") or runtime_status.get("cloud_provider", ""),
                "cloud_voice_id": prev_entry.get("cloud_voice_id", ""),
                "quality_score": cond_meta.get("quality_score", q_report.get("score", 0)),
                "quality_report": q_report,
                "xtts_available": xtts_available,
                "xtts_latent_ready": bool(latent_ready_path and latent_ready_path.exists()),
                "xtts_status": latent_status,
                "conditioning_mode": cond_mode,
                "silent_gap_ratio": cond_meta.get("silent_gap_ratio", 0.0),
                "duration_sec": cond_meta.get("duration_sec", 0.0),
                "last_conditioned": cond_meta.get("timestamp", datetime.now(timezone.utc).isoformat()),
                "gender": prev_entry.get("gender") or ("Female" if any(w in voice_id for w in ["female", "swara", "neerja", "priya", "gul", "uzma", "meera"]) else "Male"),
                "language": prev_entry.get("language") or "Hindi",
                "languages": v_langs,
                "engine": active_clone_engine,
                "is_cloned": True,
                "fallback_voice_id": fallback_voice,
                "fallback_neural_voice": fallback_voice,
                "xtts_decode_config": dict(DHRUV_XTTS_DECODE_DEFAULTS),
                "timbre": v_timbre if (xtts_available and latent_ready_path) else f"{v_short} • {cond_mode}",
                "timbre_profile": "baritone_poetic" if (is_dhruv or is_arjun) else "cloned_reference",
                "is_poetic_pick": True,
                "poetic_score": 99 if (is_dhruv or is_arjun) else 98,
                "badge": "HD CLONE • STUDIO READY" if runtime_status.get("can_synthesize_clones") else "HD SAVED • CONFIGURE CLONE",
                "tags": v_tags,
            }
        else:
            entry = prev_entry.copy()
            is_dhruv = (voice_id == DHRUV_CANONICAL_ID)
            is_arjun = (voice_id == ARJUN_CANONICAL_ID)
            fallback_voice = DHRUV_NON_MADHUR_FALLBACK if is_dhruv else entry.get("fallback_voice_id", "hi-IN-MadhurNeural")
            if is_dhruv and fallback_voice == "hi-IN-MadhurNeural":
                fallback_voice = DHRUV_NON_MADHUR_FALLBACK
            latent_ready_path, latent_status = ensure_xtts_speaker_latent(latent_slug, cond_wav, force=False)
            entry.update({
                "id": voice_id,
                "voice_id": voice_id,
                "slug": latent_slug,
                "group": entry.get("group") or "My Cloned Voices",
                "owner_hash": owner_hash,
                "owner_scoped": bool(owner_hash),
                "source_path": str(file_path.resolve()),
                "conditioned_path": str(cond_wav.resolve()),
                "latent_path": str(latent_ready_path.resolve()) if latent_ready_path else str(latents_pt),
                "xtts_available": xtts_available,
                "xtts_latent_ready": bool(latent_ready_path and latent_ready_path.exists()),
                "xtts_status": latent_status,
                "fallback_voice_id": fallback_voice,
                "fallback_neural_voice": fallback_voice,
                "xtts_decode_config": dict(DHRUV_XTTS_DECODE_DEFAULTS),
                "is_cloned": True,
            })
            if is_arjun:
                entry.setdefault("languages", ["hindi", "hinglish"])

            if not preview_mp3.exists():
                create_preview_audio(cond_wav, latent_slug)

        updated_manifest[voice_id] = entry
        active_voices[voice_id] = entry

    # Retain cloud/R2-backed cloned entries even if local /tmp restarted on Vercel
    for v_id, prev in list(manifest.items()):
        if v_id not in active_voices and isinstance(prev, dict) and prev.get("r2_conditioned_url"):
            active_voices[v_id] = prev
            updated_manifest[v_id] = prev

    # Prune deleted local-only keys from manifest
    for v_id in list(updated_manifest.keys()):
        if v_id not in active_voices:
            del updated_manifest[v_id]

    save_manifest(updated_manifest)
    return active_voices


def get_conditioned_voice_path(voice_id: str) -> Optional[Path]:
    """Retrieves the conditioned reference .wav file path for a given cloned voice."""
    if re.search(r"d\s*h?\s*r\s*u\s*v", str(voice_id or "").lower()):
        return None
    cond_path = CONDITIONED_DIR / f"{voice_id}.wav"
    if cond_path.exists() and cond_path.stat().st_size > 1000:
        return cond_path
    return None


def get_voice_preview_path(voice_id: str) -> Optional[Path]:
    """
    Retrieves the audition sample path for POST /api/voices/preview.
    Prefers web-optimized data/previews/<slug>.mp3, falls back to .wav.
    """
    if re.search(r"d\s*h?\s*r\s*u\s*v", str(voice_id or "").lower()):
        return None
    mp3_preview = PREVIEWS_DIR / f"{voice_id}.mp3"
    if mp3_preview.exists() and mp3_preview.stat().st_size > 500:
        return mp3_preview
    cond_wav = CONDITIONED_DIR / f"{voice_id}.wav"
    if cond_wav.exists() and cond_wav.stat().st_size > 1000:
        return cond_wav
    return None


# ---------------------------------------------------------------------------
# Pluggable Local-GPU (XTTS-v2 / IndicF5 / Chatterbox) & Cloud Cloning Adapters
# ---------------------------------------------------------------------------

def is_indicf5_available() -> bool:
    """Checks for optional local AI4Bharat IndicF5 runtime (lazy)."""
    return importlib.util.find_spec("indicf5") is not None or importlib.util.find_spec("f5_tts") is not None


def is_chatterbox_available() -> bool:
    """Checks for optional local Resemble Chatterbox multilingual runtime (lazy)."""
    return importlib.util.find_spec("chatterbox") is not None


def get_clone_runtime_status() -> Dict[str, Any]:
    """Reports available local-GPU and Vercel cloud cloning providers cleanly."""
    xtts_ok = is_coqui_xtts_available()
    indicf5_ok = is_indicf5_available()
    chatterbox_ok = is_chatterbox_available()
    cloud_provider = os.environ.get("CLONE_PROVIDER", "").strip().lower()
    if cloud_provider == "elevenlabs" and not os.environ.get("ELEVENLABS_API_KEY", "").strip():
        cloud_provider = ""
    elif cloud_provider == "cartesia":
        from backend.services.owner_settings_vault import get_runtime_tts_config
        if not str(get_runtime_tts_config().get("cartesia_api_key") or "").strip():
            cloud_provider = ""
    elif cloud_provider == "remote_gpu" and not os.environ.get("REMOTE_CLONE_WORKER_URL", "").strip():
        cloud_provider = ""
    elif cloud_provider not in ("elevenlabs", "cartesia", "remote_gpu"):
        cloud_provider = ""

    local_fallback = (
        "local_indicf5" if indicf5_ok
        else ("local_chatterbox" if chatterbox_ok else "")
    )
    can_synth = bool(xtts_ok or indicf5_ok or chatterbox_ok or cloud_provider)
    return {
        "local_xtts": xtts_ok,
        "local_indicf5": indicf5_ok,
        "local_chatterbox": chatterbox_ok,
        "local_fallback_engine": local_fallback,
        "cloud_provider": cloud_provider,
        "can_synthesize_clones": can_synth,
    }


def _rehydrate_conditioned_wav_from_r2(voice_meta: Dict[str, Any]) -> Optional[Path]:
    """Downloads user's conditioned 24kHz WAV from R2 on cold serverless workers if missing in /tmp."""
    slug = str(voice_meta.get("slug") or voice_meta.get("id") or "custom").strip()
    local_wav = get_conditioned_voice_path(slug)
    if local_wav and local_wav.exists():
        return local_wav
    r2_url = str(voice_meta.get("r2_conditioned_url") or "").strip()
    if not r2_url:
        return None
    try:
        from urllib.request import Request as UrlReq, urlopen
        from backend.services.r2_storage import is_allowed_staged_media_url
        if not is_allowed_staged_media_url(r2_url):
            return None
        ensure_directories()
        dst = CONDITIONED_DIR / f"{slug}.wav"
        req = UrlReq(r2_url, headers={"User-Agent": "MehfilVoiceStudio/1.0"})
        with urlopen(req, timeout=20) as resp:
            data = resp.read()
        if data and len(data) > 1000:
            dst.write_bytes(data)
            return dst
    except Exception as exc:
        logger.warning(f"⚠️ [voice_cloner] R2 rehydration failed for '{slug}': {exc}")
    return None


def _synthesize_with_indicf5(
    *,
    text: str,
    ref_wav: Path,
    ref_transcript: str,
    speed: float = 1.0,
) -> AudioSegment:
    """Pluggable local IndicF5 zero-shot cloning hook (strictly lazy-imported)."""
    if not is_indicf5_available():
        raise ValueError("IndicF5 is not installed in active environment.")
    from transformers import AutoModel  # noqa: WPS433
    import numpy as np
    import io as _io
    import scipy.io.wavfile as wavfile

    model = AutoModel.from_pretrained("ai4bharat/IndicF5", trust_remote_code=True)
    audio = model(
        text,
        ref_audio_path=str(ref_wav),
        ref_text=ref_transcript or "नमस्ते, मेरी आवाज़ बिल्कुल शांत और साफ़ है।",
    )
    arr = np.asarray(audio, dtype=np.float32)
    pcm16 = np.clip(arr * 32767.0, -32768, 32767).astype(np.int16)
    buf = _io.BytesIO()
    wavfile.write(buf, 24000, pcm16)
    buf.seek(0)
    return AudioSegment.from_wav(buf).set_frame_rate(44100).set_channels(1).set_sample_width(2)


def _synthesize_with_chatterbox(
    *,
    text: str,
    ref_wav: Path,
    language_id: str = "hi",
) -> AudioSegment:
    """Pluggable local Chatterbox Multilingual cloning hook (strictly lazy-imported)."""
    if not is_chatterbox_available():
        raise ValueError("Chatterbox TTS is not installed in active environment.")
    import torch
    import numpy as np
    import scipy.io.wavfile as wavfile
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS

    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = ChatterboxMultilingualTTS.from_pretrained(device=device)
    wav_tensor = model.generate(text, audio_prompt_path=str(ref_wav), language_id=language_id or "hi")
    arr = wav_tensor.squeeze().detach().cpu().numpy().astype(np.float32)
    pcm16 = np.clip(arr * 32767.0, -32768, 32767).astype(np.int16)
    buf = io.BytesIO()
    wavfile.write(buf, int(getattr(model, "sr", 24000)), pcm16)
    buf.seek(0)
    return AudioSegment.from_wav(buf).set_frame_rate(44100).set_channels(1).set_sample_width(2)


def _synthesize_with_cloud_clone(
    *,
    text: str,
    voice_meta: Dict[str, Any],
    ref_wav: Optional[Path],
    speed: float = 1.0,
) -> AudioSegment:
    """
    Vercel / cloud cloning synthesis adapter configured cleanly via CLONE_PROVIDER env:
      - CLONE_PROVIDER=elevenlabs  (ELEVENLABS_API_KEY)
      - CLONE_PROVIDER=cartesia    (CARTESIA_API_KEY)
      - CLONE_PROVIDER=remote_gpu  (REMOTE_CLONE_WORKER_URL [+ REMOTE_CLONE_WORKER_TOKEN])
    """
    import urllib.request
    import urllib.error

    status = get_clone_runtime_status()
    provider = status["cloud_provider"]
    if not provider:
        raise ValueError(
            "Voice sample is saved in HD, but no cloning runtime is configured on this server. "
            "Run local GPU mode (XTTS-v2 / IndicF5) or set CLONE_PROVIDER (elevenlabs | cartesia | remote_gpu) on Vercel."
        )

    slug = str(voice_meta.get("slug") or voice_meta.get("id") or "custom").strip()

    if provider == "remote_gpu":
        worker_url = os.environ["REMOTE_CLONE_WORKER_URL"].strip().rstrip("/") + "/synthesize"
        headers = {"Content-Type": "application/json"}
        tok = os.environ.get("REMOTE_CLONE_WORKER_TOKEN", "").strip()
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
        payload = json.dumps({
            "text": text,
            "voice_id": slug,
            "reference_audio_url": voice_meta.get("r2_conditioned_url", ""),
            "reference_transcript": voice_meta.get("reference_transcript", ""),
            "speed": float(speed),
            "language": "hi",
        }).encode("utf-8")
        req = urllib.request.Request(worker_url, data=payload, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=45) as resp:
            audio_bytes = resp.read()
        tmp = CONDITIONED_DIR / f"_cloud_{slug}_{os.getpid()}.wav"
        try:
            tmp.write_bytes(audio_bytes)
            _decode_audio_to_wav_ffmpeg(tmp, tmp.with_suffix(".pcm.wav"), sample_rate=44100)
            seg = AudioSegment.from_wav(str(tmp.with_suffix(".pcm.wav")))
            return seg.set_frame_rate(44100).set_channels(1).set_sample_width(2)
        finally:
            tmp.unlink(missing_ok=True)
            tmp.with_suffix(".pcm.wav").unlink(missing_ok=True)

    if provider == "elevenlabs":
        api_key = os.environ["ELEVENLABS_API_KEY"].strip()
        el_voice_id = str(voice_meta.get("cloud_voice_id") or "").strip()
        if not el_voice_id:
            if not ref_wav or not ref_wav.exists():
                raise ValueError("Missing reference WAV to register ElevenLabs instant voice clone.")
            boundary = f"----MehfilBoundary{os.getpid()}"
            wav_bytes = ref_wav.read_bytes()
            body = (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="name"\r\n\r\nMehfil-{slug}\r\n'
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="files"; filename="{slug}.wav"\r\n'
                f"Content-Type: audio/wav\r\n\r\n"
            ).encode("utf-8") + wav_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")
            add_req = urllib.request.Request(
                "https://api.elevenlabs.io/v1/voices/add",
                data=body,
                headers={"xi-api-key": api_key, "Content-Type": f"multipart/form-data; boundary={boundary}"},
                method="POST",
            )
            with urllib.request.urlopen(add_req, timeout=30) as resp:
                add_data = json.loads(resp.read().decode("utf-8"))
            el_voice_id = str(add_data.get("voice_id") or "").strip()
            if el_voice_id:
                m = load_manifest()
                vid_key = str(voice_meta.get("id") or slug)
                if vid_key in m:
                    m[vid_key]["cloud_voice_id"] = el_voice_id
                    m[vid_key]["cloud_provider"] = "elevenlabs"
                    save_manifest(m)
        if not el_voice_id:
            raise RuntimeError("ElevenLabs did not return a cloned voice_id.")

        tts_payload = json.dumps({
            "text": text,
            "model_id": "eleven_multilingual_v2",
            "voice_settings": {"stability": 0.52, "similarity_boost": 0.85, "speed": max(0.75, min(1.25, float(speed)))},
        }).encode("utf-8")
        tts_req = urllib.request.Request(
            f"https://api.elevenlabs.io/v1/text-to-speech/{el_voice_id}",
            data=tts_payload,
            headers={"xi-api-key": api_key, "Content-Type": "application/json", "Accept": "audio/mpeg"},
            method="POST",
        )
        with urllib.request.urlopen(tts_req, timeout=45) as resp:
            mp3_bytes = resp.read()
        tmp_mp3 = CONDITIONED_DIR / f"_el_{slug}_{os.getpid()}.mp3"
        tmp_wav = CONDITIONED_DIR / f"_el_{slug}_{os.getpid()}.wav"
        try:
            tmp_mp3.write_bytes(mp3_bytes)
            _decode_audio_to_wav_ffmpeg(tmp_mp3, tmp_wav, sample_rate=44100)
            return AudioSegment.from_wav(str(tmp_wav)).set_frame_rate(44100).set_channels(1).set_sample_width(2)
        finally:
            tmp_mp3.unlink(missing_ok=True)
            tmp_wav.unlink(missing_ok=True)

    # provider == "cartesia"
    from backend.services.owner_settings_vault import get_runtime_tts_config
    api_key = str(get_runtime_tts_config().get("cartesia_api_key") or "").strip()
    if not api_key:
        raise ValueError("Cartesia API key is not configured.")
    cart_voice_id = str(voice_meta.get("cloud_voice_id") or "").strip()
    if not cart_voice_id:
        raise ValueError("Cartesia cloning requires cloud_voice_id or pre-registered Cartesia voice.")
    tts_payload = json.dumps({
        "model_id": "sonic-multilingual",
        "transcript": text,
        "voice": {"mode": "id", "id": cart_voice_id},
        "language": "hi",
        "output_format": {"container": "wav", "encoding": "pcm_s16le", "sample_rate": 44100},
    }).encode("utf-8")
    req = urllib.request.Request(
        "https://api.cartesia.ai/tts/bytes",
        data=tts_payload,
        headers={"X-API-Key": api_key, "Cartesia-Version": "2024-06-10", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=45) as resp:
        wav_bytes = resp.read()
    return AudioSegment.from_wav(io.BytesIO(wav_bytes)).set_frame_rate(44100).set_channels(1).set_sample_width(2)


def synthesize_with_clone_router(
    *,
    text: str,
    voice_meta: Dict[str, Any],
    temperature: float = 0.52,
    speed: float = 1.0,
) -> AudioSegment:
    """
    Unified HD clone synthesis router (strictly refuses silent substitution):
      1. Local XTTS-v2 (if installed)
      2. Local IndicF5 / Chatterbox hooks (if installed)
      3. Vercel Cloud Cloning Adapter (if CLONE_PROVIDER is configured)
      4. Raises explicit actionable ValueError when unconfigured.
    """
    slug = str(voice_meta.get("slug") or voice_meta.get("id") or "custom").strip()
    decode_cfg = voice_meta.get("xtts_decode_config") or {}
    ref_clip = get_conditioned_voice_path(slug) or _rehydrate_conditioned_wav_from_r2(voice_meta)

    if is_coqui_xtts_available():
        xtts_text = _prepare_xtts_terminal_text(text)
        return synthesize_with_xtts_clone(
            text=xtts_text,
            latent_slug=slug,
            wav_path=ref_clip,
            temperature=temperature,
            top_k=int(decode_cfg.get("top_k", 45)),
            top_p=float(decode_cfg.get("top_p", 0.82)),
            repetition_penalty=float(decode_cfg.get("repetition_penalty", 8.0)),
            length_penalty=float(decode_cfg.get("length_penalty", 1.0)),
            speed=max(0.75, min(1.35, float(speed))),
            language=str(decode_cfg.get("language", "hi")),
        )
    if is_indicf5_available() and ref_clip:
        return _synthesize_with_indicf5(
            text=text,
            ref_wav=ref_clip,
            ref_transcript=str(voice_meta.get("reference_transcript") or ""),
            speed=speed,
        )
    if is_chatterbox_available() and ref_clip:
        return _synthesize_with_chatterbox(
            text=text,
            ref_wav=ref_clip,
            language_id=str(decode_cfg.get("language", "hi")),
        )
    return _synthesize_with_cloud_clone(
        text=text,
        voice_meta=voice_meta,
        ref_wav=ref_clip,
        speed=speed,
    )
