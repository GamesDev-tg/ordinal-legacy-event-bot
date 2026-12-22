"""Admin vault: every deposit in one place, with solvency and reconciliation checks.

Real inflow  = ledger rows 'deposit' (auto-credit from the finance userbot, or admin-approved request).
Not inflow   = 'admin_credit' (free balance given by an admin). Shown separately so it never hides a gap.
"""
import csv
import io
from typing import Any, Dict, List
from app.database import get_db_connection, is_postgres

RES = ("pearls", "tickets")
ICON = {"pearls": "🔮", "tickets": "🎟"}


def _since(kind: str) -> str:
    if is_postgres():
        return {"today": "CURRENT_DATE", "week": "NOW() - INTERVAL '7 day'", "month": "NOW() - INTERVAL '30 day'"}[kind]
    return {"today": "date('now')", "week": "datetime('now','-7 day')", "month": "datetime('now','-30 day')"}[kind]


_SRC = "CASE WHEN SUBSTR(ref_id, 1, 4) = 'DEP-' THEN 'manual' WHEN SUBSTR(ref_id, 1, 4) = 'ADM-' THEN 'admin' ELSE 'auto' END"
_NAME = "COALESCE(NULLIF(u.username,''), NULLIF(u.first_name,''), CAST(l.telegram_id AS TEXT))"


def _f(x) -> float:
    return round(float(x or 0.0), 2)


def get_vault_report() -> Dict[str, Any]:
    conn = get_db_connection()
    try:
        out: Dict[str, Any] = {"resources": {}}
        for r in RES:
            real = conn.execute(
                "SELECT COALESCE(SUM(amount),0) s, COUNT(*) c, COUNT(DISTINCT telegram_id) u, COALESCE(MAX(amount),0) m "
                "FROM wallet_ledger WHERE tx_type = 'deposit' AND amount > 0 AND resource_type = ?", (r,)).fetchone()
            win = {}
            for k in ("today", "week", "month"):
                w = conn.execute(
                    "SELECT COALESCE(SUM(amount),0) s, COUNT(*) c FROM wallet_ledger WHERE tx_type = 'deposit' AND amount > 0 "
                    f"AND resource_type = ? AND created_at >= {_since(k)}", (r,)).fetchone()
                win[k] = {"amount": _f(w["s"]), "count": w["c"]}
            src = {row["src"]: {"amount": _f(row["s"]), "count": row["c"]} for row in conn.execute(
                f"SELECT {_SRC} AS src, SUM(amount) s, COUNT(*) c FROM wallet_ledger "
                "WHERE tx_type = 'deposit' AND amount > 0 AND resource_type = ? GROUP BY 1", (r,)).fetchall()}
            promo = conn.execute(
                "SELECT COALESCE(SUM(amount),0) s FROM wallet_ledger WHERE tx_type = 'admin_credit' AND amount > 0 AND resource_type = ?", (r,)).fetchone()
            wd = conn.execute(
                "SELECT COALESCE(SUM(-amount),0) s, COUNT(*) c FROM wallet_ledger WHERE (tx_type = 'withdraw' OR (tx_type = 'admin_credit' AND amount < 0)) AND resource_type = ?", (r,)).fetchone()
            pend = conn.execute(
                "SELECT COALESCE(SUM(amount),0) s, COUNT(*) c FROM deposit_requests WHERE status = 'pending' AND resource_type = ?", (r,)).fetchone()
            liab = conn.execute(
                f"SELECT COALESCE(SUM({r}_balance),0) b, COALESCE(SUM({r}_locked),0) l, COALESCE(SUM(total_{r}_deposited),0) t "
                "FROM resource_wallets").fetchone()
            tr = conn.execute(f"SELECT {r}_reserve rs, {r}_bot_net bn, {r}_rake_earned rk FROM house_treasury WHERE id = 1").fetchone()
            top = [dict(x) for x in conn.execute(
                f"SELECT w.telegram_id, {_NAME.replace('l.telegram_id','w.telegram_id')} AS name, w.{r}_balance + w.{r}_locked AS held FROM resource_wallets w "
                "LEFT JOIN users u ON u.telegram_id = w.telegram_id ORDER BY held DESC LIMIT 3").fetchall()]
            deposited, withdrawn = _f(real["s"]), _f(wd["s"])
            liabilities = _f(liab["b"]) + _f(liab["l"])
            holdings = deposited - withdrawn
            out["resources"][r] = {
                "deposited_total": deposited, "deposit_count": real["c"], "unique_depositors": real["u"], "largest": _f(real["m"]),
                "windows": win, "by_source": src, "admin_credits": _f(promo["s"]),
                "withdrawn": withdrawn, "withdraw_count": wd["c"],
                "pending_amount": _f(pend["s"]), "pending_count": pend["c"],
                "player_balances": _f(liab["b"]), "player_locked": _f(liab["l"]), "liabilities": round(liabilities, 2),
                "expected_holdings": round(holdings, 2),
                "house_position": round(holdings - liabilities, 2),
                "coverage_pct": round(holdings / liabilities * 100, 1) if liabilities > 0 else None,
                "reserve": _f(tr["rs"]) if tr else 0.0, "bot_net": _f(tr["bn"]) if tr else 0.0, "rake": _f(tr["rk"]) if tr else 0.0,
                "top_holders": top,
                "wallet_total_deposited_counter": _f(liab["t"]),
                "reconcile_gap": round(_f(liab["t"]) - deposited - _f(promo["s"]), 2),
            }
        try:
            from app import risk
            lv = {}
            for r in RES:
                pos = risk.house_position(conn, r)
                level, factor, net = risk.risk_level(conn, r, pos["position"])
                lv[r] = {"level": level, "factor": factor, "house_net_24h": round(net, 2), **pos}
            out["risk"] = lv
        except Exception:
            out["risk"] = {}
        return {"success": True, **out}
    finally:
        conn.close()


