import json
import hashlib
import os
import re
import threading
import time
import io
import unicodedata
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
import edge_tts
from pydub import AudioSegment

from backend.config import BASE_DIR, DATA_DIR, EXPORTS_DIR
from backend.hinglish_master_vocab import convert_hinglish_to_devanagari
from backend.reader_accent import (
    apply_hindi_broadcast_talaffuz,
    prepare_professional_reading,
)

JAY_MEMORY_FILE = DATA_DIR / "jay_memory.json"

DEFAULT_STYLE_PROFILES = {
    # Canonical 6 Reciting Emotions + Legacy Aliases calibrated inside safe zone [-12%, +16%] / [-4Hz, +4Hz]
    "neutral": {
        "name": "⚪ Neutral",
        "line1_rate": -1,
        "line2_rate": -2,
        "line1_pitch": 1,
        "line2_pitch": -1,
        "line_pause_ms": 520,
        "sher_pause_ms": 1150,
        "confidence_score": 94.0
    },
    "romantic": {
        "name": "🌹 Romantic",
        "line1_rate": -5,
        "line2_rate": -8,
        "line1_pitch": 2,
        "line2_pitch": -2,
        "line_pause_ms": 850,
        "sher_pause_ms": 1800,
        "confidence_score": 94.0
    },
    "sad": {
        "name": "🥀 Sad",
        "line1_rate": -8,
        "line2_rate": -11,
        "line1_pitch": -2,
        "line2_pitch": -4,
        "line_pause_ms": 1100,
        "sher_pause_ms": 2250,
        "confidence_score": 93.0
    },
    "happy": {
        "name": "✨ Happy",
        "line1_rate": 3,
        "line2_rate": 1,
        "line1_pitch": 2,
        "line2_pitch": 1,
        "line_pause_ms": 500,
        "sher_pause_ms": 1200,
        "confidence_score": 95.0
    },
    "whispering": {
        "name": "🤫 Whispering",
        "line1_rate": -7,
        "line2_rate": -9,
        "line1_pitch": -1,
        "line2_pitch": -2,
        "line_pause_ms": 920,
        "sher_pause_ms": 1900,
        "confidence_score": 92.0
    },
    "excited": {
        "name": "🔥 Excited",
        "line1_rate": 8,
        "line2_rate": 5,
        "line1_pitch": 3,
        "line2_pitch": 1,
        "line_pause_ms": 400,
        "sher_pause_ms": 950,
        "confidence_score": 95.0
    },
    "calm": {
        "name": "😌 Calm",
        "line1_rate": -7,
        "line2_rate": -9,
        "line1_pitch": -1,
        "line2_pitch": -2,
        "line_pause_ms": 920,
        "sher_pause_ms": 1900,
        "confidence_score": 94.0
    },
    "serious": {
        "name": "⚖️ Serious",
        "line1_rate": -4,
        "line2_rate": -7,
        "line1_pitch": 1,
        "line2_pitch": -2,
        "line_pause_ms": 750,
        "sher_pause_ms": 1650,
        "confidence_score": 94.0
    },
    "friendly": {
        "name": "🤝 Friendly",
        "line1_rate": 0,
        "line2_rate": -2,
        "line1_pitch": 2,
        "line2_pitch": 1,
        "line_pause_ms": 550,
        "sher_pause_ms": 1300,
        "confidence_score": 94.0
    },
    "narration": {
        "name": "🎙️ Narration",
        "line1_rate": -2,
        "line2_rate": -6,
        "line1_pitch": 3,
        "line2_pitch": -3,
        "line_pause_ms": 760,
        "sher_pause_ms": 1700,
        "confidence_score": 94.0
    },
    "angry": {
        "name": "🔥 Angry",
        "line1_rate": 10,
        "line2_rate": 6,
        "line1_pitch": 4,
        "line2_pitch": 1,
        "line_pause_ms": 340,
        "sher_pause_ms": 780,
        "confidence_score": 94.0
    },
    "fearful": {
        "name": "🌑 Fearful",
        "line1_rate": 2,
        "line2_rate": 0,
        "line1_pitch": 2,
        "line2_pitch": 0,
        "line_pause_ms": 650,
        "sher_pause_ms": 1500,
        "confidence_score": 93.0
    },
    # Legacy aliases
    "late_night_mehfil": {
        "name": "🌙 Mehfil-e-Shab",
        "line1_rate": -5,
        "line2_rate": -8,
        "line1_pitch": 2,
        "line2_pitch": -2,
        "line_pause_ms": 850,
        "sher_pause_ms": 1800,
        "confidence_score": 94.0
    },
    "dard_tanhai": {
        "name": "🥀 Taranum & Dard",
        "line1_rate": -8,
        "line2_rate": -11,
        "line1_pitch": -2,
        "line2_pitch": -4,
        "line_pause_ms": 1100,
        "sher_pause_ms": 2250,
        "confidence_score": 92.0
    },
    "mushaira_stage": {
        "name": "🎭 Mushaira Andaaz",
        "line1_rate": -2,
        "line2_rate": -6,
        "line1_pitch": 3,
        "line2_pitch": -3,
        "line_pause_ms": 760,
        "sher_pause_ms": 1700,
        "confidence_score": 95.0
    },
    "sargoshi": {
        "name": "🤫 Sargoshi",
        "line1_rate": -7,
        "line2_rate": -9,
        "line1_pitch": -1,
        "line2_pitch": -2,
        "line_pause_ms": 920,
        "sher_pause_ms": 1900,
        "confidence_score": 92.0
    }
}

