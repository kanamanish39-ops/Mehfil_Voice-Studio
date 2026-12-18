"""
Optional Free Kavya RVC v2 Micro-Worker Server (run locally behind a free Cloudflare
Tunnel or host on a free Hugging Face Space).

Usage (local RTX GPU behind free Cloudflare Tunnel):
  set KAVYA_RVC_WORKER_TOKEN=<long-random-secret>
  .\\.venv\\Scripts\\python.exe -m uvicorn tools.kavya_rvc_worker_server:app --host 127.0.0.1 --port 8765
  cloudflared tunnel --url http://127.0.0.1:8765
Then set KAVYA_RVC_WORKER_URL and KAVYA_RVC_WORKER_TOKEN in Vercel Production Env Vars.
"""

from __future__ import annotations

import hmac
import io
import os
import sys
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, Header, HTTPException, Response, UploadFile
from pydub import AudioSegment

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.rvc_converter import convert_kavya_segment_with_rvc, _has_local_kavya_rvc

app = FastAPI(title="Mehfil Kavya RVC v2 Worker", docs_url=None, redoc_url=None)


def _check_token(authorization: Optional[str]) -> None:
    expected = str(os.environ.get("KAVYA_RVC_WORKER_TOKEN") or "").strip()
    if not expected:
        raise HTTPException(status_code=503, detail="KAVYA_RVC_WORKER_TOKEN is not configured on worker.")
    got = str(authorization or "").strip()
    if got.lower().startswith("bearer "):
        got = got[7:].strip()
    if not got or not hmac.compare_digest(got, expected):
        raise HTTPException(status_code=403, detail="Forbidden")


@app.get("/health")
def health() -> dict:
    return {
        "ok": True,
        "local_rvc_ready": _has_local_kavya_rvc(),
        "auth_configured": bool(str(os.environ.get("KAVYA_RVC_WORKER_TOKEN") or "").strip()),
    }


@app.post("/convert")
async def convert_audio(
    audio: UploadFile = File(...),
    source_backend: str = Form("edge_tts"),
    pitch: Optional[int] = Form(None),
    authorization: Optional[str] = Header(default=None),
) -> Response:
    _check_token(authorization)
    raw = await audio.read()
    if not raw or len(raw) < 400 or len(raw) > 15 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="Invalid audio payload size.")
    seg = AudioSegment.from_file(io.BytesIO(raw), format="wav")
    conv = convert_kavya_segment_with_rvc(
        seg,
        source_backend=source_backend,
        pitch_semitones=pitch,
        preserve_silences=True,
    )
    out_buf = io.BytesIO()
    conv.export(out_buf, format="wav")
    return Response(
        content=out_buf.getvalue(),
        media_type="audio/wav",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, private"},
    )
