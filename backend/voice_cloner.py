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
import time
import shutil
import hashlib
import importlib.util
import logging
import subprocess
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional, Tuple

from pydub import AudioSegment
from pydub.silence import detect_silence, detect_leading_silence

from backend.config import BASE_DIR, DATA_DIR, FFMPEG_PATH, VOICES_DIR

logger = logging.getLogger("mehfil.voice_cloner")

ARJUN_CANONICAL_ID = "arjun-clipchamp"
XTTS_LATENT_VERSION = 2
CLONE_XTTS_DECODE_DEFAULTS = {
    "temperature": 0.52,
    "top_k": 45,
    "top_p": 0.82,
    "repetition_penalty": 8.0,
    "length_penalty": 1.0,
    "speed": 0.98,
    "language": "hi",
}

KAVYA_CLONE_XTTS_DECODE_CONFIG = {
    "temperature": 0.36,
    "top_k": 40,
    "top_p": 0.78,
    "repetition_penalty": 8.0,
    "length_penalty": 1.0,
    "speed": 1.65,
    "atempo": 1.12,
    "language": "hi",
}

_XTTS_MODEL_SINGLETON = None
_XTTS_LOAD_FAILED = False


def _resolve_clone_worker_url() -> str:
    for env_key in ("CLONE_WORKER_URL", "COLAB_TTS_URL", "XTTS_WORKER_URL", "RVC_WORKER_URL"):
        val = (os.environ.get(env_key) or "").strip().rstrip("/")
        if val:
            return val
    return ""


_REMOTE_WORKER_PROBE_CACHE: Dict[str, Any] = {"url": "", "ts": 0.0, "online": False, "reason": ""}


def get_clone_worker_status(slug: str = "", force_probe: bool = False) -> Dict[str, Any]:
    """
    Checks live health status of local GPU XTTS-v2 or remote Colab clone worker.
    Never triggers heavy model download or crashes in serverless CPU environments.
    """
    clean_slug = re.sub(r"[^a-z0-9_]+", "_", str(slug or "").strip().lower()).strip("_")
    ref_clip = None
    if clean_slug:
        for ext in AUDIO_EXTENSIONS:
            cand = VOICES_DIR / f"{clean_slug}{ext}"
            if cand.exists() and cand.stat().st_size > 1000:
                ref_clip = cand
                break
        cond_wav = CONDITIONED_DIR / f"{clean_slug}.wav"
        has_ref = bool(ref_clip or (cond_wav.exists() and cond_wav.stat().st_size > 1000))
    else:
        has_ref = any(
            p.suffix.lower() in AUDIO_EXTENSIONS and p.stat().st_size > 1000
            for p in VOICES_DIR.iterdir()
            if p.is_file()
        ) if VOICES_DIR.exists() else False

    worker_url = _resolve_clone_worker_url()
    if worker_url:
        now = time.monotonic()
        if not force_probe and _REMOTE_WORKER_PROBE_CACHE["url"] == worker_url and (now - _REMOTE_WORKER_PROBE_CACHE["ts"]) < 15.0:
            remote_ok = bool(_REMOTE_WORKER_PROBE_CACHE["online"])
            reason = str(_REMOTE_WORKER_PROBE_CACHE["reason"])
        else:
            remote_ok = False
            reason = "Remote clone worker unreachable"
            try:
                import requests
                resp = requests.get(f"{worker_url}/health", timeout=2.0)
                if resp.status_code < 400:
                    remote_ok = True
                    reason = "Remote Colab/GPU clone worker online"
                else:
                    reason = f"Remote worker HTTP {resp.status_code}"
            except Exception as exc:
                reason = f"Remote clone worker offline: {exc}"
            _REMOTE_WORKER_PROBE_CACHE.update({"url": worker_url, "ts": now, "online": remote_ok, "reason": reason})

        return {
            "online": remote_ok,
            "status": "Online" if remote_ok else "Offline",
            "backend": "remote_worker" if remote_ok else "offline",
            "worker_url": worker_url,
            "reference_clip_found": has_ref,
            "message": reason,
        }

    xtts_ready = is_coqui_xtts_available() and has_ref
    if xtts_ready:
        return {
            "online": True,
            "status": "Online",
            "backend": "xtts_local",
            "worker_url": "",
            "reference_clip_found": has_ref,
            "message": "Local Coqui XTTS-v2 worker online with reference clip",
        }

    if not is_coqui_xtts_available():
        msg = "Offline (local XTTS-v2/F5-TTS/RVC not installed and CLONE_WORKER_URL not configured)"
    else:
        msg = "Offline (reference audio clip missing in backend/voices/)"
    return {
        "online": False,
        "status": "Offline",
        "backend": "offline",
        "worker_url": "",
        "reference_clip_found": has_ref,
        "message": msg,
    }


