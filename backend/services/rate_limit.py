"""
Mehfil Voice Studio - Fair-Use Daily Quota & Anti-Abuse Rate Limiter
===================================================================
Replaces paid credits with generous 100% free per-creator 24-hour limits:
  - 50 full-poem previews and recitations / 24h
  - 15 Reel / Card / Instagram renders & publishes / 24h

Persists atomically in Supabase `profiles` (`consume_daily_quota` RPC) when
Supabase is configured, and falls back seamlessly to local thread-safe JSON
storage for local studio runs and automated test suites.
"""

from __future__ import annotations

import hashlib
import os
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any, Deque, Dict, Optional, Tuple

import requests

from backend.services.supabase_service import (
    _DEFAULT_LOCAL_USER_ID,
    _load_local_store,
    _save_local_store,
    _service_headers,
    _supabase_base_url,
    is_supabase_configured,
)

DAILY_TTS_LIMIT = int((os.environ.get("MEHFIL_DAILY_TTS_LIMIT") or "50").strip() or "50")
DAILY_RENDER_LIMIT = int((os.environ.get("MEHFIL_DAILY_RENDER_LIMIT") or "15").strip() or "15")
QUOTA_WINDOW_HOURS = 24

_QUOTA_LOCK = threading.RLock()


def _is_local_quota_uid(user_id: Optional[str]) -> bool:
    uid = str(user_id or "").strip()
    return (
        (not is_supabase_configured())
        or (uid == _DEFAULT_LOCAL_USER_ID)
        or uid.startswith(("yt_", "google:"))
    )


def _parse_iso(ts_str: Optional[str]) -> Optional[datetime]:
    if not ts_str:
        return None
    try:
        return datetime.fromisoformat(str(ts_str).replace("Z", "+00:00"))
    except Exception:
        return None


def _window_reset_needed(reset_at_raw: Any, now: datetime) -> bool:
    dt = _parse_iso(reset_at_raw)
    if dt is None:
        return True
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (now - dt) >= timedelta(hours=QUOTA_WINDOW_HOURS)


def _format_quota_payload(
    *,
    tts_used: int,
    render_used: int,
    reset_at_iso: str,
) -> Dict[str, Any]:
    tts_u = max(0, int(tts_used))
    ren_u = max(0, int(render_used))
    reset_dt = _parse_iso(reset_at_iso) or datetime.now(timezone.utc)
    if reset_dt.tzinfo is None:
        reset_dt = reset_dt.replace(tzinfo=timezone.utc)
    next_reset = (reset_dt + timedelta(hours=QUOTA_WINDOW_HOURS)).isoformat()
    return {
        "tts_used": tts_u,
        "tts_limit": DAILY_TTS_LIMIT,
        "tts_remaining": max(0, DAILY_TTS_LIMIT - tts_u),
        "render_used": ren_u,
        "render_limit": DAILY_RENDER_LIMIT,
        "render_remaining": max(0, DAILY_RENDER_LIMIT - ren_u),
        "window_started_at": reset_dt.isoformat(),
        "reset_at": next_reset,
    }


def _polite_limit_message(kind: str, quota: Dict[str, Any]) -> str:
    if kind == "render":
        return (
            f"Daily fair-use export limit reached ({quota['render_limit']} Reel/Card renders per 24h) "
            "so Mehfil Voice Studio stays 100% free & fast for all creators. Your quota resets automatically within 24 hours."
        )
    return (
        f"Daily fair-use audio limit reached ({quota['tts_limit']} recitations per 24h) "
        "so Mehfil Voice Studio stays 100% free & fast for all creators. Your quota resets automatically within 24 hours."
    )


