"""One-time ad tickets. The server decides when an ad started, so a script cannot claim instantly."""
import secrets
import time
from typing import Any, Dict
from fastapi import HTTPException
from app.config import settings
from app.database import get_db_connection

MAX_AGE_SECONDS = 600


def _ensure(conn) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS ad_tickets (
        token TEXT PRIMARY KEY, telegram_id BIGINT NOT NULL, created DOUBLE PRECISION NOT NULL, used INTEGER DEFAULT 0)""")


def start_ad(telegram_id: int) -> Dict[str, Any]:
    token = secrets.token_urlsafe(24)
    conn = get_db_connection()
    try:
        with conn:
            _ensure(conn)
            # a player can hold at most 3 open tickets, so tickets cannot be hoarded
            conn.execute("DELETE FROM ad_tickets WHERE telegram_id = ? AND (used = 1 OR created < ?)", (telegram_id, time.time() - MAX_AGE_SECONDS))
            n = conn.execute("SELECT COUNT(*) AS c FROM ad_tickets WHERE telegram_id = ? AND used = 0", (telegram_id,)).fetchone()["c"]
            if n >= 3:
                raise HTTPException(status_code=429, detail="Finish your current ad first.")
            conn.execute("INSERT INTO ad_tickets (token, telegram_id, created, used) VALUES (?, ?, ?, 0)", (token, telegram_id, time.time()))
    finally:
        conn.close()
    return {"success": True, "ticket": token, "wait_seconds": int(settings.AD_MIN_STEP_SECONDS)}


def consume_ticket(telegram_id: int, token: str) -> None:
    """Valid only if it is this player's, unused, old enough and not stale. One use only."""
    if not token:
        raise HTTPException(status_code=400, detail="Start the ad first.")
    conn = get_db_connection()
    try:
        with conn:
            _ensure(conn)
            row = conn.execute("SELECT created FROM ad_tickets WHERE token = ? AND telegram_id = ? AND used = 0", (token, telegram_id)).fetchone()
            if not row:
                raise HTTPException(status_code=400, detail="Ad ticket is invalid or already used.")
            age = time.time() - float(row["created"])
            if age < settings.AD_MIN_STEP_SECONDS:
                raise HTTPException(status_code=429, detail=f"Watch the full ad ({int(settings.AD_MIN_STEP_SECONDS - age) + 1}s remaining).")
            if age > MAX_AGE_SECONDS:
                raise HTTPException(status_code=400, detail="Ad ticket expired. Start a new ad.")
            claimed = conn.execute("UPDATE ad_tickets SET used = 1 WHERE token = ? AND used = 0", (token,))
            if claimed.rowcount != 1:
                raise HTTPException(status_code=400, detail="Ad ticket is invalid or already used.")
    finally:
        conn.close()
