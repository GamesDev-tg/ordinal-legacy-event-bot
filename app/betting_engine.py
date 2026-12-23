import json
import math
import uuid
import time
import random
import secrets
import hashlib
from app import games_v2
import datetime
from typing import Dict, Any, List, Optional, Tuple
from fastapi import HTTPException
from app.config import settings
from app.database import get_db_connection, is_postgres, is_withdrawals_paused, get_system_setting
from app.transparency import check_player_limits

# ---------------------------------------------------------------------------
# 10 Betting Mini-Games Catalog
# ---------------------------------------------------------------------------
BETTING_GAMES = {
    "coinflip": {
        "id": "coinflip",
        "name": "Cyber Coinflip",
        "icon": "🪙",
        "category": "instant",
        "tagline": "Heads or Tails • Instant 1.8x PvP / 1.85x Bot",
        "supports_pvp": True,
        "supports_bot": True,
        "pvp_multiplier": 1.80,
        "bot_multiplier": 1.85,
        "bot_odds_info": "47.5% Win Chance • 1.85x Return (87.9% RTP)",
    },
    "dice": {
        "id": "dice",
        "name": "High-Low & Odd-Even Dice",
        "icon": "🎲",
        "category": "instant",
        "tagline": "1d6 Duel: Highest (H), Lowest (L), Odd, or Even wins 1.80x",
        "supports_pvp": True,
        "supports_bot": True,
        "pvp_multiplier": 1.80,
        "bot_multiplier": 1.85,
        "bot_odds_info": "Pick High (H), Low (L), Odd, or Even • 1.85x",
    },
    "mines": {
        "id": "mines",
        "name": "Cyber Mines",
        "icon": "💣",
        "category": "instant",
        "tagline": "5x5 grid • choose 3-12 mines • cash out up to 5x or PvP Survival",
        "supports_pvp": True,
        "supports_bot": True,
        "pvp_multiplier": 1.80,
        "bot_multiplier": 5.00,
        "bot_odds_info": "3-12 mines • true odds x 90% • capped at 5x",
    },
    "crash": {
        "id": "crash",
        "name": "Satoshi Crash",
        "icon": "🚀",
        "category": "instant",
        "tagline": "Lock target multiplier before rocket crashes",
        "supports_pvp": True,
        "supports_bot": True,
        "pvp_multiplier": 1.80,
        "bot_multiplier": 1.90,
        "bot_odds_info": "Target 1.10x–1.90x • 10% House Edge at every target",
    },
    "wheel": {
        "id": "wheel",
        "name": "Neon Risk Wheel",
        "icon": "🎡",
        "category": "instant",
        "tagline": "Spin multiplier wheel up to 1.90x or High-Spin PvP",
        "supports_pvp": True,
        "supports_bot": True,
        "pvp_multiplier": 1.80,
        "bot_multiplier": 1.90,
        "bot_odds_info": "8 Segments: 0x, 0x, 0.3x, 1.1x, 1.1x, 1.3x, 1.5x, 1.9x • 90% RTP",
    },
    "hilo": {
        "id": "hilo",
        "name": "Hi-Lo Card Predict",
        "icon": "🃏",
        "category": "instant",
        "tagline": "Predict Higher or Lower card • Chain for 1.90x",
        "supports_pvp": True,
        "supports_bot": True,
        "pvp_multiplier": 1.80,
        "bot_multiplier": 1.90,
        "bot_odds_info": "Chain correct guesses • real odds • up to 1.9x",
    },
    "rps": {
        "id": "rps",
        "name": "RPS Clash",
        "icon": "✊",
        "category": "instant",
        "tagline": "Rock Paper Scissors • Live Commit PvP or vs Bot",
        "supports_pvp": True,
        "supports_bot": True,
        "pvp_multiplier": 1.80,
        "bot_multiplier": 1.90,
        "bot_odds_info": "Decisive Win Pays 1.90x",
    },
    "connect4": {
        "id": "connect4",
        "name": "Connect 4 Wager",
        "icon": "🔴",
        "category": "strategy",
        "tagline": "7x6 Gravity Strategy • Live PvP or vs Pro AI",
        "supports_pvp": True,
        "supports_bot": True,
        "pvp_multiplier": 1.80,
        "bot_multiplier": 1.90,
        "bot_odds_info": "Beat Minimax Pro AI for 1.90x",
    },
    "ludo": {
        "id": "ludo",
        "name": "Ludo Cash Arena",
        "icon": "♟️",
        "category": "strategy",
        "tagline": "Live Wager Ludo • 2P (1.8x) or 4P (3.6x) Pot",
        "supports_pvp": True,
        "supports_bot": True,
        "pvp_multiplier": 1.80,
        "bot_multiplier": 1.90,
        "bot_odds_info": "Beat Tactical AI Bot for 1.90x",
    },
    "7up": {
        "id": "7up",
        "name": "7UP / 7DOWN (2d6)",
        "icon": "7️⃣",
        "category": "instant",
        "tagline": "Roll 2 Live Dice: Under 7 (1.85x) • Over 7 (1.85x) • Lucky 7 (4.5x!)",
        "supports_pvp": False,
        "supports_bot": True,
        "pvp_multiplier": 1.80,
        "bot_multiplier": 4.50,
        "bot_odds_info": "Down 2-6 (1.85x) • Up 8-12 (1.85x) • Exact 7 (4.5x)",
    },
    "dart": {
        "id": "dart",
        "name": "Bullseye Live Dart",
        "icon": "🎯",
        "category": "instant",
        "tagline": "Live Telegram 🎯 Throw: Inner Ring 1.20x • Bullseye 2.50x!",
        "supports_pvp": False,
        "supports_bot": True,
        "pvp_multiplier": 1.80,
        "bot_multiplier": 2.50,
        "bot_odds_info": "Inner (4-5) 1.20x • Bullseye (6) 2.50x",
    },
    "slots": {
        "id": "slots",
        "name": "Neon Lucky Slots",
        "icon": "🎰",
        "category": "instant",
        "tagline": "Live Telegram 🎰 Reels: Pair 1.1x • Triple 2.5x • 777 Jackpot 4.0x!",
        "supports_pvp": False,
        "supports_bot": True,
        "pvp_multiplier": 1.80,
        "bot_multiplier": 4.00,
        "bot_odds_info": "2-of-a-Kind 1.1x • Triple 2.5x • 777 4.0x",
    },
    "sprint2048": {
        "id": "sprint2048",
        "name": "2048 Score Sprint",
        "icon": "⚡",
        "category": "strategy",
        "tagline": "35-Move Server-Verified 2048 • Score Challenge",
        "supports_pvp": True,
        "supports_bot": True,
        "pvp_multiplier": 1.80,
        "bot_multiplier": 1.90,
        "bot_odds_info": "Reach 450+ Score in 35 Moves for 1.90x",
    }
}

_SECURE_RNG = secrets.SystemRandom()

# One honest house edge for the games below: every game that uses BOT_RTP returns
# about 90% of stakes on average (10% house edge). Published on /api/bet/odds.
BOT_RTP = 0.90
HOUSE_EVEN_PAYOUT = 1.85               # coinflip, dice and 7 up/down pay 1.85x (owner decision: stops Martingale-style play)
COINFLIP_WIN_PER_1000 = 475           # 47.5% x 1.85 = 87.9% RTP
WHEEL_SEGMENTS = [0.0, 0.0, 0.3, 1.1, 1.1, 1.3, 1.5, 1.9]   # mean 0.90
RPS_WIN_MULT = 1.70                   # win 1/3 x 1.70 + tie 1/3 x 1.00 = 90.0% RTP
TOWERS_MULT = games_v2.TOWERS_MULT   # 1-6 floors, 3 of 4 doors safe per floor: ~90% RTP at every height
ROULETTE_RED = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}
ROULETTE_EVEN_MONEY_MULT = 1.90       # 18/37 x 1.90 = 92.4% RTP (single zero wheel)

def _fmt_amt(val: float) -> float:
    return round(float(val or 0.0), 2)

def is_demo_account(telegram_id: int, username: Optional[str] = None) -> bool:
    """Sandbox guests only. Real Telegram accounts can have 9-digit ids (900M-1B) and no username,
    so an id range alone must NEVER mark someone as demo (that skipped house accounting and limits)."""
    if username and ("demo_" in username or "guest_" in username):
        return True
    if username and username.startswith("player_9") and 900000000 <= telegram_id <= 999999999:
        return True
    return False

def _is_demo(conn, telegram_id: int) -> bool:
    """Demo/guest check using the REAL username (an id range alone never marks a real Telegram user as demo)."""
    try:
        r = conn.execute("SELECT username FROM users WHERE telegram_id = ?", (telegram_id,)).fetchone()
        return is_demo_account(telegram_id, r["username"] if r else None)
    except Exception:
        return False


def ensure_wallet(conn, telegram_id: int) -> Dict[str, Any]:
    """Ensures a resource_wallets row exists for telegram_id; returns dict."""
    row = conn.execute("SELECT * FROM resource_wallets WHERE telegram_id = ?", (telegram_id,)).fetchone()
    if row:
        return dict(row)

    u_row = conn.execute("SELECT username, first_name FROM users WHERE telegram_id = ?", (telegram_id,)).fetchone()
    uname = u_row["username"] if u_row else None
    is_demo = is_demo_account(telegram_id, uname)

    init_pearls = settings.SUPPORTED_RESOURCES["pearls"]["starter_demo"] if is_demo else 0.0
    init_tickets = settings.SUPPORTED_RESOURCES["tickets"]["starter_demo"] if is_demo else 0.0

    conn.execute(
        '''INSERT INTO resource_wallets (telegram_id, pearls_balance, tickets_balance)
           VALUES (?, ?, ?)''',
        (telegram_id, init_pearls, init_tickets)
    )
    if is_demo:
        conn.execute(
            '''INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note)
               VALUES (?, 'pearls', 'demo_grant', ?, ?, 'demo_init', 'Sandbox Demo Allowance')''',
            (telegram_id, init_pearls, init_pearls)
        )
        conn.execute(
            '''INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note)
               VALUES (?, 'tickets', 'demo_grant', ?, ?, 'demo_init', 'Sandbox Demo Allowance')''',
            (telegram_id, init_tickets, init_tickets)
        )

    row = conn.execute("SELECT * FROM resource_wallets WHERE telegram_id = ?", (telegram_id,)).fetchone()
    return dict(row)

def get_user_wallet_summary(telegram_id: int) -> Dict[str, Any]:
    conn = get_db_connection()
    try:
        with conn:
            u = conn.execute("SELECT telegram_id, username, first_name FROM users WHERE telegram_id = ?", (telegram_id,)).fetchone()
            w = ensure_wallet(conn, telegram_id)
            treasury = conn.execute("SELECT * FROM house_treasury WHERE id = 1").fetchone()
            t_dict = dict(treasury) if treasury else {"pearls_reserve": 0, "tickets_reserve": 0}
            pending_deps = conn.execute(
                "SELECT * FROM deposit_requests WHERE telegram_id = ? ORDER BY created_at DESC LIMIT 10",
                (telegram_id,)
            ).fetchall()
            ledger = conn.execute(
                "SELECT * FROM wallet_ledger WHERE telegram_id = ? ORDER BY id DESC LIMIT 20",
                (telegram_id,)
            ).fetchall()
    finally:
        conn.close()

    uname = u["username"] if u else None
    is_demo = is_demo_account(telegram_id, uname)
    strict_reserve = get_system_setting("strict_bot_reserve", "0") == "1"
    from app import enchant as _enchant, risk as _risk
    conn2 = get_db_connection()
    try:
        enchants = _enchant.get_balance(conn2, telegram_id)
        bot_limits = {r_: _risk.table_state(conn2, r_, "dice")["limit"] for r_ in ("pearls", "tickets")}
    finally:
        conn2.close()

    return {
        "telegram_id": telegram_id,
        "username": uname,
        "first_name": u["first_name"] if u else f"Player_{telegram_id}",
        "is_demo": is_demo,
        "pearls_balance": _fmt_amt(w["pearls_balance"]),
        "tickets_balance": _fmt_amt(w["tickets_balance"]),
        "pearls_locked": _fmt_amt(w["pearls_locked"]),
        "tickets_locked": _fmt_amt(w["tickets_locked"]),
        "total_pearls_deposited": _fmt_amt(w["total_pearls_deposited"]),
        "total_tickets_deposited": _fmt_amt(w["total_tickets_deposited"]),
        "total_pearls_won": _fmt_amt(w["total_pearls_won"]),
        "total_tickets_won": _fmt_amt(w["total_tickets_won"]),
        "deposit_account_id": settings.DEPOSIT_ACCOUNT_ID,
        "deposit_account_username": settings.DEPOSIT_ACCOUNT_USERNAME,
        "withdrawals_paused": is_withdrawals_paused(),
        "enchants_balance": _fmt_amt(enchants),
        "bot_limits": bot_limits,
        "deposits": [dict(d) for d in pending_deps],
        "ledger": [dict(l) for l in ledger],
    }

def _compute_max_bot_bet(reserve: float, resource_type: str, strict_reserve: bool = False) -> float:
    cfg = settings.SUPPORTED_RESOURCES[resource_type]
    base_cap = cfg["max_bot_bet"]
    reserve_val = max(0.0, float(reserve or 0.0))
    if strict_reserve:
        # Profit payout is 0.90 * stake -> never risk more than reserve / 0.90
        return _fmt_amt(min(base_cap, reserve_val / 0.90))
    # Dynamic scaling with negative-reserve circuit breaker so house never bleeds unboundedly
    raw_reserve = float(reserve or 0.0)
    starter_safe_cap = 250.0 if resource_type == "pearls" else 125.0
    if raw_reserve < -starter_safe_cap:
        # Recovery mode: minimum stakes only. The old behaviour (0 = table closed) could never recover,
        # because a closed table earns nothing. Small bets keep players playing and let the edge refill the pool.
        return float(cfg["min_bet"])
    dynamic_cap = starter_safe_cap + (reserve_val * 0.25)
    return _fmt_amt(min(base_cap, dynamic_cap))

def _validate_resource_and_stake(resource_type: str, stake: float):
    if resource_type not in settings.SUPPORTED_RESOURCES:
        raise HTTPException(status_code=400, detail="Unsupported resource type. Choose 'pearls' or 'tickets'.")
    cfg = settings.SUPPORTED_RESOURCES[resource_type]
    if stake < cfg["min_bet"]:
        raise HTTPException(status_code=400, detail=f"Minimum bet is {cfg['min_bet']} {cfg['name']}.")
    if round(stake, 2) <= 0:
        raise HTTPException(status_code=400, detail="Bet amount must be greater than 0.")

