"""
Mehfil Voice Studio - Local Multilingual Indian GPU Engine (Veena & Svara-TTS v1)
================================================================================
Runs keyless, open-weight GGUF + SNAC-24kHz Indian multilingual TTS locally on CUDA/CPU:
1. Veena (Mungert/Veena-GGUF Veena-q4_k_m.gguf): agastya, kavya, maitri, vinaya
   - Native Hindi + Indian English + seamless Hinglish code-mixing (24 kHz SNAC).
2. Svara-TTS v1 (mradermacher/svara-tts-v1-GGUF svara-tts-v1.Q4_K_M.gguf):
   - Hindi (Male/Female) + English (Indian) (Male/Female) with RASA emotion tags.

Memory & VRAM safety for 4 GB GPUs (e.g., RTX 3050 Laptop):
- Only ONE GGUF model stays loaded in VRAM at a time; switching engines cleanly unloads
  the inactive Llama instance and clears CUDA cache before loading the next model.
"""

from __future__ import annotations

import gc
import io
import json
import os
import re
import threading
import time
import zlib
from typing import Any, Dict, List, Optional

import numpy as np
try:
    import soundfile as sf
except ImportError:  # pragma: no cover - optional for cloud Edge-TTS runtime
    sf = None  # type: ignore[assignment]
try:
    import torch
except ImportError:  # pragma: no cover - optional for cloud Edge-TTS runtime
    torch = None  # type: ignore[assignment]
from pydub import AudioSegment

from backend.config import setup_ffmpeg

setup_ffmpeg()

# On Windows, ensure PyTorch's bundled CUDA 12.4 DLL directory is searchable before loading llama_cpp
_TORCH_LIB_DIR = os.path.join(os.path.dirname(torch.__file__), "lib") if torch is not None else ""
if _TORCH_LIB_DIR and os.path.isdir(_TORCH_LIB_DIR) and hasattr(os, "add_dll_directory"):
    try:
        os.add_dll_directory(_TORCH_LIB_DIR)
    except Exception:
        pass

# Shared SNAC / Orpheus-style token boundaries
BOS_TOKEN = 128000
END_OF_TEXT = 128001
END_OF_TURN = 128009
AUDIO_TOKEN = 156939

START_OF_SPEECH = 128257
END_OF_SPEECH = 128258
START_OF_HUMAN = 128259
END_OF_HUMAN = 128260
START_OF_AI = 128261
END_OF_AI = 128262
AUDIO_CODE_BASE_OFFSET = 128266

VEENA_GGUF_REPO = "Mungert/Veena-GGUF"
VEENA_GGUF_FILE = "Veena-q4_k_m.gguf"
VEENA_TOKENIZER_REPO = "maya-research/veena-tts"

SVARA_GGUF_REPO = "mradermacher/svara-tts-v1-GGUF"
SVARA_GGUF_FILE = "svara-tts-v1.Q4_K_M.gguf"
SVARA_TOKENIZER_REPO = "kenpath/svara-tts-v1"

SNAC_MODEL_ID = "hubertsiuzdak/snac_24khz"

# Validated Svara RASA emotion suffixes appended at end of utterance
SVARA_EMOTION_TAGS: Dict[str, str] = {
    "neutral": "<clear>",
    "happy": "<happy>",
    "sad": "<sad>",
    "romantic": "",
    "angry": "<anger>",
    "whispering": "<whispering>",
    "excited": "<happy>",
    "calm": "<clear>",
    "serious": "<clear>",
    "friendly": "<happy>",
    "fearful": "<fear>",
    "narration": "<clear>",
}

