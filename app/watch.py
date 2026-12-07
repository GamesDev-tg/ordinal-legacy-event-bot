"""Fairness watch: finds accounts that win more than luck allows, and limits how fast a table can be probed.

Why: with a fair RNG, NO staking pattern (small bets first, big bets later, chasing, ramping) changes the
expected result. So a player who keeps winning big bets is either lucky or has an edge (forged results,
predictable randomness, multi-accounting). This module measures which, from the real ledger.

  analyze()        z-score of each player's real result vs what the games' known odds predict.
  check_behavior() per-player rate limit and stake-ramp limit (probe small, strike big).
  flag/clear       temporary table limit for suspects, reviewed by an admin.
"""
import math
import os
import statistics
import time
from typing import Any, Dict, List, Tuple
from fastapi import HTTPException
from app.config import settings
from app.database import is_postgres

# (expected multiplier per 1 staked, variance per 1 staked^2): conservative = higher mean, higher variance.
GAME_STATS: Dict[str, Tuple[float, float]] = {
    "dice": (0.95, 0.90), "coinflip": (0.9025, 0.90), "7up": (0.792, 2.81), "dart": (0.817, 0.86), "slots": (0.80, 0.60),
    "wheel": (0.90, 0.45), "crash": (0.90, 0.92), "rps": (0.90, 0.49), "roulette": (0.924, 0.90), "towers": (0.90, 0.88),
}
DEFAULT_STATS = (0.95, 1.10)           # mines, hilo, anything else
# Skill games vs an AI: results depend on how well you play, not on luck, so z-scores do not apply.
# A script with a solver can beat a weak AI every time, so they get their own win-rate check.
SKILL_GAMES = ("connect4", "sprint2048", "ludo")
SKILL_WIN_RATE, SKILL_MIN_GAMES = 0.70, 12     # break-even at 1.9x is 52.6%
WATCH_Z, SOFT2_Z, AUTO_Z, MIN_BETS_WATCH, MIN_BETS_AUTO, MIN_BETS_SOFT = 3.0, 3.5, 4.0, 40, 25, 20

RAMP_FLOOR = {"pearls": 1000.0, "tickets": 500.0}   # bets up to this are always allowed
RAMP_FACTOR, RAMP_HISTORY = 5.0, 10                  # above the floor: at most 5x your average of the last 10 bets