def _lock_user_stake(conn, telegram_id: int, resource_type: str, stake: float, ref_id: str, note: str):
    bal_col = f"{resource_type}_balance"
    lock_col = f"{resource_type}_locked"
    wag_col = f"total_{resource_type}_wagered"
    ensure_wallet(conn, telegram_id)
    stake = _fmt_amt(stake)
    from app.watch import is_frozen
    if is_frozen(conn, telegram_id):
        raise HTTPException(status_code=403, detail="Your account is paused for a security check. Contact an admin.")
    check_player_limits(conn, telegram_id, resource_type, stake)   # player's own limits / self-exclusion

    # Atomic check-and-deduct: the WHERE clause makes double-spend impossible,
    # even if two requests arrive at the same moment.
    cur = conn.execute(
        f"UPDATE resource_wallets SET {bal_col} = {bal_col} - ?, {lock_col} = {lock_col} + ?, "
        f"{wag_col} = {wag_col} + ?, updated_at = CURRENT_TIMESTAMP "
        f"WHERE telegram_id = ? AND {bal_col} >= ?",
        (stake, stake, stake, telegram_id, stake)
    )
    if cur.rowcount != 1:
        icon = settings.SUPPORTED_RESOURCES[resource_type]["icon"]
        name = settings.SUPPORTED_RESOURCES[resource_type]["name"]
        row = conn.execute(f"SELECT {bal_col} AS b FROM resource_wallets WHERE telegram_id = ?", (telegram_id,)).fetchone()
        avail = float(row["b"] or 0.0) if row else 0.0
        raise HTTPException(status_code=400, detail=f"Insufficient {icon} {name}! Available: {_fmt_amt(avail)}, Needed: {_fmt_amt(stake)}. Deposit via {settings.DEPOSIT_ACCOUNT_USERNAME} ({settings.DEPOSIT_ACCOUNT_ID}).")

    row = conn.execute(f"SELECT {bal_col} AS b FROM resource_wallets WHERE telegram_id = ?", (telegram_id,)).fetchone()
    new_bal = _fmt_amt(float(row["b"] or 0.0))
    conn.execute(
        '''INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note)
           VALUES (?, ?, 'bet_lock', ?, ?, ?, ?)''',
        (telegram_id, resource_type, -stake, new_bal, ref_id, note)
    )

def _claim_match(conn, match_id: str, from_status: str, to_status: str) -> bool:
    """Atomically move a match between states. Only ONE caller can win the claim,
    which makes double payouts / double refunds impossible."""
    cur = conn.execute(
        "UPDATE bet_matches SET status = ? WHERE id = ? AND status = ?",
        (to_status, match_id, from_status)
    )
    return cur.rowcount == 1

def _unlock_sql(lock_col: str) -> str:
    # portable "max(0, locked - stake)" for SQLite and PostgreSQL
    return f"CASE WHEN {lock_col} >= ? THEN {lock_col} - ? ELSE 0 END"

def _wallet_bal(conn, telegram_id: int, bal_col: str) -> float:
    row = conn.execute(f"SELECT {bal_col} AS b FROM resource_wallets WHERE telegram_id = ?", (telegram_id,)).fetchone()
    return _fmt_amt(float(row["b"] or 0.0)) if row else 0.0

def _release_and_settle_pvp(conn, match_row: dict, winner_id: int):
    """Settles a PvP match exactly once. winner_id == 0 means draw (full refund)."""
    resource_type = match_row["resource_type"]
    stake = _fmt_amt(float(match_row["stake"]))
    p1_id = match_row["p1_id"]
    p2_id = match_row["p2_id"]
    match_id = match_row["id"]

    if not _claim_match(conn, match_id, "active", "finished"):
        raise HTTPException(status_code=409, detail="This match was already settled.")

    bal_col = f"{resource_type}_balance"
    lock_col = f"{resource_type}_locked"
    won_col = f"total_{resource_type}_won"
    res_col = f"{resource_type}_reserve"
    rake_col = f"{resource_type}_rake_earned"
    unlock = _unlock_sql(lock_col)

    total_pot = _fmt_amt(stake * 2.0)
    if winner_id in (p1_id, p2_id):
        payout = _fmt_amt(stake * settings.PVP_WIN_MULTIPLIER)  # 1.80x
        house_fee = _fmt_amt(total_pot - payout)                # 10% of pot
        loser_id = p2_id if winner_id == p1_id else p1_id

        ensure_wallet(conn, loser_id)
        conn.execute(
            f"UPDATE resource_wallets SET {lock_col} = {unlock}, updated_at = CURRENT_TIMESTAMP WHERE telegram_id = ?",
            (stake, stake, loser_id)
        )
        conn.execute(
            '''INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note)
               VALUES (?, ?, 'bet_loss', 0, ?, ?, ?)''',
            (loser_id, resource_type, _wallet_bal(conn, loser_id, bal_col), match_id, f"Lost PvP {match_row['game_type']}")
        )

        ensure_wallet(conn, winner_id)
        conn.execute(
            f"UPDATE resource_wallets SET {bal_col} = {bal_col} + ?, {lock_col} = {unlock}, "
            f"{won_col} = {won_col} + ?, updated_at = CURRENT_TIMESTAMP WHERE telegram_id = ?",
            (payout, stake, stake, max(0.0, _fmt_amt(payout - stake)), winner_id)
        )
        conn.execute(
            '''INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note)
               VALUES (?, ?, 'bet_win_pvp', ?, ?, ?, ?)''',
            (winner_id, resource_type, payout, _wallet_bal(conn, winner_id, bal_col), match_id, f"Won PvP {match_row['game_type']} (1.80x)")
        )

        if not _is_demo(conn, winner_id) and not _is_demo(conn, loser_id):
            conn.execute(
                f"UPDATE house_treasury SET {res_col} = {res_col} + ?, {rake_col} = {rake_col} + ?, updated_at = CURRENT_TIMESTAMP WHERE id = 1",
                (house_fee, house_fee)
            )
    else:
        payout = stake
        house_fee = 0.0
        for pid in (p1_id, p2_id):
            if pid and pid > 0:
                ensure_wallet(conn, pid)
                conn.execute(
                    f"UPDATE resource_wallets SET {bal_col} = {bal_col} + ?, {lock_col} = {unlock}, updated_at = CURRENT_TIMESTAMP WHERE telegram_id = ?",
                    (stake, stake, stake, pid)
                )
                conn.execute(
                    '''INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note)
                       VALUES (?, ?, 'bet_refund', ?, ?, ?, ?)''',
                    (pid, resource_type, stake, _wallet_bal(conn, pid, bal_col), match_id, f"Draw refund {match_row['game_type']}")
                )

    conn.execute(
        '''UPDATE bet_matches SET winner_id = ?, payout_amount = ?, house_fee = ?, finished_at = CURRENT_TIMESTAMP
           WHERE id = ?''',
        (winner_id, payout, house_fee, match_id)
    )
    return payout, house_fee

def _settle_bot_match(conn, match_id: str, player_id: int, resource_type: str, stake: float, payout_multiplier: float, game_type: str):
    """Settles a Bot match exactly once. payout_multiplier=0.0 means loss."""
    if not _claim_match(conn, match_id, "active", "finished"):
        raise HTTPException(status_code=409, detail="This bet was already settled.")

    bal_col = f"{resource_type}_balance"
    lock_col = f"{resource_type}_locked"
    won_col = f"total_{resource_type}_won"
    res_col = f"{resource_type}_reserve"
    bot_col = f"{resource_type}_bot_net"

    stake = _fmt_amt(stake)
    ensure_wallet(conn, player_id)
    payout = _fmt_amt(stake * payout_multiplier)
    net_house_delta = _fmt_amt(stake - payout)
    won_inc = _fmt_amt(payout - stake) if payout > stake else 0.0

    conn.execute(
        f"UPDATE resource_wallets SET {bal_col} = {bal_col} + ?, {lock_col} = {_unlock_sql(lock_col)}, "
        f"{won_col} = {won_col} + ?, updated_at = CURRENT_TIMESTAMP WHERE telegram_id = ?",
        (payout, stake, stake, won_inc, player_id)
    )
    new_bal = _wallet_bal(conn, player_id, bal_col)

    tx_type = "bet_win_bot" if payout > stake else ("bet_partial_bot" if payout > 0 else "bet_loss_bot")
    conn.execute(
        '''INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note)
           VALUES (?, ?, ?, ?, ?, ?, ?)''',
        (player_id, resource_type, tx_type, payout, new_bal, match_id, f"Bot {game_type} ({payout_multiplier}x)")
    )

    if not _is_demo(conn, player_id):
        conn.execute(
            f"UPDATE house_treasury SET {res_col} = {res_col} + ?, {bot_col} = {bot_col} + ?, updated_at = CURRENT_TIMESTAMP WHERE id = 1",
            (net_house_delta, net_house_delta)
        )

    winner_id = player_id if payout > stake else (-99 if payout == 0 else 0)
    conn.execute(
        "UPDATE bet_matches SET winner_id = ?, payout_amount = ?, house_fee = ?, finished_at = CURRENT_TIMESTAMP WHERE id = ?",
        (winner_id, payout, max(0.0, net_house_delta), match_id)
    )
    if payout > stake and stake >= settings.SUPPORTED_RESOURCES[resource_type]["min_bet"] * 2:
        from app.watch import auto_review
        auto_review(conn, player_id, resource_type)   # big win: re-check this one player against the odds
    return payout, new_bal

def _hilo_next_info(card: int, cur_mult: float = 1.0) -> Dict[str, Any]:
    """What each guess really offers, so players (and the UI) can see it before choosing."""
    info = {}
    for side, fav in (("high", 13 - card), ("low", card - 1)):
        p = fav / 13.0
        allowed = fav >= 6                      # guesses below ~46% are blocked: the 1.9x cap makes them unfair
        step = round(min(1.90, max(1.05, 0.90 / max(p, 1 / 13.0))), 2)
        info[side] = {"allowed": allowed, "win_chance": round(p * 100, 1), "pays": step if cur_mult <= 1.0 else round(min(1.90, cur_mult * step), 2)}
    return info

def _check_bot_bet_cap(conn, player_id: int, resource_type: str, stake: float, game_type: str = "", profit_units: Optional[float] = None):
    if _is_demo(conn, player_id):
        if stake > settings.SUPPORTED_RESOURCES[resource_type]["max_bot_bet"]:
            raise HTTPException(status_code=400, detail=f"Max bet for {resource_type} is {settings.SUPPORTED_RESOURCES[resource_type]['max_bot_bet']}.")
        return
    from app import risk
    from app.watch import check_behavior, is_restricted, is_frozen, soft_factor
    if is_frozen(conn, player_id):
        raise HTTPException(status_code=403, detail="Your account is paused for a security check. Contact an admin.")
    check_behavior(conn, player_id, resource_type, stake)
    st = risk.check_bet(conn, player_id, resource_type, stake, game_type, profit_units)
    limit = st["limit"]
    sf = soft_factor(conn, player_id, resource_type)
    if sf < 1.0:
        limit = max(float(settings.SUPPORTED_RESOURCES[resource_type]["min_bet"]), limit * sf)
    if is_restricted(conn, player_id):
        limit = min(limit, float(settings.SUPPORTED_RESOURCES[resource_type]["min_bet"]))
        if stake > limit and os.getenv("FREE_PLAY_MODE", "true").lower() != "true":
            raise HTTPException(status_code=403, detail=f"Your account is in a short fairness review: max bet is {_fmt_amt(limit)} {resource_type} until an admin clears it.")
    if stake > limit and os.getenv("FREE_PLAY_MODE", "true").lower() != "true":
        note = " Table limits are lower for a little while after a big run." if st["level"] != "normal" else ""
        _rname = settings.SUPPORTED_RESOURCES.get(resource_type, {}).get("name", "Chips").lower()
        raise HTTPException(status_code=400, detail=f"Max bet on {game_type or 'this game'} right now is {_fmt_amt(limit)} {_rname}.{note} PvP duels have no house limit.")

# ---------------------------------------------------------------------------
# Deposit Management & Admin Verification
# ---------------------------------------------------------------------------
def create_deposit_request(telegram_id: int, resource_type: str, amount: float, tx_note: str = "") -> Dict[str, Any]:
    if resource_type not in settings.SUPPORTED_RESOURCES:
        raise HTTPException(status_code=400, detail="Resource must be 'pearls' or 'tickets'.")
    amt = _fmt_amt(amount)
    min_dep = settings.SUPPORTED_RESOURCES[resource_type]["min_deposit"]
    res_name = settings.SUPPORTED_RESOURCES[resource_type]["name"]
    if amt < min_dep or amt > 1000000:
        raise HTTPException(status_code=400, detail=f"Minimum deposit for {res_name} is {int(min_dep)} {res_name} (max 1,000,000).")

    dep_id = "DEP-" + str(uuid.uuid4())[:8].upper()
    conn = get_db_connection()
    try:
        with conn:
            ensure_wallet(conn, telegram_id)
            conn.execute(
                '''INSERT INTO deposit_requests (id, telegram_id, deposit_target_id, deposit_target_username, resource_type, amount, tx_note, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')''',
                (dep_id, telegram_id, str(settings.DEPOSIT_ACCOUNT_ID), settings.DEPOSIT_ACCOUNT_USERNAME, resource_type, amt, (tx_note or "").strip()[:240])
            )
    finally:
        conn.close()

    return {
        "success": True,
        "deposit_id": dep_id,
        "deposit_target_id": settings.DEPOSIT_ACCOUNT_ID,
        "deposit_target_username": settings.DEPOSIT_ACCOUNT_USERNAME,
        "resource_type": resource_type,
        "amount": amt,
        "status": "pending",
        "message": f"Deposit {dep_id} logged! Send {amt} {settings.SUPPORTED_RESOURCES[resource_type]['name']} to {settings.DEPOSIT_ACCOUNT_USERNAME} (ID: {settings.DEPOSIT_ACCOUNT_ID}). Admins will verify & credit shortly."
    }

def _admin_cap(resource_type: str, kind: str) -> float:
    """Per-action and per-day limits for NON-sudo admins (sudo is unlimited). Tune with env vars."""
    import os
    base = {"pearls": 2000.0, "tickets": 1000.0}[resource_type]
    env = os.getenv(f"ADMIN_{kind.upper()}_CAP_{resource_type.upper()}", "")
    return float(env) if env.strip() else (base if kind == "single" else base * 3)


