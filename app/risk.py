"""House-risk controls: table limits that follow the bankroll, a drawdown breaker, and an ad budget.

Goal: players can always play and enjoy, but no single bet or bad day can drain the house.
  * exposure cap  - the most the house can LOSE on one bet is capped (stake x (max multiplier - 1)).
  * drawdown breaker - if the house is down over the last 24h, table limits shrink (never to zero).
  * ad budget     - free ad packs can only mint a fixed amount per day, however many accounts exist.
"""
import os
import time
from typing import Dict, Tuple
from fastapi import HTTPException
from app.config import settings
from app.database import is_postgres

# Highest multiplier each game can pay (used for exposure).
MAX_MULT: Dict[str, float] = {
    "coinflip": 1.9, "dice": 1.9, "7up": 4.5, "dart": 2.5, "slots": 4.0, "wheel": 1.9, "crash": 1.9,
    "rps": 1.7, "roulette": 1.9, "towers": 1.9, "mines": 1.9, "hilo": 1.9, "connect4": 1.9, "sprint2048": 1.9, "ludo": 1.9,
}
# Most profit the house will risk on ONE bet when its reserve is empty (grows with the reserve).
STARTER_BUDGET = {"pearls": 250.0, "tickets": 125.0}
EXPOSURE_RESERVE_SHARE = 0.05      # + 5% of a positive reserve
CAUTION_FACTOR, PROTECT_FACTOR = 0.5, 0.1

_cache: Dict[str, Tuple[float, float]] = {}


def _since(days: int = 1) -> str:
    return f"NOW() - INTERVAL '{days} day'" if is_postgres() else f"datetime('now','-{days} day')"


def house_net_24h(conn, resource_type: str) -> float:
    """Positive = house is up, negative = house is down (bot games, last 24h, real players only)."""
    key = f"net:{resource_type}"
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < 20:
        return hit[1]
    r = conn.execute(
        "SELECT COALESCE(SUM(stake - COALESCE(payout_amount, 0)), 0) AS s FROM bet_matches "
        f"WHERE mode = 'bot' AND resource_type = ? AND status = 'finished' AND finished_at >= {_since(1)} "
        "AND NOT (p1_id BETWEEN 900000000 AND 999999999)", (resource_type,)).fetchone()
    val = float(r["s"] or 0.0)
    _cache[key] = (time.time(), val)
    return val


def clear_cache() -> None:
    _cache.clear()


def risk_level(conn, resource_type: str, reserve: float) -> Tuple[str, float, float]:
    """Returns (level, factor, net24h)."""
    starter = STARTER_BUDGET[resource_type]
    pos = max(0.0, float(reserve or 0.0))
    net = house_net_24h(conn, resource_type)
    if net <= -(5 * starter + 0.25 * pos):
        return "protect", PROTECT_FACTOR, net
    if net <= -(2 * starter + 0.10 * pos):
        return "caution", CAUTION_FACTOR, net
    return "normal", 1.0, net


def exposure_cap(resource_type: str, game_type: str, reserve: float) -> float:
    budget = STARTER_BUDGET[resource_type] + EXPOSURE_RESERVE_SHARE * max(0.0, float(reserve or 0.0))
    profit_mult = max(0.1, MAX_MULT.get(game_type, 1.9) - 1.0)
    return budget / profit_mult


def max_stake(conn, resource_type: str, game_type: str, reserve: float, base_limit: float) -> Tuple[float, str]:
    """Final table limit for one bet, and the current risk level."""
    cfg = settings.SUPPORTED_RESOURCES[resource_type]
    level, factor, _ = risk_level(conn, resource_type, reserve)
    limit = min(base_limit, exposure_cap(resource_type, game_type, reserve)) * factor
    return round(max(limit, float(cfg["min_bet"])), 2), level


# ----------------------------- ad budget --------------------------------
def ad_daily_budget(resource_type: str) -> float:
    env = os.getenv("AD_DAILY_BUDGET_PEARLS" if resource_type == "pearls" else "AD_DAILY_BUDGET_TICKETS", "")
    if env.strip():
        return float(env)
    return 5000.0 if resource_type == "pearls" else 2500.0


def check_ad_budget(conn, resource_type: str, reward: float) -> None:
    """Free ad packs are paid from a fixed daily budget so farming with many accounts is bounded."""
    day = "CURRENT_DATE" if is_postgres() else "date('now')"
    r = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) AS s FROM wallet_ledger WHERE tx_type = 'ad_reward' "
        f"AND resource_type = ? AND created_at >= {day}", (resource_type,)).fetchone()
    if float(r["s"] or 0.0) + float(reward) > ad_daily_budget(resource_type):
        raise HTTPException(status_code=429, detail="Today's free packs are all claimed. New packs open tomorrow!")
