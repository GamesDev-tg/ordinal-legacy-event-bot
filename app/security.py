"""Request guards: Telegram webhook secret and operator-only endpoints."""
import hashlib
import hmac
import os
from typing import Optional
from fastapi import HTTPException, Request
from app.config import settings


def _derive(label: str) -> str:
    return hashlib.sha256(f"ol-{label}:{settings.BOT_TOKEN or ''}".encode()).hexdigest()[:48]


def webhook_secret() -> str:
    """Secret Telegram must send in X-Telegram-Bot-Api-Secret-Token. Set WEBHOOK_SECRET, or it is
    derived from BOT_TOKEN (so nobody without the token can compute it)."""
    return os.getenv("WEBHOOK_SECRET", "").strip() or _derive("webhook")


def ops_secret() -> str:
    return os.getenv("OPS_SECRET", "").strip() or _derive("ops")


def _is_mock() -> bool:
    tok = (settings.BOT_TOKEN or "").lower()
    return (not tok) or "mock" in tok or tok == "test"


def _eq(a: str, b: str) -> bool:
    return bool(a) and bool(b) and hmac.compare_digest(a.encode(), b.encode())


def verify_webhook(request: Request) -> None:
    """Reject forged Telegram updates."""
    if _is_mock() or os.getenv("ALLOW_UNSIGNED_WEBHOOK", "") == "1":
        return
    if not _eq(request.headers.get("x-telegram-bot-api-secret-token", ""), webhook_secret()):
        raise HTTPException(status_code=403, detail="Forbidden")


def guard_ops(request: Request) -> None:
    """Operator-only endpoint. Allowed with: Authorization: Bearer <CRON_SECRET> (Vercel cron),
    header x-ops-key / ?key= equal to OPS_SECRET, or a signed Telegram login of an admin."""
    if _is_mock():
        return
    cron = os.getenv("CRON_SECRET", "").strip()
    bearer = request.headers.get("authorization", "")
    if cron and bearer.startswith("Bearer ") and _eq(bearer[7:], cron):
        return
    key = request.headers.get("x-ops-key", "") or request.query_params.get("key", "")
    if _eq(key, ops_secret()) or (cron and _eq(key, cron)):
        return
    try:
        from app.auth import identify_caller
        from app.database import get_all_admin_ids
        uid = identify_caller(bearer or None, request.headers.get("x-telegram-id"))
        if uid in get_all_admin_ids():
            return
    except HTTPException:
        pass
    raise HTTPException(status_code=403, detail="Forbidden")
