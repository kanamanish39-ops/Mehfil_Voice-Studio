"""
Mehfil Voice Studio - Universal Self-Learning Hindi & Urdu Poetry & Storytelling Engine
=======================================================================================
Gives EVERY voice agent (Kavya, Ustad Salman, Mirza Asad, Pandit Madhur, Begum Gul,
Uzma Dehlavi, Devi Swara, Jay, and custom cloned voices) continuous closed-loop
self-learning mastery across BOTH:
  1. Classical Poetry Recitation (`urdu_ghazal`, `hindi_kavita`)
  2. Expressive Storytelling (`dastangoi_story`, `hindi_kahani`)

Core Guarantees:
  - Automatic genre & language-register detection (`auto`), with optional manual
    override (`poetry` | `storytelling`).
  - Distinct craft priors tailored to every voice actor's natural vocal register.
  - Genre-aware acoustic evaluation (syllables/sec, waqfa silence ratio, pitch contrast
    or narrative dynamic range, vocal smoothness).
  - Bounded EMA self-correction + explicit user feedback reinforcement so agents improve
    measurably take-after-take without ever drifting into unnatural speed/pitch.
  - Strict protection for Kavya's locked neutral poetry baseline (`veena-kavya`).
  - Safe persistence: atomic writes to `data/agent_style_memory.json` locally, with
    graceful `/tmp` fallback on read-only serverless filesystems (Vercel).
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from pydub import AudioSegment

from backend.config import DATA_DIR, IS_READONLY_FS
from backend.rhythmic_learner import count_poetic_syllables, estimate_pitch_f0

_LOCK = threading.RLock()
_MEMORY_CACHE: Optional[Dict[str, Any]] = None

_LOCAL_STORE_PATH = DATA_DIR / "agent_style_memory.json"
_TMP_STORE_PATH = Path(tempfile.gettempdir()) / "mehfil_agent_style_memory.json"

_HAS_URDU_RE = re.compile(r"[\u0600-\u06FF]")
_HAS_DEV_RE = re.compile(r"[\u0900-\u097F]")
_WORD_RE = re.compile(r"[\w'\u2019\u0900-\u097F\u0600-\u06FF]+")
_QUOTE_RE = re.compile(r'["“”«»‘’]|(?:\s|^)[\'\u2018][^\'\u2019]{4,}[\'\u2019]')
_SENTENCE_END_RE = re.compile(r"[।۔?!]+")

# Narrative / Storytelling cue vocabulary (Hindi & Urdu Dastangoi / Kahani / Qissa)
_STORY_OPENING_CUES = (
    "एक बार", "एक दिन", "एक रात", "एक शाम", "बहुत साल पहले", "बरसों पहले", "सालों पहले",
    "कहते हैं", "यह कहानी", "ये कहानी", "किस्सा", "क़िस्सा", "दास्तान", "उस रात", "उस शाम",
    "उस दिन", "शहर के किनारे", "गाँव में", "गांव में", "पुरानी बात है",
    "ایک بار", "ایک دن", "ایک رات", "ایک شام", "کہتے ہیں", "یہ کہانی", "قصہ", "داستان", "اس رات",
    "ek baar", "ek din", "ek raat", "ek shaam", "kehte hain", "yeh kahani", "ye kahani", "us raat", "qissa",
)

_STORY_DIALOGUE_CUES = (
    "उसने कहा", "मैंने कहा", "वो बोला", "वो बोली", "उसने पूछा", "मैंने पूछा", "जवाब दिया",
    "मुस्कुराकर कहा", "धीरे से बोली", "धीरे से बोला", "चिल्लाकर", "पुकारा", "फुसफुसाकर",
    "بولا", "بولی", "کہا", "پوچھا", "جواب دیا", "مسکرا کر",
    "usne kaha", "maine kaha", "wo bola", "wo boli", "usne poocha", "jawab diya",
)

_STORY_SUSPENSE_CUES = (
    "अचानक", "तभी", "मगर तभी", "लेकिन तभी", "सन्नाटा", "सन्नाटे", "ख़ामोशी छा", "खामोशी छा",
    "धड़कनें तेज़", "काँप", "डर", "रहस्य", "राज़ खुला", "दरवाज़ा खुला", "दरवाजा खुला",
    "आहट", "परछाई", "अँधेरा", "अंधेरा", "चौंक", "सहम", "ठिठक",
    "اچانک", "تبھی", "سناٹا", "آہٹ", "پرچھائی", "اندھیرا", "خوف",
    "achanak", "tabhi", "sannata", "aahat", "andhera", "raaz khula",
)

_URDU_REGISTER_CUES = (
    "वक़्त", "वक्त", "ख़ामोशी", "खामोशी", "ग़ज़ल", "गजल", "इश्क़", "इश्क", "महफ़िल", "महफिल",
    "ज़िंदगी", "जिंदगी", "फ़रियाद", "फरियाद", "लफ़्ज़", "लफ्ज", "अल्फ़ाज़", "क़िस्सा", "दास्तान",
    "तहज़ीब", "रस्म", "चश्म", "ग़म", "दर्द", "शब", "रोज़", "मुंतज़िर", "गुज़ारिश", "क़यामत",
    "तन्हाई", "ख़्वाब", "मोहब्बत", "जुदाई", "वफ़ा", "बेवफ़ा", "फ़क़त", "आग़ाज़", "परवाज़",
)

_SHUDDH_HINDI_CUES = (
    "हृदय", "स्मृति", "प्रतीक्षा", "शृंगार", "श्रृंगार", "उज्ज्वल", "अमृत", "तृष्णा", "आकांक्षा",
    "संवेदना", "करुणा", "व्यथा", "संध्या", "प्रभात", "नक्षत्र", "वसुधा", "क्षितिज", "मौन",
    "कथा", "कहानी", "गाँव", "चाँदनी", "आँचल", "बिरहा", "साँझ", "भोर", "निर्मल", "पावन",
)

# Bounded safety ranges so self-learning NEVER degrades voices
_POETRY_BOUNDS = {
    "rate_bias_pct": (-6.0, 6.0),
    "pitch_bias_hz": (-2.0, 2.0),
    "waqfa_scale": (0.85, 1.22),
    "misra_contrast_hz": (1.0, 3.5),
    "ending_ritardando_pct": (-7.0, -2.0),
}

_STORY_BOUNDS = {
    "rate_bias_pct": (-5.0, 7.0),
    "pitch_bias_hz": (-2.0, 2.0),
    "waqfa_scale": (0.82, 1.20),
    "dialogue_lift_hz": (0.5, 3.0),
    "dialogue_rate_delta": (0.0, 5.0),
    "suspense_slow_pct": (-8.0, -2.0),
    "sentence_pause_ms": (300.0, 560.0),
    "paragraph_pause_ms": (760.0, 1200.0),
}

# Mastery level ladder (1..10)
_MASTERY_TITLES = [
    (1, "Shagird (Apprentice)"),
    (2, "Nawa-e-Adab (Rising Reciter)"),
    (3, "Qissa-Go (Story Weaver)"),
    (4, "Mehfil-Saaz (Stage Ready)"),
    (5, "Sukhanwar (Poetic Craftsman)"),
    (6, "Ahl-e-Zaban (Fluent Diction)"),
    (7, "Mir-e-Mehfil (Stage Master)"),
    (8, "Dastango (Master Storyteller)"),
    (9, "Sahib-e-Lehja (Classic Voice)"),
    (10, "Ustad (Grandmaster)"),
]

# Pre-seeded distinct craft priors tailored to every active studio voice agent
_DEFAULT_POETRY_TRACK: Dict[str, Any] = {
    "rate_bias_pct": 0.0,
    "pitch_bias_hz": 0.0,
    "waqfa_scale": 1.0,
    "misra_contrast_hz": 2.0,
    "ending_ritardando_pct": -4.5,
    "takes": 0,
    "rolling_score": 90.0,
    "best_score": 90.0,
    "last_adjustment": "Calibrated baseline craft prior",
}

_DEFAULT_STORY_TRACK: Dict[str, Any] = {
    "rate_bias_pct": 2.0,
    "pitch_bias_hz": 0.0,
    "waqfa_scale": 1.0,
    "dialogue_lift_hz": 1.8,
    "dialogue_rate_delta": 2.5,
    "suspense_slow_pct": -5.5,
    "sentence_pause_ms": 420.0,
    "paragraph_pause_ms": 940.0,
    "takes": 0,
    "rolling_score": 90.0,
    "best_score": 90.0,
    "last_adjustment": "Calibrated narrative storytelling prior",
}

AGENT_CRAFT_PRIORS: Dict[str, Dict[str, Any]] = {
    "veena-kavya": {
        "specialty": "Taht-ul-Lafz Shayari & Intimate Late-Night Dastangoi",
        "primary_register": "hindustani",
        "poetry": {
            "rate_bias_pct": 0.0,
            "pitch_bias_hz": 0.0,
            "waqfa_scale": 1.0,
            "misra_contrast_hz": 2.2,
            "ending_ritardando_pct": -5.0,
            "rolling_score": 94.0,
            "best_score": 94.0,
        },
        "storytelling": {
            "rate_bias_pct": 2.0,
            "pitch_bias_hz": 0.0,
            "waqfa_scale": 0.96,
            "dialogue_lift_hz": 2.0,
            "dialogue_rate_delta": 3.0,
            "suspense_slow_pct": -6.0,
            "sentence_pause_ms": 400.0,
            "paragraph_pause_ms": 920.0,
            "rolling_score": 93.0,
            "best_score": 93.0,
        },
    },
    "ustad_salman": {
        "specialty": "Lucknowi Ghazal & Classical Urdu Dastangoi",
        "primary_register": "urdu",
        "poetry": {
            "rate_bias_pct": -1.0,
            "pitch_bias_hz": 0.0,
            "waqfa_scale": 1.04,
            "misra_contrast_hz": 2.4,
            "ending_ritardando_pct": -5.0,
            "rolling_score": 92.5,
            "best_score": 92.5,
        },
        "storytelling": {
            "rate_bias_pct": 2.0,
            "pitch_bias_hz": 0.0,
            "waqfa_scale": 1.00,
            "dialogue_lift_hz": 2.0,
            "dialogue_rate_delta": 3.0,
            "suspense_slow_pct": -6.0,
            "sentence_pause_ms": 430.0,
            "paragraph_pause_ms": 960.0,
            "rolling_score": 92.0,
            "best_score": 92.0,
        },
    },
    "mirza_asad": {
        "specialty": "Deep Baritone Dehlavi Nazm & Dramatic Qissa-Goi",
        "primary_register": "urdu",
        "poetry": {
            "rate_bias_pct": -1.5,
            "pitch_bias_hz": -0.5,
            "waqfa_scale": 1.06,
            "misra_contrast_hz": 2.2,
            "ending_ritardando_pct": -5.5,
            "rolling_score": 92.0,
            "best_score": 92.0,
        },
        "storytelling": {
            "rate_bias_pct": 1.5,
            "pitch_bias_hz": -0.5,
            "waqfa_scale": 1.04,
            "dialogue_lift_hz": 2.2,
            "dialogue_rate_delta": 2.5,
            "suspense_slow_pct": -7.0,
            "sentence_pause_ms": 460.0,
            "paragraph_pause_ms": 1020.0,
            "rolling_score": 92.5,
            "best_score": 92.5,
        },
    },
    "pandit_madhur": {
        "specialty": "Shuddh Hindi Kavi Sammelan & Sahityik Kathavachan",
        "primary_register": "hindi",
        "poetry": {
            "rate_bias_pct": 0.0,
            "pitch_bias_hz": 0.0,
            "waqfa_scale": 1.00,
            "misra_contrast_hz": 2.1,
            "ending_ritardando_pct": -4.5,
            "rolling_score": 92.0,
            "best_score": 92.0,
        },
        "storytelling": {
            "rate_bias_pct": 2.5,
            "pitch_bias_hz": 0.5,
            "waqfa_scale": 0.96,
            "dialogue_lift_hz": 2.0,
            "dialogue_rate_delta": 3.0,
            "suspense_slow_pct": -5.5,
            "sentence_pause_ms": 400.0,
            "paragraph_pause_ms": 900.0,
            "rolling_score": 92.5,
            "best_score": 92.5,
        },
    },
    "begum_gul": {
        "specialty": "Velvet Mushaira Ghazal & Soulful Urdu Afsaana",
        "primary_register": "urdu",
        "poetry": {
            "rate_bias_pct": -1.0,
            "pitch_bias_hz": 0.0,
            "waqfa_scale": 1.04,
            "misra_contrast_hz": 2.3,
            "ending_ritardando_pct": -5.0,
            "rolling_score": 92.5,
            "best_score": 92.5,
        },
        "storytelling": {
            "rate_bias_pct": 2.0,
            "pitch_bias_hz": 0.0,
            "waqfa_scale": 0.98,
            "dialogue_lift_hz": 2.1,
            "dialogue_rate_delta": 2.5,
            "suspense_slow_pct": -6.0,
            "sentence_pause_ms": 420.0,
            "paragraph_pause_ms": 940.0,
            "rolling_score": 92.0,
            "best_score": 92.0,
        },
    },
    "uzma_dehlavi": {
        "specialty": "Emotional Nazm & Expressive Late-Night Kahani",
        "primary_register": "urdu",
        "poetry": {
            "rate_bias_pct": -1.0,
            "pitch_bias_hz": 0.0,
            "waqfa_scale": 1.05,
            "misra_contrast_hz": 2.4,
            "ending_ritardando_pct": -5.5,
            "rolling_score": 92.0,
            "best_score": 92.0,
        },
        "storytelling": {
            "rate_bias_pct": 1.5,
            "pitch_bias_hz": 0.0,
            "waqfa_scale": 1.00,
            "dialogue_lift_hz": 2.3,
            "dialogue_rate_delta": 3.0,
            "suspense_slow_pct": -6.5,
            "sentence_pause_ms": 430.0,
            "paragraph_pause_ms": 960.0,
            "rolling_score": 93.0,
            "best_score": 93.0,
        },
    },
    "devi_swara": {
        "specialty": "Luminous Shuddh Hindi Kavita & Lok-Katha Storytelling",
        "primary_register": "hindi",
        "poetry": {
            "rate_bias_pct": -0.5,
            "pitch_bias_hz": 0.0,
            "waqfa_scale": 1.00,
            "misra_contrast_hz": 2.2,
            "ending_ritardando_pct": -4.5,
            "rolling_score": 91.5,
            "best_score": 91.5,
        },
        "storytelling": {
            "rate_bias_pct": 2.5,
            "pitch_bias_hz": 0.5,
            "waqfa_scale": 0.95,
            "dialogue_lift_hz": 2.2,
            "dialogue_rate_delta": 3.5,
            "suspense_slow_pct": -5.5,
            "sentence_pause_ms": 390.0,
            "paragraph_pause_ms": 880.0,
            "rolling_score": 92.0,
            "best_score": 92.0,
        },
    },
    "kavya-mehfil-poetess": {
        "specialty": "Classic Stage Mushaira & Poetic Storytelling",
        "primary_register": "hindustani",
        "poetry": {
            "rate_bias_pct": 0.0,
            "pitch_bias_hz": 0.0,
            "waqfa_scale": 1.00,
            "misra_contrast_hz": 2.3,
            "ending_ritardando_pct": -4.5,
            "rolling_score": 92.5,
            "best_score": 92.5,
        },
        "storytelling": {
            "rate_bias_pct": 2.0,
            "pitch_bias_hz": 0.5,
            "waqfa_scale": 0.98,
            "dialogue_lift_hz": 2.0,
            "dialogue_rate_delta": 3.0,
            "suspense_slow_pct": -6.0,
            "sentence_pause_ms": 410.0,
            "paragraph_pause_ms": 920.0,
            "rolling_score": 92.0,
            "best_score": 92.0,
        },
    },
    "jay-poetic-ai": {
        "specialty": "Tri-Script Hindustani Shayari & Modern Narrative",
        "primary_register": "hindustani",
        "poetry": {
            "rate_bias_pct": 0.0,
            "pitch_bias_hz": 0.0,
            "waqfa_scale": 1.00,
            "misra_contrast_hz": 2.2,
            "ending_ritardando_pct": -4.5,
            "rolling_score": 92.0,
            "best_score": 92.0,
        },
        "storytelling": {
            "rate_bias_pct": 2.5,
            "pitch_bias_hz": 0.5,
            "waqfa_scale": 0.96,
            "dialogue_lift_hz": 2.0,
            "dialogue_rate_delta": 3.0,
            "suspense_slow_pct": -5.5,
            "sentence_pause_ms": 400.0,
            "paragraph_pause_ms": 900.0,
            "rolling_score": 92.0,
            "best_score": 92.0,
        },
    },
}

# Alias map so legacy/actor IDs resolve to canonical agent memory seamlessly
_AGENT_ALIASES: Dict[str, str] = {
    "hi-IN-MadhurNeural": "pandit_madhur",
    "madhur": "pandit_madhur",
    "hi-IN-SwaraNeural": "devi_swara",
    "swara": "devi_swara",
    "ur-IN-SalmanNeural": "ustad_salman",
    "kabir_mehfil": "ustad_salman",
    "ur-PK-AsadNeural": "mirza_asad",
    "kabir-dramatic-narrator": "mirza_asad",
    "ur-IN-GulNeural": "begum_gul",
    "ur-PK-UzmaNeural": "uzma_dehlavi",
    "kavya": "veena-kavya",
    "kavya_clone_clean": "veena-kavya",
    "kavya-clone-clean": "veena-kavya",
    "kavya-mehfil": "kavya-mehfil-poetess",
}


def canonical_agent_id(voice_id: Optional[str]) -> str:
    raw = str(voice_id or "pandit_madhur").strip()
    return _AGENT_ALIASES.get(raw, raw or "pandit_madhur")


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def _store_path() -> Path:
    if IS_READONLY_FS or os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        return _TMP_STORE_PATH
    return _LOCAL_STORE_PATH


def _level_and_title(total_takes: int, rolling_score: float) -> Tuple[int, str]:
    # Progresses organically with real practice + quality gate
    exp_lvl = 1 + int(total_takes // 4)
    score_bonus = 2 if rolling_score >= 93.5 else (1 if rolling_score >= 89.0 else 0)
    lvl = max(1, min(10, exp_lvl + score_bonus))
    title = _MASTERY_TITLES[lvl - 1][1]
    return lvl, title


def _default_agent_entry(agent_id: str) -> Dict[str, Any]:
    cid = canonical_agent_id(agent_id)
    prior = AGENT_CRAFT_PRIORS.get(cid, {})
    poetry = dict(_DEFAULT_POETRY_TRACK)
    poetry.update(prior.get("poetry") or {})
    story = dict(_DEFAULT_STORY_TRACK)
    story.update(prior.get("storytelling") or {})
    return {
        "agent_id": cid,
        "specialty": prior.get("specialty", "Hindi & Urdu Poetry & Storytelling"),
        "primary_register": prior.get("primary_register", "hindustani"),
        "poetry": poetry,
        "storytelling": story,
        "feedback_count": 0,
        "updated_at": int(time.time()),
    }


def _load_memory() -> Dict[str, Any]:
    global _MEMORY_CACHE
    with _LOCK:
        if _MEMORY_CACHE is not None:
            return _MEMORY_CACHE
        data: Dict[str, Any] = {"version": 1, "agents": {}}
        # Try primary store first, fallback to bundled local file (read-only on Vercel)
        candidates = [_store_path()]
        if _LOCAL_STORE_PATH not in candidates:
            candidates.append(_LOCAL_STORE_PATH)
        for p in candidates:
            if p.is_file():
                try:
                    with p.open("r", encoding="utf-8") as fh:
                        loaded = json.load(fh)
                    if isinstance(loaded, dict) and isinstance(loaded.get("agents"), dict):
                        data = loaded
                        break
                except Exception:
                    pass
        # Ensure all known studio agents have pre-seeded priors
        for cid in AGENT_CRAFT_PRIORS:
            if cid not in data["agents"]:
                data["agents"][cid] = _default_agent_entry(cid)
        _MEMORY_CACHE = data
        return _MEMORY_CACHE


def _save_memory(mem: Dict[str, Any]) -> bool:
    with _LOCK:
        target = _store_path()
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(prefix=".agent_style_", suffix=".json", dir=str(target.parent))
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(mem, fh, ensure_ascii=False, indent=2)
                os.replace(tmp_name, target)
            finally:
                if os.path.exists(tmp_name):
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass
            return True
        except OSError:
            # Read-only fallback to /tmp if primary DATA_DIR ever fails
            if target != _TMP_STORE_PATH:
                try:
                    with _TMP_STORE_PATH.open("w", encoding="utf-8") as fh:
                        json.dump(mem, fh, ensure_ascii=False, indent=2)
                    return True
                except OSError:
                    return False
            return False


def reset_agent_style_memory_cache() -> None:
    """Clears in-process cache (useful in unit tests)."""
    global _MEMORY_CACHE
    with _LOCK:
        _MEMORY_CACHE = None


def detect_performance_genre(
    script_text: str,
    *,
    requested_mode: Optional[str] = "auto",
) -> Dict[str, Any]:
    """
    Holistically classifies Hindi/Urdu/Hinglish text into Poetry vs Storytelling and
    detects its primary literary register (`urdu` | `hindi` | `hindustani`).
    """
    text = unicodedata.normalize("NFC", (script_text or "").replace("\r\n", "\n")).strip()
    req = str(requested_mode or "auto").strip().lower()
    if req in ("story", "kahani", "dastangoi", "narration", "prose"):
        req = "storytelling"
    elif req in ("shayari", "ghazal", "kavita", "poem", "nazm"):
        req = "poetry"
    elif req != "storytelling" and req != "poetry":
        req = "auto"

    if not text:
        return {
            "mode": "poetry" if req != "storytelling" else "storytelling",
            "genre": "urdu_ghazal" if req != "storytelling" else "dastangoi_story",
            "register": "hindustani",
            "confidence": 1.0,
            "requested_mode": req,
            "signals": [],
        }

    low = text.lower()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    paragraphs = [b.strip() for b in re.split(r"\n\s*\n+", text) if b.strip()]
    word_counts = [len(_WORD_RE.findall(ln)) for ln in lines] or [0]
    avg_words_per_line = float(np.mean(word_counts))
    max_words_per_line = int(max(word_counts))

    # Count multi-sentence lines (strong prose/storytelling indicator)
    multi_sentence_lines = sum(
        1 for ln in lines if len([s for s in _SENTENCE_END_RE.split(ln) if s.strip()]) >= 2
    )
    has_quotes = bool(_QUOTE_RE.search(text))
    opening_hits = sum(1 for cue in _STORY_OPENING_CUES if cue in text or cue in low)
    dialogue_hits = sum(1 for cue in _STORY_DIALOGUE_CUES if cue in text or cue in low)
    suspense_hits = sum(1 for cue in _STORY_SUSPENSE_CUES if cue in text or cue in low)

    # Register detection (Urdu vs Shuddh Hindi vs Hindustani)
    urdu_script_chars = len(_HAS_URDU_RE.findall(text))
    dev_chars = len(_HAS_DEV_RE.findall(text))
    nuqta_count = text.count("\u093c") + sum(1 for ch in text if "\u0958" <= ch <= "\u095f")
    urdu_cue_hits = sum(1 for c in _URDU_REGISTER_CUES if c in text)
    hindi_cue_hits = sum(1 for c in _SHUDDH_HINDI_CUES if c in text)

    if urdu_script_chars > max(4, dev_chars * 0.4) or (urdu_cue_hits >= 2 and urdu_cue_hits > hindi_cue_hits) or nuqta_count >= 3:
        register = "urdu"
    elif hindi_cue_hits >= 1 and hindi_cue_hits >= urdu_cue_hits and urdu_script_chars == 0:
        register = "hindi"
    else:
        register = "hindustani"

    # Compute Storytelling vs Poetry score
    story_score = 0.0
    signals: List[str] = []
    if multi_sentence_lines >= 1:
        story_score += 3.0 + 1.2 * multi_sentence_lines
        signals.append(f"multi_sentence_prose({multi_sentence_lines})")
    if avg_words_per_line >= 14.0:
        story_score += 3.2
        signals.append(f"long_prose_lines(avg={avg_words_per_line:.1f}w)")
    elif avg_words_per_line >= 11.5 and max_words_per_line >= 16:
        story_score += 2.0
        signals.append(f"narrative_line_length(max={max_words_per_line}w)")
    if has_quotes:
        story_score += 2.5
        signals.append("dialogue_quotes")
    if opening_hits > 0:
        story_score += 2.2
        signals.append(f"narrative_opening({opening_hits})")
    if dialogue_hits > 0:
        story_score += 2.5
        signals.append(f"dialogue_verbs({dialogue_hits})")
    if suspense_hits >= 2:
        story_score += 1.2
        signals.append(f"narrative_tension({suspense_hits})")

    # Poetry counter-signals (short balanced couplet lines without multi-sentence prose)
    poetry_score = 0.0
    if len(lines) >= 2 and avg_words_per_line <= 10.5 and multi_sentence_lines == 0:
        poetry_score += 3.2
        signals.append(f"balanced_verse_lines({len(lines)}L)")
    if len(paragraphs) >= 1 and all(len(p.splitlines()) in (2, 4) for p in paragraphs) and max_words_per_line <= 13:
        poetry_score += 2.2
        signals.append("couplet_stanza_symmetry")

    if req in ("poetry", "storytelling"):
        mode = req
        confidence = 1.0
        signals.append(f"explicit_mode:{req}")
    else:
        mode = "storytelling" if story_score > poetry_score and story_score >= 3.0 else "poetry"
        margin = abs(story_score - poetry_score)
        confidence = round(min(0.99, 0.65 + margin * 0.06), 2)

    if mode == "storytelling":
        genre = "dastangoi_story" if register == "urdu" else "hindi_kahani"
    else:
        genre = "urdu_ghazal" if register in ("urdu", "hindustani") else "hindi_kavita"

    return {
        "mode": mode,
        "genre": genre,
        "register": register,
        "confidence": confidence,
        "requested_mode": req,
        "story_score": round(story_score, 2),
        "poetry_score": round(poetry_score, 2),
        "signals": signals,
    }


def get_agent_style_profile(voice_id: str, mode: str = "poetry") -> Dict[str, Any]:
    """Returns the active learned craft parameters & mastery summary for any voice agent."""
    cid = canonical_agent_id(voice_id)
    track_key = "storytelling" if str(mode).strip().lower() == "storytelling" else "poetry"
    with _LOCK:
        mem = _load_memory()
        entry = mem["agents"].get(cid)
        if not entry:
            entry = _default_agent_entry(cid)
            mem["agents"][cid] = entry
        p_takes = int(entry["poetry"].get("takes", 0))
        s_takes = int(entry["storytelling"].get("takes", 0))
        total_takes = p_takes + s_takes
        avg_score = round(
            (float(entry["poetry"].get("rolling_score", 90.0)) + float(entry["storytelling"].get("rolling_score", 90.0))) / 2.0,
            1,
        )
        lvl, title = _level_and_title(total_takes, avg_score)
        track = dict(entry[track_key])
        return {
            "agent_id": cid,
            "mode": track_key,
            "specialty": entry.get("specialty", "Hindi & Urdu Poetry & Storytelling"),
            "primary_register": entry.get("primary_register", "hindustani"),
            "level": lvl,
            "title": title,
            "total_takes": total_takes,
            "poetry_takes": p_takes,
            "story_takes": s_takes,
            "feedback_count": int(entry.get("feedback_count", 0)),
            "rolling_score": round(float(track.get("rolling_score", 90.0)), 1),
            "best_score": round(float(track.get("best_score", 90.0)), 1),
            "params": track,
        }


def get_all_agents_mastery() -> List[Dict[str, Any]]:
    """Lists every agent's Poetry & Storytelling mastery level, scores, and learned biases."""
    with _LOCK:
        mem = _load_memory()
        out = []
        for cid, entry in sorted(mem["agents"].items()):
            p = entry.get("poetry") or {}
            s = entry.get("storytelling") or {}
            p_takes = int(p.get("takes", 0))
            s_takes = int(s.get("takes", 0))
            total_takes = p_takes + s_takes
            overall = round((float(p.get("rolling_score", 90.0)) + float(s.get("rolling_score", 90.0))) / 2.0, 1)
            lvl, title = _level_and_title(total_takes, overall)
            out.append({
                "agent_id": cid,
                "specialty": entry.get("specialty", "Hindi & Urdu Poetry & Storytelling"),
                "primary_register": entry.get("primary_register", "hindustani"),
                "level": lvl,
                "title": title,
                "total_takes": total_takes,
                "overall_score": overall,
                "feedback_count": int(entry.get("feedback_count", 0)),
                "poetry": {
                    "takes": p_takes,
                    "rolling_score": round(float(p.get("rolling_score", 90.0)), 1),
                    "best_score": round(float(p.get("best_score", 90.0)), 1),
                    "rate_bias_pct": round(float(p.get("rate_bias_pct", 0.0)), 2),
                    "pitch_bias_hz": round(float(p.get("pitch_bias_hz", 0.0)), 2),
                    "waqfa_scale": round(float(p.get("waqfa_scale", 1.0)), 2),
                    "misra_contrast_hz": round(float(p.get("misra_contrast_hz", 2.0)), 2),
                    "last_adjustment": str(p.get("last_adjustment", "")),
                },
                "storytelling": {
                    "takes": s_takes,
                    "rolling_score": round(float(s.get("rolling_score", 90.0)), 1),
                    "best_score": round(float(s.get("best_score", 90.0)), 1),
                    "rate_bias_pct": round(float(s.get("rate_bias_pct", 2.0)), 2),
                    "pitch_bias_hz": round(float(s.get("pitch_bias_hz", 0.0)), 2),
                    "waqfa_scale": round(float(s.get("waqfa_scale", 1.0)), 2),
                    "dialogue_lift_hz": round(float(s.get("dialogue_lift_hz", 1.8)), 2),
                    "suspense_slow_pct": round(float(s.get("suspense_slow_pct", -5.5)), 2),
                    "last_adjustment": str(s.get("last_adjustment", "")),
                },
            })
        return out


