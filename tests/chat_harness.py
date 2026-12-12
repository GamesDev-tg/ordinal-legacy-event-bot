"""Runs the REAL Telegram handlers (handle_bot_message / handle_bot_callback_query) against a throw-away SQLite DB with a
fake Telegram, and records every message, keyboard and photo the bot would send. Needs no network.
Usage in tests:  from chat_harness import Chat;  c = Chat(); out = c.say(user_id, "/help");  out = c.press(user_id, "bet_menu:all")"""
import os, sys, types, asyncio, tempfile, json
ROOT = os.environ.get("HARNESS_ROOT") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("ADMIN_TELEGRAM_IDS", "111,222"); os.environ.setdefault("SUDO_TELEGRAM_IDS", "111")
os.environ.update({"BOT_TOKEN": "mock_token_for_tests", "DATABASE_PATH": os.path.join(tempfile.mkdtemp(), "chat.db"), 
                   "MINI_APP_URL": "https://example.test", "BET_MIN_GAP_SECONDS": "0", "BET_MAX_PER_MINUTE": "0", "BET_STAKE_RAMP": "0"})
def _stub(name, **attrs):
    m = types.ModuleType(name); m.__dict__.update(attrs); sys.modules[name] = m; return m
try:
    import fastapi  # noqa
except Exception:
    class HTTPException(Exception):
        def __init__(s, status_code=400, detail=""): s.status_code = status_code; s.detail = detail
    class _Any:
        def __init__(s, *a, **k): pass
        def __call__(s, *a, **k): return (lambda f: f) if not a or not callable(a[0]) else a[0]
        def __getattr__(s, n): return _Any()
    _stub("fastapi", HTTPException=HTTPException, Request=_Any, APIRouter=_Any, Header=lambda *a, **k: None, Response=_Any, Depends=_Any, FastAPI=_Any, Query=lambda *a, **k: None, BackgroundTasks=_Any)
    _stub("fastapi.responses", FileResponse=_Any, JSONResponse=_Any, HTMLResponse=_Any, Response=_Any); _stub("fastapi.staticfiles", StaticFiles=_Any); _stub("fastapi.middleware.cors", CORSMiddleware=_Any); _stub("fastapi.middleware")
try:
    import pydantic  # noqa
except Exception:
    class BaseModel:
        def __init__(s, **k): s.__dict__.update(k)
    _stub("pydantic", BaseModel=BaseModel, Field=lambda *a, **k: None)
try:
    import httpx  # noqa
except Exception:
    class _Resp:
        status_code = 200
        def json(s): return {"ok": True, "result": {"message_id": 1}}
        text = ""
    class AsyncClient:
        def __init__(s, *a, **k): pass
        async def post(s, *a, **k): return _Resp()
        async def get(s, *a, **k): return _Resp()
        async def aclose(s): pass
    _stub("httpx", AsyncClient=AsyncClient, Client=AsyncClient, Timeout=lambda *a, **k: None, Limits=lambda *a, **k: None, HTTPError=Exception, TimeoutException=Exception)
try:
    import psycopg2  # noqa
except Exception:
    _stub("psycopg2", extras=_stub("psycopg2.extras"), pool=_stub("psycopg2.pool"))

from app.database import init_db, get_db_connection
import app.bot as bot
init_db()
from app.database import set_system_setting
for _r in ('pearls','tickets'):
    set_system_setting(f'holdings_{_r}', '1000000000'); set_system_setting(f'holdings_{_r}_lid', '0')

class Chat:
    def __init__(self):
        self.out = []; self.mid = 100
        async def send(chat_id, text, reply_markup=None, *a, **k): self.out.append({"kind": "message", "chat": chat_id, "text": text, "kb": reply_markup}); return True
        async def edit(chat_id, message_id, text, reply_markup=None, *a, **k): self.out.append({"kind": "edit", "chat": chat_id, "text": text, "kb": reply_markup}); return True
        async def photo(chat_id, photo_bytes=b"", caption="", reply_markup=None, *a, **k): self.out.append({"kind": "photo", "chat": chat_id, "text": caption, "kb": reply_markup, "bytes": photo_bytes}); return True
        async def anim(chat_id, gif_bytes=b"", caption="", reply_markup=None, *a, **k): self.out.append({"kind": "banner", "chat": chat_id, "text": caption, "kb": reply_markup, "bytes": gif_bytes}); return True
        async def doc(chat_id, file_bytes=b"", filename="", caption="", *a, **k): self.out.append({"kind": "document", "chat": chat_id, "text": f"{filename}: {caption}", "kb": None}); return True
        async def msgid(chat_id, text, reply_markup=None, *a, **k): self.out.append({"kind": "message", "chat": chat_id, "text": text, "kb": reply_markup}); return 1
        async def answer(*a, **k): return True
        async def dice(chat_id, emoji="🎲", *a, **k): return 4
        for name, fn in (("send_telegram_message", send), ("edit_telegram_message", edit), ("send_telegram_photo", photo), ("send_telegram_animation", anim), ("send_telegram_document", doc), ("send_telegram_message_with_id", msgid),
                         ("answer_telegram_callback_query", answer), ("send_telegram_dice", dice)):
            if hasattr(bot, name): setattr(bot, name, fn)
        try: bot.send_bot_log_sync = lambda *a, **k: None
        except Exception: pass
    def user(self, uid, name="Player", username=None):
        u = bot.register_user_if_new(uid, username or f"user{uid}", name)
        conn = get_db_connection()
        try:
            with conn:
                conn.execute("UPDATE users SET joined_groups = 1 WHERE telegram_id = ?", (uid,))   # already verified
        finally: conn.close()
        from app.cache import delete_cache
        delete_cache(f"reg_user_{uid}")
        return bot.register_user_if_new(uid, username or f"user{uid}", name)
    def fund(self, uid, pearls=0, tickets=0):
        from app.betting_engine import ensure_wallet
        conn = get_db_connection()
        try:
            with conn:
                ensure_wallet(conn, uid)
                conn.execute("UPDATE resource_wallets SET pearls_balance = ?, tickets_balance = ? WHERE telegram_id = ?", (pearls, tickets, uid))
        finally: conn.close()
    def _run(self, coro):
        self.out = []
        try: asyncio.get_event_loop().run_until_complete(coro)
        except RuntimeError: asyncio.new_event_loop().run_until_complete(coro)
        return list(self.out)
    def say(self, uid, text, private=True, name="Player"):
        self.user(uid, name)
        msg = {"message_id": self.mid, "from": {"id": uid, "first_name": name, "username": f"user{uid}"}, "chat": {"id": uid if private else -1001, "type": "private" if private else "supergroup"}, "text": text, "date": 1}
        self.mid += 1
        return self._run(bot.handle_bot_message(msg))
    def press(self, uid, data, private=True):
        self.user(uid); bot._BUTTON_CLICK_COOLDOWN.clear()   # skip the 200ms anti-spam debounce between scripted taps
        cb = {"id": "cb1", "from": {"id": uid, "first_name": "Player", "username": f"user{uid}"}, "message": {"message_id": 5, "chat": {"id": uid if private else -1001, "type": "private" if private else "supergroup"}}, "data": data}
        return self._run(bot.handle_bot_callback_query(cb))

def show(outs, width=110):
    for o in outs:
        print(f"  [{o['kind']}] " + o["text"].replace("\n", " ⏎ ")[:width])
        if o["kb"]:
            for row in o["kb"].get("inline_keyboard", []): print("      " + "  |  ".join(b["text"] for b in row))