def _enforce_admin_cap(conn, admin_id: int, resource_type: str, amount: float, what: str) -> None:
    if admin_id in settings.SUDO_IDS:
        return
    single, daily = _admin_cap(resource_type, "single"), _admin_cap(resource_type, "daily")
    if amount > single:
        raise HTTPException(status_code=403, detail=f"👑 {what} of {amount:g} {resource_type} is above the {single:g} limit for admins. A sudo owner must do it.")
    since = "NOW() - INTERVAL '1 day'" if is_postgres() else "datetime('now','-1 day')"
    used = conn.execute("SELECT COALESCE(SUM(amount),0) s FROM wallet_ledger WHERE resource_type = ? AND amount > 0 AND created_at >= " + since +
                        " AND (ref_id = ? OR (tx_type = 'deposit' AND note LIKE ?))", (resource_type, f"ADM-{admin_id}", f"%by admin {admin_id}%")).fetchone()["s"]
    if float(used or 0) + amount > daily:
        raise HTTPException(status_code=403, detail=f"👑 Your daily admin limit of {daily:g} {resource_type} is used up. A sudo owner can continue.")


def process_deposit_request(deposit_id: str, admin_id: int, approve: bool) -> Dict[str, Any]:
    conn = get_db_connection()
    try:
        with conn:
            req = conn.execute("SELECT * FROM deposit_requests WHERE id = ?", (deposit_id,)).fetchone()
            if not req:
                raise HTTPException(status_code=404, detail="Deposit request not found.")
            if req["status"] != "pending":
                raise HTTPException(status_code=400, detail=f"Deposit {deposit_id} already {req['status']}.")

            target_uid = req["telegram_id"]
            res_type = req["resource_type"]
            amt = _fmt_amt(req["amount"])
            if approve:
                _enforce_admin_cap(conn, admin_id, res_type, amt, "Approving a deposit")

            claim = conn.execute(
                "UPDATE deposit_requests SET status = ? WHERE id = ? AND status = 'pending'",
                ("credited" if approve else "rejected", deposit_id)
            )
            if claim.rowcount != 1:
                raise HTTPException(status_code=409, detail=f"Deposit {deposit_id} was just processed by another admin.")
            if not approve:
                conn.execute(
                    "UPDATE deposit_requests SET status = 'rejected', reviewed_by = ?, reviewed_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (admin_id, deposit_id)
                )
                return {"success": True, "deposit_id": deposit_id, "status": "rejected", "telegram_id": target_uid, "resource_type": res_type, "amount": amt}

            ensure_wallet(conn, target_uid)
            bal_col = f"{res_type}_balance"
            dep_col = f"total_{res_type}_deposited"
            conn.execute(
                f"UPDATE resource_wallets SET {bal_col} = {bal_col} + ?, {dep_col} = {dep_col} + ?, updated_at = CURRENT_TIMESTAMP WHERE telegram_id = ?",
                (amt, amt, target_uid)
            )
            new_bal = _wallet_bal(conn, target_uid, bal_col)
            conn.execute(
                '''INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note)
                   VALUES (?, ?, 'deposit', ?, ?, ?, ?)''',
                (target_uid, res_type, amt, new_bal, deposit_id, f"Verified transfer to {settings.DEPOSIT_ACCOUNT_USERNAME} (approved by admin {admin_id})")
            )
            conn.execute(
                "UPDATE deposit_requests SET status = 'credited', reviewed_by = ?, reviewed_at = CURRENT_TIMESTAMP WHERE id = ?",
                (admin_id, deposit_id)
            )
            return {
                "success": True,
                "deposit_id": deposit_id,
                "status": "credited",
                "telegram_id": target_uid,
                "resource_type": res_type,
                "amount": amt,
                "new_balance": new_bal
            }
    finally:
        conn.close()

def admin_credit_user_resource(target_uid: int, resource_type: str, amount: float, admin_id: int, note: str = "Admin Deposit Credit") -> Dict[str, Any]:
    if resource_type not in settings.SUPPORTED_RESOURCES:
        raise HTTPException(status_code=400, detail="Resource must be 'pearls' or 'tickets'.")
    amt = _fmt_amt(amount)
    conn = get_db_connection()
    try:
        with conn:
            if amt > 0:
                _enforce_admin_cap(conn, admin_id, resource_type, amt, "A credit")
            u = conn.execute("SELECT telegram_id FROM users WHERE telegram_id = ?", (target_uid,)).fetchone()
            if not u:
                from app.bot import register_user_if_new
                register_user_if_new(target_uid, f"player_{target_uid}", f"Player_{target_uid}")
            ensure_wallet(conn, target_uid)
            bal_col = f"{resource_type}_balance"
            dep_col = f"total_{resource_type}_deposited"
            conn.execute(
                f"UPDATE resource_wallets SET {bal_col} = CASE WHEN {bal_col} + ? < 0 THEN 0 ELSE {bal_col} + ? END, "
                f"{dep_col} = {dep_col} + ?, updated_at = CURRENT_TIMESTAMP WHERE telegram_id = ?",
                (amt, amt, amt if amt > 0 else 0.0, target_uid)
            )
            new_bal = _wallet_bal(conn, target_uid, bal_col)
            conn.execute(
                '''INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note)
                   VALUES (?, ?, 'admin_credit', ?, ?, ?, ?)''',
                (target_uid, resource_type, amt, new_bal, f"ADM-{admin_id}", note)
            )
            return {"success": True, "telegram_id": target_uid, "resource_type": resource_type, "amount": amt, "new_balance": new_bal}
    finally:
        conn.close()

def get_house_treasury_stats() -> Dict[str, Any]:
    conn = get_db_connection()
    try:
        t = conn.execute("SELECT * FROM house_treasury WHERE id = 1").fetchone()
        pending_count = conn.execute("SELECT COUNT(*) as c FROM deposit_requests WHERE status = 'pending'").fetchone()["c"]
        active_wagers = conn.execute("SELECT COUNT(*) as c FROM bet_matches WHERE status IN ('waiting', 'active')").fetchone()["c"]
        finished_wagers = conn.execute("SELECT COUNT(*) as c FROM bet_matches WHERE status = 'finished'").fetchone()["c"]
    finally:
        conn.close()
    t_dict = dict(t) if t else {}
    return {
        "pearls_reserve": _fmt_amt(t_dict.get("pearls_reserve", 0)),
        "tickets_reserve": _fmt_amt(t_dict.get("tickets_reserve", 0)),
        "pearls_rake_earned": _fmt_amt(t_dict.get("pearls_rake_earned", 0)),
        "tickets_rake_earned": _fmt_amt(t_dict.get("tickets_rake_earned", 0)),
        "pearls_bot_net": _fmt_amt(t_dict.get("pearls_bot_net", 0)),
        "tickets_bot_net": _fmt_amt(t_dict.get("tickets_bot_net", 0)),
        "pending_deposits_count": pending_count,
        "active_wagers_count": active_wagers,
        "finished_wagers_count": finished_wagers,
        "deposit_account_id": settings.DEPOSIT_ACCOUNT_ID,
        "deposit_account_username": settings.DEPOSIT_ACCOUNT_USERNAME,
        "withdrawals_paused": is_withdrawals_paused(),
    }

# ---------------------------------------------------------------------------
# Instant Bot Games (CSPRNG Server-Verified + House-Edge Protected)
# ---------------------------------------------------------------------------
def play_instant_bot_bet(player_id: int, game_type: str, resource_type: str, stake: float, payload: Dict[str, Any]) -> Dict[str, Any]:
    _validate_resource_and_stake(resource_type, stake)
    if game_type not in ("coinflip", "dice", "7up", "dart", "slots", "wheel", "crash", "rps", "roulette", "towers"):
        raise HTTPException(status_code=400, detail="Game uses interactive multi-step session.")

    payload = payload or {}
    rid = str(payload.get("request_id") or "").strip()[:64]
    if rid:
        # Same request_id from the same player always maps to the same match id,
        # so a retry/double-tap hits the PRIMARY KEY and is rejected instead of charged twice.
        match_id = "BET-" + hashlib.sha256(f"{player_id}:{rid}".encode()).hexdigest()[:12].upper()
    else:
        match_id = "BET-" + str(uuid.uuid4())[:10].upper()
    conn = get_db_connection()
    try:
        with conn:
            if rid and conn.execute("SELECT 1 FROM bet_matches WHERE id = ?", (match_id,)).fetchone():
                raise HTTPException(status_code=409, detail="This bet was already placed. Check your bet history.")
            u = conn.execute("SELECT first_name FROM users WHERE telegram_id = ?", (player_id,)).fetchone()
            pname = u["first_name"] if u and u["first_name"] else f"Player_{player_id}"
            pu = None
            rbets = None
            if game_type == "roulette":
                rbets = games_v2.parse_roulette_bets(payload, stake)
                pu = games_v2.roulette_profit_units(rbets, stake)
            elif game_type == "towers":
                try: _fl = int(payload.get("floors", 1))
                except (TypeError, ValueError): _fl = 1
                pu = TOWERS_MULT[max(1, min(games_v2.TOWERS_MAX, _fl))] - 1.0
            _check_bot_bet_cap(conn, player_id, resource_type, stake, game_type, pu)
            _lock_user_stake(conn, player_id, resource_type, stake, match_id, f"Bot {game_type}")

            conn.execute(
                '''INSERT INTO bet_matches (id, game_type, mode, resource_type, stake, p1_id, p1_name, p2_id, p2_name, status)
                   VALUES (?, ?, 'bot', ?, ?, ?, ?, -99, '🤖 House Bot', 'active')''',
                (match_id, game_type, resource_type, stake, player_id, pname)
            )

            outcome_detail = {}
            mult = 0.0

            if game_type == "coinflip":
                choice = str(payload.get("choice", "heads")).lower()
                if choice not in ("heads", "tails"):
                    choice = "heads"
                # 47.5% win chance -> 1.85x payout (87.9% RTP)
                win = (secrets.randbelow(1000) < COINFLIP_WIN_PER_1000)
                landed = choice if win else ("tails" if choice == "heads" else "heads")
                mult = HOUSE_EVEN_PAYOUT if win else 0.0
                outcome_detail = {"choice": choice, "landed": landed, "won": win}

            elif game_type == "dice":
                raw_choice = str(payload.get("choice") or payload.get("direction") or "high").strip().lower()
                alias_map = {"h": "high", "high": "high", "l": "low", "low": "low", "o": "odd", "odd": "odd", "e": "even", "even": "even"}
                mode = alias_map.get(raw_choice, "high")
                forced_roll = payload.get("forced_roll")
                if forced_roll is not None and 1 <= int(forced_roll) <= 6:
                    roll = int(forced_roll)
                else:
                    roll = secrets.randbelow(6) + 1

                if mode == "low":
                    win = roll in (1, 2, 3)
                elif mode == "high":
                    win = roll in (4, 5, 6)
                elif mode == "odd":
                    win = roll in (1, 3, 5)
                else:
                    win = roll in (2, 4, 6)

                mult = HOUSE_EVEN_PAYOUT if win else 0.0
                outcome_detail = {
                    "choice": mode,
                    "roll": roll,
                    "parity": "odd" if roll % 2 == 1 else "even",
                    "won": win
                }

            elif game_type == "7up":
                raw_c = str(payload.get("choice") or "up").strip().lower()
                c_map = {"u": "up", "up": "up", "high": "up", "over": "up", "d": "down", "down": "down", "low": "down", "under": "down", "7": "7", "seven": "7", "exact": "7"}
                mode = c_map.get(raw_c, "up")
                fd1, fd2 = payload.get("forced_d1"), payload.get("forced_d2")
                d1 = int(fd1) if (fd1 is not None and 1 <= int(fd1) <= 6) else (secrets.randbelow(6) + 1)
                d2 = int(fd2) if (fd2 is not None and 1 <= int(fd2) <= 6) else (secrets.randbelow(6) + 1)
                total = d1 + d2
                if mode == "down":
                    win = total < 7
                    mult = HOUSE_EVEN_PAYOUT if win else 0.0
                elif mode == "up":
                    win = total > 7
                    mult = HOUSE_EVEN_PAYOUT if win else 0.0
                else:
                    win = total == 7
                    mult = 4.50 if win else 0.0
                outcome_detail = {"choice": mode, "die1": d1, "die2": d2, "total": total, "won": win}

            elif game_type == "dart":
                fd = payload.get("forced_dart")
                dart_val = int(fd) if (fd is not None and 1 <= int(fd) <= 6) else (secrets.randbelow(6) + 1)
                if dart_val == 6:
                    mult = 2.50
                    zone = "BULLSEYE!"
                elif dart_val in (4, 5):
                    mult = 1.20
                    zone = "INNER RING"
                elif dart_val in (2, 3):
                    mult = 0.0
                    zone = "OUTER RING"
                else:
                    mult = 0.0
                    zone = "MISS"
                win = mult > 1.0
                outcome_detail = {"dart_val": dart_val, "zone": zone, "won": win}

            elif game_type == "slots":
                fs = payload.get("forced_slot")
                slot_val = int(fs) if (fs is not None and 1 <= int(fs) <= 64) else (secrets.randbelow(64) + 1)
                v0 = slot_val - 1
                syms = ["BAR", "CHR", "GEM", "7"]
                r0, r1, r2 = syms[v0 & 3], syms[(v0 >> 2) & 3], syms[(v0 >> 4) & 3]
                reels = [r0, r1, r2]
                if slot_val == 64:
                    mult = 4.00
                    combo = "777 JACKPOT!"
                elif slot_val in (1, 22, 43):
                    mult = 2.50
                    combo = f"TRIPLE {r0}!"
                elif r0 == r1 or r1 == r2 or r0 == r2:
                    mult = 1.10
                    combo = "DOUBLE MATCH"
                else:
                    mult = 0.0
                    combo = "NO MATCH"
                win = mult > 1.0
                outcome_detail = {"slot_val": slot_val, "reels": reels, "combo": combo, "won": win}

            elif game_type == "wheel":
                segments = list(WHEEL_SEGMENTS)
                idx = secrets.randbelow(len(segments))
                mult = segments[idx]
                outcome_detail = {"segments": segments, "landed_index": idx, "multiplier": mult, "won": mult > 1.0}

            elif game_type == "crash":
                target = float(payload.get("target", 1.50))
                target = max(1.10, min(1.90, round(target, 2)))
                # Single, honest edge: P(crash point >= t) = BOT_RTP / t, so every target returns 90%.
                r = secrets.randbelow(1_000_000) / 1_000_000.0
                crash_point = min(25.0, max(1.00, int(BOT_RTP / max(1e-6, 1.0 - r) * 100) / 100.0))
                win = crash_point >= target
                mult = target if win else 0.0
                outcome_detail = {"target": target, "crash_point": crash_point, "won": win}

            elif game_type == "rps":
                p_move = str(payload.get("move", "rock")).lower()
                if p_move not in ("rock", "paper", "scissors"):
                    p_move = "rock"
                beats = {"rock": "scissors", "paper": "rock", "scissors": "paper"}
                # The bot throws a truly random move. Win pays 1.70x, tie returns your stake, loss pays 0.
                bot_move = ("rock", "paper", "scissors")[secrets.randbelow(3)]
                tie = (bot_move == p_move)
                win = (not tie) and beats[p_move] == bot_move
                mult = 1.0 if tie else (RPS_WIN_MULT if win else 0.0)
                outcome_detail = {"player_move": p_move, "bot_move": bot_move, "won": win, "tie": tie}

            elif game_type == "roulette":
                # European wheel, 37 pockets. Table bets: colours, odd/even, low/high, dozens, single numbers.
                pocket = secrets.randbelow(37)
                color = games_v2.pocket_color(pocket)
                ret = games_v2.roulette_return(rbets, pocket)
                mult = round(ret / stake, 4)
                win = ret > stake
                outcome_detail = {"pocket": pocket, "color": color, "won": win, "return": ret, "bets": [
                    {"type": b_["type"], "number": b_["number"], "amount": b_["amount"], "won": games_v2.bet_wins(b_["type"], b_["number"] or 0, pocket)} for b_ in rbets],
                    "bet": rbets[0]["type"] if len(rbets) == 1 else "table"}

            elif game_type == "towers":
                # Choose how high to climb (1-6 floors). Each floor has 4 doors and 1 hides a trap.
                try:
                    target_floors = int(payload.get("floors", 1))
                except (TypeError, ValueError):
                    target_floors = 1
                target_floors = max(1, min(games_v2.TOWERS_MAX, target_floors))
                cleared = 0
                for _ in range(target_floors):
                    if secrets.randbelow(4) == 0:
                        break
                    cleared += 1
                win = (cleared == target_floors)
                mult = TOWERS_MULT[target_floors] if win else 0.0
                outcome_detail = {"floors_target": target_floors, "floors_cleared": cleared, "won": win}

            if game_type not in ("dice", "rps", "roulette", "towers", "crash", "wheel", "coinflip") and payload.get("forced_emoji_win") is not None:
                win = bool(payload["forced_emoji_win"])
                custom_mult = float(payload.get("forced_emoji_mult") or (outcome_detail.get("target", 1.90) if game_type == "crash" else 1.90))
                mult = custom_mult if win else 0.0
                outcome_detail["won"] = win
                if game_type == "coinflip":
                    ch = outcome_detail.get("choice", "heads")
                    outcome_detail["landed"] = ch if win else ("tails" if ch == "heads" else "heads")
                elif game_type == "rps":
                    pm = outcome_detail.get("player_move", "rock")
                    beats = {"rock": "scissors", "paper": "rock", "scissors": "paper"}
                    loses_to = {"rock": "paper", "paper": "scissors", "scissors": "rock"}
                    outcome_detail["bot_move"] = beats[pm] if win else loses_to[pm]

            payout, new_bal = _settle_bot_match(conn, match_id, player_id, resource_type, stake, mult, game_type)
            conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(outcome_detail), match_id))

            return {
                "success": True,
                "match_id": match_id,
                "game_type": game_type,
                "mode": "bot",
                "resource_type": resource_type,
                "stake": _fmt_amt(stake),
                "multiplier": mult,
                "payout": payout,
                "net_profit": _fmt_amt(payout - stake),
                "new_balance": new_bal,
                "outcome": outcome_detail
            }
    finally:
        conn.close()

