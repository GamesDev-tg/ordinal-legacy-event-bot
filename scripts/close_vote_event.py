#!/usr/bin/env python3
"""Auto-closes the Vote Event at Sunday 18:29 UTC and DMs final Top 3 to admin."""
import os
import sqlite3
import httpx
from dotenv import load_dotenv

load_dotenv()
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.environ.get("PRIMARY_ADMIN_ID", "1257427765"))
DB_PATH = os.environ.get("DB_PATH", "ordinal_event.db")

def main():
    conn = sqlite3.connect(DB_PATH, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("INSERT OR REPLACE INTO system_settings (key, value) VALUES ('voting_closed', '1')")
    rows = conn.execute(
        "SELECT candidate_id, COUNT(*) as votes FROM event_votes GROUP BY candidate_id ORDER BY votes DESC LIMIT 10"
    ).fetchall()
    conn.commit()
    conn.close()

    lines = ["🏁 <b>VOTE EVENT AUTO-CLOSED (18:29 UTC)</b>\n"]
    if not rows:
        lines.append("No votes recorded.")
    else:
        for i, r in enumerate(rows, 1):
            qual = "✅" if r["votes"] >= 25 else "⚠️ (<25)"
            lines.append(f"{i}. <code>{r['candidate_id']}</code> — <b>{r['votes']}</b> votes {qual}")
    msg = "\n".join(lines)
    if BOT_TOKEN:
        httpx.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            json={"chat_id": ADMIN_ID, "text": msg, "parse_mode": "HTML"},
            timeout=10.0,
        )
    print("Vote event closed & DM sent.")

if __name__ == "__main__":
    main()
