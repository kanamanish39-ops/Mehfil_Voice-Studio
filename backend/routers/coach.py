"""
Mehfil Voice Studio — Owner-Only Gemini Coach & Calibration Router
===================================================================
All `/api/coach/*` routes enforce `require_owner` in hosted production
(plus loopback checks locally), `assert_same_origin` on state-changing requests,
`NO_STORE_HEADERS`, key redaction via `redact_sensitive_text`, and fail-closed
`IS_READONLY_FS` protection on Vercel serverless deployments.
"""

from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from backend.config import IS_READONLY_FS
from backend.emotion_engine import load_emotion_calibrations, resolve_emotion_key
from backend.gemini_emotion_director import (
    async_calibrate_mood_with_gemini,
    reset_mood_calibration,
)
from backend.gemini_voice_coach import (
    COACH_PREVIEWS_DIR,
    approve_pending_fix,
    async_audit_and_train_word_batch,
    detect_unseen_tricky_words,
    dismiss_pending_fix,
    get_gemini_model_chain,
    load_pending_coach_store,
    seed_hindustani_vocab_batch,
)
from backend.pronunciation_engine import resolve_engine_group
from backend.recitor_style_router import (
    get_owner_recitor_style_override,
    list_recitor_coaching_profiles,
    set_owner_recitor_style_override,
)
from backend.services.auth_guard import (
    NO_STORE_HEADERS,
    assert_same_origin,
    is_production_auth_enforced,
    require_owner,
)
from backend.services.security_logger import redact_sensitive_text
from backend.services.skill_knowledge import get_daily_skill_summary
from backend.universal_phonetics import load_all_engine_scoped_fixes

router = APIRouter()


class CoachDetectRequest(BaseModel):
    text: str = Field(..., max_length=12000)
    voice_id: Optional[str] = "hi-IN-MadhurNeural"


class CoachPronBatchRequest(BaseModel):
    words: Optional[List[str]] = None
    text: Optional[str] = Field(default=None, max_length=12000)
    voice_id: Optional[str] = "hi-IN-MadhurNeural"
    engine_group: Optional[str] = None
    reciter_style: Optional[str] = None
    max_rounds: int = Field(default=2, ge=1, le=3)
    dry_run: bool = False


class CoachFixActionRequest(BaseModel):
    fix_id: str = Field(..., min_length=3, max_length=64)


class CoachVocabSeedRequest(BaseModel):
    words_or_theme: Any
    target_script: Optional[str] = "hindi"
    batch_size: int = Field(default=30, ge=1, le=50)
    engine_group: Optional[str] = None
    dry_run: bool = False


class CoachMoodCalibrateRequest(BaseModel):
    mood_key: str = "neutral"
    voice_id: Optional[str] = "hi-IN-MadhurNeural"
    engine_group: Optional[str] = None
    reciter_style: Optional[str] = None
    max_rounds: int = Field(default=2, ge=1, le=3)
    dry_run: bool = False


class CoachMoodResetRequest(BaseModel):
    mood_key: Optional[str] = None
    engine_group: Optional[str] = None


class CoachStyleSelectRequest(BaseModel):
    reciter_style: str = "auto"


def _guard_coach_owner(request: Request, *, enforce_origin: bool = True) -> Dict[str, Any]:
    if enforce_origin:
        assert_same_origin(request)

    if is_production_auth_enforced():
        return require_owner(request)

    fwd_for = (request.headers.get("x-forwarded-for") or "").strip()
    fwd_host = (request.headers.get("x-forwarded-host") or "").strip()
    raw_host = (request.headers.get("host") or request.url.hostname or "").split(":")[0].strip().lower()
    url_host = (request.url.hostname or "").strip().lower()
    loopback = {"localhost", "127.0.0.1", "::1", "testserver", "testclient", ""}
    if fwd_for or fwd_host or raw_host not in loopback or url_host not in loopback:
        return require_owner(request)

    return {"profile_id": "local_owner", "is_owner": True, "verified": False}


def _readonly_flag() -> bool:
    return bool(IS_READONLY_FS or os.environ.get("VERCEL") or os.environ.get("AWS_LAMBDA_FUNCTION_NAME"))


