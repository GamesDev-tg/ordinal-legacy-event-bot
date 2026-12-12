"""Money-trail tools for admins: where did a balance come from, freeze, and claw back bad credits."""
import html
import time
from typing import Any, Dict, List
from fastapi import HTTPException

CREDIT_TYPES = ("deposit", "admin_credit", "ad_reward", "tip_in", "referral_reward", "convert_in")
CLAWBACK_TYPES = ("deposit", "admin_credit", "ad_reward", "tip_in", "referral_reward", "bet_win_bot", "bet_partial_bot", "bet_win_pvp")


def _src(ref: str, tx: str) -> str:
    ref = ref or ""
    if tx == "deposit":
        return "deposit-approved-by-admin" if ref.startswith("DEP-") else "deposit-auto-credit"
    return {"admin_credit": "admin-credit (free)", "ad_reward": "ad-reward (free)", "tip_in": "tip-from-player", "referral_reward": "referral (free)"}.get(tx, tx)


def trace_user(conn, uid: int) -> Dict[str, Any]:
    w = conn.execute("SELECT * FROM resource_wallets WHERE telegram_id = ?", (uid,)).fetchone()
    u = conn.execute("SELECT username, first_name FROM users WHERE telegram_id = ?", (uid,)).fetchone()
    _rd = lambda rows, keys: [{**dict(r), **{k: round(float(dict(r)[k] or 0), 2) for k in keys}} for r in rows]
    by_type = _rd(conn.execute(
        "SELECT resource_type r, tx_type t, COUNT(*) n, SUM(amount) s, MIN(created_at) first, MAX(created_at) last FROM wallet_ledger "
        "WHERE telegram_id = ? GROUP BY resource_type, tx_type ORDER BY ABS(SUM(amount)) DESC", (uid,)).fetchall(), ["s"])
    big = [dict(r) for r in conn.execute(
        "SELECT id, created_at, resource_type r, tx_type t, amount, ref_id, note FROM wallet_ledger WHERE telegram_id = ? AND amount > 0 "
        "AND tx_type IN ('deposit','admin_credit','ad_reward','tip_in','referral_reward') ORDER BY amount DESC LIMIT 6", (uid,)).fetchall()]
    tips_from = _rd(conn.execute(
        "SELECT note, SUM(amount) s, COUNT(*) n FROM wallet_ledger WHERE telegram_id = ? AND tx_type = 'tip_in' GROUP BY note ORDER BY s DESC LIMIT 3", (uid,)).fetchall(), ["s"])
    games = _rd(conn.execute(
        "SELECT game_type g, resource_type r, mode, COUNT(*) n, SUM(stake) staked, SUM(COALESCE(payout_amount,0)) back FROM bet_matches "
        "WHERE p1_id = ? AND status = 'finished' GROUP BY game_type, resource_type, mode ORDER BY SUM(COALESCE(payout_amount,0)-stake) DESC LIMIT 8", (uid,)).fetchall(), ["staked", "back"])
    return {"uid": uid, "name": (u["username"] or u["first_name"]) if u else str(uid), "wallet": dict(w) if w else {}, "by_type": by_type,
            "biggest_credits": big, "tips_from": tips_from, "games": games}


def format_trace(t: Dict[str, Any]) -> str:
    w = t["wallet"]
    out = [f"🔎 <b>MONEY TRAIL</b> <code>{t['uid']}</code> {html.escape(str(t['name']))}",
           f"Balance: 🔮 <b>{w.get('pearls_balance', 0):g}</b> (+{w.get('pearls_locked', 0):g} locked) · 🎟 <b>{w.get('tickets_balance', 0):g}</b> · 🧪 {w.get('enchants_balance', 0) or 0:g}", "",
           "<b>Where the money moved</b> (type: count, total):"]
    for r in t["by_type"][:12]:
        out.append(f"• {r['r']} {r['t']}: {r['n']}× = <b>{r['s']:g}</b>")
    out.append("\n<b>Biggest credits</b> (check these against the finance account):")
    for r in t["biggest_credits"]:
        out.append(f"• ledger <code>#{r['id']}</code> {str(r['created_at'])[:16]} {r['r']} <b>+{r['amount']:g}</b> [{_src(r['ref_id'], r['t'])}] <code>{html.escape(str(r['ref_id'] or ''))}</code>")
    if t["tips_from"]:
        out.append("\n<b>Tips received from</b>: " + ", ".join(f"{html.escape(str(x['note']))[:30]} ({x['s']:g})" for x in t["tips_from"]))
    if t["games"]:
        out.append("\n<b>Games</b> (staked → returned):")
        for g in t["games"][:6]:
            out.append(f"• {g['g']} {g['mode']} {g['r']}: {g['n']} bets {g['staked']:g} → {g['back']:g}")
    out.append(f"\nFreeze: <code>/freeze {t['uid']}</code> · Reverse a credit: <code>/clawback LEDGER_ID</code>")
    return "\n".join(out)


def clawback(conn, ledger_id: int, admin_id: int) -> Dict[str, Any]:
    """Reverse one credit. Takes back what the player still holds (never below 0) and records the shortfall."""
    row = conn.execute("SELECT * FROM wallet_ledger WHERE id = ?", (ledger_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Ledger entry not found.")
    if row["tx_type"] not in CLAWBACK_TYPES or float(row["amount"]) <= 0:
        raise HTTPException(status_code=400, detail="Only credits (deposits, admin credits, ad/tip/referral rewards, winnings) can be reversed.")
    rid = f"REV-{ledger_id}"
    if conn.execute("SELECT 1 FROM wallet_ledger WHERE ref_id = ?", (rid,)).fetchone():
        raise HTTPException(status_code=409, detail="This credit was already reversed.")
    res, uid, amt = row["resource_type"], int(row["telegram_id"]), float(row["amount"])
    if res not in ("pearls", "tickets"):
        raise HTTPException(status_code=400, detail="Only pearls/tickets entries can be reversed.")
    col = f"{res}_balance"
    cur_bal = float(conn.execute(f"SELECT {col} FROM resource_wallets WHERE telegram_id = ?", (uid,)).fetchone()[0] or 0.0)
    take = round(min(amt, cur_bal), 2)
    conn.execute(f"UPDATE resource_wallets SET {col} = {col} - ?, updated_at = CURRENT_TIMESTAMP WHERE telegram_id = ? AND {col} >= ?", (take, uid, take))
    new_bal = float(conn.execute(f"SELECT {col} FROM resource_wallets WHERE telegram_id = ?", (uid,)).fetchone()[0] or 0.0)
    short = round(amt - take, 2)
    conn.execute("INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note) VALUES (?, ?, 'reversal', ?, ?, ?, ?)",
                 (uid, res, -take, new_bal, rid, f"Admin {admin_id} reversed ledger #{ledger_id} ({row['tx_type']} {amt:g}); shortfall {short:g}"))
    return {"uid": uid, "resource": res, "credit": amt, "taken_back": take, "shortfall": short, "new_balance": new_bal}