DEFAULT_TALAFFUZ_DICTIONARY = {
    "raaz": "राज़",
    "waqt": "वक़्त",
    "khwab": "ख़्वाब",
    "khwaab": "ख़्वाब",
    "khamoshi": "ख़ामोशी",
    "khamosh": "ख़ामोश",
    "khayal": "ख़याल",
    "koshish": "कोशिश",
    "mohabbat": "मोहब्बत",
    "muhabbat": "मोहब्बत",
    "khuli": "खुली",
    "ishq": "इश्क़",
    "sukoon": "सुकून",
    "darde-dil": "दर्द-ए-दिल",
    "mehfile-shab": "महफ़िल-ए-शब",
    "shabe-gham": "शब-ए-ग़म",
    "gham": "ग़म",
    "ghazal": "ग़ज़ल",
    "zindagi": "ज़िंदगी",
    "nazar": "नज़र",
    "nazrein": "नज़रें",
    "intezar": "इंतज़ार",
    "intezaar": "इंतज़ार",
    "qismat": "क़िस्मत",
    "qadam": "क़दम",
    "qasam": "क़सम",
    "qayamat": "क़यामत",
    "haq": "हक़",
    "haqeeqat": "हक़ीक़त",
    "faasle": "फ़ासले",
    "faisla": "फ़ैसला",
    "tareef": "तारीफ़",
    "shayar": "शायर",
    "shayari": "शायरी"
}

def get_default_jay_state() -> Dict[str, Any]:
    return {
        "version": "2.2",
        "name": "Jay (जय)",
        "level": 1,
        "total_recitations": 0,
        "total_reinforcements": 0,
        "preferred_register": "auto",
        "style_profiles": {k: v.copy() for k, v in DEFAULT_STYLE_PROFILES.items()},
        "talaffuz_dictionary": DEFAULT_TALAFFUZ_DICTIONARY.copy(),
        "feedback_history": [],
        "last_updated": time.strftime("%Y-%m-%d %H:%M:%S")
    }

