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

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
ASSETS_DIR = BASE_DIR / "assets"
EXPORTS_DIR = BASE_DIR / "exports"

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
            os.environ["PATH"] = f"{ffmpeg_dir}{os.pathsep}{os.environ.get('PATH', '')}"
        return ffmpeg_bin
    return None

FFMPEG_PATH = setup_ffmpeg()

# 12-Emotion Profiles & Poet Reciter Styles (अंदाज़-ए-बयाँ)
from backend.emotion_engine import EMOTION_PROFILES as EMOTION_PRESETS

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
    }
}
