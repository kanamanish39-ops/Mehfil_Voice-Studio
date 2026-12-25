"""
Ghazal Dry-PCM Pacing Extractor & Persistent Pacing Presets
===========================================================
Lightweight pure-Python PCM RMS pause/cadence extractor (zero ffprobe, zero ML libs)
plus Cloudflare R2 + local JSON persistence for reusable Edge-TTS Pacing Presets.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
from array import array
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import DATA_DIR, IS_READONLY_FS

R2_PACING_PRESETS_KEY = "studio/pacing_presets.json"
DEFAULT_INTRA_SHER_MS = 420
DEFAULT_INTER_SHER_MS = 920
DEFAULT_RATE_PCT = -6

_PRESET_MEM_CACHE: Dict[str, Any] = {"presets": None, "loaded_at": 0.0}
_PRESET_CACHE_TTL_SEC = 10.0


def clamp_intra_sher_ms(value: Any) -> int:
    try:
        v = int(round(float(value)))
    except Exception:
        v = DEFAULT_INTRA_SHER_MS
    return max(280, min(650, v))


def clamp_inter_sher_ms(value: Any) -> int:
    try:
        v = int(round(float(value)))
    except Exception:
        v = DEFAULT_INTER_SHER_MS
    return max(700, min(1300, v))


def clamp_rate_pct(value: Any) -> int:
    if isinstance(value, str):
        m = re.search(r"[+-]?\d+", value)
        num = int(m.group(0)) if m else DEFAULT_RATE_PCT
    else:
        try:
            num = int(round(float(value)))
        except Exception:
            num = DEFAULT_RATE_PCT
    return max(-15, min(5, num))


def format_rate_str(rate_pct: int) -> str:
    v = clamp_rate_pct(rate_pct)
    return f"+{v}%" if v >= 0 else f"{v}%"


def _median(vals: List[float], default: float) -> float:
    if not vals:
        return default
    s = sorted(vals)
    n = len(s)
    mid = n // 2
    if n % 2 == 1:
        return float(s[mid])
    return (float(s[mid - 1]) + float(s[mid])) / 2.0


def extract_ghazal_pacing_from_dry_pcm(
    segment: Any,
    text: str = "",
) -> Dict[str, Any]:
    """
    Inspects pre-music dry AudioSegment PCM frames using pure-Python stdlib `array`
    (zero ffprobe calls, zero external ML libraries) to estimate:
      - `intra_sher_ms`: clamped 280..650 ms
      - `inter_sher_ms`: clamped 700..1300 ms
      - `rate`: "-15%..+5%" string + `rate_pct` int (-15..5)
    Falls back cleanly to sensible ghazal defaults if < 2 pauses are detected.
    """
    fallback = {
        "intra_sher_ms": DEFAULT_INTRA_SHER_MS,
        "inter_sher_ms": DEFAULT_INTER_SHER_MS,
        "rate": format_rate_str(DEFAULT_RATE_PCT),
        "rate_pct": DEFAULT_RATE_PCT,
        "pauses_detected": 0,
        "fallback_used": True,
    }
    if segment is None:
        return fallback

    try:
        mono = segment.set_channels(1).set_sample_width(2)
        sr = max(8000, int(mono.frame_rate or 24000))
        raw = mono.raw_data
        if not raw or len(raw) < sr * 2 * 0.25:
            return fallback
        samples = array("h")
        samples.frombytes(raw[: len(raw) - (len(raw) % 2)])
    except Exception:
        return fallback

    frame_ms = 10
    hop = max(1, (sr * frame_ms) // 1000)
    total_frames = len(samples) // hop
    if total_frames < 15:
        return fallback

    rms_list: List[float] = []
    for i in range(total_frames):
        chunk = samples[i * hop : (i + 1) * hop]
        if not chunk:
            continue
        sq = 0
        for s in chunk:
            sq += s * s
        rms_list.append(math.sqrt(sq / len(chunk)))

    if not rms_list:
        return fallback

    non_zero = sorted(r for r in rms_list if r > 40.0)
    if len(non_zero) < 5:
        return fallback
    p85 = non_zero[min(len(non_zero) - 1, int(len(non_zero) * 0.85))]
    silence_thresh = max(110.0, p85 * 0.14)

    voiced_indices = [idx for idx, r in enumerate(rms_list) if r >= silence_thresh]
    if len(voiced_indices) < 5:
        return fallback
    first_voiced, last_voiced = voiced_indices[0], voiced_indices[-1]

    # Collect internal silent runs >= 140ms between first & last voiced frame
    pause_durations_ms: List[float] = []
    silent_run = 0
    for idx in range(first_voiced, last_voiced + 1):
        if rms_list[idx] < silence_thresh:
            silent_run += 1
        else:
            if silent_run * frame_ms >= 140:
                pause_durations_ms.append(float(silent_run * frame_ms))
            silent_run = 0

    if len(pause_durations_ms) < 2:
        out = dict(fallback)
        out["pauses_detected"] = len(pause_durations_ms)
        return out

    intra_cands = [p for p in pause_durations_ms if p < 620.0]
    inter_cands = [p for p in pause_durations_ms if p >= 620.0]
    if not inter_cands and len(pause_durations_ms) >= 3:
        # Take longest pause(s) if all breaks are subtle
        ordered = sorted(pause_durations_ms)
        cutoff = max(1, len(ordered) // 3)
        inter_cands = ordered[-cutoff:]
        intra_cands = ordered[:-cutoff] or intra_cands

    intra_ms = clamp_intra_sher_ms(_median(intra_cands, DEFAULT_INTRA_SHER_MS))
    inter_ms = clamp_inter_sher_ms(_median(inter_cands, max(float(intra_ms) + 280.0, DEFAULT_INTER_SHER_MS)))
    if inter_ms <= intra_ms + 120:
        inter_ms = clamp_inter_sher_ms(max(inter_ms, intra_ms + 220))

    # Estimate speech rate relative to balanced ghazal recitation (~12.5 non-space chars/sec voiced)
    voiced_sec = max(0.3, (len(voiced_indices) * frame_ms) / 1000.0)
    char_cnt = len(re.sub(r"\s+", "", str(text or "")))
    if char_cnt >= 12 and voiced_sec > 0.5:
        cps = char_cnt / voiced_sec
        # ~12.5 cps maps to -5%; slower Chirp cadence pushes toward -12%..-15%
        est_pct = int(round((cps - 13.0) * 1.6)) - 4
        rate_pct = clamp_rate_pct(est_pct)
    else:
        rate_pct = DEFAULT_RATE_PCT

    return {
        "intra_sher_ms": intra_ms,
        "inter_sher_ms": inter_ms,
        "rate": format_rate_str(rate_pct),
        "rate_pct": rate_pct,
        "pauses_detected": len(pause_durations_ms),
        "fallback_used": False,
    }


def _local_presets_path() -> Path:
    if IS_READONLY_FS:
        return Path(os.getenv("TMPDIR") or "/tmp") / "mehfil_pacing_presets.json"
    return Path(DATA_DIR) / "pacing_presets.json"


def _slugify_preset_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", str(name or "").strip().lower()).strip("_")
    return slug[:48] or f"preset_{int(time.time())}"


def _read_r2_json(key: str) -> Optional[Dict[str, Any]]:
    try:
        from backend.services.r2_storage import download_media_bytes_by_key, is_r2_configured
        if not is_r2_configured():
            return None
        raw = download_media_bytes_by_key(key)
        if not raw:
            return None
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _write_r2_json(key: str, payload: Dict[str, Any]) -> bool:
    try:
        from backend.services.r2_storage import is_r2_configured, upload_media_bytes
        if not is_r2_configured():
            return False
        raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        upload_media_bytes(raw, content_type="application/json", key=key)
        return True
    except Exception:
        return False


def normalize_preset_record(raw: Dict[str, Any]) -> Dict[str, Any]:
    name = str(raw.get("name") or raw.get("label") or raw.get("id") or "Ghazal Pacing").strip()[:64]
    pid = str(raw.get("id") or _slugify_preset_id(name)).strip() or "default"
    intra = clamp_intra_sher_ms(raw.get("intra_sher_ms", DEFAULT_INTRA_SHER_MS))
    inter = clamp_inter_sher_ms(raw.get("inter_sher_ms", DEFAULT_INTER_SHER_MS))
    rate_val = raw.get("rate_pct", raw.get("rate", DEFAULT_RATE_PCT))
    rate_pct = clamp_rate_pct(rate_val)
    return {
        "id": pid,
        "name": name or pid,
        "intra_sher_ms": intra,
        "inter_sher_ms": inter,
        "rate": format_rate_str(rate_pct),
        "rate_pct": rate_pct,
        "source": str(raw.get("source") or "chirp3_hd_extracted"),
        "updated_at": float(raw.get("updated_at") or time.time()),
    }


def _load_saved_presets_map() -> Dict[str, Dict[str, Any]]:
    now = time.time()
    if (
        isinstance(_PRESET_MEM_CACHE.get("presets"), dict)
        and (now - float(_PRESET_MEM_CACHE.get("loaded_at") or 0.0)) < _PRESET_CACHE_TTL_SEC
    ):
        return dict(_PRESET_MEM_CACHE["presets"])

    merged: Dict[str, Dict[str, Any]] = {}

    def _absorb(items: Any) -> None:
        if isinstance(items, dict):
            vals = list(items.values())
        elif isinstance(items, list):
            vals = items
        else:
            vals = []
        for it in vals:
            if not isinstance(it, dict):
                continue
            rec = normalize_preset_record(it)
            if rec["id"] and rec["id"] != "default":
                merged[rec["id"]] = rec

    local_path = _local_presets_path()
    if local_path.exists():
        try:
            _absorb(json.loads(local_path.read_text(encoding="utf-8")).get("presets"))
        except Exception:
            pass

    overlay_doc = _read_r2_json("dict/custom/owner_overlay.json")
    if overlay_doc and "pacing_presets" in overlay_doc:
        _absorb(overlay_doc.get("pacing_presets"))

    r2_doc = _read_r2_json(R2_PACING_PRESETS_KEY)
    if r2_doc:
        _absorb(r2_doc.get("presets"))

    _PRESET_MEM_CACHE["presets"] = dict(merged)
    _PRESET_MEM_CACHE["loaded_at"] = now
    return merged


def list_pacing_presets() -> List[Dict[str, Any]]:
    saved = _load_saved_presets_map()
    ordered = sorted(saved.values(), key=lambda x: x.get("updated_at", 0.0), reverse=True)
    default_rec = {
        "id": "default",
        "name": "Mehfil Default Cadence",
        "intra_sher_ms": DEFAULT_INTRA_SHER_MS,
        "inter_sher_ms": DEFAULT_INTER_SHER_MS,
        "rate": format_rate_str(DEFAULT_RATE_PCT),
        "rate_pct": DEFAULT_RATE_PCT,
        "source": "builtin",
        "updated_at": 0.0,
    }
    return [default_rec, *ordered]


def get_pacing_preset(preset_id: Optional[str]) -> Optional[Dict[str, Any]]:
    pid = str(preset_id or "").strip()
    if not pid or pid == "default":
        return None
    saved = _load_saved_presets_map()
    if pid in saved:
        return dict(saved[pid])
    # Force one reload on cache miss (across Vercel containers)
    _PRESET_MEM_CACHE["loaded_at"] = 0.0
    saved = _load_saved_presets_map()
    rec = saved.get(pid)
    return dict(rec) if rec else None


def save_pacing_preset(
    *,
    name: str,
    intra_sher_ms: Any = DEFAULT_INTRA_SHER_MS,
    inter_sher_ms: Any = DEFAULT_INTER_SHER_MS,
    rate: Any = DEFAULT_RATE_PCT,
    preset_id: Optional[str] = None,
    source: str = "chirp3_hd_extracted",
) -> Dict[str, Any]:
    existing = _load_saved_presets_map()
    rec = normalize_preset_record({
        "id": preset_id or _slugify_preset_id(name),
        "name": name,
        "intra_sher_ms": intra_sher_ms,
        "inter_sher_ms": inter_sher_ms,
        "rate": rate,
        "source": source,
        "updated_at": time.time(),
    })
    existing[rec["id"]] = rec
    payload = {
        "version": 1,
        "updated_at": time.time(),
        "presets": list(existing.values()),
    }

    local_path = _local_presets_path()
    try:
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass

    _write_r2_json(R2_PACING_PRESETS_KEY, payload)

    # Mirror safely into owner_overlay.json without disturbing word entries
    overlay_doc = _read_r2_json("dict/custom/owner_overlay.json")
    if overlay_doc is not None:
        overlay_doc["pacing_presets"] = list(existing.values())
        overlay_doc["updated_at"] = time.time()
        _write_r2_json("dict/custom/owner_overlay.json", overlay_doc)

    _PRESET_MEM_CACHE["presets"] = dict(existing)
    _PRESET_MEM_CACHE["loaded_at"] = time.time()
    return rec


def invalidate_pacing_preset_cache() -> None:
    _PRESET_MEM_CACHE["presets"] = None
    _PRESET_MEM_CACHE["loaded_at"] = 0.0