@router.get("/api/coach/status")
async def api_coach_status(request: Request):
    await asyncio.to_thread(_guard_coach_owner, request, enforce_origin=False)
    store = load_pending_coach_store()
    cals = load_emotion_calibrations()
    locked_all = load_all_engine_scoped_fixes()
    locked_counts = {eg: len(rules) for eg, rules in locked_all.items()}
    return JSONResponse(
        {
            "ok": True,
            "gemini_configured": bool((os.environ.get("GEMINI_API_KEY") or "").strip()),
            "coach_models": get_gemini_model_chain(),
            "readonly_fs": _readonly_flag(),
            "pending_fixes": store.get("pending_fixes", []),
            "vocab_count": len(store.get("vocab_entries", [])),
            "approved_history_count": len(store.get("approved_history", [])),
            "locked_rules_summary": locked_counts,
            "emotion_calibrations": cals.get("calibrations", {}),
            "daily_skills": get_daily_skill_summary(),
            "active_recitor_style": get_owner_recitor_style_override(),
            "recitor_profiles": [
                {"profile_id": p.get("profile_id"), "display_name": p.get("display_name")}
                for p in list_recitor_coaching_profiles()
            ],
        },
        headers=NO_STORE_HEADERS,
    )


@router.post("/api/coach/style")
async def api_coach_set_style(req: CoachStyleSelectRequest, request: Request):
    await asyncio.to_thread(_guard_coach_owner, request, enforce_origin=True)
    updated = set_owner_recitor_style_override(req.reciter_style)
    return JSONResponse({"ok": True, "active_recitor_style": updated}, headers=NO_STORE_HEADERS)


@router.post("/api/coach/pronunciation/detect")
async def api_coach_detect_unseen(req: CoachDetectRequest, request: Request):
    await asyncio.to_thread(_guard_coach_owner, request, enforce_origin=True)
    eg = resolve_engine_group(req.voice_id or "hi-IN-MadhurNeural")
    res = detect_unseen_tricky_words(req.text or "", engine_group=eg)
    return JSONResponse({"ok": True, **res}, headers=NO_STORE_HEADERS)


@router.post("/api/coach/pronunciation/seed-vocab")
async def api_coach_seed_vocab(req: CoachVocabSeedRequest, request: Request):
    await asyncio.to_thread(_guard_coach_owner, request, enforce_origin=True)
    try:
        res = await asyncio.to_thread(
            seed_hindustani_vocab_batch,
            req.words_or_theme,
            req.target_script or "hindi",
            req.batch_size,
            engine_group=req.engine_group,
            dry_run=bool(req.dry_run),
        )
        return JSONResponse(res, headers=NO_STORE_HEADERS)
    except PermissionError as pe:
        raise HTTPException(status_code=409, detail=redact_sensitive_text(pe), headers=NO_STORE_HEADERS)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=redact_sensitive_text(exc), headers=NO_STORE_HEADERS)


@router.post("/api/coach/pronunciation/batch")
async def api_coach_pronunciation_batch(req: CoachPronBatchRequest, request: Request):
    await asyncio.to_thread(_guard_coach_owner, request, enforce_origin=True)
    eg = req.engine_group or resolve_engine_group(req.voice_id or "hi-IN-MadhurNeural")
    words = [str(w).strip() for w in (req.words or []) if str(w).strip()][:15]
    if not words and (req.text or "").strip():
        detected = detect_unseen_tricky_words(req.text or "", engine_group=eg, max_words=15)
        words = list(detected.get("unseen_words") or [])
    if not words:
        raise HTTPException(
            status_code=400,
            detail="No unseen tricky words detected in script. All present nuqta/tatsam words are already covered or provide explicit words.",
            headers=NO_STORE_HEADERS,
        )
    try:
        res = await async_audit_and_train_word_batch(
            words=words,
            engine_group=eg,
            sample_voice_id=req.voice_id,
            max_rounds=min(3, max(1, int(req.max_rounds or 2))),
            dry_run=bool(req.dry_run),
            reciter_style_override=req.reciter_style,
            context_text=req.text or "",
        )
        return JSONResponse(res, headers=NO_STORE_HEADERS)
    except PermissionError as pe:
        raise HTTPException(status_code=409, detail=redact_sensitive_text(pe), headers=NO_STORE_HEADERS)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=redact_sensitive_text(exc), headers=NO_STORE_HEADERS)


