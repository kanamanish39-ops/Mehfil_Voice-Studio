import os
import shutil
import socket
import tempfile
from pathlib import Path
from dotenv import load_dotenv
from pydub import AudioSegment

# On Windows, force IPv4 resolution to prevent WinError 64 / connection resets on certain ISPs (e.g. Jio, Airtel)
if os.name == "nt":
    _orig_getaddrinfo = socket.getaddrinfo

    def _getaddrinfo_ipv4(host, port, family=0, *args, **kwargs):
        return _orig_getaddrinfo(host, port, socket.AF_INET, *args, **kwargs)

    socket.getaddrinfo = _getaddrinfo_ipv4

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
ASSETS_DIR = BASE_DIR / "assets"
SEED_DATA_DIR = BASE_DIR / "data"
SEED_VOICES_DIR = BASE_DIR / "backend" / "voices"


def _is_dir_writable(path: Path) -> bool:
    if os.environ.get("VERCEL") or os.environ.get("VERCEL_ENV") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"):
        return False
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def _seed_tree_if_missing(src_dir: Path, dst_dir: Path) -> None:
    if not src_dir.exists():
        return
    dst_dir.mkdir(parents=True, exist_ok=True)
    for src in src_dir.iterdir():
        dst = dst_dir / src.name
        if src.is_file():
            if not dst.exists():
                try:
                    shutil.copy2(src, dst)
                except OSError:
                    pass
        elif src.is_dir():
            _seed_tree_if_missing(src, dst)


IS_READONLY_FS = not _is_dir_writable(BASE_DIR)
if IS_READONLY_FS:
    _RUNTIME_ROOT = Path(tempfile.gettempdir()) / "mehfil_studio_runtime"
    DATA_DIR = _RUNTIME_ROOT / "data"
    EXPORTS_DIR = _RUNTIME_ROOT / "exports"
    OUTPUT_STATIC_DIR = _RUNTIME_ROOT / "static_output"
    VOICES_DIR = _RUNTIME_ROOT / "voices"
    _seed_tree_if_missing(SEED_DATA_DIR, DATA_DIR)
    _seed_tree_if_missing(SEED_VOICES_DIR, VOICES_DIR)
else:
    DATA_DIR = SEED_DATA_DIR
    EXPORTS_DIR = BASE_DIR / "exports"
    OUTPUT_STATIC_DIR = STATIC_DIR / "output"
    VOICES_DIR = SEED_VOICES_DIR

# Ensure writable runtime directories exist
DATA_DIR.mkdir(parents=True, exist_ok=True)
EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_STATIC_DIR.mkdir(parents=True, exist_ok=True)
VOICES_DIR.mkdir(parents=True, exist_ok=True)
if not IS_READONLY_FS:
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)

# Load environment variables (.env.local overrides .env when present)
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR / ".env.local", override=True)


# Locate FFmpeg (system -> Windows WinGet -> imageio-ffmpeg static wheel fallback for serverless)
def setup_ffmpeg():
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin and os.name == "nt":
        potential_paths = [
            Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / "ffmpeg.exe",
            Path(os.environ.get("ProgramFiles", "")) / "ffmpeg" / "bin" / "ffmpeg.exe",
            Path(os.environ.get("USERPROFILE", "")) / "ffmpeg" / "bin" / "ffmpeg.exe",
        ]
        winget_pkgs = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Packages"
        if winget_pkgs.exists():
            for match in winget_pkgs.glob("**/ffmpeg.exe"):
                potential_paths.append(match)

        for p in potential_paths:
            if p.exists():
                ffmpeg_bin = str(p)
                break

    if not ffmpeg_bin:
        try:
            import imageio_ffmpeg
            ffmpeg_bin = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            ffmpeg_bin = None

    if ffmpeg_bin:
        bin_path = Path(ffmpeg_bin)
        # If bundled wheel uses a platform-suffixed filename (e.g., ffmpeg-linux-x86_64-*),
        # expose a standard `ffmpeg` symlink/executable in /tmp so subprocess ["ffmpeg", ...] calls resolve.
        expected_name = "ffmpeg.exe" if os.name == "nt" else "ffmpeg"
        if bin_path.name.lower() != expected_name and bin_path.exists():
            alias_dir = Path(tempfile.gettempdir()) / "mehfil_studio_runtime" / "bin"
            alias_dir.mkdir(parents=True, exist_ok=True)
            alias_bin = alias_dir / expected_name
            if not alias_bin.exists():
                try:
                    alias_bin.symlink_to(bin_path)
                except OSError:
                    try:
                        shutil.copy2(bin_path, alias_bin)
                    except OSError:
                        pass
            if alias_bin.exists():
                try:
                    os.chmod(alias_bin, 0o755)
                except OSError:
                    pass
                ffmpeg_bin = str(alias_bin)

        AudioSegment.converter = ffmpeg_bin
        ffmpeg_dir = str(Path(ffmpeg_bin).parent)
        if ffmpeg_dir not in os.environ.get("PATH", ""):
            os.environ["PATH"] = f"{ffmpeg_dir}{os.pathsep}{os.environ.get('PATH', '')}"

        # Static ffmpeg bundles (e.g. imageio-ffmpeg) omit ffprobe; let pydub decode directly via ffmpeg
        if not shutil.which("ffprobe"):
            try:
                import pydub.audio_segment as _pa
                _orig_mi = _pa.mediainfo_json

                def _safe_mediainfo_json(filepath, read_ahead_limit=-1):
                    try:
                        return _orig_mi(filepath, read_ahead_limit=read_ahead_limit)
                    except FileNotFoundError:
                        return {}

                if not getattr(_pa.mediainfo_json, "_mehfil_safe", False):
                    _safe_mediainfo_json._mehfil_safe = True  # type: ignore[attr-defined]
                    _pa.mediainfo_json = _safe_mediainfo_json
            except Exception:
                pass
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