def get_daily_usage(user_id: str) -> Dict[str, Any]:
    """Reads current 24h TTS & Render usage counts cleanly for a creator."""
    if not user_id:
        return _format_quota_payload(
            tts_used=0,
            render_used=0,
            reset_at_iso=datetime.now(timezone.utc).isoformat(),
        )

    now = datetime.now(timezone.utc)
    if _is_local_quota_uid(user_id):
        with _QUOTA_LOCK:
            store = _load_local_store()
            prof = store["profiles"].get(user_id)
            if not prof:
                return _format_quota_payload(tts_used=0, render_used=0, reset_at_iso=now.isoformat())
            reset_at = prof.get("daily_usage_reset_at")
            if _window_reset_needed(reset_at, now):
                prof["daily_tts_count"] = 0
                prof["daily_render_count"] = 0
                prof["daily_usage_reset_at"] = now.isoformat()
                store["profiles"][user_id] = prof
                _save_local_store(store)
            return _format_quota_payload(
                tts_used=int(prof.get("daily_tts_count") or 0),
                render_used=int(prof.get("daily_render_count") or 0),
                reset_at_iso=str(prof.get("daily_usage_reset_at") or now.isoformat()),
            )

    try:
        base = _supabase_base_url()
        resp = requests.get(
            f"{base}/rest/v1/profiles",
            headers=_service_headers(),
            params={
                "id": f"eq.{user_id}",
                "select": "id,daily_tts_count,daily_render_count,daily_usage_reset_at",
            },
            timeout=10,
        )
        rows = resp.json() if resp.status_code == 200 and resp.content else []
        if not rows:
            return _format_quota_payload(tts_used=0, render_used=0, reset_at_iso=now.isoformat())
        row = rows[0]
        reset_at = row.get("daily_usage_reset_at")
        if _window_reset_needed(reset_at, now):
            patch_resp = requests.patch(
                f"{base}/rest/v1/profiles",
                headers=_service_headers(),
                params={"id": f"eq.{user_id}"},
                json={
                    "daily_tts_count": 0,
                    "daily_render_count": 0,
                    "daily_usage_reset_at": now.isoformat(),
                },
                timeout=10,
            )
            if patch_resp.status_code < 400:
                return _format_quota_payload(tts_used=0, render_used=0, reset_at_iso=now.isoformat())
        return _format_quota_payload(
            tts_used=int(row.get("daily_tts_count") or 0),
            render_used=int(row.get("daily_render_count") or 0),
            reset_at_iso=str(reset_at or now.isoformat()),
        )
    except Exception:
        return _format_quota_payload(tts_used=0, render_used=0, reset_at_iso=now.isoformat())


