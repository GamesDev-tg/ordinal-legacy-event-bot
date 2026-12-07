"""Fairness, history and player-protection tools for the Betting Arena.

* get_odds_table()       - the TRUE win chance / payout / RTP of every game.
* get_bet_history()      - a player's recent bets straight from the ledger.
* set_player_limits()    - daily loss limit + self-exclusion chosen by the player.
* check_player_limits()  - called before every stake is locked.
"""
import time
from typing import Any, Dict, List, Optional
from fastapi import HTTPException
from app.database import get_db_connection, is_postgres

COOLING_OFF_SECONDS = 24 * 3600     # raising / removing a limit takes 24h; lowering is instant
EXCLUSION_CHOICES_DAYS = (1, 7, 30)

# Values below are exact math from betting_engine.py (see tests/test_odds_table.py).
_ODDS: List[Dict[str, Any]] = [
    {"id": "dice", "name": "High-Low & Odd-Even Dice", "win_chance": 50.0, "payout": 1.90, "rtp": 95.0,
     "note": "Fair 1d6. High 4-6, Low 1-3, Odd, Even."},
    {"id": "mines", "name": "Cyber Mines", "win_chance": "depends on mines", "payout": "up to 5x", "rtp": "90% at every cash-out",
     "note": "Pick 3-12 mines on a 25-tile board and reveal as many safe tiles as you like. Each safe tile pays the true odds x 90%, capped at 5x (the hand then cashes out for you)."},
    {"id": "coinflip", "name": "Cyber Coinflip", "win_chance": 47.5, "payout": 1.90, "rtp": 90.25,
     "note": "Fixed 47.5% chance. Heads or tails makes no difference."},
    {"id": "roulette", "name": "Roulette (colour & table bets)", "win_chance": 48.6, "payout": "1.9x colour/odd/even/low/high", "rtp": 92.4,
     "note": "European wheel, 37 pockets, zero is green. Red/Black/Odd/Even/Low/High 1.9x (92.4%), Dozens 2.7x (87.6%), single number 30x (81.1%). Several chips per spin allowed; 0 loses every outside bet."},
    {"id": "towers", "name": "Towers", "win_chance": "75% per floor", "payout": "1.2x to 5x (1-6 floors)", "rtp": "89-90% at every height",
     "note": "You choose 1-6 floors. Each floor has 4 doors and 1 trap. Pays 1.2 / 1.6 / 2.13 / 2.84 / 3.79 / 5.0x."},
    {"id": "rps", "name": "Rock Paper Scissors vs House", "win_chance": 33.3, "payout": "1.7x win, tie refunds", "rtp": 90.0,
     "note": "The house throws a random move, so no move is better. Win 1/3, tie 1/3 (stake back), lose 1/3."},
    {"id": "blackjack", "name": "Blackjack", "win_chance": "~43% win, ~9% push", "payout": "1.9x win, 2.2x natural 21, push refunds", "rtp": "93.5% perfect play / ~88% casual",
     "note": "Dealer stands on all 17s. Double on first two cards. No split or insurance. Fresh 6-deck shoe every hand, so counting cards does not help."},
    {"id": "dart", "name": "Dart", "win_chance": 50.0, "payout": "2.5x bullseye / 1.2x inner", "rtp": 81.7,
     "note": "Bullseye 1 in 6, inner ring 2 in 6, otherwise lose."},
    {"id": "slots", "name": "Slots", "win_chance": 62.5, "payout": "1.1x / 2.5x / 4.0x", "rtp": 79.8,
     "note": "Pairs 1.1x (56%), triples 2.5x (5%), 777 pays 4.0x (1.6%)."},
    {"id": "7up", "name": "7 Up / 7 Down", "win_chance": "41.7 (up/down), 16.7 (exact 7)", "payout": "1.9x / 4.5x", "rtp": "79.2% / 75.0%",
     "note": "Two dice. Up = total over 7, Down = under 7."},
    {"id": "crash", "name": "Satoshi Crash", "win_chance": "90% / target (e.g. 60% at 1.5x)", "payout": "your target 1.10-1.90x", "rtp": 90.0,
     "note": "Same 90% return at every target."},
    {"id": "wheel", "name": "Neon Risk Wheel", "win_chance": 62.5, "payout": "0x, 0x, 0.3x, 1.1x, 1.1x, 1.3x, 1.5x, 1.9x", "rtp": 90.0,
     "note": "8 equal segments; 2 pay nothing and 1 pays back 0.3x."},
    {"id": "hilo", "name": "Hi-Lo Card Predict", "win_chance": "46% - 92% per guess", "payout": "up to 1.9x", "rtp": "90.6% (cash after 1) / 81.2% (go on)",
     "note": "Guesses under 46% (e.g. HIGH on a King) are blocked because the 1.9x cap would make them unfair. Cashing out early is best."},
    {"id": "convert", "name": "Enchant converter (not a game)", "win_chance": "n/a", "payout": "80 pearls or 40 tickets = 1 enchant", "rtp": "100% (fixed rate, no fee)",
     "note": "One-way. Enchants cannot be turned back into pearls or tickets."},
    {"id": "pvp", "name": "PvP duels (any game)", "win_chance": 50.0, "payout": 1.80, "rtp": 90.0,
     "note": "Winner takes 1.8x of the stake. 10% of the pot is the house fee."},
]

