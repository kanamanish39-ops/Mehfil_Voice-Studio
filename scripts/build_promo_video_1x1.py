#!/usr/bin/env python3
"""
Mehfil Voice Studio - Local 1080x1080 (1:1) Voiced Promotional Video Builder
=============================================================================
Generates production-ready promo assets inside `static/media/`:
  - static/media/mehfil-promo-1x1.mp4        (1080x1080, yuv420p, AAC, faststart, < 3.2 MB)
  - static/media/mehfil-promo-1x1-poster.jpg (1080x1080 cover poster, < 75 KB)
  - static/media/mehfil-promo-1x1.vtt        (synced WEBVTT accessibility captions)
  - static/media/mehfil-promo-1x1-meta.json  (width, height, duration_seconds, duration_iso)

Note: Standalone local build script ONLY — never imported by main.py or serverless runtime.
Uses local headless Chromium (HarfBuzz Devanagari shaping) + edge-tts + FFmpeg/ffprobe.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import html as _html
import json
import math
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import aiohttp
import edge_tts
import numpy as np
from PIL import Image

ROOT_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT_DIR / "static"
MEDIA_DIR = STATIC_DIR / "media"
BGM_DIR = ROOT_DIR / "assets" / "bgm"

VIDEO_WIDTH = 1080
VIDEO_HEIGHT = 1080
VIDEO_FPS = 24
AUDIO_SAMPLE_RATE = 44100
MAX_MP4_BYTES = int(3.2 * 1024 * 1024) - 1024  # Strictly < 3.2 MB (3,354,419 bytes)
MAX_POSTER_BYTES = 75 * 1024 - 512             # Strictly < 75 KB


def _find_tool(name: str, env_key: str) -> str:
    env_val = (os.environ.get(env_key) or "").strip()
    if env_val and Path(env_val).is_file():
        return env_val
    found = shutil.which(name)
    if found:
        return found
    raise FileNotFoundError(f"Required CLI tool '{name}' not found on PATH.")


def _find_browser() -> str:
    candidates = [
        os.environ.get("MEHFIL_PROMO_BROWSER") or "",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        shutil.which("chrome") or "",
        shutil.which("google-chrome") or "",
        shutil.which("msedge") or "",
        shutil.which("chromium") or "",
    ]
    for cand in candidates:
        if cand and Path(cand).is_file():
            return cand
    raise FileNotFoundError("Headless Chrome/Edge binary not found for Devanagari typography rendering.")


def _run(cmd: List[str], *, check: bool = True) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(cmd, check=check, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def _ffprobe_duration(ffprobe_bin: str, media_path: Path) -> float:
    out = subprocess.check_output(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(media_path),
        ],
        text=True,
    )
    return max(0.05, float(out.strip()))


async def _synth_edge_tts(
    *,
    text: str,
    voice: str,
    rate: str,
    pitch: str,
    out_mp3: Path,
    fallback_voice: Optional[str] = None,
) -> None:
    voices_to_try = [voice] + ([fallback_voice] if fallback_voice else [])
    last_err: Optional[Exception] = None
    for idx, v in enumerate(voices_to_try):
        for attempt in range(1, 4):
            connector = aiohttp.TCPConnector(family=socket.AF_INET)
            try:
                comm = edge_tts.Communicate(
                    text=text,
                    voice=v,
                    rate=rate,
                    pitch=pitch,
                    connector=connector,
                )
                await comm.save(str(out_mp3))
                if out_mp3.is_file() and out_mp3.stat().st_size > 256:
                    return
            except Exception as exc:
                last_err = exc
                if attempt < 3:
                    await asyncio.sleep(0.8 * attempt)
                    continue
            finally:
                await connector.close()
        if idx + 1 < len(voices_to_try):
            await asyncio.sleep(0.5)
    raise RuntimeError(f"edge-tts failed for voice(s) {voices_to_try}: {last_err}")


def _to_wav_44k(ffmpeg_bin: str, src: Path, dst_wav: Path, *, trim_silence: bool = True) -> None:
    vf_audio = (
        "silenceremove=start_periods=1:start_duration=0.02:start_threshold=-52dB,"
        "areverse,silenceremove=start_periods=1:start_duration=0.02:start_threshold=-52dB,areverse,"
        "loudnorm=I=-16:TP=-1.5:LRA=8"
        if trim_silence
        else "loudnorm=I=-16:TP=-1.5:LRA=8"
    )
    _run([
        ffmpeg_bin,
        "-y",
        "-i",
        str(src),
        "-af",
        vf_audio,
        "-ar",
        str(AUDIO_SAMPLE_RATE),
        "-ac",
        "2",
        "-sample_fmt",
        "s16",
        str(dst_wav),
    ])


def _read_wav_int16(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        assert wf.getframerate() == AUDIO_SAMPLE_RATE
        assert wf.getnchannels() == 2
        raw = wf.readframes(wf.getnframes())
    arr = np.frombuffer(raw, dtype=np.int16).reshape(-1, 2).astype(np.float32) / 32768.0
    return arr


def _write_wav_int16(path: Path, samples: np.ndarray) -> None:
    clipped = np.clip(samples, -0.999, 0.999)
    pcm = (clipped * 32767.0).astype(np.int16).tobytes()
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(AUDIO_SAMPLE_RATE)
        wf.writeframes(pcm)


def _silence_samples(seconds: float) -> np.ndarray:
    n = max(1, int(round(seconds * AUDIO_SAMPLE_RATE)))
    return np.zeros((n, 2), dtype=np.float32)


def _make_radio_static_transition(seconds: float = 0.35) -> np.ndarray:
    rng = np.random.default_rng(78)
    n = max(1, int(round(seconds * AUDIO_SAMPLE_RATE)))
    t = np.linspace(0.0, seconds, n, endpoint=False, dtype=np.float32)

    # Crisp mechanical radio relay click in the opening 28ms + warm vinyl crackle/band sweep
    click_env = np.exp(-t / 0.012)
    click = np.sin(2.0 * math.pi * 185.0 * t) * 0.42 * click_env
    click += np.sin(2.0 * math.pi * 920.0 * t) * 0.25 * np.exp(-t / 0.005)

    noise = rng.normal(0.0, 1.0, n).astype(np.float32)
    # Soft warm low-pass running average (vintage AM sweep texture)
    kernel = np.ones(14, dtype=np.float32) / 14.0
    warm_static = np.convolve(noise, kernel, mode="same")
    sweep_env = np.sin(math.pi * np.clip(t / seconds, 0.0, 1.0)) ** 0.75
    mono = (click + warm_static * 0.16 * sweep_env) * 0.85
    # Gentle fade-in and fade-out
    fade = min(n // 8, int(0.025 * AUDIO_SAMPLE_RATE))
    if fade > 0:
        mono[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)
        mono[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32)
    return np.stack([mono, mono], axis=1)


def _generate_warm_tanpura_pad(seconds: float) -> np.ndarray:
    n = max(1, int(round(seconds * AUDIO_SAMPLE_RATE)))
    t = np.linspace(0.0, seconds, n, endpoint=False, dtype=np.float32)
    # Classic D# / Sa-Pa-Sa meditative tanpura harmonic bed
    sa = 155.56
    pa = sa * 1.5
    drone = (
        0.46 * np.sin(2.0 * math.pi * sa * t)
        + 0.22 * np.sin(2.0 * math.pi * pa * t + 0.4)
        + 0.18 * np.sin(2.0 * math.pi * (sa * 2.0) * t + 0.9)
        + 0.10 * np.sin(2.0 * math.pi * (sa * 0.5) * t)
    )
    swell = 0.75 + 0.25 * np.sin(2.0 * math.pi * 0.18 * t)
    mono = (drone * swell).astype(np.float32)
    return np.stack([mono, mono * 0.97], axis=1)


def _format_vtt_ts(sec: float) -> str:
    ms_total = max(0, int(round(sec * 1000)))
    hrs = ms_total // 3600000
    rem = ms_total % 3600000
    mins = rem // 60000
    rem %= 60000
    secs = rem // 1000
    ms = rem % 1000
    return f"{hrs:02d}:{mins:02d}:{secs:02d}.{ms:03d}"


def _b64_uri(path: Path, mime: str) -> str:
    data = path.read_bytes()
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def _build_stage_html(
    *,
    timeline: Dict[str, Any],
    parchment_uri: str,
    logo_uri: str,
) -> str:
    tl_json = json.dumps(timeline, ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="hi">
<head>
<meta charset="UTF-8">
<style>
  @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Playfair+Display:ital,wght@0,600;0,700;1,600;1,700&family=Tiro+Devanagari+Hindi:ital@0;1&family=Noto+Serif+Devanagari:wght@500;600;700&display=swap');
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 1080px;
    height: 1080px;
    overflow: hidden;
    background: #EFE0C2;
    font-family: "Inter", "Nirmala UI", system-ui, sans-serif;
    color: #2B1B11;
    -webkit-font-smoothing: antialiased;
  }}
  .stage {{
    position: relative;
    width: 1080px;
    height: 1080px;
    overflow: hidden;
  }}
  .scene {{
    position: absolute;
    inset: 0;
    opacity: 0;
    will-change: opacity, transform;
  }}
  .parchment-bg {{
    position: absolute;
    inset: -24px;
    background-image: url("{parchment_uri}");
    background-size: cover;
    background-position: center center;
    filter: saturate(1.03);
    transform-origin: center center;
  }}
  .parchment-veil {{
    position: absolute;
    inset: 0;
    background:
      radial-gradient(circle at 50% 42%, rgba(255, 250, 238, 0.30) 0%, rgba(239, 224, 194, 0.54) 68%, rgba(76, 42, 18, 0.28) 100%);
  }}
  .parchment-frame {{
    position: absolute;
    inset: 42px;
    border-radius: 34px;
    background: rgba(252, 247, 236, 0.90);
    border: 2px solid rgba(196, 155, 100, 0.78);
    box-shadow: 0 24px 64px rgba(56, 30, 12, 0.16), inset 0 1px 0 rgba(255, 253, 248, 0.9);
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    padding: 54px 58px 146px;
  }}

  /* Scene 1: Sterile Generic AI Contrast */
  .s1-bg {{
    background: #F6F8FB;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    padding: 72px 72px 160px;
  }}
  .s1-card {{
    width: 100%;
    background: #FFFFFF;
    border: 2px solid #D5DEE9;
    border-radius: 26px;
    padding: 46px 48px;
    box-shadow: 0 16px 40px rgba(15, 23, 42, 0.06);
  }}
  .s1-badge {{
    display: inline-flex;
    align-items: center;
    gap: 10px;
    padding: 10px 22px;
    border-radius: 999px;
    background: #FEE2E2;
    border: 1.5px solid #FCA5A5;
    color: #991B1B;
    font-size: 24px;
    font-weight: 700;
    letter-spacing: 0.02em;
    margin-bottom: 28px;
  }}
  .s1-quote {{
    font-size: 42px;
    line-height: 1.52;
    color: #1E293B;
    font-family: "Tiro Devanagari Hindi", "Noto Serif Devanagari", "Nirmala UI", sans-serif;
    margin-bottom: 30px;
  }}
  .s1-wrong {{
    display: inline-block;
    padding: 2px 14px;
    border-radius: 10px;
    background: #FEE2E2;
    color: #B91C1C;
    font-weight: 800;
    text-decoration: line-through;
    text-decoration-thickness: 3px;
  }}
  .s1-flat-note {{
    font-size: 22px;
    color: #64748B;
    margin-bottom: 26px;
  }}
  .jagged-wave {{
    width: 100%;
    height: 112px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
    padding: 14px 18px;
    border-radius: 14px;
    background: #F1F5F9;
    border: 1px solid #CBD5E1;
  }}
  .jagged-bar {{
    flex: 1;
    background: #2563EB;
    border-radius: 3px;
    min-height: 8px;
  }}
  .static-flash {{
    position: absolute;
    inset: 0;
    background: repeating-linear-gradient(
      0deg,
      rgba(255, 248, 232, 0.85) 0px,
      rgba(174, 114, 40, 0.35) 3px,
      rgba(43, 27, 17, 0.72) 6px
    );
    opacity: 0;
    pointer-events: none;
    z-index: 40;
  }}

  /* Scene 2: Purana Kagaz Poetic Reveal + Live Waveform */
  .eyebrow-pill {{
    display: inline-flex;
    align-items: center;
    gap: 10px;
    align-self: flex-start;
    padding: 10px 24px;
    border-radius: 999px;
    background: rgba(154, 52, 18, 0.11);
    border: 1.5px solid rgba(154, 52, 18, 0.36);
    color: #6D260C;
    font-size: 21px;
    font-weight: 800;
    letter-spacing: 0.11em;
    text-transform: uppercase;
  }}
  .s2-couplet-box {{
    margin-block: auto;
    padding-block: 12px;
  }}
  .s2-intro-chip {{
    font-family: "Playfair Display", Georgia, serif;
    font-style: italic;
    font-variant-numeric: lining-nums;
    font-size: 28px;
    color: #785D46;
    margin-bottom: 24px;
  }}
  .s2-line {{
    font-family: "Tiro Devanagari Hindi", "Noto Serif Devanagari", "Nirmala UI", serif;
    font-size: 54px;
    line-height: 1.55;
    font-weight: 700;
    color: #2B1B11;
    margin-bottom: 20px;
    transition: none;
  }}
  .nuqta-accent {{
    color: #9A3412;
    border-bottom: 3px solid rgba(154, 52, 18, 0.55);
  }}
  .s2-wave-wrap {{
    display: flex;
    align-items: center;
    gap: 20px;
    padding: 18px 24px;
    border-radius: 20px;
    background: rgba(246, 234, 212, 0.88);
    border: 1.5px solid rgba(196, 155, 100, 0.72);
  }}
  .s2-mini-logo {{
    width: 58px;
    height: 58px;
    border-radius: 999px;
    border: 2px solid #AE7228;
    object-fit: cover;
    flex-shrink: 0;
  }}
  .gold-wave {{
    flex: 1;
    height: 74px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
  }}
  .gold-bar {{
    flex: 1;
    border-radius: 999px;
    background: linear-gradient(180deg, #D97706 0%, #9A3412 100%);
    min-height: 8px;
  }}

  /* Scene 3: Authentic /studio Preview */
  .studio-mock {{
    width: 100%;
    background: #FAF1DF;
    border: 2px solid #C49B63;
    border-radius: 26px;
    overflow: hidden;
    box-shadow: 0 18px 46px rgba(68, 40, 16, 0.12);
    margin-block: auto;
  }}
  .studio-mock-hdr {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 18px 26px;
    background: rgba(246, 234, 212, 0.95);
    border-bottom: 1.5px solid rgba(196, 155, 100, 0.65);
  }}
  .studio-mock-brand {{
    display: flex;
    align-items: center;
    gap: 14px;
  }}
  .studio-mock-brand img {{
    width: 44px;
    height: 44px;
    border-radius: 999px;
    border: 1.5px solid #C49B63;
  }}
  .studio-mock-title {{
    font-family: "Playfair Display", Georgia, serif;
    font-style: italic;
    font-weight: 700;
    font-size: 25px;
    color: #2B1B11;
  }}
  .studio-mock-tabs {{
    display: flex;
    gap: 20px;
    font-family: "Playfair Display", Georgia, serif;
    font-size: 21px;
    font-weight: 700;
    color: #4C3525;
  }}
  .studio-mock-tab-active {{
    color: #9A3412;
    border-bottom: 3px solid #9A3412;
    padding-bottom: 4px;
  }}
  .studio-mock-body {{
    padding: 28px;
    display: flex;
    flex-direction: column;
    gap: 22px;
  }}
  .mock-controls-row {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 18px;
  }}
  .mock-box {{
    background: #FFFDF8;
    border: 1.5px solid rgba(196, 155, 100, 0.72);
    border-radius: 18px;
    padding: 16px 18px;
  }}
  .mock-micro {{
    font-size: 15px;
    font-weight: 800;
    letter-spacing: 0.1em;
    color: #785D46;
    margin-bottom: 10px;
  }}
  .mock-pills {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 8px;
    background: #F4E6CC;
    padding: 5px;
    border-radius: 12px;
  }}
  .mock-pill {{
    text-align: center;
    padding: 10px 8px;
    border-radius: 9px;
    font-size: 18px;
    font-weight: 700;
    color: #4C3525;
  }}
  .mock-pill-on {{
    background: #9A3412;
    color: #FFFDF8;
    box-shadow: 0 3px 8px rgba(124, 45, 18, 0.25);
  }}
  .mock-badge-row {{
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
  }}
  .mock-badge {{
    padding: 10px 18px;
    border-radius: 999px;
    background: rgba(154, 52, 18, 0.10);
    border: 1.5px solid rgba(196, 155, 100, 0.72);
    color: #6D260C;
    font-size: 19px;
    font-weight: 700;
  }}
  .mock-cta {{
    align-self: flex-start;
    padding: 15px 30px;
    border-radius: 14px;
    background: linear-gradient(180deg, #9A3412 0%, #7C2D12 100%);
    color: #FFFDF8;
    font-size: 22px;
    font-weight: 700;
    box-shadow: 0 6px 18px rgba(124, 45, 18, 0.28);
  }}

  /* Scene 4: 3 Themes + Exports & PWA */
  .themes-grid {{
    display: grid;
    grid-template-columns: repeat(3, 1fr);
    gap: 18px;
    margin-block: auto;
  }}
  .theme-swatch {{
    border-radius: 22px;
    padding: 26px 20px;
    min-height: 290px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    box-shadow: 0 12px 28px rgba(43, 27, 17, 0.15);
  }}
  .theme-parchment {{ background: #FAF1DF; color: #2B1B11; border: 2px solid #C49B63; }}
  .theme-twilight {{ background: #1A2030; color: #F5EFE6; border: 2px solid rgba(148,163,184,0.45); }}
  .theme-akashvani {{ background: #241610; color: #FBF3E4; border: 2px solid rgba(217,119,6,0.55); }}
  .theme-name {{
    font-family: "Playfair Display", Georgia, serif;
    font-size: 28px;
    font-weight: 700;
  }}
  .theme-sample {{
    font-family: "Tiro Devanagari Hindi", "Nirmala UI", serif;
    font-size: 24px;
    line-height: 1.5;
    opacity: 0.92;
  }}
  .theme-dot {{
    width: 44px;
    height: 10px;
    border-radius: 999px;
  }}
  .s4-footer-pill {{
    align-self: center;
    padding: 14px 28px;
    border-radius: 999px;
    background: #FFFDF8;
    border: 1.5px solid #C49B63;
    font-size: 22px;
    font-weight: 700;
    color: #2B1B11;
  }}

  /* Scene 5: Final Emblem & URL CTA */
  .s5-center {{
    margin-block: auto;
    display: flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
    gap: 20px;
  }}
  .s5-emblem {{
    width: 210px;
    height: 210px;
    border-radius: 999px;
    border: 5px solid #C49B63;
    box-shadow: 0 0 0 12px rgba(174, 114, 40, 0.14), 0 22px 54px rgba(124, 45, 18, 0.28);
    object-fit: cover;
  }}
  .s5-title {{
    font-family: "Playfair Display", Georgia, serif;
    font-style: italic;
    font-weight: 700;
    font-size: 64px;
    color: #2B1B11;
    line-height: 1.1;
  }}
  .s5-sub {{
    font-size: 27px;
    font-weight: 600;
    color: #4C3525;
  }}
  .s5-url-pill {{
    padding: 16px 38px;
    border-radius: 999px;
    background: linear-gradient(180deg, #9A3412 0%, #7C2D12 100%);
    color: #FFFDF8;
    font-size: 31px;
    font-weight: 800;
    letter-spacing: 0.01em;
    box-shadow: 0 10px 28px rgba(124, 45, 18, 0.34);
  }}
  .s5-handle {{
    font-size: 24px;
    font-weight: 700;
    color: #6D260C;
  }}

  /* Baked-in Tasteful Lower-Third Subtitles (Safe Margins) */
  .subtitle-bar {{
    position: absolute;
    left: 64px;
    right: 64px;
    bottom: 58px;
    z-index: 50;
    display: flex;
    justify-content: center;
    pointer-events: none;
  }}
  .subtitle-pill {{
    background: rgba(43, 27, 17, 0.90);
    color: #FFFDF8;
    border: 1.5px solid rgba(196, 155, 100, 0.72);
    border-radius: 18px;
    padding: 14px 26px;
    font-family: "Tiro Devanagari Hindi", "Inter", "Nirmala UI", sans-serif;
    font-size: 26px;
    line-height: 1.38;
    font-weight: 600;
    text-align: center;
    max-width: 920px;
    box-shadow: 0 10px 28px rgba(15, 8, 4, 0.28);
  }}
</style>
</head>
<body>
<div class="stage">
  <!-- SCENE 1: Generic AI Voice Contrast -->
  <div class="scene s1-bg" id="scene1">
    <div class="s1-card">
      <div class="s1-badge">Generic AI Voice ❌</div>
      <div class="s1-quote">
        "Meri khamoshi ko <span class="s1-wrong">सजा ❌</span> mat samajhna kuch lafz sirf mehfil mein khulte hain"
      </div>
      <div class="s1-flat-note">24% rushed tempo &middot; zero nuqta nuance &middot; zero poetic breath</div>
      <div class="jagged-wave" id="jaggedWave"></div>
    </div>
  </div>
  <div class="static-flash" id="staticFlash"></div>

  <!-- SCENE 2: Purana Kagaz Poetic Reveal -->
  <div class="scene" id="scene2">
    <div class="parchment-bg" id="bg2"></div>
    <div class="parchment-veil"></div>
    <div class="parchment-frame">
      <div class="eyebrow-pill">THEHRAAV &amp; NUQTA</div>
      <div class="s2-couplet-box">
        <div class="s2-intro-chip" id="s2IntroHint">शायरी ऐसे नहीं&hellip; ठहराव के साथ पढ़ी जाती है।</div>
        <div class="s2-line" id="s2Line1">
          मेरी <span class="nuqta-accent">ख़ा</span>मोशी को <span class="nuqta-accent">सज़ा</span> मत समझना,
        </div>
        <div class="s2-line" id="s2Line2">
          कुछ <span class="nuqta-accent">लफ़्ज़</span> <span class="nuqta-accent">सिर्फ़</span> मेह<span class="nuqta-accent">फ़ि</span>ल में ही खुलते हैं।
        </div>
      </div>
      <div class="s2-wave-wrap">
        <img src="{logo_uri}" alt="" class="s2-mini-logo">
        <div class="gold-wave" id="goldWave"></div>
      </div>
    </div>
  </div>

  <!-- SCENE 3: Authentic /studio Controls Preview -->
  <div class="scene" id="scene3">
    <div class="parchment-bg" id="bg3"></div>
    <div class="parchment-veil"></div>
    <div class="parchment-frame">
      <div class="eyebrow-pill">MEHFIL VOICE STUDIO · V2V</div>
      <div class="studio-mock">
        <div class="studio-mock-hdr">
          <div class="studio-mock-brand">
            <img src="{logo_uri}" alt="">
            <div class="studio-mock-title">Mehfil Voice Studio</div>
          </div>
          <div class="studio-mock-tabs">
            <span class="studio-mock-tab-active">Studio</span>
            <span>Saved</span>
            <span>Guides</span>
          </div>
        </div>
        <div class="studio-mock-body">
          <div class="mock-controls-row">
            <div class="mock-box">
              <div class="mock-micro">ENGINE</div>
              <div class="mock-pills">
                <div class="mock-pill mock-pill-on" id="mockAutoPill">Auto · AI</div>
                <div class="mock-pill" id="mockManualPill">Manual · Free</div>
              </div>
            </div>
            <div class="mock-box">
              <div class="mock-micro">FORMAT</div>
              <div class="mock-pills">
                <div class="mock-pill mock-pill-on" id="mockPoemPill">Poem</div>
                <div class="mock-pill" id="mockStoryPill">Story</div>
              </div>
            </div>
          </div>
          <div class="mock-badge-row">
            <span class="mock-badge">720+ Nuqta &amp; Talaffuz Rules</span>
            <span class="mock-badge">Hindi · Urdu · Hinglish</span>
          </div>
          <div class="mock-cta">🎙️ Give Voice to Verse</div>
        </div>
      </div>
      <div class="s2-intro-chip" style="margin-bottom:0;font-size:24px;">Authentic diction rules + Studio AI or <span style="font-family:Inter,sans-serif;font-style:normal;font-weight:700;">$0</span> Edge-TTS</div>
    </div>
  </div>

  <!-- SCENE 4: 3 Themes & Multi-Format Exports -->
  <div class="scene" id="scene4">
    <div class="parchment-bg" id="bg4"></div>
    <div class="parchment-veil"></div>
    <div class="parchment-frame">
      <div class="eyebrow-pill">THREE STUDIO THEMES · CROSS-OS PWA</div>
      <div class="themes-grid">
        <div class="theme-swatch theme-parchment" id="swatch1">
          <div class="theme-name">Purana Kagaz</div>
          <div class="theme-sample">शायरी को मिले असली ठहराव।</div>
          <div class="theme-dot" style="background:#9A3412;"></div>
        </div>
        <div class="theme-swatch theme-twilight" id="swatch2">
          <div class="theme-name">Twilight</div>
          <div class="theme-sample">रात की महफ़िल, नीला सुकून।</div>
          <div class="theme-dot" style="background:#60A5FA;"></div>
        </div>
        <div class="theme-swatch theme-akashvani" id="swatch3">
          <div class="theme-name">Akashvani '78</div>
          <div class="theme-sample">पुरानी रेडियो की गर्माहट।</div>
          <div class="theme-dot" style="background:#F59E0B;"></div>
        </div>
      </div>
      <div class="s4-footer-pill">MP3 · Reels · Shorts · Installable Cross-OS PWA</div>
    </div>
  </div>

  <!-- SCENE 5: Closing CTA -->
  <div class="scene" id="scene5">
    <div class="parchment-bg" id="bg5"></div>
    <div class="parchment-veil"></div>
    <div class="parchment-frame" style="padding-top:46px;">
      <div class="s5-center">
        <img src="{logo_uri}" alt="" class="s5-emblem" id="s5Emblem">
        <div class="s5-title">Mehfil Voice Studio</div>
        <div class="s5-sub">Start Free Forever &middot; Encrypted BYOK</div>
        <div class="s5-url-pill">mehfilvoicestudio.com</div>
        <div class="s5-handle">@mehfilvoicestudio</div>
      </div>
    </div>
  </div>

  <!-- Persistent Lower-Third Subtitle Pill -->
  <div class="subtitle-bar">
    <div class="subtitle-pill" id="subtitlePill"></div>
  </div>
</div>

<script>
const TL = {tl_json};
const JAGGED_COUNT = 38;
const GOLD_COUNT = 36;
const jaggedWrap = document.getElementById("jaggedWave");
const goldWrap = document.getElementById("goldWave");
for (let i = 0; i < JAGGED_COUNT; i++) {{
  const d = document.createElement("div");
  d.className = "jagged-bar";
  jaggedWrap.appendChild(d);
}}
for (let i = 0; i < GOLD_COUNT; i++) {{
  const d = document.createElement("div");
  d.className = "gold-bar";
  goldWrap.appendChild(d);
}}
const jaggedBars = [...jaggedWrap.children];
const goldBars = [...goldWrap.children];

function clamp01(v) {{ return v < 0 ? 0 : (v > 1 ? 1 : v); }}
function smoothstep(a, b, x) {{
  const t = clamp01((x - a) / Math.max(0.001, b - a));
  return t * t * (3 - 2 * t);
}}

window.__renderFrame = function(t, amp) {{
  const fade = 0.35;
  const s1End = TL.s1_end;
  const s2Start = TL.s2_start;
  const s2End = TL.s2_end;
  const s3End = TL.s3_end;
  const s4End = TL.s4_end;

  // Scene opacities with smooth 0.35s cross-dissolves
  const o1 = t < s2Start ? 1.0 - smoothstep(s1End - 0.08, s2Start, t) : 0;
  const o2 = t >= (s1End - 0.08) && t <= (s2End + fade)
    ? smoothstep(s1End - 0.05, s2Start + 0.25, t) * (1.0 - smoothstep(s2End - fade * 0.5, s2End + fade * 0.5, t))
    : 0;
  const o3 = t >= (s2End - fade) && t <= (s3End + fade)
    ? smoothstep(s2End - fade * 0.5, s2End + fade * 0.5, t) * (1.0 - smoothstep(s3End - fade * 0.5, s3End + fade * 0.5, t))
    : 0;
  const o4 = t >= (s3End - fade) && t <= (s4End + fade)
    ? smoothstep(s3End - fade * 0.5, s3End + fade * 0.5, t) * (1.0 - smoothstep(s4End - fade * 0.5, s4End + fade * 0.5, t))
    : 0;
  const o5 = t >= (s4End - fade) ? smoothstep(s4End - fade * 0.5, s4End + fade * 0.5, t) : 0;

  document.getElementById("scene1").style.opacity = o1.toFixed(3);
  document.getElementById("scene2").style.opacity = o2.toFixed(3);
  document.getElementById("scene3").style.opacity = o3.toFixed(3);
  document.getElementById("scene4").style.opacity = o4.toFixed(3);
  document.getElementById("scene5").style.opacity = o5.toFixed(3);

  // Vintage static sweep strictly during transition cut
  const flashOp = (t >= TL.click_start && t <= TL.s2_start)
    ? Math.sin(Math.PI * clamp01((t - TL.click_start) / Math.max(0.05, TL.s2_start - TL.click_start))) * 0.85
    : 0;
  document.getElementById("staticFlash").style.opacity = flashOp.toFixed(3);

  // Subtle Ken Burns motion on Purana Kagaz background (0.8% gentle drift)
  const kb = 1.0 + 0.012 * (t / Math.max(1.0, TL.total_duration));
  for (const bgId of ["bg2", "bg3", "bg4", "bg5"]) {{
    document.getElementById(bgId).style.transform = `scale(${{kb.toFixed(4)}})`;
  }}

  // Jagged waveform bars in Scene 1
  if (o1 > 0.01) {{
    jaggedBars.forEach((b, idx) => {{
      const h = 14 + Math.abs(Math.sin(t * 22.0 + idx * 1.47)) * (26 + amp * 52);
      b.style.height = `${{h.toFixed(1)}}px`;
    }});
  }}

  // Scene 2 couplet progressive line reveal + audio-reactive golden bars
  if (o2 > 0.01) {{
    const l1Vis = smoothstep(TL.couplet_line1_start - 0.15, TL.couplet_line1_start + 0.35, t);
    const l2Vis = smoothstep(TL.couplet_line2_start - 0.15, TL.couplet_line2_start + 0.35, t);
    const l1El = document.getElementById("s2Line1");
    const l2El = document.getElementById("s2Line2");
    l1El.style.opacity = (0.28 + 0.72 * l1Vis).toFixed(3);
    l1El.style.transform = `translateY(${{((1 - l1Vis) * 10).toFixed(1)}}px)`;
    l2El.style.opacity = (0.22 + 0.78 * l2Vis).toFixed(3);
    l2El.style.transform = `translateY(${{((1 - l2Vis) * 10).toFixed(1)}}px)`;

    goldBars.forEach((b, idx) => {{
      const centerWeight = 1.0 - Math.abs((idx / (GOLD_COUNT - 1)) * 2.0 - 1.0) * 0.42;
      const harmonic = 0.45 + 0.55 * Math.abs(Math.sin(t * 15.0 + idx * 0.85));
      const h = 10 + (amp * 58 * centerWeight * harmonic) + Math.abs(Math.sin(t * 4.5 + idx * 0.7)) * 8;
      b.style.height = `${{Math.min(70, h).toFixed(1)}}px`;
    }});
  }}

  // Scene 3 subtle Engine toggle highlight shift midway through Scene 3
  if (o3 > 0.01) {{
    const showManual = t > ((s2End + s3End) * 0.52);
    document.getElementById("mockAutoPill").className = "mock-pill" + (showManual ? "" : " mock-pill-on");
    document.getElementById("mockManualPill").className = "mock-pill" + (showManual ? " mock-pill-on" : "");
  }}

  // Scene 4 subtle upward float settle across 3 theme cards
  if (o4 > 0.01) {{
    const p4 = clamp01((t - s3End) / Math.max(0.2, s4End - s3End));
    ["swatch1", "swatch2", "swatch3"].forEach((id, idx) => {{
      const step = smoothstep(idx * 0.08, idx * 0.08 + 0.18, p4);
      document.getElementById(id).style.transform = `translateY(${{((1 - step) * 14).toFixed(1)}}px)`;
    }});
  }}

  // Scene 5 subtle emblem glow scale
  if (o5 > 0.01) {{
    const pulse = 1.0 + 0.025 * Math.sin((t - s4End) * 2.4);
    document.getElementById("s5Emblem").style.transform = `scale(${{pulse.toFixed(4)}})`;
  }}

  // Exact timed subtitle cue
  let subText = "";
  for (const cue of TL.cues) {{
    if (t >= cue.start && t < cue.end) {{
      subText = cue.text;
      break;
    }}
  }}
  const subPill = document.getElementById("subtitlePill");
  subPill.style.display = subText ? "block" : "none";
  if (subText) subPill.textContent = subText;
}};
window.__renderFrame(0, 0.2);
</script>
</body>
</html>
"""