# ---------------------------------------------------------------------------
# Stateful Multi-Step Bot Games (Mines, Hi-Lo, Connect4, 2048 Sprint)
# ---------------------------------------------------------------------------
def start_stateful_bot_game(player_id: int, game_type: str, resource_type: str, stake: float, options: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    _validate_resource_and_stake(resource_type, stake)
    options = options or {}
    if game_type not in ("mines", "hilo", "connect4", "sprint2048", "ludo", "blackjack"):
        raise HTTPException(status_code=400, detail="Unsupported stateful game.")

    match_id = "BET-" + str(uuid.uuid4())[:10].upper()
    conn = get_db_connection()
    try:
        with conn:
            u = conn.execute("SELECT first_name FROM users WHERE telegram_id = ?", (player_id,)).fetchone()
            pname = u["first_name"] if u and u["first_name"] else f"Player_{player_id}"
            try: _mc = int(options.get("mines", 5))
            except (TypeError, ValueError): _mc = 5
            _mc = max(games_v2.MINES_MIN, min(games_v2.MINES_MAX, _mc))
            _pu = {"mines": games_v2.MINES_CAP - 1.0, "blackjack": games_v2.BJ_WIN * 2 - 1.0}.get(game_type)
            _check_bot_bet_cap(conn, player_id, resource_type, stake, game_type, _pu)
            _lock_user_stake(conn, player_id, resource_type, stake, match_id, f"Bot {game_type}")

            state = {}
            if game_type == "mines":
                # 25 tiles, 3-12 hidden mines (player's choice). Multiplier follows the true odds x 90%, capped at 5x.
                mine_positions = _SECURE_RNG.sample(range(25), _mc)
                state = {"mines": mine_positions, "count": _mc, "revealed": [], "busted": False, "mult": 1.0}
            elif game_type == "blackjack":
                state = games_v2.bj_deal()
            elif game_type == "hilo":
                card = secrets.randbelow(13) + 1
                state = {"current_card": card, "hits": 0, "busted": False, "mult": 1.0, "tier_mults": [1.0, 1.35, 1.90], "history": [card], "next": _hilo_next_info(card)}
            elif game_type == "connect4":
                board = [[0 for _ in range(7)] for _ in range(6)]
                state = {"board": board, "turn": 1, "winner": 0}
            elif game_type == "sprint2048":
                board = _init_2048_board()
                state = {"board": board, "score": 0, "moves": 0, "max_moves": 35, "target_score": 450}
            elif game_type == "ludo":
                from app.ludo_engine import create_ludo_game, fill_ludo_with_ai, start_ludo_game
                lg = create_ludo_game(host_id=player_id, host_name=pname, num_players=2)
                fill_ludo_with_ai(lg["id"])
                start_ludo_game(lg["id"], player_id)
                state = {
                    "ludo_game_id": lg["id"],
                    "ludo_game": lg,
                    "ludo_snapshot": {
                        "status": lg["status"],
                        "turn_idx": lg["turn_idx"],
                        "last_roll": lg["last_roll"],
                        "awaiting_pawn_choice": lg["awaiting_pawn_choice"],
                        "movable_pawns": lg["movable_pawns"],
                        "players": lg["players"],
                        "winners": lg.get("winners", []),
                        "logs": lg.get("logs", [])[-6:]
                    }
                }

            conn.execute(
                '''INSERT INTO bet_matches (id, game_type, mode, resource_type, stake, p1_id, p1_name, p2_id, p2_name, status, state_json)
                   VALUES (?, ?, 'bot', ?, ?, ?, ?, -99, '🤖 House Bot', 'active', ?)''',
                (match_id, game_type, resource_type, stake, player_id, pname, json.dumps(state))
            )

            if game_type == "blackjack" and state.get("done"):
                payout, new_bal = _settle_bot_match(conn, match_id, player_id, resource_type, stake, state["mult"], "blackjack")
                conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))
                return {"success": True, "match_id": match_id, "game_type": game_type, "mode": "bot", "resource_type": resource_type,
                        "stake": _fmt_amt(stake), "finished": True, "won": payout > stake, "multiplier": state["mult"], "payout": payout,
                        "new_balance": new_bal, "public_state": _sanitize_state_for_client(game_type, state)}
            return {
                "success": True,
                "match_id": match_id,
                "game_type": game_type,
                "mode": "bot",
                "resource_type": resource_type,
                "stake": _fmt_amt(stake),
                "public_state": _sanitize_state_for_client(game_type, state)
            }
    finally:
        conn.close()

def _sanitize_state_for_client(game_type: str, state: dict, reveal_all: bool = False) -> dict:
    if game_type == "mines":
        cnt = int(state.get("count", 6))
        hits = len(state.get("revealed", []))
        out = {
            "revealed": state.get("revealed", []),
            "busted": state.get("busted", False),
            "mult": state.get("mult", 1.0),
            "hits": hits,
            "count": cnt,
            "next_mult": games_v2.mines_mult(cnt, hits + 1) if hits < games_v2.MINES_TILES - cnt else None,
            "ladder": games_v2.mines_ladder(cnt),
            "cap": games_v2.MINES_CAP,
        }
        if reveal_all or state.get("busted"):
            out["mines"] = state.get("mines", [])
        return out
    if game_type == "blackjack":
        return games_v2.bj_public(state)
    return state