@router.post("/api/coach/pronunciation/approve")
async def api_coach_pronunciation_approve(req: CoachFixActionRequest, request: Request):
    await asyncio.to_thread(_guard_coach_owner, request, enforce_origin=True)
    try:
        res = await asyncio.to_thread(approve_pending_fix, req.fix_id)
        return JSONResponse(res, headers=NO_STORE_HEADERS)
    except PermissionError as pe:
        raise HTTPException(status_code=409, detail=redact_sensitive_text(pe), headers=NO_STORE_HEADERS)
    except KeyError as ke:
        raise HTTPException(status_code=404, detail=redact_sensitive_text(ke), headers=NO_STORE_HEADERS)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)


@router.post("/api/coach/pronunciation/dismiss")
async def api_coach_pronunciation_dismiss(req: CoachFixActionRequest, request: Request):
    await asyncio.to_thread(_guard_coach_owner, request, enforce_origin=True)
    try:
        res = await asyncio.to_thread(dismiss_pending_fix, req.fix_id)
        return JSONResponse(res, headers=NO_STORE_HEADERS)
    except PermissionError as pe:
        raise HTTPException(status_code=409, detail=redact_sensitive_text(pe), headers=NO_STORE_HEADERS)
    except KeyError as ke:
        raise HTTPException(status_code=404, detail=redact_sensitive_text(ke), headers=NO_STORE_HEADERS)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=redact_sensitive_text(ve), headers=NO_STORE_HEADERS)


@router.post("/api/coach/emotion/calibrate")
async def api_coach_emotion_calibrate(req: CoachMoodCalibrateRequest, request: Request):
    await asyncio.to_thread(_guard_coach_owner, request, enforce_origin=True)
    eg = req.engine_group or resolve_engine_group(req.voice_id or "hi-IN-MadhurNeural")
    mk = resolve_emotion_key(req.mood_key)
    try:
        res = await async_calibrate_mood_with_gemini(
            mood_key=mk,
            engine_group=eg,
            sample_voice_id=req.voice_id,
            max_rounds=min(3, max(1, int(req.max_rounds or 2))),
            dry_run=bool(req.dry_run),
            reciter_style=req.reciter_style,
        )
        return JSONResponse(res, headers=NO_STORE_HEADERS)
    except PermissionError as pe:
        raise HTTPException(status_code=409, detail=redact_sensitive_text(pe), headers=NO_STORE_HEADERS)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=redact_sensitive_text(exc), headers=NO_STORE_HEADERS)


@router.post("/api/coach/emotion/reset")
async def api_coach_emotion_reset(req: CoachMoodResetRequest, request: Request):
    await asyncio.to_thread(_guard_coach_owner, request, enforce_origin=True)
    try:
        res = await asyncio.to_thread(
            reset_mood_calibration,
            mood_key=req.mood_key,
            engine_group=req.engine_group,
        )
        return JSONResponse(res, headers=NO_STORE_HEADERS)
    except PermissionError as pe:
        raise HTTPException(status_code=409, detail=redact_sensitive_text(pe), headers=NO_STORE_HEADERS)


@router.get("/api/coach/preview/{filename}")
async def api_coach_preview_audio(filename: str, request: Request):
    await asyncio.to_thread(_guard_coach_owner, request, enforce_origin=False)
    if not re.match(r"^[A-Za-z0-9_.\-]+\.(?:mp3|wav)$", filename or ""):
        raise HTTPException(status_code=400, detail="Invalid preview filename.", headers=NO_STORE_HEADERS)
    target = COACH_PREVIEWS_DIR / Path(filename).name
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Coach preview clip not found.", headers=NO_STORE_HEADERS)
    media_type = "audio/wav" if target.suffix.lower() == ".wav" else "audio/mpeg"
    return FileResponse(str(target), media_type=media_type, headers=NO_STORE_HEADERS)