def check_and_consume_daily_quota(user_id: str, kind: str) -> Tuple[bool, Dict[str, Any]]:
    """
    Checks and increments either `'tts'` (limit 50/24h) or `'render'` (limit 15/24h).
    Returns `(allowed, info_dict)` where `info_dict['quota']` contains usage stats and
    `info_dict['message']` explains politely if denied.
    """
    clean_kind = "render" if kind == "render" else "tts"
    limit = DAILY_RENDER_LIMIT if clean_kind == "render" else DAILY_TTS_LIMIT
    now = datetime.now(timezone.utc)

    if not user_id:
        quota = _format_quota_payload(tts_used=0, render_used=0, reset_at_iso=now.isoformat())
        return True, {"allowed": True, "quota": quota, "message": "OK"}

    if _is_local_quota_uid(user_id):
        with _QUOTA_LOCK:
            store = _load_local_store()
            prof = store["profiles"].get(user_id)
            if not prof:
                prof = {
                    "id": user_id,
                    "ig_user_id": f"local_{user_id[:8]}",
                    "ig_username": "mehfil_local_creator",
                    "full_name": "Mehfil Creator (Local Studio)",
                    "avatar_url": "",
                    "account_type": "CREATOR",
                    "daily_tts_count": 0,
                    "daily_render_count": 0,
                    "daily_usage_reset_at": now.isoformat(),
                    "created_at": now.isoformat(),
                    "mode": "local_hybrid",
                }
            if _window_reset_needed(prof.get("daily_usage_reset_at"), now):
                prof["daily_tts_count"] = 0
                prof["daily_render_count"] = 0
                prof["daily_usage_reset_at"] = now.isoformat()

            field = "daily_render_count" if clean_kind == "render" else "daily_tts_count"
            used = int(prof.get(field) or 0)
            if used >= limit:
                quota = _format_quota_payload(
                    tts_used=int(prof.get("daily_tts_count") or 0),
                    render_used=int(prof.get("daily_render_count") or 0),
                    reset_at_iso=str(prof.get("daily_usage_reset_at") or now.isoformat()),
                )
                return False, {
                    "allowed": False,
                    "quota": quota,
                    "message": _polite_limit_message(clean_kind, quota),
                }

            prof[field] = used + 1
            store["profiles"][user_id] = prof
            _save_local_store(store)
            quota = _format_quota_payload(
                tts_used=int(prof.get("daily_tts_count") or 0),
                render_used=int(prof.get("daily_render_count") or 0),
                reset_at_iso=str(prof.get("daily_usage_reset_at") or now.isoformat()),
            )
            return True, {"allowed": True, "quota": quota, "message": "OK"}

    # Supabase Atomic RPC (`consume_daily_quota`), with clean REST + local fallback
    try:
        base = _supabase_base_url()
        rpc_resp = requests.post(
            f"{base}/rest/v1/rpc/consume_daily_quota",
            headers=_service_headers(),
            json={
                "p_profile_uuid": user_id,
                "p_kind": clean_kind,
                "p_limit": limit,
            },
            timeout=10,
        )
        if rpc_resp.status_code < 400 and rpc_resp.content:
            data = rpc_resp.json()
            row = data[0] if isinstance(data, list) and data else (data if isinstance(data, dict) else {})
            if row:
                allowed = bool(row.get("allowed", False))
                quota = _format_quota_payload(
                    tts_used=int(row.get("daily_tts_count") or 0),
                    render_used=int(row.get("daily_render_count") or 0),
                    reset_at_iso=str(row.get("daily_usage_reset_at") or now.isoformat()),
                )
                return allowed, {
                    "allowed": allowed,
                    "quota": quota,
                    "message": row.get("message") or (_polite_limit_message(clean_kind, quota) if not allowed else "OK"),
                }

        # Fallback REST update if migration RPC wasn't applied yet
        cur = get_daily_usage(user_id)
        used_now = cur["render_used"] if clean_kind == "render" else cur["tts_used"]
        if used_now >= limit:
            return False, {"allowed": False, "quota": cur, "message": _polite_limit_message(clean_kind, cur)}
        field = "daily_render_count" if clean_kind == "render" else "daily_tts_count"
        requests.patch(
            f"{base}/rest/v1/profiles",
            headers=_service_headers(),
            params={"id": f"eq.{user_id}"},
            json={field: used_now + 1},
            timeout=10,
        )
        updated = _format_quota_payload(
            tts_used=cur["tts_used"] + (0 if clean_kind == "render" else 1),
            render_used=cur["render_used"] + (1 if clean_kind == "render" else 0),
            reset_at_iso=cur["window_started_at"],
        )
        return True, {"allowed": True, "quota": updated, "message": "OK"}
    except Exception:
        quota = _format_quota_payload(tts_used=0, render_used=0, reset_at_iso=now.isoformat())
        return True, {"allowed": True, "quota": quota, "message": "OK"}