def evaluate_agent_performance(
    audio_segment: AudioSegment,
    full_text: str,
    *,
    mode: str = "poetry",
    odd_segments: Optional[List[AudioSegment]] = None,
    even_segments: Optional[List[AudioSegment]] = None,
) -> Dict[str, Any]:
    """
    Genre-aware acoustic performance critic for both Poetry Recitation and Storytelling.
    Uses calibrated syllable-tempo, pause-ratio, pitch-expression, and vocal-smoothness
    targets appropriate to the detected performance mode.
    """
    track_mode = "storytelling" if str(mode).strip().lower() == "storytelling" else "poetry"
    sr = audio_segment.frame_rate or 44100
    raw = np.array(audio_segment.get_array_of_samples(), dtype=np.float32)
    if audio_segment.channels == 2:
        raw = raw.reshape((-1, 2)).mean(axis=1)

    total_sec = len(audio_segment) / 1000.0
    total_syllables = count_poetic_syllables(full_text)
    if total_sec < 0.45 or len(raw) < int(sr * 0.25):
        return {
            "mode": track_mode,
            "score": 88.0,
            "grade": "Calibrating",
            "tempo_score": 88.0,
            "waqfa_score": 88.0,
            "expressiveness_score": 88.0,
            "smoothness_score": 88.0,
            "flaws": ["Short phrase preview — baseline craft score"],
            "diagnostics": {
                "tempo_sps": 0.0,
                "waqfa_ratio_pct": 0.0,
                "pitch_delta_hz": 0.0,
                "energy_std": 0.0,
                "total_syllables": int(total_syllables),
                "speech_sec": round(total_sec, 2),
                "silence_sec": 0.0,
            },
        }

    # Vectorized 25ms RMS VAD (10ms hop) — fast on CPU & serverless
    frame_len = max(64, int(sr * 0.025))
    hop_len = max(32, int(sr * 0.010))
    n_frames = max(1, (len(raw) - frame_len) // hop_len)
    idx_grid = np.arange(n_frames)[:, None] * hop_len + np.arange(frame_len)[None, :]
    frames = raw[idx_grid]
    frame_rms = np.sqrt(np.mean(frames * frames, axis=1) + 1e-12)
    max_rms = float(np.max(frame_rms)) if len(frame_rms) else 1.0
    norm_rms = frame_rms / max(max_rms, 1e-9)

    speech_mask = norm_rms > 0.028
    speech_frames = int(np.sum(speech_mask))
    silence_frames = int(len(speech_mask) - speech_frames)
    speech_sec = max(0.2, speech_frames * 0.010)
    silence_sec = silence_frames * 0.010
    waqfa_ratio = silence_sec / max(0.1, total_sec)
    tempo_sps = total_syllables / speech_sec

    # Genre-calibrated acoustic targets
    if track_mode == "storytelling":
        # Natural expressive Hindi/Urdu storytelling: brisk flow, crisp breath beats, rich dynamics
        waqfa_lo, waqfa_hi, waqfa_mid = 0.14, 0.27, 0.20
        tempo_lo, tempo_hi, tempo_mid = 2.55, 3.65, 3.05
    else:
        # Classical poetry / mushaira recitation: deliberate thehrav & breathing pauses
        waqfa_lo, waqfa_hi, waqfa_mid = 0.22, 0.35, 0.28
        tempo_lo, tempo_hi, tempo_mid = 2.05, 2.85, 2.45

    if waqfa_lo <= waqfa_ratio <= waqfa_hi:
        waqfa_score = 98.5 - abs(waqfa_ratio - waqfa_mid) * 45.0
    elif waqfa_ratio < waqfa_lo:
        waqfa_score = max(55.0, 95.0 - (waqfa_lo - waqfa_ratio) * 210.0)
    else:
        waqfa_score = max(58.0, 95.0 - (waqfa_ratio - waqfa_hi) * 170.0)

    if tempo_lo <= tempo_sps <= tempo_hi:
        tempo_score = 98.5 - abs(tempo_sps - tempo_mid) * 14.0
    elif tempo_sps > tempo_hi:
        tempo_score = max(55.0, 95.0 - (tempo_sps - tempo_hi) * 40.0)
    else:
        tempo_score = max(58.0, 95.0 - (tempo_lo - tempo_sps) * 38.0)

    # Pitch contrast / dramatic inflection
    pitch_delta = 2.4
    if odd_segments and even_segments:
        odd_f0s = [estimate_pitch_f0(np.array(s.get_array_of_samples(), dtype=np.float32), s.frame_rate) for s in odd_segments]
        even_f0s = [estimate_pitch_f0(np.array(s.get_array_of_samples(), dtype=np.float32), s.frame_rate) for s in even_segments]
        odd_f0s = [f for f in odd_f0s if f > 70]
        even_f0s = [f for f in even_f0s if f > 70]
        if odd_f0s and even_f0s:
            f_odd = float(np.median(odd_f0s))
            f_even = float(np.median(even_f0s))
            if f_odd > 1.8 * f_even:
                f_odd /= 2.0
            elif f_even > 1.8 * f_odd:
                f_even /= 2.0
            pitch_delta = max(-5.0, min(8.0, abs(f_odd - f_even) if track_mode == "storytelling" else (f_odd - f_even)))

    if track_mode == "storytelling":
        # Storytelling values expressive variation across narration/dialogue/suspense
        active_rms = norm_rms[speech_mask] if np.any(speech_mask) else np.array([0.5])
        energy_std = float(np.std(active_rms))
        dyn_bonus = 96.0 if 0.14 <= energy_std <= 0.28 else max(72.0, 94.0 - abs(energy_std - 0.21) * 110.0)
        pitch_expr = min(98.5, 86.0 + min(4.0, abs(pitch_delta)) * 3.0)
        expressiveness_score = 0.55 * pitch_expr + 0.45 * dyn_bonus
        smoothness_score = max(74.0, min(97.5, 95.5 - abs(energy_std - 0.19) * 95.0))
    else:
        active_rms = norm_rms[speech_mask] if np.any(speech_mask) else np.array([0.5])
        energy_std = float(np.std(active_rms))
        if pitch_delta >= 2.0:
            expressiveness_score = min(99.0, 92.5 + (pitch_delta - 2.0) * 2.2)
        elif pitch_delta >= 0.5:
            expressiveness_score = 83.0 + (pitch_delta - 0.5) * 6.0
        else:
            expressiveness_score = max(60.0, 77.0 + pitch_delta * 3.5)
        smoothness_score = max(72.0, min(97.5, 95.5 - abs(energy_std - 0.16) * 110.0))

    composite = round(
        _clamp(
            0.30 * waqfa_score
            + 0.30 * tempo_score
            + 0.25 * expressiveness_score
            + 0.15 * smoothness_score,
            55.0,
            99.0,
        ),
        1,
    )

    flaws: List[str] = []
    if waqfa_ratio < waqfa_lo:
        flaws.append(f"Pauses slightly tight ({waqfa_ratio*100:.0f}% vs ideal {int(waqfa_lo*100)}-{int(waqfa_hi*100)}%)")
    elif waqfa_ratio > waqfa_hi:
        flaws.append(f"Pauses slightly long ({waqfa_ratio*100:.0f}% vs ideal {int(waqfa_lo*100)}-{int(waqfa_hi*100)}%)")
    if tempo_sps > tempo_hi:
        flaws.append(f"Delivery slightly fast ({tempo_sps:.2f} syl/s vs ideal {tempo_lo:.1f}-{tempo_hi:.1f})")
    elif tempo_sps < tempo_lo:
        flaws.append(f"Delivery slightly slow ({tempo_sps:.2f} syl/s vs ideal {tempo_lo:.1f}-{tempo_hi:.1f})")
    if track_mode == "poetry" and pitch_delta < 1.5:
        flaws.append(f"Couplet pitch contrast subtle ({pitch_delta:+.1f}Hz)")
    if not flaws:
        flaws.append(
            "Vivid Dastangoi storytelling cadence achieved"
            if track_mode == "storytelling"
            else "Authentic Mehfil poetry cadence & thehrav achieved"
        )

    grade = "Ustad" if composite >= 94.0 else ("Dastango" if composite >= 89.0 else ("Proficient" if composite >= 82.0 else "Calibrating"))
    return {
        "mode": track_mode,
        "score": composite,
        "grade": grade,
        "tempo_score": round(float(tempo_score), 1),
        "waqfa_score": round(float(waqfa_score), 1),
        "expressiveness_score": round(float(expressiveness_score), 1),
        "smoothness_score": round(float(smoothness_score), 1),
        "flaws": flaws,
        "diagnostics": {
            "tempo_sps": round(float(tempo_sps), 2),
            "waqfa_ratio_pct": round(float(waqfa_ratio * 100.0), 1),
            "pitch_delta_hz": round(float(pitch_delta), 2),
            "energy_std": round(float(energy_std), 3),
            "total_syllables": int(total_syllables),
            "speech_sec": round(float(speech_sec), 2),
            "silence_sec": round(float(silence_sec), 2),
        },
    }


def record_and_learn_agent_performance(
    voice_id: str,
    evaluation: Dict[str, Any],
    *,
    genre_info: Optional[Dict[str, Any]] = None,
    emotion_key: str = "neutral",
    lock_prosody_mutation: bool = False,
) -> Dict[str, Any]:
    """
    Closed-loop self-learning step called after EVERY synthesis for EVERY agent:
      - Updates take counts, rolling score (EMA), and Mastery Level (1..10).
      - Applies gentle, strictly-bounded self-correction nudges toward optimal
        poetry or storytelling cadence when flaws are detected.
      - When `lock_prosody_mutation=True` (e.g. Kavya locked neutral poetry baseline),
        records mastery/telemetry without mutating her locked neutral prosody bias.
    """
    cid = canonical_agent_id(voice_id)
    track_key = "storytelling" if str(evaluation.get("mode", "poetry")).lower() == "storytelling" else "poetry"
    bounds = _STORY_BOUNDS if track_key == "storytelling" else _POETRY_BOUNDS
    score = float(evaluation.get("score", 90.0))
    diag = evaluation.get("diagnostics") or {}
    tempo_sps = float(diag.get("tempo_sps", 0.0))
    waqfa_pct = float(diag.get("waqfa_ratio_pct", 0.0))
    pitch_delta = float(diag.get("pitch_delta_hz", 2.0))
    speech_sec = float(diag.get("speech_sec", 0.0))

    with _LOCK:
        mem = _load_memory()
        entry = mem["agents"].get(cid) or _default_agent_entry(cid)
        mem["agents"][cid] = entry
        track = entry[track_key]

        prev_takes = int(track.get("takes", 0))
        new_takes = prev_takes + 1
        alpha_score = 0.25 if prev_takes >= 4 else 0.40
        prev_roll = float(track.get("rolling_score", 90.0))
        new_roll = round((1.0 - alpha_score) * prev_roll + alpha_score * score, 1)
        track["takes"] = new_takes
        track["rolling_score"] = new_roll
        track["best_score"] = round(max(float(track.get("best_score", 90.0)), score), 1)

        adjustments: List[str] = []
        # Only adapt prosody biases on real non-trivial utterances (>= 1.4s speech) when not baseline-locked
        if not lock_prosody_mutation and speech_sec >= 1.4 and tempo_sps > 0.1:
            lr = 0.30 if prev_takes < 6 else 0.18
            if track_key == "storytelling":
                t_lo, t_hi = 2.55, 3.65
                w_lo, w_hi = 14.0, 27.0
            else:
                t_lo, t_hi = 2.05, 2.85
                w_lo, w_hi = 22.0, 35.0

            if tempo_sps > t_hi:
                delta = -min(1.5, (tempo_sps - t_hi) * 2.2) * lr
                track["rate_bias_pct"] = round(_clamp(float(track.get("rate_bias_pct", 0.0)) + delta, *bounds["rate_bias_pct"]), 2)
                adjustments.append(f"paced slightly calmer ({delta:+.1f}%)")
            elif tempo_sps < t_lo:
                delta = min(1.5, (t_lo - tempo_sps) * 2.2) * lr
                track["rate_bias_pct"] = round(_clamp(float(track.get("rate_bias_pct", 0.0)) + delta, *bounds["rate_bias_pct"]), 2)
                adjustments.append(f"lifted narrative flow ({delta:+.1f}%)")

            if waqfa_pct < w_lo:
                w_delta = 0.04 * lr * 2.5
                track["waqfa_scale"] = round(_clamp(float(track.get("waqfa_scale", 1.0)) + w_delta, *bounds["waqfa_scale"]), 3)
                adjustments.append("deepened breathing waqfa")
            elif waqfa_pct > w_hi:
                w_delta = -0.04 * lr * 2.5
                track["waqfa_scale"] = round(_clamp(float(track.get("waqfa_scale", 1.0)) + w_delta, *bounds["waqfa_scale"]), 3)
                adjustments.append("tightened pause flow")

            if track_key == "poetry" and pitch_delta < 1.5:
                c_delta = 0.25 * lr * 2.0
                track["misra_contrast_hz"] = round(
                    _clamp(float(track.get("misra_contrast_hz", 2.0)) + c_delta, *bounds["misra_contrast_hz"]), 2
                )
                adjustments.append("sharpened misra pitch arc")
            elif track_key == "storytelling" and abs(pitch_delta) < 1.0:
                d_delta = 0.25 * lr * 2.0
                track["dialogue_lift_hz"] = round(
                    _clamp(float(track.get("dialogue_lift_hz", 1.8)) + d_delta, *bounds["dialogue_lift_hz"]), 2
                )
                adjustments.append("lifted dialogue expressiveness")

        if adjustments:
            track["last_adjustment"] = "; ".join(adjustments)
        elif lock_prosody_mutation:
            track["last_adjustment"] = "Locked neutral studio baseline preserved; mastery logged"
        else:
            track["last_adjustment"] = f"Reinforced optimal {track_key} cadence (score {score:.1f})"

        entry["updated_at"] = int(time.time())
        _save_memory(mem)

        profile = get_agent_style_profile(cid, track_key)
        return {
            **profile,
            "detected_genre": (genre_info or {}).get("genre", "dastangoi_story" if track_key == "storytelling" else "urdu_ghazal"),
            "register": (genre_info or {}).get("register", profile["primary_register"]),
            "take_score": score,
            "grade": evaluation.get("grade", "Proficient"),
            "flaws": evaluation.get("flaws", []),
            "diagnostics": diag,
            "last_adjustment": track["last_adjustment"],
            "emotion_key": emotion_key,
        }


def apply_user_style_feedback(
    voice_id: str,
    feedback: str,
    *,
    mode: str = "poetry",
) -> Dict[str, Any]:
    """
    Explicit 1-click creator feedback reinforcement for any voice agent:
    `perfect` | `too_fast` | `too_slow` | `more_pauses` | `fewer_pauses` | `more_expressive`
    """
    cid = canonical_agent_id(voice_id)
    track_key = "storytelling" if str(mode).strip().lower() == "storytelling" else "poetry"
    bounds = _STORY_BOUNDS if track_key == "storytelling" else _POETRY_BOUNDS
    fb = str(feedback or "").strip().lower()
    valid_fb = {"perfect", "too_fast", "too_slow", "more_pauses", "fewer_pauses", "more_expressive"}
    if fb not in valid_fb:
        raise ValueError(f"Unsupported feedback '{feedback}'. Choose one of: {sorted(valid_fb)}")

    with _LOCK:
        mem = _load_memory()
        entry = mem["agents"].get(cid) or _default_agent_entry(cid)
        mem["agents"][cid] = entry
        track = entry[track_key]

        if fb == "perfect":
            track["takes"] = int(track.get("takes", 0)) + 1
            track["rolling_score"] = round(min(99.0, float(track.get("rolling_score", 90.0)) * 0.75 + 98.0 * 0.25), 1)
            track["best_score"] = round(max(float(track.get("best_score", 90.0)), 98.0), 1)
            note = "Creator verified perfect recitation — current style locked & reinforced"
        elif fb == "too_fast":
            track["rate_bias_pct"] = round(_clamp(float(track.get("rate_bias_pct", 0.0)) - 2.0, *bounds["rate_bias_pct"]), 2)
            note = f"Creator feedback: slowed {track_key} pace ({track['rate_bias_pct']:+.1f}%)"
        elif fb == "too_slow":
            track["rate_bias_pct"] = round(_clamp(float(track.get("rate_bias_pct", 0.0)) + 2.0, *bounds["rate_bias_pct"]), 2)
            note = f"Creator feedback: brisker {track_key} pace ({track['rate_bias_pct']:+.1f}%)"
        elif fb == "more_pauses":
            track["waqfa_scale"] = round(_clamp(float(track.get("waqfa_scale", 1.0)) + 0.08, *bounds["waqfa_scale"]), 3)
            note = f"Creator feedback: deeper breathing pauses (waqfa {track['waqfa_scale']:.2f}x)"
        elif fb == "fewer_pauses":
            track["waqfa_scale"] = round(_clamp(float(track.get("waqfa_scale", 1.0)) - 0.08, *bounds["waqfa_scale"]), 3)
            note = f"Creator feedback: tighter pause flow (waqfa {track['waqfa_scale']:.2f}x)"
        else:  # more_expressive
            if track_key == "storytelling":
                track["dialogue_lift_hz"] = round(_clamp(float(track.get("dialogue_lift_hz", 1.8)) + 0.4, *bounds["dialogue_lift_hz"]), 2)
                track["suspense_slow_pct"] = round(_clamp(float(track.get("suspense_slow_pct", -5.5)) - 1.0, *bounds["suspense_slow_pct"]), 2)
                note = "Creator feedback: heightened storytelling dialogue & suspense contrast"
            else:
                track["misra_contrast_hz"] = round(_clamp(float(track.get("misra_contrast_hz", 2.0)) + 0.4, *bounds["misra_contrast_hz"]), 2)
                track["ending_ritardando_pct"] = round(_clamp(float(track.get("ending_ritardando_pct", -4.5)) - 0.8, *bounds["ending_ritardando_pct"]), 2)
                note = "Creator feedback: heightened couplet pitch arc & punchline landing"

        track["last_adjustment"] = note
        entry["feedback_count"] = int(entry.get("feedback_count", 0)) + 1
        entry["updated_at"] = int(time.time())
        _save_memory(mem)

        profile = get_agent_style_profile(cid, track_key)
        profile["feedback_applied"] = fb
        profile["last_adjustment"] = note
        return profile