def _env_f(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


def _since(days: int) -> str:
    return f"NOW() - INTERVAL '{int(days)} day'" if is_postgres() else f"datetime('now','-{int(days)} day')"


def _ensure(conn) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS risk_flags (
        telegram_id BIGINT PRIMARY KEY, kind TEXT, z DOUBLE PRECISION, note TEXT, created DOUBLE PRECISION, cleared INTEGER DEFAULT 0)""")


# ------------------------------ analysis ------------------------------------
def _score(rows: List[Dict[str, Any]], min_bet: float) -> Dict[str, Any]:
    exp = var = net = wag = 0.0
    hi_exp = hi_var = hi_net = hi_wag = 0.0
    hi_n = 0
    stakes = [float(r["stake"]) for r in rows]
    med = statistics.median(stakes) if stakes else 0.0
    cut = max(2.0 * med, 2.0 * min_bet)
    for r in rows:
        s, p = float(r["stake"]), float(r["payout_amount"] or 0.0)
        mean, v = GAME_STATS.get(r["game_type"], DEFAULT_STATS)
        exp += s * mean; var += s * s * v; net += p; wag += s
        if s >= cut:
            hi_n += 1; hi_exp += s * mean; hi_var += s * s * v; hi_net += p; hi_wag += s
    z = (net - exp) / math.sqrt(var) if var > 0 else 0.0
    zh = (hi_net - hi_exp) / math.sqrt(hi_var) if hi_var > 0 and hi_n >= 10 else 0.0
    return {"bets": len(rows), "wagered": round(wag, 2), "returned": round(net, 2), "rtp": round(net / wag * 100, 1) if wag else 0.0,
            "z": round(z, 2), "high_bets": hi_n, "z_high": round(zh, 2), "rtp_high": round(hi_net / hi_wag * 100, 1) if hi_wag else 0.0,
            "profit": round(net - wag, 2)}


def analyze(conn, resource_type: str = "pearls", days: int = 7, min_bets: int = MIN_BETS_WATCH, only_user: int = 0) -> List[Dict[str, Any]]:
    min_bet = float(settings.SUPPORTED_RESOURCES[resource_type]["min_bet"])
    args: List[Any] = [resource_type]
    extra = ""
    if only_user:
        extra = " AND m.p1_id = ?"; args.append(int(only_user))
    rows = conn.execute(
        "SELECT m.p1_id AS uid, m.game_type, m.stake, m.payout_amount, COALESCE(NULLIF(u.username,''), NULLIF(u.first_name,''), CAST(m.p1_id AS TEXT)) AS name "
        "FROM bet_matches m LEFT JOIN users u ON u.telegram_id = m.p1_id "
        f"WHERE m.mode = 'bot' AND m.status = 'finished' AND m.resource_type = ? AND m.finished_at >= {_since(days)}{extra} "
        f"AND m.game_type NOT IN ({','.join(repr(g) for g in SKILL_GAMES)}) AND m.p1_id > 0", tuple(args)).fetchall()
    by: Dict[int, List[Dict[str, Any]]] = {}
    names: Dict[int, str] = {}
    for r in rows:
        by.setdefault(r["uid"], []).append(dict(r)); names[r["uid"]] = r["name"]
    out = []
    for uid, rs in by.items():
        if len(rs) < min_bets and not only_user:
            continue
        sc = _score(rs, min_bet); sc["telegram_id"] = uid; sc["name"] = names[uid]
        out.append(sc)
    out.sort(key=lambda d: max(d["z"], d["z_high"]), reverse=True)
    return out


_soft_cache: Dict[Tuple[int, str], Tuple[float, float]] = {}


def clear_cache() -> None:
    _soft_cache.clear()


def soft_factor(conn, telegram_id: int, resource_type: str) -> float:
    """Graduated response while evidence builds: z>=3.0 -> half the max bet, z>=3.5 -> a quarter.
    Recomputed from the ledger (cached 30s), so it relaxes by itself if the player's luck normalises."""
    key = (int(telegram_id), resource_type)
    hit = _soft_cache.get(key)
    if hit and time.time() - hit[0] < 30:
        return hit[1]
    f = 1.0
    try:
        res = analyze(conn, resource_type, days=7, min_bets=MIN_BETS_SOFT, only_user=telegram_id)
        if res and res[0]["bets"] >= MIN_BETS_SOFT:
            top = max(res[0]["z"], res[0]["z_high"])
            f = 0.25 if top >= SOFT2_Z else (0.5 if top >= WATCH_Z else 1.0)
    except Exception:
        f = 1.0
    _soft_cache[key] = (time.time(), f)
    return f


def skill_winners(conn, resource_type: str = "pearls", days: int = 7, min_games: int = SKILL_MIN_GAMES) -> List[Dict[str, Any]]:
    """Players who win skill games (Connect 4 / 2048 / Ludo vs AI) far more often than a human should."""
    rows = conn.execute(
        "SELECT m.p1_id AS uid, m.game_type, m.stake, m.payout_amount, COALESCE(NULLIF(u.username,''), NULLIF(u.first_name,''), CAST(m.p1_id AS TEXT)) AS name "
        "FROM bet_matches m LEFT JOIN users u ON u.telegram_id = m.p1_id "
        f"WHERE m.mode = 'bot' AND m.status = 'finished' AND m.resource_type = ? AND m.finished_at >= {_since(days)} "
        f"AND m.game_type IN ({','.join(repr(g) for g in SKILL_GAMES)}) AND m.p1_id > 0", (resource_type,)).fetchall()
    agg: Dict[Tuple[int, str], List[Any]] = {}
    for r in rows:
        a = agg.setdefault((r["uid"], r["game_type"]), [0, 0, 0.0, 0.0, r["name"]])
        a[0] += 1; a[1] += 1 if float(r["payout_amount"] or 0) > float(r["stake"]) else 0; a[2] += float(r["stake"]); a[3] += float(r["payout_amount"] or 0)
    out = [{"telegram_id": uid, "game": g, "games": a[0], "win_rate": round(a[1] / a[0] * 100, 1), "profit": round(a[3] - a[2], 2), "name": a[4]}
           for (uid, g), a in agg.items() if a[0] >= min_games and a[1] / a[0] >= SKILL_WIN_RATE]
    return sorted(out, key=lambda d: d["win_rate"], reverse=True)


def verdict(sc: Dict[str, Any]) -> str:
    top = max(sc["z"], sc["z_high"])
    if top >= AUTO_Z and sc["bets"] >= MIN_BETS_AUTO: return "RESTRICT"
    if top >= WATCH_Z and sc["bets"] >= MIN_BETS_SOFT: return "WATCH"
    return "ok"


# ------------------------------ flags ---------------------------------------
def is_restricted(conn, telegram_id: int) -> bool:
    _ensure(conn)
    return conn.execute("SELECT 1 FROM risk_flags WHERE telegram_id = ? AND cleared = 0 AND kind != 'freeze'", (int(telegram_id),)).fetchone() is not None


def is_frozen(conn, telegram_id: int) -> bool:
    """Frozen = no house bets, no PvP stakes, no tips, no withdrawals until an admin unfreezes."""
    _ensure(conn)
    return conn.execute("SELECT 1 FROM risk_flags WHERE telegram_id = ? AND cleared = 0 AND kind = 'freeze'", (int(telegram_id),)).fetchone() is not None


def set_flag(conn, telegram_id: int, z: float, note: str, kind: str = "auto") -> None:
    _ensure(conn)
    conn.execute("DELETE FROM risk_flags WHERE telegram_id = ?", (int(telegram_id),))
    conn.execute("INSERT INTO risk_flags (telegram_id, kind, z, note, created, cleared) VALUES (?, ?, ?, ?, ?, 0)",
                 (int(telegram_id), kind, float(z), note[:200], time.time()))


def clear_flag(conn, telegram_id: int) -> bool:
    _ensure(conn)
    cur = conn.execute("UPDATE risk_flags SET cleared = 1 WHERE telegram_id = ? AND cleared = 0", (int(telegram_id),))
    return cur.rowcount == 1


def list_flags(conn) -> List[Dict[str, Any]]:
    _ensure(conn)
    return [dict(r) for r in conn.execute("SELECT telegram_id, kind, z, note, created FROM risk_flags WHERE cleared = 0 ORDER BY created DESC").fetchall()]


def auto_review(conn, telegram_id: int, resource_type: str) -> None:
    """Called after a player's win: cheap re-check of just this player. Restricts on strong evidence."""
    try:
        _soft_cache.pop((int(telegram_id), resource_type), None)
        res = analyze(conn, resource_type, days=7, min_bets=MIN_BETS_AUTO, only_user=telegram_id)
        if res and verdict(res[0]) == "RESTRICT" and not is_restricted(conn, telegram_id):
            sc = res[0]
            set_flag(conn, telegram_id, max(sc["z"], sc["z_high"]), f"auto: z={sc['z']} z_high={sc['z_high']} rtp={sc['rtp']}% over {sc['bets']} bets")
    except Exception:
        pass


# ------------------------------ behaviour limits ----------------------------
def check_behavior(conn, telegram_id: int, resource_type: str, stake: float) -> None:
    """Rate limit and stake ramp. Both apply to bot (house) games only."""
    min_gap = _env_f("BET_MIN_GAP_SECONDS", 2.0)
    per_min = int(_env_f("BET_MAX_PER_MINUTE", 30))
    ramp_on = os.getenv("BET_STAKE_RAMP", "1") != "0"
    if min_gap > 0:
        sec = f"NOW() - INTERVAL '{int(min_gap)} second'" if is_postgres() else f"datetime('now','-{int(min_gap)} second')"
        if conn.execute(f"SELECT 1 FROM wallet_ledger WHERE telegram_id = ? AND tx_type = 'bet_lock' AND created_at > {sec} LIMIT 1", (telegram_id,)).fetchone():
            raise HTTPException(status_code=429, detail=f"Easy there: one bet every {int(min_gap)} seconds.")
    if per_min > 0:
        minute = "NOW() - INTERVAL '1 minute'" if is_postgres() else "datetime('now','-1 minute')"
        n = conn.execute(f"SELECT COUNT(*) AS c FROM wallet_ledger WHERE telegram_id = ? AND tx_type = 'bet_lock' AND created_at > {minute}", (telegram_id,)).fetchone()["c"]
        if n >= per_min:
            raise HTTPException(status_code=429, detail="Too many bets this minute. Take a short break.")
    floor = RAMP_FLOOR[resource_type]
    if ramp_on and stake > floor:
        hist = conn.execute("SELECT amount FROM wallet_ledger WHERE telegram_id = ? AND resource_type = ? AND tx_type = 'bet_lock' ORDER BY id DESC LIMIT ?",
                            (telegram_id, resource_type, RAMP_HISTORY)).fetchall()
        avg = sum(-float(h["amount"]) for h in hist) / len(hist) if hist else 0.0
        allowed = max(floor, RAMP_FACTOR * avg)
        if stake > allowed:
            raise HTTPException(status_code=400, detail=f"Big bets unlock gradually to protect the table: your max right now is {allowed:,.0f} {resource_type}. It rises as you play.")