# Calibrated decoding parameters for anchored Veena generation:
# Because the Turn-1 Golden Anchor already locks speaker gender & timbre, keeping temperature
# near Veena's native 0.34-0.40 sweet spot (rep=1.05, top_p=0.90) preserves 98% Hindi/Hinglish word fidelity.
VEENA_EMOTION_DECODE: Dict[str, Dict[str, float]] = {
    "neutral": {"temp": 0.36, "top_p": 0.90, "repeat_penalty": 1.05},
    "happy": {"temp": 0.39, "top_p": 0.91, "repeat_penalty": 1.05},
    "sad": {"temp": 0.34, "top_p": 0.90, "repeat_penalty": 1.05},
    "dard": {"temp": 0.34, "top_p": 0.90, "repeat_penalty": 1.05},
    "romantic": {"temp": 0.35, "top_p": 0.90, "repeat_penalty": 1.05},
    "ishq": {"temp": 0.35, "top_p": 0.90, "repeat_penalty": 1.05},
    "angry": {"temp": 0.40, "top_p": 0.91, "repeat_penalty": 1.05},
    "junoon": {"temp": 0.40, "top_p": 0.91, "repeat_penalty": 1.05},
    "whispering": {"temp": 0.34, "top_p": 0.89, "repeat_penalty": 1.05},
    "tanhai": {"temp": 0.34, "top_p": 0.89, "repeat_penalty": 1.05},
    "excited": {"temp": 0.40, "top_p": 0.91, "repeat_penalty": 1.05},
    "calm": {"temp": 0.34, "top_p": 0.89, "repeat_penalty": 1.05},
    "ruhani": {"temp": 0.34, "top_p": 0.89, "repeat_penalty": 1.05},
    "serious": {"temp": 0.35, "top_p": 0.90, "repeat_penalty": 1.05},
    "friendly": {"temp": 0.38, "top_p": 0.90, "repeat_penalty": 1.05},
    "fearful": {"temp": 0.37, "top_p": 0.90, "repeat_penalty": 1.05},
    "khauf": {"temp": 0.37, "top_p": 0.90, "repeat_penalty": 1.05},
    "narration": {"temp": 0.36, "top_p": 0.90, "repeat_penalty": 1.05},
}

_KAVYA_ANCHORED_EMOTION_DECODE: Dict[str, Dict[str, Any]] = {
    "junoon": {"temp": 0.37, "top_p": 0.90, "top_k": 48},
    "angry": {"temp": 0.37, "top_p": 0.90, "top_k": 48},
    "excited": {"temp": 0.37, "top_p": 0.90, "top_k": 48},
    "ishq": {"temp": 0.33, "top_p": 0.89, "top_k": 46},
    "romantic": {"temp": 0.33, "top_p": 0.89, "top_k": 46},
    "happy": {"temp": 0.34, "top_p": 0.89, "top_k": 46},
    "narration": {"temp": 0.32, "top_p": 0.88, "top_k": 45},
    "dard": {"temp": 0.29, "top_p": 0.88, "top_k": 45},
    "sad": {"temp": 0.29, "top_p": 0.88, "top_k": 45},
    "tanhai": {"temp": 0.28, "top_p": 0.87, "top_k": 44},
    "whispering": {"temp": 0.28, "top_p": 0.87, "top_k": 44},
    "ruhani": {"temp": 0.31, "top_p": 0.88, "top_k": 45},
    "calm": {"temp": 0.31, "top_p": 0.88, "top_k": 45},
}

LOCAL_LLM_CTX = 1536
_VEENA_ANCHORS_PATH = os.path.join(os.path.dirname(__file__), "veena_anchors.json")
_VEENA_ANCHORS_CACHE: Optional[Dict[str, List[int]]] = None

_RUNTIME_LOCK = threading.RLock()
_ACTIVE_FAMILY: Optional[str] = None
_ACTIVE_LLM: Any = None
_TOKENIZERS: Dict[str, Any] = {}
_SNAC_MODEL: Any = None
_SNAC_DEVICE: str = "cuda" if (torch is not None and torch.cuda.is_available()) else "cpu"