class JayLearner:
    """
    Lightweight, 100% CPU-friendly, self-learning North Indian poetic cadence
    and talaffuz engine for Jay (जय).
    """

    def __init__(self, memory_file: Path = JAY_MEMORY_FILE):
        self.memory_file = memory_file
        try:
            from backend.universal_phonetics import get_path_lock
            self._io_lock = get_path_lock(memory_file)
        except Exception:
            self._io_lock = threading.RLock()
        self.state: Dict[str, Any] = self._load()

    def _load(self) -> Dict[str, Any]:
        with self._io_lock:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            if self.memory_file.exists():
                try:
                    with open(self.memory_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        defaults = get_default_jay_state()
                        for k, v in defaults.items():
                            if k not in data:
                                data[k] = v
                        data.pop("active_accent", None)
                        # Upgrade pre-2.2 style_profiles into safe zone [-12%, +16%] / [-4Hz, +4Hz]
                        if str(data.get("version", "2.0")) < "2.2":
                            data["version"] = "2.2"
                            for sk, sv in defaults["style_profiles"].items():
                                data["style_profiles"][sk] = sv.copy()
                            self._save_state(data)
                        else:
                            for sk, sv in defaults["style_profiles"].items():
                                if sk not in data["style_profiles"]:
                                    data["style_profiles"][sk] = sv.copy()
                        return data
                except Exception as e:
                    print(f"⚠️ Jay memory load warning: {e}. Reverting to defaults.")

            default_state = get_default_jay_state()
            self._save_state(default_state)
            return default_state

    def _save_state(self, state: Dict[str, Any]):
        with self._io_lock:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            state["last_updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
            tmp_file = self.memory_file.with_name(f".{self.memory_file.name}.{os.getpid()}.{threading.get_ident()}.tmp")
            try:
                with open(tmp_file, "w", encoding="utf-8") as f:
                    json.dump(state, f, ensure_ascii=False, indent=2)
                for attempt in range(4):
                    try:
                        os.replace(tmp_file, self.memory_file)
                        return
                    except PermissionError:
                        if attempt == 3:
                            raise
                        time.sleep(0.015 * (attempt + 1))
            except Exception as e:
                print(f"⚠️ Jay memory save error: {e}")
                try:
                    tmp_file.unlink(missing_ok=True)
                except Exception:
                    pass

    def save(self):
        with self._io_lock:
            self._save_state(self.state)

    def reset(self) -> Dict[str, Any]:
        """Resets Jay's learned memory to factory fresh poetic defaults."""
        with self._io_lock:
            self.state = get_default_jay_state()
            self.save()
        try:
            from backend.universal_phonetics import invalidate_phonetic_caches

            invalidate_phonetic_caches()
        except Exception as exc:
            print(f"⚠️ Jay memory cache invalidation note: {exc}")
        return self.get_profile()

    def get_profile(self) -> Dict[str, Any]:
        """Returns public profile metadata for Jay."""
        return {
            "name": self.state.get("name", "Jay (जय)"),
            "level": self.state.get("level", 1),
            "total_recitations": self.state.get("total_recitations", 0),
            "total_reinforcements": self.state.get("total_reinforcements", 0),
            "preferred_register": self.state.get("preferred_register", "auto"),
            "style_profiles": self.state.get("style_profiles", DEFAULT_STYLE_PROFILES),
            "talaffuz_count": len(self.state.get("talaffuz_dictionary", {})),
            "talaffuz_words": self.state.get("talaffuz_dictionary", {}),
            "recent_feedback": self.state.get("feedback_history", [])[-5:]
        }

    def set_register(self, register: str) -> str:
        self.state["preferred_register"] = register
        self.save()
        return register

    def get_talaffuz_hash(self) -> str:
        """Returns a stable 8-char MD5 hash of current talaffuz rules to bust cache on updates."""
        rules = self.state.get("talaffuz_dictionary", {})
        return hashlib.md5(json.dumps(rules, sort_keys=True).encode("utf-8")).hexdigest()[:8]

    def teach_word(self, word: str, pronunciation: str) -> Dict[str, str]:
        """Adds or updates a custom talaffuz pronunciation rule for Jay (without mutating Hindi->Urdu dict)."""
        w = word.strip()
        p = pronunciation.strip()
        if not w or not p:
            raise ValueError("Word and pronunciation cannot be empty.")

        w_norm = unicodedata.normalize("NFC", w)
        p_norm = unicodedata.normalize("NFC", p)

        self.state["talaffuz_dictionary"][w_norm.lower()] = p_norm
        self.state["talaffuz_dictionary"][w_norm] = p_norm
        self.save()

        try:
            from backend.universal_phonetics import invalidate_phonetic_caches

            invalidate_phonetic_caches()
        except Exception:
            pass

        return {w_norm: p_norm}

    def remove_taught_word(self, word: str) -> bool:
        """Deletes a custom taught word."""
        w = word.strip().lower()
        removed = False
        dict_copy = dict(self.state.get("talaffuz_dictionary", {}))
        for k in list(dict_copy.keys()):
            if k.lower() == w:
                del self.state["talaffuz_dictionary"][k]
                removed = True
        if removed:
            self.save()
            try:
                from backend.universal_phonetics import invalidate_phonetic_caches

                invalidate_phonetic_caches()
            except Exception:
                pass
            return True
        return False

    def apply_talaffuz(self, text: str) -> str:
        """
        Applies Jay's custom and poetic talaffuz dictionary substitutions,
        master Hinglish-to-Devanagari conversion, and authentic Urdu nuqtas/izafats.
        Enforces Unicode NFC normalization and multi-script safe boundaries.
        """
        if not text:
            return text

        processed = unicodedata.normalize("NFC", text)
        dictionary = self.state.get("talaffuz_dictionary", DEFAULT_TALAFFUZ_DICTIONARY)

        # 1. Apply user custom taught words first (sorted by length descending)
        for target, replacement in sorted(dictionary.items(), key=lambda x: len(x[0]), reverse=True):
            target_norm = unicodedata.normalize("NFC", target)
            rep_norm = unicodedata.normalize("NFC", replacement)

            if re.search(r'[a-zA-Z]', target_norm):
                pattern = rf'\b{re.escape(target_norm)}\b'
                processed = re.sub(pattern, rep_norm, processed, flags=re.IGNORECASE)
            else:
                pattern = rf'(?<![\u0900-\u097F\u0600-\u06FF\w]){re.escape(target_norm)}(?![\u0900-\u097F\u0600-\u06FF\w])'
                processed = re.sub(pattern, rep_norm, processed)

        # 2. Master Hinglish Conversion (converts any remaining Latin words to Devanagari)
        if re.search(r'[a-zA-Z]', processed):
            processed = convert_hinglish_to_devanagari(processed)

        # 3. Apply dictionary again in case newly transliterated words match rules
        for target, replacement in sorted(dictionary.items(), key=lambda x: len(x[0]), reverse=True):
            target_norm = unicodedata.normalize("NFC", target)
            rep_norm = unicodedata.normalize("NFC", replacement)
            pattern = rf'(?<![\u0900-\u097F\u0600-\u06FF\w]){re.escape(target_norm)}(?![\u0900-\u097F\u0600-\u06FF\w])'
            processed = re.sub(pattern, rep_norm, processed)

        # 4. Common Izafat breaks: e.g. दर्द-ए-दिल, महफ़िल-ए-शब
        processed = re.sub(r'(\S+)\s*[-–—]\s*ए\s*[-–—]\s*(\S+)', r'\1-ए-\2', processed)

        return unicodedata.normalize("NFC", processed)

    def evaluate_poem_register(self, poem_text: str = "") -> Tuple[str, str, float]:
        """Evaluates poem register and routes cleanly to Jay's native Hindi neural reader."""
        return "hindi", "hi-IN-MadhurNeural", 1.0

    async def preview_word_audio(
        self,
        word: str,
        pronunciation: str,
    ) -> Tuple[Path, str, str]:
        """Generates a 1.5s broadcast word preview in Jay's natural reader voice."""
        from backend.phonetic_lookup import lookup_word_phonetics
        neural_voice = "hi-IN-MadhurNeural"

        phonetics = lookup_word_phonetics(word)
        ipa = phonetics.get("ipa", "")
        respelling = pronunciation if pronunciation else phonetics.get("respelling", word)

        spoken, _ = prepare_professional_reading(
            self.apply_talaffuz(respelling),
            {"id": "jay-poetic-ai", "synthesis_voice_id": neural_voice, "language": "Hindi"},
        )

        clean_hash = hashlib.md5(f"{word}_{spoken}_jay".encode("utf-8")).hexdigest()[:10]
        out_path = EXPORTS_DIR / f"preview_word_{clean_hash}.mp3"

        if not out_path.exists() or out_path.stat().st_size < 500:
            comm = edge_tts.Communicate(
                text=spoken,
                voice=neural_voice,
                rate="-3%",
                pitch="+1Hz"
            )
            buf = bytearray()
            async for chunk in comm.stream():
                if chunk["type"] == "audio":
                    buf.extend(chunk["data"])

            if not buf:
                raise RuntimeError("Edge-TTS returned empty audio for word preview.")

            from backend.tts_engine import standardize_pcm_44100_mono

            seg = standardize_pcm_44100_mono(buf, input_format="mp3")
            if len(seg) > 1500:
                seg = seg[:1500].fade_out(60)
            seg.export(str(out_path), format="mp3")

        return out_path, ipa, spoken

    def get_style_prosody(
        self,
        style_key: str,
        is_misra_e_sani: bool,
        manual_speed: Optional[float] = None,
        manual_pitch: Optional[int] = None,
        intensity_key: str = "balanced",
        **kwargs
    ) -> Tuple[int, int, str, str, int, int]:
        """
        Retrieves Jay's learned cadence settings for the active reciting emotion,
        scales emotional expression by intensity_key (Subtle/Balanced/Expressive),
        incorporates manual speed/pitch tweaks, and clamps strictly to the clean
        human safe zone: rate [-12%, +16%], pitch [-4Hz, +4Hz].
        """
        from backend.emotion_engine import resolve_emotion_key, EMOTION_INTENSITY_SCALES
        norm_key = resolve_emotion_key(style_key)
        profiles = self.state.get("style_profiles", DEFAULT_STYLE_PROFILES)
        style = profiles.get(norm_key) or profiles.get(style_key) or DEFAULT_STYLE_PROFILES.get(norm_key, DEFAULT_STYLE_PROFILES["neutral"])
        neutral_style = profiles.get("neutral") or DEFAULT_STYLE_PROFILES["neutral"]
        int_scale = EMOTION_INTENSITY_SCALES.get((intensity_key or "balanced").lower(), 1.0)

        if is_misra_e_sani:
            raw_rate = style.get("line2_rate", -2)
            neu_rate = neutral_style.get("line2_rate", -2)
            raw_pitch = style.get("line2_pitch", -1)
            neu_pitch = neutral_style.get("line2_pitch", -1)
        else:
            raw_rate = style.get("line1_rate", -1)
            neu_rate = neutral_style.get("line1_rate", -1)
            raw_pitch = style.get("line1_pitch", 1)
            neu_pitch = neutral_style.get("line1_pitch", 1)

        base_rate = int(round(neu_rate + (raw_rate - neu_rate) * int_scale))
        base_pitch = int(round(neu_pitch + (raw_pitch - neu_pitch) * int_scale))

        speed_delta = int(round((manual_speed - 1.00) * 100)) if manual_speed is not None else 0
        pitch_delta = int(manual_pitch) if manual_pitch is not None else 0

        # Clean human safe zone: rate [-12%, +16%], pitch [-4Hz, +4Hz]
        final_rate = max(-12, min(16, base_rate + speed_delta))
        final_pitch = max(-4, min(4, base_pitch + pitch_delta))

        rate_str = f"{final_rate:+d}%"
        pitch_str = f"{final_pitch:+d}Hz"

        base_m_pause = style.get("line_pause_ms", 550)
        neu_m_pause = neutral_style.get("line_pause_ms", 520)
        base_s_pause = style.get("sher_pause_ms", 1250)
        neu_s_pause = neutral_style.get("sher_pause_ms", 1150)

        misra_pause_ms = max(220, min(2000, int(round(neu_m_pause + (base_m_pause - neu_m_pause) * int_scale))))
        sher_pause_ms = max(550, min(2800, int(round(neu_s_pause + (base_s_pause - neu_s_pause) * int_scale))))

        return final_rate, final_pitch, rate_str, pitch_str, misra_pause_ms, sher_pause_ms

    def record_synthesis(
        self,
        style_key: str,
        speech_duration_sec: float,
        silence_duration_sec: float,
        syllable_count: int
    ):
        """
        Passive Acoustic Calibration:
        Evaluates speech pace (syllables/sec) and waqfa silence ratio (22%-34% target).
        If pacing drifts too fast (>3.1 syl/s) or pauses compress, gently nudges
        style_profiles[active_style] (learning rate 0.15) inside safe bounds.
        """
        self.state["total_recitations"] = self.state.get("total_recitations", 0) + 1
        self._update_level()

        total_dur = speech_duration_sec + silence_duration_sec
        if total_dur <= 0 or speech_duration_sec <= 0:
            self.save()
            return

        pace = syllable_count / speech_duration_sec
        silence_ratio = silence_duration_sec / total_dur

        from backend.emotion_engine import resolve_emotion_key

        norm_key = resolve_emotion_key(style_key)
        profiles = self.state.get("style_profiles", DEFAULT_STYLE_PROFILES)
        if norm_key not in profiles:
            profiles[norm_key] = DEFAULT_STYLE_PROFILES.get(norm_key, DEFAULT_STYLE_PROFILES["neutral"]).copy()

        p = profiles[norm_key]

        # Passive calibration adjustments
        adjusted = False
        lr = 0.15

        # Pacing too fast: nudge rate slightly slower
        if pace > 3.1:
            p["line1_rate"] = max(-18, min(10, int(p["line1_rate"] - (pace - 3.1) * 3 * lr)))
            p["line2_rate"] = max(-18, min(8, int(p["line2_rate"] - (pace - 3.1) * 3 * lr)))
            adjusted = True

        # Silence ratio too small: widen pause slightly
        if silence_ratio < 0.22:
            p["line_pause_ms"] = min(1100, int(p["line_pause_ms"] + 40 * lr))
            p["sher_pause_ms"] = min(2200, int(p["sher_pause_ms"] + 80 * lr))
            adjusted = True
        elif silence_ratio > 0.38:
            p["line_pause_ms"] = max(450, int(p["line_pause_ms"] - 30 * lr))
            p["sher_pause_ms"] = max(1100, int(p["sher_pause_ms"] - 60 * lr))
            adjusted = True

        if adjusted:
            p["confidence_score"] = min(98.5, p.get("confidence_score", 90.0) + 0.2)

        self.save()

    def process_feedback(
        self,
        action: str,
        style_key: str = "late_night_mehfil",
        manual_speed: Optional[float] = None,
        manual_pitch: Optional[int] = None,
        score: Optional[float] = None
    ) -> Dict[str, Any]:
        """
        Explicit Reinforcement:
        - action: 'reinforce' ('✨ Perfect — Teach Jay')
          Locks winning cadence parameters into style_profiles[active_style],
          boosts confidence, increments level.
        - action: 'retune' ('🎛️ Retune Jay')
          Marks current take as sub-optimal, generates a distinct poetic candidate
          (wider waqfa + clearer Line 1 lift vs Line 2 landing within safe bounds).
        """
        from backend.emotion_engine import resolve_emotion_key

        norm_key = resolve_emotion_key(style_key)
        profiles = self.state.get("style_profiles", DEFAULT_STYLE_PROFILES)
        if norm_key not in profiles:
            profiles[norm_key] = DEFAULT_STYLE_PROFILES.get(norm_key, DEFAULT_STYLE_PROFILES["neutral"]).copy()

        p = profiles[norm_key]

        history_item = {
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "action": action,
            "style": norm_key,
            "manual_speed": manual_speed,
            "manual_pitch": manual_pitch,
            "score": score
        }

        if action == "reinforce":
            self.state["total_reinforcements"] = self.state.get("total_reinforcements", 0) + 1

            if manual_speed is not None:
                speed_diff = int(round((float(manual_speed) - 1.00) * 100))
                p["line1_rate"] = max(-18, min(10, int(round(p["line1_rate"] * 0.7 + (p["line1_rate"] + speed_diff) * 0.3))))
                p["line2_rate"] = max(-18, min(8, int(round(p["line2_rate"] * 0.7 + (p["line2_rate"] + speed_diff) * 0.3))))

            if manual_pitch is not None:
                pitch_diff = int(round(float(manual_pitch)))
                p["line1_pitch"] = max(-5, min(5, int(round(p["line1_pitch"] * 0.7 + (p["line1_pitch"] + pitch_diff) * 0.3))))
                p["line2_pitch"] = max(-6, min(4, int(round(p["line2_pitch"] * 0.7 + (p["line2_pitch"] + pitch_diff) * 0.3))))

            p["confidence_score"] = min(99.0, round(p.get("confidence_score", 92.0) + 1.5, 1))
            self._update_level()
            msg = f"✨ Perfect take recorded! Jay's {norm_key} cadence reinforced (Lvl {self.state['level']})."

        elif action == "retune":
            p["line_pause_ms"] = min(1200, int(p.get("line_pause_ms", 650) * 1.15))
            p["sher_pause_ms"] = min(2200, int(p.get("sher_pause_ms", 1500) * 1.15))

            p["line1_rate"] = max(-16, min(4, p.get("line1_rate", -10) + 2))
            p["line2_rate"] = max(-18, min(2, p.get("line2_rate", -12) - 2))
            p["line1_pitch"] = max(-4, min(4, p.get("line1_pitch", 0) + 1))
            p["line2_pitch"] = max(-6, min(2, p.get("line2_pitch", -3) - 1))

            p["confidence_score"] = max(80.0, round(p.get("confidence_score", 90.0) - 1.0, 1))
            msg = f"🎛️ Retuned {norm_key} delivery: wider waqfa pauses and deeper landing applied."

        else:
            msg = f"Unknown action: {action}"

        feedback_list = self.state.get("feedback_history", [])
        feedback_list.append(history_item)
        self.state["feedback_history"] = feedback_list[-30:]

        self.save()

        return {
            "success": True,
            "action": action,
            "style": norm_key,
            "message": msg,
            "level": self.state["level"],
            "style_profile": p,
            "profile": self.get_profile(),
        }

    def _update_level(self):
        """Calculates Jay's maturity level based on recitations and reinforcements."""
        takes = self.state.get("total_recitations", 0)
        reinforces = self.state.get("total_reinforcements", 0)
        # Level starts at 1, gains a level for every 5 takes or 2 reinforcements, max level 25
        calc_level = 1 + (takes // 5) + (reinforces // 2)
        self.state["level"] = min(25, max(1, calc_level))

def count_syllables_hindi_urdu(text: str) -> int:
    """
    Lightweight syllable counter for Hindi (Devanagari), Urdu (Perso-Arabic),
    and Latin Hinglish.
    """
    if not text:
        return 1
    # Devanagari vowels & matras
    devanagari_vowels = set("अआइईउऊऋएऐओऔािीुूृेैोौंःँ")
    # Perso-Arabic vowels / harakat
    urdu_vowels = set("اويآےًٌٍَُِ")
    # Latin vowels
    latin_vowels = set("aeiouyAEIOUY")
    
    count = 0
    in_vowel = False
    for ch in text:
        if ch in devanagari_vowels or ch in urdu_vowels:
            count += 1
            in_vowel = True
        elif ch in latin_vowels:
            if not in_vowel:
                count += 1
                in_vowel = True
        elif ch.isspace() or ch in "।.,!?-":
            in_vowel = False
        else:
            in_vowel = False
            
    if count == 0:
        count = max(1, len(text.split()) * 2)
    return count

# Global Jay learner singleton
jay_instance = JayLearner()
