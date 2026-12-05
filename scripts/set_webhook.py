"""Register the Telegram webhook WITH a secret token (run once, from your own computer).

    python scripts/set_webhook.py https://34.235.153.21.sslip.io/webhook

Reads BOT_TOKEN (and optional WEBHOOK_SECRET) from .env. After this, Telegram sends the secret
in every update and the server rejects anything that does not carry it.
Run it BEFORE deploying the new code: the old code ignores the extra header, so there is no downtime.
"""
import os
import sys
import hashlib
import json
import urllib.request

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, root)
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(root, ".env"), override=True)
except Exception:
    pass

token = os.getenv("BOT_TOKEN", "").strip("'\" ")
if not token:
    sys.exit("BOT_TOKEN missing in .env")
url = sys.argv[1] if len(sys.argv) > 1 else os.getenv("WEBHOOK_URL", "")
if not url.startswith("https://"):
    sys.exit("Usage: python scripts/set_webhook.py https://your-domain/webhook")
secret = os.getenv("WEBHOOK_SECRET", "").strip() or hashlib.sha256(f"ol-webhook:{token}".encode()).hexdigest()[:48]
body = json.dumps({"url": url, "secret_token": secret, "drop_pending_updates": False,
                   "allowed_updates": ["message", "callback_query", "chat_member", "my_chat_member"]}).encode()
req = urllib.request.Request(f"https://api.telegram.org/bot{token}/setWebhook", data=body, headers={"Content-Type": "application/json"})
print(urllib.request.urlopen(req, timeout=15).read().decode())
print("OPS key for protected admin URLs (?key=...):", hashlib.sha256(f"ol-ops:{token}".encode()).hexdigest()[:48] if not os.getenv("OPS_SECRET") else "(your OPS_SECRET)")