def refund_daily_quota(user_id: str, kind: str) -> bool:
    """Returns one daily quota unit after a charged job fails before producing output."""
    if not user_id:
        return True

    clean_kind = "render" if kind == "render" else "tts"
    field = "daily_render_count" if clean_kind == "render" else "daily_tts_count"
    local_store = _is_local_quota_uid(user_id)

    if local_store:
        with _QUOTA_LOCK:
            store = _load_local_store()
            prof = store["profiles"].get(user_id)
            if not prof:
                return True
            now = datetime.now(timezone.utc)
            if _window_reset_needed(prof.get("daily_usage_reset_at"), now):
                prof["daily_tts_count"] = 0
                prof["daily_render_count"] = 0
                prof["daily_usage_reset_at"] = now.isoformat()
                store["profiles"][user_id] = prof
                _save_local_store(store)
                return True
            prof[field] = max(0, int(prof.get(field) or 0) - 1)
            store["profiles"][user_id] = prof
            _save_local_store(store)
            return True

    # Compare-and-set so simultaneous jobs cannot overwrite each other's counts.
    try:
        base = _supabase_base_url()
        for _ in range(4):
            resp = requests.get(
                f"{base}/rest/v1/profiles",
                headers=_service_headers(),
                params={"id": f"eq.{user_id}", "select": f"id,{field},daily_usage_reset_at"},
                timeout=10,
            )
            if resp.status_code >= 400:
                return False
            rows = resp.json() if resp.content else []
            if not rows:
                return True
            row = rows[0]
            now = datetime.now(timezone.utc)
            reset_at = row.get("daily_usage_reset_at")
            if _window_reset_needed(reset_at, now):
                get_daily_usage(user_id)
                continue
            used = int(row.get(field) or 0)
            if used <= 0:
                return True
            patch = requests.patch(
                f"{base}/rest/v1/profiles",
                headers={**_service_headers(), "Prefer": "return=representation"},
                params={
                    "id": f"eq.{user_id}",
                    field: f"eq.{used}",
                    "daily_usage_reset_at": f"eq.{reset_at}",
                },
                json={field: used - 1},
                timeout=10,
            )
            if patch.status_code >= 400:
                return False
            changed = patch.json() if patch.content else []
            if changed:
                return True
        return False
    except Exception:
        return False


_SLIDING_BUCKETS: Dict[str, Deque[float]] = {}
_SLIDING_LOCK = threading.RLock()


def _hashed_client_ip(request: Any) -> str:
    hdrs = getattr(request, "headers", None) or {}
    raw_ip = (
        hdrs.get("x-vercel-forwarded-for")
        or hdrs.get("x-real-ip")
        or hdrs.get("x-forwarded-for")
        or ""
    ).split(",")[0].strip()
    if not raw_ip:
        client = getattr(request, "client", None)
        raw_ip = getattr(client, "host", "") or "unknown"
    return hashlib.sha256(raw_ip.encode("utf-8")).hexdigest()[:16]


def check_ip_user_rate_limit(
    request: Any,
    bucket: str,
    *,
    user_id: Optional[str] = None,
    max_requests: int = 30,
    window_seconds: int = 60,
) -> Tuple[bool, int]:
    """
    Lightweight sliding-window anti-abuse rate limiter keyed by hashed IP + user_id.
    Returns `(allowed, retry_after_seconds)` without storing raw IP addresses.
    """
    now = time.monotonic()
    cutoff = now - float(window_seconds)
    ip_hash = _hashed_client_ip(request)
    actor_hash = hashlib.sha256(str(user_id).encode("utf-8")).hexdigest()[:16] if user_id else "anon"
    key = f"{bucket}:{ip_hash}:{actor_hash}"

    with _SLIDING_LOCK:
        dq = _SLIDING_BUCKETS.get(key)
        if dq is None:
            dq = deque()
            _SLIDING_BUCKETS[key] = dq
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if len(dq) >= max_requests:
            retry_after = max(1, int(dq[0] + float(window_seconds) - now) + 1)
            return False, retry_after
        dq.append(now)
        if len(_SLIDING_BUCKETS) > 4096:
            stale_keys = [k for k, q in _SLIDING_BUCKETS.items() if not q or q[-1] <= cutoff]
            for sk in stale_keys[:1024]:
                _SLIDING_BUCKETS.pop(sk, None)
        return True, 0