CLONE_NON_MADHUR_CLOUD_ACTOR = "ur-IN-SalmanNeural"
CLONE_FEMALE_CLOUD_ACTOR = "ur-IN-GulNeural"


def resolve_clone_cloud_fallback_profile(voice_info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Non-Madhur Cloud Fallback profile for custom clones when local/remote GPU clone worker is Offline.
    Preserves voice gender & routes Kavya clones cleanly to Kavya's calibrated hi-IN Soprano profile.
    """
    base = dict(voice_info or {})
    vid = str(base.get("id") or base.get("voice_id") or base.get("slug") or "").strip().lower()
    gender = str(base.get("gender") or "").strip().lower()
    is_kavya_clone = "kavya" in vid
    is_female = is_kavya_clone or gender == "female" or any(
        w in vid for w in ("female", "swara", "neerja", "priya", "gul", "uzma", "meera", "shreya")
    )

    if is_kavya_clone:
        base.update({
            "id": "veena-kavya",
            "engine": "edge_tts",
            "use_xtts": False,
            "is_cloned": False,
            "synthesis_voice_id": "hi-IN-SwaraNeural",
            "fallback_voice_id": "hi-IN-SwaraNeural",
            "target_script": "devanagari",
            "language": "Hindi",
            "locale": "hi-IN",
            "compiler": "hi_in_sahityik",
            "rate_offset": -9,
            "pitch_offset": 4,
            "base_rate": -9,
            "base_pitch": 4,
            "is_cloud_fallback": True,
            "worker_mode": "kavya_cloud_calibrated",
        })
        return base

    if is_female:
        base.update({
            "engine": "edge_tts",
            "use_xtts": False,
            "is_cloned": False,
            "synthesis_voice_id": CLONE_FEMALE_CLOUD_ACTOR,
            "fallback_voice_id": CLONE_FEMALE_CLOUD_ACTOR,
            "target_script": "urdu",
            "language": "Urdu",
            "locale": "ur-IN",
            "compiler": "ur_script",
            "rate_offset": -5,
            "pitch_offset": 1,
            "base_rate": -5,
            "base_pitch": 1,
            "is_cloud_fallback": True,
            "worker_mode": "cloud_fallback",
        })
        return base

    base.update({
        "engine": "edge_tts",
        "use_xtts": False,
        "is_cloned": False,
        "synthesis_voice_id": CLONE_NON_MADHUR_CLOUD_ACTOR,
        "fallback_voice_id": CLONE_NON_MADHUR_CLOUD_ACTOR,
        "target_script": "urdu",
        "language": "Urdu",
        "locale": "ur-IN",
        "compiler": "ur_script",
        "rate_offset": -5,
        "pitch_offset": 2,
        "base_rate": -5,
        "base_pitch": 2,
        "is_cloud_fallback": True,
        "worker_mode": "cloud_fallback",
    })
    return base


def synthesize_via_remote_clone_worker(
    *,
    text: str,
    slug: str = "custom",
    speed: float = 0.96,
    pitch: int = 1,
    language: str = "hi",
) -> AudioSegment:
    """Invokes configured remote Colab/GPU clone worker (XTTS / F5-TTS / RVC) for cloned voices."""
    worker_url = _resolve_clone_worker_url()
    if not worker_url:
        raise RuntimeError("No CLONE_WORKER_URL / COLAB_TTS_URL configured for remote clone worker.")

    import requests

    resp = requests.post(
        f"{worker_url}/synthesize",
        json={"text": text, "voice_slug": slug, "speed": speed, "pitch": pitch, "language": language},
        timeout=45,
    )
    if resp.status_code >= 400 or not resp.content:
        raise RuntimeError(f"Clone worker HTTP {resp.status_code}: {resp.text[:200]}")

    ctype = (resp.headers.get("content-type") or "").lower()
    fmt = "mp3" if "mpeg" in ctype or "mp3" in ctype else "wav"
    return AudioSegment.from_file(io.BytesIO(resp.content), format=fmt).set_frame_rate(44100).set_channels(1)


def is_coqui_xtts_available() -> bool:
    """Checks whether Coqui TTS (XTTS-v2) and PyTorch are importable in this Python runtime."""
    return (
        importlib.util.find_spec("TTS") is not None
        and importlib.util.find_spec("torch") is not None
    )


def _canonical_clone_identity(file_path: Path) -> Tuple[str, str, str]:
    """
    Maps discovered reference clips (including *arjun* variants)
    to their canonical studio ID, latent slug, and clean display label.
    """
    stem = file_path.stem.strip()
    parent_name = file_path.parent.name.strip().lower()
    combined = f"{stem.lower()} {parent_name}"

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
    Produces a speech-only dry reference WAV for XTTS-v2 speaker embedding extraction.
    Clean pre-isolated clips (`*_clean`) bypass FFT spectral denoising (`afftdn`) so high-frequency
    vocal harmonics (4-12 kHz) stay crystal-faithful for maximum speaker similarity.
    """
    ensure_directories()
    dry_path = CONDITIONED_DIR / f"_cond_dry_{slug}.wav"
    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    is_already_clean = ("_clean" in src_wav.stem.lower()) or ("_clean" in str(slug or "").lower())
    if is_already_clean:
        af = (
            "highpass=f=80,"
            "loudnorm=I=-18:TP=-1.5:LRA=7"
        )
    else:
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
    atempo: float = 1.0,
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
            temperature=max(0.32, min(0.68, float(temperature))),
            top_k=int(top_k),
            top_p=float(top_p),
            repetition_penalty=max(6.0, min(10.0, float(repetition_penalty))),
            length_penalty=float(length_penalty),
            speed=max(0.80, min(1.75, float(speed))),
            enable_text_splitting=False,
        )
        wav_arr = np.asarray(out["wav"], dtype=np.float32)
        pcm16 = np.clip(wav_arr * 32767.0, -32768, 32767).astype(np.int16)
        buf = io.BytesIO()
        wavfile.write(buf, 24000, pcm16)
        buf.seek(0)
        seg = AudioSegment.from_file(buf, format="wav").set_frame_rate(44100).set_channels(1).set_sample_width(2)
        eff_atempo = max(0.75, min(1.35, float(atempo)))
        if abs(eff_atempo - 1.0) >= 0.02 and len(seg) >= 120:
            ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
            inb = io.BytesIO()
            seg.export(inb, format="wav")
            proc = subprocess.Popen(
                [ffmpeg_bin, "-y", "-f", "wav", "-i", "pipe:0", "-af", f"atempo={eff_atempo:.3f}", "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le", "-f", "wav", "pipe:1"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            outb, _ = proc.communicate(input=inb.getvalue())
            if proc.returncode == 0 and len(outb) > 200:
                seg = AudioSegment.from_file(io.BytesIO(outb), format="wav").set_frame_rate(44100).set_channels(1).set_sample_width(2)
        return seg
    except ValueError:
        raise
    except Exception as exc:
        print(f"[TTS-ERROR] XTTS synthesis failed for {latent_slug}: {exc}")
        raise RuntimeError(f"XTTS-v2 synthesis failed for {latent_slug}: {exc}") from exc

# Directories (VOICES_DIR is routed to /tmp when running on read-only serverless FS)
MANIFEST_PATH = VOICES_DIR / "manifest.json"
CONDITIONED_DIR = DATA_DIR / "conditioned_voices"
LATENTS_DIR = DATA_DIR / "voice_latents"
PREVIEWS_DIR = DATA_DIR / "previews"

# Supported input audio extensions
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac"}

def ensure_directories():
    """Ensures all required storage directories exist."""
    try:
        VOICES_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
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
    Detects dead/sigh gaps longer than min_gap_sec (default 0.6s).
    
    Returns:
        (gap_ratio, gap_count, total_gap_seconds)
    """
    try:
        seg = AudioSegment.from_file(audio_path)
        total_len_ms = len(seg)
        if total_len_ms == 0:
            return 0.0, 0, 0.0

        min_gap_ms = int(min_gap_sec * 1000)
        
        # Dead silence threshold: check room floor relative to clip dBFS
        # Clean speech has RMS ~-22dBFS and room floor around -55dBFS to -65dBFS.
        thresh = min(silence_thresh_db, seg.dBFS - 35.0) if seg.dBFS > -50 else silence_thresh_db

        gaps = detect_silence(seg, min_silence_len=min_gap_ms, silence_thresh=thresh)
        total_gap_ms = sum(end - start for start, end in gaps)
        gap_ratio = round(total_gap_ms / total_len_ms, 4)
        
        return gap_ratio, len(gaps), round(total_gap_ms / 1000.0, 2)
    except Exception as e:
        logger.warning(f"⚠️ [voice_cloner] Gap ratio calculation note for {audio_path.name}: {e}")
        return 0.0, 0, 0.0

def condition_reference_audio(
    input_path: Path,
    output_path: Optional[Path] = None,
    voice_id: Optional[str] = None
) -> Tuple[Path, str, Dict[str, Any]]:
    """
    Conditions a reference voice clip for TTS voice cloning.
    
    Conditioning Modes:
    1. 'Gentle Master':
       Triggered if filename contains '_clean' OR dead/sigh gap ratio (< 20% > 0.6s).
       Bypasses mid-clip slicing. Applies studio mastering:
       - 24000 Hz, mono, 16-bit PCM (.wav)
       - highpass=f=75 (sub-bass cleanup)
       - gentle leading/trailing dead silence trim at -45dB
       - loudnorm=I=-18:TP=-1.5:LRA=9 (EBU R128 loudness standard)
       Preserves natural poetic pauses, breaths, and soft Urdu consonants (ज़, फ़, ख़, हैं).
       
    2. 'Pause-Gate Trim':
       Triggered for noisy/raw clips with >= 20% long dead/sigh gaps.
       Gently clamps dead silences (> 0.6s) to 250ms natural transition waqfa,
       then applies studio mastering.
       
    Returns:
        (output_path, conditioning_mode, metadata)
    """
    ensure_directories()
    
    v_id = voice_id or input_path.stem.lower().replace(" ", "_")
    out_path = output_path or (CONDITIONED_DIR / f"{v_id}.wav")
    
    # 1. Inspect filename and silence/unvoiced gap ratio
    has_clean_tag = ("_clean" in input_path.stem.lower())
    gap_ratio, gap_count, total_gap_sec = calculate_dead_gap_ratio(input_path, min_gap_sec=0.6)
    
    is_gentle = has_clean_tag or (gap_ratio < 0.20)
    conditioning_mode = "Gentle Master" if is_gentle else "Pause-Gate Trim"
    
    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    
    if is_gentle:
        # GENTLE MASTERING (Clean Reference Safeguard)
        # Slicing bypassed completely. Leading/trailing dead silence trimmed at -45dB.
        filter_chain = (
            "silenceremove=start_periods=1:start_duration=0.05:start_threshold=-45dB,"
            "areverse,silenceremove=start_periods=1:start_duration=0.05:start_threshold=-45dB,areverse,"
            "highpass=f=75,"
            "loudnorm=I=-18:TP=-1.5:LRA=9"
        )
        
        cmd = [
            ffmpeg_bin,
            "-y",
            "-i", str(input_path),
            "-af", filter_chain,
            "-ar", "24000",
            "-ac", "1",
            "-c:a", "pcm_s16le",
            str(out_path)
        ]
        
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            logger.error(f"❌ [voice_cloner] Gentle master ffmpeg failed: {proc.stderr[:400]}")
            # Fallback direct mastering
            cmd_fallback = [
                ffmpeg_bin, "-y", "-i", str(input_path),
                "-af", "highpass=f=75,loudnorm=I=-18:TP=-1.5:LRA=9",
                "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le", str(out_path)
            ]
            subprocess.run(cmd_fallback, check=True)
            
    else:
        # PAUSE-GATE TRIM (Noisy / Excessive Dead Pause Gating)
        # Clamp dead gaps > 0.6s to 250ms, then master
        try:
            from pydub.silence import split_on_silence
            seg = AudioSegment.from_file(input_path)
            chunks = split_on_silence(
                seg,
                min_silence_len=600,
                silence_thresh=min(-50.0, seg.dBFS - 25.0),
                keep_silence=250
            )
            if chunks:
                combined = chunks[0]
                pause = AudioSegment.silent(duration=250)
                for chunk in chunks[1:]:
                    combined += pause + chunk
            else:
                combined = seg
                
            tmp_gated = CONDITIONED_DIR / f"_tmp_{v_id}.wav"
            combined.export(str(tmp_gated), format="wav")
            
            # Apply studio mastering to gated audio
            filter_chain = "highpass=f=75,loudnorm=I=-18:TP=-1.5:LRA=9"
            cmd = [
                ffmpeg_bin, "-y", "-i", str(tmp_gated),
                "-af", filter_chain,
                "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le",
                str(out_path)
            ]
            subprocess.run(cmd, check=True, capture_output=True)
            if tmp_gated.exists():
                tmp_gated.unlink(missing_ok=True)
        except Exception as e:
            logger.warning(f"⚠️ [voice_cloner] Pause-gate fallback for {v_id}: {e}")
            cmd = [
                ffmpeg_bin, "-y", "-i", str(input_path),
                "-af", "highpass=f=75,loudnorm=I=-18:TP=-1.5:LRA=9",
                "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le",
                str(out_path)
            ]
            subprocess.run(cmd, check=True, capture_output=True)

    # Inspect conditioned audio duration
    try:
        cond_seg = AudioSegment.from_file(out_path)
        duration_sec = round(len(cond_seg) / 1000.0, 2)
    except Exception:
        duration_sec = 0.0

    meta = {
        "voice_id": v_id,
        "conditioning_mode": conditioning_mode,
        "silent_gap_ratio": gap_ratio,
        "gap_count": gap_count,
        "total_gap_sec": total_gap_sec,
        "has_clean_tag": has_clean_tag,
        "duration_sec": duration_sec,
        "sample_rate": 24000,
        "channels": 1,
        "conditioned_path": str(out_path),
        "timestamp": datetime.now(timezone.utc).isoformat()
    }

    # Explicit logging requirement
    print(f"🎙️ [voice_cloner] [{v_id}] Applied {conditioning_mode} | Gap ratio: {gap_ratio*100:.1f}% (Gaps: {gap_count}) | Duration: {duration_sec}s -> {out_path.name}")
    logger.info(f"🎙️ [voice_cloner] [{v_id}] Applied {conditioning_mode}: {out_path.name} ({duration_sec}s)")

    return out_path, conditioning_mode, meta

def load_manifest() -> Dict[str, Any]:
    """Loads backend/voices/manifest.json if it exists."""
    ensure_directories()
    if MANIFEST_PATH.exists():
        try:
            with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"⚠️ [voice_cloner] Error reading manifest.json: {e}")
    return {}

def save_manifest(manifest: Dict[str, Any]):
    """Persists voice manifest to backend/voices/manifest.json."""
    ensure_directories()
    try:
        with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.error(f"❌ [voice_cloner] Failed to save manifest.json: {e}")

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
    
    # 1. Scan reference clips in backend/voices/ (top-level + one-level subfolders like backend/voices/dhruv/)
    found_files: List[Path] = []
    for f in VOICES_DIR.iterdir():
        if f.is_file() and f.suffix.lower() in AUDIO_EXTENSIONS:
            found_files.append(f)
        elif f.is_dir():
            for sub_f in f.iterdir():
                if sub_f.is_file() and sub_f.suffix.lower() in AUDIO_EXTENSIONS:
                    found_files.append(sub_f)

    xtts_available = is_coqui_xtts_available()

    for file_path in sorted(found_files, key=lambda p: p.name.lower()):
        voice_id, latent_slug, clean_name = _canonical_clone_identity(file_path)
        if voice_id in active_voices:
            continue

        file_hash = compute_file_hash(file_path)
        file_size = file_path.stat().st_size

        cond_wav = CONDITIONED_DIR / f"{latent_slug}.wav"
        latents_pt = LATENTS_DIR / f"{latent_slug}.pt"
        preview_mp3 = PREVIEWS_DIR / f"{latent_slug}.mp3"

        prev_entry = manifest.get(voice_id) or manifest.get(latent_slug) or {}
        prev_hash = prev_entry.get("file_hash", "")

        needs_regeneration = (
            force_refresh or
            (file_hash != prev_hash) or
            not cond_wav.exists() or
            cond_wav.stat().st_size < 1000
        )

        if needs_regeneration:
            if prev_hash and file_hash != prev_hash:
                print(f"🔄 [voice_cloner] Hash changed for '{file_path.name}' ({prev_hash[:8]} -> {file_hash[:8]}). Invalidating cache...")

            # Auto-invalidate stale latents and previews ONLY when source clip hash changed or wav missing
            if file_hash != prev_hash and latents_pt.exists():
                try:
                    latents_pt.unlink()
                    print(f"🗑️ [voice_cloner] Deleted stale latents: {latents_pt.name}")
                except Exception as e:
                    logger.warning(f"Could not delete {latents_pt}: {e}")

            if preview_mp3.exists():
                preview_mp3.unlink(missing_ok=True)

            # Regenerate conditioned audio
            cond_path, cond_mode, cond_meta = condition_reference_audio(
                input_path=file_path,
                output_path=cond_wav,
                voice_id=latent_slug
            )

            # Generate fresh preview sample
            create_preview_audio(cond_path, latent_slug)

            latent_ready_path, latent_status = ensure_xtts_speaker_latent(latent_slug, cond_path, force=(file_hash != prev_hash))
            is_arjun = (voice_id == ARJUN_CANONICAL_ID)
            fallback_voice = None

            is_female_ref = any(w in voice_id for w in ["female", "swara", "neerja", "priya", "gul", "uzma", "meera", "kavya", "shreya"])
            if is_arjun:
                v_name = "Arjun (अर्जुन) — Clipchamp Clone"
                v_short = "Arjun"
                v_disp = "Arjun (अर्जुन) — Clipchamp Voice Clone"
                v_langs = ["hindi", "hinglish"]
                v_timbre = "Warm Clipchamp Narrator • XTTS-v2"
                v_tags = ["arjun", "clipchamp", "cloned", "reference", "hindi", "hinglish", "xtts", "poetic_pick"]
            else:
                v_name = f"{clean_name} (Cloned Voice)"
                v_short = clean_name
                v_disp = f"🎙️ {clean_name} (Reference Clone)"
                v_langs = ["hindi", "urdu"]
                v_timbre = (
                    f"Warm Intimate Soprano • {cond_mode}"
                    if is_female_ref
                    else f"Close-Mic Intimate Baritone • {cond_mode}"
                )
                v_tags = ["cloned", "reference", "hindi", "urdu", "custom"]

            is_kavya_clone = "kavya" in voice_id
            try:
                from backend.rvc_converter import is_kavya_rvc_available
                kavya_rvc_ready = is_kavya_clone and is_kavya_rvc_available()
            except Exception:
                kavya_rvc_ready = False

            entry = {
                "id": voice_id,
                "voice_id": voice_id,
                "slug": latent_slug,
                "name": v_name,
                "short_name": v_short,
                "display_name": v_disp,
                "source_file": file_path.name,
                "source_path": str(file_path.resolve()),
                "file_hash": file_hash,
                "file_size": file_size,
                "conditioned_path": str(cond_path.resolve()),
                "latent_path": str(latent_ready_path.resolve()) if latent_ready_path else str(latents_pt),
                "xtts_available": xtts_available,
                "xtts_latent_ready": bool(latent_ready_path and latent_ready_path.exists()),
                "xtts_status": latent_status,
                "conditioning_mode": cond_mode,
                "silent_gap_ratio": cond_meta.get("silent_gap_ratio", 0.0),
                "duration_sec": cond_meta.get("duration_sec", 0.0),
                "last_conditioned": cond_meta.get("timestamp", datetime.now(timezone.utc).isoformat()),
                "gender": "Female" if is_female_ref else "Male",
                "language": "Hindi",
                "languages": v_langs,
                "engine": "XTTS-v2-Clone" if (xtts_available and latent_ready_path) else "cloned",
                "is_cloned": True,
                "use_xtts": bool(xtts_available and latent_ready_path and not kavya_rvc_ready),
                "fallback_voice_id": fallback_voice,
                "fallback_neural_voice": fallback_voice,
                "xtts_decode_config": dict(KAVYA_CLONE_XTTS_DECODE_CONFIG if is_kavya_clone else CLONE_XTTS_DECODE_DEFAULTS),
                "timbre": (
                    "Warm Intimate Soprano • Kavya RVC v2"
                    if kavya_rvc_ready
                    else (
                        "Kavya Lyric Soprano • Cloud Calibrated"
                        if (is_kavya_clone and not (xtts_available and latent_ready_path))
                        else (v_timbre if (xtts_available and latent_ready_path) else f"{v_short} • XTTS / RVC Worker")
                    )
                ),
                "timbre_label": f"{clean_name} Clone",
                "native_script_label": "Cloned Reference",
                "timbre_profile": "baritone_poetic" if is_arjun else "cloned_reference",
                "is_poetic_pick": True,
                "poetic_score": 97,
                "worker_online": bool(kavya_rvc_ready or is_kavya_clone or (xtts_available and latent_ready_path)),
                "badge": (
                    "KAVYA RVC-V2 • CLONED"
                    if kavya_rvc_ready
                    else (
                        "KAVYA CLONE • CLOUD READY"
                        if (is_kavya_clone and not (xtts_available and latent_ready_path))
                        else ("XTTS-V2 • CLONED" if (xtts_available and latent_ready_path) else "CLONE WORKER • OFFLINE")
                    )
                ),
                "tags": v_tags
            }
        else:
            entry = prev_entry.copy()
            is_arjun = (voice_id == ARJUN_CANONICAL_ID)
            is_kavya_clone = "kavya" in voice_id
            try:
                from backend.rvc_converter import is_kavya_rvc_available
                kavya_rvc_ready = is_kavya_clone and is_kavya_rvc_available()
            except Exception:
                kavya_rvc_ready = False
            fallback_voice = entry.get("fallback_voice_id")
            latent_ready_path, latent_status = ensure_xtts_speaker_latent(latent_slug, cond_wav, force=False)
            entry.update({
                "id": voice_id,
                "voice_id": voice_id,
                "slug": latent_slug,
                "source_path": str(file_path.resolve()),
                "conditioned_path": str(cond_wav.resolve()),
                "latent_path": str(latent_ready_path.resolve()) if latent_ready_path else str(latents_pt),
                "xtts_available": xtts_available,
                "xtts_latent_ready": bool(latent_ready_path and latent_ready_path.exists()),
                "xtts_status": latent_status,
                "fallback_voice_id": fallback_voice,
                "fallback_neural_voice": fallback_voice,
                "xtts_decode_config": dict(KAVYA_CLONE_XTTS_DECODE_CONFIG if is_kavya_clone else CLONE_XTTS_DECODE_DEFAULTS),
                "is_cloned": True,
            })
            if is_kavya_clone:
                entry["worker_online"] = True
                entry["badge"] = "KAVYA RVC-V2 • CLONED" if kavya_rvc_ready else "KAVYA CLONE • CLOUD READY"
                entry["timbre"] = (
                    "Warm Intimate Soprano • Kavya RVC v2"
                    if kavya_rvc_ready
                    else "Kavya Lyric Soprano • Cloud Calibrated"
                )
            if is_arjun:
                entry.setdefault("languages", ["hindi", "hinglish"])

            if not preview_mp3.exists():
                create_preview_audio(cond_wav, latent_slug)

        updated_manifest[voice_id] = entry
        active_voices[voice_id] = entry

    # 2. Prune any stale/duplicate keys from manifest
    for v_id in list(updated_manifest.keys()):
        if v_id not in active_voices:
            del updated_manifest[v_id]

    save_manifest(updated_manifest)
    return active_voices


def get_conditioned_voice_path(voice_id: str) -> Optional[Path]:
    """Retrieves the conditioned reference .wav file path for a given cloned voice."""
    norm_id = str(voice_id or "").strip()
    cond_path = CONDITIONED_DIR / f"{norm_id}.wav"
    if cond_path.exists() and cond_path.stat().st_size > 1000:
        return cond_path
    return None


def get_voice_preview_path(voice_id: str) -> Optional[Path]:
    """
    Retrieves the audition sample path for POST /api/voices/preview.
    Prefers web-optimized data/previews/<slug>.mp3, falls back to .wav.
    """
    norm_id = str(voice_id or "").strip()
    mp3_preview = PREVIEWS_DIR / f"{norm_id}.mp3"
    if mp3_preview.exists() and mp3_preview.stat().st_size > 500:
        return mp3_preview
    cond_wav = CONDITIONED_DIR / f"{norm_id}.wav"
    if cond_wav.exists() and cond_wav.stat().st_size > 1000:
        return cond_wav
    return None