def _build_poster_html(*, duration_label: str, parchment_uri: str, logo_uri: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="hi">
<head>
<meta charset="UTF-8">
<style>
  @import url('https://fonts.googleapis.com/css2?family=Inter:wght@600;700;800&family=Playfair+Display:ital,wght@0,700;1,700&family=Tiro+Devanagari+Hindi:wght@700&display=swap');
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 1080px;
    height: 1080px;
    overflow: hidden;
    background: #EFE0C2;
    font-family: "Inter", "Nirmala UI", system-ui, sans-serif;
    color: #2B1B11;
  }}
  .poster {{
    position: relative;
    width: 1080px;
    height: 1080px;
    background-image: url("{parchment_uri}");
    background-size: cover;
    background-position: center;
    padding: 46px;
    display: flex;
  }}
  .poster::before {{
    content: "";
    position: absolute;
    inset: 0;
    background: radial-gradient(circle at 50% 45%, rgba(252, 247, 236, 0.28), rgba(239, 224, 194, 0.56));
  }}
  .card {{
    position: relative;
    z-index: 1;
    width: 100%;
    height: 100%;
    border-radius: 34px;
    background: rgba(252, 247, 236, 0.88);
    border: 2px solid rgba(196, 155, 100, 0.82);
    padding: 50px 56px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
  }}
  .top-row {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 20px;
  }}
  .brand-row {{
    display: flex;
    align-items: center;
    gap: 18px;
  }}
  .brand-row img {{
    width: 72px;
    height: 72px;
    border-radius: 999px;
    border: 2.5px solid #C49B63;
  }}
  .brand-name {{
    font-family: "Playfair Display", Georgia, serif;
    font-style: italic;
    font-weight: 700;
    font-size: 32px;
    color: #2B1B11;
  }}
  .sound-pill {{
    padding: 12px 24px;
    border-radius: 999px;
    background: rgba(154, 52, 18, 0.12);
    border: 1.5px solid rgba(154, 52, 18, 0.48);
    color: #6D260C;
    font-size: 22px;
    font-weight: 800;
    letter-spacing: 0.06em;
  }}
  /* Leave wide breathing room in exact center for HTML play button overlay */
  .center-safe-spacer {{
    flex: 1;
    display: flex;
    align-items: flex-start;
    justify-content: center;
    padding-top: 38px;
  }}
  .hook-pill {{
    padding: 10px 26px;
    border-radius: 999px;
    background: #FFFDF8;
    border: 1.5px solid #C49B63;
    font-size: 22px;
    font-weight: 700;
    color: #785D46;
  }}
  .bottom-block {{
    text-align: center;
    display: flex;
    flex-direction: column;
    gap: 14px;
  }}
  .poster-couplet {{
    font-family: "Tiro Devanagari Hindi", "Nirmala UI", serif;
    font-size: 46px;
    font-weight: 700;
    line-height: 1.45;
    color: #2B1B11;
  }}
  .poster-couplet em {{
    font-style: normal;
    color: #9A3412;
  }}
  .poster-sub {{
    font-size: 24px;
    font-weight: 600;
    color: #4C3525;
  }}