def action_stateful_bot_game(player_id: int, match_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    conn = get_db_connection()
    try:
        with conn:
            row = conn.execute("SELECT * FROM bet_matches WHERE id = ?", (match_id,)).fetchone()
            if not row or row["status"] != "active" or row["mode"] != "bot":
                raise HTTPException(status_code=404, detail="Active bot match not found.")
            if row["p1_id"] != player_id:
                raise HTTPException(status_code=403, detail="Not your match.")

            game_type = row["game_type"]
            resource_type = row["resource_type"]
            stake = float(row["stake"])
            state = json.loads(row["state_json"] or "{}")
            act = str(payload.get("action", "")).lower()

            if game_type == "mines":
                cnt = int(state.get("count", 6))
                if act == "cashout":
                    hits = len(state["revealed"])
                    if hits == 0:
                        raise HTTPException(status_code=400, detail="Reveal at least 1 safe tile before cashing out.")
                    mult = games_v2.mines_mult(cnt, hits)
                    payout, new_bal = _settle_bot_match(conn, match_id, player_id, resource_type, stake, mult, "mines")
                    return {"success": True, "finished": True, "won": True, "multiplier": mult, "payout": payout, "new_balance": new_bal,
                            "public_state": _sanitize_state_for_client("mines", state, reveal_all=True)}
                tile = int(payload.get("tile", -1))
                if tile < 0 or tile >= games_v2.MINES_TILES or tile in state["revealed"]:
                    raise HTTPException(status_code=400, detail="Invalid tile.")
                if tile in state["mines"]:
                    state["busted"] = True
                    state["mult"] = 0.0
                    conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))
                    payout, new_bal = _settle_bot_match(conn, match_id, player_id, resource_type, stake, 0.0, "mines")
                    ps = _sanitize_state_for_client("mines", state, reveal_all=True); ps["hit_tile"] = tile
                    return {"success": True, "finished": True, "won": False, "multiplier": 0.0, "payout": payout, "new_balance": new_bal, "public_state": ps}
                state["revealed"].append(tile)
                hits = len(state["revealed"])
                mult = games_v2.mines_mult(cnt, hits)
                state["mult"] = mult
                conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))
                if mult >= games_v2.MINES_CAP or hits >= games_v2.MINES_TILES - cnt:
                    payout, new_bal = _settle_bot_match(conn, match_id, player_id, resource_type, stake, mult, "mines")
                    return {"success": True, "finished": True, "won": True, "multiplier": mult, "payout": payout, "new_balance": new_bal,
                            "auto_cashout": True, "public_state": _sanitize_state_for_client("mines", state, reveal_all=True)}
                return {"success": True, "finished": False, "public_state": _sanitize_state_for_client("mines", state)}

            elif game_type == "blackjack":
                if state.get("done"):
                    raise HTTPException(status_code=400, detail="This hand is already finished.")
                stake_total = stake
                if act == "double":
                    if len(state["player"]) != 2 or state.get("doubled"):
                        raise HTTPException(status_code=400, detail="You can only double on your first two cards.")
                    _lock_user_stake(conn, player_id, resource_type, stake, match_id, "Blackjack double")
                    stake_total = _fmt_amt(stake * 2)
                    state["doubled"] = True
                    conn.execute("UPDATE bet_matches SET stake = ? WHERE id = ?", (stake_total, match_id))
                    games_v2.bj_hit(state)
                    if not state["done"]:
                        games_v2.bj_stand(state)
                elif act == "hit":
                    games_v2.bj_hit(state)
                    if not state["done"] and games_v2.hand_value(state["player"])[0] == 21:
                        games_v2.bj_stand(state)
                elif act == "stand":
                    games_v2.bj_stand(state)
                else:
                    raise HTTPException(status_code=400, detail="Choose hit, stand or double.")
                conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))
                if not state["done"]:
                    return {"success": True, "finished": False, "public_state": _sanitize_state_for_client("blackjack", state)}
                payout, new_bal = _settle_bot_match(conn, match_id, player_id, resource_type, stake_total, state["mult"], "blackjack")
                return {"success": True, "finished": True, "won": payout > stake_total, "multiplier": state["mult"], "payout": payout,
                        "new_balance": new_bal, "stake_total": stake_total, "public_state": _sanitize_state_for_client("blackjack", state)}

            elif game_type == "hilo":
                if act == "cashout":
                    if state["hits"] == 0:
                        raise HTTPException(status_code=400, detail="Win at least 1 prediction before cashing out.")
                    mult = round(min(1.90, float(state.get("mult", 1.05))), 2)
                    payout, new_bal = _settle_bot_match(conn, match_id, player_id, resource_type, stake, mult, "hilo")
                    return {"success": True, "finished": True, "won": True, "multiplier": mult, "payout": payout, "new_balance": new_bal, "public_state": state}
                guess = str(payload.get("guess", "high")).lower()
                next_card = secrets.randbelow(13) + 1
                prev_card = state["current_card"]
                # Probability-weighted fair multiplier (90% RTP / 10% House Edge, capped at 1.90x)
                favorable = (13 - prev_card) if guess == "high" else (prev_card - 1)
                if guess not in ("high", "low"):
                    raise HTTPException(status_code=400, detail="Guess HIGH or LOW.")
                if favorable < 6:
                    raise HTTPException(status_code=400, detail=f"{guess.upper()} on a {prev_card} is too unlikely ({favorable}/13) to pay fairly. Pick the other side.")
                win_prob = max(1, favorable) / 13.0
                step_mult = round(min(1.90, max(1.05, 0.90 / win_prob)), 2)

                state["history"].append(next_card)
                state["current_card"] = next_card
                correct = (next_card > prev_card) if guess == "high" else (next_card < prev_card)
                if not correct:
                    state["busted"] = True
                    state["mult"] = 0.0
                    conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))
                    payout, new_bal = _settle_bot_match(conn, match_id, player_id, resource_type, stake, 0.0, "hilo")
                    return {"success": True, "finished": True, "won": False, "multiplier": 0.0, "payout": payout, "new_balance": new_bal, "public_state": state}
                state["hits"] += 1
                curr_mult = float(state.get("mult", 1.0))
                new_mult = round(min(1.90, curr_mult * step_mult if state["hits"] > 1 else step_mult), 2)
                state["mult"] = new_mult
                state["next"] = _hilo_next_info(next_card, new_mult)
                if state["hits"] >= 2 or new_mult >= 1.90:
                    conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))
                    payout, new_bal = _settle_bot_match(conn, match_id, player_id, resource_type, stake, new_mult, "hilo")
                    return {"success": True, "finished": True, "won": True, "multiplier": new_mult, "payout": payout, "new_balance": new_bal, "public_state": state}
                conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))
                return {"success": True, "finished": False, "public_state": state}

            elif game_type == "connect4":
                from app.arcade_engine import _drop_c4_piece, _check_c4_win, _get_c4_valid_cols
                if act == "forfeit":
                    payout, new_bal = _settle_bot_match(conn, match_id, player_id, resource_type, stake, 0.0, "connect4")
                    return {"success": True, "finished": True, "won": False, "multiplier": 0.0, "payout": payout, "new_balance": new_bal, "public_state": state}
                col = int(payload.get("col", -1))
                board = state["board"]
                if col not in _get_c4_valid_cols(board):
                    raise HTTPException(status_code=400, detail="Column is full or invalid.")
                _drop_c4_piece(board, col, 1)
                if _check_c4_win(board, 1):
                    state["winner"] = 1
                    conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))
                    payout, new_bal = _settle_bot_match(conn, match_id, player_id, resource_type, stake, 1.90, "connect4")
                    return {"success": True, "finished": True, "won": True, "multiplier": 1.90, "payout": payout, "new_balance": new_bal, "public_state": state}
                if not _get_c4_valid_cols(board):
                    payout, new_bal = _settle_bot_match(conn, match_id, player_id, resource_type, stake, 1.0, "connect4")
                    return {"success": True, "finished": True, "won": False, "tie": True, "multiplier": 1.0, "payout": payout, "new_balance": new_bal, "public_state": state}
                # Smart AI reply
                ai_col = _pick_smart_c4_ai_col(board)
                _drop_c4_piece(board, ai_col, 2)
                if _check_c4_win(board, 2):
                    state["winner"] = 2
                    conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))
                    payout, new_bal = _settle_bot_match(conn, match_id, player_id, resource_type, stake, 0.0, "connect4")
                    return {"success": True, "finished": True, "won": False, "multiplier": 0.0, "payout": payout, "new_balance": new_bal, "public_state": state}
                if not _get_c4_valid_cols(board):
                    payout, new_bal = _settle_bot_match(conn, match_id, player_id, resource_type, stake, 1.0, "connect4")
                    return {"success": True, "finished": True, "won": False, "tie": True, "multiplier": 1.0, "payout": payout, "new_balance": new_bal, "public_state": state}
                conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))
                return {"success": True, "finished": False, "public_state": state}

            elif game_type == "sprint2048":
                if act == "finish":
                    won = state["score"] >= state["target_score"]
                    mult = 1.90 if won else 0.0
                    payout, new_bal = _settle_bot_match(conn, match_id, player_id, resource_type, stake, mult, "sprint2048")
                    return {"success": True, "finished": True, "won": won, "multiplier": mult, "payout": payout, "new_balance": new_bal, "public_state": state}
                direction = str(payload.get("direction", "")).lower()
                if direction not in ("up", "down", "left", "right"):
                    raise HTTPException(status_code=400, detail="Invalid 2048 move direction.")
                moved, gained, new_board = _slide_2048_board(state["board"], direction)
                if moved:
                    state["board"] = new_board
                    state["score"] += gained
                    state["moves"] += 1
                    _spawn_2048_tile(state["board"])
                if state["score"] >= state["target_score"]:
                    conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))
                    payout, new_bal = _settle_bot_match(conn, match_id, player_id, resource_type, stake, 1.90, "sprint2048")
                    return {"success": True, "finished": True, "won": True, "multiplier": 1.90, "payout": payout, "new_balance": new_bal, "public_state": state}
                if state["moves"] >= state["max_moves"] or not _has_2048_moves(state["board"]):
                    conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))
                    payout, new_bal = _settle_bot_match(conn, match_id, player_id, resource_type, stake, 0.0, "sprint2048")
                    return {"success": True, "finished": True, "won": False, "multiplier": 0.0, "payout": payout, "new_balance": new_bal, "public_state": state}
                conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))
                return {"success": True, "finished": False, "public_state": state}

            elif game_type == "ludo":
                from app.ludo_engine import _ACTIVE_LUDO_GAMES, roll_ludo_dice, move_ludo_pawn, forfeit_or_exit_ludo_game, execute_ai_turn_if_needed
                lg_id = state.get("ludo_game_id")
                if lg_id and lg_id not in _ACTIVE_LUDO_GAMES and state.get("ludo_game"):
                    _ACTIVE_LUDO_GAMES[lg_id] = state["ludo_game"]
                lg = _ACTIVE_LUDO_GAMES.get(lg_id)
                if not lg:
                    payout, new_bal = _settle_bot_match(conn, match_id, player_id, resource_type, stake, 1.0, "ludo")
                    return {"success": True, "finished": True, "won": False, "tie": True, "payout": payout, "new_balance": new_bal}
                if act == "roll":
                    roll_ludo_dice(lg_id, player_id)
                    execute_ai_turn_if_needed(lg_id)
                elif act == "move":
                    move_ludo_pawn(lg_id, player_id, int(payload.get("pawn_id", 0)))
                    execute_ai_turn_if_needed(lg_id)
                elif act == "forfeit":
                    forfeit_or_exit_ludo_game(lg_id, player_id)
                lg = _ACTIVE_LUDO_GAMES.get(lg_id)
                state["ludo_game"] = lg
                state["ludo_snapshot"] = {
                    "status": lg["status"],
                    "turn_idx": lg["turn_idx"],
                    "last_roll": lg["last_roll"],
                    "awaiting_pawn_choice": lg["awaiting_pawn_choice"],
                    "movable_pawns": lg["movable_pawns"],
                    "players": lg["players"],
                    "winners": lg.get("winners", []),
                    "logs": lg.get("logs", [])[-6:]
                }
                if lg["status"] == "finished":
                    winners = lg.get("winners", [])
                    first_w = winners[0] if winners else None
                    first_w_id = first_w.get("id") if isinstance(first_w, dict) else first_w
                    won = (first_w_id == player_id)
                    mult = 1.90 if won else 0.0
                    conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))
                    payout, new_bal = _settle_bot_match(conn, match_id, player_id, resource_type, stake, mult, "ludo")
                    return {"success": True, "finished": True, "won": won, "multiplier": mult, "payout": payout, "new_balance": new_bal, "public_state": state}
                conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))
                return {"success": True, "finished": False, "public_state": state}

    finally:
        conn.close()

# ---------------------------------------------------------------------------
# PvP Wager Room Lifecycle (1.80x Winner Payout • 10% House Rake)
# ---------------------------------------------------------------------------
def create_pvp_wager(p1_id: int, game_type: str, resource_type: str, stake: float, choice_payload: Dict[str, Any] = None) -> Dict[str, Any]:
    if game_type not in BETTING_GAMES:
        raise HTTPException(status_code=400, detail="Unknown game type.")
    _validate_resource_and_stake(resource_type, stake)
    choice_payload = choice_payload or {}

    match_id = "PVP-" + str(uuid.uuid4())[:8].upper()
    conn = get_db_connection()
    try:
        with conn:
            u = conn.execute("SELECT first_name FROM users WHERE telegram_id = ?", (p1_id,)).fetchone()
            p1_name = u["first_name"] if u and u["first_name"] else f"Player_{p1_id}"
            _lock_user_stake(conn, p1_id, resource_type, stake, match_id, f"PvP Lobby {game_type}")

            state: Dict[str, Any] = {"p1_choice": choice_payload}
            if game_type == "connect4":
                state = {"board": [[0 for _ in range(7)] for _ in range(6)], "turn": 1, "winner": 0}
            elif game_type == "sprint2048":
                board = _init_2048_board()
                state = {"initial_board": board, "p1_board": [r[:] for r in board], "p2_board": [r[:] for r in board], "p1_score": 0, "p2_score": 0, "p1_moves": 0, "p2_moves": 0, "max_moves": 35, "p1_done": False, "p2_done": False}
            elif game_type == "ludo":
                from app.ludo_engine import create_ludo_game
                lg = create_ludo_game(host_id=p1_id, host_name=p1_name, num_players=2)
                state = {"ludo_game_id": lg["id"], "ludo_game": lg}

            conn.execute(
                '''INSERT INTO bet_matches (id, game_type, mode, resource_type, stake, p1_id, p1_name, status, state_json)
                   VALUES (?, ?, 'pvp', ?, ?, ?, ?, 'waiting', ?)''',
                (match_id, game_type, resource_type, stake, p1_id, p1_name, json.dumps(state))
            )
            return {
                "success": True,
                "match_id": match_id,
                "game_type": game_type,
                "resource_type": resource_type,
                "stake": _fmt_amt(stake),
                "potential_win": _fmt_amt(stake * settings.PVP_WIN_MULTIPLIER),
                "status": "waiting"
            }
    finally:
        conn.close()

def cancel_pvp_wager(user_id: int, match_id: str) -> Dict[str, Any]:
    conn = get_db_connection()
    try:
        with conn:
            row = conn.execute("SELECT * FROM bet_matches WHERE id = ?", (match_id,)).fetchone()
            if not row or row["status"] != "waiting":
                raise HTTPException(status_code=400, detail="Only waiting challenges can be cancelled.")
            if row["p1_id"] != user_id:
                raise HTTPException(status_code=403, detail="Only creator can cancel.")
            res_type = row["resource_type"]
            stake = _fmt_amt(float(row["stake"]))
            bal_col = f"{res_type}_balance"
            lock_col = f"{res_type}_locked"
            if not _claim_match(conn, match_id, "waiting", "cancelled"):
                raise HTTPException(status_code=409, detail="Challenge was already joined or cancelled.")
            ensure_wallet(conn, user_id)
            conn.execute(
                f"UPDATE resource_wallets SET {bal_col} = {bal_col} + ?, {lock_col} = {_unlock_sql(lock_col)}, updated_at = CURRENT_TIMESTAMP WHERE telegram_id = ?",
                (stake, stake, stake, user_id)
            )
            new_bal = _wallet_bal(conn, user_id, bal_col)
            conn.execute(
                '''INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note)
                   VALUES (?, ?, 'bet_cancel_refund', ?, ?, ?, 'Cancelled open PvP duel')''',
                (user_id, res_type, stake, new_bal, match_id)
            )
            conn.execute("UPDATE bet_matches SET finished_at = CURRENT_TIMESTAMP WHERE id = ?", (match_id,))
            return {"success": True, "refunded": stake, "new_balance": new_bal}
    finally:
        conn.close()

def join_pvp_wager(p2_id: int, match_id: str, p2_payload: Dict[str, Any] = None) -> Dict[str, Any]:
    p2_payload = p2_payload or {}
    conn = get_db_connection()
    try:
        with conn:
            row = conn.execute("SELECT * FROM bet_matches WHERE id = ?", (match_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Match not found.")
            if row["status"] != "waiting":
                raise HTTPException(status_code=400, detail="Match already started or finished.")
            if row["p1_id"] == p2_id:
                raise HTTPException(status_code=400, detail="You cannot bet against yourself.")

            game_type = row["game_type"]
            res_type = row["resource_type"]
            stake = float(row["stake"])
            p1_id = row["p1_id"]
            u = conn.execute("SELECT first_name FROM users WHERE telegram_id = ?", (p2_id,)).fetchone()
            p2_name = u["first_name"] if u and u["first_name"] else f"Player_{p2_id}"

            if not _claim_match(conn, match_id, "waiting", "active"):
                raise HTTPException(status_code=409, detail="Someone else just joined this match.")
            _lock_user_stake(conn, p2_id, res_type, stake, match_id, f"Joined PvP {game_type}")
            conn.execute("UPDATE bet_matches SET p2_id = ?, p2_name = ? WHERE id = ?", (p2_id, p2_name, match_id))
            updated = dict(conn.execute("SELECT * FROM bet_matches WHERE id = ?", (match_id,)).fetchone())
            state = json.loads(updated["state_json"] or "{}")

            # Instant resolution PvP games resolve immediately on Join!
            if game_type in ("coinflip", "dice", "wheel", "crash", "hilo", "rps", "mines"):
                winner_id, result_state = _resolve_instant_pvp(game_type, p1_id, p2_id, state, p2_payload)
                conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(result_state), match_id))
                payout, house_fee = _release_and_settle_pvp(conn, updated, winner_id)
                return {
                    "success": True,
                    "finished": True,
                    "match_id": match_id,
                    "game_type": game_type,
                    "winner_id": winner_id,
                    "winner_name": row["p1_name"] if winner_id == p1_id else (p2_name if winner_id == p2_id else "Draw"),
                    "payout": payout,
                    "house_fee": house_fee,
                    "result": result_state
                }

            elif game_type == "ludo":
                from app.ludo_engine import _ACTIVE_LUDO_GAMES, join_ludo_game, start_ludo_game
                lg_id = state.get("ludo_game_id")
                if lg_id and lg_id not in _ACTIVE_LUDO_GAMES and state.get("ludo_game"):
                    _ACTIVE_LUDO_GAMES[lg_id] = state["ludo_game"]
                join_ludo_game(lg_id, p2_id, p2_name)
                start_ludo_game(lg_id, p1_id)
                lg = _ACTIVE_LUDO_GAMES.get(lg_id)
                if lg:
                    state["ludo_game"] = lg
                    conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))

            return {"success": True, "finished": False, "match_id": match_id, "game_type": game_type, "status": "active"}
    finally:
        conn.close()

