"""
Mehfil Voice Studio - Dual Payment Gateway (Razorpay India + Dodo Global)
==========================================================================
Supports:
- Razorpay (INR): Creator Pro (Rs 399/mo) & Credit Pack (Rs 99 for 10 credits)
  with HMAC-SHA256 signature verification.
- Dodo Payments (USD): Creator Pro Global ($7/mo) & Credit Pack ($3 for 10 credits)
  with Standard Webhooks HMAC verification.
Both gateways write idempotently via supabase_service.apply_payment_credit.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from typing import Any, Dict, Optional

import requests

from backend.services.supabase_service import apply_payment_credit

PRICING_CATALOG: Dict[str, Dict[str, Any]] = {
    "pro_inr": {
        "id": "pro_inr",
        "gateway": "razorpay",
        "title": "Creator Pro (India • Monthly)",
        "amount_display": "₹399/mo",
        "amount_minor": 39900,
        "amount_major": 399.0,
        "currency": "INR",
        "credits_added": 50,
        "plan_granted": "pro",
        "description": "Unlimited Pro exports without watermark + 50 monthly Reel publish credits",
    },
    "credits_10_inr": {
        "id": "credits_10_inr",
        "gateway": "razorpay",
        "title": "10 Reel & Export Credits (India)",
        "amount_display": "₹99",
        "amount_minor": 9900,
        "amount_major": 99.0,
        "currency": "INR",
        "credits_added": 10,
        "plan_granted": None,
        "description": "10 watermark-free HD Reel/Card exports or direct Instagram publishes",
    },
    "pro_usd": {
        "id": "pro_usd",
        "gateway": "dodo",
        "title": "Creator Pro Global (Monthly)",
        "amount_display": "$7/mo",
        "amount_minor": 700,
        "amount_major": 7.0,
        "currency": "USD",
        "credits_added": 50,
        "plan_granted": "pro",
        "description": "Watermark-free global Pro access + 50 monthly Reel publish credits",
    },
    "credits_10_usd": {
        "id": "credits_10_usd",
        "gateway": "dodo",
        "title": "10 Global Credits",
        "amount_display": "$3",
        "amount_minor": 300,
        "amount_major": 3.0,
        "currency": "USD",
        "credits_added": 10,
        "plan_granted": None,
        "description": "10 watermark-free Reel/Card exports or Instagram publishes",
    },
}


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


def is_razorpay_configured() -> bool:
    return bool(_env("RAZORPAY_KEY_ID") and _env("RAZORPAY_KEY_SECRET"))


def is_dodo_configured() -> bool:
    return bool(_env("DODO_PAYMENTS_API_KEY") and (_env("DODO_PRODUCT_PRO_ID") or _env("DODO_PRODUCT_CREDITS_ID")))


def get_payments_public_config() -> Dict[str, Any]:
    return {
        "razorpay_configured": is_razorpay_configured(),
        "razorpay_key_id": _env("RAZORPAY_KEY_ID"),
        "dodo_configured": is_dodo_configured(),
        "catalog": PRICING_CATALOG,
    }


def create_razorpay_order(user_id: str, package_id: str) -> Dict[str, Any]:
    if package_id not in ("pro_inr", "credits_10_inr"):
        raise ValueError("Invalid Razorpay package_id. Choose 'pro_inr' or 'credits_10_inr'.")
    if not is_razorpay_configured():
        raise RuntimeError("Razorpay keys (RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET) are not configured in .env.local.")

    pkg = PRICING_CATALOG[package_id]
    key_id = _env("RAZORPAY_KEY_ID")
    key_secret = _env("RAZORPAY_KEY_SECRET")
    receipt = f"mehfil_{package_id}_{int(time.time())}"

    resp = requests.post(
        "https://api.razorpay.com/v1/orders",
        auth=(key_id, key_secret),
        json={
            "amount": pkg["amount_minor"],
            "currency": pkg["currency"],
            "receipt": receipt[:40],
            "notes": {"user_id": user_id, "package_id": package_id},
        },
        timeout=15,
    )
    data = resp.json() if resp.content else {}
    if resp.status_code >= 400 or not data.get("id"):
        err_msg = ((data.get("error") or {}).get("description")) or f"Razorpay order creation failed ({resp.status_code})."
        raise RuntimeError(err_msg)

    return {
        "success": True,
        "key_id": key_id,
        "order_id": data["id"],
        "amount": data["amount"],
        "currency": data["currency"],
        "package": pkg,
    }


def verify_razorpay_signature(order_id: str, payment_id: str, signature: str, secret: str) -> bool:
    expected = hmac.new(
        secret.encode("utf-8"),
        f"{order_id}|{payment_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, (signature or "").strip())


def verify_and_credit_razorpay(
    *,
    user_id: str,
    razorpay_order_id: str,
    razorpay_payment_id: str,
    razorpay_signature: str,
    package_id: str,
) -> Dict[str, Any]:
    if package_id not in ("pro_inr", "credits_10_inr"):
        raise ValueError("Invalid Razorpay package_id.")
    secret = _env("RAZORPAY_KEY_SECRET")
    if not secret:
        raise RuntimeError("RAZORPAY_KEY_SECRET is not configured.")
    if not verify_razorpay_signature(razorpay_order_id, razorpay_payment_id, razorpay_signature, secret):
        raise ValueError("Razorpay HMAC-SHA256 payment signature verification failed.")

    pkg = PRICING_CATALOG[package_id]
    res = apply_payment_credit(
        user_id=user_id,
        gateway="razorpay",
        gateway_payment_id=razorpay_payment_id,
        amount_paid=pkg["amount_major"],
        currency=pkg["currency"],
        credits_added=pkg["credits_added"],
        plan_granted=pkg["plan_granted"],
        metadata={"order_id": razorpay_order_id, "package_id": package_id},
    )
    return {"success": True, "package_id": package_id, **res}


def create_dodo_checkout(
    *,
    user_id: str,
    email: str,
    full_name: str,
    package_id: str,
    return_url: str,
) -> Dict[str, Any]:
    if package_id not in ("pro_usd", "credits_10_usd"):
        raise ValueError("Invalid Dodo package_id. Choose 'pro_usd' or 'credits_10_usd'.")
    api_key = _env("DODO_PAYMENTS_API_KEY")
    if not api_key:
        raise RuntimeError("DODO_PAYMENTS_API_KEY is not configured in .env.local.")

    product_id = _env("DODO_PRODUCT_PRO_ID") if package_id == "pro_usd" else _env("DODO_PRODUCT_CREDITS_ID")
    if not product_id:
        raise RuntimeError(
            f"Missing {'DODO_PRODUCT_PRO_ID' if package_id == 'pro_usd' else 'DODO_PRODUCT_CREDITS_ID'} in .env.local."
        )

    env_mode = _env("DODO_PAYMENTS_ENV", "test_mode").lower()
    base_url = "https://live.dodopayments.com" if env_mode in ("live", "live_mode", "production") else "https://test.dodopayments.com"
    resp = requests.post(
        f"{base_url}/checkouts",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json={
            "product_cart": [{"product_id": product_id, "quantity": 1}],
            "customer": {"email": email or "creator@mehfilvoicestudio.com", "name": full_name or "Mehfil Creator"},
            "return_url": return_url,
            "metadata": {"user_id": user_id, "package_id": package_id},
        },
        timeout=15,
    )
    data = resp.json() if resp.content else {}
    checkout_url = data.get("checkout_url") or data.get("url")
    if resp.status_code >= 400 or not checkout_url:
        raise RuntimeError(data.get("message") or data.get("error") or f"Dodo checkout creation failed ({resp.status_code}).")

    return {
        "success": True,
        "checkout_url": checkout_url,
        "session_id": data.get("session_id") or data.get("id", ""),
        "package": PRICING_CATALOG[package_id],
    }


def verify_dodo_webhook_signature(raw_body: bytes, headers: Dict[str, str], secret: str) -> bool:
    """Verifies Standard Webhooks / Dodo Payments HMAC-SHA256 signature."""
    norm = {k.lower(): v for k, v in headers.items()}
    sig_header = norm.get("webhook-signature", "")
    msg_id = norm.get("webhook-id", "")
    timestamp = norm.get("webhook-timestamp", "")
    if not sig_header:
        return False

    secret_bytes = base64.b64decode(secret[6:]) if secret.startswith("whsec_") else secret.encode("utf-8")
    if msg_id and timestamp:
        signed_payload = f"{msg_id}.{timestamp}.".encode("utf-8") + raw_body
        expected_b64 = base64.b64encode(hmac.new(secret_bytes, signed_payload, hashlib.sha256).digest()).decode("utf-8")
        for token in sig_header.split():
            if "," in token:
                _, val = token.split(",", 1)
                if hmac.compare_digest(expected_b64, val.strip()):
                    return True

    expected_hex = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected_hex, sig_header.strip())


def handle_dodo_webhook(raw_body: bytes, headers: Dict[str, str]) -> Dict[str, Any]:
    secret = _env("DODO_WEBHOOK_SECRET")
    if not secret:
        raise RuntimeError("DODO_WEBHOOK_SECRET is not configured.")
    if not verify_dodo_webhook_signature(raw_body, headers, secret):
        raise ValueError("Invalid Dodo webhook signature.")

    payload = json.loads(raw_body.decode("utf-8"))
    event_type = (payload.get("type") or payload.get("event_type") or "").lower()
    data = payload.get("data") or payload
    metadata = data.get("metadata") or payload.get("metadata") or {}
    user_id = metadata.get("user_id", "")
    package_id = metadata.get("package_id", "credits_10_usd")

    if event_type not in ("payment.succeeded", "subscription.active", "subscription.renewed", "checkout.completed"):
        return {"success": True, "ignored": True, "event_type": event_type}

    if not user_id:
        raise ValueError("Webhook metadata missing user_id.")
    pkg = PRICING_CATALOG.get(package_id, PRICING_CATALOG["credits_10_usd"])
    payment_id = str(
        data.get("payment_id")
        or data.get("subscription_id")
        or data.get("id")
        or headers.get("webhook-id")
        or ""
    )
    res = apply_payment_credit(
        user_id=user_id,
        gateway="dodo",
        gateway_payment_id=payment_id,
        amount_paid=pkg["amount_major"],
        currency=pkg["currency"],
        credits_added=pkg["credits_added"],
        plan_granted=pkg["plan_granted"],
        metadata={"event_type": event_type, "package_id": package_id},
    )
    return {"success": True, "event_type": event_type, "package_id": package_id, **res}