</style>
</head>
<body>
<div class="poster">
  <div class="card">
    <div class="top-row">
      <div class="brand-row">
        <img src="{logo_uri}" alt="">
        <div class="brand-name">Mehfil Voice Studio</div>
      </div>
      <div class="sound-pill">{_html.escape(duration_label)} &middot; WITH SOUND</div>
    </div>

    <div class="center-safe-spacer">
      <div class="hook-pill">Generic AI ❌ vs. Mehfil Nuqta &amp; Thehraav ✨</div>
    </div>

    <div class="bottom-block">
      <div class="poster-couplet">&ldquo;मेरी <em>ख़ा</em>मोशी को <em>सज़ा</em> मत समझना&rdquo;</div>
      <div class="poster-sub">Hindi · Urdu · Hinglish · Real Poetic Cadence</div>
    </div>
  </div>
</div>
</body>
</html>
"""


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


async def _cdp_call(ws: aiohttp.ClientWebSocketResponse, msg_id: int, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    await ws.send_json({"id": msg_id, "method": method, "params": params or {}})
    while True:
        msg = await ws.receive()
        if msg.type == aiohttp.WSMsgType.TEXT:
            data = json.loads(msg.data)
            if data.get("id") == msg_id:
                if "error" in data:
                    raise RuntimeError(f"CDP error for {method}: {data['error']}")
                return data.get("result") or {}
        elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
            raise RuntimeError("Chrome CDP websocket closed unexpectedly.")


async def _render_frames_with_chrome(
    *,
    browser_bin: str,
    stage_html: Path,
    poster_html: Path,
    timeline: Dict[str, Any],
    frame_rms: List[float],
    ffmpeg_bin: str,
    video_only_mp4: Path,
    poster_raw_png: Path,
    crf: int,
) -> None:
    port = _pick_free_port()
    user_data_dir = stage_html.parent / "chrome_profile"
    user_data_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(
        [
            browser_bin,
            "--headless=new",
            f"--remote-debugging-port={port}",
            f"--user-data-dir={user_data_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-gpu-sandbox",
            f"--window-size={VIDEO_WIDTH},{VIDEO_HEIGHT}",
            "--force-device-scale-factor=1",
            "--hide-scrollbars",
            "--allow-file-access-from-files",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        ws_url = ""
        deadline = time.time() + 15.0
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=1.5) as resp:
                    targets = json.loads(resp.read().decode("utf-8"))
                page_target = next((t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")), None)
                if page_target:
                    ws_url = page_target["webSocketDebuggerUrl"]
                    break
            except Exception:
                await asyncio.sleep(0.15)
        if not ws_url:
            raise RuntimeError("Timed out waiting for headless Chromium CDP target.")

        seq = 1
        async with aiohttp.ClientSession() as session:
            async with session.ws_connect(ws_url, max_msg_size=64 * 1024 * 1024) as ws:
                await _cdp_call(ws, seq, "Page.enable"); seq += 1
                await _cdp_call(
                    ws,
                    seq,
                    "Emulation.setDeviceMetricsOverride",
                    {"width": VIDEO_WIDTH, "height": VIDEO_HEIGHT, "deviceScaleFactor": 1, "mobile": False},
                ); seq += 1

                # 1) Render 1080x1080 Poster PNG first
                await _cdp_call(ws, seq, "Page.navigate", {"url": poster_html.resolve().as_uri()}); seq += 1
                await asyncio.sleep(1.2)
                await _cdp_call(
                    ws,
                    seq,
                    "Runtime.evaluate",
                    {"expression": "Promise.race([document.fonts.ready, new Promise(r => setTimeout(r, 1800))])", "awaitPromise": True},
                ); seq += 1
                res_poster = await _cdp_call(ws, seq, "Page.captureScreenshot", {"format": "png"}); seq += 1
                poster_raw_png.write_bytes(base64.b64decode(res_poster["data"]))

                # 2) Navigate to animated 1080x1080 Stage & pipe JPEG frames straight into FFmpeg
                await _cdp_call(ws, seq, "Page.navigate", {"url": stage_html.resolve().as_uri()}); seq += 1
                await asyncio.sleep(1.2)
                await _cdp_call(
                    ws,
                    seq,
                    "Runtime.evaluate",
                    {"expression": "Promise.race([document.fonts.ready, new Promise(r => setTimeout(r, 1800))])", "awaitPromise": True},
                ); seq += 1

                ff_proc = subprocess.Popen(
                    [
                        ffmpeg_bin,
                        "-y",
                        "-f",
                        "image2pipe",
                        "-vcodec",
                        "mjpeg",
                        "-r",
                        str(VIDEO_FPS),
                        "-i",
                        "-",
                        "-an",
                        "-c:v",
                        "libx264",
                        "-vf",
                        "scale=in_range=full:out_range=limited,format=yuv420p",
                        "-color_range",
                        "tv",
                        "-pix_fmt",
                        "yuv420p",
                        "-profile:v",
                        "main",
                        "-level",
                        "4.0",
                        "-r",
                        str(VIDEO_FPS),
                        "-crf",
                        str(crf),
                        "-preset",
                        "medium",
                        "-g",
                        "48",
                        str(video_only_mp4),
                    ],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.PIPE,
                )
                assert ff_proc.stdin is not None
                total_frames = len(frame_rms)
                for idx in range(total_frames):
                    t_sec = idx / float(VIDEO_FPS)
                    amp = frame_rms[idx]
                    await _cdp_call(
                        ws,
                        seq,
                        "Runtime.evaluate",
                        {"expression": f"window.__renderFrame({t_sec:.5f}, {amp:.4f})"},
                    ); seq += 1
                    shot = await _cdp_call(
                        ws,
                        seq,
                        "Page.captureScreenshot",
                        {"format": "jpeg", "quality": 92},
                    ); seq += 1
                    ff_proc.stdin.write(base64.b64decode(shot["data"]))
                ff_proc.stdin.close()
                ff_stderr = ff_proc.stderr.read().decode("utf-8", errors="ignore") if ff_proc.stderr else ""
                rc = ff_proc.wait()
                if rc != 0:
                    raise RuntimeError(f"FFmpeg video encode failed ({rc}): {ff_stderr}")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


def _encode_poster_under_75kb(src_png: Path, out_jpg: Path) -> int:
    img = Image.open(src_png).convert("RGB")
    if img.size != (VIDEO_WIDTH, VIDEO_HEIGHT):
        img = img.resize((VIDEO_WIDTH, VIDEO_HEIGHT), Image.Resampling.LANCZOS)
    for q in (84, 78, 72, 66, 60, 54, 48):
        img.save(out_jpg, format="JPEG", quality=q, optimize=True, progressive=True)
        sz = out_jpg.stat().st_size
        if sz <= MAX_POSTER_BYTES:
            return sz
    return out_jpg.stat().st_size


async def build_promo_assets(hero_audio_override: Optional[Path] = None) -> None:
    ffmpeg_bin = _find_tool("ffmpeg", "FFMPEG_PATH")
    ffprobe_bin = _find_tool("ffprobe", "FFPROBE_PATH")
    browser_bin = _find_browser()
    MEDIA_DIR.mkdir(parents=True, exist_ok=True)

    parchment_file = STATIC_DIR / "images" / "mehfil-parchment-bg.webp"
    if not parchment_file.is_file():
        parchment_file = STATIC_DIR / "images" / "mehfil-parchment-bg.jpg"
    logo_file = STATIC_DIR / "icons" / "icon-512.png"
    if not logo_file.is_file():
        logo_file = STATIC_DIR / "images" / "mehfil-logo.png"

    parchment_uri = _b64_uri(parchment_file, "image/webp" if parchment_file.suffix == ".webp" else "image/jpeg")
    logo_uri = _b64_uri(logo_file, "image/png")

    with tempfile.TemporaryDirectory() as tmp_str:
        tmp = Path(tmp_str)

        # ------------------------------------------------------------------
        # Stage 1: Synthesize Speech Segments & Measure Exact Duration (ffprobe)
        # ------------------------------------------------------------------
        seg1_mp3 = tmp / "seg1_generic.mp3"
        seg1_wav = tmp / "seg1_generic.wav"
        print("[1/5] Generating Segment 1 (Generic AI Voice Contrast)...")
        await _synth_edge_tts(
            text="Meri khamoshi ko saja mat samajhna kuch lafz sirf mehfil mein khulte hain",
            voice="en-IN-NeerjaNeural",
            fallback_voice="en-US-JennyNeural",
            rate="+24%",
            pitch="+0Hz",
            out_mp3=seg1_mp3,
        )
        _to_wav_44k(ffmpeg_bin, seg1_mp3, seg1_wav, trim_silence=True)
        dur_seg1 = _ffprobe_duration(ffprobe_bin, seg1_wav)

        radio_wav = tmp / "radio_click.wav"
        _write_wav_int16(radio_wav, _make_radio_static_transition(0.35))
        dur_click = _ffprobe_duration(ffprobe_bin, radio_wav)

        # Prepare Segments 2-5
        if hero_audio_override:
            print(f"[2/5] Using custom hero voiceover: {hero_audio_override}")
            hero_wav = tmp / "hero_custom.wav"
            _to_wav_44k(ffmpeg_bin, hero_audio_override, hero_wav, trim_silence=True)
            hero_total = _ffprobe_duration(ffprobe_bin, hero_wav)
            dur_seg2 = min(3.4, hero_total * 0.14)
            dur_seg3 = min(8.2, hero_total * 0.36)
            dur_seg4 = min(7.4, hero_total * 0.30)
            dur_seg5 = max(2.0, hero_total - (dur_seg2 + dur_seg3 + dur_seg4))
            hero_speech_arr = _read_wav_int16(hero_wav)
            pause12_len = int(round(dur_seg3 * 0.45 * AUDIO_SAMPLE_RATE))
        else:
            print("[2/5] Synthesizing Segments 2-5 (Mehfil Voice Studio Neural Hindi)...")
            s2_mp3, s3a_mp3, s3b_mp3, s4_mp3, s5_mp3 = (
                tmp / "seg2.mp3",
                tmp / "seg3a.mp3",
                tmp / "seg3b.mp3",
                tmp / "seg4.mp3",
                tmp / "seg5.mp3",
            )
            segments_spec = [
                ("शायरी ऐसे नहीं... ठहराव के साथ पढ़ी जाती है।", "hi-IN-MadhurNeural", "-8%", "-2Hz", s2_mp3),
                ("मेरी ख़ामोशी को... सज़ा मत समझना,", "hi-IN-MadhurNeural", "-9%", "-2Hz", s3a_mp3),
                ("कुछ लफ़्ज़ सिर्फ़... मेहफ़िल में ही खुलते हैं।", "hi-IN-MadhurNeural", "-9%", "-2Hz", s3b_mp3),
                ("पेश है Mehfil Voice Studio — जहाँ हिंदी, उर्दू और हिंग्लिश शायरी को मिलता है सही नुक़्ता, असली ठहराव, और स्टूडियो-ग्रेड आवाज़।", "hi-IN-MadhurNeural", "-4%", "-1Hz", s4_mp3),
                ("बिल्कुल फ़्री शुरू करें, या अपनी AI key जोड़ें। अभी आज़माएँ — mehfilvoicestudio.com", "hi-IN-MadhurNeural", "-5%", "-2Hz", s5_mp3),
            ]
            for seg_text, seg_voice, seg_rate, seg_pitch, seg_out in segments_spec:
                await asyncio.sleep(0.45)
                await _synth_edge_tts(
                    text=seg_text,
                    voice=seg_voice,
                    rate=seg_rate,
                    pitch=seg_pitch,
                    out_mp3=seg_out,
                    fallback_voice="hi-IN-SwaraNeural",
                )
            s2_wav, s3a_wav, s3b_wav, s4_wav, s5_wav = (
                tmp / "seg2.wav",
                tmp / "seg3a.wav",
                tmp / "seg3b.wav",
                tmp / "seg4.wav",
                tmp / "seg5.wav",
            )
            for mp3_p, wav_p in ((s2_mp3, s2_wav), (s3a_mp3, s3a_wav), (s3b_mp3, s3b_wav), (s4_mp3, s4_wav), (s5_mp3, s5_wav)):
                _to_wav_44k(ffmpeg_bin, mp3_p, wav_p, trim_silence=True)

            d2 = _ffprobe_duration(ffprobe_bin, s2_wav)
            d3a = _ffprobe_duration(ffprobe_bin, s3a_wav)
            d3b = _ffprobe_duration(ffprobe_bin, s3b_wav)
            d4 = _ffprobe_duration(ffprobe_bin, s4_wav)
            d5 = _ffprobe_duration(ffprobe_bin, s5_wav)

            gap_2_to_3 = 0.40
            gap_misra = 0.68
            gap_3_to_4 = 0.50
            gap_4_to_5 = 0.38
            tail_pad = 1.00

            hero_speech_arr = np.concatenate([
                _read_wav_int16(s2_wav),
                _silence_samples(gap_2_to_3),
                _read_wav_int16(s3a_wav),
                _silence_samples(gap_misra),
                _read_wav_int16(s3b_wav),
                _silence_samples(gap_3_to_4),
                _read_wav_int16(s4_wav),
                _silence_samples(gap_4_to_5),
                _read_wav_int16(s5_wav),
                _silence_samples(tail_pad),
            ], axis=0)
            dur_seg2 = d2 + gap_2_to_3
            pause12_len = int(round((d3a + gap_misra * 0.5) * AUDIO_SAMPLE_RATE))
            dur_seg3 = d3a + gap_misra + d3b + gap_3_to_4
            dur_seg4 = d4 + gap_4_to_5
            dur_seg5 = d5 + tail_pad

        # Combine Segment 1 + Radio Click + Hero Segments speech timeline
        seg1_arr = _read_wav_int16(seg1_wav)
        click_arr = _read_wav_int16(radio_wav)
        speech_full = np.concatenate([seg1_arr, click_arr, hero_speech_arr], axis=0)
        total_audio_sec = speech_full.shape[0] / float(AUDIO_SAMPLE_RATE)

        speech_full_wav = tmp / "speech_full.wav"
        _write_wav_int16(speech_full_wav, speech_full)

        # Layer warm tanpura pad ONLY under Segments 2-5 + tail, ducked -22 dB + fade out
        hero_start_sec = (seg1_arr.shape[0] + click_arr.shape[0]) / float(AUDIO_SAMPLE_RATE)
        hero_dur_sec = max(0.5, total_audio_sec - hero_start_sec)
        tanpura_mp3 = BGM_DIR / "sitar_tanpura.mp3"
        bgm_raw_wav = tmp / "bgm_raw.wav"
        if tanpura_mp3.is_file():
            _run([
                ffmpeg_bin,
                "-y",
                "-stream_loop",
                "-1",
                "-i",
                str(tanpura_mp3),
                "-t",
                f"{hero_dur_sec:.4f}",
                "-ar",
                str(AUDIO_SAMPLE_RATE),
                "-ac",
                "2",
                str(bgm_raw_wav),
            ])
            bgm_arr = _read_wav_int16(bgm_raw_wav)
        else:
            bgm_arr = _generate_warm_tanpura_pad(hero_dur_sec)

        # Pad silence under Segment 1 + Radio Click so ambient starts cleanly on Segment 2
        lead_silence = np.zeros((seg1_arr.shape[0] + click_arr.shape[0], 2), dtype=np.float32)
        bgm_aligned = np.concatenate([lead_silence, bgm_arr], axis=0)[: speech_full.shape[0]]
        if bgm_aligned.shape[0] < speech_full.shape[0]:
            pad_rem = np.zeros((speech_full.shape[0] - bgm_aligned.shape[0], 2), dtype=np.float32)
            bgm_aligned = np.concatenate([bgm_aligned, pad_rem], axis=0)

        bgm_aligned_wav = tmp / "bgm_aligned.wav"
        _write_wav_int16(bgm_aligned_wav, bgm_aligned)

        master_wav = tmp / "master_audio.wav"
        fade_out_start = max(0.5, total_audio_sec - 0.30)
        hero_fade_in_samples = hero_start_sec
        _run([
            ffmpeg_bin,
            "-y",
            "-i",
            str(speech_full_wav),
            "-i",
            str(bgm_aligned_wav),
            "-filter_complex",
            (
                f"[1:a]afade=t=in:st={hero_fade_in_samples:.3f}:d=0.45,"
                f"volume=-22dB[bgm];"
                f"[0:a][bgm]amix=inputs=2:duration=first:normalize=0,"
                f"loudnorm=I=-14:TP=-1.0:LRA=9,"
                f"afade=t=out:st={fade_out_start:.3f}:d=0.30[aout]"
            ),
            "-map",
            "[aout]",
            "-ar",
            str(AUDIO_SAMPLE_RATE),
            "-ac",
            "2",
            "-sample_fmt",
            "s16",
            str(master_wav),
        ])
        exact_total_sec = _ffprobe_duration(ffprobe_bin, master_wav)

        # Compute exact per-frame (24fps) normalized RMS envelope from mastered audio
        master_arr = _read_wav_int16(master_wav)
        mono = np.mean(np.abs(master_arr), axis=1)
        total_frames = max(1, int(math.ceil(exact_total_sec * VIDEO_FPS)))
        sp_per_frame = AUDIO_SAMPLE_RATE / float(VIDEO_FPS)
        frame_rms_raw = []
        for fi in range(total_frames):
            a = int(fi * sp_per_frame)
            b = min(len(mono), int((fi + 1) * sp_per_frame))
            frame_rms_raw.append(float(np.mean(mono[a:b])) if b > a else 0.0)
        norm_env = max(1e-4, float(np.percentile(frame_rms_raw, 94)))
        frame_rms = [min(1.0, (v / norm_env) ** 0.72) for v in frame_rms_raw]

        # Build exact measured Scene & Subtitle timeline
        t_click_start = dur_seg1
        t_s2_start = dur_seg1 + dur_click
        t_line1_start = t_s2_start + dur_seg2
        t_line2_start = t_line1_start + (pause12_len / float(AUDIO_SAMPLE_RATE))
        t_s2_end = t_s2_start + dur_seg2 + dur_seg3
        t_s3_end = t_s2_end + dur_seg4
        t_s4_end = t_s3_end + (dur_seg5 * 0.45)

        cues = [
            {"start": 0.0, "end": t_click_start, "text": "Generic AI ❌: \"Meri khamoshi ko saja mat samajhna...\""},
            {"start": t_s2_start, "end": t_line1_start, "text": "शायरी ऐसे नहीं… ठहराव के साथ पढ़ी जाती है।"},
            {"start": t_line1_start, "end": t_line2_start, "text": "मेरी ख़ामोशी को… सज़ा मत समझना,"},
            {"start": t_line2_start, "end": t_s2_end, "text": "कुछ लफ़्ज़ सिर्फ़… मेहफ़िल में ही खुलते हैं।"},
            {"start": t_s2_end, "end": t_s3_end, "text": "Mehfil Voice Studio — सही नुक़्ता, असली ठहराव, और स्टूडियो-ग्रेड आवाज़।"},
            {"start": t_s3_end, "end": exact_total_sec - 0.3, "text": "बिल्कुल फ़्री शुरू करें या अपनी AI key जोड़ें — mehfilvoicestudio.com"},
        ]
        timeline = {
            "s1_end": round(t_click_start, 3),
            "click_start": round(t_click_start, 3),
            "s2_start": round(t_s2_start, 3),
            "couplet_line1_start": round(t_line1_start, 3),
            "couplet_line2_start": round(t_line2_start, 3),
            "s2_end": round(t_s2_end, 3),
            "s3_end": round(t_s3_end, 3),
            "s4_end": round(t_s4_end, 3),
            "total_duration": round(exact_total_sec, 3),
            "cues": cues,
        }

        # Write VTT captions synced to exact measured timestamps
        vtt_lines = ["WEBVTT", ""]
        for idx, cue in enumerate(cues, start=1):
            vtt_lines.append(str(idx))
            vtt_lines.append(f"{_format_vtt_ts(cue['start'])} --> {_format_vtt_ts(cue['end'])}")
            vtt_lines.append(cue["text"])
            vtt_lines.append("")
        out_vtt = MEDIA_DIR / "mehfil-promo-1x1.vtt"
        out_vtt.write_text("\n".join(vtt_lines), encoding="utf-8")

        rounded_secs = int(round(exact_total_sec))
        dur_label = f"0:{rounded_secs:02d}"

        stage_html = tmp / "stage.html"
        poster_html = tmp / "poster.html"
        stage_html.write_text(_build_stage_html(timeline=timeline, parchment_uri=parchment_uri, logo_uri=logo_uri), encoding="utf-8")
        poster_html.write_text(_build_poster_html(duration_label=dur_label, parchment_uri=parchment_uri, logo_uri=logo_uri), encoding="utf-8")

        # ------------------------------------------------------------------
        # Stage 2: Render 1080x1080 Video + Poster with Strict Size Guardrail
        # ------------------------------------------------------------------
        out_mp4 = MEDIA_DIR / "mehfil-promo-1x1.mp4"
        out_poster = MEDIA_DIR / "mehfil-promo-1x1-poster.jpg"
        poster_raw_png = tmp / "poster_raw.png"

        print(f"[3/5] Rendering {total_frames} frames ({exact_total_sec:.2f}s @ {VIDEO_FPS}fps) in Chromium CDP...")
        final_size = 0
        for attempt_crf in (24, 26, 28, 30):
            vid_only_mp4 = tmp / f"video_crf{attempt_crf}.mp4"
            await _render_frames_with_chrome(
                browser_bin=browser_bin,
                stage_html=stage_html,
                poster_html=poster_html,
                timeline=timeline,
                frame_rms=frame_rms,
                ffmpeg_bin=ffmpeg_bin,
                video_only_mp4=vid_only_mp4,
                poster_raw_png=poster_raw_png,
                crf=attempt_crf,
            )
            print(f"[4/5] Muxing AAC 112k + faststart MP4 (CRF={attempt_crf})...")
            _run([
                ffmpeg_bin,
                "-y",
                "-i",
                str(vid_only_mp4),
                "-i",
                str(master_wav),
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "112k",
                "-ar",
                str(AUDIO_SAMPLE_RATE),
                "-ac",
                "2",
                "-movflags",
                "+faststart",
                "-shortest",
                str(out_mp4),
            ])
            final_size = out_mp4.stat().st_size
            print(f"      -> MP4 size = {final_size:,} bytes ({final_size / (1024 * 1024):.2f} MB)")
            if final_size <= MAX_MP4_BYTES:
                break
        if final_size > MAX_MP4_BYTES:
            raise RuntimeError(f"Generated MP4 exceeds strict 3.2 MB cap: {final_size} bytes")

        poster_bytes = _encode_poster_under_75kb(poster_raw_png, out_poster)
        if poster_bytes > MAX_POSTER_BYTES:
            raise RuntimeError(f"Generated poster exceeds 75 KB cap: {poster_bytes} bytes")

        meta_obj = {
            "width": VIDEO_WIDTH,
            "height": VIDEO_HEIGHT,
            "duration_seconds": rounded_secs,
            "duration_iso": f"PT{rounded_secs}S",
        }
        out_meta = MEDIA_DIR / "mehfil-promo-1x1-meta.json"
        out_meta.write_text(json.dumps(meta_obj, indent=2) + "\n", encoding="utf-8")

        print(
            f"[5/5] Done! MP4={out_mp4} ({final_size:,} B), "
            f"Poster={out_poster} ({poster_bytes:,} B), "
            f"VTT={out_vtt}, Meta={out_meta}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Build 1080x1080 Mehfil Voice Studio Promo MP4 + Poster + VTT + Meta")
    parser.add_argument("--hero-audio", type=str, default=None, help="Optional custom studio voiceover MP3/WAV replacing Segments 2-5.")
    args = parser.parse_args()
    hero_path = Path(args.hero_audio).expanduser().resolve() if args.hero_audio else None
    if hero_path is not None and not hero_path.is_file():
        raise FileNotFoundError(f"--hero-audio file not found: {hero_path}")
    asyncio.run(build_promo_assets(hero_audio_override=hero_path))


if __name__ == "__main__":
    main()
