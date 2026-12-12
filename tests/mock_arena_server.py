"""Serves the Arena UI with the REAL game engine behind a stub HTTP layer (SQLite). For UI testing only.
Run from project/:  python ../tests/mock_arena_server.py 8765"""
import sys, os, json, re, threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_vault_risk_security.py")).read()
exec(compile(src[:src.index("# ---------------- 1. VAULT")], "harness", "exec"))
import app.enchant as enchant, app.transparency as tr, app.games_v2 as g2
os.environ["BET_MIN_GAP_SECONDS"] = "0"; os.environ["BET_STAKE_RAMP"] = "0"
cfg.settings.SUPPORTED_RESOURCES["pearls"]["min_bet"] = 20.0; cfg.settings.SUPPORTED_RESOURCES["tickets"]["min_bet"] = 10.0
STATIC = os.path.abspath("static")
reset("INSERT INTO users VALUES(1,'Arjun','arjun_ol'); INSERT INTO resource_wallets(telegram_id,pearls_balance,tickets_balance) VALUES(1,5000,800);", position=60000)
set_position(60000, "tickets")
TYPES = {".html": "text/html", ".js": "application/javascript", ".css": "text/css"}
def wallet():
    c = getconn(); w = dict(c.execute("SELECT * FROM resource_wallets WHERE telegram_id=1").fetchone()); c.close()
    w.update(first_name="Arjun", username="arjun_ol"); w["enchants_balance"] = w.get("enchants_balance") or 0
    return {"success": True, "wallet": w}
def table(res):
    c = getconn(); games = {}
    try:
        for gid in ("dice", "coinflip", "rps", "7up", "dart", "slots", "wheel", "crash", "roulette", "towers", "mines", "hilo", "blackjack"):
            pu = {"mines": 4.0, "blackjack": 2.8, "towers": 4.0}.get(gid); st = risk.table_state(c, res, gid, pu); level = st["level"]
            games[gid] = {"max": round(st["limit"], 2), "min": cfg.settings.SUPPORTED_RESOURCES[res]["min_bet"], "open": st["limit"] >= cfg.settings.SUPPORTED_RESOURCES[res]["min_bet"]}
        return {"success": True, "resource": res, "level": level, "games": games}
    finally: c.close()
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def send(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else json.dumps(body).encode(); self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        u = urlparse(self.path); p = u.path; q = parse_qs(u.query)
        if p == "/arena": return self.send(200, open(f"{STATIC}/arena.html", "rb").read(), "text/html")
        if p.startswith("/static/"):
            f = os.path.join(STATIC, p[8:]); 
            if os.path.isfile(f): return self.send(200, open(f, "rb").read(), TYPES.get(os.path.splitext(f)[1], "application/octet-stream"))
            return self.send(404, {"detail": "nf"})
        try:
            if p == "/api/bet/wallet": return self.send(200, wallet())
            if p == "/api/bet/table": return self.send(200, table(q.get("resource", ["pearls"])[0]))
            if p == "/api/bet/odds": return self.send(200, tr.get_odds_table())
            if p == "/api/bet/config": return self.send(200, {"deposit_account_username": "@OrdinaL_Finance", "deposit_account_id": 123456})
            if p == "/api/bet/limits": return self.send(200, {"success": True, "daily_loss_pearls": None, "daily_loss_tickets": None})
            if p == "/api/bet/history": return self.send(200, tr.get_bet_history(1, 15))
        except Exception as e: return self.send(500, {"detail": str(e)})
        self.send(404, {"detail": "not found"})
    def do_POST(self):
        p = urlparse(self.path).path; body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        try:
            if p == "/api/bet/bot/play": return self.send(200, be.play_instant_bot_bet(1, body["game_type"], body["resource_type"], float(body["stake"]), body.get("payload") or {"request_id": body.get("request_id")} | (body.get("payload") or {})))
            if p == "/api/bet/bot/start": return self.send(200, be.start_stateful_bot_game(1, body["game_type"], body["resource_type"], float(body["stake"]), body.get("options")))
            if p == "/api/bet/bot/action": return self.send(200, be.action_stateful_bot_game(1, body["match_id"], body.get("payload") or {}))
            if p == "/api/bet/convert": return self.send(200, enchant.convert(1, body["resource_type"], float(body["amount"])))
            if p == "/api/bet/limits": return self.send(200, {"success": True, "message": "Saved"})
            if p == "/api/bet/deposit": return self.send(200, {"success": True, "message": "ok"})
        except HTTPException as e: return self.send(e.status_code, {"detail": e.detail})
        except Exception as e: return self.send(500, {"detail": f"{type(e).__name__}: {e}"})
        self.send(404, {"detail": "not found"})
if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
