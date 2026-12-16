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
    "SESSION_SECRET",
    "META_APP_SECRET",
    "INSTAGRAM_APP_SECRET",
    "GOOGLE_CLIENT_SECRET",
    "SUPABASE_SERVICE_ROLE_KEY",
    "R2_SECRET_ACCESS_KEY",
    "R2_ACCESS_KEY_ID",
    "WHATSAPP_GATEWAY_TOKEN",
    "WHATSAPP_INSTANCE_ID",
    "WHATSAPP_CHANNEL_JID",
    "OWNER_ALLOWED_EMAILS",
    "AZURE_SPEECH_KEY",
)

_TOKEN_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\b(authorization\s*[:=]\s*bearer\s+)([^\s\"',;]+)"), r"\1[REDACTED]"),
    (re.compile(r"(?i)\bbearer\s+([A-Za-z0-9._~+/=-]{12,})"), "Bearer [REDACTED]"),
    (re.compile(r"(?i)([?&](?:access_token|refresh_token|client_secret|code|token|key|api_key)=)([^&\s\"']+)"), r"\1[REDACTED]"),
    (re.compile(r"\bEAA[A-Za-z0-9]{16,}\b"), "[REDACTED_META_TOKEN]"),
    (re.compile(r"\bya29\.[A-Za-z0-9._-]{16,}\b"), "[REDACTED_GOOGLE_TOKEN]"),
    (re.compile(r"\bGOCSPX-[A-Za-z0-9_-]{12,}\b"), "[REDACTED_GOOGLE_SECRET]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{8,}\b"), "[REDACTED_JWT]"),
    (re.compile(r"\benc:gcm:v1:[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b"), "[REDACTED_CIPHER]"),
    (re.compile(r"\b[A-Za-z0-9._-]{4,64}@newsletter\b", re.IGNORECASE), "[REDACTED_CHANNEL]"),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    (re.compile(r"(?<!\w)\+?\d[\d\s-]{8,14}\d(?!\w)"), "[REDACTED_PHONE]"),
)


def redact_sensitive_text(value: Any, *, max_len: int = 800) -> str:
    """Scrubs configured secrets, OAuth tokens, emails, and channel IDs from log/error text."""
    text = str(value or "")
    if not text:
        return ""

    for env_key in _SECRET_ENV_KEYS:
        raw_val = (os.environ.get(env_key) or "").strip()
        if not raw_val:
            continue
        if env_key == "OWNER_ALLOWED_EMAILS":
            for item in raw_val.split(","):
                clean_item = item.strip()
                if len(clean_item) >= 4:
                    text = text.replace(clean_item, "[REDACTED]")
        elif len(raw_val) >= 6:
            text = text.replace(raw_val, "[REDACTED]")

    for pattern, repl in _TOKEN_PATTERNS:
        text = pattern.sub(repl, text)

    if max_len > 0 and len(text) > max_len:
        text = text[:max_len] + "..."
    return text


def log_security_event(tag: str, message: str) -> None:
    """Writes a redacted single-line diagnostic event to server logs."""
    clean_tag = re.sub(r"[^A-Z0-9_-]", "", (tag or "SEC").upper())[:32] or "SEC"
    print(f"[{clean_tag}] {redact_sensitive_text(message)}")