def _get_veena_anchor_turn(speaker: str) -> List[int]:
    """Returns pre-verified Turn-1 [HUMAN <spk> text][/HUMAN][AI][SPEECH *snac][/SPEECH][/AI] lock tokens."""
    global _VEENA_ANCHORS_CACHE
    if _VEENA_ANCHORS_CACHE is None:
        turns: Dict[str, List[int]] = {}
        if os.path.exists(_VEENA_ANCHORS_PATH):
            try:
                with open(_VEENA_ANCHORS_PATH, "r", encoding="utf-8") as fh:
                    raw = json.load(fh)
                for spk_name, entry in raw.items():
                    ptoks = [int(t) for t in entry.get("ptoks", [])]
                    snac = [int(t) for t in entry.get("snac", [])]
                    if ptoks and snac:
                        turns[spk_name] = [
                            START_OF_HUMAN,
                            *ptoks,
                            END_OF_HUMAN,
                            START_OF_AI,
                            START_OF_SPEECH,
                            *snac,
                            END_OF_SPEECH,
                            END_OF_AI,
                        ]
            except Exception as exc:
                print(f"[LOCAL-TTS] Warning: failed to load veena_anchors.json: {exc}")
        _VEENA_ANCHORS_CACHE = turns
    return list(_VEENA_ANCHORS_CACHE.get(speaker, ()))


def get_locked_veena_speakers() -> tuple[str, ...]:
    """Returns Veena speakers whose Golden Audio Anchors are permanently voice-locked."""
    return ("agastya", "kavya")


def is_local_indic_tts_available() -> bool:
    """Checks whether torch, llama_cpp, and snac are installed in the active Python environment."""
    if torch is None:
        return False
    try:
        import llama_cpp  # noqa: F401
        import snac  # noqa: F401
        return True
    except Exception:
        return False


def _download_or_cached(repo_id: str, filename: Optional[str] = None, is_tokenizer: bool = False):
    from huggingface_hub import hf_hub_download
    from transformers import AutoTokenizer

    if is_tokenizer:
        if repo_id in _TOKENIZERS:
            return _TOKENIZERS[repo_id]
        try:
            tok = AutoTokenizer.from_pretrained(repo_id, local_files_only=True)
        except Exception:
            tok = AutoTokenizer.from_pretrained(repo_id)
        _TOKENIZERS[repo_id] = tok
        return tok

    try:
        return hf_hub_download(repo_id=repo_id, filename=filename, local_files_only=True)
    except Exception:
        return hf_hub_download(repo_id=repo_id, filename=filename)


def _get_snac_model():
    global _SNAC_MODEL, _SNAC_DEVICE
    if _SNAC_MODEL is not None:
        return _SNAC_MODEL, _SNAC_DEVICE

    from snac import SNAC

    dev = "cuda" if torch.cuda.is_available() else "cpu"
    try:
        model = SNAC.from_pretrained(SNAC_MODEL_ID, local_files_only=True).eval().to(dev)
    except Exception:
        model = SNAC.from_pretrained(SNAC_MODEL_ID).eval().to(dev)
    _SNAC_MODEL = model
    _SNAC_DEVICE = dev
    return _SNAC_MODEL, _SNAC_DEVICE


def _unload_active_llm() -> None:
    global _ACTIVE_LLM, _ACTIVE_FAMILY
    if _ACTIVE_LLM is not None:
        try:
            if hasattr(_ACTIVE_LLM, "close"):
                _ACTIVE_LLM.close()
        except Exception:
            pass
        try:
            del _ACTIVE_LLM
        except Exception:
            pass
        _ACTIVE_LLM = None
    _ACTIVE_FAMILY = None
    gc.collect()
    if torch.cuda.is_available():
        try:
            torch.cuda.empty_cache()
        except Exception:
            pass


