#!/usr/bin/env python3
"""
Read-only Telethon listener for @OrdinaL_Finance (OL Finance).
Passively listens for @OrdinalLegacybot transfer confirmations:
  "<Name> sent <amount> <pearls|tickets> to OL Finance" (or "Hang")
and credits the matching user's Vault in ordinal_event.db without sending any Telegram messages.
"""
import os
import re
import sys
import logging
from pathlib import Path
from telethon import TelegramClient, events

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.database import get_db_connection, is_postgres

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("deposit_userbot")

API_ID = int(os.environ["TG_API_ID"])
API_HASH = os.environ["TG_API_HASH"]
SESSION_PATH = os.environ.get("TG_SESSION_PATH", "ol_finance_readonly")
DB_PATH = os.environ.get("DB_PATH", "ordinal_event.db")

TRANSFER_RE = re.compile(
    r"^(?P<sender>.+?)\s+sent\s+(?P<amount>\d+(?:\.\d+)?)\s+(?P<resource>pearls?|tickets?)\b.*?\bto\s+(?:OL\s*Finance|Hang)\b",
    re.IGNORECASE,
)


def _credit_user(sender_name: str, amount: float, resource: str, tx_id: str, chat_id: int = 0) -> bool:
    res_type = "pearls" if resource.lower().startswith("pearl") else "tickets"
    conn = get_db_connection()
    try:
        # Deduplicate by tx_id in wallet_ledger
        dup = conn.execute("SELECT 1 FROM wallet_ledger WHERE ref_id = ?", (tx_id,)).fetchone()
        if dup:
            log.info("Already credited %s", tx_id)
            return False

        clean_name = sender_name.strip()
        rows = conn.execute(
            "SELECT telegram_id, username, first_name FROM users WHERE LOWER(first_name) = LOWER(?) OR LOWER(username) = LOWER(?) LIMIT 3",
            (clean_name, clean_name.lstrip("@")),
        ).fetchall()
        if len(rows) == 0:
            log.warning("No matching user in DB for sender %r (tx=%s)", clean_name, tx_id)
            return False
        if len(rows) > 1:
            # Display names are not unique. Never guess who to credit: leave it for an admin to approve by hand.
            log.warning("AMBIGUOUS sender %r matches %d users - NOT credited, needs manual review (tx=%s)", clean_name, len(rows), tx_id)
            return False
        row = rows[0]
        uid = row["telegram_id"]
        col = "pearls_balance" if res_type == "pearls" else "tickets_balance"
        tot_col = "total_pearls_deposited" if res_type == "pearls" else "total_tickets_deposited"

        if is_postgres():
            conn.execute(
                "INSERT INTO resource_wallets (telegram_id, pearls_balance, tickets_balance) VALUES (?, 0, 0) ON CONFLICT (telegram_id) DO NOTHING",
                (uid,),
            )
        else:
            conn.execute(
                "INSERT OR IGNORE INTO resource_wallets (telegram_id, pearls_balance, tickets_balance) VALUES (?, 0, 0)",
                (uid,),
            )
        conn.execute(
            f"UPDATE resource_wallets SET {col} = {col} + ?, {tot_col} = {tot_col} + ? WHERE telegram_id = ?",
            (amount, amount, uid),
        )
        new_bal = conn.execute(
            f"SELECT {col} FROM resource_wallets WHERE telegram_id = ?",
            (uid,),
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO wallet_ledger (telegram_id, resource_type, amount, balance_after, tx_type, ref_id, note) VALUES (?, ?, ?, ?, 'deposit', ?, ?)",
            (uid, res_type, amount, new_bal, tx_id, f"Auto-credit from @OrdinalLegacybot ({clean_name})"),
        )
        conn.commit()
        log.info("Credited %s %s to user_id=%s (%s) [tx=%s]", amount, res_type, uid, clean_name, tx_id)
        try:
            import sys
            sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            from dotenv import load_dotenv
            load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"), override=True)
            from app.bot import send_bot_log_sync
            import httpx
            icon = "🔮" if res_type == "pearls" else "🎟"
            send_bot_log_sync(f"🏦 <b>[AUTO DEPOSIT]</b> <b>{amount:g} {icon}</b> credited to <code>{uid}</code> ({clean_name}) | Bal: <b>{new_bal:g} {icon}</b>")
            bot_token = os.environ.get("BOT_TOKEN", "").strip()
            if bot_token:
                msg_text = f"✅ <b>Deposit Credited!</b>\n• Player: <b>{clean_name}</b>\n• Amount: <b>+{amount:g} {icon}</b>\n• 💰 New Vault Balance: <b>{new_bal:g} {icon}</b>"
                for target_chat in ({uid, chat_id} if chat_id else {uid}):
                    httpx.post(
                        f"https://api.telegram.org/bot{bot_token}/sendMessage",
                        json={"chat_id": target_chat, "text": msg_text, "parse_mode": "HTML"},
                        timeout=5.0,
                    )
        except Exception as e:
            log.warning("Log/DM notify failed: %s", e)
        return True
    finally:
        conn.close()


async def main():
    client = TelegramClient(SESSION_PATH, API_ID, API_HASH)
    await client.connect()
    if not await client.is_user_authorized():
        qr = await client.qr_login()
        print("\nScan this QR code in Telegram (Settings -> Devices -> Link Desktop Device):")
        try:
            import qrcode
            q = qrcode.QRCode(border=1)
            q.add_data(qr.url)
            q.make(fit=True)
            q.print_ascii(invert=True)
        except ImportError:
            print(f"Open or encode this URL as QR: {qr.url}")
        await qr.wait()
    log.info("Read-only deposit listener started. Waiting for @OrdinalLegacybot transfers...")

    @client.on(events.NewMessage(incoming=True))
    async def on_message(event):
        text = (event.raw_text or "").strip()
        if not text:
            return
        m = TRANSFER_RE.search(text)
        if not m:
            return
        sender = await event.get_sender()
        uname = (getattr(sender, "username", "") or "").lower()
        if uname != "ordinallegacybot":
            return

        amount = float(m.group("amount"))
        if amount <= 0:
            return
        tx_id = f"ub_{event.chat_id}_{event.id}"
        _credit_user(m.group("sender"), amount, m.group("resource"), tx_id, event.chat_id)

    await client.run_until_disconnected()


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