def get_recent_deposits(limit: int = 15, telegram_id: int = 0) -> List[Dict[str, Any]]:
    limit = max(1, min(200, int(limit)))
    conn = get_db_connection()
    try:
        where, args = "l.tx_type = 'deposit' AND l.amount > 0", []
        if telegram_id:
            where += " AND l.telegram_id = ?"; args.append(int(telegram_id))
        rows = conn.execute(
            f"SELECT l.created_at, l.telegram_id, {_NAME} AS name, l.resource_type, l.amount, l.ref_id, {_SRC} AS src "
            f"FROM wallet_ledger l LEFT JOIN users u ON u.telegram_id = l.telegram_id WHERE {where} ORDER BY l.id DESC LIMIT ?",
            (*args, limit)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_top_depositors(limit: int = 10) -> List[Dict[str, Any]]:
    conn = get_db_connection()
    try:
        rows = conn.execute(
            f"SELECT l.telegram_id, {_NAME} AS name, l.resource_type, SUM(l.amount) AS total, COUNT(*) AS n "
            "FROM wallet_ledger l LEFT JOIN users u ON u.telegram_id = l.telegram_id "
            "WHERE l.tx_type = 'deposit' AND l.amount > 0 GROUP BY l.telegram_id, l.resource_type, name "
            "ORDER BY total DESC LIMIT ?", (int(limit),)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def deposits_csv() -> bytes:
    conn = get_db_connection()
    try:
        rows = conn.execute(
            f"SELECT l.created_at, l.telegram_id, {_NAME} AS name, l.resource_type, l.tx_type, l.amount, l.ref_id, {_SRC} AS source "
            "FROM wallet_ledger l LEFT JOIN users u ON u.telegram_id = l.telegram_id "
            "WHERE l.tx_type IN ('deposit','admin_credit','withdraw') ORDER BY l.id").fetchall()
    finally:
        conn.close()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["time_utc", "telegram_id", "name", "resource", "type", "amount", "reference", "source"])
    for r in rows:
        w.writerow([r["created_at"], r["telegram_id"], r["name"], r["resource_type"], r["tx_type"], r["amount"], r["ref_id"], r["source"]])
    return buf.getvalue().encode("utf-8")


def _fmt(x) -> str:
    return f"{x:,.0f}" if abs(x - round(x)) < 0.005 else f"{x:,.2f}"


def format_vault_text(rep: Dict[str, Any]) -> str:
    lines = ["🏦 <b>VAULT: ALL DEPOSITS</b>", "━━━━━━━━━━━━━━━━━━━━"]
    for r in RES:
        d = rep["resources"][r]
        ic = ICON[r]
        w = d["windows"]
        src = d["by_source"]
        cov = "n/a" if d["coverage_pct"] is None else f"{d['coverage_pct']}%"
        lines += [
            f"\n{ic} <b>{r.upper()}</b>",
            f"📥 Deposited (real): <b>{_fmt(d['deposited_total'])}</b> in {d['deposit_count']} deposits from {d['unique_depositors']} players (largest {_fmt(d['largest'])})",
            f"   Today <b>{_fmt(w['today']['amount'])}</b> ({w['today']['count']}) · 7d <b>{_fmt(w['week']['amount'])}</b> · 30d <b>{_fmt(w['month']['amount'])}</b>",
            f"   Auto <b>{_fmt(src.get('auto', {}).get('amount', 0))}</b> · Approved <b>{_fmt(src.get('manual', {}).get('amount', 0))}</b>",
            f"🎁 Admin credits (free, not inflow): <b>{_fmt(d['admin_credits'])}</b>",
            f"📤 Withdrawn: <b>{_fmt(d['withdrawn'])}</b> ({d['withdraw_count']})",
            f"⏳ Pending requests: <b>{d['pending_count']}</b> = {_fmt(d['pending_amount'])}",
            f"👥 Players hold: <b>{_fmt(d['player_balances'])}</b> + locked {_fmt(d['player_locked'])} = owed <b>{_fmt(d['liabilities'])}</b>",
            f"🧮 Expected in vault: <b>{_fmt(d['expected_holdings'])}</b> · coverage <b>{cov}</b>",
            f"💼 House position (ledger estimate): <b>{_fmt(d['house_position'])}</b> (rake {_fmt(d['rake'])})",
        ]
        rkr = (rep.get("risk") or {}).get(r)
        if rkr:
            tag = "✅ anchored" if rkr["anchored"] else "⚠️ NOT anchored: run <code>/vault set " + r + " REAL_AMOUNT</code>"
            lines.append(f"🧭 <b>Vault position: {_fmt(rkr['position'])}</b> = real holdings {_fmt(rkr['holdings'])} − owed {_fmt(rkr['liabilities'])} ({tag})")
            if rkr["position"] < 0:
                cov = rkr["holdings"] / rkr["liabilities"] * 100 if rkr["liabilities"] > 0 else 0
                lines.append(f"🚨 <b>INSOLVENT</b>: coverage {cov:.0f}%. House games are closed and withdrawals paused automatically. Use <code>/trace</code> on the top holders.")
        tot = d["liabilities"] or 0
        for t_ in d.get("top_holders", [])[:3]:
            if t_["held"] and t_["held"] > 0:
                share = t_["held"] / tot * 100 if tot else 0
                lines.append(f"   🐋 <code>{t_['telegram_id']}</code> {t_['name']}: <b>{_fmt(t_['held'])}</b> ({share:.0f}% of all owed)")
        if abs(d["reconcile_gap"]) > 0.5:
            lines.append(f"⚠️ <b>Reconcile gap {_fmt(d['reconcile_gap'])}</b>: wallet counters differ from the ledger. Check /vault csv.")
    rk = rep.get("risk") or {}
    if rk:
        lines.append("\n🛡 <b>Risk</b>: " + " · ".join(
            f"{ICON[r]} {rk[r]['level'].upper()} (24h house {_fmt(rk[r]['house_net_24h'])})" for r in RES if r in rk))
    lines.append("\n<code>/vault recent</code> · <code>/vault top</code> · <code>/vault user ID</code> · <code>/vault csv</code>")
    return "\n".join(lines)


def format_recent_text(rows: List[Dict[str, Any]], title: str) -> str:
    if not rows:
        return f"{title}\nNo deposits yet."
    out = [title]
    for r in rows:
        ic = ICON.get(r["resource_type"], "")
        out.append(f"• <code>{str(r['created_at'])[:16]}</code> {r['name']} (<code>{r['telegram_id']}</code>) <b>{_fmt(r['amount'])} {ic}</b> [{r['src']}]")
    return "\n".join(out)


def format_top_text(rows: List[Dict[str, Any]]) -> str:
    if not rows:
        return "🏆 No deposits yet."
    out = ["🏆 <b>TOP DEPOSITORS</b>"]
    for i, r in enumerate(rows, 1):
        out.append(f"<b>#{i}</b> {r['name']} (<code>{r['telegram_id']}</code>) <b>{_fmt(r['total'])} {ICON.get(r['resource_type'], '')}</b> in {r['n']}")
    return "\n".join(out)
