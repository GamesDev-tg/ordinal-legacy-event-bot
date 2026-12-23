"""House-risk controls driven by the REAL vault, not by bookkeeping.

position = real holdings - everything players are owed.  It is the only money the house can lose without
defaulting on somebody else's balance, so every limit below is a percentage of it:

  * per-bet exposure    : the most the house can lose on one bet           3% of position
  * open exposure       : all unfinished bets together (Mines, Blackjack)  10% of position
  * player daily win cap: one player's net winnings in 24h                 10% of position
  * drawdown breaker    : house down over 24h -> limits shrink             >=8% half, >=15% quarter
  * position <= 0       : house tables CLOSED (PvP duels stay open) until the vault is rebalanced

Admins record the real balance of the deposit account with  /vault set pearls 3200  (the anchor). Deposits
and withdrawals after that moment are added automatically.
"""
import os
import time
from typing import Any, Dict, Optional, Tuple
from fastapi import HTTPException
from app.config import settings
from app.database import is_postgres, get_system_setting

# Highest total return (x stake) a game can pay. Exposure per bet = stake x (this - 1).
MAX_MULT: Dict[str, float] = {
    "coinflip": 1.85, "dice": 1.85, "7up": 4.5, "dart": 2.5, "slots": 4.0, "wheel": 1.9, "crash": 1.9,
    "rps": 1.7, "roulette": 1.9, "towers": 5.0, "mines": 5.0, "hilo": 1.9, "blackjack": 3.8,
    "connect4": 1.9, "sprint2048": 1.9, "ludo": 1.9,
}
PER_BET_SHARE, OPEN_SHARE, PLAYER_DAY_SHARE = 0.03, 0.10, 0.10
CAUTION_AT, PROTECT_AT = 0.08, 0.15
CAUTION_FACTOR, PROTECT_FACTOR = 0.5, 0.25
RES = ("pearls", "tickets")
_cache: Dict[str, Tuple[float, Any]] = {}


def _since(days: int = 1) -> str:
    return f"NOW() - INTERVAL '{days} day'" if is_postgres() else f"datetime('now','-{days} day')"


def _cached(key: str, ttl: float, fn):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    val = fn()
    _cache[key] = (time.time(), val)
    return val


def clear_cache() -> None:
    _cache.clear()


# ------------------------------- vault position -------------------------------
def holdings_and_liabilities(conn, res: str) -> Dict[str, Any]:
    anchor = get_system_setting(f"holdings_{res}", None)
    if anchor is not None and str(anchor).strip() != "":
        lid = int(float(get_system_setting(f"holdings_{res}_lid", "0") or 0))
        dep = conn.execute("SELECT COALESCE(SUM(amount),0) s FROM wallet_ledger WHERE id > ? AND resource_type = ? AND tx_type = 'deposit' AND amount > 0", (lid, res)).fetchone()["s"]
        wd = conn.execute("SELECT COALESCE(SUM(-amount),0) s FROM wallet_ledger WHERE id > ? AND resource_type = ? AND (tx_type = 'withdraw' OR (tx_type = 'admin_credit' AND amount < 0))", (lid, res)).fetchone()["s"]
        holdings, anchored = float(anchor) + float(dep or 0) - float(wd or 0), True
    else:
        dep = conn.execute("SELECT COALESCE(SUM(amount),0) s FROM wallet_ledger WHERE resource_type = ? AND tx_type = 'deposit' AND amount > 0", (res,)).fetchone()["s"]
        wd = conn.execute("SELECT COALESCE(SUM(-amount),0) s FROM wallet_ledger WHERE resource_type = ? AND (tx_type = 'withdraw' OR (tx_type = 'admin_credit' AND amount < 0))", (res,)).fetchone()["s"]
        holdings, anchored = float(dep or 0) - float(wd or 0), False
    w = conn.execute(f"SELECT COALESCE(SUM({res}_balance),0) b, COALESCE(SUM({res}_locked),0) l FROM resource_wallets").fetchone()
    conv = conn.execute("SELECT COALESCE(SUM(-amount),0) s FROM wallet_ledger WHERE resource_type = ? AND tx_type = 'convert'", (res,)).fetchone()["s"]
    liabilities = float(w["b"] or 0) + float(w["l"] or 0) + float(conv or 0)   # converted resources stay reserved for the enchants owed
    return {"holdings": round(holdings, 2), "liabilities": round(liabilities, 2), "position": round(holdings - liabilities, 2), "anchored": anchored}


def house_position(conn, res: str) -> Dict[str, Any]:
    return _cached(f"pos:{res}", 10, lambda: holdings_and_liabilities(conn, res))


def house_net_24h(conn, res: str) -> float:
    def q():
        r = conn.execute("SELECT COALESCE(SUM(stake - COALESCE(payout_amount, 0)), 0) AS s FROM bet_matches "
                         f"WHERE mode = 'bot' AND resource_type = ? AND status = 'finished' AND finished_at >= {_since(1)}", (res,)).fetchone()
        return float(r["s"] or 0.0)
    return _cached(f"net:{res}", 20, q)