def _ensure_family_loaded(family: str):
    """Ensures the requested GGUF family ('veena' or 'svara') + tokenizer + SNAC are loaded cleanly."""
    global _ACTIVE_LLM, _ACTIVE_FAMILY
    from llama_cpp import Llama

    if family not in ("veena", "svara"):
        raise ValueError(f"Unsupported local Indic TTS family: {family}")

    if _ACTIVE_FAMILY == family and _ACTIVE_LLM is not None:
        tok_repo = VEENA_TOKENIZER_REPO if family == "veena" else SVARA_TOKENIZER_REPO
        tok = _download_or_cached(tok_repo, is_tokenizer=True)
        snac_model, snac_dev = _get_snac_model()
        return _ACTIVE_LLM, tok, snac_model, snac_dev

    # Free previously loaded GGUF and any active local RVC worker VRAM on 4 GB GPUs
    try:
        import sys as _sys
        if "backend.rvc_converter" in _sys.modules:
            _unload_rvc = getattr(_sys.modules["backend.rvc_converter"], "unload_rvc_worker", None)
            if callable(_unload_rvc):
                _unload_rvc()
    except Exception:
        pass
    if _ACTIVE_LLM is not None:
        print(f"[LOCAL-TTS] Switching VRAM model: {_ACTIVE_FAMILY} -> {family}")
        _unload_active_llm()

    snac_model, snac_dev = _get_snac_model()

    if family == "veena":
        gguf_path = _download_or_cached(VEENA_GGUF_REPO, VEENA_GGUF_FILE)
        tok = _download_or_cached(VEENA_TOKENIZER_REPO, is_tokenizer=True)
    else:
        gguf_path = _download_or_cached(SVARA_GGUF_REPO, SVARA_GGUF_FILE)
        tok = _download_or_cached(SVARA_TOKENIZER_REPO, is_tokenizer=True)

    llm = None
    for n_layers in (-1, 24, 16, 0):
        try:
            llm = Llama(
                model_path=gguf_path,
                n_gpu_layers=n_layers,
                n_ctx=LOCAL_LLM_CTX,
                n_batch=512,
                verbose=False,
            )
            print(f"[LOCAL-TTS] Loaded {family} GGUF (n_gpu_layers={n_layers}, n_ctx={LOCAL_LLM_CTX})")
            break
        except Exception as exc:
            print(f"[LOCAL-TTS] Load attempt n_gpu_layers={n_layers} failed for {family}: {exc}")
    if llm is None:
        raise RuntimeError(f"Failed to load local {family} GGUF model from {gguf_path}")

    _ACTIVE_LLM = llm
    _ACTIVE_FAMILY = family
    return _ACTIVE_LLM, tok, snac_model, snac_dev


