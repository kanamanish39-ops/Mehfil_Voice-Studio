import os
import shutil
import socket
from pathlib import Path
from dotenv import load_dotenv
from pydub import AudioSegment

# Force IPv4 resolution to prevent WinError 64 / connection resets on certain ISPs (e.g. Jio, Airtel)
_orig_getaddrinfo = socket.getaddrinfo
def _getaddrinfo_ipv4(host, port, family=0, *args, **kwargs):
    return _orig_getaddrinfo(host, port, socket.AF_INET, *args, **kwargs)
socket.getaddrinfo = _getaddrinfo_ipv4

# Base directories
BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
ASSETS_DIR = BASE_DIR / "assets"
EXPORTS_DIR = BASE_DIR / "exports"
AMBIENT_PIANO_PATH = ASSETS_DIR / "ambient_piano.mp3"

# Ensure directories exist
STATIC_DIR.mkdir(parents=True, exist_ok=True)
ASSETS_DIR.mkdir(parents=True, exist_ok=True)
EXPORTS_DIR.mkdir(parents=True, exist_ok=True)

# Load environment variables
load_dotenv(BASE_DIR / ".env")

# Locate FFmpeg
def setup_ffmpeg():
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        # Common Windows paths
        potential_paths = [
            Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe",
            Path(os.environ.get("ProgramFiles", "")) / "ffmpeg" / "bin" / "ffmpeg.exe",
            Path(os.environ.get("USERPROFILE", "")) / "ffmpeg" / "bin" / "ffmpeg.exe",
        ]
        # Check Gyan winget build if present
        winget_pkgs = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
        if winget_pkgs.exists():
            for match in winget_pkgs.glob("**/ffmpeg.exe"):
                potential_paths.append(match)

        for p in potential_paths:
            if p.exists():
                ffmpeg_bin = str(p)
                break

    if ffmpeg_bin:
        AudioSegment.converter = ffmpeg_bin
        # Also ensure directory of ffmpeg is in PATH so ffprobe can be found if needed
        ffmpeg_dir = str(Path(ffmpeg_bin).parent)
        if ffmpeg_dir not in os.environ.get("PATH", ""):
            os.environ["PATH"] = f"{ffmpeg_dir};{os.environ.get('PATH', '')}"
        return ffmpeg_bin
    return None

FFMPEG_PATH = setup_ffmpeg()

# Poet Reciter Styles (अंदाज़-ए-बयाँ) with 4 acoustic dimensions
EMOTION_PRESETS = {
    "late_night_mehfil": {
        "id": "late_night_mehfil",
        "name": "🌙 महफ़िल-ए-शब (Late-Night Mehfil — Intimate & Soulful)",
        "badge": "🌙 महफ़िल-ए-शब",
        "description": "Intimate & soulful cadence with gentle suspension on misra-e-oola and tender emotional landing (0.90x pace, -2Hz base, +2Hz misra 1 lift, -3Hz misra 2 landing).",
        "base_speed": 0.90,
        "base_rate_offset": -10,
        "base_pitch_offset": -2,
        "misra1_pitch_offset": 2,
        "misra2_rate_offset": -5,
        "misra2_pitch_offset": -3,
        "comma_pause_ms": 250,
        "misra_pause_ms": 600,
        "sher_pause_ms": 1400,
        "acoustic_profile": "classic_mehfil",
        "default": True,
    },
    "dard_tanhai": {
        "id": "dard_tanhai",
        "name": "💔 दर्द-ओ-तन्हाई (Dard & Tanhai — Deep Heartbreak)",
        "badge": "💔 दर्द-ओ-तन्हाई",
        "description": "Heavy, sorrowful pacing with long melancholic silences and a mournful drop on closing punchlines (0.80x pace, -5Hz base, +1Hz misra 1 lift, -4Hz misra 2 landing).",
        "base_speed": 0.80,
        "base_rate_offset": -18,
        "base_pitch_offset": -5,
        "misra1_pitch_offset": 1,
        "misra2_rate_offset": -5,
        "misra2_pitch_offset": -4,
        "comma_pause_ms": 350,
        "misra_pause_ms": 800,
        "sher_pause_ms": 1700,
        "acoustic_profile": "dark_melancholy",
        "default": False,
    },
    "mushaira_stage": {
        "id": "mushaira_stage",
        "name": "⚡ मुशायरा अंदाज़ (Mushaira Stage — Expressive & Dramatic)",
        "badge": "⚡ मुशायरा अंदाज़",
        "description": "High-energy stage projection on setup lines building into a powerful, slow punchline landing (0.95x pace, +1Hz base, +4Hz misra 1 lift, -4Hz misra 2 landing & 0.85x speed).",
        "base_speed": 0.95,
        "base_rate_offset": -5,
        "base_pitch_offset": 1,
        "misra1_pitch_offset": 4,
        "misra2_rate_offset": -10,
        "misra2_pitch_offset": -4,
        "comma_pause_ms": 180,
        "misra_pause_ms": 500,
        "sher_pause_ms": 1200,
        "acoustic_profile": "mushaira_resonant",
        "default": False,
    },
    "sargoshi": {
        "id": "sargoshi",
        "name": "🌹 सरगोशी (Sargoshi / Whisper — Soft Midnight Confessional)",
        "badge": "🌹 सरगोशी",
        "description": "Soft, whispering close-mic presence with delicate intimacy and thoughtful pauses (0.84x pace, -4Hz base, +1Hz misra 1 lift, -3Hz misra 2 landing).",
        "base_speed": 0.84,
        "base_rate_offset": -15,
        "base_pitch_offset": -4,
        "misra1_pitch_offset": 1,
        "misra2_rate_offset": -4,
        "misra2_pitch_offset": -3,
        "comma_pause_ms": 300,
        "misra_pause_ms": 700,
        "sher_pause_ms": 1500,
        "acoustic_profile": "close_mic_intimate",
        "default": False,
    }
}

