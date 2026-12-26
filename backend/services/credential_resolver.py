"""
Mehfil Voice Studio - Centralized Structural Owner-Key Firewall & Secret Scrubber
=================================================================================
Single source of truth for cloud TTS / audition credential resolution:
  1. Authenticated Owner -> Owner credentials (`owner_settings_vault` / env) ONLY
  2. Signed-in Non-Owner -> caller's own AES-256-GCM decrypted BYOK vault ONLY
     (Cartesia strictly returns None / 403; NEVER reads Owner env or Owner vault!)
  3. Anonymous / local fallback -> None ($0 edge-tts ONLY)
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Iterable, Optional, Tuple
from urllib.parse import quote, quote_plus

from backend.services.byok_vault import DEFAULT_AZURE_BYOK_REGION, get_user_byok_credentials
from backend.services.security_logger import redact_sensitive_text
from backend.services.user_auth import ActorContext


@dataclass(frozen=True)
class ResolvedCredential:
    engine: str
    key_source: str  # "owner" | "user_byok"
    api_key: str
    region: str
    user_hash: str
    cache_namespace: str  # "" for Owner R2 namespace, f"user_{uid_hash}" for BYOK
    allow_quota_debit: bool
    allow_owner_learning: bool
    scrub_values: Tuple[str, ...]


def normalize_cloud_engine_id(engine: Any) -> str:
    clean = str(engine or "").strip().lower()
    if clean in ("chirp3_hd", "google-chirp3-hd", "google", "chirp3"):
        return "google-chirp3-hd"
    if clean in ("azure-f0", "azure_f0", "azure", "azure_speech"):
        return "azure-f0"
    if clean in ("cartesia", "cartesia-sonic-3.6", "cartesia_trainer"):
        return "cartesia"
    return clean


def scrub_secrets(text: Any, secrets_to_hide: Iterable[str] = ()) -> str:
    """Removes raw and URL-encoded secret values alongside global env redaction."""
    cleaned = redact_sensitive_text(text)
    for raw in secrets_to_hide or ():
        sec = str(raw or "").strip()
        if not sec:
            continue
        for variant in (sec, quote(sec, safe=""), quote_plus(sec)):
            if variant:
                cleaned = cleaned.replace(variant, "[REDACTED]")
    return cleaned


def _resolve_owner_cloud_secret(norm_engine: str) -> Optional[Tuple[str, str]]:
    from backend.services.owner_settings_vault import get_runtime_tts_config

    cfg = get_runtime_tts_config()
    if norm_engine == "google-chirp3-hd":
        key = str(
            cfg.get("google_api_key")
            or os.environ.get("GOOGLE_TTS_API_KEY")
            or os.environ.get("GOOGLE_CLOUD_TTS_API_KEY")
            or ""
        ).strip()
        if not key:
            try:
                import backend.tts_engine as _te
                fn = getattr(_te, "get_google_tts_api_key", None)
                if callable(fn):
                    key = str(fn() or "").strip()
            except Exception:
                pass
        return (key, "") if key else None
    if norm_engine == "azure-f0":
        key = str(cfg.get("azure_speech_key") or os.environ.get("AZURE_SPEECH_KEY") or "").strip()
        reg = str(cfg.get("azure_speech_region") or os.environ.get("AZURE_SPEECH_REGION") or DEFAULT_AZURE_BYOK_REGION).strip().lower() or DEFAULT_AZURE_BYOK_REGION
        if not key:
            try:
                import backend.tts_engine as _te
                fn = getattr(_te, "get_azure_speech_credentials", None)
                if callable(fn):
                    pair = fn()
                    if isinstance(pair, (tuple, list)) and len(pair) >= 1 and pair[0]:
                        key = str(pair[0]).strip()
                        if len(pair) >= 2 and pair[1]:
                            reg = str(pair[1]).strip().lower() or reg
            except Exception:
                pass
        return (key, reg) if key else None
    if norm_engine == "cartesia":
        key = str(cfg.get("cartesia_api_key") or os.environ.get("CARTESIA_API_KEY") or "").strip()
        return (key, "") if key else None
    return None


def resolve_tts_credentials(actor: ActorContext, engine: str) -> Optional[ResolvedCredential]:
    """
    Mathematical 3-way Owner-Key Firewall:
      - `actor.is_owner` -> resolves Owner vault/env credentials ONLY.
      - `actor.is_authenticated` (Non-Owner) -> resolves ONLY caller's BYOK vault
        for `google-chirp3-hd` or `azure-f0`; NEVER touches Owner env/vault,
        and ALWAYS returns `None` for `cartesia`.
      - Anonymous -> ALWAYS returns `None`.
    """
    norm_engine = normalize_cloud_engine_id(engine)
    if norm_engine not in ("google-chirp3-hd", "azure-f0", "cartesia"):
        return None

    if actor.is_owner:
        pair = _resolve_owner_cloud_secret(norm_engine)
        if not pair:
            return None
        api_key, reg = pair
        return ResolvedCredential(
            engine=norm_engine,
            key_source="owner",
            api_key=api_key,
            region=reg,
            user_hash=actor.uid_hash,
            cache_namespace="",
            allow_quota_debit=True,
            allow_owner_learning=True,
            scrub_values=(api_key,),
        )

    if actor.is_authenticated and actor.user_id:
        if norm_engine == "cartesia":
            return None
        byok_prov = "chirp3_hd" if norm_engine == "google-chirp3-hd" else "azure_f0"
        pair = get_user_byok_credentials(actor.user_id, byok_prov)
        if not pair:
            return None
        api_key, reg = pair
        return ResolvedCredential(
            engine=norm_engine,
            key_source="user_byok",
            api_key=api_key,
            region=reg if norm_engine == "azure-f0" else "",
            user_hash=actor.uid_hash,
            cache_namespace=f"user_{actor.uid_hash}",
            allow_quota_debit=False,
            allow_owner_learning=False,
            scrub_values=(api_key,),
        )

    return None


def resolve_studio_availability_for_actor(actor: ActorContext) -> Dict[str, Any]:
    """Returns exact Chirp 3: HD & Azure F0 availability strictly scoped to `actor`."""
    if actor.is_owner:
        from backend.quota_guard import is_provider_configured

        ch_ok = bool(
            is_provider_configured("google")
            or (resolve_tts_credentials(actor, "google-chirp3-hd") is not None)
        )
        az_ok = bool(
            is_provider_configured("azure")
            or (resolve_tts_credentials(actor, "azure-f0") is not None)
        )
        can_auto = bool(ch_ok or az_ok)
        return {
            "can_use_auto_mode": can_auto,
            "key_source": "owner" if can_auto else "none",
            "chirp_available": ch_ok,
            "azure_available": az_ok,
        }

    if actor.is_authenticated and actor.user_id:
        from backend.services.byok_vault import get_byok_status
        st = get_byok_status(actor.user_id)
        ch_ok = bool(st.get("chirp3_hd", {}).get("configured"))
        az_ok = bool(st.get("azure_f0", {}).get("configured"))
        can_auto = bool(ch_ok or az_ok)
        return {
            "can_use_auto_mode": can_auto,
            "key_source": "user_byok" if can_auto else "none",
            "chirp_available": ch_ok,
            "azure_available": az_ok,
        }

    return {
        "can_use_auto_mode": False,
        "key_source": "none",
        "chirp_available": False,
        "azure_available": False,
    }
