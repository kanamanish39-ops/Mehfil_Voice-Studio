"""
Ghazal & Story Dry-PCM Pacing Extractor + 8 Built-In / Autopilot Pacing Presets
===============================================================================
Lightweight pure-Python PCM RMS pause/cadence extractor (zero ffprobe, zero ML libs)
plus Cloudflare R2 / local JSON persistence for reusable Edge-TTS Pacing Presets.
Supports 4 Poetry + 4 Story built-ins and deduplicated `auto_studio_<format>_<mood>`
cadence slots learned automatically from Chirp 3: HD & Azure F0 studio renders.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
from array import array
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.config import DATA_DIR, IS_READONLY_FS

R2_PACING_PRESETS_KEY = "studio/pacing_presets.json"
DEFAULT_INTRA_SHER_MS = 420
DEFAULT_INTER_SHER_MS = 920
DEFAULT_RATE_PCT = -6
MAX_AUTO_STUDIO_SLOTS = 8

_PRESET_MEM_CACHE: Dict[str, Any] = {"presets": None, "loaded_at": 0.0, "etag": None}
_PRESET_CACHE_TTL_SEC = 5.0
_AUTO_STUDIO_RATE_MIN_PCT = -14
_AUTO_STUDIO_RATE_MAX_PCT = 2

_DIALOGUE_QUOTE_RE = re.compile(r'["“”«»]')
_SENTENCE_BREAK_RE = re.compile(r'[।\.?!\u06D4][ \t]+\S')

BUILTIN_PACING_PRESETS: Tuple[Dict[str, Any], ...] = (
    # --- 4 Poetry Cadence Presets ---
    {
        "id": "mehfil_default",
        "name": "Mehfil Classic Ghazal",
        "format": "poem",
        "intra_sher_ms": 420,
        "inter_sher_ms": 920,
        "rate": "-6%",
        "rate_pct": -6,
        "description": "Balanced couplet pauses · calm poetic speed",
        "source": "builtin",
        "is_builtin": True,
        "updated_at": 0.0,
    },
    {
        "id": "slow_ghalib",
        "name": "Deep Shayari (Slow & Intimate)",
        "format": "poem",
        "intra_sher_ms": 560,
        "inter_sher_ms": 1180,
        "rate": "-11%",
        "rate_pct": -11,
        "description": "Longer sher breathing room · unhurried contemplative tone",
        "source": "builtin",
        "is_builtin": True,
        "updated_at": 0.0,
    },
    {
        "id": "soft_romantic",
        "name": "Soft Midnight Shayari",
        "format": "poem",
        "intra_sher_ms": 460,
        "inter_sher_ms": 1020,
        "rate": "-8%",
        "rate_pct": -8,
        "description": "Gentle late-night pauses · warm tender cadence",
        "source": "builtin",
        "is_builtin": True,
        "updated_at": 0.0,
    },
    {
        "id": "crisp_nazm",
        "name": "Crisp Nazm Recitation",
        "format": "poem",
        "intra_sher_ms": 330,
        "inter_sher_ms": 760,
        "rate": "-2%",
        "rate_pct": -2,
        "description": "Tighter verse rhythm · modern spoken-word flow",
        "source": "builtin",
        "is_builtin": True,
        "updated_at": 0.0,
    },
    # --- 4 Story / Kahani Storytelling Presets ---
    {
        "id": "story_warm",
        "name": "Warm Kahani Narrator",
        "format": "story",
        "intra_sher_ms": 340,
        "inter_sher_ms": 820,
        "rate": "-4%",
        "rate_pct": -4,
        "description": "Natural paragraph flow · clear dialogue pacing",
        "source": "builtin",
        "is_builtin": True,
        "updated_at": 0.0,
    },
    {
        "id": "story_dastaan",
        "name": "Classic Dastaan Storytelling",
        "format": "story",
        "intra_sher_ms": 450,
        "inter_sher_ms": 980,
        "rate": "-9%",
        "rate_pct": -9,
        "description": "Measured theatrical pauses · evocative storytelling",
        "source": "builtin",
        "is_builtin": True,
        "updated_at": 0.0,
    },
    {
        "id": "story_suspense",
        "name": "Suspense & Noir Thriller",
        "format": "story",
        "intra_sher_ms": 520,
        "inter_sher_ms": 1120,
        "rate": "-10%",
        "rate_pct": -10,
        "description": "Held tension beats · dramatic dialogue rests",
        "source": "builtin",
        "is_builtin": True,
        "updated_at": 0.0,
    },
    {
        "id": "story_conversational",
        "name": "Lively Conversational Kahani",
        "format": "story",
        "intra_sher_ms": 300,
        "inter_sher_ms": 720,
        "rate": "+0%",
        "rate_pct": 0,
        "description": "Crisp natural speech speed · breezy story flow",
        "source": "builtin",
        "is_builtin": True,
        "updated_at": 0.0,
    },
)

_BUILTIN_MAP: Dict[str, Dict[str, Any]] = {p["id"]: p for p in BUILTIN_PACING_PRESETS}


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


def detect_content_format(text: Any, requested_mode: Any = "auto") -> str:
    """
    Deterministic format classifier (`"poem"` | `"story"`):
      - Honors explicit `"poem"` or `"story"` overrides verbatim.
      - In `"auto"` mode, classifies long lines (`>= 85` chars), dialogue quotes,
        ellipses prose, or multi-sentence prose blocks as `"story"`, otherwise `"poem"`.
    """
    req = str(requested_mode or "auto").strip().lower()
    if req in ("poem", "story"):
        return req

    raw = str(text or "").strip()
    if not raw:
        return "poem"

    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    if _DIALOGUE_QUOTE_RE.search(raw):
        return "story"
    if any(len(ln) >= 85 for ln in lines):
        return "story"
    if "..." in raw or "…" in raw:
        if len(_SENTENCE_BREAK_RE.findall(raw)) >= 1 or len(raw) >= 60:
            return "story"
    if len(_SENTENCE_BREAK_RE.findall(raw)) >= 2:
        return "story"
    return "poem"


def normalize_mood_slug(emotion: Any = "calm") -> str:
    em = str(emotion or "calm").strip().lower()
    if em in ("sad", "melancholy", "dard", "sorrow", "pain", "gham", "tragic", "deep"):
        return "melancholy"
    if em in ("romantic", "love", "ishq", "soft", "tender", "warm"):
        return "romantic"
    if em in ("noir", "suspense", "dark", "thriller", "mystery", "horror"):
        return "suspense"
    if em in ("dramatic", "energetic", "bright", "crisp", "upbeat", "bold"):
        return "crisp"
    return "calm"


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
    Falls back cleanly to sensible defaults if < 2 pauses are detected.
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
    if total_frames < 20:
        return fallback

    frame_rms: List[float] = []
    for idx in range(total_frames):
        start = idx * hop
        end = start + hop
        chunk = samples[start:end]
        acc = 0.0
        for val in chunk:
            acc += float(val * val)
        rms = math.sqrt(acc / float(len(chunk) or 1)) / 32768.0
        frame_rms.append(rms)

    non_zero = sorted(r for r in frame_rms if r > 1e-5)
    if len(non_zero) < 6:
        return fallback

    p90 = non_zero[min(len(non_zero) - 1, int(len(non_zero) * 0.90))]
    silence_thresh = max(0.0025, p90 * 0.08)

    voiced_indices = [i for i, r in enumerate(frame_rms) if r > silence_thresh]
    if len(voiced_indices) < 6:
        return fallback
    first_v, last_v = voiced_indices[0], voiced_indices[-1]

    pause_durations_ms: List[float] = []
    run_len = 0
    for i in range(first_v, last_v + 1):
        if frame_rms[i] <= silence_thresh:
            run_len += 1
        else:
            if run_len * frame_ms >= 140:
                pause_durations_ms.append(float(run_len * frame_ms))
            run_len = 0

    if len(pause_durations_ms) < 2:
        return {
            **fallback,
            "pauses_detected": len(pause_durations_ms),
            "fallback_used": True,
        }

    intra_cands = [p for p in pause_durations_ms if 140.0 <= p < 700.0]
    inter_cands = [p for p in pause_durations_ms if p >= 700.0]
    if not inter_cands and len(pause_durations_ms) >= 3:
        ordered = sorted(pause_durations_ms)
        cutoff = max(1, len(ordered) // 3)
        inter_cands = ordered[-cutoff:]
        intra_cands = ordered[:-cutoff] or intra_cands

    intra_ms = clamp_intra_sher_ms(_median(intra_cands, DEFAULT_INTRA_SHER_MS))
    inter_ms = clamp_inter_sher_ms(_median(inter_cands, max(float(intra_ms) + 280.0, DEFAULT_INTER_SHER_MS)))
    if inter_ms <= intra_ms + 120:
        inter_ms = clamp_inter_sher_ms(max(inter_ms, intra_ms + 220))

    voiced_sec = max(0.3, (len(voiced_indices) * frame_ms) / 1000.0)
    char_cnt = len(re.sub(r"\s+", "", str(text or "")))
    if char_cnt >= 12 and voiced_sec > 0.5:
        cps = char_cnt / voiced_sec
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
    slug = re.sub(r"[^a-z0-9_]+", "_", str(name or "").strip().lower()).strip("_")
    return slug[:48] or f"preset_{int(time.time())}"


def _read_r2_json(key: str) -> Optional[Dict[str, Any]]:
    try:
        from backend.services.r2_storage import download_media_bytes_by_key, is_r2_configured
        if not is_r2_configured():
            return None
        try:
            raw = download_media_bytes_by_key(key, timeout=(1.0, 1.5))
        except TypeError:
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
        try:
            upload_media_bytes(raw, content_type="application/json", key=key, timeout=(1.0, 1.5))
        except TypeError:
            upload_media_bytes(raw, content_type="application/json", key=key)
        return True
    except Exception:
        return False


def _head_r2_presets_etag() -> Optional[str]:
    try:
        from backend.services.r2_storage import head_media_etag_by_key, is_r2_configured
        if not is_r2_configured():
            return None
        return head_media_etag_by_key(R2_PACING_PRESETS_KEY)
    except Exception:
        return None


def normalize_preset_record(raw: Dict[str, Any]) -> Dict[str, Any]:
    name = str(raw.get("name") or raw.get("label") or raw.get("id") or "Mehfil Pacing").strip()[:64]
    pid = str(raw.get("id") or _slugify_preset_id(name)).strip() or "mehfil_default"
    intra = clamp_intra_sher_ms(raw.get("intra_sher_ms", DEFAULT_INTRA_SHER_MS))
    inter = clamp_inter_sher_ms(raw.get("inter_sher_ms", DEFAULT_INTER_SHER_MS))
    rate_val = raw.get("rate_pct", raw.get("rate", DEFAULT_RATE_PCT))
    rate_pct = clamp_rate_pct(rate_val)
    fmt = str(raw.get("format") or ("learned" if pid.startswith("auto_studio_") else "poem")).strip().lower()
    if fmt not in ("poem", "story", "learned"):
        fmt = "learned" if pid.startswith("auto_studio_") else "poem"
    desc = str(raw.get("description") or "").strip()
    if not desc:
        if pid.startswith("auto_studio_"):
            desc = "Captured from Studio AI cadence · auto-applied for matching pieces"
        else:
            desc = f"Saved cadence · {'gentle slow pacing' if rate_pct <= -8 else 'natural conversational pace'}"
    return {
        "id": pid,
        "name": name or pid,
        "format": fmt,
        "intra_sher_ms": intra,
        "inter_sher_ms": inter,
        "rate": format_rate_str(rate_pct),
        "rate_pct": rate_pct,
        "description": desc,
        "source": str(raw.get("source") or "chirp3_hd_extracted"),
        "is_builtin": bool(raw.get("is_builtin", False)),
        "updated_at": float(raw.get("updated_at") or time.time()),
    }


def _load_saved_presets_map() -> Dict[str, Dict[str, Any]]:
    now = time.time()
    cached_presets = _PRESET_MEM_CACHE.get("presets")
    fresh_ttl = isinstance(cached_presets, dict) and (now - float(_PRESET_MEM_CACHE.get("loaded_at") or 0.0)) < _PRESET_CACHE_TTL_SEC
    if fresh_ttl:
        cur_etag = _head_r2_presets_etag()
        if cur_etag is None or cur_etag == _PRESET_MEM_CACHE.get("etag"):
            return dict(cached_presets)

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
            if rec["id"] and rec["id"] != "default" and rec["id"] not in _BUILTIN_MAP:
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
    _PRESET_MEM_CACHE["etag"] = _head_r2_presets_etag()
    return merged


def list_pacing_presets() -> List[Dict[str, Any]]:
    saved = _load_saved_presets_map()
    ordered = sorted(saved.values(), key=lambda x: x.get("updated_at", 0.0), reverse=True)
    return [*[dict(b) for b in BUILTIN_PACING_PRESETS], *ordered]


def get_learned_pacing_count() -> int:
    try:
        saved = _load_saved_presets_map()
        return sum(1 for k in saved.keys() if str(k).startswith("auto_studio_"))
    except Exception:
        return 0


def get_pacing_preset(preset_id: Optional[str]) -> Optional[Dict[str, Any]]:
    pid = str(preset_id or "").strip()
    if not pid or pid in ("default", "auto"):
        return None
    if pid in _BUILTIN_MAP:
        return dict(_BUILTIN_MAP[pid])
    saved = _load_saved_presets_map()
    if pid in saved:
        return dict(saved[pid])
    # Force one reload on cache miss (across Vercel containers)
    _PRESET_MEM_CACHE["loaded_at"] = 0.0
    saved = _load_saved_presets_map()
    rec = saved.get(pid)
    return dict(rec) if rec else None


def resolve_pacing_preset(
    preset_id: Optional[str] = None,
    *,
    text: str = "",
    content_mode: str = "auto",
    emotion: str = "calm",
) -> Tuple[Optional[Dict[str, Any]], str, str]:
    """
    Resolves `(preset_dict, detected_format, effective_preset_id)`:
      - Explicit preset ID -> returns matching built-in or saved preset verbatim.
      - `"auto"` -> detects format (`poem` | `story`), prefers matching `auto_studio_<format>_<mood>`
        learned from Studio AI dry-PCM, and otherwise picks the matching built-in cadence.
      - `None` or `"default"` -> preserves legacy baseline unless explicitly requested as `"mehfil_default"`.
    """
    det_fmt = detect_content_format(text, content_mode)
    raw_pid = str(preset_id or "").strip()
    if raw_pid and raw_pid not in ("auto", "default"):
        rec = get_pacing_preset(raw_pid)
        return rec, det_fmt, raw_pid

    if raw_pid == "default" or not raw_pid:
        return None, det_fmt, (raw_pid or "default")

    mood_slug = normalize_mood_slug(emotion)
    saved = _load_saved_presets_map()
    for cand_id in (f"auto_studio_{det_fmt}_{mood_slug}", f"auto_studio_{det_fmt}_calm"):
        if cand_id in saved:
            return dict(saved[cand_id]), det_fmt, cand_id

    if det_fmt == "story":
        if mood_slug == "suspense":
            pick_id = "story_suspense"
        elif mood_slug == "melancholy":
            pick_id = "story_dastaan"
        elif mood_slug == "crisp":
            pick_id = "story_conversational"
        else:
            pick_id = "story_warm"
    else:
        if mood_slug == "melancholy":
            pick_id = "slow_ghalib"
        elif mood_slug == "romantic":
            pick_id = "soft_romantic"
        elif mood_slug == "crisp":
            pick_id = "crisp_nazm"
        else:
            pick_id = "mehfil_default"

    return dict(_BUILTIN_MAP[pick_id]), det_fmt, pick_id


def save_pacing_preset(
    *,
    name: str,
    intra_sher_ms: Any = DEFAULT_INTRA_SHER_MS,
    inter_sher_ms: Any = DEFAULT_INTER_SHER_MS,
    rate: Any = DEFAULT_RATE_PCT,
    preset_id: Optional[str] = None,
    source: str = "chirp3_hd_extracted",
    preset_format: Optional[str] = None,
    description: Optional[str] = None,
) -> Dict[str, Any]:
    existing = _load_saved_presets_map()
    pid = str(preset_id or _slugify_preset_id(name)).strip() or _slugify_preset_id(name)
    fmt = preset_format or ("learned" if pid.startswith("auto_studio_") else "poem")
    rec = normalize_preset_record({
        "id": pid,
        "name": name,
        "format": fmt,
        "intra_sher_ms": intra_sher_ms,
        "inter_sher_ms": inter_sher_ms,
        "rate": rate,
        "description": description or "",
        "source": source,
        "updated_at": time.time(),
    })
    existing[rec["id"]] = rec

    # Enforce strict cap of max 8 deduplicated `auto_studio_*` autopilot slots
    auto_keys = sorted(
        (k for k in existing.keys() if k.startswith("auto_studio_")),
        key=lambda k: float(existing[k].get("updated_at") or 0.0),
    )
    while len(auto_keys) > MAX_AUTO_STUDIO_SLOTS:
        drop_k = auto_keys.pop(0)
        if drop_k != rec["id"]:
            existing.pop(drop_k, None)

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

    overlay_doc = _read_r2_json("dict/custom/owner_overlay.json")
    if overlay_doc is not None:
        overlay_doc["pacing_presets"] = list(existing.values())
        overlay_doc["updated_at"] = time.time()
        _write_r2_json("dict/custom/owner_overlay.json", overlay_doc)

    _PRESET_MEM_CACHE["presets"] = dict(existing)
    _PRESET_MEM_CACHE["loaded_at"] = time.time()
    _PRESET_MEM_CACHE["etag"] = _head_r2_presets_etag()
    return rec


def clamp_auto_studio_rate_pct(value: Any) -> int:
    """Clamps extracted Studio cadence speed safely to Edge-TTS-friendly `-14%..+2%`."""
    raw_pct = clamp_rate_pct(value)
    return max(_AUTO_STUDIO_RATE_MIN_PCT, min(_AUTO_STUDIO_RATE_MAX_PCT, raw_pct))


def record_auto_studio_cadence(
    segment: Any,
    *,
    text: str = "",
    content_mode: str = "auto",
    emotion: str = "calm",
    source: str = "chirp3_hd_auto",
) -> Optional[Dict[str, Any]]:
    """
    Captures dry-PCM studio cadence into a deduplicated `auto_studio_<format>_<mood>`
    slot (requires >= 2 detected pauses; skips tiny single-line inputs cleanly).
    """
    try:
        extracted = extract_ghazal_pacing_from_dry_pcm(segment, text=text)
        if bool(extracted.get("fallback_used")) or int(extracted.get("pauses_detected") or 0) < 2:
            return None
        intra_ms = clamp_intra_sher_ms(extracted.get("intra_sher_ms", DEFAULT_INTRA_SHER_MS))
        inter_ms = clamp_inter_sher_ms(extracted.get("inter_sher_ms", DEFAULT_INTER_SHER_MS))
        rate_pct = clamp_auto_studio_rate_pct(extracted.get("rate_pct", DEFAULT_RATE_PCT))
        fmt = detect_content_format(text, content_mode)
        mood_slug = normalize_mood_slug(emotion)
        slot_id = f"auto_studio_{fmt}_{mood_slug}"
        fmt_label = "Poem" if fmt == "poem" else "Story"
        mood_label = mood_slug.capitalize()
        name = f"Studio Learned · {fmt_label} ({mood_label})"
        desc = f"Auto-learned from {source.replace('_', ' ')} dry audio"
        return save_pacing_preset(
            name=name,
            intra_sher_ms=intra_ms,
            inter_sher_ms=inter_ms,
            rate=format_rate_str(rate_pct),
            preset_id=slot_id,
            source=source,
            preset_format="learned",
            description=desc,
        )
    except Exception:
        return None


def invalidate_pacing_preset_cache() -> None:
    _PRESET_MEM_CACHE["presets"] = None
    _PRESET_MEM_CACHE["loaded_at"] = 0.0
    _PRESET_MEM_CACHE["etag"] = None