def open_exposure(conn, res: str) -> float:
    def q():
        tot = 0.0
        for r in conn.execute("SELECT game_type, stake FROM bet_matches WHERE mode = 'bot' AND resource_type = ? AND status = 'active'", (res,)).fetchall():
            tot += float(r["stake"]) * (MAX_MULT.get(r["game_type"], 1.9) - 1.0)
        return tot
    return _cached(f"open:{res}", 5, q)


def player_net_24h(conn, player_id: int, res: str) -> float:
    r = conn.execute("SELECT COALESCE(SUM(COALESCE(payout_amount,0) - stake), 0) AS s FROM bet_matches WHERE mode = 'bot' AND p1_id = ? AND resource_type = ? "
                     f"AND status = 'finished' AND finished_at >= {_since(1)}", (player_id, res)).fetchone()
    return float(r["s"] or 0.0)


# ------------------------------- table state ----------------------------------
def risk_level(conn, res: str, position: Optional[float] = None) -> Tuple[str, float, float]:
    pos = house_position(conn, res)["position"] if position is None else position
    net = house_net_24h(conn, res)
    if pos <= 0:
        return "closed", 0.0, net
    if net <= -PROTECT_AT * pos:
        return "protect", PROTECT_FACTOR, net
    if net <= -CAUTION_AT * pos:
        return "caution", CAUTION_FACTOR, net
    return "normal", 1.0, net


def profit_units_for(game_type: str, override: Optional[float] = None) -> float:
    if override is not None:
        return max(0.05, float(override))
    return max(0.05, MAX_MULT.get(game_type, 1.9) - 1.0)


def table_state(conn, res: str, game_type: str, profit_units: Optional[float] = None) -> Dict[str, Any]:
    """Current max stake for a bet whose worst-case profit is `profit_units` x stake."""
    if os.getenv("FREE_PLAY_MODE", "true").lower() == "true":
        cap = float(settings.SUPPORTED_RESOURCES[res]["max_bot_bet"])
        return {"limit": cap, "level": "normal", "reason": "free_play", "position": 100000.0, "net24": 0.0, "anchored": True}
    pu = profit_units_for(game_type, profit_units)
    pos = house_position(conn, res)
    level, factor, net = risk_level(conn, res, pos["position"])
    if level == "closed":
        return {"limit": 0.0, "level": level, "reason": "closed", "position": pos["position"], "net24": net, "anchored": pos["anchored"]}
    per_bet = PER_BET_SHARE * pos["position"] * factor
    open_room = max(0.0, OPEN_SHARE * pos["position"] - open_exposure(conn, res))
    limit = min(per_bet, open_room) / pu
    cap = float(settings.SUPPORTED_RESOURCES[res]["max_bot_bet"])
    return {"limit": round(min(limit, cap), 2), "level": level, "reason": "exposure", "position": pos["position"], "net24": net, "anchored": pos["anchored"]}


def check_bet(conn, player_id: int, res: str, stake: float, game_type: str, profit_units: Optional[float] = None) -> Dict[str, Any]:
    """Raises if the house cannot safely take this bet. Returns the table state (for soft limits)."""
    st = table_state(conn, res, game_type, profit_units)
    min_bet = float(settings.SUPPORTED_RESOURCES[res]["min_bet"])
    if st["level"] == "closed":
        raise HTTPException(status_code=400, detail="The house tables are closed while the vault rebalances. PvP duels are open: play a friend instead.")
    if st["limit"] < min_bet:
        raise HTTPException(status_code=400, detail=f"This game needs a bigger house bankroll right now (table max {st['limit']:g} < minimum bet {min_bet:g}). Try a lower-payout game or PvP.")
    pos = st["position"]
    if player_net_24h(conn, player_id, res) >= PLAYER_DAY_SHARE * pos:
        raise HTTPException(status_code=400, detail="You've reached today's winning limit on house games. It resets within 24h. PvP duels are not limited.")
    return st


def daily_win_cap(conn, res: str) -> float:
    return round(PLAYER_DAY_SHARE * max(0.0, house_position(conn, res)["position"]), 2)


# ------------------------------- withdrawals ----------------------------------
def withdrawals_open(conn, res: str) -> Tuple[bool, str]:
    p = house_position(conn, res)
    if p["position"] < 0:
        ratio = (p["holdings"] / p["liabilities"] * 100) if p["liabilities"] > 0 else 0
        return False, f"The vault is rebalancing (coverage {ratio:.0f}%). Withdrawals reopen automatically once it is fully covered."
    return True, ""


# ------------------------------- ad budget ------------------------------------
def ad_daily_budget(resource_type: str) -> float:
    env = os.getenv("AD_DAILY_BUDGET_PEARLS" if resource_type == "pearls" else "AD_DAILY_BUDGET_TICKETS", "")
    if env.strip():
        return float(env)
    return 5000.0 if resource_type == "pearls" else 2500.0


def check_ad_budget(conn, resource_type: str, reward: float) -> None:
    day = "CURRENT_DATE" if is_postgres() else "date('now')"
    r = conn.execute("SELECT COALESCE(SUM(amount), 0) AS s FROM wallet_ledger WHERE tx_type = 'ad_reward' "
                     f"AND resource_type = ? AND created_at >= {day}", (resource_type,)).fetchone()
    if float(r["s"] or 0.0) + float(reward) > ad_daily_budget(resource_type):
        raise HTTPException(status_code=429, detail="Today's free packs are all claimed. New packs open tomorrow!")
