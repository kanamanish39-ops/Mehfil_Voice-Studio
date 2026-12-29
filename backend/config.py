import os
import shutil
import socket
from pathlib import Path
from dotenv import load_dotenv
from pydub import AudioSegment

def is_render_runtime() -> bool:
    return bool(
        (os.environ.get("RENDER") or "").strip().lower() in ("1", "true", "yes")
        or (os.environ.get("RENDER_SERVICE_ID") or "").strip()
    )


def should_force_ipv4(*, os_name: str = "") -> bool:
    force_flag = (os.environ.get("MEHFIL_FORCE_IPV4") or "").strip().lower() in ("1", "true", "yes")
    if force_flag:
        return True
    is_serverless = bool(
        os.environ.get("VERCEL")
        or os.environ.get("VERCEL_ENV")
        or os.environ.get("AWS_LAMBDA_FUNCTION_NAME")
        or is_render_runtime()
    )
    active_os = os_name or os.name
    return active_os == "nt" and not is_serverless


# Force IPv4 resolution ONLY on opt-in (MEHFIL_FORCE_IPV4=1) or local Windows dev
# (never patch socket.getaddrinfo inside Vercel / AWS Lambda Linux containers).
_orig_getaddrinfo = socket.getaddrinfo
def _getaddrinfo_ipv4(host, port, family=0, *args, **kwargs):
    return _orig_getaddrinfo(host, port, socket.AF_INET, *args, **kwargs)
if should_force_ipv4():
    socket.getaddrinfo = _getaddrinfo_ipv4

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
ASSETS_DIR = BASE_DIR / "assets"
BGM_DIR = ASSETS_DIR / "bgm"
IS_READONLY_FS = bool(
    os.environ.get("VERCEL")
    or os.environ.get("AWS_LAMBDA_FUNCTION_NAME")
    or is_render_runtime()
)

if IS_READONLY_FS:
    _WRITABLE_ROOT = Path("/tmp/mehfil_studio")
    EXPORTS_DIR = _WRITABLE_ROOT / "exports"
    DATA_DIR = _WRITABLE_ROOT / "data"
    OUTPUT_STATIC_DIR = _WRITABLE_ROOT / "output"
    VOICES_DIR = _WRITABLE_ROOT / "voices"
    PREVIEWS_DIR = DATA_DIR / "previews"
    for _d in (EXPORTS_DIR, DATA_DIR, OUTPUT_STATIC_DIR, VOICES_DIR, PREVIEWS_DIR):
        _d.mkdir(parents=True, exist_ok=True)
    # Seed read-only bundled data JSONs into writable /tmp/mehfil_studio/data once
    _bundled_data = BASE_DIR / "data"
    if _bundled_data.is_dir():
        for _src in _bundled_data.glob("*.json"):
            _dst = DATA_DIR / _src.name
            if not _dst.exists():
                try:
                    shutil.copy2(_src, _dst)
                except Exception:
                    pass
else:
    EXPORTS_DIR = BASE_DIR / "exports"
    DATA_DIR = BASE_DIR / "data"
    OUTPUT_STATIC_DIR = STATIC_DIR / "output"
    VOICES_DIR = BASE_DIR / "backend" / "voices"
    PREVIEWS_DIR = DATA_DIR / "previews"
    for _d in (STATIC_DIR, ASSETS_DIR, BGM_DIR, EXPORTS_DIR, DATA_DIR, OUTPUT_STATIC_DIR, VOICES_DIR, PREVIEWS_DIR):
        _d.mkdir(parents=True, exist_ok=True)

# Load environment variables (.env.local takes local precedence over .env without overriding OS env)
load_dotenv(BASE_DIR / ".env.local")
load_dotenv(BASE_DIR / ".env")

_FFMPEG_INITIALIZED = False
_FFMPEG_BIN_CACHE = None


# Locate FFmpeg (idempotent after first initialization)
def setup_ffmpeg():
    global _FFMPEG_INITIALIZED, _FFMPEG_BIN_CACHE
    if _FFMPEG_INITIALIZED:
        return _FFMPEG_BIN_CACHE

    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        try:
            import imageio_ffmpeg
            ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            ffmpeg_bin = None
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
        _FFMPEG_BIN_CACHE = ffmpeg_bin
    else:
        _FFMPEG_BIN_CACHE = None
    _FFMPEG_INITIALIZED = True
    return _FFMPEG_BIN_CACHE

FFMPEG_PATH = setup_ffmpeg()

# Default sharp Storyteller voice recommendation & crisp broadcast Voice 1 DSP
DEFAULT_VOICE1_STORYTELLER = "hi-IN-SwaraNeural"
VOICE1_STORYTELLER_DSP_FILTER = (
    "highpass=f=90,"
    "equalizer=f=310:t=q:w=1.2:g=-1.5,"
    "equalizer=f=3400:t=q:w=1.0:g=2.2,"
    "treble=g=1.2:f=8500,"
    "acompressor=threshold=-20dB:ratio=2.3:attack=12:release=110:makeup=1.5dB"
)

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