def get_odds_table() -> Dict[str, Any]:
    return {"success": True, "games": _ODDS,
            "disclaimer": "RTP = average share of your stake returned over many bets. 100% minus RTP is the house edge. Past results do not change future odds."}

# --------------------------- history ---------------------------------
_BET_TX = ("bet_lock", "bet_win_bot", "bet_partial_bot", "bet_loss_bot", "bet_win_pvp", "bet_loss", "bet_refund", "bet_cancel_refund")

def get_bet_history(telegram_id: int, limit: int = 30) -> Dict[str, Any]:
    limit = max(1, min(100, int(limit)))
    conn = get_db_connection()
    try:
        rows = conn.execute(
            "SELECT id, ref_id, resource_type, tx_type, amount, balance_after, note, created_at "
            f"FROM wallet_ledger WHERE telegram_id = ? AND tx_type IN ({','.join('?' * len(_BET_TX))}) "
            "ORDER BY id DESC LIMIT ?",
            (telegram_id, *_BET_TX, limit)).fetchall()
        return {"success": True, "history": [
            {"match_id": r["ref_id"], "resource": r["resource_type"], "type": r["tx_type"], "amount": r["amount"],
             "balance_after": r["balance_after"], "note": r["note"], "at": str(r["created_at"])} for r in rows]}
    finally:
        conn.close()

