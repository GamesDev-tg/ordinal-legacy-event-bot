"""One-way converter: Tickets -> Enchants (40 per 1) and Pearls -> Enchants (80 per 1). Never reversible.

Converted pearls/tickets stay reserved in the vault (the enchants are still owed), so converting can never
make the house look richer than it is."""
from typing import Any, Dict
from fastapi import HTTPException

RATES = {"tickets": 40, "pearls": 80}   # resource units needed for 1 enchant
ICON = {"pearls": "🔮", "tickets": "🎟", "enchants": "🧪"}
MAX_PER_CONVERSION = 1000                # enchants per request (sanity limit)


_COL_OK = False


def ensure_column(conn) -> None:
    """Adds resource_wallets.enchants_balance once per process. PostgreSQL-safe (IF NOT EXISTS) and committed."""
    global _COL_OK
    if _COL_OK:
        return
    from app.database import is_postgres
    if is_postgres():
        conn.execute("ALTER TABLE resource_wallets ADD COLUMN IF NOT EXISTS enchants_balance DOUBLE PRECISION DEFAULT 0")
    else:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(resource_wallets)").fetchall()]
        if "enchants_balance" not in cols:
            conn.execute("ALTER TABLE resource_wallets ADD COLUMN enchants_balance REAL DEFAULT 0")
    try:
        conn.commit()
    except Exception:
        pass
    _COL_OK = True


def get_balance(conn, telegram_id: int) -> float:
    ensure_column(conn)
    try:
        r = conn.execute("SELECT enchants_balance FROM resource_wallets WHERE telegram_id = ?", (telegram_id,)).fetchone()
        return float(r["enchants_balance"] or 0.0) if r else 0.0
    except Exception:
        return 0.0


def preview(resource_type: str, amount: float) -> Dict[str, Any]:
    if resource_type not in RATES:
        raise HTTPException(status_code=400, detail="You can convert pearls or tickets.")
    rate = RATES[resource_type]
    n = int(float(amount) // rate)
    return {"rate": rate, "enchants": n, "cost": n * rate, "leftover": round(float(amount) - n * rate, 2)}


def convert(telegram_id: int, resource_type: str, amount: float) -> Dict[str, Any]:
    """Converts as many whole enchants as `amount` buys; only the exact cost is taken (no remainder lost)."""
    from app.database import get_db_connection
    from app.betting_engine import ensure_wallet, _fmt_amt, _wallet_bal
    from app.watch import is_frozen
    p = preview(resource_type, amount)
    if p["enchants"] < 1:
        raise HTTPException(status_code=400, detail=f"You need at least {p['rate']} {resource_type} for 1 enchant.")
    if p["enchants"] > MAX_PER_CONVERSION:
        raise HTTPException(status_code=400, detail=f"Convert at most {MAX_PER_CONVERSION} enchants at a time.")
    cost, n = float(p["cost"]), p["enchants"]
    col = f"{resource_type}_balance"
    conn = get_db_connection()
    try:
        with conn:
            ensure_column(conn)
            if is_frozen(conn, telegram_id):
                raise HTTPException(status_code=403, detail="Your account is paused for a security check. Contact an admin.")
            ensure_wallet(conn, telegram_id)
            cur = conn.execute(f"UPDATE resource_wallets SET {col} = {col} - ?, enchants_balance = COALESCE(enchants_balance, 0) + ?, updated_at = CURRENT_TIMESTAMP "
                               f"WHERE telegram_id = ? AND {col} >= ?", (cost, n, telegram_id, cost))
            if cur.rowcount != 1:
                raise HTTPException(status_code=400, detail=f"Not enough {resource_type}. {n} enchants cost {cost:g}.")
            new_bal = _wallet_bal(conn, telegram_id, col)
            e_bal = get_balance(conn, telegram_id)
            conn.execute("INSERT INTO wallet_ledger (telegram_id, resource_type, tx_type, amount, balance_after, ref_id, note) VALUES (?, ?, 'convert', ?, ?, ?, ?)",
                         (telegram_id, resource_type, -cost, new_bal, f"CNV-{telegram_id}", f"Converted {cost:g} {resource_type} -> {n} enchants (one-way). Enchant balance now {e_bal:g}"))
    finally:
        conn.close()
    return {"success": True, "enchants_added": n, "cost": cost, "resource_type": resource_type, "new_balance": new_bal, "enchants_balance": e_bal,
            "message": f"Converted {cost:g} {ICON[resource_type]} into {n} {ICON['enchants']} enchants. This cannot be reversed."}