def _resolve_instant_pvp(game_type: str, p1_id: int, p2_id: int, state: dict, p2_payload: dict) -> Tuple[int, dict]:
    p1_choice = state.get("p1_choice", {})
    if game_type == "coinflip":
        p1_side = str(p1_choice.get("choice", "heads")).lower()
        p2_side = "tails" if p1_side == "heads" else "heads"
        landed = "heads" if secrets.randbelow(2) == 0 else "tails"
        winner = p1_id if landed == p1_side else p2_id
        return winner, {"p1_side": p1_side, "p2_side": p2_side, "landed": landed}

    elif game_type == "dice":
        raw_choice = str(p1_choice.get("choice") or p1_choice.get("direction") or "high").strip().lower()
        alias_map = {"h": "high", "high": "high", "l": "low", "low": "low", "o": "odd", "odd": "odd", "e": "even", "even": "even"}
        mode = alias_map.get(raw_choice, "high")
        if mode in ("high", "low"):
            r1 = secrets.randbelow(6) + 1
            r2 = secrets.randbelow(6) + 1
            while r1 == r2:
                r2 = secrets.randbelow(6) + 1
            if mode == "high":
                winner = p1_id if r1 > r2 else p2_id
            else:
                winner = p1_id if r1 < r2 else p2_id
            return winner, {"mode": mode, "p1_roll": r1, "p2_roll": r2}
        else:
            p1_side = mode
            p2_side = "even" if p1_side == "odd" else "odd"
            roll = secrets.randbelow(6) + 1
            parity = "odd" if roll % 2 == 1 else "even"
            winner = p1_id if parity == p1_side else p2_id
            return winner, {"mode": mode, "p1_side": p1_side, "p2_side": p2_side, "roll": roll, "parity": parity}

    elif game_type == "wheel":
        segments = [0.4, 0.8, 1.1, 1.3, 1.5, 1.9, 2.5, 5.0]
        s1 = segments[secrets.randbelow(len(segments))]
        s2 = segments[secrets.randbelow(len(segments))]
        while s1 == s2:
            s2 = segments[secrets.randbelow(len(segments))]
        winner = p1_id if s1 > s2 else p2_id
        return winner, {"p1_spin": s1, "p2_spin": s2}

    elif game_type == "crash":
        t1 = max(1.10, min(10.0, float(p1_choice.get("target", 1.50))))
        t2 = max(1.10, min(10.0, float(p2_payload.get("target", 1.50))))
        r = secrets.randbelow(10000) / 10000.0
        crash_pt = min(15.0, max(1.05, round(0.95 / max(0.01, 1.0 - r), 2)))
        p1_ok = crash_pt >= t1
        p2_ok = crash_pt >= t2
        if p1_ok and not p2_ok:
            winner = p1_id
        elif p2_ok and not p1_ok:
            winner = p2_id
        elif p1_ok and p2_ok:
            winner = p1_id if t1 > t2 else (p2_id if t2 > t1 else 0)
        else:
            winner = 0 # both busted -> draw refund
        return winner, {"p1_target": t1, "p2_target": t2, "crash_point": crash_pt}

    elif game_type == "hilo":
        c1 = secrets.randbelow(13) + 1
        c2 = secrets.randbelow(13) + 1
        while c1 == c2:
            c2 = secrets.randbelow(13) + 1
        winner = p1_id if c1 > c2 else p2_id
        return winner, {"p1_card": c1, "p2_card": c2}

    elif game_type == "rps":
        m1 = str(p1_choice.get("move", "rock")).lower()
        m2 = str(p2_payload.get("move", "paper")).lower()
        beats = {"rock": "scissors", "paper": "rock", "scissors": "paper"}
        if m1 == m2:
            winner = 0 # draw -> 100% refund
        elif beats.get(m1) == m2:
            winner = p1_id
        else:
            winner = p2_id
        return winner, {"p1_move": m1, "p2_move": m2}

    elif game_type == "mines":
        # Both pick a tile 0..24; whoever avoids more mines in 3 quick auto-picks vs hidden mines
        mines = set(_SECURE_RNG.sample(range(25), 5))
        t1 = int(p1_choice.get("tile", secrets.randbelow(25))) % 25
        t2 = int(p2_payload.get("tile", secrets.randbelow(25))) % 25
        hit1 = t1 in mines
        hit2 = t2 in mines
        if not hit1 and hit2:
            winner = p1_id
        elif not hit2 and hit1:
            winner = p2_id
        else:
            winner = 0
        return winner, {"mines": list(mines), "p1_tile": t1, "p2_tile": t2, "p1_bombed": hit1, "p2_bombed": hit2}

    return 0, {}