# --------------------------- limits ----------------------------------
def _ensure_table(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS player_limits (
        telegram_id BIGINT PRIMARY KEY,
        loss_pearls DOUBLE PRECISION, loss_tickets DOUBLE PRECISION,
        pending_pearls DOUBLE PRECISION, pending_tickets DOUBLE PRECISION, pending_at DOUBLE PRECISION,
        excluded_until DOUBLE PRECISION)""")

def _row(conn, tid):
    _ensure_table(conn)
    return conn.execute("SELECT * FROM player_limits WHERE telegram_id = ?", (tid,)).fetchone()

def _effective(row, res: str, now: float) -> Optional[float]:
    """Current limit for a resource, applying a pending increase only after the cooling-off period."""
    if not row:
        return None
    cur = row[f"loss_{res}"]
    pend, at = row[f"pending_{res}"], row["pending_at"]
    if at is not None and now >= at + COOLING_OFF_SECONDS:
        return pend            # pend may be None = limit removed
    return cur

def set_player_limits(telegram_id: int, resource_type: str, daily_loss: Optional[float] = None,
                      exclude_days: Optional[int] = None) -> Dict[str, Any]:
    if resource_type not in ("pearls", "tickets"):
        raise HTTPException(status_code=400, detail="Resource must be pearls or tickets.")
    now = time.time()
    conn = get_db_connection()
    try:
        with conn:
            row = _row(conn, telegram_id)
            if not row:
                conn.execute("INSERT INTO player_limits (telegram_id) VALUES (?)", (telegram_id,))
                row = _row(conn, telegram_id)
            msg = []
            if exclude_days is not None:
                if int(exclude_days) not in EXCLUSION_CHOICES_DAYS:
                    raise HTTPException(status_code=400, detail=f"Choose {EXCLUSION_CHOICES_DAYS} days.")
                until = now + int(exclude_days) * 86400
                conn.execute("UPDATE player_limits SET excluded_until = ? WHERE telegram_id = ?", (until, telegram_id))
                msg.append(f"Betting paused for {int(exclude_days)} day(s). It cannot be undone early.")
            if daily_loss is not None or exclude_days is None:
                cur = _effective(row, resource_type, now)
                new = None if (daily_loss is None or float(daily_loss) <= 0) else float(daily_loss)
                lowering = new is not None and (cur is None or new < cur)
                if lowering or cur == new:
                    conn.execute(f"UPDATE player_limits SET loss_{resource_type} = ?, pending_{resource_type} = NULL WHERE telegram_id = ?", (new, telegram_id))
                    msg.append("Daily loss limit updated now." if new else "No daily loss limit.")
                else:
                    conn.execute(f"UPDATE player_limits SET loss_{resource_type} = ?, pending_{resource_type} = ?, pending_at = ? WHERE telegram_id = ?",
                                 (cur, new, now, telegram_id))
                    msg.append("Raising or removing a limit takes effect after 24 hours.")
        return {"success": True, "message": " ".join(msg)}
    finally:
        conn.close()

def get_player_limits(telegram_id: int) -> Dict[str, Any]:
    now = time.time()
    conn = get_db_connection()
    try:
        row = _row(conn, telegram_id)
        ex = row["excluded_until"] if row else None
        return {"success": True,
                "daily_loss_pearls": _effective(row, "pearls", now), "daily_loss_tickets": _effective(row, "tickets", now),
                "excluded_until": ex if ex and ex > now else None}
    finally:
        conn.close()

def _lost_last_24h(conn, tid: int, res: str) -> float:
    since = "NOW() - INTERVAL '1 day'" if is_postgres() else "datetime('now','-1 day')"
    r = conn.execute(
        f"SELECT COALESCE(SUM(amount),0) AS s FROM wallet_ledger WHERE telegram_id = ? AND resource_type = ? "
        f"AND tx_type IN ({','.join('?' * len(_BET_TX))}) AND created_at >= {since}",
        (tid, res, *_BET_TX)).fetchone()
    return max(0.0, -float(r["s"] or 0.0))     # stakes are negative, payouts positive

def check_player_limits(conn, telegram_id: int, resource_type: str, stake: float) -> None:
    """Raise if the player excluded themselves or would pass their own daily loss limit."""
    now = time.time()
    row = _row(conn, telegram_id)
    if not row:
        return
    if row["excluded_until"] and row["excluded_until"] > now:
        raise HTTPException(status_code=403, detail="You paused your own betting. It will unlock automatically when the break ends.")
    limit = _effective(row, resource_type, now)
    if limit is not None and _lost_last_24h(conn, telegram_id, resource_type) + stake > limit:
        raise HTTPException(status_code=403, detail=f"This bet would pass your daily loss limit of {limit:g}. Try a smaller bet or come back tomorrow.")


def format_odds_text() -> str:
    """Plain-language odds for /odds in the bot."""
    lines = ["📊 <b>TRUE ODDS (every game)</b>", "RTP = average share of your stake returned. House edge = 100% - RTP.", ""]
    for g in _ODDS:
        lines.append(f"<b>{g['name']}</b>: win {g['win_chance']}% · pays {g['payout']} · RTP <b>{g['rtp'] if isinstance(g['rtp'], str) else str(g['rtp']) + '%'}</b>")
    lines.append("\nSecure server RNG. Results never depend on earlier bets.")
    return "\n".join(lines)
