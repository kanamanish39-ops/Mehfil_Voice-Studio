"""
Mehfil Voice Studio - Zero-PII & Secret-Redacting Server Logger
===============================================================
Redacts OAuth tokens, gateway tokens, client secrets, cookies, Authorization
headers, email addresses, WhatsApp channel JIDs, and phone-like identifiers
before writing anything to runtime logs or HTTP error responses.
"""

from __future__ import annotations

import os
import re
from typing import Any, Tuple

_SECRET_ENV_KEYS: Tuple[str, ...] = (
    "TOKEN_ENCRYPTION_KEY",
    "SETTINGS_ENCRYPTION_KEY",
    "BYOK_ENCRYPTION_KEY",
    "SESSION_SECRET",
    "AUTH_SESSION_SECRET",
    "META_APP_SECRET",
    "INSTAGRAM_APP_SECRET",
    "GOOGLE_CLIENT_SECRET",
    "GOOGLE_CLOUD_TTS_API_KEY",
    "SUPABASE_SERVICE_ROLE_KEY",
    "R2_SECRET_ACCESS_KEY",
    "R2_ACCESS_KEY_ID",
    "WEBSITE_WEBHOOK_SECRET",
    "WHATSAPP_WEBHOOK_SECRET",
    "WHATSAPP_CHANNEL_JID",
    "OWNER_ALLOWED_INSTAGRAM_IDS",
    "OWNER_ALLOWED_IG_USERNAMES",
    "AZURE_SPEECH_KEY",
    "CARTESIA_API_KEY",
    "GEMINI_API_KEY",
)

_TOKEN_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\b(authorization\s*[:=]\s*bearer\s+)([^\s\"',;]+)"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\bbearer\s+([A-Za-z0-9._~+/=-]{12,})"), "Bearer [REDACTED]"),
    (re.compile(r"(?i)([?&](?:access_token|refresh_token|client_secret|code|token|key|api_key|secret|webhook_secret)=)([^&\s\"']+)"), r"\1[REDACTED]"),
    (re.compile(r"\bEAA[A-Za-z0-9]{16,}\b"), "[REDACTED_META_TOKEN]"),
    (re.compile(r"\bya29\.[A-Za-z0-9._-]{16,}\b"), "[REDACTED_GOOGLE_TOKEN]"),
    (re.compile(r"\bGOCSPX-[A-Za-z0-9_-]{12,}\b"), "[REDACTED_GOOGLE_SECRET]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{8,}\b"), "[REDACTED_JWT]"),
    (re.compile(r"\bAIza[A-Za-z0-9_-]{20,}\b"), "[REDACTED_GEMINI_KEY]"),
    (re.compile(r"\bAQ\.[A-Za-z0-9._-]{20,}\b"), "[REDACTED_GEMINI_KEY]"),
    (re.compile(r"\bsk_car_[A-Za-z0-9._-]{12,}\b"), "[REDACTED_CARTESIA_KEY]"),
    (re.compile(r"\bgAAAAA[A-Za-z0-9_=-]{20,}\b"), "[REDACTED_FERNET]"),
    (re.compile(r"\benc:gcm:v1:[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b"), "[REDACTED_CIPHER]"),
    (re.compile(r"\b[A-Za-z0-9._-]{4,64}@newsletter\b", re.IGNORECASE), "[REDACTED_CHANNEL]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    (re.compile(r"(?<!\w)\+?\d[\d\s-]{8,14}\d(?!\w)"), "[REDACTED_PHONE]"),
)


def redact_sensitive_text(value: Any, *, max_len: int = 800) -> str:
    """Scrubs configured secrets, vaulted API keys, OAuth tokens, emails, and IDs from text."""
    text = str(value or "")
    if not text:
        return ""

    for env_key in _SECRET_ENV_KEYS:
        raw_val = (os.environ.get(env_key) or "").strip()
        if not raw_val:
            continue
        if env_key in ("OWNER_ALLOWED_INSTAGRAM_IDS", "OWNER_ALLOWED_IG_USERNAMES"):
            for item in raw_val.split(","):
                clean_item = item.strip().lstrip("@")
                if len(clean_item) >= 4:
                    text = text.replace(clean_item, "[REDACTED]")
        elif len(raw_val) >= 6:
            text = text.replace(raw_val, "[REDACTED]")

    # Best-effort scrubbing of decrypted in-memory vaulted secrets (zero network I/O)
    try:
        from backend.services.owner_settings_vault import get_cached_vault_secrets_for_redaction
        for sec in get_cached_vault_secrets_for_redaction():
            if sec and len(sec) >= 6:
                text = text.replace(sec, "[REDACTED]")
    except Exception:
        pass

    for pattern, repl in _TOKEN_PATTERNS:
        text = pattern.sub(repl, text)

    if max_len > 0 and len(text) > max_len:
        text = text[:max_len] + "..."
    return text