def action_pvp_live_game(user_id: int, match_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Handles live turn-based PvP moves for Connect 4, Ludo, and 2048 Sprint."""
    conn = get_db_connection()
    try:
        with conn:
            row = conn.execute("SELECT * FROM bet_matches WHERE id = ?", (match_id,)).fetchone()
            if not row or row["status"] != "active" or row["mode"] != "pvp":
                raise HTTPException(status_code=404, detail="Active PvP match not found.")
            if user_id not in (row["p1_id"], row["p2_id"]):
                raise HTTPException(status_code=403, detail="Spectators cannot move.")

            game_type = row["game_type"]
            state = json.loads(row["state_json"] or "{}")
            act = str(payload.get("action", "")).lower()
            match_dict = dict(row)

            if act == "forfeit":
                winner_id = row["p2_id"] if user_id == row["p1_id"] else row["p1_id"]
                payout, fee = _release_and_settle_pvp(conn, match_dict, winner_id)
                return {"success": True, "finished": True, "winner_id": winner_id, "payout": payout}

            if game_type == "connect4":
                from app.arcade_engine import _drop_c4_piece, _check_c4_win, _get_c4_valid_cols
                p_num = 1 if user_id == row["p1_id"] else 2
                if state["turn"] != p_num:
                    raise HTTPException(status_code=400, detail="Wait for opponent's turn.")
                col = int(payload.get("col", -1))
                board = state["board"]
                if col not in _get_c4_valid_cols(board):
                    raise HTTPException(status_code=400, detail="Column is full.")
                _drop_c4_piece(board, col, p_num)
                if _check_c4_win(board, p_num):
                    state["winner"] = p_num
                    conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))
                    payout, _ = _release_and_settle_pvp(conn, match_dict, user_id)
                    return {"success": True, "finished": True, "winner_id": user_id, "payout": payout, "state": state}
                if not _get_c4_valid_cols(board):
                    payout, _ = _release_and_settle_pvp(conn, match_dict, 0)
                    return {"success": True, "finished": True, "winner_id": 0, "payout": payout, "state": state}
                state["turn"] = 2 if p_num == 1 else 1
                conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))
                return {"success": True, "finished": False, "state": state}

            elif game_type == "sprint2048":
                is_p1 = (user_id == row["p1_id"])
                b_key = "p1_board" if is_p1 else "p2_board"
                s_key = "p1_score" if is_p1 else "p2_score"
                m_key = "p1_moves" if is_p1 else "p2_moves"
                d_key = "p1_done" if is_p1 else "p2_done"
                if state[d_key]:
                    raise HTTPException(status_code=400, detail="You already finished your 35 moves!")
                direction = str(payload.get("direction", "")).lower()
                moved, gained, new_b = _slide_2048_board(state[b_key], direction)
                if moved:
                    state[b_key] = new_b
                    state[s_key] += gained
                    state[m_key] += 1
                    _spawn_2048_tile(state[b_key])
                if state[m_key] >= state["max_moves"] or not _has_2048_moves(state[b_key]):
                    state[d_key] = True

                conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))
                if state["p1_done"] and state["p2_done"]:
                    w_id = row["p1_id"] if state["p1_score"] > state["p2_score"] else (row["p2_id"] if state["p2_score"] > state["p1_score"] else 0)
                    payout, _ = _release_and_settle_pvp(conn, match_dict, w_id)
                    return {"success": True, "finished": True, "winner_id": w_id, "payout": payout, "state": state}
                return {"success": True, "finished": False, "state": state}

            elif game_type == "ludo":
                from app.ludo_engine import _ACTIVE_LUDO_GAMES, roll_ludo_dice, move_ludo_pawn
                lg_id = state.get("ludo_game_id")
                if lg_id and lg_id not in _ACTIVE_LUDO_GAMES and state.get("ludo_game"):
                    _ACTIVE_LUDO_GAMES[lg_id] = state["ludo_game"]
                if act == "roll":
                    roll_ludo_dice(lg_id, user_id)
                elif act == "move":
                    move_ludo_pawn(lg_id, user_id, int(payload.get("pawn_id", 0)))
                lg = _ACTIVE_LUDO_GAMES.get(lg_id)
                if lg:
                    state["ludo_game"] = lg
                    state["ludo_snapshot"] = {
                        "status": lg["status"],
                        "turn_idx": lg["turn_idx"],
                        "last_roll": lg["last_roll"],
                        "awaiting_pawn_choice": lg["awaiting_pawn_choice"],
                        "movable_pawns": lg["movable_pawns"],
                        "players": lg["players"],
                        "winners": lg.get("winners", []),
                        "logs": lg.get("logs", [])[-6:]
                    }
                    conn.execute("UPDATE bet_matches SET state_json = ? WHERE id = ?", (json.dumps(state), match_id))
                if lg and lg["status"] == "finished":
                    winners = lg.get("winners", [])
                    first_w = winners[0] if winners else 0
                    w_id = first_w.get("id", 0) if isinstance(first_w, dict) else int(first_w or 0)
                    payout, _ = _release_and_settle_pvp(conn, match_dict, w_id)
                    return {"success": True, "finished": True, "winner_id": w_id, "payout": payout, "state": state}
                return {"success": True, "finished": False, "state": state}
    finally:
        conn.close()

# ---------------------------------------------------------------------------
# Helpers: Smart Connect4 AI & Server-Side 2048 Engine
# ---------------------------------------------------------------------------
def _pick_smart_c4_ai_col(board: list) -> int:
    from app.arcade_engine import _drop_c4_piece, _check_c4_win, _get_c4_valid_cols
    valid = _get_c4_valid_cols(board)
    # 1. Immediate AI win
    for c in valid:
        b = [r[:] for r in board]
        _drop_c4_piece(b, c, 2)
        if _check_c4_win(b, 2):
            return c
    # 2. Immediate block
    for c in valid:
        b = [r[:] for r in board]
        _drop_c4_piece(b, c, 1)
        if _check_c4_win(b, 1):
            return c
    # 3. Prefer safe center columns that don't give player immediate win above
    safe = []
    for c in [3, 2, 4, 1, 5, 0, 6]:
        if c not in valid:
            continue
        b = [r[:] for r in board]
        r_idx = _drop_c4_piece(b, c, 2)
        gives_win = False
        if r_idx > 0:
            b2 = [r[:] for r in b]
            _drop_c4_piece(b2, c, 1)
            if _check_c4_win(b2, 1):
                gives_win = True
        if not gives_win:
            safe.append(c)
    return safe[0] if safe else valid[0]

def _spawn_2048_tile(board: list):
    empty = [(r, c) for r in range(4) for c in range(4) if board[r][c] == 0]
    if empty:
        r, c = _SECURE_RNG.choice(empty)
        board[r][c] = 4 if secrets.randbelow(10) == 0 else 2

def _init_2048_board() -> list:
    b = [[0] * 4 for _ in range(4)]
    _spawn_2048_tile(b)
    _spawn_2048_tile(b)
    return b

def _slide_row_left(row: list) -> Tuple[list, int]:
    non_zero = [v for v in row if v != 0]
    merged = []
    gain = 0
    i = 0
    while i < len(non_zero):
        if i + 1 < len(non_zero) and non_zero[i] == non_zero[i + 1]:
            val = non_zero[i] * 2
            merged.append(val)
            gain += val
            i += 2
        else:
            merged.append(non_zero[i])
            i += 1
    while len(merged) < 4:
        merged.append(0)
    return merged, gain

def _slide_2048_board(board: list, direction: str) -> Tuple[bool, int, list]:
    b = [r[:] for r in board]
    total_gain = 0
    if direction == "left":
        nb = []
        for r in range(4):
            mr, g = _slide_row_left(b[r])
            nb.append(mr)
            total_gain += g
    elif direction == "right":
        nb = []
        for r in range(4):
            mr, g = _slide_row_left(b[r][::-1])
            nb.append(mr[::-1])
            total_gain += g
    elif direction == "up":
        nb = [[0]*4 for _ in range(4)]
        for c in range(4):
            col = [b[r][c] for r in range(4)]
            mc, g = _slide_row_left(col)
            total_gain += g
            for r in range(4):
                nb[r][c] = mc[r]
    elif direction == "down":
        nb = [[0]*4 for _ in range(4)]
        for c in range(4):
            col = [b[r][c] for r in range(3, -1, -1)]
            mc, g = _slide_row_left(col)
            mc = mc[::-1]
            total_gain += g
            for r in range(4):
                nb[r][c] = mc[r]
    else:
        return False, 0, b
    return (nb != b), total_gain, nb

def _has_2048_moves(board: list) -> bool:
    for r in range(4):
        for c in range(4):
            if board[r][c] == 0:
                return True
            if c + 1 < 4 and board[r][c] == board[r][c + 1]:
                return True
            if r + 1 < 4 and board[r][c] == board[r + 1][c]:
                return True
    return False

# ---------------------------------------------------------------------------
# Lobbies, Match Polling & Leaderboards
# ---------------------------------------------------------------------------
def get_bet_match_state(match_id: str, caller_id: int = 0) -> Dict[str, Any]:
    conn = get_db_connection()
    try:
        row = conn.execute("SELECT * FROM bet_matches WHERE id = ?", (match_id,)).fetchone()
    finally:
        conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="Match not found.")
    m = dict(row)
    state = json.loads(m.get("state_json") or "{}")
    # Hide mines or secret choice while match is still waiting/active
    if m["status"] == "waiting":
        safe_state = {"waiting": True}
    elif m["game_type"] == "mines" and m["status"] == "active":
        safe_state = _sanitize_state_for_client("mines", state, False)
    elif m["game_type"] == "ludo":
        lg = state.get("ludo_game")
        if lg:
            safe_state = {
                "ludo_snapshot": {
                    "status": lg["status"],
                    "turn_idx": lg["turn_idx"],
                    "last_roll": lg["last_roll"],
                    "awaiting_pawn_choice": lg["awaiting_pawn_choice"],
                    "movable_pawns": lg["movable_pawns"],
                    "players": lg["players"],
                    "winners": lg.get("winners", []),
                    "logs": lg.get("logs", [])[-6:]
                }
            }
        else:
            safe_state = state
    else:
        safe_state = state

    my_role = "spectator"
    if caller_id == m["p1_id"]:
        my_role = "p1"
    elif caller_id == m["p2_id"]:
        my_role = "p2"

    return {
        "success": True,
        "match_id": m["id"],
        "game_type": m["game_type"],
        "mode": m["mode"],
        "resource_type": m["resource_type"],
        "stake": _fmt_amt(m["stake"]),
        "p1_id": m["p1_id"],
        "p1_name": m["p1_name"],
        "p2_id": m["p2_id"],
        "p2_name": m["p2_name"],
        "winner_id": m["winner_id"],
        "payout_amount": _fmt_amt(m["payout_amount"]),
        "status": m["status"],
        "my_role": my_role,
        "state": safe_state
    }

def get_open_pvp_lobbies() -> Dict[str, Any]:
    conn = get_db_connection()
    try:
        waiting = conn.execute(
            '''SELECT id, game_type, resource_type, stake, p1_id, p1_name, created_at
               FROM bet_matches WHERE mode = 'pvp' AND status = 'waiting'
               ORDER BY created_at DESC LIMIT 20'''
        ).fetchall()
        active = conn.execute(
            '''SELECT id, game_type, resource_type, stake, p1_id, p1_name, p2_id, p2_name, created_at
               FROM bet_matches WHERE mode = 'pvp' AND status = 'active'
               ORDER BY created_at DESC LIMIT 15'''
        ).fetchall()
        recent_wins = conn.execute(
            '''SELECT id, game_type, mode, resource_type, stake, winner_id, p1_id, p1_name, p2_name, payout_amount, finished_at
               FROM bet_matches WHERE status = 'finished' AND payout_amount > stake
               ORDER BY finished_at DESC LIMIT 12'''
        ).fetchall()
    finally:
        conn.close()

    wins_list = []
    for r in recent_wins:
        winner_name = r["p1_name"] if r["winner_id"] == r["p1_id"] else (r["p2_name"] or "Winner")
        wins_list.append({
            "match_id": r["id"],
            "game_type": r["game_type"],
            "game_name": BETTING_GAMES.get(r["game_type"], {}).get("name", r["game_type"]),
            "mode": r["mode"],
            "resource_type": r["resource_type"],
            "winner_name": winner_name,
            "payout": _fmt_amt(r["payout_amount"]),
        })

    return {
        "success": True,
        "open_challenges": [dict(w) for w in waiting],
        "live_duels": [dict(a) for a in active],
        "recent_wins": wins_list
    }

def get_bet_leaderboard() -> Dict[str, Any]:
    conn = get_db_connection()
    try:
        top_pearls = conn.execute(
            '''SELECT w.telegram_id, u.first_name, u.username, w.total_pearls_won as won, w.pearls_balance as bal
               FROM resource_wallets w
               JOIN users u ON u.telegram_id = w.telegram_id
               WHERE w.total_pearls_won > 0
               ORDER BY w.total_pearls_won DESC LIMIT 10'''
        ).fetchall()
        top_tickets = conn.execute(
            '''SELECT w.telegram_id, u.first_name, u.username, w.total_tickets_won as won, w.tickets_balance as bal
               FROM resource_wallets w
               JOIN users u ON u.telegram_id = w.telegram_id
               WHERE w.total_tickets_won > 0
               ORDER BY w.total_tickets_won DESC LIMIT 10'''
        ).fetchall()
    finally:
        conn.close()
    return {
        "success": True,
        "top_pearls": [dict(r) for r in top_pearls],
        "top_tickets": [dict(r) for r in top_tickets]
    }


# ---------------------------------------------------------------------------
# VIP Rank Progression, Shorthand Bet Parser & Player Tipping
# ---------------------------------------------------------------------------
VIP_RANKS = [
    (0, "Rookie"),
    (2500, "Challenger"),
    (10000, "Tactician"),
    (25000, "High Roller"),
    (60000, "Shark"),
    (150000, "Elite"),
    (350000, "Legend"),
    (750000, "Ordinal Emperor"),
]


def parse_bet_amount(raw: str, balance: float = 0.0) -> float:
    """Parses shorthand amounts like 500, 1k, 2.5k, 1m, all, half."""
    s = str(raw or "").strip().lower().replace(",", "")
    if not s:
        raise ValueError("Empty amount")
    if s in ("all", "max", "allin"):
        if balance <= 0:
            raise ValueError("Balance is 0")
        return round(float(balance), 2)
    if s == "half":
        if balance <= 0:
            raise ValueError("Balance is 0")
        return round(float(balance) / 2.0, 2)
    mult = 1.0
    if s.endswith("k"):
        mult = 1000.0
        s = s[:-1]
    elif s.endswith("m"):
        mult = 1000000.0
        s = s[:-1]
    val = float(s) * mult
    if val <= 0 or math.isnan(val) or math.isinf(val):
        raise ValueError("Invalid amount")
    return round(val, 2)


def get_player_profile_stats(telegram_id: int) -> Dict[str, Any]:
    """Computes full betting KPIs, win streak, and 8-tier VIP rank from bet_matches."""
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """SELECT resource_type, stake, payout_amount, winner_id
               FROM bet_matches
               WHERE (p1_id = ? OR p2_id = ?) AND status = 'finished'
               ORDER BY id DESC""",
            (telegram_id, telegram_id),
        ).fetchall()
    finally:
        conn.close()

    played = len(rows)
    won = 0
    total_profit = 0.0
    total_loss = 0.0
    biggest_win = 0.0
    wager_eq = 0.0
    streak = 0
    streak_broken = False

    for r in rows:
        stake = float(r["stake"] or 0.0)
        payout = float(r["payout_amount"] or 0.0)
        res_t = str(r["resource_type"] or "pearls")
        is_win = (int(r["winner_id"] or 0) == int(telegram_id)) and (payout > stake)
        # Weight tickets 2x in Pearl-equivalent wager progression
        wager_eq += stake * (2.0 if res_t == "tickets" else 1.0)
        if is_win:
            won += 1
            profit = payout - stake
            total_profit += profit
            if profit > biggest_win:
                biggest_win = profit
            if not streak_broken:
                streak += 1
        else:
            if payout < stake:
                total_loss += (stake - payout)
            streak_broken = True

    rank_idx = 0
    for i, (req, _) in enumerate(VIP_RANKS):
        if wager_eq >= req:
            rank_idx = i
    prev_req, rank_name = VIP_RANKS[rank_idx]
    if rank_idx < len(VIP_RANKS) - 1:
        next_req, next_name = VIP_RANKS[rank_idx + 1]
    else:
        next_req, next_name = prev_req, rank_name

    return {
        "played": played,
        "won": won,
        "lost": max(0, played - won),
        "total_profit": _fmt_amt(total_profit),
        "total_loss": _fmt_amt(total_loss),
        "net_pnl": _fmt_amt(total_profit - total_loss),
        "biggest_win": _fmt_amt(biggest_win),
        "current_streak": streak,
        "wager_eq": _fmt_amt(wager_eq),
        "rank_idx": rank_idx,
        "rank_name": rank_name,
        "prev_rank_wager": float(prev_req),
        "next_rank_wager": float(next_req),
        "next_rank_name": next_name,
    }


def transfer_player_tip(sender_id: int, recipient_id: int, resource_type: str, amount: float) -> Dict[str, Any]:
    """Safely transfers Pearls or Tickets from one player vault to another."""
    if sender_id == recipient_id:
        raise HTTPException(status_code=400, detail="You cannot tip yourself!")
    if resource_type not in ("pearls", "tickets"):
        raise HTTPException(status_code=400, detail="Resource must be pearls (p) or tickets (t).")
    amt = _fmt_amt(amount)
    if amt < 10:
        raise HTTPException(status_code=400, detail="Minimum tip is 10.")

    col = "pearls_balance" if resource_type == "pearls" else "tickets_balance"
    tip_ref = "TIP-" + str(uuid.uuid4())[:8].upper()
    conn = get_db_connection()
    try:
        with conn:
            ru = conn.execute("SELECT telegram_id FROM users WHERE telegram_id = ?", (recipient_id,)).fetchone()
            if not ru:
                raise HTTPException(status_code=404, detail="Recipient must /start the bot first before receiving tips.")
            from app.watch import is_frozen
            if is_frozen(conn, sender_id) or is_frozen(conn, recipient_id):
                raise HTTPException(status_code=403, detail="Tips are paused for this account (security check).")
            ensure_wallet(conn, sender_id)
            ensure_wallet(conn, recipient_id)
            # Atomic debit: only succeeds if the sender really has the funds right now,
            # so two simultaneous tips can never create free money.
            debit = conn.execute(
                f"UPDATE resource_wallets SET {col} = {col} - ? WHERE telegram_id = ? AND {col} >= ?",
                (amt, sender_id, amt)
            )
            if debit.rowcount != 1:
                raise HTTPException(status_code=400, detail=f"Insufficient {resource_type} balance.")
            conn.execute(f"UPDATE resource_wallets SET {col} = {col} + ? WHERE telegram_id = ?", (amt, recipient_id))
            new_s = _wallet_bal(conn, sender_id, col)
            new_r = _wallet_bal(conn, recipient_id, col)
            conn.execute(
                """INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note)
                   VALUES (?, ?, 'tip_out', ?, ?, ?, ?)""",
                (sender_id, resource_type, -amt, new_s, tip_ref, f"Tip to {recipient_id}"),
            )
            conn.execute(
                """INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note)
                   VALUES (?, ?, 'tip_in', ?, ?, ?, ?)""",
                (recipient_id, resource_type, amt, new_r, tip_ref, f"Tip from {sender_id}"),
            )
    finally:
        conn.close()
    return {
        "tip_id": tip_ref,
        "amount": amt,
        "resource_type": resource_type,
        "sender_balance": new_s,
        "recipient_balance": new_r,
    }


def get_bet_leaderboard_banner_rows(limit: int = 8) -> List[Dict[str, Any]]:
    """Returns top Bet Arena winners sorted by Pearl-equivalent total won."""
    conn = get_db_connection()
    try:
        rows = conn.execute(
            """SELECT rw.telegram_id, u.first_name, u.username,
                      COALESCE(rw.total_pearls_won, 0) + COALESCE(rw.total_tickets_won, 0) * 2.0 AS score,
                      (SELECT COUNT(*) FROM bet_matches bm WHERE bm.winner_id = rw.telegram_id AND bm.status = 'finished') AS wins
               FROM resource_wallets rw
               LEFT JOIN users u ON u.telegram_id = rw.telegram_id
               WHERE COALESCE(rw.total_pearls_won, 0) + COALESCE(rw.total_tickets_won, 0) > 0
               ORDER BY score DESC
               LIMIT ?""",
            (limit,),
        ).fetchall()
    finally:
        conn.close()
    return [
        {
            "telegram_id": r["telegram_id"],
            "name": r["first_name"] or r["username"] or f"Player_{r['telegram_id']}",
            "score": _fmt_amt(r["score"]),
            "wins": int(r["wins"] or 0),
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Rewarded Ads Engine (3-Ad Packs: +100 Pearls / +50 Tickets, 1hr Gap, 10/day + 10% Referral)
# ---------------------------------------------------------------------------
def _parse_ledger_ts(ts_str: str) -> Optional[float]:
    if not ts_str:
        return None
    try:
        clean_ts = str(ts_str).split(".")[0].replace("T", " ")
        dt = datetime.datetime.strptime(clean_ts, "%Y-%m-%d %H:%M:%S")
        return dt.replace(tzinfo=datetime.timezone.utc).timestamp()
    except Exception:
        return None


def get_user_ad_status(telegram_id: int) -> Dict[str, Any]:
    today_prefix = datetime.datetime.utcnow().strftime("%Y-%m-%d")
    conn = get_db_connection()
    try:
        reward_rows = conn.execute(
            """SELECT id, created_at FROM wallet_ledger
               WHERE telegram_id = ? AND tx_type = 'ad_reward'
               ORDER BY id DESC LIMIT 25""",
            (telegram_id,),
        ).fetchall()
        last_reward_id = int(reward_rows[0]["id"]) if reward_rows else 0
        step_rows = conn.execute(
            """SELECT id, created_at FROM wallet_ledger
               WHERE telegram_id = ? AND tx_type = 'ad_step' AND id > ?
               ORDER BY id DESC LIMIT 10""",
            (telegram_id, last_reward_id),
        ).fetchall()
        ref_count_row = conn.execute("SELECT COUNT(*) AS c FROM referrals WHERE referrer_id = ?", (telegram_id,)).fetchone()
        ref_earn_row = conn.execute(
            "SELECT COALESCE(SUM(amount), 0) AS s FROM wallet_ledger WHERE telegram_id = ? AND (tx_type IN ('ref_ad_comm', 'ref_first_earn') OR tx_type LIKE 'invite_milestone_%')",
            (telegram_id,),
        ).fetchone()
    finally:
        conn.close()

    today_count = sum(1 for r in reward_rows if str(r["created_at"] or "").startswith(today_prefix))
    now_ts = time.time()

    cooldown_left = 0
    if reward_rows:
        ts = _parse_ledger_ts(reward_rows[0]["created_at"])
        if ts is not None and (now_ts - ts) < settings.AD_COOLDOWN_SECONDS:
            cooldown_left = max(0, int(settings.AD_COOLDOWN_SECONDS - (now_ts - ts)))

    step_cooldown_left = 0
    if step_rows and cooldown_left == 0:
        ts_s = _parse_ledger_ts(step_rows[0]["created_at"])
        if ts_s is not None and (now_ts - ts_s) < settings.AD_MIN_STEP_SECONDS:
            step_cooldown_left = max(0, int(settings.AD_MIN_STEP_SECONDS - (now_ts - ts_s)))

    ads_required = max(1, int(settings.ADS_REQUIRED_PER_CLAIM))
    current_step = 0 if cooldown_left > 0 else min(ads_required - 1, len(step_rows))
    limit = int(settings.AD_DAILY_LIMIT)

    return {
        "ads_watched_today": today_count,
        "daily_limit": limit,
        "remaining_today": max(0, limit - today_count),
        "cooldown_left": cooldown_left,
        "step_cooldown_left": step_cooldown_left,
        "current_step": current_step,
        "ads_required": ads_required,
        "reward_pearls": settings.AD_REWARD_PEARLS,
        "reward_tickets": settings.AD_REWARD_TICKETS,
        "adsgram_block_id": settings.ADSGRAM_BLOCK_ID,
        "adsgram_task_block_id": settings.ADSGRAM_TASK_BLOCK_ID,
        "adsgram_debug": settings.ADSGRAM_DEBUG,
        "monetag_zone_id": settings.MONETAG_ZONE_ID,
        "monetag_sdk_url": settings.MONETAG_SDK_URL,
        "ref_count": int(ref_count_row["c"] or 0) if ref_count_row else 0,
        "ref_earned": _fmt_amt(ref_earn_row["s"] if ref_earn_row else 0.0),
    }


def record_ad_step(telegram_id: int, resource_type: str = "pearls", provider: str = "adsgram", bypass_step_timer: bool = False) -> Dict[str, Any]:
    if resource_type not in ("pearls", "tickets"):
        raise HTTPException(status_code=400, detail="Resource must be pearls or tickets.")
    status = get_user_ad_status(telegram_id)
    if status["remaining_today"] <= 0:
        raise HTTPException(status_code=429, detail=f"Daily limit reached ({status['daily_limit']}/{status['daily_limit']} packs). Come back tomorrow!")
    if status["cooldown_left"] > 0:
        mins = max(1, (status["cooldown_left"] + 59) // 60)
        raise HTTPException(status_code=429, detail=f"Next free pack unlocks in {mins}m (1-hour cooldown).")
    if not bypass_step_timer and status["step_cooldown_left"] > 0:
        raise HTTPException(status_code=429, detail=f"Watch the full 30s ad ({status['step_cooldown_left']}s remaining).")

    ads_required = status["ads_required"]
    referrer_id = None
    next_step = status["current_step"] + 1
    ref_id = "AD-" + str(uuid.uuid4())[:8].upper()

    conn = get_db_connection()
    try:
        with conn:
            u = conn.execute("SELECT telegram_id FROM users WHERE telegram_id = ?", (telegram_id,)).fetchone()
            if not u:
                raise HTTPException(status_code=404, detail="Please /start @OrdinalLegacyEventBot in Telegram first.")
            w = ensure_wallet(conn, telegram_id)
            col = "pearls_balance" if resource_type == "pearls" else "tickets_balance"
            cur_bal = float(w.get(col, 0.0) or 0.0)

            if next_step < ads_required:
                conn.execute(
                    """INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note)
                       VALUES (?, ?, 'ad_step', 0, ?, ?, ?)""",
                    (telegram_id, resource_type, cur_bal, ref_id, f"Ad {next_step}/{ads_required} ({provider})"),
                )
                completed = False
                reward_amt = 0.0
                new_bal = cur_bal
            else:
                reward_amt = settings.AD_REWARD_PEARLS if resource_type == "pearls" else settings.AD_REWARD_TICKETS
                # Row lock first, then re-check limits INSIDE the transaction so parallel claims cannot beat them.
                conn.execute("UPDATE resource_wallets SET updated_at = CURRENT_TIMESTAMP WHERE telegram_id = ?", (telegram_id,))
                last = conn.execute("SELECT created_at FROM wallet_ledger WHERE telegram_id = ? AND tx_type = 'ad_reward' ORDER BY id DESC LIMIT 1", (telegram_id,)).fetchone()
                last_ts = _parse_ledger_ts(last["created_at"]) if last else None
                if last_ts is not None and (time.time() - last_ts) < settings.AD_COOLDOWN_SECONDS:
                    raise HTTPException(status_code=429, detail="Next free pack is still on cooldown.")
                day_start = "CURRENT_DATE" if is_postgres() else "date('now')"
                done_today = conn.execute(f"SELECT COUNT(*) AS c FROM wallet_ledger WHERE telegram_id = ? AND tx_type = 'ad_reward' AND created_at >= {day_start}", (telegram_id,)).fetchone()["c"]
                if int(done_today) >= int(settings.AD_DAILY_LIMIT):
                    raise HTTPException(status_code=429, detail="Daily limit reached. Come back tomorrow!")
                from app.risk import check_ad_budget
                check_ad_budget(conn, resource_type, reward_amt)
                conn.execute(f"UPDATE resource_wallets SET {col} = {col} + ? WHERE telegram_id = ?", (reward_amt, telegram_id))
                new_bal = _wallet_bal(conn, telegram_id, col)
                conn.execute(
                    """INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note)
                       VALUES (?, ?, 'ad_reward', ?, ?, ?, ?)""",
                    (telegram_id, resource_type, reward_amt, new_bal, ref_id, f"3-Ad Free Pack ({provider})"),
                )
                completed = True

                # Passive 10% Referral Commission + First-Earn +50 Pearl Activation Bonus
                ref_row = conn.execute("SELECT referrer_id FROM referrals WHERE referred_id = ?", (telegram_id,)).fetchone()
                referrer_id = ref_row["referrer_id"] if ref_row else None
                if referrer_id and int(referrer_id) != int(telegram_id):
                    ref_u = conn.execute("SELECT telegram_id FROM users WHERE telegram_id = ?", (referrer_id,)).fetchone()
                    if ref_u:
                        rw = ensure_wallet(conn, referrer_id)
                        comm = _fmt_amt(reward_amt * settings.AD_REFERRAL_COMMISSION_RATE)
                        if comm > 0:
                            r_new_bal = _fmt_amt(float(rw.get(col, 0.0) or 0.0) + comm)
                            conn.execute(f"UPDATE resource_wallets SET {col} = ? WHERE telegram_id = ?", (r_new_bal, referrer_id))
                            conn.execute(
                                """INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note)
                                   VALUES (?, ?, 'ref_ad_comm', ?, ?, ?, ?)""",
                                (referrer_id, resource_type, comm, r_new_bal, ref_id, f"10% Ad Referral from {telegram_id}"),
                            )
                        # First-ever /earn pack completion bonus (+50 Pearls)
                        prev_claims = conn.execute(
                            "SELECT COUNT(*) AS c FROM wallet_ledger WHERE telegram_id = ? AND tx_type = 'ad_reward'",
                            (telegram_id,),
                        ).fetchone()["c"]
                        if int(prev_claims or 0) == 1 and settings.AD_REFERRAL_FIRST_BONUS > 0:
                            rw2 = ensure_wallet(conn, referrer_id)
                            fb = _fmt_amt(settings.AD_REFERRAL_FIRST_BONUS)
                            p_new = _fmt_amt(float(rw2.get("pearls_balance", 0.0) or 0.0) + fb)
                            conn.execute("UPDATE resource_wallets SET pearls_balance = ? WHERE telegram_id = ?", (p_new, referrer_id))
                            conn.execute(
                                """INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note)
                                   VALUES (?, 'pearls', 'ref_first_earn', ?, ?, ?, ?)""",
                                (referrer_id, fb, p_new, ref_id, f"First-Earn Referral Bonus ({telegram_id})"),
                            )
    finally:
        conn.close()

    if completed and referrer_id and int(referrer_id) != int(telegram_id):
        try:
            check_and_award_invite_milestones(int(referrer_id))
        except Exception:
            pass

    updated = get_user_ad_status(telegram_id)
    return {
        "success": True,
        "completed": completed,
        "step": next_step,
        "required": ads_required,
        "ref_id": ref_id,
        "resource_type": resource_type,
        "reward": reward_amt,
        "new_balance": new_bal,
        "ad_status": updated,
    }


def claim_ad_reward(telegram_id: int, resource_type: str = "pearls", provider: str = "adsgram") -> Dict[str, Any]:
    return record_ad_step(telegram_id, resource_type, provider)


# ---------------------------------------------------------------------------
# Ordinal Grand Showdown: Verified Votes & Invitation Milestone Rewards
# ---------------------------------------------------------------------------
INVITE_MILESTONES = []  # Pure Rank 1 / Rank 2 / Rank 3 competition
VOTE_MIN_QUALIFY = 25


def cast_event_vote(voter_id: int, candidate_id: int) -> Dict[str, Any]:
    """Casts a single verified vote for a candidate. Blocks self-votes and duplicate votes."""
    if int(voter_id) == int(candidate_id):
        raise HTTPException(status_code=400, detail="You cannot vote for yourself! Share your vote link with friends.")
    conn = get_db_connection()
    try:
        with conn:
            cand = conn.execute("SELECT telegram_id, first_name, username FROM users WHERE telegram_id = ?", (candidate_id,)).fetchone()
            if not cand:
                raise HTTPException(status_code=404, detail="Candidate not found. They must /start the bot first.")
            existing = conn.execute("SELECT candidate_id FROM event_votes WHERE voter_id = ?", (voter_id,)).fetchone()
            if existing:
                raise HTTPException(status_code=409, detail="You have already used your 1 verified vote in this Showdown!")
            conn.execute("INSERT INTO event_votes (voter_id, candidate_id) VALUES (?, ?)", (voter_id, candidate_id))
            total_votes = conn.execute("SELECT COUNT(*) AS c FROM event_votes WHERE candidate_id = ?", (candidate_id,)).fetchone()["c"]
    finally:
        conn.close()
    cand_name = cand["first_name"] or cand["username"] or f"Player_{candidate_id}"
    return {
        "success": True,
        "candidate_id": int(candidate_id),
        "candidate_name": cand_name,
        "total_votes": int(total_votes),
    }


def check_and_award_invite_milestones(referrer_id: int) -> List[Dict[str, Any]]:
    """Checks verified invites (friends who completed 1+ /earn pack) and awards milestone bonuses once."""
    awarded = []
    conn = get_db_connection()
    try:
        with conn:
            v_row = conn.execute(
                """SELECT COUNT(DISTINCT r.referred_id) AS c
                   FROM referrals r
                   INNER JOIN wallet_ledger wl ON wl.telegram_id = r.referred_id AND wl.tx_type = 'ad_reward'
                   WHERE r.referrer_id = ?""",
                (referrer_id,),
            ).fetchone()
            verified_invites = int(v_row["c"] or 0) if v_row else 0
            for req_cnt, p_bonus, t_bonus, tier_name in INVITE_MILESTONES:
                if verified_invites >= req_cnt:
                    tx_key = f"invite_milestone_{req_cnt}"
                    already = conn.execute(
                        "SELECT id FROM wallet_ledger WHERE telegram_id = ? AND tx_type = ? LIMIT 1",
                        (referrer_id, tx_key),
                    ).fetchone()
                    if not already:
                        w = ensure_wallet(conn, referrer_id)
                        new_p = _fmt_amt(float(w.get("pearls_balance", 0.0) or 0.0) + p_bonus)
                        new_t = _fmt_amt(float(w.get("tickets_balance", 0.0) or 0.0) + t_bonus)
                        conn.execute(
                            "UPDATE resource_wallets SET pearls_balance = ?, tickets_balance = ? WHERE telegram_id = ?",
                            (new_p, new_t, referrer_id),
                        )
                        ref_id = f"INV-M{req_cnt}-{str(uuid.uuid4())[:6].upper()}"
                        conn.execute(
                            """INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note)
                               VALUES (?, 'pearls', ?, ?, ?, ?, ?)""",
                            (referrer_id, tx_key, p_bonus, new_p, ref_id, f"Invite Milestone ({req_cnt} Verified)"),
                        )
                        conn.execute(
                            """INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note)
                               VALUES (?, 'tickets', ?, ?, ?, ?, ?)""",
                            (referrer_id, tx_key, t_bonus, new_t, ref_id, f"Invite Milestone ({req_cnt} Verified)"),
                        )
                        awarded.append({"milestone": req_cnt, "pearls": p_bonus, "tickets": t_bonus, "tier": tier_name})
    finally:
        conn.close()
    return awarded


def get_showdown_user_summary(telegram_id: int) -> Dict[str, Any]:
    conn = get_db_connection()
    try:
        v_cnt = conn.execute("SELECT COUNT(*) AS c FROM event_votes WHERE candidate_id = ?", (telegram_id,)).fetchone()["c"]
        voted_row = conn.execute("SELECT candidate_id FROM event_votes WHERE voter_id = ?", (telegram_id,)).fetchone()
        tot_inv = conn.execute("SELECT COUNT(*) AS c FROM referrals WHERE referrer_id = ?", (telegram_id,)).fetchone()["c"]
        ver_inv = conn.execute(
            """SELECT COUNT(DISTINCT r.referred_id) AS c
               FROM referrals r
               INNER JOIN wallet_ledger wl ON wl.telegram_id = r.referred_id AND wl.tx_type = 'ad_reward'
               WHERE r.referrer_id = ?""",
            (telegram_id,),
        ).fetchone()["c"]
    finally:
        conn.close()
    ver_n = int(ver_inv or 0)
    next_m = next((m for m in INVITE_MILESTONES if ver_n < m[0]), None)
    return {
        "votes": int(v_cnt or 0),
        "vote_qualify_min": VOTE_MIN_QUALIFY,
        "qualified": int(v_cnt or 0) >= VOTE_MIN_QUALIFY,
        "has_voted": bool(voted_row),
        "total_invites": int(tot_inv or 0),
        "verified_invites": ver_n,
        "next_milestone": {"target": next_m[0], "pearls": next_m[1], "tickets": next_m[2], "tier": next_m[3]} if next_m else None,
    }


def get_showdown_leaderboards(limit: int = 10) -> Dict[str, Any]:
    conn = get_db_connection()
    try:
        top_votes = conn.execute(
            """SELECT ev.candidate_id AS telegram_id, u.first_name, u.username, COUNT(*) AS votes
               FROM event_votes ev
               LEFT JOIN users u ON u.telegram_id = ev.candidate_id
               GROUP BY ev.candidate_id, u.first_name, u.username
               ORDER BY votes DESC
               LIMIT ?""",
            (limit,),
        ).fetchall()
        top_invites = conn.execute(
            """SELECT r.referrer_id AS telegram_id, u.first_name, u.username, COUNT(DISTINCT r.referred_id) AS verified_invites
               FROM referrals r
               INNER JOIN wallet_ledger wl ON wl.telegram_id = r.referred_id AND wl.tx_type = 'ad_reward'
               LEFT JOIN users u ON u.telegram_id = r.referrer_id
               GROUP BY r.referrer_id, u.first_name, u.username
               ORDER BY verified_invites DESC
               LIMIT ?""",
            (limit,),
        ).fetchall()
    finally:
        conn.close()
    return {
        "top_votes": [dict(r) for r in top_votes],
        "top_invites": [dict(r) for r in top_invites],
    }


def remove_voter_vote(voter_id: int) -> bool:
    """Deletes a voter's vote (called if they leave @Ordinal_Legacy or block the bot)."""
    conn = get_db_connection()
    try:
        with conn:
            cur = conn.execute("DELETE FROM event_votes WHERE voter_id = ?", (int(voter_id),))
            return (cur.rowcount or 0) > 0
    finally:
        conn.close()


def get_all_event_votes() -> List[Dict[str, Any]]:
    conn = get_db_connection()
    try:
        rows = conn.execute("SELECT voter_id, candidate_id FROM event_votes").fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]