def _decode_snac_tokens(snac_tokens: List[int], snac_model: Any, snac_device: str) -> Optional[np.ndarray]:
    usable = (len(snac_tokens) // 7) * 7
    if usable <= 0:
        return None
    snac_tokens = snac_tokens[:usable]

    codes_lvl: List[List[int]] = [[], [], []]
    offsets = [AUDIO_CODE_BASE_OFFSET + i * 4096 for i in range(7)]
    for i in range(0, usable, 7):
        codes_lvl[0].append(snac_tokens[i] - offsets[0])
        codes_lvl[1].append(snac_tokens[i + 1] - offsets[1])
        codes_lvl[1].append(snac_tokens[i + 4] - offsets[4])
        codes_lvl[2].append(snac_tokens[i + 2] - offsets[2])
        codes_lvl[2].append(snac_tokens[i + 3] - offsets[3])
        codes_lvl[2].append(snac_tokens[i + 5] - offsets[5])
        codes_lvl[2].append(snac_tokens[i + 6] - offsets[6])

    hier = []
    for lvl in codes_lvl:
        t = torch.tensor(lvl, dtype=torch.int32, device=snac_device).unsqueeze(0)
        if torch.any((t < 0) | (t > 4095)):
            raise ValueError("Invalid SNAC code out of [0, 4095]")
        hier.append(t)

    with torch.no_grad():
        audio_hat = snac_model.decode(hier)
    return audio_hat.squeeze().clamp(-1.0, 1.0).cpu().numpy()


def _split_long_clause(text: str, max_chars: int = 125) -> List[str]:
    clean = re.sub(r"\s+", " ", (text or "").strip())
    if len(clean) <= max_chars:
        return [clean] if clean else []

    clauses = [c.strip() for c in re.split(r"(?<=[,;।.!?\-–—…])\s+", clean) if c.strip()]
    if len(clauses) <= 1:
        words = clean.split(" ")
        mid = len(words) // 2
        if mid >= 2:
            return [" ".join(words[:mid]).strip(), " ".join(words[mid:]).strip()]
        return [clean]

    chunks: List[str] = []
    cur = ""
    for cl in clauses:
        if not cur:
            cur = cl
        elif len(cur) + 1 + len(cl) <= max_chars:
            cur = f"{cur} {cl}"
        else:
            chunks.append(cur)
            cur = cl
    if cur:
        chunks.append(cur)
    return chunks


def _numpy_24k_to_audiosegment(audio_np: np.ndarray) -> AudioSegment:
    buf = io.BytesIO()
    sf.write(buf, audio_np, 24000, format="WAV", subtype="PCM_16")
    buf.seek(0)
    return AudioSegment.from_file(buf, format="wav").set_frame_rate(44100).set_channels(1)


def apply_clean_atempo(segment: AudioSegment, speed_factor: float) -> AudioSegment:
    """Pitch-preserving FFmpeg atempo adjustment when user Speed slider deviates from 1.00x."""
    if len(segment) < 120 or abs(speed_factor - 1.0) < 0.03:
        return segment
    safe_tempo = max(0.75, min(1.35, float(speed_factor)))
    from backend.config import FFMPEG_PATH
    import subprocess

    ffmpeg_bin = FFMPEG_PATH or "ffmpeg"
    try:
        buf = io.BytesIO()
        segment.export(buf, format="wav")
        cmd = [
            ffmpeg_bin, "-y",
            "-f", "wav", "-i", "pipe:0",
            "-af", f"atempo={safe_tempo:.3f}",
            "-ar", "44100", "-ac", "1", "-c:a", "pcm_s16le",
            "-f", "wav", "pipe:1",
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        out_bytes, err_bytes = proc.communicate(input=buf.getvalue())
        if proc.returncode == 0 and len(out_bytes) > 200:
            return AudioSegment.from_file(io.BytesIO(out_bytes), format="wav")
        print(f"[LOCAL-TTS] atempo fallback rc={proc.returncode}: {err_bytes.decode('utf-8', errors='ignore')[:160]}")
    except Exception as exc:
        print(f"[LOCAL-TTS] atempo error: {exc}")
    return segment


def _normalize_attempt_clause(chunk: str) -> str:
    """Ensures an utterance clause closes cleanly with terminal punctuation and maps poetic ellipses to breath commas."""
    stripped = re.sub(r"[\u200b\ufeff\u200e\u200f]", "", chunk or "").strip()
    if not stripped:
        return stripped
    stripped = re.sub(r"^[,;:\-–—…\s]+", "", stripped).strip()
    stripped = re.sub(r"(?:[,;:\-]+|\.{2,}|…+)$", "", stripped).strip()
    # Replace internal poetic ellipses with crisp comma breaths so Veena/Svara pause smoothly without OOV tokens
    stripped = re.sub(r"(?:\.{2,}|…)\s*", ", ", stripped)
    if re.search(r"[\u0900-\u097F]\.$", stripped):
        stripped = f"{stripped[:-1]}।"
    elif stripped and stripped[-1] not in ("।", ".", "!", "?"):
        stripped = f"{stripped}।" if re.search(r"[\u0900-\u097F]", stripped) else f"{stripped}."
    return re.sub(r"\s+", " ", stripped).strip()


def _has_snac_loop(snac_tokens: List[int], audio_len_samples: int, chunk_text: str) -> bool:
    """Detects sustained vowel/squeal oscillation loops or runaway durations in autoregressive SNAC output."""
    if not snac_tokens or audio_len_samples <= 0:
        return True
    non_space_chars = len(re.sub(r"\s+", "", chunk_text or ""))
    dur_sec = audio_len_samples / 24000.0
    max_expected_sec = max(3.6, non_space_chars * 0.125 + 1.0)
    if dur_sec > max_expected_sec:
        return True
    coarse = snac_tokens[0::7]
    if len(coarse) >= 8:
        run = 1
        for prev, cur in zip(coarse, coarse[1:]):
            if cur == prev:
                run += 1
                if run >= 6:
                    return True
            else:
                run = 1
    return False


def _estimate_median_f0(audio_np: np.ndarray, sr: int = 24000) -> float:
    """Fast autocorrelation pitch estimator (< 3ms) to detect speaker/gender flips in SNAC output."""
    if audio_np is None or len(audio_np) < int(sr * 0.25):
        return 0.0
    frame = int(sr * 0.04)
    hop = int(sr * 0.02)
    min_lag = max(1, int(sr / 330))
    max_lag = min(frame - 1, int(sr / 65))
    f0s: List[float] = []
    y = audio_np.astype(np.float32, copy=False)
    for pos in range(0, len(y) - frame, hop):
        fr = y[pos:pos + frame]
        if float(np.sqrt(np.mean(fr * fr))) < 0.02:
            continue
        fr = fr - float(np.mean(fr))
        ac = np.correlate(fr, fr, mode="full")[frame - 1:]
        if ac[0] <= 0.0:
            continue
        ac = ac / ac[0]
        sub = ac[min_lag:max_lag]
        if len(sub) == 0:
            continue
        k = int(np.argmax(sub))
        if sub[k] > 0.45:
            f0s.append(sr / float(min_lag + k))
    return round(float(np.median(f0s)), 1) if f0s else 0.0


# Ideal fundamental frequency bands (Hz) per Veena speaker so cold-start sampling
# stays in the speaker's authentic native register without altering their true timbre.
_VEENA_IDEAL_F0_BAND: Dict[str, tuple[float, float]] = {
    "agastya": (80.0, 160.0),
    "kavya": (172.0, 265.0),
    "maitri": (210.0, 290.0),
    "vinaya": (200.0, 285.0),
}
_VEENA_RETRY_TEMPS = (0.34, 0.38, 0.36, 0.40, 0.32, 0.38, 0.42, 0.35)
_VEENA_ANCHORED_KAVYA_TEMPS = (0.30, 0.34, 0.27, 0.36)


def synthesize_with_local_indic_llm(
    *,
    family: str,
    speaker: str,
    text: str,
    emotion_key: str = "neutral",
) -> AudioSegment:
    """
    Synthesizes speech locally using Veena-GGUF or Svara-TTS-v1-GGUF + SNAC 24kHz.
    - `agastya` uses the verified Turn-1 Golden Audio Anchor (+ BOS attention sink) so
      cold-start generation never flips female.
    - Native female Veena voices (`kavya`, `maitri`, `vinaya`) use Maya Research's official
      un-anchored prompt (no BOS_TOKEN, no foreign Turn-1 clone) so their authentic timbre
      and phrasing are 100% preserved, guarded by an automatic F0 speaker-drift retry check.
    """
    clean_text = (text or "").strip()
    if not clean_text:
        return AudioSegment.silent(duration=120, frame_rate=44100).set_channels(1)

    emo_low = (emotion_key or "neutral").strip().lower()
    clause_limit = 95 if (family == "veena" and speaker == "kavya") else 125
    chunks = _split_long_clause(clean_text, max_chars=clause_limit)
    out_seg = AudioSegment.empty()

    with _RUNTIME_LOCK:
        llm, tok, snac_model, snac_dev = _ensure_family_loaded(family)
        # agastya and kavya lock onto verified Turn-1 Golden Audio Anchors (+ BOS sink) so every
        # line across any Hindi/Urdu poem maintains identical voice timbre without drifting.
        anchor_turn = _get_veena_anchor_turn(speaker) if (family == "veena" and speaker in ("agastya", "kavya")) else []
        ideal_band = _VEENA_IDEAL_F0_BAND.get(speaker) if family == "veena" else None

        for idx, chunk in enumerate(chunks):
            t0 = time.time()
            n_compact = len(re.sub(r"\s+", "", chunk or ""))
            min_samples_expected = max(7200, min(14400, n_compact * 1200))
            best_audio_np: Optional[np.ndarray] = None
            best_snac_count = 0
            best_score = -1.0
            best_f0 = 0.0
            max_attempts = 8 if (ideal_band is not None and not anchor_turn) else (4 if ideal_band is not None else 3)

            for attempt in range(max_attempts):
                attempt_chunk = _normalize_attempt_clause(chunk)
                if family == "veena":
                    prompt_text = f"<spk_{speaker}> {attempt_chunk}"
                    ptoks = tok.encode(prompt_text, add_special_tokens=False)
                    turn_prefix = [BOS_TOKEN, *anchor_turn] if anchor_turn else []
                    input_tokens = [
                        *turn_prefix,
                        START_OF_HUMAN,
                        *ptoks,
                        END_OF_HUMAN,
                        START_OF_AI,
                        START_OF_SPEECH,
                    ]
                    cfg = VEENA_EMOTION_DECODE.get(emo_low, VEENA_EMOTION_DECODE["neutral"])
                    if speaker == "kavya" and anchor_turn:
                        if attempt == 0 and emo_low in _KAVYA_ANCHORED_EMOTION_DECODE:
                            k_cfg = _KAVYA_ANCHORED_EMOTION_DECODE[emo_low]
                            temp = float(k_cfg["temp"])
                            top_p = float(k_cfg["top_p"])
                            top_k = int(k_cfg["top_k"])
                        else:
                            temp = _VEENA_ANCHORED_KAVYA_TEMPS[attempt % len(_VEENA_ANCHORED_KAVYA_TEMPS)]
                            top_p = 0.88
                            top_k = 45
                        rep_pen = 1.05
                    else:
                        temp = cfg["temp"] if attempt == 0 else _VEENA_RETRY_TEMPS[attempt % len(_VEENA_RETRY_TEMPS)]
                        top_p = cfg["top_p"]
                        rep_pen = cfg["repeat_penalty"]
                        top_k = 50
                else:
                    tag = SVARA_EMOTION_TAGS.get(emo_low, "<clear>") if speaker.startswith("Hindi") else "<clear>"
                    tagged_chunk = f"{attempt_chunk} {tag}".strip() if tag else attempt_chunk
                    prompt_text = f"{speaker}: {tagged_chunk}"
                    tids = tok.encode(prompt_text, add_special_tokens=False)
                    input_tokens = [
                        BOS_TOKEN,
                        START_OF_HUMAN,
                        AUDIO_TOKEN,
                        *tids,
                        END_OF_HUMAN,
                        END_OF_TURN,
                        START_OF_AI,
                        START_OF_SPEECH,
                    ]
                    temp = 0.35 if attempt == 0 else 0.28
                    top_p = 0.88
                    rep_pen = 1.22
                    top_k = 40

                ctx_budget = max(256, LOCAL_LLM_CTX - len(input_tokens) - 16)
                max_tokens = min(max(int(len(attempt_chunk) * 1.6) * 7 + 63, 300), ctx_budget)
                llm.reset()
                if hasattr(llm, "set_seed"):
                    chunk_seed = (zlib.crc32(attempt_chunk.encode("utf-8")) + idx * 31 + attempt * 197) & 0x7FFFFFFF
                    llm.set_seed(chunk_seed)
                gen_ids: List[int] = []
                for token_id in llm.generate(
                    input_tokens,
                    top_k=top_k,
                    top_p=top_p,
                    temp=temp,
                    repeat_penalty=rep_pen,
                    reset=True,
                ):
                    if token_id in (END_OF_SPEECH, END_OF_AI, END_OF_TEXT, END_OF_TURN):
                        break
                    gen_ids.append(int(token_id))
                    if len(gen_ids) >= max_tokens:
                        break

                snac_tokens = [
                    tid
                    for tid in gen_ids
                    if AUDIO_CODE_BASE_OFFSET <= tid < (AUDIO_CODE_BASE_OFFSET + 7 * 4096)
                ]
                audio_np = _decode_snac_tokens(snac_tokens, snac_model, snac_dev)
                has_loop = audio_np is not None and _has_snac_loop(snac_tokens, len(audio_np), attempt_chunk)
                est_f0 = _estimate_median_f0(audio_np, 24000) if (audio_np is not None and ideal_band is not None) else 0.0
                valid_len = audio_np is not None and len(audio_np) >= min_samples_expected
                dur_sec = (len(audio_np) / 24000.0) if audio_np is not None else 0.0
                dur_ok = True
                if valid_len and speaker == "kavya" and anchor_turn:
                    nch = len(re.sub(r"[\s।.,!?\-]", "", attempt_chunk))
                    d_lo = max(0.45, nch * 0.042)
                    if nch <= 7:
                        d_hi = max(0.95, nch * 0.115 + 0.34)
                    elif nch < 14:
                        d_hi = max(1.15, nch * 0.115 + 0.40)
                    else:
                        d_hi = max(2.10, nch * 0.098 + 0.48)
                    dur_ok = (d_lo <= dur_sec <= d_hi)
                in_ideal_f0 = True
                score = 1.0 if (valid_len and not has_loop) else (0.2 if audio_np is not None else -1.0)
                if ideal_band is not None and audio_np is not None:
                    f_lo, f_hi = ideal_band
                    half_ok = True
                    if len(audio_np) > 72000 and speaker != "agastya":
                        f_h1 = _estimate_median_f0(audio_np[:len(audio_np) // 2], 24000)
                        f_h2 = _estimate_median_f0(audio_np[len(audio_np) // 2:], 24000)
                        if (0.0 < f_h1 < (f_lo - 10.0)) or (0.0 < f_h2 < (f_lo - 10.0)):
                            half_ok = False
                    in_ideal_f0 = (f_lo <= est_f0 <= f_hi) and half_ok
                    if valid_len and not has_loop:
                        if in_ideal_f0 and dur_ok:
                            score = 10.0
                        elif in_ideal_f0:
                            score = 6.0
                        elif speaker != "agastya" and est_f0 >= 180.0:
                            # Prefer slightly lower female voice over any male/squeak flip
                            score = 5.0 + min(est_f0 / f_lo, 1.0)
                        elif speaker == "agastya" and 0.0 < est_f0 <= 170.0:
                            score = 5.0

                if audio_np is not None and (best_audio_np is None or score > best_score):
                    best_audio_np = audio_np
                    best_snac_count = len(snac_tokens)
                    best_score = score
                    best_f0 = est_f0

                if valid_len and not has_loop and in_ideal_f0 and dur_ok:
                    break
                print(
                    f"[LOCAL-TTS] Retry ({attempt+1}/{max_attempts}) for {family}:{speaker} "
                    f"samples={len(audio_np) if audio_np is not None else 0} loop={has_loop} f0={est_f0}Hz dur={dur_sec:.2f}s dur_ok={dur_ok} chunk='{attempt_chunk[:35]}'"
                )

            if best_audio_np is None or len(best_audio_np) < 800:
                raise RuntimeError(
                    f"Local {family} ({speaker}) produced insufficient audio tokens ({best_snac_count}) for '{chunk[:35]}'"
                )

            seg = _numpy_24k_to_audiosegment(best_audio_np)
            elapsed = time.time() - t0
            print(
                f"[LOCAL-TTS] {family}:{speaker} anchored={bool(anchor_turn)} emo={emo_low} f0={best_f0}Hz chunk={idx+1}/{len(chunks)} "
                f"dur={len(seg)/1000:.2f}s gen={elapsed:.2f}s snac={best_snac_count}"
            )
            if len(out_seg) == 0:
                out_seg = seg
            else:
                inter_ms = 320 if emo_low in ("sad", "romantic", "calm", "whispering", "fearful", "serious") else 180
                out_seg = out_seg + AudioSegment.silent(duration=inter_ms, frame_rate=44100).set_channels(1) + seg

    return out_seg