# Microsoft Clipchamp Vocal Depth & Pace Presets
CLIPCHAMP_PITCH_PRESETS = {
    "extra_low": {
        "id": "extra_low",
        "name": "Extra Low (Deep Shayar)",
        "pitch_hz": -8,
        "speed": 0.82,
        "rate_pct": -18,
        "badge": "👑 Extra Low (-8Hz / 0.82x)",
        "description": "Deepest baritone gravitas with measured, deliberate pacing."
    },
    "low": {
        "id": "low",
        "name": "Low (Clipchamp Warm)",
        "pitch_hz": -4,
        "speed": 0.85,
        "rate_pct": -15,
        "badge": "🍂 Low / Warm (-4Hz / 0.85x)",
        "description": "Clipchamp's signature warm narration depth with soulful taht-ul-lafz cadence (Default)."
    },
    "default": {
        "id": "default",
        "name": "Default (Natural)",
        "pitch_hz": 0,
        "speed": 0.90,
        "rate_pct": -10,
        "badge": "🌿 Default (+0Hz / 0.90x)",
        "description": "Natural conversational cadence for modern nazm recitation."
    },
    "high": {
        "id": "high",
        "name": "High (Soft / Lyrical)",
        "pitch_hz": 4,
        "speed": 0.92,
        "rate_pct": -8,
        "badge": "✨ High (+4Hz / 0.92x)",
        "description": "Bright, delicate pitch for lyrical romantic ghazals."
    }
}

# Clean Voice Roster in Voice & Engine (आवाज़ चुनें)
VOICE_OPTIONS = {
    # Free Neural Edge-TTS Voices
    "madhur": {
        "id": "hi-IN-MadhurNeural",
        "name": "Madhur (मधुर) — Deep Poetic Male",
        "engine": "edge_tts",
        "gender": "male",
        "locale": "hi-IN",
        "badge": "FREE • EDGE-TTS",
        "description": "Deep, resonant Indian male voice with soulful mehfil gravitas"
    },
    "swara": {
        "id": "hi-IN-SwaraNeural",
        "name": "Swara (स्वरा) — Expressive Poetic Female",
        "engine": "edge_tts",
        "gender": "female",
        "locale": "hi-IN",
        "badge": "FREE • EDGE-TTS",
        "description": "Clear, melodious Indian female voice for nazms and romantic ghazals"
    },

    # Premium Sarvam AI Bulbul v2 Voices
    "sarvam_abhilash": {
        "id": "abhilash",
        "name": "Abhilash (अभिलाष) — Deep Mehfil Male",
        "engine": "sarvam",
        "gender": "male",
        "locale": "hi-IN",
        "badge": "SARVAM AI • BULBUL V2",
        "description": "Hyper-realistic Indian AI speech model with authentic phonetics and deep resonance"
    },
    "sarvam_karun": {
        "id": "karun",
        "name": "Karun (करुण) — Warm Storytelling Male",
        "engine": "sarvam",
        "gender": "male",
        "locale": "hi-IN",
        "badge": "SARVAM AI • BULBUL V2",
        "description": "Soulful, warm Indian male AI voice with natural emotional cadence"
    },
    "sarvam_anushka": {
        "id": "anushka",
        "name": "Anushka (अनुष्का) — Soft Poetic Female",
        "engine": "sarvam",
        "gender": "female",
        "locale": "hi-IN",
        "badge": "SARVAM AI • BULBUL V2",
        "description": "Soft, expressive female recitation model for delicate poetry and nazms"
    }
}

# Sarvam AI Bulbul V2 Configuration
SARVAM_API_URL = "https://api.sarvam.ai/text-to-speech"
SARVAM_DEFAULT_MODEL = "bulbul:v2"
