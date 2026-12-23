import os
import random as _random_std
random = _random_std.SystemRandom()
import json
import datetime
import time
import secrets
import re
import html
import httpx
import asyncio
import queue
import threading
from enum import Enum
from typing import Dict, Any, Optional, Tuple, List
from app.enums import ParseMode
from app.config import settings

_IS_BROADCASTING = False

_async_http_client: Optional[httpx.AsyncClient] = None

def get_async_http_client() -> httpx.AsyncClient:
    global _async_http_client
    if _async_http_client is None or getattr(_async_http_client, "is_closed", False):
        limits = httpx.Limits(max_keepalive_connections=50, max_connections=100, keepalive_expiry=60.0)
        _async_http_client = httpx.AsyncClient(timeout=10.0, limits=limits)
    return _async_http_client
from app.database import (
    get_db_connection, calculate_tier, get_tier_name, get_stage_info,
    generate_full_backup, reset_event_data, get_all_admin_ids, add_admin_id,
    remove_admin_id, get_effective_logs_chat_id, get_effective_backup_chat_id,
    set_system_setting, get_system_setting, restore_from_backup_data,
    purge_dummy_data, reset_scores_keep_users, refill_all_users_wicks,
    reset_all_shubh_refills
)
from app.referral_engine import process_referral_claim
from app.game_engine import claim_shubh_refill, update_user_stamina
from app.cache import get_cache, set_cache, delete_cache

ALLOWED_HTML_TAGS = {"b", "strong", "i", "em", "u", "ins", "s", "strike", "del", "a", "code", "pre", "blockquote", "tg-spoiler"}

def remove_html_tags(text: Any) -> str:
    """Removes all HTML tags from the given string, leaving clean plain text."""
    if text is None:
        return ""
    return re.sub(r'<[^>]*>', '', str(text))

def sanitize_telegram_html(text: Any) -> str:
    """
    Sanitizes HTML for Telegram Bot API:
    - Removes any unsupported/disallowed HTML tags (e.g. <br>, <p>, <div>, <user_id>, etc.)
    - Preserves supported Telegram formatting tags (<b>, <i>, <u>, <s>, <code>, <pre>, <a>, <blockquote>)
    """
    if text is None:
        return ""
    
    def replace_tag(match):
        full_tag = match.group(0)
        tag_name = match.group(1).lower()
        if tag_name in ALLOWED_HTML_TAGS:
            return full_tag
        return ""

    return re.sub(r'<\/?([a-zA-Z0-9\-]+)(?:\s+[^>]*?)?\/?>', replace_tag, str(text))

def format_to_telegram_html(text: Any) -> str:
    """
    Converts text formatted with Markdown (*bold*, `code`, [link](url)) into valid Telegram HTML
    while removing any illegal HTML tags.
    Preserves clean underscores in usernames like @Demonlord_X_02.
    """
    if text is None:
        return ""
    
    s = str(text)
    
    # Clean up accidental escaped underscores so usernames stay clean and clickable
    s = s.replace(r"\_", "_")

    # 1. Convert markdown links: [text](http...) -> <a href="http...">text</a>
    s = re.sub(r'\[([^\]]+)\]\((https?:\/\/[^\s\)]+)\)', r'<a href="\2">\1</a>', s)
    
    # 2. Convert inline code: `code` -> <code>code</code>
    s = re.sub(r'`([^`]+)`', r'<code>\1</code>', s)
    
    # 3. Convert bold: *bold* -> <b>bold</b>
    s = re.sub(r'(?<!\w)\*([^\*\n]+)\*(?!\w)', r'<b>\1</b>', s)

    # 4. Convert italics: _italic_ -> <i>italic</i> (when isolated by spaces/boundaries)
    s = re.sub(r'(?<!\w)_([^_ \n]+)_(?!\w)', r'<i>\1</i>', s)
    
    # 5. Sanitize any unsupported HTML tags
    s = sanitize_telegram_html(s)
    
    return s

def is_mock_token() -> bool:
    tok = (settings.BOT_TOKEN or "").lower()
    return "mock" in tok or tok == "test"

def is_admin(user_id: int) -> bool:
    return user_id in get_all_admin_ids()

def is_sudo(user_id: int) -> bool:
    """Sudo = owner. Only sudo may run the high-risk commands in SUDO_ONLY_COMMANDS."""
    return user_id in settings.SUDO_IDS

# Commands with a big blast radius: managing admins, raw SQL, restores/resets, deleting users, treasury and ledger edits.
SUDO_ONLY_COMMANDS = {
    "/addadmin", "/deladmin", "/deleteuser", "/query", "/restore", "/resetevent", "/resetscores", "/resetpoints",
    "/resetreferrals", "/setreserve", "/clawback", "/setpoints", "/cleandummy", "/purgedummy",
}

def is_user_verified_for_games(user_id: int) -> bool:
    """Checks if user has verified official group membership before playing mini-games."""
    if is_admin(user_id):
        return True
    cached_v = get_cache(f"verified_{user_id}")
    if cached_v is not None:
        return bool(cached_v)
    conn = get_db_connection()
    row = conn.execute("SELECT joined_groups FROM users WHERE telegram_id = ?", (user_id,)).fetchone()
    conn.close()
    is_v = bool(row and row["joined_groups"])
    if is_v:
        set_cache(f"verified_{user_id}", True, ttl_seconds=300.0)
    return is_v

def escape_md(text: Any) -> str:
    """Escapes HTML entities safely for Telegram messages while preserving underscores in usernames."""
    if text is None:
        return ""
    s = str(text).replace(r"\_", "_").replace(r"\*", "*")
    return html.escape(s)

_BOT_LOG_QUEUE = queue.Queue(maxsize=3000)
_LOG_WORKER_STARTED = False
_LOG_WORKER_LOCK = threading.Lock()

def _bot_log_worker():
    """
    Dedicated background worker for streaming logs to Telegram Log GC / Store Channel.
    - Non-blocking: API requests and bot commands return in <0.1ms without waiting for Telegram HTTP.
    - Throttling & Batching: batches rapid logs and respects Telegram's 1 msg/sec group limit.
    - Handles HTTP 429 backoff gracefully without failing user operations.
    """
    with httpx.Client(timeout=8.0) as client:
        while True:
            try:
                item = _BOT_LOG_QUEUE.get()
                if item is None:
                    break
                
                logs_chat = get_effective_logs_chat_id() or get_effective_backup_chat_id()
                if logs_chat and not is_mock_token():
                    # Batch up to 3 pending logs if more are waiting in queue
                    batched = [item]
                    while not _BOT_LOG_QUEUE.empty() and len(batched) < 3:
                        try:
                            batched.append(_BOT_LOG_QUEUE.get_nowait())
                        except queue.Empty:
                            break
                    
                    combined_body = "\n\n".join([format_to_telegram_html(b) for b in batched])
                    url = f"https://api.telegram.org/bot{settings.BOT_TOKEN}/sendMessage"
                    payload = {
                        "chat_id": logs_chat, 
                        "text": f"📋 <b>[EVENT BOT LOG]</b>\n{combined_body}", 
                        "parse_mode": ParseMode.HTML.value
                    }
                    try:
                        res = client.post(url, json=payload)
                        if res.status_code == 429:
                            try:
                                retry_after = int(res.json().get("parameters", {}).get("retry_after", 3))
                            except Exception:
                                retry_after = 3
                            time.sleep(retry_after)
                            client.post(url, json=payload)
                        elif res.status_code != 200:
                            plain_body = "\n\n".join([remove_html_tags(b) for b in batched])
                            payload["text"] = f"📋 [EVENT BOT LOG]\n{plain_body}"
                            payload.pop("parse_mode", None)
                            client.post(url, json=payload)
                    except Exception as e:
                        print(f"[BOT LOG WORKER ERROR]: {e}")
                
                _BOT_LOG_QUEUE.task_done()
                time.sleep(0.4)
            except Exception as outer_e:
                print(f"[BOT LOG WORKER LOOP ERROR]: {outer_e}")
                time.sleep(1.0)

def ensure_log_worker_started():
    global _LOG_WORKER_STARTED
    if not _LOG_WORKER_STARTED:
        with _LOG_WORKER_LOCK:
            if not _LOG_WORKER_STARTED:
                t = threading.Thread(target=_bot_log_worker, name="BotLogWorker", daemon=True)
                t.start()
                _LOG_WORKER_STARTED = True

def send_bot_log_sync(text: str):
    try:
        print(f"[BOT LOG]: {text}")
    except Exception:
        try:
            print(f"[BOT LOG]: {text.encode('ascii', 'replace').decode('ascii')}")
        except Exception:
            pass
    logs_chat = get_effective_logs_chat_id() or get_effective_backup_chat_id()
    if logs_chat and not is_mock_token():
        ensure_log_worker_started()
        try:
            _BOT_LOG_QUEUE.put_nowait(text)
        except queue.Full:
            pass

async def send_bot_log(text: str):
    send_bot_log_sync(text)

async def send_telegram_photo(chat_id: int, photo_bytes: bytes, caption: str, reply_markup: dict = None) -> bool:
    if is_mock_token():
        await send_telegram_message(chat_id, caption, reply_markup)
        return True
    try:
        import json as _json
        url = f"https://api.telegram.org/bot{settings.BOT_TOKEN}/sendPhoto"
        data = {
            "chat_id": str(chat_id),
            "caption": format_to_telegram_html(caption)[:1024],
            "parse_mode": ParseMode.HTML.value,
        }
        if reply_markup:
            data["reply_markup"] = _json.dumps(reply_markup)
        files = {"photo": ("arena_card.png", photo_bytes, "image/png")}
        client = get_async_http_client()
        resp = await client.post(url, data=data, files=files)
        if resp.status_code == 200 and resp.json().get("ok"):
            return True
    except Exception as e:
        print(f"[SEND_PHOTO_FALLBACK]: {e}")
    await send_telegram_message(chat_id, caption, reply_markup)
    return True

_CACHED_LIVE_LOGO_GIF: Optional[bytes] = None

def get_live_logo_bytes() -> Optional[bytes]:
    global _CACHED_LIVE_LOGO_GIF
    if _CACHED_LIVE_LOGO_GIF is not None:
        return _CACHED_LIVE_LOGO_GIF
    try:
        logo_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static", "assets", "arena_logo_live.gif")
        if os.path.exists(logo_path):
            with open(logo_path, "rb") as fh:
                _CACHED_LIVE_LOGO_GIF = fh.read()
                return _CACHED_LIVE_LOGO_GIF
        from app.banner_engine import generate_live_logo_gif
        _CACHED_LIVE_LOGO_GIF = generate_live_logo_gif()
        return _CACHED_LIVE_LOGO_GIF
    except Exception as e:
        print(f"[LIVE_LOGO_LOAD_ERROR]: {e}")
        return None

async def send_telegram_animation(chat_id: int, gif_bytes: bytes, caption: str = "", reply_markup: dict = None, filename: str = "arena_live.gif") -> bool:
    if is_mock_token():
        if caption:
            await send_telegram_message(chat_id, caption, reply_markup)
        return True
    try:
        import json as _json
        url = f"https://api.telegram.org/bot{settings.BOT_TOKEN}/sendAnimation"
        data = {"chat_id": str(chat_id)}
        if caption:
            data["caption"] = format_to_telegram_html(caption)[:1024]
            data["parse_mode"] = ParseMode.HTML.value
        if reply_markup:
            data["reply_markup"] = _json.dumps(reply_markup)
        files = {"animation": (filename, gif_bytes, "image/gif")}
        client = get_async_http_client()
        resp = await client.post(url, data=data, files=files)
        if resp.status_code == 200:
            rj = resp.json()
            if rj.get("ok"):
                return rj.get("result", {}).get("message_id") or True
    except Exception as e:
        print(f"[SEND_ANIMATION_FALLBACK]: {e}")
    if caption:
        return await send_telegram_message(chat_id, caption, reply_markup)
    return True




_ACTIVE_GAME_UI_MSG: Dict[Tuple[int, int], int] = {}
_BET_SPAM_COOLDOWN: Dict[int, float] = {}


def _check_bet_rate_limit(user_id: int, min_gap: float = 1.2) -> Optional[str]:
    now = time.time()
    last = _BET_SPAM_COOLDOWN.get(user_id, 0.0)
    if now - last < min_gap:
        return f"⏳ Slow down! Wait {round(min_gap - (now - last), 1)}s before placing your next bet."
    _BET_SPAM_COOLDOWN[user_id] = now
    if len(_BET_SPAM_COOLDOWN) > 5000:
        cutoff = now - 60.0
        for k in [u for u, ts in _BET_SPAM_COOLDOWN.items() if ts < cutoff]:
            _BET_SPAM_COOLDOWN.pop(k, None)
    return None



async def clear_telegram_reply_markup(chat_id: int, message_id: Optional[int]) -> None:
    """Removes inline keyboard buttons from a previous game/menu message."""
    if not message_id or isinstance(message_id, bool) or is_mock_token():
        return
    try:
        url = f"https://api.telegram.org/bot{settings.BOT_TOKEN}/editMessageReplyMarkup"
        client = get_async_http_client()
        await client.post(url, json={"chat_id": chat_id, "message_id": int(message_id), "reply_markup": {"inline_keyboard": []}})
    except Exception:
        pass



VOTE_GROUP_HANDLE = "@Ordinal_Legacy"


async def is_user_in_vote_group(user_id: int) -> bool:
    """Returns True if user is currently a member/admin/creator of @Ordinal_Legacy."""
    if is_mock_token() or is_admin(user_id):
        return True
    try:
        url = f"https://api.telegram.org/bot{settings.BOT_TOKEN}/getChatMember"
        client = get_async_http_client()
        resp = await client.get(url, params={"chat_id": VOTE_GROUP_HANDLE, "user_id": int(user_id)})
        if resp.status_code == 200:
            rj = resp.json()
            if rj.get("ok"):
                st = rj.get("result", {}).get("status", "")
                return st in ("creator", "administrator", "member", "restricted")
        return False
    except Exception:
        return False


async def has_user_blocked_bot(user_id: int) -> bool:
    """Checks via sendChatAction whether a voter has blocked @OrdinalLegacyEventBot."""
    if is_mock_token():
        return False
    try:
        url = f"https://api.telegram.org/bot{settings.BOT_TOKEN}/sendChatAction"
        client = get_async_http_client()
        resp = await client.post(url, json={"chat_id": int(user_id), "action": "typing"})
        if resp.status_code == 403:
            return True
        if resp.status_code == 200 and not resp.json().get("ok"):
            desc = str(resp.json().get("description", "")).lower()
            if "blocked" in desc or "deactivated" in desc or "chat not found" in desc:
                return True
        return False
    except Exception:
        return False


async def _clear_old_game_buttons(chat_id: int, user_id: int, clicked_msg_id: Optional[int] = None) -> None:
    """Clears buttons from both the user's previous tracked game message and any clicked old button message."""
    key = (int(chat_id), int(user_id))
    prev_id = _ACTIVE_GAME_UI_MSG.pop(key, None)
    to_clear = set()
    if prev_id and not isinstance(prev_id, bool):
        to_clear.add(int(prev_id))
    if clicked_msg_id and not isinstance(clicked_msg_id, bool):
        to_clear.add(int(clicked_msg_id))
    for mid in to_clear:
        await clear_telegram_reply_markup(chat_id, mid)


def _register_active_game_msg(chat_id: int, user_id: int, sent_res: Any) -> None:
    """Stores the latest game message_id so its buttons are cleared when the next game starts."""
    mid = None
    if isinstance(sent_res, int) and not isinstance(sent_res, bool):
        mid = sent_res
    elif isinstance(sent_res, dict):
        mid = sent_res.get("message_id") or sent_res.get("result", {}).get("message_id")
    if mid:
        if len(_ACTIVE_GAME_UI_MSG) > 5000:
            _ACTIVE_GAME_UI_MSG.clear()
        _ACTIVE_GAME_UI_MSG[(int(chat_id), int(user_id))] = int(mid)


def _build_bet_games_keyboard(user_id: int, is_private: bool = False) -> Dict[str, Any]:
    webapp_url = settings.MINI_APP_URL.rstrip("/") + "/arena"
    mini_btn = (
        {"text": "🎁 Free Pearls (Watch Ads)", "web_app": {"url": webapp_url}}
        if is_private
        else {"text": "🎁 Free Pearls (Watch Ads)", "url": f"https://t.me/{settings.BOT_USERNAME}?startapp=earn"}
    )
    arena_row = ([[{"text": "🎰 ARENA: Blackjack, Roulette & every game", "web_app": {"url": settings.MINI_APP_URL.rstrip("/") + "/arena"}}]] if is_private else [])
    return {
        "inline_keyboard": arena_row + [
            [{"text": "🪙 Coinflip", "callback_data": "bet_menu:coinflip"}, {"text": "🎲 Dice 1d6", "callback_data": "bet_menu:dice"}],
            [{"text": "7️⃣ 7UP (2d6)", "callback_data": "bet_menu:7up"}, {"text": "🎯 Live Dart", "callback_data": "bet_menu:dart"}],
            [{"text": "🎰 Lucky Slots", "callback_data": "bet_menu:slots"}, {"text": "🚀 Crash", "callback_data": "bet_menu:crash"}],
            [{"text": "💣 Live Mines", "callback_data": "bet_menu:mines"}, {"text": "🃏 Live Hi-Lo", "callback_data": "bet_menu:hilo"}],
            [{"text": "🎡 Risk Wheel", "callback_data": "bet_menu:wheel"}, {"text": "✊ RPS Clash", "callback_data": "bet_menu:rps"}],
            [{"text": "🃏 Blackjack", "callback_data": "bet_menu:blackjack"}, {"text": "🎡 Roulette", "callback_data": "bet_menu:roulette"}],
            [{"text": "🗼 Towers", "callback_data": "bet_menu:towers"}],
            [
                {"text": "👤 Profile", "callback_data": "hub:profile"},
                {"text": "💰 Vault", "callback_data": "hub:wallet"},
                {"text": "🏆 Top", "callback_data": "hub:leaderboard"},
            ],
            [mini_btn],
        ]
    }


def _build_post_bet_keyboard(user_id: int, g_id: str, res_t: str, stake: float, choice_arg: str) -> Dict[str, Any]:
    icon = settings.SUPPORTED_RESOURCES[res_t]["icon"]
    r_short = "p" if res_t == "pearls" else "t"
    min_s = float(settings.SUPPORTED_RESOURCES[res_t]["min_bet"])
    dbl_s = round(stake * 2.0, 2)
    half_s = max(min_s, round(stake / 2.0, 2))
    row1 = [
        {"text": f"🔁 Again ({stake:g} {icon})", "callback_data": f"bet_repeat:{user_id}:{g_id}:{r_short}:{stake:g}:{choice_arg}"},
        {"text": f"⚡ 2× ({dbl_s:g})", "callback_data": f"bet_repeat:{user_id}:{g_id}:{r_short}:{dbl_s:g}:{choice_arg}"},
    ]
    if stake > min_s:
        row1.append({"text": f"½ ({half_s:g})", "callback_data": f"bet_repeat:{user_id}:{g_id}:{r_short}:{half_s:g}:{choice_arg}"})

    switch_map = {
        "coinflip": {"heads": ("tails", "🪙 Tails"), "tails": ("heads", "🪙 Heads")},
        "dice": {"high": ("low", "⬇️ Low"), "low": ("high", "⬆️ High"), "odd": ("even", "2️⃣ Even"), "even": ("odd", "1️⃣ Odd")},
        "7up": {"up": ("down", "⬇️ Down"), "down": ("up", "⬆️ Up"), "7": ("up", "⬆️ Up")},
        "rps": {"rock": ("paper", "✋ Paper"), "paper": ("scissors", "✌️ Scissors"), "scissors": ("rock", "✊ Rock")},
    }
    row2 = []
    if g_id in switch_map and choice_arg in switch_map[g_id]:
        alt_c, alt_lbl = switch_map[g_id][choice_arg]
        row2.append({"text": f"🔄 {alt_lbl}", "callback_data": f"bet_repeat:{user_id}:{g_id}:{r_short}:{stake:g}:{alt_c}"})
    row2.append({"text": "🎮 Games", "callback_data": "bet_menu:all"})
    row2.append({"text": "👤 Profile", "callback_data": "hub:profile"})
    return {"inline_keyboard": [row1, row2]}


def _roulette_bet_label(out) -> str:
    bets = out.get("bets") or []
    if len(bets) == 1 and bets[0].get("type") == "number":
        return f"#{bets[0].get('number')}"
    if len(bets) > 1:
        return f"TABLE ({len(bets)} chips)"
    return str(out.get("bet", "")).upper()


def _format_bet_outcome_lines(g_id: str, out: Dict[str, Any], res: Dict[str, Any], choice_arg: str) -> Tuple[str, str]:
    if g_id == "coinflip":
        return (
            f"Landed: <b>{str(out.get('landed', '')).upper()}</b> (Picked: {str(out.get('choice', '')).upper()})",
            f"Landed: {str(out.get('landed', '')).upper()} | Pick: {str(out.get('choice', '')).upper()}",
        )
    if g_id == "dice":
        return (
            f"Rolled: <b>{out.get('roll')}</b> ({str(out.get('parity', '')).upper()}) | Mode: <b>{str(out.get('choice', '')).upper()}</b>",
            f"Rolled {out.get('roll')} ({str(out.get('choice', '')).upper()})",
        )
    if g_id == "7up":
        return (
            f"Dice: <b>{out.get('die1')} + {out.get('die2')} = {out.get('total')}</b> (Pick: <b>{str(out.get('choice', '')).upper()}</b>)",
            f"Sum {out.get('total')} ({out.get('die1')}+{out.get('die2')}) | Pick {str(out.get('choice', '')).upper()}",
        )
    if g_id == "dart":
        return (
            f"Hit: <b>{out.get('zone', 'HIT')}</b> (Score: {out.get('dart_val', 1)}/6)",
            f"Dart: {out.get('zone', 'HIT')} ({out.get('dart_val', 1)}/6)",
        )
    if g_id == "slots":
        reels_s = " | ".join(out.get("reels", ["?", "?", "?"]))
        return (
            f"Reels: <b>[ {reels_s} ]</b> — <b>{out.get('combo', 'SPIN')}</b>",
            f"{reels_s} ({out.get('combo', 'SPIN')})",
        )
    if g_id == "roulette":
        return (
            f"Ball: <b>{out.get('pocket')} {str(out.get('color', '')).upper()}</b> | Bet: <b>{_roulette_bet_label(out)}</b>",
            f"Pocket {out.get('pocket')} {str(out.get('color', '')).upper()} | Bet {_roulette_bet_label(out)}",
        )
    if g_id == "towers":
        return (
            f"Climbed <b>{out.get('floors_cleared', 0)}/{out.get('floors_target', 1)}</b> floors",
            f"Climbed {out.get('floors_cleared', 0)}/{out.get('floors_target', 1)} floors",
        )
    if g_id == "rps":
        return (
            f"You: <b>{str(out.get('player_move', '')).upper()}</b> vs Bot: <b>{str(out.get('bot_move', '')).upper()}</b>",
            f"You: {str(out.get('player_move', '')).upper()} vs Bot: {str(out.get('bot_move', '')).upper()}",
        )
    if g_id == "crash":
        return (
            f"Crashed @ <b>{out.get('crash_point')}x</b> (Target: <b>{out.get('target')}x</b>)",
            f"Crash: {out.get('crash_point')}x | Target: {out.get('target')}x",
        )
    if g_id == "wheel":
        return (
            f"Wheel Landed: <b>{out.get('multiplier')}x</b>",
            f"Wheel Landed: {out.get('multiplier')}x",
        )
    return (
        f"Result: <b>{res['multiplier']}x</b>",
        f"Multiplier: {res['multiplier']}x | Choice: {choice_arg}",
    )


def _format_profile_caption(first_name: str, user_id: int, w: Dict[str, Any], st: Dict[str, Any]) -> str:
    streak_line = f"🔥 Win Streak: <b>{st['current_streak']}</b>\n" if st.get("current_streak", 0) >= 2 else ""
    next_rem = max(0.0, float(st.get("next_rank_wager", 0)) - float(st.get("wager_eq", 0)))
    rank_prog = (
        f"Next: <b>{st['next_rank_name']}</b> — {next_rem:,.0f} more wagered"
        if st.get("rank_idx", 0) < 7
        else "MAX VIP RANK ACHIEVED!"
    )
    net_v = float(st.get("net_pnl", 0.0))
    net_s = f"+{net_v:,.0f}" if net_v >= 0 else f"{net_v:,.0f}"
    return (
        f"👤 <b>{html.escape(first_name)}</b> · <code>{user_id}</code>\n\n"
        f"🔮 Pearls: <b>{w['pearls_balance']:g}</b>  ·  🎟 Tickets: <b>{w['tickets_balance']:g}</b>\n"
        f"✅ Wins: <b>{st['won']}</b>  ·  ❌ Losses: <b>{st['lost']}</b>\n"
        f"📈 Profit: <b>+{st['total_profit']:g}</b>  ·  📉 Loss: <b>-{st['total_loss']:g}</b>\n"
        f"⚖️ Net: <b>{net_s}</b>  ·  💎 Biggest Win: <b>+{st['biggest_win']:g}</b>\n"
        f"{streak_line}\n"
        f"🏆 Rank: <b>{st['rank_idx']}/7 · {st['rank_name']}</b>\n"
        f"🎯 {rank_prog}"
    )


async def send_telegram_dice(chat_id: int, emoji: str = "🎲") -> Optional[int]:
    if is_mock_token():
        return None
    try:
        url = f"https://api.telegram.org/bot{settings.BOT_TOKEN}/sendDice"
        client = get_async_http_client()
        resp = await client.post(url, json={"chat_id": chat_id, "emoji": emoji})
        if resp.status_code == 200 and resp.json().get("ok"):
            return resp.json().get("result", {}).get("dice", {}).get("value")
    except Exception as e:
        print(f"[SEND_DICE_ERROR]: {e}")
    return None

async def dispatch_backup_snapshot(reason: str = "Manual Admin Snapshot", target_chat_id: Optional[int] = None) -> bool:
    snap = generate_full_backup()
    json_bytes = json.dumps(snap, default=str, indent=2).encode("utf-8")
    now = datetime.datetime.now(datetime.timezone.utc)
    now_str = now.strftime("%Y%m%d_%H%M%S")
    filename = f"ordinal_event_backup_{now_str}.json"
    
    caption = (
        f"🛡️ *MAHA DEEPOTSAV DATA RECOVERY SNAPSHOT*\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n"
        f"📍 *Trigger*: {reason}\n"
        f"👥 *Total Players*: `{snap['total_users']:,}`\n"
        f"🔥 *Community Sparks*: `{snap['community_sparks']:,}`\n"
        f"🎮 *Valid Game Runs*: `{snap['total_games']:,}`\n"
        f"🤝 *Referral Bonds*: `{snap['total_referrals']:,}`\n"
        f"⏰ *Timestamp*: `{now.strftime('%Y-%m-%d %H:%M:%S UTC')}`\n\n"
        f"_Automated recovery snapshot created with zero data loss._"
    )
    
    dest_chats = set()
    configured_backup = get_effective_backup_chat_id()
    if configured_backup:
        dest_chats.add(configured_backup)
    if target_chat_id:
        dest_chats.add(target_chat_id)
        
    sent_any = False
    for cid in dest_chats:
        ok = await send_telegram_document(cid, json_bytes, filename, caption)
        if ok:
            sent_any = True
            
    # Update timestamp in system_settings
    set_system_setting("last_backup_time", now.isoformat())
    await send_bot_log(f"📦 *Data Recovery Snapshot Dispatched*: Reason: `{reason}`. Saved `{snap['total_users']}` users, `{snap['community_sparks']}` sparks.")
    return sent_any

_last_backup_check_time = 0

async def check_and_trigger_auto_backup() -> bool:
    global _last_backup_check_time
    import time
    now_ts = time.time()
    if now_ts - _last_backup_check_time < 300:
        return False
    _last_backup_check_time = now_ts

    backup_chat = get_effective_backup_chat_id()
    if not backup_chat:
        return False
    
    last_str = get_system_setting("last_backup_time")
    now = datetime.datetime.now(datetime.timezone.utc)
    if last_str:
        try:
            last_dt = datetime.datetime.fromisoformat(last_str)
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=datetime.timezone.utc)
            if (now - last_dt).total_seconds() < 6 * 3600:
                return False
        except Exception:
            pass
            
    return await dispatch_backup_snapshot(reason="Automated 6-Hour Recovery Cycle")

_last_ref_reconcile_time = 0

def check_and_trigger_referral_reconciliation():
    global _last_ref_reconcile_time
    now = time.time()
    if now - _last_ref_reconcile_time > 300:
        _last_ref_reconcile_time = now
        from app.referral_engine import reconcile_all_referrals
        try:
            res = reconcile_all_referrals()
            if res.get("synced_users", 0) > 0:
                print(f"[REFERRAL JOB]: Auto-reconciled {res['synced_users']} user accounts.")
        except Exception as e:
            print(f"[REFERRAL JOB ERROR]: {e}")

async def send_telegram_message(
    chat_id: int, 
    text: str, 
    reply_markup: Optional[Dict[str, Any]] = None,
    parse_mode: Optional[str] = ParseMode.HTML.value
):
    if is_mock_token():
        try:
            print(f"[MOCK BOT] -> Chat {chat_id}: {text}")
        except Exception:
            pass
        return True
    
    url = f"https://api.telegram.org/bot{settings.BOT_TOKEN}/sendMessage"
    
    if parse_mode in (ParseMode.HTML.value, "HTML"):
        formatted_text = format_to_telegram_html(text)
    else:
        formatted_text = text

    if len(formatted_text) > 3950:
        chunks = []
        cur = ""
        for ln in formatted_text.split("\n"):
            if len(cur) + len(ln) + 1 > 3850 and cur:
                chunks.append(cur)
                cur = ln
            else:
                cur = (cur + "\n" + ln) if cur else ln
        if cur:
            chunks.append(cur)
        ok_all = True
        for idx_c, ch_txt in enumerate(chunks):
            rm = reply_markup if idx_c == len(chunks) - 1 else None
            ok_c = await send_telegram_message(chat_id, ch_txt, rm, parse_mode=parse_mode)
            ok_all = ok_all and ok_c
        return ok_all

    payload = {"chat_id": chat_id, "text": formatted_text}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if reply_markup:
        payload["reply_markup"] = reply_markup
        
    try:
        client = get_async_http_client()
        resp = await client.post(url, json=payload)
        if resp.status_code != 200:
            print(f"[TELEGRAM ERROR {resp.status_code}]: {resp.text}")
            # Fallback 1: remove all HTML tags completely and drop parse_mode
            payload["text"] = remove_html_tags(text)
            payload.pop("parse_mode", None)
            retry_resp = await client.post(url, json=payload)
            if retry_resp.status_code != 200:
                # Fallback 2: remove reply_markup if web_app button URL invalid
                payload.pop("reply_markup", None)
                last_resp = await client.post(url, json=payload)
                return last_resp.status_code == 200
            return retry_resp.status_code == 200
        return resp.status_code == 200
    except Exception as e:
        print(f"Failed to send telegram message: {e}")
        return False

async def send_telegram_message_with_id(
    chat_id: int, 
    text: str, 
    reply_markup: Optional[Dict[str, Any]] = None,
    parse_mode: Optional[str] = ParseMode.HTML.value
) -> Tuple[bool, Optional[int]]:
    if is_mock_token():
        try:
            print(f"[MOCK BOT] -> Chat {chat_id}: {text}")
        except Exception:
            pass
        return True, 999999
    
    url = f"https://api.telegram.org/bot{settings.BOT_TOKEN}/sendMessage"
    formatted_text = format_to_telegram_html(text) if parse_mode in (ParseMode.HTML.value, "HTML") else text
    payload = {"chat_id": chat_id, "text": formatted_text}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if reply_markup:
        payload["reply_markup"] = reply_markup
        
    try:
        client = get_async_http_client()
        resp = await client.post(url, json=payload)
        if resp.status_code == 200:
            msg_id = resp.json().get("result", {}).get("message_id")
            return True, msg_id
        return False, None
    except Exception as e:
        print(f"[SEND TELEGRAM WITH ID ERROR]: {e}")
        return False, None

async def edit_telegram_message(
    chat_id: int,
    message_id: int,
    text: str,
    reply_markup: Optional[Dict[str, Any]] = None,
    parse_mode: Optional[str] = ParseMode.HTML.value
) -> bool:
    if is_mock_token():
        return True
    url = f"https://api.telegram.org/bot{settings.BOT_TOKEN}/editMessageText"
    formatted_text = format_to_telegram_html(text) if parse_mode in (ParseMode.HTML.value, "HTML") else text
    payload = {
        "chat_id": chat_id,
        "message_id": message_id,
        "text": formatted_text,
        "parse_mode": parse_mode
    }
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    try:
        client = get_async_http_client()
        resp = await client.post(url, json=payload)
        return resp.status_code == 200
    except Exception as e:
        print(f"[EDIT TELEGRAM MESSAGE ERROR]: {e}")
        return False

async def send_telegram_document(chat_id: int, file_bytes: bytes, filename: str, caption: str):
    if is_mock_token():
        print(f"[MOCK BOT] -> Document {filename} to {chat_id}")
        return True
    
    url = f"https://api.telegram.org/bot{settings.BOT_TOKEN}/sendDocument"
    files = {"document": (filename, file_bytes, "application/json")}
    formatted_caption = format_to_telegram_html(caption)
    data = {"chat_id": str(chat_id), "caption": formatted_caption, "parse_mode": ParseMode.HTML.value}
    try:
        client = get_async_http_client()
        resp = await client.post(url, data=data, files=files)
        if resp.status_code != 200:
            data["caption"] = remove_html_tags(caption)
            data.pop("parse_mode", None)
            retry_resp = await client.post(url, data=data, files=files)
            return retry_resp.status_code == 200
        return resp.status_code == 200
    except Exception as e:
        print(f"Failed to send telegram document: {e}")
        return False

# In-memory anti-spam rate limiter for button clicks
_BUTTON_CLICK_COOLDOWN: Dict[int, float] = {}

async def answer_telegram_callback_query(callback_query_id: str, text: Optional[str] = None, show_alert: bool = False) -> bool:
    """Answers a Telegram callback query to clear button loading spinners and optionally show alert."""
    if is_mock_token() or not callback_query_id:
        return True
    url = f"https://api.telegram.org/bot{settings.BOT_TOKEN}/answerCallbackQuery"
    payload = {"callback_query_id": callback_query_id}
    if text:
        payload["text"] = text
        payload["show_alert"] = show_alert
    try:
        client = get_async_http_client()
        resp = await client.post(url, json=payload)
        return resp.status_code == 200
    except Exception as e:
        print(f"Failed to answer telegram callback query: {e}")
        return False

async def sync_telegram_bot_commands() -> bool:
    """
    Registers all player commands with Telegram BotFather API using setMyCommands.
    Keeps admin commands private so normal players only see official festival features.
    Dynamically loads commands based on the active festival theme (arcade, diwali, christmas)
    and registers across default, all_private_chats, and all_group_chats scopes so DM menus update immediately.
    """
    if is_mock_token():
        return True
    
    from app.festival_engine import get_active_festival
    theme = get_active_festival()
    
    
    from app import command_registry as _cr
    url = f"https://api.telegram.org/bot{settings.BOT_TOKEN}/setMyCommands"
    success = True
    try:
        client = get_async_http_client()
        user_cmds = _cr.menu_commands("user", theme)
        for scope in [{"type": "default"}, {"type": "all_private_chats"}, {"type": "all_group_chats"}]:
            resp = await client.post(url, json={"commands": user_cmds, "scope": scope})
            if resp.status_code != 200 or not resp.json().get("ok", False):
                success = False
        # Admins and sudo owners get a longer menu in their own private chat (works once they have opened the bot).
        for aid in get_all_admin_ids():
            role = "sudo" if aid in settings.SUDO_IDS else "admin"
            try:
                await client.post(url, json={"commands": _cr.menu_commands(role, theme), "scope": {"type": "chat", "chat_id": aid}})
            except Exception:
                pass
        for sid in settings.SUDO_IDS:
            try:
                await client.post(url, json={"commands": _cr.menu_commands("sudo", theme), "scope": {"type": "chat", "chat_id": sid}})
            except Exception:
                pass
        # The blue button next to the message box opens the Arena app for every private chat.
        await client.post(f"https://api.telegram.org/bot{settings.BOT_TOKEN}/setChatMenuButton",
                          json={"menu_button": {"type": "web_app", "text": "🎰 Arena", "web_app": {"url": settings.MINI_APP_URL.rstrip("/") + "/arena"}}})
        return success
    except Exception as e:
        print(f"Failed to set bot commands: {e}")
        return False

async def check_telegram_membership(user_id: int, chat_identifier: str) -> bool:
    """
    Check if user is a member/admin/creator of a Telegram channel or group.
    Returns True if confirmed member or admin. Returns False otherwise.
    """
    if is_mock_token() or is_admin(user_id):
        return True
    
    chat_handle = chat_identifier.strip()
    if "t.me/" in chat_handle:
        chat_handle = "@" + chat_handle.split("t.me/")[-1].strip("/")
    if not chat_handle.startswith("@") and not str(chat_handle).startswith("-100"):
        chat_handle = "@" + chat_handle

    url = f"https://api.telegram.org/bot{settings.BOT_TOKEN}/getChatMember"
    params = {"chat_id": chat_handle, "user_id": user_id}
    try:
        client = get_async_http_client()
        resp = await client.get(url, params=params)
        data = resp.json()
        if data.get("ok"):
            status = data.get("result", {}).get("status")
            if status in ("creator", "administrator", "member", "restricted"):
                return True
            
            # If status is left or kicked, check if the bot is even an administrator in this group.
            # If the bot is NOT an administrator, getChatMember is unreliable and Telegram forbids
            # non-admin bots from accessing group participant statuses.
            bot_check_url = f"https://api.telegram.org/bot{settings.BOT_TOKEN}/getChatAdministrators"
            admin_resp = await client.get(bot_check_url, params={"chat_id": chat_handle})
            admin_data = admin_resp.json()
            if not admin_data.get("ok"):
                print(f"[MEMBERSHIP PASS] Permitted {chat_handle} for {user_id} (bot lacks admin access to verify)")
                return True
            
            admins = admin_data.get("result", [])
            bot_is_admin = any(
                a.get("user", {}).get("is_bot") and 
                a.get("user", {}).get("username", "").lower() == (settings.BOT_USERNAME or "ordinallegacyeventbot").lower() 
                for a in admins
            )
            if not bot_is_admin:
                print(f"[MEMBERSHIP PASS] Permitted {chat_handle} for {user_id} (bot is not group admin)")
                return True
            
            return False
        else:
            desc = data.get("description", "").lower()
            print(f"[MEMBERSHIP CHECK INFO] {chat_handle} for {user_id}: {data.get('description')}")
            bypass_errors = [
                "chat not found", "not a member", "forbidden", "not enough rights",
                "inaccessible", "admin_required", "administrator rights", "channel_private",
                "user not found", "participant_id_invalid", "method is available only",
                "user_not_participant", "user is not a member", "chat_admin_required",
                "bot is not a member", "peer_id_invalid", "bad request: user_not_participant"
            ]
            if any(err in desc for err in bypass_errors) or "ordinallegacyeventinfo" in chat_handle.lower():
                print(f"[MEMBERSHIP PASS] Permitted {chat_handle} for {user_id} (API bypass: {desc})")
                return True
            return False
    except Exception as e:
        print(f"[MEMBERSHIP CHECK EXCEPTION]: {e}")
        return True

async def verify_user_all_groups(user_id: int) -> tuple[bool, list]:
    if is_admin(user_id):
        return True, []

    groups = [
        (settings.GROUP_NAME_1, settings.GROUP_LINK_1),
        (settings.GROUP_NAME_2, settings.GROUP_LINK_2),
        (settings.GROUP_NAME_3, settings.GROUP_LINK_3),
    ]
    unjoined = []
    results = await asyncio.gather(
        *(check_telegram_membership(user_id, link) for _, link in groups),
        return_exceptions=True
    )
    for (name, link), res in zip(groups, results):
        if res is not True:
            unjoined.append((name, link))
    
    if unjoined:
        return False, unjoined
    return True, []

def register_user_if_new(telegram_id: int, username: str, first_name: str) -> dict:
    cache_key = f"reg_user_{telegram_id}"
    cached = get_cache(cache_key)
    if cached is not None and (not username or cached.get("username") == username):
        return cached
    conn = get_db_connection()
    with conn:
        user = conn.execute("SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)).fetchone()
        if not user:
            counts = conn.execute('''
                SELECT g.id, COUNT(u.id) as count 
                FROM (SELECT 1 as id UNION SELECT 2 UNION SELECT 3 UNION SELECT 4) as g
                LEFT JOIN users u ON u.gharana_id = g.id
                GROUP BY g.id ORDER BY count ASC, g.id ASC
            ''').fetchall()
            assigned_gharana = counts[0]["id"] if counts else random.randint(1, 4)
            
            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
            from app.game_engine import get_random_wick_cooldown
            init_cd = get_random_wick_cooldown()
            try:
                conn.execute(
                    '''INSERT INTO users (telegram_id, username, first_name, gharana_id, points_total, diya_wicks, tier_level, joined_groups, last_wick_regen, wick_cooldown_seconds)
                       VALUES (?, ?, ?, ?, 0, 10, 0, 0, ?, ?)''',
                    (telegram_id, username, first_name, assigned_gharana, now_iso, init_cd)
                )
            except Exception:
                conn.execute(
                    '''INSERT INTO users (telegram_id, username, first_name, gharana_id, points_total, diya_wicks, tier_level, joined_groups, last_wick_regen)
                       VALUES (?, ?, ?, ?, 0, 10, 0, 0, ?)''',
                    (telegram_id, username, first_name, assigned_gharana, now_iso)
                )
            user = conn.execute("SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)).fetchone()
        else:
            # Dynamically update username or first_name if changed or missing
            need_update = False
            cur_username = user["username"] or ""
            cur_first_name = user["first_name"] or ""
            if username and username != cur_username:
                cur_username = username
                need_update = True
            if first_name and first_name != cur_first_name and first_name != "Lampbearer":
                cur_first_name = first_name
                need_update = True
            if need_update:
                conn.execute(
                    "UPDATE users SET username = ?, first_name = ? WHERE telegram_id = ?",
                    (cur_username, cur_first_name, telegram_id)
                )
                user = conn.execute("SELECT * FROM users WHERE telegram_id = ?", (telegram_id,)).fetchone()
        res_user = dict(user)
    conn.close()
    set_cache(cache_key, res_user, ttl_seconds=60.0)
    return res_user

def execute_in_chat_game(user_id: int, game_type: int) -> dict:
    conn = get_db_connection()
    try:
        with conn:
            update_user_stamina(conn, user_id)
            u = conn.execute("SELECT diya_wicks, points_total, tier_level, gharana_id, joined_groups, last_wick_regen FROM users WHERE telegram_id = ?", (user_id,)).fetchone()
            if not u:
                return {"error": "User not found. Send /start first!"}
            if not u["joined_groups"] and not is_admin(user_id) and not is_mock_token():
                return {"error": "You must join all 3 official community groups and verify first! Send /start."}
            if u["diya_wicks"] < 1:
                return {"error": "Out of Diya Wicks! Claim your daily /shubh refill or wait 1–3 mins for stamina regeneration."}

            now_str = datetime.datetime.now(datetime.timezone.utc).isoformat()
            if u["diya_wicks"] >= settings.STAMINA_BANK_CAP or not u["last_wick_regen"]:
                from app.game_engine import get_random_wick_cooldown
                next_cd = get_random_wick_cooldown()
                try:
                    conn.execute("UPDATE users SET diya_wicks = diya_wicks - 1, last_wick_regen = ?, wick_cooldown_seconds = ? WHERE telegram_id = ?", (now_str, next_cd, user_id))
                except Exception:
                    conn.execute("UPDATE users SET diya_wicks = diya_wicks - 1, last_wick_regen = ? WHERE telegram_id = ?", (now_str, user_id))
            else:
                conn.execute("UPDATE users SET diya_wicks = diya_wicks - 1 WHERE telegram_id = ?", (user_id,))
            
            # Fair scoring: 3 points (45%), 2 points (40%), 1 point (15%)
            roll = random.random()
            base_score = 3 if roll < 0.45 else (2 if roll < 0.85 else 1)
            
            # Check active Gharana 2x Boost & Final Rush
            from app.game_engine import get_gharana_boost_status, get_final_rush_multiplier
            boost = get_gharana_boost_status()
            multiplier, is_boosted, is_rush = get_final_rush_multiplier(u["gharana_id"])
            awarded_score = base_score * multiplier
            
            new_pts = u["points_total"] + awarded_score
            new_tier = calculate_tier(new_pts)
            
            conn.execute(
                "UPDATE users SET points_total = ?, tier_level = ? WHERE telegram_id = ?",
                (new_pts, new_tier, user_id)
            )
            conn.execute("UPDATE community_state SET total_sparks = total_sparks + ? WHERE id = 1", (awarded_score,))
            
            # Record game session (base_score 1-3 preserves CHECK constraint; multiplier recorded in bonus_multiplier)
            sess_id = f"bot_{secrets.token_hex(8)}"
            nonce = secrets.token_hex(8)
            try:
                conn.execute(
                    '''INSERT INTO game_sessions (id, telegram_id, game_type, seed, nonce, score_awarded, bonus_multiplier, duration_ms, is_valid)
                       VALUES (?, ?, ?, 'bot_in_chat', ?, ?, ?, 15000, 1)''',
                    (sess_id, user_id, game_type, nonce, base_score, multiplier)
                )
            except Exception:
                conn.execute(
                    '''INSERT INTO game_sessions (id, telegram_id, game_type, seed, nonce, score_awarded, duration_ms, is_valid)
                       VALUES (?, ?, ?, 'bot_in_chat', ?, ?, 15000, 1)''',
                    (sess_id, user_id, game_type, nonce, base_score)
                )
            
            comm = conn.execute("SELECT total_sparks FROM community_state WHERE id = 1").fetchone()
            comm_total = comm["total_sparks"] if comm else 0
            new_stage, _ = get_stage_info(comm_total)
            conn.execute("UPDATE community_state SET current_stage = ? WHERE id = 1", (new_stage,))
            new_wicks = u["diya_wicks"] - 1

        from app.cache import invalidate_event_cache
        invalidate_event_cache(user_id)
        
        return {
            "success": True,
            "score": awarded_score,
            "base_score": base_score,
            "is_boosted": is_boosted,
            "is_rush": is_rush,
            "multiplier": multiplier,
            "active_boost": boost,
            "new_pts": new_pts,
            "new_tier": new_tier,
            "tier_name": get_tier_name(new_tier),
            "new_wicks": new_wicks,
            "community_total": comm_total
        }
    except Exception as e:
        print(f"[EXECUTE IN CHAT GAME ERROR]: {e}")
        return {"error": f"Failed to execute game: {str(e)}"}
    finally:
        conn.close()

def is_ordinal_legacy_group(chat: dict) -> bool:
    if not chat or chat.get("type") == "private":
        return False
    username = (chat.get("username") or "").lower().lstrip("@")
    if username in ("ordinal_legacy", "ordinallegacy"):
        return True
    title = (chat.get("title") or "").lower()
    if "ordinal_legacy" in title or "ordinal legacy" in title or "common discussion" in title or ("ordinal" in title and "legacy" in title):
        return True
    cid = str(chat.get("id", ""))
    cfg_id = str(getattr(settings, "ORDINAL_LEGACY_CHAT_ID", "") or "")
    if cfg_id and cid == cfg_id:
        return True
    glink_handle = (getattr(settings, "GROUP_LINK_3", "") or "").split("t.me/")[-1].strip("/").lower()
    if glink_handle and (glink_handle == username or glink_handle in cid):
        return True
    return False

async def send_captcha_prompt(chat_id: int, user_id: int, reason: str = ""):
    from app.captcha_engine import get_or_create_captcha
    challenge = get_or_create_captcha(user_id)
    token = challenge.get("short_token") or challenge["token"]
    opts = challenge["options"]
    row1 = [
        {"text": opts[0], "callback_data": f"cpa:{user_id}:0:{token}"},
        {"text": opts[1], "callback_data": f"cpa:{user_id}:1:{token}"}
    ]
    row2 = [
        {"text": opts[2], "callback_data": f"cpa:{user_id}:2:{token}"},
        {"text": opts[3], "callback_data": f"cpa:{user_id}:3:{token}"}
    ]
    header = "🔒 *Sacred Jyoti Human Verification*\n\n"
    if reason:
        header += f"_{reason}_\n\n"
    header += f"{challenge['question']}\n\n👉 *Tap the correct option below to verify human presence:*"
    await send_telegram_message(chat_id, header, {"inline_keyboard": [row1, row2]})

async def run_in_chat_chakri(chat_id: int, user_id: int):
    from app.database import is_event_paused
    if is_event_paused() and not is_admin(user_id):
        await send_telegram_message(
            chat_id,
            "⏳ <b>Festival Arena Paused for Score Auditing</b>\n\n"
            "The festival arena has been temporarily paused by administrators for final score auditing and winner verification.\n\n"
            "• You can still view your final dossier and rank via /mydata and /top!\n"
            "• Stay tuned for the official winners and reward distribution announcement!"
        )
        return
    if not is_user_verified_for_games(user_id):
        gate_text = (
            "⚠️ <b>Verification Required!</b>\n\n"
            "Active membership in all 3 official community groups is required to play festival mini-games.\n\n"
            "👉 Please join the groups below and tap <b>Verify & Enter Arena</b>:"
        )
        gate_kb = {
            "inline_keyboard": [
                [{"text": f"1. Join {settings.GROUP_NAME_1}", "url": settings.GROUP_LINK_1}],
                [{"text": f"2. Join {settings.GROUP_NAME_2}", "url": settings.GROUP_LINK_2}],
                [{"text": f"3. Join {settings.GROUP_NAME_3}", "url": settings.GROUP_LINK_3}],
                [{"text": "Verify & Enter Arena", "callback_data": f"verify_groups:{user_id}"}]
            ]
        }
        await send_telegram_message(chat_id, gate_text, gate_kb)
        return
    from app.captcha_engine import is_user_captcha_locked, record_game_play_and_check_captcha
    if is_user_captcha_locked(user_id):
        await send_captcha_prompt(chat_id, user_id, "Automated action prevention: Please verify human presence.")
        return
    try:
        res = execute_in_chat_game(user_id, 1)
        if "error" in res:
            await send_telegram_message(
                chat_id,
                f"⚠️ *{res['error']}*",
                {"inline_keyboard": [[{"text": "Claim Shubh Refill (+5 Wicks & Pts)", "callback_data": f"cmd_shubh:{user_id}"}]]}
            )
            return
        score = res["score"]
        sparks = "✨" * (score * 3)
        boost_info = res.get("active_boost", {})
        mult = res.get("multiplier", 1)
        if mult >= 3:
            boost_header = f"⚡🔥 *MAHA AARTI 3X COSMIC SURGE!* 🔥⚡\n_Divine house alignment! {boost_info.get('active_gharana_name')} receives 3X Sparks!_\n\n"
            score_text = f"🏆 *Score Awarded*: `+{score} Hard Sparks` ⚡ *(Base: +{res['base_score']} × 3 Cosmic Boost!)*"
        elif mult == 2 and res.get("is_rush"):
            boost_header = f"🔥 *MAHA AARTI 2X MIDNIGHT RUSH!* 🔥\n_Final Hours Surge! All houses receive 2X Sparks!_\n\n"
            score_text = f"🏆 *Score Awarded*: `+{score} Hard Sparks` ⚡ *(Base: +{res['base_score']} × 2 Final Rush!)*"
        elif res.get("is_boosted"):
            boost_header = f"⚡ *MAHA GHARANA 2X SURGE APPLIED!* ⚡\n_Divine blessings! Your house {boost_info.get('active_gharana_name')} receives 2X Sparks!_\n\n"
            score_text = f"🏆 *Score Awarded*: `+{score} Hard Sparks` ⚡ *(Base: +{res['base_score']} × 2 Boost!)*"
        else:
            rem_m = max(1, boost_info.get("seconds_remaining", 0) // 60)
            boost_header = f"⚡ *Active 2x House*: {boost_info.get('active_gharana_emoji', '')} {boost_info.get('active_gharana_name', '')} ({rem_m}m remaining)\n\n"
            score_text = f"🏆 *Score Awarded*: `+{score} Hard Sparks`"

        msg = (
            f"🌀 *CHAKRI WHIRL: SPARK HARVEST!* 🌀\n\n"
            f"{boost_header}"
            f"You placed the Sacred Golden Ground Chakri on the courtyard stone.\n"
            f"💥 *FZZZZZZT!* It spins at blazing speed, throwing golden flares into the night sky!\n"
            f"{sparks}\n\n"
            f"{score_text}\n"
            f"👤 *Your Total*: *{res['new_pts']} Pts* ({res['tier_name']})\n"
            f"🪔 *Diya Wicks Remaining*: *{res['new_wicks']}/10*\n"
            f"🔥 *Community Akhand Diya*: `{res['community_total']:,} Sparks`"
        )
        kb = {
            "inline_keyboard": [
                [{"text": "Spin Chakri Again", "callback_data": f"play_chakri:{user_id}"},
                 {"text": "Draw Rangoli", "callback_data": f"play_rangoli:{user_id}"}],
                [{"text": "Taste Mithai", "callback_data": f"play_mithai:{user_id}"},
                 {"text": "Mini-App Arena", "web_app": {"url": settings.MINI_APP_URL.rstrip("/") + "/arena"}}],
                [{"text": "View My Status", "callback_data": f"cmd_status:{user_id}"}]
            ]
        }
        await send_telegram_message(chat_id, msg, kb)
        await send_bot_log(f"🌀 Player `{user_id}` spun Chakri Whirl (+{score} Sparks). Total: {res['new_pts']} Pts | Community: {res['community_total']:,} Sparks")
        if record_game_play_and_check_captcha(user_id):
            await send_captcha_prompt(chat_id, user_id, "Routine security check: Please solve this sacred verification before your next turn:")
    except Exception as e:
        await send_telegram_message(chat_id, f"⚠️ *Error playing Chakri*: {str(e)}")

async def run_in_chat_rangoli(chat_id: int, user_id: int):
    from app.database import is_event_paused
    if is_event_paused() and not is_admin(user_id):
        await send_telegram_message(
            chat_id,
            "⏳ <b>Festival Arena Paused for Score Auditing</b>\n\n"
            "The festival arena has been temporarily paused by administrators for final score auditing and winner verification.\n\n"
            "• You can still view your final dossier and rank via /mydata and /top!\n"
            "• Stay tuned for the official winners and reward distribution announcement!"
        )
        return
    if not is_user_verified_for_games(user_id):
        gate_text = (
            "⚠️ <b>Verification Required!</b>\n\n"
            "Active membership in all 3 official community groups is required to play festival mini-games.\n\n"
            "👉 Please join the groups below and tap <b>Verify & Enter Arena</b>:"
        )
        gate_kb = {
            "inline_keyboard": [
                [{"text": f"1. Join {settings.GROUP_NAME_1}", "url": settings.GROUP_LINK_1}],
                [{"text": f"2. Join {settings.GROUP_NAME_2}", "url": settings.GROUP_LINK_2}],
                [{"text": f"3. Join {settings.GROUP_NAME_3}", "url": settings.GROUP_LINK_3}],
                [{"text": "Verify & Enter Arena", "callback_data": f"verify_groups:{user_id}"}]
            ]
        }
        await send_telegram_message(chat_id, gate_text, gate_kb)
        return
    from app.captcha_engine import is_user_captcha_locked, record_game_play_and_check_captcha
    if is_user_captcha_locked(user_id):
        await send_captcha_prompt(chat_id, user_id, "Automated action prevention: Please verify human presence.")
        return
    try:
        res = execute_in_chat_game(user_id, 2)
        if "error" in res:
            await send_telegram_message(
                chat_id,
                f"⚠️ *{res['error']}*",
                {"inline_keyboard": [[{"text": "Claim Shubh Refill (+5 Wicks & Pts)", "callback_data": f"cmd_shubh:{user_id}"}]]}
            )
            return
        score = res["score"]
        boost_info = res.get("active_boost", {})
        mult = res.get("multiplier", 1)
        if mult >= 3:
            boost_header = f"⚡🔥 *MAHA AARTI 3X COSMIC SURGE!* 🔥⚡\n_Divine house alignment! {boost_info.get('active_gharana_name')} receives 3X Sparks!_\n\n"
            score_text = f"🏆 *Score Awarded*: `+{score} Hard Sparks` ⚡ *(Base: +{res['base_score']} × 3 Cosmic Boost!)*"
        elif mult == 2 and res.get("is_rush"):
            boost_header = f"🔥 *MAHA AARTI 2X MIDNIGHT RUSH!* 🔥\n_Final Hours Surge! All houses receive 2X Sparks!_\n\n"
            score_text = f"🏆 *Score Awarded*: `+{score} Hard Sparks` ⚡ *(Base: +{res['base_score']} × 2 Final Rush!)*"
        elif res.get("is_boosted"):
            boost_header = f"⚡ *MAHA GHARANA 2X SURGE APPLIED!* ⚡\n_Divine blessings! Your house {boost_info.get('active_gharana_name')} receives 2X Sparks!_\n\n"
            score_text = f"🏆 *Score Awarded*: `+{score} Hard Sparks` ⚡ *(Base: +{res['base_score']} × 2 Boost!)*"
        else:
            rem_m = max(1, boost_info.get("seconds_remaining", 0) // 60)
            boost_header = f"⚡ *Active 2x House*: {boost_info.get('active_gharana_emoji', '')} {boost_info.get('active_gharana_name', '')} ({rem_m}m remaining)\n\n"
            score_text = f"🏆 *Score Awarded*: `+{score} Hard Sparks`"

        msg = (
            f"🌸 *RANGOLI COLOR SYMPHONY!* 🌸\n\n"
            f"{boost_header}"
            f"You traced the eight-fold lotus pattern with vibrant herbal powders: Vermilion, Haldi & Indigo!\n"
            f"🪔 The divine diya illuminates the courtyard in sacred geometric harmony.\n\n"
            f"{score_text}\n"
            f"👤 *Your Total*: *{res['new_pts']} Pts* ({res['tier_name']})\n"
            f"🪔 *Diya Wicks Remaining*: *{res['new_wicks']}/10*\n"
            f"🔥 *Community Akhand Diya*: `{res['community_total']:,} Sparks`"
        )
        kb = {
            "inline_keyboard": [
                [{"text": "Draw Rangoli Again", "callback_data": f"play_rangoli:{user_id}"},
                 {"text": "Spin Chakri", "callback_data": f"play_chakri:{user_id}"}],
                [{"text": "Taste Mithai", "callback_data": f"play_mithai:{user_id}"},
                 {"text": "Mini-App Arena", "web_app": {"url": settings.MINI_APP_URL.rstrip("/") + "/arena"}}],
                [{"text": "View My Status", "callback_data": f"cmd_status:{user_id}"}]
            ]
        }
        await send_telegram_message(chat_id, msg, kb)
        await send_bot_log(f"🌸 Player `{user_id}` traced Rangoli (+{score} Sparks). Total: {res['new_pts']} Pts | Community: {res['community_total']:,} Sparks")
        if record_game_play_and_check_captcha(user_id):
            await send_captcha_prompt(chat_id, user_id, "Routine security check: Please solve this sacred verification before your next turn:")
    except Exception as e:
        await send_telegram_message(chat_id, f"⚠️ *Error playing Rangoli*: {str(e)}")

async def run_in_chat_mithai(chat_id: int, user_id: int):
    from app.database import is_event_paused
    if is_event_paused() and not is_admin(user_id):
        await send_telegram_message(
            chat_id,
            "⏳ <b>Festival Arena Paused for Score Auditing</b>\n\n"
            "The festival arena has been temporarily paused by administrators for final score auditing and winner verification.\n\n"
            "• You can still view your final dossier and rank via /mydata and /top!\n"
            "• Stay tuned for the official winners and reward distribution announcement!"
        )
        return
    if not is_user_verified_for_games(user_id):
        gate_text = (
            "⚠️ <b>Verification Required!</b>\n\n"
            "Active membership in all 3 official community groups is required to play festival mini-games.\n\n"
            "👉 Please join the groups below and tap <b>Verify & Enter Arena</b>:"
        )
        gate_kb = {
            "inline_keyboard": [
                [{"text": f"1. Join {settings.GROUP_NAME_1}", "url": settings.GROUP_LINK_1}],
                [{"text": f"2. Join {settings.GROUP_NAME_2}", "url": settings.GROUP_LINK_2}],
                [{"text": f"3. Join {settings.GROUP_NAME_3}", "url": settings.GROUP_LINK_3}],
                [{"text": "Verify & Enter Arena", "callback_data": f"verify_groups:{user_id}"}]
            ]
        }
        await send_telegram_message(chat_id, gate_text, gate_kb)
        return
    from app.captcha_engine import is_user_captcha_locked, record_game_play_and_check_captcha
    if is_user_captcha_locked(user_id):
        await send_captcha_prompt(chat_id, user_id, "Automated action prevention: Please verify human presence.")
        return
    try:
        res = execute_in_chat_game(user_id, 3)
        if "error" in res:
            await send_telegram_message(
                chat_id,
                f"⚠️ *{res['error']}*",
                {"inline_keyboard": [[{"text": "Claim Shubh Refill (+5 Wicks & Pts)", "callback_data": f"cmd_shubh:{user_id}"}]]}
            )
            return
        score = res["score"]
        boost_info = res.get("active_boost", {})
        mult = res.get("multiplier", 1)
        if mult >= 3:
            boost_header = f"⚡🔥 *MAHA AARTI 3X COSMIC SURGE!* 🔥⚡\n_Divine house alignment! {boost_info.get('active_gharana_name')} receives 3X Sparks!_\n\n"
            score_text = f"🏆 *Score Awarded*: `+{score} Hard Sparks` ⚡ *(Base: +{res['base_score']} × 3 Cosmic Boost!)*"
        elif mult == 2 and res.get("is_rush"):
            boost_header = f"🔥 *MAHA AARTI 2X MIDNIGHT RUSH!* 🔥\n_Final Hours Surge! All houses receive 2X Sparks!_\n\n"
            score_text = f"🏆 *Score Awarded*: `+{score} Hard Sparks` ⚡ *(Base: +{res['base_score']} × 2 Final Rush!)*"
        elif res.get("is_boosted"):
            boost_header = f"⚡ *MAHA GHARANA 2X SURGE APPLIED!* ⚡\n_Divine blessings! Your house {boost_info.get('active_gharana_name')} receives 2X Sparks!_\n\n"
            score_text = f"🏆 *Score Awarded*: `+{score} Hard Sparks` ⚡ *(Base: +{res['base_score']} × 2 Boost!)*"
        else:
            rem_m = max(1, boost_info.get("seconds_remaining", 0) // 60)
            boost_header = f"⚡ *Active 2x House*: {boost_info.get('active_gharana_emoji', '')} {boost_info.get('active_gharana_name', '')} ({rem_m}m remaining)\n\n"
            score_text = f"🏆 *Score Awarded*: `+{score} Hard Sparks`"

        msg = (
            f"🍬 *MITHAI DROP FEAST!* 🍬\n\n"
            f"{boost_header}"
            f"You gathered the auspicious Diwali Prasad: Motichoor Laddoos, Kaju Katlis & Gulab Jamuns!\n"
            f"✨ Sweet blessings and prosperity shower upon your Gharana.\n\n"
            f"{score_text}\n"
            f"👤 *Your Total*: *{res['new_pts']} Pts* ({res['tier_name']})\n"
            f"🪔 *Diya Wicks Remaining*: *{res['new_wicks']}/10*\n"
            f"🔥 *Community Akhand Diya*: `{res['community_total']:,} Sparks`"
        )
        kb = {
            "inline_keyboard": [
                [{"text": "Feast Mithai Again", "callback_data": f"play_mithai:{user_id}"},
                 {"text": "Spin Chakri", "callback_data": f"play_chakri:{user_id}"}],
                [{"text": "Draw Rangoli", "callback_data": f"play_rangoli:{user_id}"},
                 {"text": "Mini-App Arena", "web_app": {"url": settings.MINI_APP_URL.rstrip("/") + "/arena"}}],
                [{"text": "View My Status", "callback_data": f"cmd_status:{user_id}"}]
            ]
        }
        await send_telegram_message(chat_id, msg, kb)
        await send_bot_log(f"🍬 Player `{user_id}` caught Mithai (+{score} Sparks). Total: {res['new_pts']} Pts | Community: {res['community_total']:,} Sparks")
        if record_game_play_and_check_captcha(user_id):
            await send_captcha_prompt(chat_id, user_id, "Routine security check: Please solve this sacred verification before your next turn:")
    except Exception as e:
        await send_telegram_message(chat_id, f"⚠️ *Error playing Mithai*: {str(e)}")


def render_admin_help_page(page: int = 1) -> tuple[str, dict]:
    page = max(1, min(4, int(page)))
    if page == 1:
        txt = (
            f"👑 <b>ADMIN COMMAND CENTER — Page 1/4</b>\n"
            f"🏦 <b>Betting Treasury, Deposits &amp; Analytics</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"• <code>/betstats</code> (or <code>/botstats</code>) — Full Bet Arena analytics (Overview, By-Game, Top Bettors)\n"
            f"• <code>/housestats</code> — House Treasury reserves, PvP 10% rake &amp; Bot net P/L\n"
            f"• <code>/pendingdeposits</code> — List pending deposit claims with 1-tap Approve/Reject\n"
            f"• <code>/credit &lt;id&gt; &lt;pearls|tickets&gt; &lt;amt&gt;</code> — Credit user's resource balance\n"
            f"• <code>/approve &lt;DEP-XXXX&gt;</code> — Approve &amp; credit a deposit claim\n"
            f"• <code>/reject &lt;DEP-XXXX&gt;</code> — Reject a deposit claim\n"
            f"• <code>/setreserve &lt;p|t&gt; &lt;amt&gt;</code> — Set House Treasury reserve cap\n"
            f"• <code>/setwithdraw &lt;pause|open&gt;</code> — Pause or open withdrawals\n\n"
            f"🏦 <i>Deposit Account: {settings.DEPOSIT_ACCOUNT_USERNAME} ({settings.DEPOSIT_ACCOUNT_ID})</i>"
        )
    elif page == 2:
        txt = (
            f"👑 <b>ADMIN COMMAND CENTER — Page 2/4</b>\n"
            f"👥 <b>Player Management &amp; Moderation</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"• <code>/userinfo &lt;id/@user&gt;</code> (or <code>/user</code>) — Deep player dossier\n"
            f"• <code>/setpoints &lt;id&gt; &lt;pts&gt;</code> — Set exact sparks score\n"
            f"• <code>/addpoints &lt;id&gt; &lt;pts&gt;</code> (or <code>/add</code>) — Add/deduct sparks\n"
            f"• <code>/setwicks &lt;id&gt; &lt;0-10&gt;</code> — Set user's stamina wicks\n"
            f"• <code>/resetwicks &lt;id&gt;</code> — Refill user to 10/10 wicks\n"
            f"• <code>/setgharana &lt;id&gt; &lt;1-4&gt;</code> — Transfer Gharana (1=Surya, 2=Agni, 3=Chandra, 4=Vayu)\n"
            f"• <code>/bypassverify &lt;id&gt;</code> / <code>/unverify &lt;id&gt;</code> — Toggle group verification\n"
            f"• <code>/setcaptcha &lt;id&gt;</code> — Force captcha check on player\n"
            f"• <code>/unlockcaptcha &lt;id&gt;</code> / <code>/unlockallcaptcha</code> — Lift captcha locks\n"
            f"• <code>/deleteuser &lt;id&gt;</code> — Delete test/unwanted user record\n"
            f"• <code>/addadmin &lt;id&gt;</code> / <code>/deladmin &lt;id&gt;</code> / <code>/admins</code> — Manage admins"
        )
    elif page == 3:
        txt = (
            f"👑 <b>ADMIN COMMAND CENTER — Page 3/4</b>\n"
            f"🎪 <b>Festivals, Arcade &amp; Live Drops</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"• <code>/setfestival &lt;arcade|diwali|christmas&gt;</code> — Switch active theme\n"
            f"• <code>/switchfestival</code> / <code>/festival</code> — Interactive theme switcher\n"
            f"• <code>/broadcast &lt;msg&gt;</code> — Send announcement to all players\n"
            f"• <code>/setsparks &lt;num&gt;</code> / <code>/settarget &lt;num&gt;</code> — Community sparks &amp; goal\n"
            f"• <code>/dropdiya [claims]</code> — Drop Sacred Flash Diya in group\n"
            f"• <code>/droptrivia</code> (or <code>/riddle</code>) — Drop Festive Trivia in group\n"
            f"• <code>/dropbox</code> (or <code>/luckybox</code>) — Drop Golden Box in group\n"
            f"• <code>/ludo [2-8]</code> · <code>/c4</code> · <code>/2048</code> · <code>/wordle</code> — Arcade lobbies\n"
            f"• <code>/duel</code> · <code>/dice</code> · <code>/rps</code> · <code>/flip</code> · <code>/arcade</code> — Quick games"
        )
    else:
        txt = (
            f"👑 <b>ADMIN COMMAND CENTER — Page 4/4</b>\n"
            f"⚙️ <b>Audits, Backups &amp; Database Controls</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"• <code>/stopevent</code> / <code>/resumeevent</code> / <code>/eventstatus</code> — Freeze/resume plays\n"
            f"• <code>/adminstats</code> (or <code>/userstats</code>) — Player &amp; contribution audit\n"
            f"• <code>/auditscores</code> / <code>/tierusers &lt;0-5&gt;</code> / <code>/exportrewards</code> — Final winners &amp; CSV\n"
            f"• <code>/recoverscores</code> / <code>/fixscores</code> / <code>/recoverextra</code> — Score calibration\n"
            f"• <code>/setlogschat &lt;id&gt;</code> / <code>/setbackupchat &lt;id&gt;</code> / <code>/getchats</code> / <code>/testlog</code>\n"
            f"• <code>/backup</code> (or <code>/snapshot</code>) / <code>/restore</code> — Disaster recovery\n"
            f"• <code>/refillallwicks</code> / <code>/resetshubh</code> — Global stamina/booster reset\n"
            f"• <code>/resetscores CONFIRM</code> / <code>/resetevent CONFIRM</code> / <code>/resetreferrals CONFIRM</code>\n"
            f"• <code>/cleandummy</code> / <code>/syncreferrals</code> / <code>/syncbot</code> — Maintenance\n"
            f"• <code>/query &lt;SQL&gt;</code> — Execute raw SQL query (Admin Only)"
        )

    nav_row = []
    if page > 1:
        nav_row.append({"text": "⬅️ Prev", "callback_data": f"adminhelp_page:{page - 1}"})
    nav_row.append({"text": f"📄 {page} / 4", "callback_data": "noop"})
    if page < 4:
        nav_row.append({"text": "Next ➡️", "callback_data": f"adminhelp_page:{page + 1}"})

    cat_row = [
        {"text": ("• 🏦 Bet •" if page == 1 else "🏦 Bet"), "callback_data": "adminhelp_page:1"},
        {"text": ("• 👥 Users •" if page == 2 else "👥 Users"), "callback_data": "adminhelp_page:2"},
        {"text": ("• 🎪 Events •" if page == 3 else "🎪 Events"), "callback_data": "adminhelp_page:3"},
        {"text": ("• ⚙️ DB •" if page == 4 else "⚙️ DB"), "callback_data": "adminhelp_page:4"},
    ]
    kb = {"inline_keyboard": [nav_row, cat_row]}
    return txt, kb


def render_betstats_page(tab: str = "overview") -> tuple[str, dict]:
    tab = tab if tab in ("overview", "games", "top") else "overview"
    conn = get_db_connection()
    try:
        if tab == "overview":
            tot = conn.execute(
                """SELECT
                    COUNT(*) as total_finished,
                    SUM(CASE WHEN mode='bot' THEN 1 ELSE 0 END) as bot_cnt,
                    SUM(CASE WHEN mode='pvp' THEN 1 ELSE 0 END) as pvp_cnt,
                    COALESCE(SUM(CASE WHEN resource_type='pearls' THEN stake ELSE 0 END), 0) as p_vol,
                    COALESCE(SUM(CASE WHEN resource_type='pearls' THEN payout_amount ELSE 0 END), 0) as p_pay,
                    COALESCE(SUM(CASE WHEN resource_type='pearls' AND mode='bot' THEN stake - payout_amount ELSE 0 END), 0) as p_bot_net,
                    COALESCE(SUM(CASE WHEN resource_type='pearls' AND mode='pvp' THEN house_fee ELSE 0 END), 0) as p_pvp_rake,
                    COALESCE(SUM(CASE WHEN resource_type='tickets' THEN stake ELSE 0 END), 0) as t_vol,
                    COALESCE(SUM(CASE WHEN resource_type='tickets' THEN payout_amount ELSE 0 END), 0) as t_pay,
                    COALESCE(SUM(CASE WHEN resource_type='tickets' AND mode='bot' THEN stake - payout_amount ELSE 0 END), 0) as t_bot_net,
                    COALESCE(SUM(CASE WHEN resource_type='tickets' AND mode='pvp' THEN house_fee ELSE 0 END), 0) as t_pvp_rake
                   FROM bet_matches WHERE status = 'finished'"""
            ).fetchone()
            act_cnt = conn.execute("SELECT COUNT(*) as c FROM bet_matches WHERE status IN ('waiting', 'active')").fetchone()["c"]
            w_row = conn.execute(
                """SELECT
                    COUNT(*) as wallets,
                    COALESCE(SUM(pearls_balance), 0) as p_bal,
                    COALESCE(SUM(pearls_locked), 0) as p_lock,
                    COALESCE(SUM(total_pearls_deposited), 0) as p_dep,
                    COALESCE(SUM(tickets_balance), 0) as t_bal,
                    COALESCE(SUM(tickets_locked), 0) as t_lock,
                    COALESCE(SUM(total_tickets_deposited), 0) as t_dep
                   FROM resource_wallets"""
            ).fetchone()
            tr = conn.execute("SELECT * FROM house_treasury WHERE id = 1").fetchone()
            p_res = float(tr["pearls_reserve"] or 0) if tr else 0.0
            t_res = float(tr["tickets_reserve"] or 0) if tr else 0.0
            pend_deps = conn.execute("SELECT COUNT(*) as c FROM deposit_requests WHERE status = 'pending'").fetchone()["c"]

            p_total_house = float(tot["p_bot_net"] or 0) + float(tot["p_pvp_rake"] or 0)
            t_total_house = float(tot["t_bot_net"] or 0) + float(tot["t_pvp_rake"] or 0)

            txt = (
                f"📊 <b>ARENA ANALYTICS — OVERVIEW (1/3)</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🎲 <b>Matches</b>: <b>{tot['total_finished'] or 0:,}</b> finished (🤖 {tot['bot_cnt'] or 0:,} Bot · ⚔️ {tot['pvp_cnt'] or 0:,} PvP) | ⏳ Active: <b>{act_cnt}</b>\n"
                f"👥 <b>Active Wallets</b>: <b>{w_row['wallets'] or 0:,}</b> | 📥 Pending Deposits: <b>{pend_deps}</b>\n\n"
                f"🔮 <b>PEARLS ECONOMY</b>:\n"
                f"• Wagered: <code>{float(tot['p_vol'] or 0):,.1f}</code> | Paid Out: <code>{float(tot['p_pay'] or 0):,.1f}</code>\n"
                f"• Deposited: <code>{float(w_row['p_dep'] or 0):,.1f}</code> | User Balances: <code>{float(w_row['p_bal'] or 0):,.1f}</code> (Locked: {float(w_row['p_lock'] or 0):,.1f})\n"
                f"• House Net: <b>{p_total_house:+,.1f}</b> (Bot: {float(tot['p_bot_net'] or 0):+,.1f} | PvP Rake: +{float(tot['p_pvp_rake'] or 0):,.1f})\n"
                f"• Treasury Reserve: <code>{p_res:,.1f} 🔮</code>\n\n"
                f"🎟 <b>TICKETS ECONOMY</b>:\n"
                f"• Wagered: <code>{float(tot['t_vol'] or 0):,.1f}</code> | Paid Out: <code>{float(tot['t_pay'] or 0):,.1f}</code>\n"
                f"• Deposited: <code>{float(w_row['t_dep'] or 0):,.1f}</code> | User Balances: <code>{float(w_row['t_bal'] or 0):,.1f}</code> (Locked: {float(w_row['t_lock'] or 0):,.1f})\n"
                f"• House Net: <b>{t_total_house:+,.1f}</b> (Bot: {float(tot['t_bot_net'] or 0):+,.1f} | PvP Rake: +{float(tot['t_pvp_rake'] or 0):,.1f})\n"
                f"• Treasury Reserve: <code>{t_res:,.1f} 🎟</code>"
            )
        elif tab == "games":
            rows = conn.execute(
                """SELECT game_type,
                    COUNT(*) as cnt,
                    COALESCE(SUM(stake), 0) as vol,
                    COALESCE(SUM(payout_amount), 0) as pay,
                    COALESCE(SUM(CASE WHEN mode='bot' THEN stake - payout_amount ELSE house_fee END), 0) as h_net
                   FROM bet_matches WHERE status = 'finished'
                   GROUP BY game_type ORDER BY cnt DESC"""
            ).fetchall()
            lines = []
            for r in rows:
                lines.append(
                    f"• <b>{str(r['game_type']).upper()}</b>: <b>{r['cnt']}</b> bets | Vol: <code>{float(r['vol']):,.0f}</code> | Paid: <code>{float(r['pay']):,.0f}</code> | House: <b>{float(r['h_net']):+,.1f}</b>"
                )
            body = "\n".join(lines) if lines else "<i>No finished bets recorded yet.</i>"
            txt = (
                f"🎮 <b>ARENA ANALYTICS — BY GAME (2/3)</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                f"{body}"
            )
        else:
            rows = conn.execute(
                """SELECT m.p1_id,
                    COALESCE(u.username, '') as uname,
                    COALESCE(u.first_name, m.p1_name, 'Player') as fname,
                    COUNT(*) as cnt,
                    COALESCE(SUM(m.stake), 0) as vol,
                    COALESCE(SUM(m.payout_amount), 0) as pay
                   FROM bet_matches m
                   LEFT JOIN users u ON u.telegram_id = m.p1_id
                   WHERE m.status = 'finished'
                   GROUP BY m.p1_id, u.username, u.first_name, m.p1_name
                   ORDER BY vol DESC LIMIT 10"""
            ).fetchall()
            lines = []
            for idx, r in enumerate(rows, 1):
                who = f"@{r['uname']}" if r['uname'] else html.escape(str(r['fname']))
                net = float(r['pay'] or 0) - float(r['vol'] or 0)
                lines.append(
                    f"<b>{idx}.</b> {who} (<code>{r['p1_id']}</code>)\n"
                    f"   └ {r['cnt']} bets | Staked: <code>{float(r['vol']):,.0f}</code> | Net: <b>{net:+,.1f}</b>"
                )
            body = "\n".join(lines) if lines else "<i>No bettors yet.</i>"
            txt = (
                f"🏆 <b>ARENA ANALYTICS — TOP 10 BETTORS (3/3)</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                f"{body}"
            )
    finally:
        conn.close()

    kb = {
        "inline_keyboard": [
            [
                {"text": ("• 📊 Overview •" if tab == "overview" else "📊 Overview"), "callback_data": "betstats_page:overview"},
                {"text": ("• 🎮 By Game •" if tab == "games" else "🎮 By Game"), "callback_data": "betstats_page:games"},
                {"text": ("• 🏆 Top 10 •" if tab == "top" else "🏆 Top 10"), "callback_data": "betstats_page:top"},
            ],
            [
                {"text": "🔄 Refresh", "callback_data": f"betstats_page:{tab}"}
            ]
        ]
    }
    return txt, kb

async def handle_bot_message(message: Dict[str, Any]):
    chat = message.get("chat", {})
    chat_id = chat.get("id")
    chat_type = chat.get("type", "private")
    is_private = (chat_type == "private")
    from_user = message.get("from", {})
    user_id = from_user.get("id")
    text = message.get("text", "").strip()
    doc = message.get("document")
    
    if not chat_id or not user_id:
        return

    if not is_private and is_ordinal_legacy_group(chat):
        set_system_setting("ordinal_legacy_group_chat_id", str(chat_id))

    # Ignore service messages, chat member joins/leaves, or empty text without document
    if not text and not doc:
        return

    # Ignore service notifications when bot or user joins/leaves groups
    if (message.get("new_chat_members") or message.get("new_chat_participant") or 
        message.get("left_chat_member") or message.get("left_chat_participant") or 
        message.get("group_chat_created") or message.get("supergroup_chat_created") or
        message.get("channel_chat_created") or message.get("pinned_message")):
        return

    # In groups/supergroups/channels: NEVER reply to regular chat chatter! Only explicit slash commands.
    if not is_private and not text.startswith("/"):
        return

    # In private chat: check if user is making a 5-letter Wordle guess
    if is_private and not text.startswith("/") and len(text.strip()) == 5 and text.strip().isalpha():
        from app.arcade_engine import _ACTIVE_WORDLE_GAMES, submit_wordle_guess, render_wordle_view
        if user_id in _ACTIVE_WORDLE_GAMES and _ACTIVE_WORDLE_GAMES[user_id]["status"] == "playing":
            submit_wordle_guess(user_id, text.strip())
            msg_text, kb = render_wordle_view(user_id)
            reply_kb = {"inline_keyboard": kb} if kb else None
            await send_telegram_message(chat_id, msg_text, reply_kb)
            return

    # Normalize group commands with bot username suffix and lower-case command token
    if text.startswith("/"):
        parts = text.split(maxsplit=1)
        cmd_part = parts[0]
        rest_part = f" {parts[1]}" if len(parts) > 1 else ""
        if "@" in cmd_part:
            cmd_name, at_target = cmd_part.split("@", 1)
            bot_user = (settings.BOT_USERNAME or "OrdinalLegacyEventBot").lstrip("@").lower()
            target_clean = at_target.lstrip("@").lower()
            if bot_user and target_clean != bot_user and "ordinal" not in target_clean:
                # Command targeted at another bot in the group; ignore silently
                return
            text = f"{cmd_name.lower()}{rest_part}".strip()
        else:
            text = f"{cmd_part.lower()}{rest_part}".strip()

    # Guard: in groups, only public community readouts are allowed for regular members.
    # Authorized administrators are allowed to execute administrative & event management commands directly in groups.
    # Regular users running personal, interactive, game, help, or admin commands are directed to DM to avoid group spam.
    if not is_private and text.startswith("/"):
        cmd_head = text.split()[0].lower()
        ALLOWED_GROUP_COMMANDS = {
            "/top", "/tops", "/topusers", "/status", "/gharanas", "/leaderboard", 
            "/tiers", "/stats", "/captcha", "/testcaptcha", "/eventstatus", "/pausestatus",
            "/adminstats", "/userstats", "/playerstats", "/eventstats", "/boost",
            "/gifts", "/gift", "/clash", "/gharanaclash",
            "/duel", "/dice", "/rps", "/flip", "/coin", "/arcade",
            "/ludo", "/ludogame", "/c4", "/connect4", "/2048", "/game2048", "/play2048", "/satoshis", "/satoshi2048", "/wordle",
            "/bet", "/b", "/arena", "/wheel", "/crash", "/mines", "/hilo", "/7up", "/dart", "/slots", "/tip", "/betlb", "/odds", "/casino", "/blackjack", "/21", "/roulette", "/towers", "/mines", "/hilo", "/convert", "/earn", "/ads", "/showdown", "/vote", "/votetop", "/cleanvotes", "/promoter", "/promo", "/wallet", "/balance", "/bal", "/w", "/profile", "/deposit", "/dep", "/withdraw"
        }
        ADMIN_COMMANDS = {
            "/admin", "/adminhelp", "/admins", "/addadmin", "/deladmin",
            "/credit", "/approve", "/reject", "/pendingdeposits", "/deposits", "/housestats", "/betstats", "/botstats", "/setwithdraw", "/setreserve",
            "/userinfo", "/user", "/setpoints", "/addpoints", "/add",
            "/setwicks", "/resetwicks", "/refillallwicks", "/resetallwicks",
            "/setgharana", "/bypassverify", "/unverify", "/setcaptcha",
            "/unlockcaptcha", "/clearcaptcha", "/unlockallcaptcha",
            "/deleteuser", "/broadcast", "/setsparks", "/settarget",
            "/setlogschat", "/setlogs", "/setlog", "/setbackupchat", "/setbackup", "/getchats", "/testlog", "/testlogs",
            "/backup", "/snapshot", "/restore",
            "/stopevent", "/pauseevent", "/resumeevent", "/startevent", "/unpauseevent",
            "/eventstatus", "/pausestatus", "/auditscores", "/tierusers", "/tierplayers",
            "/findtier", "/exportrewards",
            "/adminstats", "/userstats", "/playerstats", "/eventstats",
            "/resetscores", "/resetpoints", "/resetshubh", "/resetallshubh",
            "/resetevent", "/cleandummy", "/purgedummy", "/syncreferrals",
            "/recoverscores", "/restorescores", "/syncscores",
            "/resetreferrals", "/query", "/vault", "/watch", "/trace", "/freeze", "/unfreeze", "/clawback", "/syncbot", "/synccommands", "/sync",
            "/dropdiya", "/flashdiya", "/droptrivia", "/riddle",
            "/dropbox", "/luckybox", "/shubhbox",
            "/fixscores", "/rollbackscores", "/recoverextra",
            "/setfestival", "/switchfestival", "/festival", "/festivals"
        }
        is_user_admin = is_admin(user_id)
        if cmd_head in ADMIN_COMMANDS:
            if not is_user_admin:
                await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
                await send_bot_log(f"🚨 *Security Alert*: Unauthorized user `{user_id}` attempted `{cmd_head}` in group.")
                return
            # Authorized administrator running admin command in group: allowed to proceed
        elif cmd_head in ALLOWED_GROUP_COMMANDS:
            # Public community readout allowed in group for all members
            pass
        else:
            # Check if this command belongs to this bot at all
            ALL_KNOWN_BOT_COMMANDS = {
                "/start", "/play", "/chakri", "/rangoli", "/mithai",
                "/mydata", "/profile", "/data", "/shubh", "/shagun",
                "/help", "/commands", "/menu", "/house", "/mygharana",
                "/akhand", "/widget", "/verify", "/resetgate", "/testgate",
                "/gifts", "/gift", "/clash", "/gharanaclash",
                "/duel", "/dice", "/rps", "/flip", "/coin", "/arcade",
                "/ludo", "/ludogame", "/c4", "/connect4", "/2048", "/game2048", "/play2048", "/satoshis", "/satoshi2048", "/wordle",
                "/setfestival", "/switchfestival", "/festival", "/festivals",
                "/bet", "/b", "/arena", "/wheel", "/crash", "/mines", "/hilo", "/7up", "/dart", "/slots", "/tip", "/betlb", "/odds", "/casino", "/blackjack", "/21", "/roulette", "/towers", "/mines", "/hilo", "/convert", "/earn", "/ads", "/showdown", "/vote", "/votetop", "/cleanvotes", "/promoter", "/promo", "/wallet", "/balance", "/bal", "/w", "/profile", "/deposit", "/dep", "/withdraw"
            }
            if cmd_head not in ALL_KNOWN_BOT_COMMANDS:
                # Silently ignore commands intended for other bots or group admins (/price, /ban, /buy, etc.)
                return

            bot_user = settings.BOT_USERNAME or "OrdinalLegacyEventBot"
            await send_telegram_message(
                chat_id,
                f"👉 Please use `{cmd_head}` in private chat with [@{bot_user}](https://t.me/{bot_user}) to avoid group spam."
            )
            return
    
    username = from_user.get("username", "")
    first_name = from_user.get("first_name", "Lampbearer")
    try:
        user = register_user_if_new(user_id, username, first_name)
    except Exception as e:
        print(f"[REGISTRATION ERROR]: {e}")
        user = {"gharana_id": 1, "points_total": 0, "tier_level": 0, "diya_wicks": 10, "joined_groups": 0}

    # Sudo gate: the high-risk commands (see SUDO_ONLY_COMMANDS) and "/vault set" need an owner, not just an admin.
    _cmd0 = (text.split() or [""])[0].split("@")[0].lower()
    if (_cmd0 in SUDO_ONLY_COMMANDS or (_cmd0 == "/vault" and len(text.split()) > 1 and text.split()[1].lower() == "set")) and is_admin(user_id) and not is_sudo(user_id):
        await send_telegram_message(chat_id, "👑 <b>Sudo only.</b> This command can change money, admins or the database, so only an owner can run it.")
        return

    # 1. Non-blocking background 6-hour automatic backup check & periodic referral reconciliation job
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(check_and_trigger_auto_backup())
        loop.run_in_executor(None, check_and_trigger_referral_reconciliation)
    except (RuntimeError, Exception):
        pass

    # 2. Early Referral Capture: process referral parameters immediately upon /start, /shagun or /bind
    # This ensures new players who click invite links have their referral recorded BEFORE any group gate!
    if text.startswith(("/start", "/shagun", "/bind")):
        parts = text.split()
        if len(parts) > 1:
            ref_payload = parts[1].strip()
            referrer_id = None
            if ref_payload.startswith(("shagun_", "squad_", "holiday_")):
                raw_id = ref_payload.split("_")[1]
                if raw_id.isdigit():
                    referrer_id = int(raw_id)
            elif ref_payload.startswith("ref_"):
                raw_id = ref_payload.replace("ref_", "")
                if raw_id.isdigit():
                    referrer_id = int(raw_id)
            elif ref_payload.isdigit():
                referrer_id = int(ref_payload)
            
            if referrer_id and referrer_id == user_id:
                await send_telegram_message(
                    chat_id,
                    "⚠️ *Self-Referral Detected*\nYou cannot refer yourself with your own Shagun link. Share your link with friends to earn points and bond companions!"
                )
                if not text.startswith("/start"):
                    return
            elif referrer_id and referrer_id != user_id:
                try:
                    ref_res = process_referral_claim(referrer_id, user_id)
                    print(f"[REFERRAL SUCCESS]: Player {user_id} successfully bound to referrer {referrer_id}")
                    raw_friend_tag = f"@{username}" if username else first_name
                    friend_tag = escape_md(raw_friend_tag)
                    ref_name = escape_md(ref_res.get("referrer_name", f"Player {referrer_id}"))
                    if ref_res.get("is_companion"):
                        await send_telegram_message(
                            referrer_id,
                            f"🤝 *New Diya Companion Bound!* 🎉\n\n"
                            f"Your friend *{friend_tag}* joined through your Shagun link and is now your permanent Diya Companion!\n"
                            f"• You earned: *+1 Hard Point*\n"
                            f"• You can now send each other free daily Diya Wicks!"
                        )
                        await send_telegram_message(
                            chat_id,
                            f"🤝 *Diya Companion Bond Formed!*\n\n"
                            f"You are now bonded with *{ref_name}* as Diya Companions!\n"
                            f"• Your inviter earned: *+1 Point*\n"
                            f"• You can now exchange free daily Diya Wicks via `/shagun`!"
                        )
                        await send_bot_log(f"🤝 *Companion Bound*: `{user_id}` ({raw_friend_tag}) bound with `{referrer_id}` (+1 Pt).")
                    else:
                        await send_telegram_message(
                            referrer_id,
                            f"🎁 *New Lampbearer Joined!* 🪔\n\n"
                            f"Your friend *{friend_tag}* joined through your link! (+1 Point added, total: {ref_res.get('referral_points_earned')}/{settings.MAX_REFERRAL_POINTS})."
                        )
                        await send_telegram_message(
                            chat_id,
                            f"🎁 *Shagun Invite Accepted!*\n\n"
                            f"You joined through *{ref_name}*'s Shagun invite link! +1 Point has been credited to their festival score."
                        )
                        await send_bot_log(f"🎁 *Referral Claimed*: `{user_id}` ({raw_friend_tag}) referred by `{referrer_id}` (+1 Pt).")
                    
                    if text.startswith(("/shagun", "/bind")):
                        return
                except Exception as e:
                    detail = getattr(e, "detail", str(e))
                    print(f"[REFERRAL CLAIM INFO]: {detail}")
                    await send_telegram_message(chat_id, f"ℹ️ *Referral Notice*: {detail}")
                    if text.startswith(("/shagun", "/bind")):
                        return

    # 2. Check for document upload with /restore
    caption = message.get("caption", "").strip()
    if doc and caption.startswith("/restore"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required to restore backups.")
            await send_bot_log(f"🚨 *Security Alert*: Non-admin `{user_id}` attempted to upload `/restore` file.")
            return

        file_id = doc.get("file_id")
        file_name = doc.get("file_name", "backup.json")
        try:
            get_file_url = f"https://api.telegram.org/bot{settings.BOT_TOKEN}/getFile?file_id={file_id}"
            async with httpx.AsyncClient(timeout=30.0) as client:
                res_info = await client.get(get_file_url)
                file_path = res_info.json().get("result", {}).get("file_path")
                if not file_path:
                    await send_telegram_message(chat_id, "❌ Could not retrieve file path from Telegram.")
                    return
                down_url = f"https://api.telegram.org/file/bot{settings.BOT_TOKEN}/{file_path}"
                file_resp = await client.get(down_url)
                backup_data = file_resp.json()

            res_restored = restore_from_backup_data(backup_data)
            success_msg = (
                f"✅ *Database Restored from File: {file_name}* 🎉\n\n"
                f"• Restored Players: *{res_restored['users_restored']}*\n"
                f"• Restored Referrals: *{res_restored['referrals_restored']}*\n"
                f"• Restored Game Runs: *{res_restored['games_restored']}*\n\n"
                f"All player scores, wicks, and community sparks are fully operational."
            )
            await send_telegram_message(chat_id, success_msg)
            await send_bot_log(f"🔄 *Database Restored*: Admin `{user_id}` restored `{file_name}` ({res_restored['users_restored']} players).")
            return
        except Exception as e:
            await send_telegram_message(chat_id, f"❌ *Restore Failed*: Invalid JSON or schema error: `{str(e)}`")
            return

    # Reset gate test command
    if text in ("/resetgate", "/testgate"):
        conn = get_db_connection()
        conn.execute("UPDATE users SET joined_groups = 0 WHERE telegram_id = ?", (user_id,))
        conn.close()
        await send_telegram_message(chat_id, "🔄 Group verification gate reset to 0! Send /start now to see the 3 group join buttons.")
        return

    # Public commands that anyone can run even before joining groups:
    allowed_unverified = (
        "/verify", "verify", "/help", "/commands", "/menu", "/tiers",
        "/status", "/mydata", "/profile", "/data", "/top", "/tops", "/topusers",
        "/gharanas", "/leaderboard", "/stats", "/shagun", "/bind",
        "/captcha", "/testcaptcha", "/verifyhuman", "/boost", "/gifts", "/gift",
        "/clash", "/gharanaclash"
    )

    # Mandatory 3 Group Links Gate before entering the game (Applies to all users unless admin or running info commands)
    cmd_head_check = text.split()[0].lower() if text else ""
    if not user.get("joined_groups", 0) and not is_admin(user_id) and cmd_head_check not in allowed_unverified and not text.startswith(("/bypassverify", "/admin")):
        if is_private:
            from app.festival_engine import get_festival_config
            fest_cfg = get_festival_config()
            safe_fname = escape_md(first_name)
            gate_text = (
                f"{fest_cfg['icon']} *Welcome to {escape_md(fest_cfg['name'])}, {safe_fname}!* {fest_cfg['icon']}\n\n"
                f"Before entering the arena, you must join our 3 official community groups:\n\n"
                f"1️⃣ {settings.GROUP_NAME_1}\n"
                f"2️⃣ {settings.GROUP_NAME_2}\n"
                f"3️⃣ {settings.GROUP_NAME_3}\n\n"
                f"👉 Tap each button below to join, then tap *Verify & Enter Arena*!"
            )
            gate_keyboard = {
                "inline_keyboard": [
                    [{"text": f"1. Join {settings.GROUP_NAME_1}", "url": settings.GROUP_LINK_1}],
                    [{"text": f"2. Join {settings.GROUP_NAME_2}", "url": settings.GROUP_LINK_2}],
                    [{"text": f"3. Join {settings.GROUP_NAME_3}", "url": settings.GROUP_LINK_3}],
                    [{"text": "Verify & Enter Arena", "callback_data": f"verify_groups:{user_id}"}]
                ]
            }
            await send_telegram_message(chat_id, gate_text, gate_keyboard)
        else:
            bot_user = settings.BOT_USERNAME or "OrdinalLegacyEventBot"
            await send_telegram_message(chat_id, f"👉 Please use `/start` in private chat with [@{bot_user}](https://t.me/{bot_user}) to verify and enter the festival arena.")
        return

    if text.startswith("/bypassverify"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        parts = text.split()
        target_uid = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else user_id
        conn = get_db_connection()
        conn.execute("UPDATE users SET joined_groups = 1 WHERE telegram_id = ?", (target_uid,))
        conn.close()
        await send_telegram_message(chat_id, f"✅ User `{target_uid}` manually verified! Send /start now.")
        return

    if text in ("/verify", "verify"):
        is_ok, unjoined = await verify_user_all_groups(user_id)
        if not is_ok:
            unjoined_items = "\n".join([f"• {html.escape(name)}" for name, link in unjoined])
            warn_text = (
                f"⚠️ <b>Verification Incomplete!</b>\n\n"
                f"We couldn't confirm your membership in:\n"
                f"{unjoined_items}\n\n"
                f"👉 Please join the group(s) above using the buttons below, then tap <b>Verify & Enter Arena</b> again!"
            )
            kb = {
                "inline_keyboard": [
                    [{"text": f"Join {name}", "url": link}] for name, link in unjoined
                ] + [[{"text": "Verify & Enter Arena", "callback_data": f"verify_groups:{user_id}"}]]
            }
            await send_telegram_message(chat_id, warn_text, kb)
            return

        conn = get_db_connection()
        with conn:
            conn.execute("UPDATE users SET joined_groups = 1 WHERE telegram_id = ?", (user_id,))
            u = conn.execute("SELECT * FROM users WHERE telegram_id = ?", (user_id,)).fetchone()
        conn.close()
        from app.festival_engine import render_welcome_for_current_festival
        welcome_text, keyboard = render_welcome_for_current_festival(dict(u), first_name, is_verified=True)
        await send_telegram_message(
            chat_id,
            f"✅ <b>Verification Confirmed!</b> 🎉\n\n" + welcome_text,
            keyboard
        )
        return
    
    if text.startswith("/start vote_"):
        await send_telegram_message(chat_id, "🏁 <b>The Vote Event has ended.</b>")
        return
        cand_raw = text.split("vote_", 1)[1].strip().split()[0]
        if cand_raw.isdigit():
            in_grp = await is_user_in_vote_group(user_id)
            if not in_grp:
                retry_url = f"https://t.me/{settings.BOT_USERNAME}?start=vote_{cand_raw}"
                await send_telegram_message(
                    chat_id,
                    f"⛔ <b>JOIN {VOTE_GROUP_HANDLE} FIRST TO VOTE!</b>\n\n"
                    f"Only members present in <b>{VOTE_GROUP_HANDLE}</b> who have started <b>@{settings.BOT_USERNAME}</b> can cast a valid vote.\n"
                    f"<i>Note: Leaving the group or blocking the bot automatically removes your vote.</i>",
                    {"inline_keyboard": [[{"text": f"👥 Join {VOTE_GROUP_HANDLE}", "url": "https://t.me/Ordinal_Legacy"}], [{"text": "✅ Joined — Cast My Vote", "url": retry_url}]]},
                )
                return
            try:
                from app.betting_engine import cast_event_vote
                v_res = cast_event_vote(user_id, int(cand_raw))
                await send_telegram_message(
                    chat_id,
                    f"✅ <b>VOTE CONFIRMED!</b> 🗳️\n\n"
                    f"You voted for <b>{html.escape(str(v_res['candidate_name']))}</b>!\n"
                    f"🏆 Total Votes Now: <b>{v_res['total_votes']}</b>\n\n"
                    f"Want to join the Showdown &amp; win Pearls/Tickets? Tap /showdown or /earn!",
                    {"inline_keyboard": [[{"text": "🏆 Join Showdown", "callback_data": "showdown:home"}, {"text": "🎁 Free Pearls", "callback_data": "bet_menu:all"}]]},
                )
                try:
                    await send_telegram_message(
                        int(cand_raw),
                        f"🗳️ <b>NEW VOTE!</b> <b>{html.escape(first_name)}</b> just voted for you in the Ordinal Grand Showdown! Total votes: <b>{v_res['total_votes']}</b>",
                    )
                except Exception:
                    pass
                try:
                    grp_id = get_system_setting("ordinal_legacy_group_chat_id", "") or VOTE_GROUP_HANDLE
                    await send_telegram_message(
                        grp_id,
                        f"🗳️ <b>NEW VOTE!</b> <b>{html.escape(first_name)}</b> voted for <b>{html.escape(str(v_res['candidate_name']))}</b>! (Total: <b>{v_res['total_votes']}</b> votes)",
                    )
                except Exception:
                    pass
            except Exception as e:
                await send_telegram_message(chat_id, f"⚠️ {getattr(e, 'detail', str(e))}")
            return

    if text.startswith("/start"):
        from app.betting_engine import get_user_wallet_summary
        w = get_user_wallet_summary(user_id)
        w["first_name"] = first_name
        webapp_url = settings.MINI_APP_URL.rstrip("/") + "/arena"
        safe_fname = html.escape(first_name or f"Player_{user_id}")
        welcome_text = (
            f"🎰 <b>Welcome to Ordinal Legacy — Bet Arena, {safe_fname}!</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"Stake your <b>🔮 Pearls</b> or <b>🎟 Tickets</b> across <b>13 live games</b> (new: Blackjack, Roulette with colour bets, Towers):\n"
            f"• ⚔️ <b>Player vs Player (PvP)</b>: Win <b>1.80x</b> of your wager\n"
            f"• 🤖 <b>Player vs House Bot</b>: pays up to <b>1.85x–1.9x</b> on most games, exact odds in /odds\n\n"
            f"💰 <b>Your Resource Vault</b>:\n"
            f"• 🔮 <b>Pearls</b>: <code>{w['pearls_balance']}</code> (Locked: {w['pearls_locked']})\n"
            f"• 🎟 <b>Tickets</b>: <code>{w['tickets_balance']}</code> (Locked: {w['tickets_locked']})\n\n"
            f"📥 <b>Deposit Account</b>: <code>{settings.DEPOSIT_ACCOUNT_ID}</code> ({settings.DEPOSIT_ACCOUNT_USERNAME})\n"
            f"⏸️ <b>Withdrawals</b>: {'Temporarily Paused' if w['withdrawals_paused'] else 'Open'}\n\n"
            f"🎮 <i>Tap below to open the Arena app or play right here in chat!</i>"
        )
        app_btn = {"text": "🎰 Open Arena app (13 games)", "web_app": {"url": webapp_url}} if is_private else {"text": "🎰 Open Arena app (13 games)", "url": f"https://t.me/{settings.BOT_USERNAME}?startapp=earn"}
        keyboard = {
            "inline_keyboard": [
                [{"text": "🎰 Play Live Games in Chat", "callback_data": "bet_menu:all"}],
                [app_btn],
                [
                    {"text": "📥 Deposit", "callback_data": f"cmd_deposit_info:{user_id}"},
                    {"text": "💰 Wallet", "callback_data": f"cmd_wallet:{user_id}"},
                    {"text": "👤 Profile", "callback_data": f"cmd_profile:{user_id}"}
                ],
                [
                    {"text": "📜 Official Rules & Payouts", "callback_data": f"cmd_bet_help:{user_id}"}
                ]
            ]
        }
        logo_bytes = get_live_logo_bytes()
        if logo_bytes:
            await send_telegram_animation(chat_id, logo_bytes, welcome_text, keyboard, filename="ordinal_arena_logo.gif")
        else:
            await send_telegram_message(chat_id, welcome_text, keyboard)
        return

    elif text in ("/bet", "/b", "/arena") or text.startswith(("/bet ", "/b ", "/arena ", "/wheel", "/crash", "/7up", "/dart", "/slots")) or (len(text.split()) >= 2 and text.split()[0].lower() in ("/dice", "/flip", "/coin", "/rps") and text.split()[1].lower() in ("p", "pearl", "pearls", "t", "ticket", "tickets", "pvp")):
        parts = text.split()
        if parts[0].lower() in ("/dice", "/flip", "/coin", "/rps", "/wheel", "/crash", "/7up", "/dart", "/slots"):
            _g_alias = "coinflip" if parts[0].lower() in ("/flip", "/coin") else parts[0].lower().lstrip("/")
            if len(parts) >= 2 and parts[1].lower() == "pvp":
                parts = ["/bet", "pvp", _g_alias] + parts[2:]
            else:
                parts = ["/bet", _g_alias] + parts[1:]
        res_alias = {"p": "pearls", "pearl": "pearls", "pearls": "pearls", "t": "tickets", "ticket": "tickets", "tickets": "tickets"}
        # Syntax:
        # 1) /bet pvp <game> <p|t> <amount> [choice]
        # 2) /bet <game> <p|t> <amount> [choice]
        if len(parts) >= 5 and parts[1].lower() == "pvp":
            g_id = parts[2].lower()
            res_t = res_alias.get(parts[3].lower(), parts[3].lower())
            try:
                amt = float(parts[4])
            except ValueError:
                await send_telegram_message(chat_id, "❌ Invalid amount. Example: `/b pvp dice p 10 h`")
                return
            extra = parts[5].lower() if len(parts) > 5 else ""
            choice_payload = {}
            if g_id in ("coinflip", "flip"): g_id = "coinflip"; choice_payload = {"choice": extra or "heads"}
            elif g_id == "dice": choice_payload = {"choice": extra or "high"}
            elif g_id == "rps": choice_payload = {"move": extra or "rock"}
            elif g_id == "crash": choice_payload = {"target": float(extra) if extra.replace('.','',1).isdigit() else 1.5}
            try:
                from app.betting_engine import create_pvp_wager
                res = create_pvp_wager(user_id, g_id, res_t, amt, choice_payload)
                icon = settings.SUPPORTED_RESOURCES[res_t]["icon"]
                kb = {
                    "inline_keyboard": [
                        [{"text": f"⚔️ ACCEPT {amt} {icon} (Win {res['potential_win']} {icon})", "callback_data": f"pvp_accept_bet:{res['match_id']}"}],
                        [{"text": "❌ Cancel & Refund", "callback_data": f"pvp_cancel_bet:{res['match_id']}:{user_id}"}]
                    ]
                }
                await send_telegram_message(
                    chat_id,
                    f"⚔️ <b>OPEN PVP WAGER ({res['match_id']})</b>\n"
                    f"• Host: <b>{html.escape(first_name)}</b>\n"
                    f"• Game: <b>{g_id.upper()}</b>\n"
                    f"• Stake: <b>{amt} {icon}</b> | Winner Takes: <b>{res['potential_win']} {icon} (1.80x)</b>\n\n"
                    f"<i>Tap below to accept this wager!</i>",
                    kb
                )
            except Exception as e:
                await send_telegram_message(chat_id, f"❌ {getattr(e, 'detail', str(e))}")
            return

        elif len(parts) >= 4 and parts[1].lower() in ("coinflip", "flip", "dice", "7up", "dart", "slots", "wheel", "crash", "rps", "roulette", "towers"):
            g_id = "coinflip" if parts[1].lower() == "flip" else parts[1].lower()
            res_t = res_alias.get(parts[2].lower(), parts[2].lower())
            if res_t not in ("pearls", "tickets"):
                await send_telegram_message(chat_id, "❌ Use <b>p</b> (Pearls) or <b>t</b> (Tickets). Example: <code>/dice p 100 h</code> · <code>/7up p 500 up</code> · <code>/dart p 100</code>")
                return
            try:
                from app.betting_engine import parse_bet_amount, get_user_wallet_summary
                _w_tmp = get_user_wallet_summary(user_id)
                _bal_tmp = _w_tmp["pearls_balance"] if res_t == "pearls" else _w_tmp["tickets_balance"]
                amt = parse_bet_amount(parts[3], _bal_tmp)
            except ValueError:
                await send_telegram_message(chat_id, "❌ Invalid amount. Tip: <code>100</code> · <code>1k</code> · <code>half</code> · <code>all</code>")
                return
            extra = parts[4].lower() if len(parts) > 4 else ""
            payload = {}
            if g_id == "coinflip":
                c_alias = {"h": "heads", "head": "heads", "heads": "heads", "t": "tails", "tail": "tails", "tails": "tails"}
                payload = {"choice": c_alias.get(extra, "heads")}
                choice_arg = payload["choice"]
            elif g_id == "dice":
                d_alias = {"h": "high", "high": "high", "l": "low", "low": "low", "o": "odd", "odd": "odd", "e": "even", "even": "even"}
                payload = {"choice": d_alias.get(extra, "high")}
                choice_arg = payload["choice"]
            elif g_id == "7up":
                s_alias = {"u": "up", "up": "up", "high": "up", "d": "down", "down": "down", "low": "down", "7": "7", "seven": "7"}
                payload = {"choice": s_alias.get(extra, "up")}
                choice_arg = payload["choice"]
            elif g_id == "rps":
                r_alias = {"r": "rock", "rock": "rock", "p": "paper", "paper": "paper", "s": "scissors", "scis": "scissors", "scissors": "scissors"}
                payload = {"move": r_alias.get(extra, "rock")}
                choice_arg = payload["move"]
            elif g_id == "crash":
                tgt = float(extra) if extra.replace(".", "", 1).isdigit() else 1.5
                payload = {"target": tgt}
                choice_arg = str(tgt)
            elif g_id == "roulette":
                payload = {"bet": extra or "red"}
                choice_arg = payload["bet"]
            elif g_id == "towers":
                payload = {"floors": int(extra) if extra.isdigit() else 1}
                choice_arg = str(payload["floors"])
            else:
                choice_arg = extra or "play"
            try:
                from app.betting_engine import play_instant_bot_bet
                if g_id == "dice":
                    live_val = await send_telegram_dice(chat_id, "🎲")
                    if live_val is not None:
                        payload["forced_roll"] = live_val
                elif g_id == "7up":
                    d1 = await send_telegram_dice(chat_id, "🎲")
                    d2 = await send_telegram_dice(chat_id, "🎲")
                    if d1 is not None and d2 is not None:
                        payload["forced_d1"] = d1
                        payload["forced_d2"] = d2
                elif g_id == "dart":
                    dv = await send_telegram_dice(chat_id, "🎯")
                    if dv is not None:
                        payload["forced_dart"] = dv
                elif g_id == "slots":
                    sv = await send_telegram_dice(chat_id, "🎰")
                    if sv is not None:
                        payload["forced_slot"] = sv
                res = play_instant_bot_bet(user_id, g_id, res_t, amt, payload)
                icon = settings.SUPPORTED_RESOURCES[res_t]["icon"]
                send_bot_log_sync(f"🤖 <b>[BOT BET]</b> Player <code>{user_id}</code> bet <b>{res['stake']} {icon}</b> on <b>{g_id}</b> ➔ Payout: <b>{res['payout']} {icon}</b> ({res['multiplier']}x)")
                won = res["payout"] > res["stake"]
                rep_kb = _build_post_bet_keyboard(user_id, g_id, res_t, res["stake"], choice_arg)
                out = res.get("outcome", {})
                detail_line, summary = _format_bet_outcome_lines(g_id, out, res, choice_arg)

                _status_hdr = '🎉 <b>YOU WON!</b>' if won else ('🤝 <b>DRAW REFUND</b>' if abs(res['payout'] - res['stake']) < 0.01 else ('⚡ <b>PARTIAL RETURN</b>' if res['payout'] > 0 else '💥 <b>HOUSE WON</b>'))
                caption = (
                    f"{_status_hdr} (<code>{g_id.upper()}</code>)\n"
                    f"• {detail_line}\n"
                    f"• Stake: <b>{res['stake']:g} {icon}</b> | Payout: <b>{res['payout']:g} {icon} ({res['multiplier']}x)</b>\n"
                    f"• 💰 New Balance: <b>{res['new_balance']:g} {icon}</b>"
                )
                await _clear_old_game_buttons(chat_id, user_id)
                try:
                    from app.banner_engine import generate_live_game_result_gif
                    gif = generate_live_game_result_gif(g_id, first_name, res_t, res["stake"], res["payout"], res["multiplier"], summary, out)
                    _sent = await send_telegram_animation(chat_id, gif, caption, rep_kb, filename=f"{g_id}_result.gif")
                    _register_active_game_msg(chat_id, user_id, _sent)
                except Exception:
                    _sent = await send_telegram_message(chat_id, caption, rep_kb)
                    _register_active_game_msg(chat_id, user_id, _sent)
            except Exception as e:
                await send_telegram_message(chat_id, f"❌ {getattr(e, 'detail', str(e))}")
            return

        games_kb = _build_bet_games_keyboard(user_id, is_private=is_private)
        hub_cap = (
            "🎰 <b>ORDINAL LEGACY BET ARENA — LIVE CASINO</b>\n\n"
            "Tap any game below for instant 1-tap play, or use quick commands (supports <code>1k</code>, <code>half</code>, <code>all</code>):\n"
            "• <code>/flip p 100 h</code> · <code>/dice p 100 h</code> · <code>/7up p 100 up</code>\n"
            "• <code>/dart p 100</code> · <code>/slots p 100</code> · <code>/crash p 100 1.5</code>\n"
            "• <code>/tip @user 100 p</code> · <code>/betlb</code> · <code>/profile</code>"
        )
        await _clear_old_game_buttons(chat_id, user_id)
        logo_bytes = get_live_logo_bytes()
        if logo_bytes:
            _sent = await send_telegram_animation(chat_id, logo_bytes, hub_cap, games_kb, filename="ordinal_arena_logo.gif")
            _register_active_game_msg(chat_id, user_id, _sent)
        else:
            _sent = await send_telegram_message(chat_id, hub_cap, games_kb)
            _register_active_game_msg(chat_id, user_id, _sent)
        return

    elif text in ("/wallet", "/balance", "/bal", "/w"):
        from app.betting_engine import get_user_wallet_summary
        w = get_user_wallet_summary(user_id)
        w["first_name"] = first_name
        webapp_url = settings.MINI_APP_URL.rstrip("/") + "/arena"
        w_text = (
            f"💰 <b>YOUR RESOURCE VAULT</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"• 🔮 <b>Pearls</b>: <code>{w['pearls_balance']}</code> (In Bets: {w['pearls_locked']})\n"
            f"• 🎟 <b>Tickets</b>: <code>{w['tickets_balance']}</code> (In Bets: {w['tickets_locked']})\n"
            f"• 🧪 <b>Enchants</b>: <code>{w.get('enchants_balance', 0)}</code> (one-way, /convert)\n"
            f"• 📥 <b>Total Deposited</b>: {w['total_pearls_deposited']} 🔮 | {w['total_tickets_deposited']} 🎟\n"
            f"• 🏆 <b>Total Won</b>: {w['total_pearls_won']} 🔮 | {w['total_tickets_won']} 🎟\n\n"
            f"🏦 <b>Deposit To</b>: <code>{settings.DEPOSIT_ACCOUNT_ID}</code> ({settings.DEPOSIT_ACCOUNT_USERNAME})\n"
            f"⏸️ <b>Withdrawals</b>: {'Temporarily Paused' if w['withdrawals_paused'] else 'Active'}"
        )
        v_btn = {"text": "🎰 Open Arena app", "web_app": {"url": webapp_url}} if is_private else {"text": "🎰 Open Arena app", "url": f"https://t.me/{settings.BOT_USERNAME}?startapp=vault"}
        kb = {"inline_keyboard": [[v_btn]]}
        await send_telegram_message(chat_id, w_text, kb)
        return

    elif text == "/profile":
        from app.betting_engine import get_user_wallet_summary, get_player_profile_stats
        from app.banner_engine import generate_profile_banner
        w = get_user_wallet_summary(user_id)
        w["first_name"] = first_name
        st = get_player_profile_stats(user_id)
        png = generate_profile_banner(w, st["played"], st["won"], stats=st)
        cap = _format_profile_caption(first_name, user_id, w, st)
        kb = {"inline_keyboard": [[{"text": "🎮 Games", "callback_data": "hub:games"}, {"text": "💰 Vault", "callback_data": "hub:wallet"}, {"text": "🏆 Top", "callback_data": "hub:leaderboard"}]]}
        await send_telegram_photo(chat_id, png, cap, kb)
        return

    elif text in ("/betlb", "/betleaderboard"):
        from app.betting_engine import get_bet_leaderboard_banner_rows
        from app.banner_engine import generate_leaderboard_banner
        lb_rows = get_bet_leaderboard_banner_rows(8)
        png = generate_leaderboard_banner(lb_rows)
        lines = ["🏆 <b>ORDINAL BET ARENA — TOP WINNERS</b>\n"]
        for i, r in enumerate(lb_rows, 1):
            medal = ["🥇", "🥈", "🥉"][i - 1] if i <= 3 else f"<b>#{i}</b>"
            lines.append(f"{medal} {html.escape(str(r['name']))} — <b>{r['score']:,.0f}</b> ({r['wins']}W)")
        if not lb_rows:
            lines.append("<i>No settled bets yet — play /bet to claim #1!</i>")
        kb = {"inline_keyboard": [[{"text": "🎮 Play Now", "callback_data": "hub:games"}, {"text": "👤 My Profile", "callback_data": "hub:profile"}]]}
        await send_telegram_photo(chat_id, png, "\n".join(lines), kb)
        return

    elif text in ("/earn", "/ads", "/free"):
        webapp_url = settings.MINI_APP_URL.rstrip("/") + "/arena"
        e_btn = (
            {"text": "🎬 Watch Ad & Earn Free Pearls", "web_app": {"url": webapp_url}}
            if is_private
            else {"text": "🎬 Watch Ad & Earn Free Pearls", "url": f"https://t.me/{settings.BOT_USERNAME}?startapp=earn"}
        )
        ref_link = f"https://t.me/{settings.BOT_USERNAME}?start=ref_{user_id}"
        await send_telegram_message(
            chat_id,
            f"🎁 <b>EARN FREE BET PACKS (WATCH ADS)</b>\n\n"
            f"• Watch <b>{settings.ADS_REQUIRED_PER_CLAIM} short ads (~30s each)</b> ➔ Unlock <b>+{settings.AD_REWARD_PEARLS:g} 🔮 Pearls</b> or <b>+{settings.AD_REWARD_TICKETS:g} 🎟 Tickets</b> (ready to bet!)\n"
            f"• Cooldown: <b>1 hour</b> between packs | Daily Cap: <b>{settings.AD_DAILY_LIMIT} packs/day</b>\n\n"
            f"🗳️ <b>VOTE EVENT LIVE (Only Top 3 Win Rewards!):</b>\n"
            f"• Run <code>/vote</code> for your personal vote link &amp; compete for <b>15,000 🔮 / 10,000 🔮 / 5,000 🔮</b>!\n"
            f"🔗 <code>{ref_link}</code>",
            {"inline_keyboard": [[e_btn], [{"text": "🎮 Back to Games", "callback_data": "bet_menu:all"}]]},
        )
        return

    elif text in ("/showdown", "/vote", "/event", "/votetop", "/cleanvotes"):
        await send_telegram_message(chat_id, "🏁 <b>The Vote Event has ended.</b>")
        return
        from app.betting_engine import get_showdown_user_summary
        sd = get_showdown_user_summary(user_id)
        vote_link = f"https://t.me/{settings.BOT_USERNAME}?start=vote_{user_id}"
        q_badge = "✅ QUALIFIED" if sd["qualified"] else f"{sd['votes']}/{sd['vote_qualify_min']} to qualify"
        await send_telegram_message(
            chat_id,
            f"🏆 <b>ORDINAL GRAND SHOWDOWN — VOTE EVENT</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🗳️ <b>Your Valid Votes:</b> <b>{sd['votes']}</b> ({q_badge})\n"
            f"🏅 <b>Only Top 3 Voted Win Rewards!</b>\n"
            f"• 🥇 Rank 1: <b>15,000 🔮 + 1,500 🎟</b>\n"
            f"• 🥈 Rank 2: <b>10,000 🔮 + 1,000 🎟</b>\n"
            f"• 🥉 Rank 3: <b>5,000 🔮 + 500 🎟</b>\n\n"
            f"🔗 <b>Your Personal Vote Link:</b>\n<code>{vote_link}</code>\n\n"
            f"<i>⚠️ Voters must start @{settings.BOT_USERNAME} and stay in {VOTE_GROUP_HANDLE}. Leaving the group or blocking the bot removes the vote automatically.</i>",
            {
                "inline_keyboard": [
                    [{"text": "🏆 Vote Leaderboard", "callback_data": "showdown:lb"}, {"text": "📜 Vote Rules", "callback_data": "showdown:rules"}],
                    [{"text": "🎮 Play Games", "callback_data": "bet_menu:all"}],
                ]
            },
        )
        return

    elif text == "/votetop":
        from app.betting_engine import get_showdown_leaderboards
        lbs = get_showdown_leaderboards(10)
        lines = ["🏆 <b>ORDINAL VOTE EVENT — LIVE TOP 10</b>", "<i>Only Top 3 (Min 25 Valid Votes) Win Rewards!</i>\n"]
        for i, r in enumerate(lbs["top_votes"], 1):
            nm = html.escape(str(r["first_name"] or r["username"] or r["telegram_id"]))
            m = ["🥇", "🥈", "🥉"][i - 1] if i <= 3 else f"<b>#{i}</b>"
            lines.append(f"{m} {nm} — <b>{r['votes']} votes</b>")
        if not lbs["top_votes"]:
            lines.append("<i>No votes yet — run /vote to get your personal vote link!</i>")
        await send_telegram_message(chat_id, "\n".join(lines), {"inline_keyboard": [[{"text": "🗳️ My Vote Link", "callback_data": "showdown:home"}, {"text": "📜 Vote Rules", "callback_data": "showdown:rules"}]]})
        return

    elif text == "/cleanvotes":
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ Admin privileges required.")
            return
        from app.betting_engine import get_all_event_votes, remove_voter_vote
        all_v = get_all_event_votes()
        removed_left = 0
        removed_blocked = 0
        for row in all_v:
            vid = int(row["voter_id"])
            if not await is_user_in_vote_group(vid):
                if remove_voter_vote(vid):
                    removed_left += 1
                continue
            if await has_user_blocked_bot(vid):
                if remove_voter_vote(vid):
                    removed_blocked += 1
        total_rem = removed_left + removed_blocked
        await send_telegram_message(
            chat_id,
            f"🧹 <b>VOTE AUDIT COMPLETE</b>\n"
            f"• Total Votes Checked: <b>{len(all_v)}</b>\n"
            f"• Removed (Left {VOTE_GROUP_HANDLE}): <b>{removed_left}</b>\n"
            f"• Removed (Blocked Bot): <b>{removed_blocked}</b>\n"
            f"• ✅ Valid Remaining Votes: <b>{max(0, len(all_v) - total_rem)}</b>",
        )
        return

    elif text.startswith("/tip"):
        parts = text.split()
        res_alias = {"p": "pearls", "pearl": "pearls", "pearls": "pearls", "t": "tickets", "ticket": "tickets", "tickets": "tickets"}
        reply_user = message.get("reply_to_message", {}).get("from")
        target_id = None
        target_name = None
        amt_str = None
        res_t = "pearls"
        if reply_user and not reply_user.get("is_bot") and len(parts) >= 2:
            target_id = reply_user.get("id")
            target_name = reply_user.get("first_name", "Player")
            if parts[1].lower() in res_alias and len(parts) >= 3:
                res_t = res_alias[parts[1].lower()]
                amt_str = parts[2]
            else:
                amt_str = parts[1]
                if len(parts) >= 3 and parts[2].lower() in res_alias:
                    res_t = res_alias[parts[2].lower()]
        elif len(parts) >= 3:
            target_arg = parts[1].lstrip("@")
            conn = get_db_connection()
            if target_arg.isdigit():
                row = conn.execute("SELECT telegram_id, first_name FROM users WHERE telegram_id = ?", (int(target_arg),)).fetchone()
            else:
                row = conn.execute("SELECT telegram_id, first_name FROM users WHERE LOWER(username) = LOWER(?)", (target_arg,)).fetchone()
            conn.close()
            if row:
                target_id = row["telegram_id"]
                target_name = row["first_name"] or target_arg
            if parts[2].lower() in res_alias and len(parts) >= 4:
                res_t = res_alias[parts[2].lower()]
                amt_str = parts[3]
            else:
                amt_str = parts[2]
                if len(parts) >= 4 and parts[3].lower() in res_alias:
                    res_t = res_alias[parts[3].lower()]
        if not target_id or not amt_str:
            await send_telegram_message(
                chat_id,
                "💸 <b>TIP A PLAYER</b>\n\n"
                "• Reply to a player: <code>/tip 100 p</code> or <code>/tip 50 t</code>\n"
                "• Or by username: <code>/tip @username 100 p</code>"
            )
            return
        try:
            from app.betting_engine import parse_bet_amount, get_user_wallet_summary, transfer_player_tip
            _w_tmp = get_user_wallet_summary(user_id)
            _bal_tmp = _w_tmp["pearls_balance"] if res_t == "pearls" else _w_tmp["tickets_balance"]
            amt = parse_bet_amount(amt_str, _bal_tmp)
            t_res = transfer_player_tip(user_id, target_id, res_t, amt)
            icon = settings.SUPPORTED_RESOURCES[res_t]["icon"]
            await send_telegram_message(
                chat_id,
                f"💸 <b>TIP SENT!</b> (<code>{t_res['tip_id']}</code>)\n"
                f"• <b>{html.escape(first_name)}</b> tipped <b>{t_res['amount']:g} {icon}</b> to <b>{html.escape(str(target_name))}</b>!\n"
                f"• Your New Balance: <b>{t_res['sender_balance']:g} {icon}</b>"
            )
        except Exception as e:
            await send_telegram_message(chat_id, f"❌ {getattr(e, 'detail', str(e))}")
        return

    elif text.startswith(("/deposit", "/dep")):
        await send_telegram_message(chat_id, "🎮 <b>Free-Play Mode is active!</b>\n\nDeposits are disabled—all 13 games and multiplayer PvP are free to play for fun. Use /earn anytime for free chips!")
        return

    elif text.startswith("/withdraw"):
        await send_telegram_message(chat_id, "🎮 <b>Free-Play Mode is active!</b>\n\nWithdrawals are disabled—all games and multiplayer PvP are for fun.")
        return

    elif text.startswith("/_disabled_deposit"):
        parts = text.split(maxsplit=3)
        res_alias = {"p": "pearls", "pearl": "pearls", "pearls": "pearls", "t": "tickets", "ticket": "tickets", "tickets": "tickets"}
        if len(parts) >= 3:
            res_arg = res_alias.get(parts[1].strip().lower(), parts[1].strip().lower())
            amt_str = parts[2].strip()
            note_arg = parts[3].strip() if len(parts) > 3 else ""
            if res_arg not in ("pearls", "tickets"):
                await send_telegram_message(chat_id, "❌ Invalid resource. Use `/dep p 500` (Pearls) or `/dep t 100` (Tickets).")
                return
            try:
                amt = float(amt_str)
                from app.betting_engine import create_deposit_request
                res = create_deposit_request(user_id, res_arg, amt, note_arg)
                res_icon = settings.SUPPORTED_RESOURCES[res_arg]["icon"]
                await send_telegram_message(chat_id, f"✅ {res['message']}")
                admin_alert = (
                    f"📥 <b>NEW DEPOSIT CLAIM ({res['deposit_id']})</b>\n\n"
                    f"👤 Player: <b>{html.escape(first_name)}</b> (<code>{user_id}</code>)\n"
                    f"💎 Resource: <b>{res_icon} {amt} {res_arg.title()}</b>\n"
                    f"🏦 Target: <code>{settings.DEPOSIT_ACCOUNT_ID}</code> ({settings.DEPOSIT_ACCOUNT_USERNAME})\n"
                    f"📝 Note: <code>{html.escape(note_arg or 'None')}</code>"
                )
                akb = {"inline_keyboard": [[{"text": f"✅ Approve +{amt} {res_icon}", "callback_data": f"dep_approve:{res['deposit_id']}"}, {"text": "❌ Reject", "callback_data": f"dep_reject:{res['deposit_id']}"}]]}
                for adm in get_all_admin_ids():
                    await send_telegram_message(adm, admin_alert, akb)
                return
            except Exception as e:
                await send_telegram_message(chat_id, f"❌ Error: {e}")
                return

        dep_msg = (
            f"📥 <b>DEPOSIT RESOURCES TO PLAY</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"1️⃣ Send <b>🔮 Pearls</b> or <b>🎟 Tickets</b> to our official Deposit Account:\n"
            f"• 🆔 Account ID: <code>{settings.DEPOSIT_ACCOUNT_ID}</code>\n"
            f"• 👤 Username: {settings.DEPOSIT_ACCOUNT_USERNAME}\n\n"
            f"2️⃣ Submit your deposit claim either in the Mini-App Vault or by typing:\n"
            f"<code>/deposit pearls 500 your_username</code>\n"
            f"<code>/deposit tickets 100 your_username</code>\n\n"
            f"<i>Admins verify & credit your Vault balance shortly after receipt!</i>"
        )
        webapp_url = settings.MINI_APP_URL.rstrip("/") + "/arena"
        d_btn = {"text": "📥 Open Vault in Mini-App", "web_app": {"url": webapp_url}} if is_private else {"text": "📥 Open Vault in Mini-App", "url": f"https://t.me/{settings.BOT_USERNAME}?startapp=vault"}
        await send_telegram_message(chat_id, dep_msg, {"inline_keyboard": [[d_btn]]})
        return

    elif text == "/withdraw" or text.startswith("/withdraw "):
        from app.database import is_withdrawals_paused
        if is_withdrawals_paused():
            await send_telegram_message(
                chat_id,
                "⏸️ <b>Withdrawals Temporarily Paused</b>\n\n"
                "Withdrawals are paused temporarily while Arena liquidity pools scale. "
                "Deposits (to <code>8687313323</code> / @OrdinaL_Finance) and all 10 Live Betting games remain active, "
                "and your winnings are permanently recorded in your Vault ledger."
            )
        else:
            parts = text.split()
            if len(parts) < 3:
                await send_telegram_message(
                    chat_id,
                    f"💸 <b>Withdraw Resources ({settings.WITHDRAW_TAX_PERCENT:g}% Tax)</b>\n"
                    f"Usage: <code>/withdraw p 1000</code> or <code>/withdraw t 500</code>\n"
                    f"Min: <code>500 🔮</code> | <code>250 🎟</code>"
                )
                return
            r_arg = "pearls" if parts[1].lower().startswith("p") else ("tickets" if parts[1].lower().startswith("t") else "")
            if not r_arg:
                await send_telegram_message(chat_id, "❌ Resource must be <b>p</b> (pearls) or <b>t</b> (tickets).")
                return
            try:
                amt = round(float(parts[2]), 2)
            except ValueError:
                await send_telegram_message(chat_id, "❌ Invalid amount.")
                return
            _g = get_db_connection()
            try:
                from app.watch import is_frozen as _isf
                from app import risk as _risk
                if _isf(_g, user_id):
                    await send_telegram_message(chat_id, "🧊 Your account is paused for a security check. Contact an admin.")
                    return
                _okw, _why = _risk.withdrawals_open(_g, r_arg)
                if not _okw:
                    await send_telegram_message(chat_id, f"⏸️ {_why}")
                    return
            finally:
                _g.close()
            min_w = 500.0 if r_arg == "pearls" else 250.0
            if amt < min_w:
                await send_telegram_message(chat_id, f"❌ Minimum withdrawal is <b>{min_w:g}</b> {r_arg}.")
                return
            col = "pearls_balance" if r_arg == "pearls" else "tickets_balance"
            icon = settings.SUPPORTED_RESOURCES[r_arg]["icon"]
            conn = get_db_connection()
            cur = conn.execute(f"UPDATE resource_wallets SET {col} = {col} - ? WHERE telegram_id = ? AND {col} >= ?", (amt, user_id, amt))
            if cur.rowcount == 0:
                conn.close()
                await send_telegram_message(chat_id, f"❌ Insufficient <b>{r_arg}</b> balance in your Vault.")
                return
            new_bal = conn.execute(f"SELECT {col} FROM resource_wallets WHERE telegram_id = ?", (user_id,)).fetchone()[0]
            tax = round(amt * (settings.WITHDRAW_TAX_PERCENT / 100.0), 2)
            net_amt = round(amt - tax, 2)
            conn.execute(
                "INSERT INTO wallet_ledger (telegram_id, resource_type, amount, balance_after, tx_type, ref_id, note) VALUES (?, ?, ?, ?, 'withdraw', ?, ?)",
                (user_id, r_arg, -amt, new_bal, f"wd_{user_id}_{int(time.time())}", f"Withdrawal (-{tax:g} tax, net {net_amt:g})"),
            )
            conn.commit()
            conn.close()
            await send_telegram_message(
                chat_id,
                f"✅ <b>Withdrawal Submitted!</b>\n"
                f"• Debited: <b>{amt:g} {icon}</b>\n"
                f"• Tax ({settings.WITHDRAW_TAX_PERCENT:g}%): <b>{tax:g} {icon}</b>\n"
                f"• 💰 <b>Net Payout: {net_amt:g} {icon}</b>\n"
                f"• Remaining Vault: <b>{new_bal:g} {icon}</b>\n\n"
                f"🏦 {settings.DEPOSIT_ACCOUNT_USERNAME} will settle your net payout."
            )
            send_bot_log_sync(f"💸 <b>[WITHDRAWAL]</b> Player <code>{user_id}</code> ({html.escape(first_name)}) | Debited: <b>{amt:g} {icon}</b> | Tax: <b>{tax:g} {icon}</b> | Net Payout: <b>{net_amt:g} {icon}</b>")
        return

    elif (text.split() or [""])[0].split("@")[0] == "/balances":
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ Admin privileges required.")
            return
        if chat_id != user_id:
            await send_telegram_message(chat_id, "🔒 Open me in a private chat to see balances.")
            return
        conn = get_db_connection()
        try:
            try:
                from app import enchant as _enc
                _enc.ensure_column(conn)
            except Exception:
                pass
            rows = conn.execute(
                "SELECT w.telegram_id, u.first_name, u.username, w.pearls_balance, w.tickets_balance, COALESCE(w.enchants_balance, 0) AS enchants "
                "FROM resource_wallets w LEFT JOIN users u ON u.telegram_id = w.telegram_id "
                "WHERE (w.pearls_balance > 0 OR w.tickets_balance > 0 OR COALESCE(w.enchants_balance, 0) > 0) "
                "ORDER BY w.pearls_balance DESC"
            ).fetchall()
        finally:
            conn.close()
        if not rows:
            await send_telegram_message(chat_id, "💰 No non-zero user balances.")
            return
        tot_p = tot_t = tot_e = 0.0
        chunk = ["💰 <b>ALL NON-ZERO USER BALANCES</b>\n"]
        size = 0
        for r in rows:
            p, t, e = float(r["pearls_balance"] or 0), float(r["tickets_balance"] or 0), float(r["enchants"] or 0)
            tot_p += p; tot_t += t; tot_e += e
            uname = f"@{r['username']}" if r["username"] else html.escape(str(r["first_name"] or r["telegram_id"]))
            line = f"• <code>{r['telegram_id']}</code> ({uname}): <b>{p:g} 🔮</b> | <b>{t:g} 🎟</b>" + (f" | <b>{e:g} 🧪</b>" if e else "")
            if size + len(line) > 3500:
                await send_telegram_message(chat_id, "\n".join(chunk)); chunk, size = [], 0
            chunk.append(line); size += len(line) + 1
        chunk.append(f"\n<b>Total:</b> {tot_p:g} 🔮 | {tot_t:g} 🎟 | {tot_e:g} 🧪  ({len(rows)} players)")
        await send_telegram_message(chat_id, "\n".join(chunk))
        return

    elif text in ("/promoter", "/promo"):
        promo_link = f"https://t.me/{settings.BOT_USERNAME}?start=squad_{user_id}"
        conn = get_db_connection()
        total_refs = conn.execute(
            "SELECT COUNT(*) as c FROM referrals WHERE referrer_id = ? AND referred_id NOT IN (SELECT voter_id FROM event_votes)",
            (user_id,),
        ).fetchone()["c"]
        qual_refs = conn.execute(
            "SELECT COUNT(*) as c FROM referrals r WHERE r.referrer_id = ? "
            "AND r.referred_id NOT IN (SELECT voter_id FROM event_votes) "
            "AND (SELECT COUNT(*) FROM bet_matches b WHERE b.p1_id = r.referred_id AND b.status = 'finished') >= 5",
            (user_id,),
        ).fetchone()["c"]
        conn.close()
        badge = "✅ QUALIFIED (10 Enchants!)" if qual_refs >= 20 else f"{qual_refs} / 20 to qualify"
        await send_telegram_message(
            chat_id,
            f"🌟 <b>PROMOTER TRACKER</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"• 👥 <b>Eligible Invites</b> (non-voters): <b>{total_refs}</b>\n"
            f"• ✅ <b>Qualified Invites</b> (5+ bets): <b>{badge}</b>\n\n"
            f"🔗 <b>Your Promoter Link:</b>\n<code>{promo_link}</code>\n\n"
            f"<i>Note: Already-voted participants cannot count in your invited list. Top 3 vote winners are excluded from the 10 Enchant promoter bonus.</i>"
        )
        return

    elif (text.split() or [""])[0].split("@")[0] == "/vault":
        # Players: use /wallet for your own balance. /vault is the admin deposit tracker (private chat only).
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ Admin privileges required. Use /wallet for your own balance.")
            return
        if chat_id != user_id:
            await send_telegram_message(chat_id, "🔒 Open me in a private chat to see the vault.")
            return
        from app import vault as _vault
        _parts = text.split()
        _sub = _parts[1].lower() if len(_parts) > 1 else "summary"
        try:
            if _sub in ("recent", "last"):
                _n = int(_parts[2]) if len(_parts) > 2 and _parts[2].isdigit() else 15
                await send_telegram_message(chat_id, _vault.format_recent_text(_vault.get_recent_deposits(_n), f"🕒 <b>LAST {min(_n, 200)} DEPOSITS</b>"))
            elif _sub == "top":
                await send_telegram_message(chat_id, _vault.format_top_text(_vault.get_top_depositors(10)))
            elif _sub == "user" and len(_parts) > 2 and _parts[2].lstrip("-").isdigit():
                _uid = int(_parts[2])
                await send_telegram_message(chat_id, _vault.format_recent_text(_vault.get_recent_deposits(25, _uid), f"👤 <b>DEPOSITS BY</b> <code>{_uid}</code>"))
            elif _sub == "set" and len(_parts) > 3 and _parts[2].lower()[:1] in ("p", "t") and _parts[3].replace(".", "", 1).isdigit():
                from app.database import set_system_setting as _sss
                from app import risk as _risk
                _res = "pearls" if _parts[2].lower().startswith("p") else "tickets"
                _c2 = get_db_connection()
                try:
                    _lid = _c2.execute("SELECT COALESCE(MAX(id),0) FROM wallet_ledger").fetchone()[0]
                finally:
                    _c2.close()
                _sss(f"holdings_{_res}", str(float(_parts[3])))
                _sss(f"holdings_{_res}_lid", str(int(_lid)))
                _risk.clear_cache()
                await send_telegram_message(chat_id, f"✅ Vault anchor set: real {_res} in the deposit account = <b>{float(_parts[3]):g}</b>. New deposits and withdrawals are added automatically. Check <code>/vault</code>.")
            elif _sub == "csv":
                await send_telegram_document(chat_id, _vault.deposits_csv(), "vault_deposits.csv", "📄 Every deposit, admin credit and withdrawal (UTC).")
            else:
                await send_telegram_message(chat_id, _vault.format_vault_text(_vault.get_vault_report()))
        except Exception as _e:
            await send_telegram_message(chat_id, f"❌ Vault error: {html.escape(str(_e))[:300]}")
        return

    elif (text.split() or [""])[0].split("@")[0] == "/watch":
        # Fairness watch (admin, private chat): who wins more than the odds allow.
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ Admin privileges required.")
            return
        if chat_id != user_id:
            await send_telegram_message(chat_id, "🔒 Open me in a private chat for /watch.")
            return
        from app import watch as _watch
        _p = text.split()
        _sub = _p[1].lower() if len(_p) > 1 else "top"
        _conn = get_db_connection()
        try:
            if _sub in ("clear", "restrict") and len(_p) > 2 and _p[2].lstrip("-").isdigit():
                _t = int(_p[2])
                if _sub == "clear":
                    with _conn:
                        _ok = _watch.clear_flag(_conn, _t)
                    await send_telegram_message(chat_id, f"✅ Limit removed for <code>{_t}</code>." if _ok else "ℹ️ That player had no active limit.")
                else:
                    with _conn:
                        _watch.set_flag(_conn, _t, 0.0, f"manual by admin {user_id}", kind="manual")
                    await send_telegram_message(chat_id, f"🛑 <code>{_t}</code> is now limited to the minimum bet. Undo: <code>/watch clear {_t}</code>")
            else:
                _days = 7
                _lines = ["🕵️ <b>FAIRNESS WATCH</b> (last 7 days)", "z = how many standard deviations above what the odds predict. Luck alone rarely passes 3; 4.5+ is restricted automatically.", ""]
                _only = int(_p[2]) if _sub == "user" and len(_p) > 2 and _p[2].lstrip("-").isdigit() else 0
                for _res in ("pearls", "tickets"):
                    _rows = _watch.analyze(_conn, _res, _days, min_bets=(1 if _only else _watch.MIN_BETS_WATCH), only_user=_only)
                    _show = _rows[:8] if _only == 0 else _rows
                    _lines.append(f"<b>{_res.upper()}</b>" + ("" if _show else ": no players with enough bets yet"))
                    for _r in _show:
                        _lines.append(f"• <code>{_r['telegram_id']}</code> {html.escape(str(_r['name']))[:18]}: {_r['bets']} bets, RTP {_r['rtp']}%, z <b>{_r['z']}</b>, big-bet z {_r['z_high']} ({_r['high_bets']} bets), profit {_r['profit']:g} → <b>{_watch.verdict(_r)}</b>")
                for _res in ("pearls", "tickets"):
                    for _k in _watch.skill_winners(_conn, _res, _days):
                        _lines.append(f"🧠 <code>{_k['telegram_id']}</code> {html.escape(str(_k['name']))[:18]} wins {_k['win_rate']}% of {_k['games']} {_k['game']} games ({_res}) vs AI, profit {_k['profit']:g}: possible solver bot")
                _fl = _watch.list_flags(_conn)
                if _fl:
                    _lines.append("\n🛑 <b>Limited now</b>: " + ", ".join(f"<code>{f['telegram_id']}</code>" for f in _fl) + "\nClear: <code>/watch clear ID</code>")
                _lines.append("\n<code>/watch user ID</code> · <code>/watch restrict ID</code> · <code>/watch clear ID</code>")
                await send_telegram_message(chat_id, "\n".join(_lines))
        except Exception as _e:
            await send_telegram_message(chat_id, f"❌ Watch error: {html.escape(str(_e))[:300]}")
        finally:
            _conn.close()
        return

    elif (text.split() or [""])[0].split("@")[0].lower() in ("/casino", "/blackjack", "/21", "/roulette", "/towers", "/mines", "/hilo"):
        _p = text.split()
        _first = _p[0].split("@")[0].lower()
        _g = {"/casino": "all", "/blackjack": "blackjack", "/21": "blackjack", "/roulette": "roulette", "/towers": "towers", "/mines": "mines", "/hilo": "hilo"}[_first]
        _chat_obj = {"id": chat_id, "type": "private" if is_private else "group"}
        _BUTTON_CLICK_COOLDOWN.pop(user_id, None)   # typed commands are not button taps: never debounce them
        if _first in ("/roulette", "/towers") and len(_p) >= 4 and _p[1].lower()[:1] in ("p", "t") and _p[2].replace(".", "", 1).isdigit():
            # direct play: /roulette p 100 red   |   /roulette p 100 17   |   /towers p 100 3
            _r = "p" if _p[1].lower().startswith("p") else "t"
            await handle_bot_callback_query({"id": None, "from": from_user, "message": {"chat": _chat_obj, "message_id": 0}, "data": f"bet_repeat:{user_id}:{_g}:{_r}:{_p[2]}:{_p[3].lower()}"})
        elif _g == "all":
            _base = settings.MINI_APP_URL.rstrip("/") + "/arena"
            _kb = _build_bet_games_keyboard(user_id, is_private=is_private)
            await send_telegram_message(chat_id, "🎰 <b>ORDINAL ARENA</b>\nBlackjack, roulette with colour bets, dice, crash, mines and more. Tap a game, or open the full Arena app.", _kb)
        else:
            await handle_bot_callback_query({"id": None, "from": from_user, "message": {"chat": _chat_obj, "message_id": 0}, "data": f"bet_menu:{_g}"})
        return

    elif (text.split() or [""])[0].split("@")[0].lower() == "/convert":
        from app import enchant as _enc
        _p = text.split()
        if len(_p) < 3 or _p[1].lower()[:1] not in ("p", "t") or not _p[2].replace(".", "", 1).isdigit():
            _w = get_db_connection()
            try:
                _row = _w.execute("SELECT pearls_balance, tickets_balance FROM resource_wallets WHERE telegram_id = ?", (user_id,)).fetchone()
                _eb = _enc.get_balance(_w, user_id)
            finally:
                _w.close()
            await send_telegram_message(chat_id,
                "🧪 <b>ENCHANT CONVERTER</b> (one way, cannot be reversed)\n"
                f"• 🔮 <b>{_enc.RATES['pearls']}</b> pearls = 1 🧪 enchant\n• 🎟 <b>{_enc.RATES['tickets']}</b> tickets = 1 🧪 enchant\n\n"
                f"Your wallet: 🔮 {(_row['pearls_balance'] if _row else 0):g} · 🎟 {(_row['tickets_balance'] if _row else 0):g} · 🧪 {_eb:g}\n\n"
                "Example: <code>/convert p 800</code> → 10 🧪   |   <code>/convert t 400</code> → 10 🧪")
            return
        _r = "pearls" if _p[1].lower().startswith("p") else "tickets"
        _amt = float(_p[2])
        try:
            _pv = _enc.preview(_r, _amt)
        except Exception as _e:
            await send_telegram_message(chat_id, f"❌ {getattr(_e, 'detail', str(_e))}")
            return
        if _pv["enchants"] < 1:
            await send_telegram_message(chat_id, f"❌ You need at least {_pv['rate']} {_r} for 1 🧪.")
            return
        await send_telegram_message(chat_id,
            f"🧪 <b>Confirm conversion</b>\n{_pv['cost']:g} {_enc.ICON[_r]} → <b>{_pv['enchants']} 🧪</b> enchants\n⚠️ This is <b>one-way</b>: enchants cannot be turned back.",
            {"inline_keyboard": [[{"text": f"✅ Convert {_pv['cost']:g} {_enc.ICON[_r]}", "callback_data": f"cnv_ok:{_r[0]}:{int(_pv['cost'])}"}, {"text": "Cancel", "callback_data": "noop"}]]})
        return

    elif (text.split() or [""])[0].split("@")[0].lower() in ("/freeze", "/unfreeze", "/trace", "/clawback"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ Admin privileges required.")
            return
        if chat_id != user_id:
            await send_telegram_message(chat_id, "🔒 Use this in a private chat with me.")
            return
        from app import forensics as _fx, watch as _watch
        _p = text.split()
        _cmd = _p[0].split("@")[0].lower()
        if len(_p) < 2 or not _p[1].lstrip("-").isdigit():
            await send_telegram_message(chat_id, f"Usage: <code>{_cmd} ID</code>" + (" (ID = ledger number shown by /trace)" if _cmd == "/clawback" else " (ID = player Telegram id)"))
            return
        _n = int(_p[1])
        _c = get_db_connection()
        try:
            if _cmd == "/trace":
                await send_telegram_message(chat_id, _fx.format_trace(_fx.trace_user(_c, _n)))
            elif _cmd == "/freeze":
                with _c:
                    _watch.set_flag(_c, _n, 0.0, f"freeze by admin {user_id}", kind="freeze")
                await send_telegram_message(chat_id, f"🧊 <code>{_n}</code> is frozen: no bets, tips, conversions or withdrawals. Undo: <code>/unfreeze {_n}</code>")
            elif _cmd == "/unfreeze":
                with _c:
                    _ok = _watch.clear_flag(_c, _n)
                await send_telegram_message(chat_id, f"✅ <code>{_n}</code> unfrozen." if _ok else "ℹ️ That player was not frozen.")
            else:
                with _c:
                    _r = _fx.clawback(_c, _n, user_id)
                await send_telegram_message(chat_id, f"↩️ Reversed ledger <code>#{_n}</code>: took back <b>{_r['taken_back']:g}</b> {_r['resource']} from <code>{_r['uid']}</code> (credit was {_r['credit']:g}, shortfall {_r['shortfall']:g}). New balance {_r['new_balance']:g}.")
        except Exception as _e:
            await send_telegram_message(chat_id, f"❌ {html.escape(str(getattr(_e, 'detail', _e)))[:300]}")
        finally:
            _c.close()
        return

    elif (text.split() or [""])[0].split("@")[0] == "/odds":
        from app.transparency import format_odds_text
        await send_telegram_message(chat_id, format_odds_text())
        return

    elif text.startswith("/credit"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ Admin privileges required.")
            return
        parts = text.split()
        if len(parts) < 4:
            await send_telegram_message(chat_id, "Usage: `/credit <telegram_id> <pearls|tickets> <amount>`")
            return
        try:
            t_uid = int(parts[1])
            r_type = parts[2].lower()
            amt = float(parts[3])
            from app.betting_engine import admin_credit_user_resource
            res = admin_credit_user_resource(t_uid, r_type, amt, user_id, "Admin Direct Credit")
            icon = settings.SUPPORTED_RESOURCES[r_type]["icon"]
            await send_telegram_message(chat_id, f"✅ Credited <b>{amt} {icon} {r_type}</b> to <code>{t_uid}</code>. New balance: <code>{res['new_balance']} {icon}</code>")
            try:
                await send_telegram_message(t_uid, f"🎉 <b>Vault Credited!</b>\nAn admin verified your deposit: <b>+{amt} {icon} {r_type.title()}</b> added to your Bet Arena Vault!")
            except Exception:
                pass
        except Exception as e:
            await send_telegram_message(chat_id, f"❌ {getattr(e, 'detail', e)}")
        return

    elif text.startswith(("/approve", "/reject")):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ Admin privileges required.")
            return
        parts = text.split()
        if len(parts) < 2:
            await send_telegram_message(chat_id, "Usage: `/approve <DEP-XXXX>` or `/reject <DEP-XXXX>`")
            return
        dep_id = parts[1].strip().upper()
        approve = text.startswith("/approve")
        try:
            from app.betting_engine import process_deposit_request
            res = process_deposit_request(dep_id, user_id, approve)
            icon = settings.SUPPORTED_RESOURCES[res["resource_type"]]["icon"]
            if approve:
                await send_telegram_message(chat_id, f"✅ Approved <b>{dep_id}</b>: +{res['amount']} {icon} credited to <code>{res['telegram_id']}</code> (Bal: {res['new_balance']}).")
                try:
                    await send_telegram_message(res["telegram_id"], f"✅ <b>Deposit {dep_id} Approved!</b>\n+{res['amount']} {icon} credited to your Vault! Balance: <code>{res['new_balance']} {icon}</code>")
                except Exception:
                    pass
            else:
                await send_telegram_message(chat_id, f"❌ Rejected deposit <b>{dep_id}</b>.")
        except Exception as e:
            await send_telegram_message(chat_id, f"❌ Error: {e}")
        return

    elif text == "/housestats":
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ Admin privileges required.")
            return
        from app.betting_engine import get_house_treasury_stats
        s = get_house_treasury_stats()
        msg = (
            f"🏦 <b>HOUSE TREASURY & RISK REPORT</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"• 🔮 <b>Pearls Reserve</b>: <code>{s['pearls_reserve']}</code>\n"
            f"   └ PvP 10% Rake: +{s['pearls_rake_earned']} | Bot Net P/L: {s['pearls_bot_net']}\n"
            f"• 🎟 <b>Tickets Reserve</b>: <code>{s['tickets_reserve']}</code>\n"
            f"   └ PvP 10% Rake: +{s['tickets_rake_earned']} | Bot Net P/L: {s['tickets_bot_net']}\n\n"
            f"• 📥 Pending Deposits: <b>{s['pending_deposits_count']}</b>\n"
            f"• ⚔️ Active Wagers: <b>{s['active_wagers_count']}</b> | Finished: <b>{s['finished_wagers_count']}</b>\n"
            f"• 🏦 Deposit Target: <code>{s['deposit_account_id']}</code> ({s['deposit_account_username']})\n"
            f"• ⏸️ Withdrawals Paused: <b>{s['withdrawals_paused']}</b>"
        )
        await send_telegram_message(chat_id, msg)
        return

    elif text.startswith("/setwithdraw"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ Admin privileges required.")
            return
        parts = text.split()
        if len(parts) < 2 or parts[1].lower() not in ("pause", "open"):
            await send_telegram_message(chat_id, "Usage: `/setwithdraw pause` or `/setwithdraw open`")
            return
        from app.database import set_withdrawals_paused
        paused = parts[1].lower() == "pause"
        set_withdrawals_paused(paused)
        await send_telegram_message(chat_id, f"✅ Withdrawals set to: <b>{'⏸️ PAUSED' if paused else '🟢 OPEN'}</b>.")
        return

    elif text.startswith("/setreserve"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ Admin privileges required.")
            return
        parts = text.split()
        if len(parts) < 3:
            await send_telegram_message(chat_id, "Usage: <code>/setreserve p 10000</code> or <code>/setreserve t 5000</code>")
            return
        r_arg = "pearls" if parts[1].lower().startswith("p") else ("tickets" if parts[1].lower().startswith("t") else "")
        if not r_arg:
            await send_telegram_message(chat_id, "❌ Resource must be <b>p</b> (pearls) or <b>t</b> (tickets).")
            return
        try:
            amt = float(parts[2])
            if amt < 0:
                raise ValueError()
        except ValueError:
            await send_telegram_message(chat_id, "❌ Invalid amount.")
            return
        col = "pearls_reserve" if r_arg == "pearls" else "tickets_reserve"
        conn = get_db_connection()
        conn.execute(f"UPDATE house_treasury SET {col} = ?, updated_at = CURRENT_TIMESTAMP WHERE id = 1", (amt,))
        conn.commit()
        conn.close()
        await send_telegram_message(chat_id, f"✅ House <b>{col}</b> set to <b>{amt:g}</b>. Max bet limit updated.")
        return

    elif text in ("/betstats", "/botstats"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ Admin privileges required.")
            return
        try:
            txt, kb = render_betstats_page("overview")
            await send_telegram_message(chat_id, txt, kb)
        except Exception as e:
            await send_telegram_message(chat_id, f"❌ Error loading /betstats: <code>{html.escape(str(e))}</code>")
        return

    elif text in ("/pendingdeposits", "/deposits"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ Admin privileges required.")
            return
        conn = get_db_connection()
        rows = conn.execute(
            "SELECT id, telegram_id, resource_type, amount, tx_note, created_at FROM deposit_requests WHERE status = 'pending' ORDER BY created_at ASC LIMIT 10"
        ).fetchall()
        conn.close()
        if not rows:
            await send_telegram_message(chat_id, "✅ <b>No Pending Deposits!</b> All deposit claims have been processed.")
            return
        lines = ["📥 <b>PENDING DEPOSIT CLAIMS (Top 10)</b>\n━━━━━━━━━━━━━━━━━━━━━━"]
        kb_rows = []
        for r in rows:
            icon = settings.SUPPORTED_RESOURCES.get(r["resource_type"], {}).get("icon", "💎")
            lines.append(f"• <code>{r['id']}</code> — User <code>{r['telegram_id']}</code>: <b>{r['amount']:g} {icon}</b> (Note: <code>{html.escape(str(r['tx_note'] or '-'))}</code>)")
            kb_rows.append([
                {"text": f"✅ Approve {r['id']} (+{r['amount']:g} {icon})", "callback_data": f"dep_approve:{r['id']}"},
                {"text": f"❌ Reject {r['id']}", "callback_data": f"dep_reject:{r['id']}"}
            ])
        await send_telegram_message(chat_id, "\n".join(lines), {"inline_keyboard": kb_rows})
        return

    elif text == "/play":
        from app.database import is_event_paused
        if is_event_paused() and not is_admin(user_id):
            await send_telegram_message(
                chat_id,
                "⏳ <b>Festival Arena Paused for Score Auditing</b>\n\n"
                "The festival arena has been temporarily paused by administrators for final score auditing and winner verification.\n\n"
                "• You can still view your final dossier and rank via /mydata and /top!\n"
                "• Stay tuned for the official winners and reward distribution announcement!"
            )
            return
        from app.captcha_engine import is_user_captcha_locked
        if is_user_captcha_locked(user_id):
            await send_captcha_prompt(chat_id, user_id, "Automated action prevention: Please verify human presence before entering the arena.")
            return

        from app.festival_engine import get_active_festival
        theme = get_active_festival()
        if theme == "arcade":
            bet_hub_text = (
                f"🎰 <b>ORDINAL LEGACY: BET ARENA</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
                f"Stake <b>🔮 Pearls</b> or <b>🎟 Tickets</b> across 10 server-verified games:\n"
                f"• ⚔️ <b>PvP Duels</b>: Both bet X ➔ Winner takes <b>1.80x</b>!\n"
                f"• 🤖 <b>vs House Bot</b>: up to <b>1.85x–1.9x</b> (see /odds)\n\n"
                f"🎮 <b>13 Betting Games</b>:\n"
                f"🪙 Coinflip • 🎲 Dice (High/Low/Odd/Even) • 💣 Cyber Mines • 🚀 Crash • 🎡 Risk Wheel • 🃏 Hi-Lo • ✊ RPS • 🔴 Connect 4 • ♟️ Ludo • ⚡ 2048 Sprint\n\n"
                f"📥 Deposit ID: <code>{settings.DEPOSIT_ACCOUNT_ID}</code> ({settings.DEPOSIT_ACCOUNT_USERNAME})"
            )
            bet_hub_kb = {
                "inline_keyboard": [
                    [{"text": "🎰 Open Arena app (13 games)", "web_app": {"url": settings.MINI_APP_URL.rstrip("/") + "/arena"}} if is_private else {"text": "🎰 Open Arena app (13 games)", "url": f"https://t.me/{settings.BOT_USERNAME}?startapp=earn"}],
                    [
                        {"text": "📥 Deposit Pearls/Tickets", "callback_data": f"cmd_deposit_info:{user_id}"},
                        {"text": "💰 Check Wallet", "callback_data": f"cmd_wallet:{user_id}"}
                    ],
                    [
                        {"text": "📖 Full Guide & Rules", "callback_data": f"cmd_bet_help:{user_id}"}
                    ]
                ]
            }
            await send_telegram_message(chat_id, bet_hub_text, bet_hub_kb)
            return

        from app.game_engine import get_gharana_boost_status
        boost = get_gharana_boost_status()
        rem_m = boost["seconds_remaining"] // 60
        rem_s = boost["seconds_remaining"] % 60
        u_gid = user.get("gharana_id", 1)
        is_my_gharana = (u_gid == boost["active_gharana_id"])
        
        if is_my_gharana:
            boost_highlight = (
                f"⚡ *2X GHARANA SURGE ACTIVE FOR YOUR HOUSE!* 🔥\n"
                f"• Boost House: {boost['active_gharana_emoji']} *{boost['active_gharana_name']}*\n"
                f"• Time Remaining: `{rem_m:02d}:{rem_s:02d}` (10-minute rotation)\n"
                f"• Multiplier: *2X SPARKS on every play!* (Up to +6 pts)\n\n"
            )
        else:
            boost_highlight = (
                f"⚡ *Active 2x Surge*: {boost['active_gharana_emoji']} *{boost['active_gharana_name']}* (`{rem_m:02d}:{rem_s:02d}` left)\n"
                f"⏳ Next House: {boost['next_gharana_emoji']} {boost['next_gharana_name']}\n\n"
            )

        play_text = (
            f"🎮 *Maha Deepotsav Festival Arena: Choose How to Play!*\n\n"
            f"{boost_highlight}"
            f"Every run consumes *1 Diya Wick* (max 10, regenerates 1 every 1–3 mins randomly).\n"
            f"Earn *1 to 3 hard sparks* per run (doubled to 2–6 pts during 2x boost) to ignite the 200,000 Akhand Diya!\n\n"
            f"Select an in-chat game or launch the full Mini-App:"
        )
        play_kb = {
            "inline_keyboard": [
                [{"text": "Launch Mini-App Arena", "web_app": {"url": settings.MINI_APP_URL.rstrip("/") + "/arena"}}],
                [{"text": "Play Chakri Whirl", "callback_data": f"play_chakri:{user_id}"},
                 {"text": "Play Rangoli Pattern", "callback_data": f"play_rangoli:{user_id}"}],
                [{"text": "Play Mithai Feast", "callback_data": f"play_mithai:{user_id}"}],
                [{"text": "View 2x Boost Schedule", "callback_data": f"cmd_boost:{user_id}"}],
                [{"text": "Claim Shubh Refill", "callback_data": f"cmd_shubh:{user_id}"},
                 {"text": "My Data & Rewards", "callback_data": f"cmd_mydata:{user_id}"}]
            ]
        }
        await send_telegram_message(chat_id, play_text, play_kb)
        return

    elif text == "/boost":
        from app.game_engine import get_gharana_boost_status
        boost = get_gharana_boost_status()
        rem_m = boost["seconds_remaining"] // 60
        rem_s = boost["seconds_remaining"] % 60
        u_gid = user.get("gharana_id", 1)
        is_my_gharana = (u_gid == boost["active_gharana_id"])
        
        my_mult = "🔥 *2X MULTIPLIER ACTIVE!*" if is_my_gharana else "1x (Normal)"
        
        boost_msg = (
            f"⚡ *MAHA GHARANA 2X SURGE ARENA* ⚡\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🌟 *Active Boost House*: {boost['active_gharana_emoji']} *{boost['active_gharana_name']}*\n"
            f"⏱️ *Surge Countdown*: `{rem_m:02d}:{rem_s:02d}` (10-minute equal window)\n"
            f"⏳ *Upcoming House*: {boost['next_gharana_emoji']} *{boost['next_gharana_name']}*\n\n"
            f"👤 *Your House*: *{settings.GHARANAS.get(u_gid, 'Surya Gharana')}*\n"
            f"🎯 *Your Status*: {my_mult}\n\n"
            f"📜 *Equal Opportunity Mechanics*:\n"
            f"• All 4 Gharanas rotate through a 10-minute 2x Surge 24/7.\n"
            f"• Cycle: ☀️ Surya → 🔥 Agni → 🌙 Chandra → 💨 Vayu.\n"
            f"• Every team receives exactly equal bonus opportunities!\n"
            f"• When your house is active, win **2x Hard Sparks** (2, 4, or 6 points) per game run!\n\n"
            f"👉 Ready to harvest double sparks? Choose an arena:"
        )
        kb = {
            "inline_keyboard": [
                [{"text": "Enter Mini-App Arena", "web_app": {"url": settings.MINI_APP_URL.rstrip("/") + "/arena"}}],
                [{"text": "Play Chakri Whirl", "callback_data": f"play_chakri:{user_id}"},
                 {"text": "Play Rangoli", "callback_data": f"play_rangoli:{user_id}"}],
                [{"text": "Play Mithai Feast", "callback_data": f"play_mithai:{user_id}"}]
            ]
        }
        await send_telegram_message(chat_id, boost_msg, kb)
        return

    elif text == "/chakri":
        await run_in_chat_chakri(chat_id, user_id)
        return

    elif text == "/rangoli":
        await run_in_chat_rangoli(chat_id, user_id)
        return

    elif text == "/mithai":
        await run_in_chat_mithai(chat_id, user_id)
        return

    elif text in ("/captcha", "/testcaptcha", "/verifyhuman"):
        await send_captcha_prompt(chat_id, user_id, "Sacred Jyoti Verification Self-Test:")
        return

    elif text == "/status":
        conn = get_db_connection()
        with conn:
            update_user_stamina(conn, user_id)
            comm = conn.execute("SELECT total_sparks FROM community_state WHERE id = 1").fetchone()
            u = conn.execute("SELECT points_total, tier_level, diya_wicks, referral_points_earned FROM users WHERE telegram_id = ?", (user_id,)).fetchone()
            comp_row = conn.execute(
                '''SELECT u.telegram_id, u.first_name, u.username, u.tier_level
                   FROM referrals r
                   JOIN users u ON u.telegram_id = (
                       CASE WHEN r.referrer_id = ? THEN r.referred_id ELSE r.referrer_id END
                   )
                   WHERE (r.referrer_id = ? OR r.referred_id = ?) AND r.is_companion = 1''',
                (user_id, user_id, user_id)
            ).fetchone()
        conn.close()
        
        from app.festival_engine import get_active_festival, get_festival_config
        active_fest = get_active_festival()
        sparks_total = comm["total_sparks"] if comm else 0
        stage_num, stage_name = get_stage_info(sparks_total, active_fest)
        pts = u["points_total"] if u else 0
        t_lvl = u["tier_level"] if u else 0
        wicks = u["diya_wicks"] if u else 10
        ref_pts = u["referral_points_earned"] if u else 0
        tier_name = get_tier_name(t_lvl, active_fest)
        if comp_row:
            comp_display = comp_row.get('first_name') or comp_row.get('username') or f"Player {comp_row.get('telegram_id', '')}"
            companion_text = f"*{escape_md(comp_display)}* ({get_tier_name(comp_row['tier_level'], active_fest)})"
        else:
            companion_text = "_None yet (Invite 1 friend!)_"
        
        if active_fest == "arcade":
            status_msg = (
                f"🕹️ *Ordinal Legacy Arcade Power Core Status Report*\n\n"
                f"⚡ *Global Power Core*: `{sparks_total:,}` / `{settings.GLOBAL_MILESTONE_TARGET:,}` Energy\n"
                f"🌟 *Core Status*: {stage_name}\n\n"
                f"👤 *Your Dossier*:\n"
                f"• Sparks Earned: *{pts}*\n"
                f"• Rank Tier: *{tier_name}* (Tier {t_lvl})\n"
                f"• Energy Stamina: *{wicks}/10*\n"
                f"• Gaming Duo: {companion_text}\n"
                f"• Squad Recruits: *{ref_pts}/{settings.MAX_REFERRAL_POINTS}*"
            )
        elif active_fest == "christmas":
            status_msg = (
                f"🎄 *Winter Wonderland Tree Status*\n\n"
                f"❄️ *Tree Snowflakes*: `{sparks_total:,}` / `{settings.GLOBAL_MILESTONE_TARGET:,}`\n"
                f"🌟 *Current Stage*: {stage_name}\n\n"
                f"👤 *Your Profile*:\n"
                f"• Points: *{pts}*\n"
                f"• Tier: *{tier_name}* (Tier {t_lvl})\n"
                f"• Snow Energy: *{wicks}/10*\n"
                f"• Holiday Partner: {companion_text}\n"
                f"• Gift Points: *{ref_pts}/{settings.MAX_REFERRAL_POINTS}*"
            )
        else:
            status_msg = (
                f"🪔 *Maha Deepotsav Status Report*\n\n"
                f"🔥 *Community Sparks*: `{sparks_total:,}` / `{settings.GLOBAL_MILESTONE_TARGET:,}`\n"
                f"🌟 *Current Stage*: {stage_name}\n\n"
                f"👤 *Your Profile*:\n"
                f"• Points: *{pts}*\n"
                f"• Tier: *{tier_name}* (Tier {t_lvl})\n"
                f"• Diya Wicks: *{wicks}/10*\n"
                f"• Diya Companion: {companion_text}\n"
                f"• Shagun Points: *{ref_pts}/{settings.MAX_REFERRAL_POINTS}*"
            )
        await send_telegram_message(chat_id, status_msg)
        return

    elif text.startswith(("/shagun", "/squad", "/invite")):
        from app.festival_engine import get_active_festival
        active_fest = get_active_festival()
        prefix = "squad_" if active_fest == "arcade" else ("holiday_" if active_fest == "christmas" else "shagun_")
        invite_link = f"https://t.me/{settings.BOT_USERNAME}?start={prefix}{user_id}"
        conn = get_db_connection()
        u = conn.execute("SELECT points_total, referral_points_earned FROM users WHERE telegram_id = ?", (user_id,)).fetchone()
        comp_row = conn.execute('''
            SELECT u.telegram_id, u.username, u.first_name, u.points_total
            FROM referrals r
            JOIN users u ON (u.telegram_id = CASE WHEN r.referrer_id = ? THEN r.referred_id ELSE r.referrer_id END)
            WHERE (r.referrer_id = ? OR r.referred_id = ?) AND r.is_companion = 1
        ''', (user_id, user_id, user_id)).fetchone()
        total_friends_count = conn.execute("SELECT COUNT(id) as c FROM referrals WHERE referrer_id = ?", (user_id,)).fetchone()["c"]
        conn.close()

        ref_points = u["referral_points_earned"] if u else 0

        if active_fest == "arcade":
            if comp_row:
                c_name = f"@{comp_row['username']}" if comp_row['username'] else (comp_row['first_name'] or f"Player {comp_row['telegram_id']}")
                comp_status = f"👥 *Gaming Duo*: *{escape_md(c_name)}* (Bonded & Active)"
            else:
                comp_status = "👥 *Gaming Duo*: _None yet_ (Invite your 1st friend to form Duo!)"

            shagun_msg = (
                f"🎁 *Your Arcade Squad Invite Link:*\n`{invite_link}`\n\n"
                f"{comp_status}\n"
                f"• *Squad Recruits*: *{total_friends_count}* joined\n"
                f"• *Referral Points*: *{ref_points}/{settings.MAX_REFERRAL_POINTS} Pts* earned\n\n"
                f"Share your link with friends! Each recruit awards you +1 point towards milestone tier rewards, and your 1st Duo partner unlocks daily free Energy transfers!"
            )
            kb_buttons = []
            if comp_row:
                kb_buttons.append([{"text": "⚡ Send Free Energy to Duo", "callback_data": f"gift_companion_wick:{user_id}"}])
            kb_buttons.append([{"text": "📲 Share Invite on Telegram", "url": f"https://t.me/share/url?url={invite_link}&text=Join%20my%20squad%20in%20the%20Ordinal%20Legacy%20Arcade%20Arena!"}])
            await send_telegram_message(chat_id, shagun_msg, {"inline_keyboard": kb_buttons})
            return

        if comp_row:
            c_name = f"@{comp_row['username']}" if comp_row['username'] else (comp_row['first_name'] or f"Player {comp_row['telegram_id']}")
            comp_status = f"🤝 *Diya Companion*: *{escape_md(c_name)}* (Bonded & Active)"
        else:
            comp_status = "🤝 *Diya Companion*: _None yet_ (Invite your 1st friend to bond!)"

        shagun_msg = (
            f"🎁 *Your Diwali Shagun Invite Link:*\n`{invite_link}`\n\n"
            f"{comp_status}\n"
            f"• *Invited Friends*: *{total_friends_count}* joined\n"
            f"• *Referral Points*: *{ref_points}/{settings.MAX_REFERRAL_POINTS} Pts* earned\n\n"
            f"Share your link with friends! Each friend awards you +1 point towards milestone tier coin rewards, and your 1st companion unlocks daily free wick exchanges!"
        )
        kb_buttons = []
        if comp_row:
            kb_buttons.append([{"text": "🎁 Send Free Wick to Companion", "callback_data": f"gift_companion_wick:{user_id}"}])
        kb_buttons.append([{"text": "📲 Share Invite on Telegram", "url": f"https://t.me/share/url?url={invite_link}&text=Join%20me%20in%20the%20Ordinal%20Legacy%20Diwali%20Maha%20Deepotsav!"}])
        await send_telegram_message(chat_id, shagun_msg, {"inline_keyboard": kb_buttons})
        return

    elif text.startswith(("/dropbox", "/luckybox", "/shubhbox")):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return

        from app.group_activities import create_golden_box_drop, record_event_message_id
        target_chat = chat_id
        if is_private:
            stored_group = get_system_setting("ordinal_legacy_group_chat_id", "")
            cfg_id = getattr(settings, "ORDINAL_LEGACY_CHAT_ID", "")
            if cfg_id and str(cfg_id).lstrip("-").isdigit():
                target_chat = int(cfg_id)
            elif stored_group and stored_group.lstrip("-").isdigit():
                target_chat = int(stored_group)
            else:
                await send_telegram_message(chat_id, "👉 Run `/dropbox` directly inside the @Ordinal_Legacy group to drop the Sacred Golden Box!")
                return

        event_id, drop_text, kb = create_golden_box_drop(target_chat, max_claims=5)
        ok, msg_id = await send_telegram_message_with_id(target_chat, drop_text, kb)
        if ok and msg_id:
            record_event_message_id(event_id, msg_id)
            if is_private:
                await send_telegram_message(chat_id, f"✅ *Sacred Golden Box Dispatched* to group `{target_chat}`! (Event ID: `{event_id}`)")
            await send_bot_log(f"🎁 Admin `{user_id}` dropped a Sacred Golden Box in `{target_chat}`.")
        else:
            await send_telegram_message(chat_id, "❌ Failed to dispatch Golden Box to group.")
        return

    elif text.startswith(("/deepotsav", "/aartioffer", "/offering")):
        from app.group_activities import claim_deepotsav_offering
        first_name = from_user.get("first_name", "Lampbearer")
        res = claim_deepotsav_offering(user_id, first_name)
        await send_telegram_message(chat_id, res["message"])
        return

    elif text.startswith(("/rush", "/aarti", "/finalrush")):
        parts = text.split()
        if len(parts) > 1 and is_admin(user_id):
            arg = parts[1].lower()
            if arg in ("on", "start", "enable"):
                set_system_setting("final_rush_active", "1")
                await send_telegram_message(
                    chat_id,
                    "🔥 <b>MAHA AARTI MIDNIGHT RUSH IS NOW ACTIVE!</b>\n\n"
                    "• <b>2X Baseline Sparks</b> for ALL houses\n"
                    "• <b>3X Cosmic Surge</b> for the active boosted Gharana\n"
                    "• <b>+5 Diya Wicks Blessing</b> available via <code>/rush</code>\n\n"
                    "Let the final countdown to midnight begin!"
                )
                return
            elif arg in ("off", "stop", "disable"):
                set_system_setting("final_rush_active", "0")
                await send_telegram_message(chat_id, "⏹ Final Midnight Rush has been deactivated.")
                return

        from app.game_engine import claim_final_rush_wicks
        res = claim_final_rush_wicks(user_id)
        if res.get("success"):
            from app.cache import invalidate_event_cache
            invalidate_event_cache(user_id)
        await send_telegram_message(chat_id, res["message"])
        return

    elif text in ("/shubh", "/refill", "/booster"):
        try:
            res = claim_shubh_refill(user_id)
            await send_telegram_message(chat_id, f"*{res['message']}*")
        except Exception as e:
            await send_telegram_message(chat_id, f"⚠️ {getattr(e, 'detail', str(e))}")
        return

    elif text.startswith(("/gifts", "/gift")):
        # Must work in @Ordinal_Legacy group ONLY and nowhere else!
        if is_private or not is_ordinal_legacy_group(chat):
            await send_telegram_message(
                chat_id,
                "🎁 <b>Diwali Gift Exchange Exclusive Group</b>\n\n"
                "The <code>/gifts</code> command can only be used inside our official community group: "
                "<a href=\"https://t.me/Ordinal_Legacy\">@Ordinal_Legacy</a>.\n\n"
                "👉 Join the group to send and receive free Diya Wick gifts with your fellow players!"
            )
            return

        # Extract target from reply_to_message or command argument
        reply_msg = message.get("reply_to_message")
        reply_from = reply_msg.get("from", {}) if reply_msg else {}
        reply_to_id = reply_from.get("id") if reply_msg else None
        parts = text.split(maxsplit=1)
        target_arg = parts[1].strip() if len(parts) > 1 else ""

        if not target_arg and reply_from.get("is_bot"):
            await send_telegram_message(
                chat_id,
                "❌ <b>Invalid Recipient</b>: You cannot send Diya Wick gifts to bots! Reply to a fellow player's message in @Ordinal_Legacy."
            )
            return

        from app.game_engine import get_user_gift_status, execute_community_gift

        # If user did not specify any target and did not reply to any message, show their gift status
        if not target_arg and not reply_to_id:
            status = get_user_gift_status(user_id)
            cd_sec = status["cooldown_remaining_seconds"]
            if cd_sec > 0:
                h = cd_sec // 3600
                m = (cd_sec % 3600) // 60
                s = cd_sec % 60
                cd_text = f"⏳ Active ({h}h {m}m remaining)" if h > 0 else f"⏳ Active ({m}m {s}s remaining)"
            else:
                cd_text = "✅ Ready to gift!"

            guide_msg = (
                "🎁 <b>Festive Diya Gift Exchange in @Ordinal_Legacy</b>\n\n"
                f"• <b>Gifts Used Today</b>: <code>{status['gifts_used_today']}/{status['daily_limit']}</code> ({status['gifts_remaining_today']} left)\n"
                f"• <b>Cooldown Status</b>: {cd_text}\n"
                f"• <b>Gift Reward</b>: <b>+1 Diya Wick 🪔</b> for the recipient\n\n"
                "👉 <b>How to gift:</b>\n"
                "• <b>Reply</b> to any member's message in this group with <code>/gifts</code>\n"
                "• Or type <code>/gifts &lt;user_id&gt;</code> or <code>/gifts @username</code>\n\n"
                "<i>Rules: 5 gifts daily limit • 2h cooldown between gifts • 1 gift per recipient daily.</i>"
            )
            await send_telegram_message(chat_id, guide_msg)
            return

        # Execute the gift
        res = execute_community_gift(user_id, target_arg, reply_to_id)
        if not res["success"]:
            await send_telegram_message(chat_id, res["error"])
            return

        sender_fn = html.escape(first_name or f"Player {user_id}")
        receiver_fn = html.escape(res["receiver_name"])
        success_msg = (
            f"🎁 <b>Diwali Diya Gift Delivered!</b>\n\n"
            f"<b>{sender_fn}</b> gifted <b>1 Diya Wick 🪔</b> to <b>{receiver_fn}</b> (ID: <code>{res['receiver_id']}</code>)!\n\n"
            f"• <b>Recipient Stamina</b>: <code>{res['receiver_wicks']}/10 Wicks</code>\n"
            f"• <b>Your Allowance</b>: <code>{res['gifts_used_today']}/5 used</code> ({res['gifts_remaining_today']} left today)\n"
            f"• <b>Next Gift Cooldown</b>: 2 hours"
        )
        await send_telegram_message(chat_id, success_msg)
        await send_bot_log(f"🎁 Player <code>{user_id}</code> gifted 1 Diya Wick to <code>{res['receiver_id']}</code> in @Ordinal_Legacy. ({res['gifts_used_today']}/5 used today)")
        return

    elif text in ("/clash", "/gharanaclash"):
        from app.group_activities import get_gharana_clash_card
        clash_text = get_gharana_clash_card()
        await send_telegram_message(chat_id, clash_text)
        return

    elif text.startswith(("/setfestival", "/switchfestival", "/festival", "/festivals")):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        parts = text.split()
        if len(parts) > 1 and parts[1].lower() in ("arcade", "diwali", "christmas"):
            theme_choice = parts[1].lower()
            from app.festival_engine import set_active_festival, get_festival_config
            ok, resp_msg = set_active_festival(theme_choice)
            if ok:
                await sync_telegram_bot_commands()
            cfg = get_festival_config(theme_choice)
            await send_telegram_message(
                chat_id,
                f"🎛️ <b>FESTIVAL THEME SWITCHED!</b>\n\n"
                f"• Active Festival: {cfg['icon']} <b>{cfg['name']}</b> (<code>{theme_choice}</code>)\n"
                f"• Tagline: <i>{cfg['tagline']}</i>\n\n"
                f"✅ Bot welcome menus, featured games, and titles have successfully transitioned!"
            )
            await send_bot_log(f"🎛️ Admin <code>{user_id}</code> switched active festival theme to <b>{theme_choice}</b>.")
            return

        from app.festival_engine import render_festival_switch_menu
        fest_text, fest_kb = render_festival_switch_menu()
        await send_telegram_message(chat_id, fest_text, fest_kb)
        return

    elif text.startswith(("/duel", "/dice")):
        from app.arcade_engine import create_pvp_dice_challenge, play_dice_vs_ai
        if not is_private:
            dt, dkb = create_pvp_dice_challenge(chat_id, user_id, first_name)
            await send_telegram_message(chat_id, dt, dkb)
        else:
            res = play_dice_vs_ai(user_id, first_name)
            await send_telegram_message(chat_id, res["message"], res.get("keyboard"))
        return

    elif text.startswith(("/rps", "/clash_rps")):
        parts = text.split()
        from app.arcade_engine import play_rps_vs_ai
        if len(parts) > 1 and parts[1].lower() in ("fire", "water", "grass", "earth", "rock", "paper", "scissors"):
            raw_m = parts[1].lower()
            mapped_m = "grass" if raw_m in ("earth", "rock", "paper", "scissors") else raw_m
            res = play_rps_vs_ai(user_id, first_name, mapped_m)
            await send_telegram_message(chat_id, res["message"], res.get("keyboard"))
            return
        
        rps_text = (
            f"⚔️ <b>ELEMENTAL CLASH (PvAI & PvP)</b> ⚔️\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"Select your element stance to duel the Cosmic AI:\n\n"
            f"• 🔥 <b>Fire</b> melts Earth & beats Grass\n"
            f"• 💧 <b>Water</b> douses & extinguishes Fire\n"
            f"• 🌿 <b>Earth</b> absorbs & neutralizes Water\n\n"
            f"<i>Tap an element below to strike:</i>"
        )
        rps_kb = {
            "inline_keyboard": [
                [
                    {"text": "🔥 Summon Fire", "callback_data": f"rps_ai:{user_id}:fire"},
                    {"text": "💧 Cast Water", "callback_data": f"rps_ai:{user_id}:water"},
                    {"text": "🌿 Channel Earth", "callback_data": f"rps_ai:{user_id}:grass"}
                ],
                [
                    {"text": "🎲 Play Dice Duel", "callback_data": f"play_dice_ai:{user_id}"},
                    {"text": "🪙 Satoshi Flip", "callback_data": f"play_coin_ai:{user_id}"}
                ]
            ]
        }
        await send_telegram_message(chat_id, rps_text, rps_kb)
        return

    elif text.startswith(("/flip", "/coin")):
        parts = text.split()
        from app.arcade_engine import play_coin_vs_ai
        choice = parts[1].lower() if len(parts) > 1 and parts[1].lower() in ("heads", "tails") else None
        if choice:
            res = play_coin_vs_ai(user_id, first_name, choice)
            await send_telegram_message(chat_id, res["message"], res.get("keyboard"))
            return
            
        coin_prompt = (
            f"🪙 <b>SATOSHI COIN TOSS</b> 🪙\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"Predict the side of the golden Bitcoin coin:\n\n"
            f"• 🪙 <b>Heads</b>: Win +3 Arcade Sparks\n"
            f"• 🌕 <b>Tails</b>: Win +3 Arcade Sparks\n\n"
            f"<i>Choose your side:</i>"
        )
        coin_kb = {
            "inline_keyboard": [
                [
                    {"text": "🪙 Pick Heads", "callback_data": f"coin_ai:{user_id}:heads"},
                    {"text": "🌕 Pick Tails", "callback_data": f"coin_ai:{user_id}:tails"}
                ],
                [
                    {"text": "🎲 Dice Duel", "callback_data": f"play_dice_ai:{user_id}"},
                    {"text": "⚔️ RPS Clash", "callback_data": f"play_rps_ai:{user_id}"}
                ]
            ]
        }
        await send_telegram_message(chat_id, coin_prompt, coin_kb)
        return

    elif text in ("/arcade", "/arcadegames", "/games"):
        bet_hub_text = (
            f"🎰 <b>ORDINAL LEGACY: BET ARENA (10 GAMES)</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"Arcade mode has been upgraded into the <b>Resource Bet Arena</b>!\n"
            f"• Stake <b>🔮 Pearls</b> or <b>🎟 Tickets</b>\n"
            f"• ⚔️ <b>vs Player (PvP)</b>: Win <b>1.80x</b>!\n"
            f"• 🤖 <b>vs House Bot</b>: up to <b>1.85x–1.9x</b> (see /odds)\n\n"
            f"📥 Deposit Target: <code>{settings.DEPOSIT_ACCOUNT_ID}</code> ({settings.DEPOSIT_ACCOUNT_USERNAME})"
        )
        bet_hub_kb = {
            "inline_keyboard": [
                [{"text": "🎰 Open Arena app (13 games)", "web_app": {"url": settings.MINI_APP_URL.rstrip("/") + "/arena"}}],
                [
                    {"text": "📥 Deposit Pearls/Tickets", "callback_data": f"cmd_deposit_info:{user_id}"},
                    {"text": "💰 Check Wallet", "callback_data": f"cmd_wallet:{user_id}"}
                ]
            ]
        }
        await send_telegram_message(chat_id, bet_hub_text, bet_hub_kb)
        return

    elif text.startswith(("/ludo", "/ludogame")):
        from app.ludo_engine import create_ludo_game, render_ludo_view
        parts = text.split()
        num_p = 4
        if len(parts) > 1 and parts[1].isdigit():
            val = int(parts[1])
            num_p = max(2, min(8, val))
        game = create_ludo_game(user_id, first_name, num_players=num_p, chat_id=chat_id)
        msg_text, kb = render_ludo_view(game["id"])
        reply_kb = {"inline_keyboard": kb} if kb else None
        await send_telegram_message(chat_id, msg_text, reply_kb)
        return

    elif text.startswith(("/c4", "/connect4")):
        from app.arcade_engine import start_c4_game, render_c4_view
        
        reply_msg = message.get("reply_to_message")
        reply_from = reply_msg.get("from", {}) if reply_msg else {}
        reply_to_id = reply_from.get("id") if reply_msg else None
        
        target_uid = None
        target_name = None
        
        if reply_to_id:
            if reply_from.get("is_bot"):
                await send_telegram_message(chat_id, "❌ <b>Cannot Duel Bots</b>: Reply to a fellow group member, or run /c4 in private DM to play solo vs AI!")
                return
            if reply_to_id == user_id:
                await send_telegram_message(chat_id, "❌ <b>Invalid Opponent</b>: You cannot play Connect 4 against yourself! Reply to another player.")
                return
            target_uid = reply_to_id
            target_name = reply_from.get("first_name", f"Player_{target_uid}")
        else:
            # Check if username or numeric ID argument was passed: e.g. /c4 @username
            parts = text.split()
            if len(parts) > 1:
                arg = parts[1].strip()
                conn = get_db_connection()
                try:
                    if arg.startswith("@"):
                        clean_un = arg.lstrip("@").lower()
                        u_row = conn.execute("SELECT telegram_id, first_name FROM users WHERE LOWER(username) = ?", (clean_un,)).fetchone()
                    elif arg.isdigit():
                        u_row = conn.execute("SELECT telegram_id, first_name FROM users WHERE telegram_id = ?", (int(arg),)).fetchone()
                    else:
                        u_row = None
                    if u_row:
                        if u_row["telegram_id"] == user_id:
                            await send_telegram_message(chat_id, "❌ You cannot duel yourself!")
                            return
                        target_uid = u_row["telegram_id"]
                        target_name = u_row["first_name"] or f"Player_{target_uid}"
                finally:
                    conn.close()

        # In private DM with no target: start solo vs AI immediately
        if is_private and not target_uid:
            game = start_c4_game(p1_id=user_id, p1_name=first_name, is_vs_ai=True)
        elif target_uid:
            # Direct PvP challenge against the replied/targeted human player!
            game = start_c4_game(p1_id=user_id, p1_name=first_name, p2_id=target_uid, p2_name=target_name, is_vs_ai=False)
        else:
            # In group chat without replying to someone: open challenge lobby
            game = start_c4_game(p1_id=user_id, p1_name=first_name, is_vs_ai=False)

        msg_text, kb = render_c4_view(game["id"])
        reply_kb = {"inline_keyboard": kb} if kb else None
        await send_telegram_message(chat_id, msg_text, reply_kb)
        return

    elif text.startswith(("/2048", "/game2048", "/play2048", "/satoshis", "/satoshi2048")):
        from app.arcade_engine import start_2048_game, render_2048_view
        start_2048_game(user_id)
        msg_text, kb = render_2048_view(user_id)
        reply_kb = {"inline_keyboard": kb} if kb else None
        await send_telegram_message(chat_id, msg_text, reply_kb)
        return

    elif text.startswith("/wordle"):
        from app.arcade_engine import start_wordle_game, render_wordle_view
        start_wordle_game(user_id)
        msg_text, kb = render_wordle_view(user_id)
        reply_kb = {"inline_keyboard": kb} if kb else None
        await send_telegram_message(chat_id, msg_text, reply_kb)
        return

    elif text.startswith(("/dropdiya", "/flashdiya")):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return

        from app.group_activities import create_flash_diya, record_event_message_id
        target_chat = chat_id
        if is_private:
            stored_group = get_system_setting("ordinal_legacy_group_chat_id", "")
            cfg_id = getattr(settings, "ORDINAL_LEGACY_CHAT_ID", "")
            if cfg_id and str(cfg_id).lstrip("-").isdigit():
                target_chat = int(cfg_id)
            elif stored_group and stored_group.lstrip("-").isdigit():
                target_chat = int(stored_group)
            else:
                await send_telegram_message(chat_id, "👉 Run `/dropdiya` directly inside the @Ordinal_Legacy group to release the flash flame!")
                return

        event_id, drop_text, kb = create_flash_diya(target_chat, max_claims=10)
        ok, msg_id = await send_telegram_message_with_id(target_chat, drop_text, kb)
        if ok and msg_id:
            record_event_message_id(event_id, msg_id)
            if is_private:
                await send_telegram_message(chat_id, f"✅ *Sacred Flash Diya Released* in group `{target_chat}`! (Event ID: `{event_id}`)")
            await send_bot_log(f"🪔 Admin `{user_id}` released a Sacred Flash Diya in `{target_chat}`.")
        else:
            await send_telegram_message(chat_id, "❌ Failed to dispatch Flash Diya to group.")
        return

    elif text.startswith(("/droptrivia", "/riddle")):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return

        from app.group_activities import create_trivia_drop, record_event_message_id
        target_chat = chat_id
        if is_private:
            stored_group = get_system_setting("ordinal_legacy_group_chat_id", "")
            cfg_id = getattr(settings, "ORDINAL_LEGACY_CHAT_ID", "")
            if cfg_id and str(cfg_id).lstrip("-").isdigit():
                target_chat = int(cfg_id)
            elif stored_group and stored_group.lstrip("-").isdigit():
                target_chat = int(stored_group)
            else:
                await send_telegram_message(chat_id, "👉 Run `/droptrivia` directly inside the @Ordinal_Legacy group to release the trivia!")
                return

        event_id, drop_text, kb = create_trivia_drop(target_chat)
        ok, msg_id = await send_telegram_message_with_id(target_chat, drop_text, kb)
        if ok and msg_id:
            record_event_message_id(event_id, msg_id)
            if is_private:
                await send_telegram_message(chat_id, f"✅ *Sacred Festive Trivia Dispatched* to group `{target_chat}`! (Event ID: `{event_id}`)")
            await send_bot_log(f"🏮 Admin `{user_id}` dispatched Sacred Trivia to `{target_chat}`.")
        else:
            await send_telegram_message(chat_id, "❌ Failed to dispatch Trivia to group.")
        return

    elif text in ("/widget", "/akhand"):
        cached_w = get_cache("bot_cmd_widget")
        if cached_w:
            webapp_url = settings.MINI_APP_URL.rstrip("/") + "/arena"
            await send_telegram_message(chat_id, cached_w, {"inline_keyboard": [[{"text": "🪔 Enter Festival Arena & Light the Flame", "web_app": {"url": webapp_url}}]]})
            return
        conn = get_db_connection()
        comm = conn.execute("SELECT total_sparks FROM community_state WHERE id = 1").fetchone()
        users_count = conn.execute("SELECT COUNT(*) as c FROM users").fetchone()["c"]
        top_gharanas = conn.execute('''
            SELECT u.gharana_id, COUNT(u.id) as members, AVG(u.points_total) as avg_pts
            FROM users u GROUP BY u.gharana_id
        ''').fetchall()
        conn.close()

        sparks = comm["total_sparks"]
        target = settings.GLOBAL_MILESTONE_TARGET
        pct = min(100.0, (sparks / target) * 100)
        bars = int(pct // 10)
        progress_bar = "🔥" * bars + "▫️" * (10 - bars)
        stage_num, stage_name = get_stage_info(sparks)

        found_gids = {g["gharana_id"]: g for g in top_gharanas}
        complete_gharanas = []
        for gid, gname in settings.GHARANAS.items():
            if gid in found_gids:
                g = found_gids[gid]
                complete_gharanas.append({
                    "gharana_id": gid,
                    "members": g["members"],
                    "avg_pts": float(g["avg_pts"] or 0)
                })
            else:
                complete_gharanas.append({
                    "gharana_id": gid,
                    "members": 0,
                    "avg_pts": 0.0
                })
        sorted_gharanas = sorted(complete_gharanas, key=lambda g: g["avg_pts"], reverse=True)
        gharanas_txt = "\n".join([f"• *{settings.GHARANAS.get(g['gharana_id'])}*: {round(float(g['avg_pts'] or 0), 1)} avg pts ({g['members']} players)" for g in sorted_gharanas])

        widget_msg = (
            f"🪔 *ORDINAL LEGACY: MAHA DEEPOTSAV* 🪔\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🌟 *Akhand Jyoti Community Beacon*\n\n"
            f"🔥 *Sparks Awakened*: `{sparks:,}` / `{target:,}` ({pct:.1f}%)\n"
            f"[{progress_bar}]\n"
            f"📍 *Milestone*: {stage_name}\n"
            f"👥 *Lampbearers Joined*: `{users_count:,}`\n\n"
            f"🏰 *Gharana Standings (Avg Points)*:\n{gharanas_txt}\n\n"
            f"⚡ *Play 3 Diwali Mini-Games* | Earn hard 1–3 points\n"
            f"🤝 *Bind a Diya Companion* for daily wick gifts!"
        )
        set_cache("bot_cmd_widget", widget_msg, ttl_seconds=10.0)
        webapp_url = settings.MINI_APP_URL.rstrip("/") + "/arena"
        keyboard = {
            "inline_keyboard": [
                [{"text": "🪔 Enter Festival Arena & Light the Flame", "web_app": {"url": webapp_url}}]
            ]
        }
        await send_telegram_message(chat_id, widget_msg, keyboard)
        return

    elif text in ("/gharanas", "/leaderboard"):
        cached_g = get_cache("bot_cmd_gharanas")
        if cached_g:
            await send_telegram_message(chat_id, cached_g)
            return
        conn = get_db_connection()
        rows = conn.execute('''
            SELECT u.gharana_id, COUNT(u.id) as members, SUM(u.points_total) as pts, AVG(u.points_total) as avg_pts
            FROM users u GROUP BY u.gharana_id
        ''').fetchall()
        conn.close()

        found_gids = {r["gharana_id"]: r for r in rows}
        complete_rows = []
        for gid, gname in settings.GHARANAS.items():
            if gid in found_gids:
                r = found_gids[gid]
                complete_rows.append({
                    "gharana_id": gid,
                    "members": r["members"],
                    "pts": r["pts"] or 0,
                    "avg_pts": float(r["avg_pts"] or 0)
                })
            else:
                complete_rows.append({
                    "gharana_id": gid,
                    "members": 0,
                    "pts": 0,
                    "avg_pts": 0.0
                })
        sorted_rows = sorted(complete_rows, key=lambda r: (r["avg_pts"], r["pts"]), reverse=True)
        msg = "🏰 *Maha Deepotsav Gharana Standings:*\n\n"
        for idx, r in enumerate(sorted_rows, 1):
            g_name = settings.GHARANAS.get(r["gharana_id"], f"Gharana {r['gharana_id']}")
            avg_p = round(float(r["avg_pts"] or 0), 1)
            msg += f"*{idx}. {g_name}*\n   • Avg: *{avg_p} Pts* | Total: `{r['pts'] or 0:,} Sparks` | Members: {r['members']}\n\n"
        msg += "_All houses cooperate to ignite the 200,000 Akhand Diya while vying for house honor!_"
        set_cache("bot_cmd_gharanas", msg, ttl_seconds=10.0)
        await send_telegram_message(chat_id, msg)
        return

    elif text in ("/admins", "/findadmins"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: You do not have permission to view administrator records.")
            return
        admins = get_all_admin_ids()
        conn = get_db_connection()
        admin_lines = []
        for a_id in admins:
            u = conn.execute("SELECT username, first_name FROM users WHERE telegram_id = ?", (a_id,)).fetchone()
            name_str = f" (@{u['username']})" if u and u["username"] else (f" ({u['first_name']})" if u and u["first_name"] else "")
            super_tag = " 👑 [Sudo]" if a_id == 1257427765 else ""
            admin_lines.append(f"• ID: `{a_id}`{name_str}{super_tag}")
        conn.close()
        
        admin_msg = (
            f"👑 *Maha Deepotsav Event Administrators:*\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            + "\n".join(admin_lines) + "\n\n"
            f"🔒 _Notice: All game modification, SQL querying, and database commands are strictly locked to authorized administrators._"
        )
        if not is_private:
            delivered = await send_telegram_message(user_id, admin_msg)
            if delivered:
                await send_telegram_message(chat_id, "🔒 Administrator records sent privately to your DM, Sudo.")
            else:
                bot_user = settings.BOT_USERNAME or "OrdinalLegacyEventBot"
                await send_telegram_message(chat_id, f"🔒 Administrator records: Could not deliver to your private DM. Please open a chat with [@{bot_user}](https://t.me/{bot_user}) first.")
        else:
            await send_telegram_message(chat_id, admin_msg)
        return

    elif text in ("/admin", "/adminhelp"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: You do not have administrator privileges.")
            await send_bot_log(f"🚨 *Security Alert*: Unauthorized user `{user_id}` attempted to access `/adminhelp`.")
            return
        admin_help, admin_kb = render_admin_help_page(1)
        if not is_private:
            delivered = await send_telegram_message(user_id, admin_help, admin_kb)
            if delivered:
                await send_telegram_message(chat_id, "🔒 *Admin Command Center*: Dispatched privately to your DM, Sudo.")
            else:
                bot_user = settings.BOT_USERNAME or "OrdinalLegacyEventBot"
                await send_telegram_message(chat_id, f"🔒 *Admin Command Center*: Could not deliver to your private DM. Please open a chat with [@{bot_user}](https://t.me/{bot_user}) first, or run `/admin` in DM.")
        else:
            await send_telegram_message(chat_id, admin_help, admin_kb)
        return

    elif text.startswith("/addadmin"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            await send_bot_log(f"🚨 *Security Alert*: User `{user_id}` tried to use `/addadmin`.")
            return
        parts = text.split()
        if len(parts) != 2 or not parts[1].isdigit():
            await send_telegram_message(chat_id, "Usage: `/addadmin <telegram_id>`")
            return
        new_admin = int(parts[1])
        if add_admin_id(new_admin):
            await send_telegram_message(chat_id, f"✅ Administrator `{new_admin}` added successfully!")
            await send_bot_log(f"👑 Admin `{user_id}` added new admin `{new_admin}`.")
        else:
            await send_telegram_message(chat_id, f"ℹ️ `{new_admin}` is already an administrator.")
        return

    elif text.startswith("/deladmin"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            await send_bot_log(f"🚨 *Security Alert*: User `{user_id}` tried to use `/deladmin`.")
            return
        parts = text.split()
        if len(parts) != 2 or not parts[1].isdigit():
            await send_telegram_message(chat_id, "Usage: `/deladmin <telegram_id>`")
            return
        target_admin = int(parts[1])
        if target_admin == 1257427765:
            await send_telegram_message(chat_id, "⛔ Cannot remove primary Sudo administrator.")
            return
        if remove_admin_id(target_admin):
            await send_telegram_message(chat_id, f"✅ Administrator `{target_admin}` removed successfully.")
            await send_bot_log(f"👑 Admin `{user_id}` removed admin `{target_admin}`.")
        else:
            await send_telegram_message(chat_id, f"❌ Administrator `{target_admin}` not found or cannot be removed.")
        return

    elif text.startswith(("/setlogschat", "/setlogs", "/setlog")):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        parts = text.split()
        if len(parts) != 2:
            await send_telegram_message(chat_id, "Usage: `/setlogs <chat_id>`\nExample: `/setlogs -1001234567890`")
            return
        new_cid = parts[1].strip()
        set_system_setting("logs_chat_id", new_cid)
        await send_telegram_message(chat_id, f"✅ Bot Logs Group ID set to `{new_cid}`.")
        await send_bot_log(f"🔔 *Bot Logs Group Connected!* Real-time operational logs will be streamed here.")
        return

    elif text.startswith(("/setbackupchat", "/setbackup")):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        parts = text.split()
        if len(parts) != 2:
            await send_telegram_message(chat_id, "Usage: `/setbackup <chat_id>`\nExample: `/setbackup -1009876543210`")
            return
        new_cid = parts[1].strip()
        set_system_setting("backup_chat_id", new_cid)
        await send_telegram_message(chat_id, f"✅ Bot Recovery Data Group ID set to `{new_cid}`. Sending initial backup verification...")
        try:
            ok = await dispatch_backup_snapshot(reason="Initial Recovery Group Binding", target_chat_id=int(new_cid))
            if ok:
                await send_telegram_message(chat_id, f"🎉 Verification backup snapshot successfully delivered to `{new_cid}`!")
            else:
                await send_telegram_message(chat_id, f"⚠️ Configured, but failed to send initial file. Make sure bot is added as admin in `{new_cid}`.")
        except Exception as e:
            await send_telegram_message(chat_id, f"⚠️ Configured with warning: {e}")
        return

    elif text in ("/getchats", "/channels"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        logs_c = get_effective_logs_chat_id()
        backup_c = get_effective_backup_chat_id()
        last_b = get_system_setting("last_backup_time", "None")
        msg = (
            f"📡 *Configured Group Channels:*\n\n"
            f"• *Bot Logs Group*: `{logs_c or 'Not Configured'}`\n"
            f"• *Bot Recovery Data Group*: `{backup_c or 'Not Configured'}`\n"
            f"• *Last 6-Hr Auto-Backup*: `{last_b}`\n\n"
            f"_Use `/setlogs <id>` and `/setbackup <id>` to update._"
        )
        await send_telegram_message(chat_id, msg)
        return

    elif text in ("/testlog", "/testlogs"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        await send_bot_log(f"🧪 *Test Log Ping* triggered by admin `{user_id}`. Operational log system active.")
        await send_telegram_message(chat_id, "✅ Test log ping dispatched!")
        return

    elif text.startswith("/setpoints"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            await send_bot_log(f"🚨 *Security Alert*: User `{user_id}` tried to use `/setpoints`.")
            return
        parts = text.split()
        if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
            await send_telegram_message(chat_id, "Usage: `/setpoints <telegram_id> <points>`")
            return
        target_id = int(parts[1])
        new_pts = int(parts[2])
        new_tier = calculate_tier(new_pts)
        conn = get_db_connection()
        with conn:
            target = conn.execute("SELECT points_total FROM users WHERE telegram_id = ?", (target_id,)).fetchone()
            if not target:
                conn.close()
                await send_telegram_message(chat_id, f"❌ Player `{target_id}` not found.")
                return
            diff = new_pts - target["points_total"]
            conn.execute("UPDATE users SET points_total = ?, tier_level = ? WHERE telegram_id = ?", (new_pts, new_tier, target_id))
            if diff != 0:
                comm_row = conn.execute("SELECT total_sparks FROM community_state WHERE id = 1").fetchone()
                cur_comm = comm_row["total_sparks"] if comm_row else 0
                new_comm = max(0, cur_comm + diff)
                new_stage, _ = get_stage_info(new_comm)
                conn.execute("UPDATE community_state SET total_sparks = ?, current_stage = ? WHERE id = 1", (new_comm, new_stage))
            comm = conn.execute("SELECT total_sparks FROM community_state WHERE id = 1").fetchone()
            comm_total = comm["total_sparks"] if comm else 0
        conn.close()
        from app.cache import invalidate_event_cache
        invalidate_event_cache(target_id)
        await send_telegram_message(
            chat_id,
            f"✅ *Score Updated*: User `{target_id}` points set to *{new_pts}* ({get_tier_name(new_tier)}).\n"
            f"• Community Total: *{comm_total:,} Sparks*"
        )
        await send_bot_log(f"✏️ Admin `{user_id}` set points for `{target_id}` to `{new_pts}`.")
        return

    elif text.startswith(("/add", "/addpoints")):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            await send_bot_log(f"🚨 *Security Alert*: User `{user_id}` tried to use `/addpoints`.")
            return
            
        parts = text.split()
        if len(parts) != 3 or not parts[1].isdigit() or not parts[2].lstrip("-").isdigit():
            await send_telegram_message(chat_id, "Usage: `/addpoints <telegram_id> <points>`")
            return
            
        target_id = int(parts[1])
        pts = int(parts[2])
        
        conn = get_db_connection()
        with conn:
            target = conn.execute("SELECT points_total FROM users WHERE telegram_id = ?", (target_id,)).fetchone()
            if not target:
                conn.close()
                await send_telegram_message(chat_id, f"❌ Player `{target_id}` not found.")
                return
                
            new_pts = max(0, target["points_total"] + pts)
            new_tier = calculate_tier(new_pts)
            
            conn.execute("UPDATE users SET points_total = ?, tier_level = ? WHERE telegram_id = ?", (new_pts, new_tier, target_id))
            comm_row = conn.execute("SELECT total_sparks FROM community_state WHERE id = 1").fetchone()
            cur_comm = comm_row["total_sparks"] if comm_row else 0
            new_comm = max(0, cur_comm + pts)
            new_stage, _ = get_stage_info(new_comm)
            conn.execute("UPDATE community_state SET total_sparks = ?, current_stage = ? WHERE id = 1", (new_comm, new_stage))
            comm_total = new_comm
        conn.close()
        from app.cache import invalidate_event_cache
        invalidate_event_cache(target_id)
        
        await send_telegram_message(
            chat_id,
            f"✅ *Admin Update*: Added {pts} points to `{target_id}`.\n"
            f"• New User Score: *{new_pts}* ({get_tier_name(new_tier)})\n"
            f"• Community Total: *{comm_total:,} Sparks*"
        )
        await send_bot_log(f"✨ Admin `{user_id}` adjusted points for `{target_id}` by `{pts}`.")
        return

    elif text.startswith("/setwicks"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        parts = text.split()
        if len(parts) != 3 or not parts[1].isdigit() or not parts[2].isdigit():
            await send_telegram_message(chat_id, "Usage: `/setwicks <telegram_id> <0-10>`")
            return
        target_id = int(parts[1])
        wicks_val = min(10, max(0, int(parts[2])))
        conn = get_db_connection()
        with conn:
            u = conn.execute("SELECT first_name FROM users WHERE telegram_id = ?", (target_id,)).fetchone()
            if not u:
                conn.close()
                await send_telegram_message(chat_id, f"❌ Player `{target_id}` not found.")
                return
            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
            from app.game_engine import get_random_wick_cooldown
            next_cd = get_random_wick_cooldown()
            try:
                conn.execute("UPDATE users SET diya_wicks = ?, last_wick_regen = ?, wick_cooldown_seconds = ? WHERE telegram_id = ?", (wicks_val, now_iso, next_cd, target_id))
            except Exception:
                conn.execute("UPDATE users SET diya_wicks = ?, last_wick_regen = ? WHERE telegram_id = ?", (wicks_val, now_iso, target_id))
        conn.close()
        await send_telegram_message(chat_id, f"✅ Diya Wicks set to *{wicks_val}/10* for `{target_id}` ({u['first_name']}).")
        await send_bot_log(f"🪔 Admin `{user_id}` updated wicks for `{target_id}` to `{wicks_val}`.")
        return

    elif text.startswith("/setgharana"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        parts = text.split()
        if len(parts) != 3 or not parts[1].isdigit() or parts[2] not in ("1", "2", "3", "4"):
            await send_telegram_message(chat_id, "Usage: `/setgharana <telegram_id> <1-4>`\n1=Surya, 2=Agni, 3=Chandra, 4=Vayu")
            return
        target_id = int(parts[1])
        new_gid = int(parts[2])
        g_name = settings.GHARANAS.get(new_gid)
        conn = get_db_connection()
        with conn:
            u = conn.execute("SELECT first_name FROM users WHERE telegram_id = ?", (target_id,)).fetchone()
            if not u:
                conn.close()
                await send_telegram_message(chat_id, f"❌ Player `{target_id}` not found.")
                return
            conn.execute("UPDATE users SET gharana_id = ? WHERE telegram_id = ?", (new_gid, target_id))
        conn.close()
        await send_telegram_message(chat_id, f"✅ User `{target_id}` ({u['first_name']}) transferred to *{g_name}*!")
        await send_bot_log(f"🏰 Admin `{user_id}` moved `{target_id}` to `{g_name}`.")
        return

    elif text.startswith("/setsparks"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        parts = text.split()
        if len(parts) != 2 or not parts[1].isdigit():
            await send_telegram_message(chat_id, "Usage: `/setsparks <sparks>`\nExample: `/setsparks 50000`")
            return
        new_sparks = int(parts[1])
        new_stage, stage_name = get_stage_info(new_sparks)
        conn = get_db_connection()
        with conn:
            conn.execute("UPDATE community_state SET total_sparks = ?, current_stage = ? WHERE id = 1", (new_sparks, new_stage))
        conn.close()
        await send_telegram_message(chat_id, f"🔥 *Akhand Diya Sparks Updated*: `{new_sparks:,}` Sparks ({stage_name}).")
        await send_bot_log(f"🔥 Admin `{user_id}` set community sparks to `{new_sparks:,}`.")
        return

    elif text.startswith("/settarget"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        parts = text.split()
        if len(parts) != 2 or not parts[1].isdigit() or int(parts[1]) <= 0:
            await send_telegram_message(chat_id, "Usage: `/settarget <target_sparks>`\nExample: `/settarget 100000` or `/settarget 50000`")
            return
        new_target = int(parts[1])
        conn = get_db_connection()
        with conn:
            conn.execute("UPDATE community_state SET target_sparks = ? WHERE id = 1", (new_target,))
            row = conn.execute("SELECT total_sparks FROM community_state WHERE id = 1").fetchone()
            cur_sparks = row["total_sparks"] if row else 0
        conn.close()
        pct = min(100.0, (cur_sparks / new_target) * 100)
        await send_telegram_message(
            chat_id,
            f"🎯 *Community Akhand Jyoti Target Updated!*\n\n"
            f"• New Target: *{new_target:,} Sparks*\n"
            f"• Current Progress: *{cur_sparks:,} / {new_target:,} Sparks* ({pct:.1f}%)\n\n"
            f"✨ All mini-app progress tracks and status commands are now synced to this target!"
        )
        await send_bot_log(f"🎯 Sudo `{user_id}` updated community target to `{new_target:,}` Sparks.")
        return

    elif text.startswith("/unverify"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        parts = text.split()
        target_uid = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else user_id
        conn = get_db_connection()
        conn.execute("UPDATE users SET joined_groups = 0 WHERE telegram_id = ?", (target_uid,))
        conn.close()
        await send_telegram_message(chat_id, f"🔒 User `{target_uid}` status set to *Unverified*.")
        await send_bot_log(f"🛡️ Admin `{user_id}` unverified user `{target_uid}`.")
        return

    elif text.startswith("/setcaptcha"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        parts = text.split()
        target_uid = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else user_id
        from app.captcha_engine import lock_user_captcha
        lock_user_captcha(target_uid)
        await send_telegram_message(chat_id, f"🔒 Captcha lock activated on player `{target_uid}`.")
        await send_captcha_prompt(target_uid, target_uid, "Security Verification Triggered by Admin:")
        return

    elif text.startswith(("/unlockcaptcha", "/clearcaptcha")):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        parts = text.split()
        target_uid = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else user_id
        from app.captcha_engine import unlock_user_captcha
        unlock_user_captcha(target_uid)
        await send_telegram_message(chat_id, f"🔓 Captcha lock lifted for player `{target_uid}`. They can now play freely.")
        await send_bot_log(f"🔓 Admin `{user_id}` unlocked captcha for `{target_uid}`.")
        return

    elif text in ("/unlockallcaptcha", "/clearcaptchas", "/resetcaptcha"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        from app.captcha_engine import unlock_all_users_captcha
        cleared = unlock_all_users_captcha()
        await send_telegram_message(chat_id, f"🔓 Lifted all active captcha locks ({cleared} players unlocked).")
        await send_bot_log(f"🔓 Admin `{user_id}` cleared all captcha locks ({cleared} players).")
        return

    elif text.startswith("/deleteuser"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        parts = text.split()
        if len(parts) != 2 or not parts[1].isdigit():
            await send_telegram_message(chat_id, "Usage: `/deleteuser <telegram_id>`")
            return
        target_uid = int(parts[1])
        if target_uid == 1257427765:
            await send_telegram_message(chat_id, "❌ Cannot delete Sudo administrator.")
            return
        conn = get_db_connection()
        with conn:
            conn.execute("DELETE FROM users WHERE telegram_id = ?", (target_uid,))
            conn.execute("DELETE FROM game_sessions WHERE telegram_id = ?", (target_uid,))
            conn.execute("DELETE FROM referrals WHERE referrer_id = ? OR referred_id = ?", (target_uid, target_uid))
            row = conn.execute("SELECT COALESCE(SUM(points_total), 0) as s FROM users").fetchone()
            valid_sparks = row["s"] if row else 0
            stage, _ = get_stage_info(valid_sparks)
            conn.execute("UPDATE community_state SET total_sparks = ?, current_stage = ? WHERE id = 1", (valid_sparks, stage))
        conn.close()
        await send_telegram_message(chat_id, f"🗑️ User `{target_uid}` deleted from database. Akhand sparks updated to {valid_sparks:,}.")
        await send_bot_log(f"🗑️ Sudo `{user_id}` deleted user `{target_uid}`.")
        return

    elif text.startswith("/broadcast"):
        global _IS_BROADCASTING
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        bc_msg = text[len("/broadcast"):].strip()
        if not bc_msg:
            await send_telegram_message(chat_id, "Usage: `/broadcast <message>`")
            return

        if _IS_BROADCASTING:
            await send_telegram_message(chat_id, "⚠️ A broadcast is already running. Please wait for it to finish.")
            return

        await send_telegram_message(chat_id, "⏳ *Broadcast initiated in the background...*")

        async def _run_broadcast(admin_id: int, message: str):
            global _IS_BROADCASTING
            _IS_BROADCASTING = True
            try:
                conn = get_db_connection()
                user_rows = conn.execute("SELECT DISTINCT telegram_id FROM users WHERE telegram_id IS NOT NULL").fetchall()
                conn.close()

                target_ids = list({row["telegram_id"] for row in user_rows})
                sent_count = 0
                formatted = f"📢 *FESTIVAL BROADCAST*\n-------------------------------\n{message}"

                for target_uid in target_ids:
                    try:
                        ok = await send_telegram_message(target_uid, formatted)
                        if ok:
                            sent_count += 1
                    except Exception as e:
                        print(f"Broadcast delivery error for {target_uid}: {e}")
                    await asyncio.sleep(0.04)

                await send_telegram_message(admin_id, f"✅ Broadcast delivered to *{sent_count}/{len(target_ids)}* registered users.")
                try:
                    await send_bot_log(f"📢 Admin `{admin_id}` broadcasted to `{sent_count}` users.")
                except Exception:
                    pass
            finally:
                _IS_BROADCASTING = False

        asyncio.create_task(_run_broadcast(user_id, bc_msg))
        return


    elif text.startswith("/query"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: You do not have permission to execute SQL queries.")
            await send_bot_log(f"🚨 *CRITICAL SECURITY ALERT*: Unauthorized user `{user_id}` attempted to execute SQL query: `{text}`")
            return
        
        query_str = text[len("/query"):].strip()
        if not query_str:
            await send_telegram_message(chat_id, "Usage:\n`/query SELECT telegram_id, points_total FROM users LIMIT 5;`\n`/query UPDATE users SET diya_wicks = 10 WHERE telegram_id = 123456;`")
            return
        
        upper_q = query_str.upper().strip()
        # SAFETY: one statement only; read-only by default.
        if ";" in query_str.rstrip().rstrip(";"):
            await send_telegram_message(chat_id, "⚠️ Only one statement per query.")
            return
        query_str = query_str.rstrip().rstrip(";")
        is_read = upper_q.startswith("SELECT")
        if not is_read:
            if os.getenv("ALLOW_ADMIN_SQL_WRITE", "") != "1":
                await send_telegram_message(chat_id, "🔒 Write queries are disabled. Use /add, /resetwicks or the admin panel. (Server owner can enable with ALLOW_ADMIN_SQL_WRITE=1.)")
                return
            if not (upper_q.startswith("UPDATE") or upper_q.startswith("INSERT") or upper_q.startswith("DELETE")):
                await send_telegram_message(chat_id, "⚠️ Only SELECT, UPDATE, INSERT and DELETE are permitted.")
                return
            protected = ("RESOURCE_WALLETS", "WALLET_LEDGER", "HOUSE_TREASURY", "BET_MATCHES", "DEPOSIT_REQUESTS", "PLAYER_LIMITS")
            if any(tbl in upper_q for tbl in protected):
                await send_telegram_message(chat_id, "⛔ Money tables cannot be edited with raw SQL. Use the audited admin credit command.")
                return
        forbidden = ["DROP", "ALTER", "ATTACH", "DETACH", "PRAGMA", "VACUUM"]
        if any(f" {kw} " in f" {upper_q} " for kw in forbidden):
            await send_telegram_message(chat_id, "⛔ Destructive keywords are blocked.")
            return
        
        conn = get_db_connection()
        try:
            cur = conn.cursor()
            if upper_q.startswith("SELECT"):
                cur.execute(query_str)
                cols = [d[0] for d in cur.description] if cur.description else []
                rows = cur.fetchmany(10)
                if not rows:
                    await send_telegram_message(chat_id, "ℹ️ Query returned 0 rows.")
                else:
                    col_headers = " | ".join(cols[:5])
                    resp_txt = f"📊 *Query Result ({len(rows)} rows preview):*\n`{col_headers}`\n" + ("—" * 28) + "\n"
                    for r in rows:
                        row_vals = [str(r[i]) for i in range(min(5, len(cols)))]
                        resp_txt += "`" + " | ".join(row_vals) + "`\n"
                    if len(cols) > 5:
                        resp_txt += f"_(Showing 5 of {len(cols)} columns)_\n"
                    await send_telegram_message(chat_id, resp_txt)
            else:
                with conn:
                    cur.execute(query_str)
                    affected = cur.rowcount
                await send_telegram_message(chat_id, f"✅ *Statement Executed*: `{affected}` rows affected.")
                await send_bot_log(f"💾 Admin `{user_id}` executed query: `{query_str[:80]}` ({affected} rows affected).")
        except Exception as e:
            await send_telegram_message(chat_id, f"❌ *Query Error*: `{str(e)}`")
        finally:
            conn.close()
        return

    elif text.startswith(("/findtier", "/tierusers")):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        parts = text.split()
        if len(parts) < 2 or not parts[1].isdigit() or int(parts[1]) not in range(6):
            await send_telegram_message(chat_id, "Usage: `/findtier <0-5>`\nExample: `/findtier 5` to view Akhand Sovereigns.")
            return
        
        target_tier = int(parts[1])
        conn = get_db_connection()
        rows = conn.execute('''
            SELECT telegram_id, username, first_name, gharana_id, points_total, diya_wicks
            FROM users
            WHERE tier_level = ?
            ORDER BY points_total DESC, id ASC
            LIMIT 25
        ''', (target_tier,)).fetchall()
        total_count = conn.execute("SELECT COUNT(*) as c FROM users WHERE tier_level = ?", (target_tier,)).fetchone()["c"]
        conn.close()
        
        tier_name = get_tier_name(target_tier)
        msg = f"🏆 *Tier {target_tier}: {tier_name} Players* (Total: {total_count})\n\n"
        if not rows:
            msg += "_No players in this tier yet._"
        else:
            for idx, r in enumerate(rows, 1):
                u_name = f"@{r['username']}" if r['username'] else (r['first_name'] or f"User_{r['telegram_id']}")
                g_name = settings.GHARANAS.get(r['gharana_id'], "")
                msg += f"*{idx}.* {u_name} (`{r['telegram_id']}`)\n   • Points: *{r['points_total']}* | {g_name} | Wicks: {r['diya_wicks']}\n"
            if total_count > 25:
                msg += f"\n_Showing top 25 of {total_count} players._"
        await send_telegram_message(chat_id, msg)
        return

    elif text.startswith("/userinfo") or text == "/user" or text.startswith("/user "):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        parts = text.split()
        if len(parts) < 2:
            await send_telegram_message(chat_id, "Usage: `/user <telegram_id or username>`")
            return
        
        target = parts[1].lstrip("@")
        conn = get_db_connection()
        if target.isdigit():
            u = conn.execute("SELECT * FROM users WHERE telegram_id = ?", (int(target),)).fetchone()
        else:
            u = conn.execute("SELECT * FROM users WHERE LOWER(username) = LOWER(?)", (target,)).fetchone()
            
        if not u:
            conn.close()
            await send_telegram_message(chat_id, f"❌ Player `{parts[1]}` not found.")
            return
            
        tid = u["telegram_id"]
        comp_row = conn.execute('''
            SELECT u.telegram_id, u.first_name, u.username, u.tier_level
            FROM referrals r
            JOIN users u ON u.telegram_id = (
                CASE WHEN r.referrer_id = ? THEN r.referred_id ELSE r.referrer_id END
            )
            WHERE (r.referrer_id = ? OR r.referred_id = ?) AND r.is_companion = 1
        ''', (tid, tid, tid)).fetchone()
        
        total_refs = conn.execute("SELECT COUNT(*) as c FROM referrals WHERE referrer_id = ?", (tid,)).fetchone()["c"]
        games_count = conn.execute("SELECT COUNT(*) as c FROM game_sessions WHERE telegram_id = ? AND is_valid = 1", (tid,)).fetchone()["c"]
        three_pts = conn.execute("SELECT COUNT(*) as c FROM game_sessions WHERE telegram_id = ? AND score_awarded = 3 AND is_valid = 1", (tid,)).fetchone()["c"]
        conn.close()
        
        if comp_row:
            c_tag = f"@{comp_row['username']}" if comp_row['username'] else (comp_row['first_name'] or f"ID {comp_row['telegram_id']}")
            comp_str = f"{c_tag} (`{comp_row['telegram_id']}`)"
        else:
            comp_str = "None"
            
        g_name = settings.GHARANAS.get(u["gharana_id"], "Unknown")
        display_name = f"@{u['username']}" if u['username'] else (u['first_name'] or f"Player {u['telegram_id']}")
        u_handle = f"@{u['username']}" if u['username'] else "None"
        
        profile_msg = (
            f"👤 <b>Player Profile: {html.escape(display_name)}</b>\n\n"
            f"• Telegram ID: <code>{u['telegram_id']}</code>\n"
            f"• Username: <b>{html.escape(u_handle)}</b>\n"
            f"• Gharana: <b>{g_name}</b>\n"
            f"• Hard Points: <b>{u['points_total']} Pts</b>\n"
            f"• Tier: <b>{get_tier_name(u['tier_level'])}</b> (Tier {u['tier_level']})\n"
            f"• Diya Wicks: <b>{u['diya_wicks']}/10</b>\n"
            f"• Diya Companion: <b>{html.escape(comp_str)}</b>\n"
            f"• Friends Invited: <b>{total_refs}</b> (Points earned: {u['referral_points_earned']}/{settings.MAX_REFERRAL_POINTS})\n"
            f"• Completed Runs: <b>{games_count}</b> (Flawless 3-pt runs: {three_pts})\n"
            f"• Joined: <code>{u['created_at']}</code>"
        )
        await send_telegram_message(chat_id, profile_msg)
        return

    elif text in ("/top", "/tops", "/topusers", "/leaderboard"):
        cached_t = get_cache("bot_cmd_top")
        if cached_t:
            await send_telegram_message(chat_id, cached_t)
            return
        conn = get_db_connection()
        rows = conn.execute('''
            SELECT telegram_id, username, first_name, gharana_id, points_total, tier_level
            FROM users
            ORDER BY points_total DESC, id ASC
            LIMIT 10
        ''').fetchall()
        conn.close()
        
        msg = "🌟 <b>Maha Deepotsav Top 10 Lampbearers:</b>\n\n"
        medals = ["🥇", "🥈", "🥉"] + ["✨"] * 7
        for idx, r in enumerate(rows):
            clean_fn = re.sub(r'[\r\n\t]+', ' ', r['first_name']).strip() if r['first_name'] else "Lampbearer"
            safe_name = html.escape(clean_fn)
            u_tag = f"{safe_name} (ID: <code>{r['telegram_id']}</code>)"
            g_name = settings.GHARANAS.get(r['gharana_id'], "")
            msg += f"{medals[idx]} <b>#{idx+1}. {u_tag}</b> — <b>{r['points_total']} Pts</b>\n   <i>{get_tier_name(r['tier_level'])} • {g_name}</i>\n\n"
        delete_cache("bot_cmd_top")
        set_cache("bot_cmd_top", msg, ttl_seconds=10.0)
        await send_telegram_message(chat_id, msg)
        return

    elif text.startswith("/resetwicks"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        parts = text.split()
        if len(parts) != 2 or not parts[1].isdigit():
            await send_telegram_message(chat_id, "Usage: `/resetwicks <telegram_id>`")
            return
        target_id = int(parts[1])
        conn = get_db_connection()
        with conn:
            u = conn.execute("SELECT first_name FROM users WHERE telegram_id = ?", (target_id,)).fetchone()
            if not u:
                conn.close()
                await send_telegram_message(chat_id, f"❌ Player `{target_id}` not found.")
                return
            now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
            from app.game_engine import get_random_wick_cooldown
            next_cd = get_random_wick_cooldown()
            try:
                conn.execute("UPDATE users SET diya_wicks = ?, last_wick_regen = ?, wick_cooldown_seconds = ? WHERE telegram_id = ?", (settings.STAMINA_BANK_CAP, now_iso, next_cd, target_id))
            except Exception:
                conn.execute("UPDATE users SET diya_wicks = ?, last_wick_regen = ? WHERE telegram_id = ?", (settings.STAMINA_BANK_CAP, now_iso, target_id))
        conn.close()
        await send_telegram_message(chat_id, f"✅ Restored full Diya Wicks (10/10) for `{target_id}` ({u['first_name']}).")
        await send_bot_log(f"🪔 Admin `{user_id}` restored full wicks (10/10) for `{target_id}`.")
        return

    elif text in ("/backup", "/snapshot"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        await send_telegram_message(chat_id, "⏳ Generating complete database snapshot and dispatching to Recovery Group...")
        ok = await dispatch_backup_snapshot(reason=f"Manual Admin Request by {user_id}", target_chat_id=chat_id)
        if ok:
            await send_telegram_message(chat_id, "✅ Database backup snapshot dispatched successfully!")
        else:
            await send_telegram_message(chat_id, "⚠️ Backup generation encountered an issue. Check server logs.")
        return

    elif text.startswith("/restore"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        msg = (
            "📥 *Database Recovery / Restore Procedure*\n\n"
            "To restore the database from a backup JSON snapshot:\n"
            "1. Locate any `.json` backup file generated by `/backup` or automatic 6-hour backup.\n"
            "2. Send/upload that file directly to this bot chat.\n"
            "3. Set the file caption to `/restore`.\n\n"
            "⚠️ *Note*: Restoring will import all users, referrals, and community sparks from the snapshot."
        )
        await send_telegram_message(chat_id, msg)
        return

    elif text.startswith("/resetevent"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        parts = text.split()
        if len(parts) < 2 or parts[1].upper() != "CONFIRM":
            warn_msg = (
                f"⚠️ *CAUTION: Event Reset Requested!*\n\n"
                f"This will reset all player scores to 0, refill wicks to 10, clear game session history, "
                f"and reset community milestone sparks to Stage 0 for a brand new event run.\n\n"
                f"_All user registrations and Gharana house memberships will be preserved._\n\n"
                f"👉 To execute, type:\n`/resetevent CONFIRM`"
            )
            await send_telegram_message(chat_id, warn_msg)
            return

        # Automatic safety backup first dispatched to recovery group & admin chat
        await dispatch_backup_snapshot(reason=f"Pre-Reset Safety Snapshot by Admin {user_id}", target_chat_id=chat_id)

        # Perform reset
        reset_event_data()
        await send_telegram_message(
            chat_id,
            f"🔄 *Event Reset Complete!*\n\n"
            f"• All player scores reset to *0 Pts* (Tier 0: Diya Spark)\n"
            f"• All player Diya Wicks reset to *10/10*\n"
            f"• Daily Shubh Refills reset for all users\n"
            f"• Community Akhand Diya reset to *0 Sparks (Stage 0)*\n"
            f"• Gameplay history cleared for fresh event cycle\n\n"
            f"✨ The new event arena is ready for participants!"
        )
        await send_bot_log(f"🔄 *Event Reset Executed* by Admin `{user_id}`. Safety backup snapshot was dispatched.")
        return

    elif text.startswith(("/resetscores", "/resetpoints")):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        parts = text.split()
        if len(parts) < 2 or parts[1].upper() != "CONFIRM":
            warn_msg = (
                f"⚠️ *RESET SCORES REQUESTED (Keeps All Users & Referrals)*\n\n"
                f"This will:\n"
                f"• Reset all player scores to *0 Pts* (Tier 0: Diya Spark)\n"
                f"• Refill all players' Diya Wicks to *10/10*\n"
                f"• Reset community Akhand Jyoti to *0 Sparks (Stage 0)*\n"
                f"• Reset daily Shubh Muhurat refills\n"
                f"• Clear gameplay session history\n\n"
                f"🔒 *100% PRESERVED*:\n"
                f"• All registered users & Telegram usernames\n"
                f"• Gharana house assignments\n"
                f"• Group gate verification statuses\n"
                f"• All Diya Companion & referral bonds\n\n"
                f"👉 To execute for tomorrow's launch, type:\n`/resetscores CONFIRM`"
            )
            await send_telegram_message(chat_id, warn_msg)
            return

        # Automatic safety backup first
        await dispatch_backup_snapshot(reason=f"Pre-Score-Reset Safety Snapshot by Sudo {user_id}", target_chat_id=chat_id)

        res = reset_scores_keep_users()
        await send_telegram_message(
            chat_id,
            f"🔄 *Festival Scores Reset Complete!*\n\n"
            f"• All player scores reset to *0 Pts* for official launch!\n"
            f"• All Diya Wicks refilled to *10/10*\n"
            f"• Community Akhand Diya reset to *0 Sparks*\n"
            f"• Preserved Lampbearers: *{res['users_preserved']}*\n"
            f"• Preserved Referral Bonds: *{res['referrals_preserved']}*\n\n"
            f"✨ The competition arena is fresh and ready!"
        )
        await send_bot_log(f"🔄 Sudo `{user_id}` executed `/resetscores`. Scores reset; {res['users_preserved']} users and {res['referrals_preserved']} referrals preserved.")
        return

    elif text.startswith("/resetreferrals"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        parts = text.split()
        if len(parts) < 2 or parts[1].upper() != "CONFIRM":
            await send_telegram_message(
                chat_id,
                "⚠️ *RESET ALL REFERRALS*\n\nThis will clear all referral bonds, companion links, and reset all players' `referral_points_earned` to 0 so you can test freshly.\n\nType `/resetreferrals CONFIRM` to execute."
            )
            return
        from app.referral_engine import reset_all_referrals
        res = reset_all_referrals()
        await send_telegram_message(chat_id, f"✅ *Referrals Reset*: {res['message']}")
        await send_bot_log(f"🔄 Sudo `{user_id}` executed `/resetreferrals`. All referral records cleared.")
        return

    elif text in ("/refillallwicks", "/resetallwicks"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        res = refill_all_users_wicks()
        await send_telegram_message(chat_id, f"🪔 *All Wicks Refilled!* Restored full Diya Wicks (10/10) for all *{res['users_refilled']}* registered players.")
        await send_bot_log(f"🪔 Sudo `{user_id}` refilled wicks for all {res['users_refilled']} players.")
        return

    elif text in ("/resetshubh", "/resetallshubh"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        res = reset_all_shubh_refills()
        await send_telegram_message(chat_id, f"✨ *Shubh Muhurat Reset!* All *{res['users_reset']}* players can now claim their +5 wicks & points blessing again.")
        await send_bot_log(f"✨ Sudo `{user_id}` reset Shubh Muhurat refills for all {res['users_reset']} players.")
        return

    elif text in ("/cleandummy", "/purgedummy"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        await send_telegram_message(chat_id, "⏳ Purging all mock/test accounts and dummy sessions from database...")
        res = purge_dummy_data()
        await send_telegram_message(
            chat_id,
            f"🧹 *Dummy Accounts Purged Successfully!*\n\n"
            f"• Real Lampbearers Preserved: *{res['remaining_users']}*\n"
            f"• Valid Akhand Jyoti Sparks: *{res['sparks']:,} Sparks*\n"
            f"• All test and mock user records removed for official launch."
        )
        await send_bot_log(f"🧹 Admin `{user_id}` executed `/cleandummy`. Remaining players: {res['remaining_users']}.")
        return

    elif text == "/stats":
        cached_s = get_cache("bot_cmd_stats")
        if cached_s:
            await send_telegram_message(chat_id, cached_s)
            return
        conn = get_db_connection()
        total_users = conn.execute("SELECT COUNT(*) as c FROM users").fetchone()["c"]
        comm = conn.execute("SELECT total_sparks FROM community_state WHERE id = 1").fetchone()
        total_runs = conn.execute("SELECT COUNT(*) as c FROM game_sessions WHERE is_valid = 1").fetchone()["c"]
        three_pts = conn.execute("SELECT COUNT(*) as c FROM game_sessions WHERE score_awarded = 3 AND is_valid = 1").fetchone()["c"]
        two_pts = conn.execute("SELECT COUNT(*) as c FROM game_sessions WHERE score_awarded = 2 AND is_valid = 1").fetchone()["c"]
        one_pt = conn.execute("SELECT COUNT(*) as c FROM game_sessions WHERE score_awarded = 1 AND is_valid = 1").fetchone()["c"]
        companions = conn.execute("SELECT COUNT(*) as c FROM referrals WHERE is_companion = 1").fetchone()["c"]
        wick_gifts = conn.execute("SELECT COUNT(*) as c FROM partner_wick_gifts").fetchone()["c"]
        conn.close()
        
        sparks = comm["total_sparks"]
        target = settings.GLOBAL_MILESTONE_TARGET
        pct = min(100.0, (sparks / target) * 100)
        stage_num, stage_name = get_stage_info(sparks)
        
        stats_msg = (
            f"📊 *Maha Deepotsav Global Statistics*\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🪔 *Akhand Diya Progress*: `{sparks:,}` / `{target:,}` ({pct:.1f}%)\n"
            f"📍 *Current Stage*: {stage_name}\n"
            f"👥 *Total Lampbearers*: `{total_users:,}`\n"
            f"🎮 *Total Game Runs*: `{total_runs:,}`\n"
            f"   • Flawless (3 Pts): `{three_pts:,}`\n"
            f"   • Skilled (2 Pts): `{two_pts:,}`\n"
            f"   • Base (1 Pt): `{one_pt:,}`\n"
            f"🤝 *Bonded Companions*: `{companions:,}` pairs\n"
            f"🎁 *Companion Wicks Exchanged*: `{wick_gifts:,}`\n"
        )
        set_cache("bot_cmd_stats", stats_msg, ttl_seconds=10.0)
        await send_telegram_message(chat_id, stats_msg)
        return

    elif text in ("/house", "/mygharana"):
        gid = user["gharana_id"]
        g_name = settings.GHARANAS.get(gid, "Unknown")
        mantras = {
            1: ("Surya Gharana", "☀️", "Lighting the Path of Eternal Truth!"),
            2: ("Agni Gharana", "🔥", "The Pure Cleansing Fire of Transformation!"),
            3: ("Chandra Gharana", "🌙", "The Soothing Luminescence of Sacred Wisdom!"),
            4: ("Vayu Gharana", "💨", "The Unstoppable Current of Swift Victory!")
        }
        info = mantras.get(gid, (g_name, "🪔", "Light the eternal flame!"))
        
        conn = get_db_connection()
        row = conn.execute('''
            SELECT COUNT(*) as members, SUM(points_total) as pts, AVG(points_total) as avg_pts
            FROM users WHERE gharana_id = ?
        ''', (gid,)).fetchone()
        rank_rows = conn.execute('''
            SELECT gharana_id, AVG(points_total) as avg_pts
            FROM users GROUP BY gharana_id
        ''').fetchall()
        conn.close()
        
        sorted_ranks = sorted(rank_rows, key=lambda r: float(r["avg_pts"] or 0), reverse=True)
        house_rank = 1
        for idx, r in enumerate(sorted_ranks, 1):
            if r["gharana_id"] == gid:
                house_rank = idx
                break
                
        avg_house_pts = round(float(row['avg_pts'] or 0.0), 1)
        msg = (
            f"{info[1]} *Your Sacred House: {info[0]}*\n\n"
            f"📜 *House Motto*: _{info[2]}_\n"
            f"🏆 *House Standing*: Rank #{house_rank} of 4\n"
            f"👥 *House Members*: `{row['members']:,}`\n"
            f"⚡ *House Average*: *{avg_house_pts} Pts/member*\n"
            f"🔥 *Total House Sparks*: `{row['pts'] or 0:,}`\n\n"
            f"_Compete with honor and awaken the Akhand Diya for all!_"
        )
        await send_telegram_message(chat_id, msg)
        return

    elif text == "/tiers":
        from app.festival_engine import get_active_festival
        active_fest = get_active_festival()
        if active_fest == "arcade":
            ladder_text = (
                f"🏆 *Ordinal Legacy Arcade Milestone Ladder*\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🌟 *Tier 0: Arcade Rookie (0–499 Pts)* — Welcome Badge\n"
                f"🕹️ *Tier 1: Pixel Warrior (500 Pts)* — 🪙 Coins\n"
                f"🎯 *Tier 2: Combo Striker (1,500 Pts)* — 🔮 Pearl\n"
                f"⚡ *Tier 3: High Score Master (2,750 Pts)* — 🎟 Ticket\n"
                f"💎 *Tier 4: Cyber Grandmaster (4,000 Pts)* — 🐾 Pet\n"
                f"👑 *Tier 5: Arcade Sovereign (5,000+ Pts)* — 🏆 ALL REWARDS: 🪙 Coins + 🔮 Pearl + 🎟 Ticket + 🐾 Pet!\n\n"
                f"⚡ *Global Power Core 200,000 Energy (5 Stages):*\n"
                f"• 40,000 Energy — Stage 1 Clears 🪙 Coins\n"
                f"• 80,000 Energy — Stage 2 Clears 🔮 Pearls\n"
                f"• 120,000 Energy — Stage 3 Clears 🎟 Tickets\n"
                f"• 160,000 Energy — Stage 4 Clears 🐾 Pets\n"
                f"• 200,000 Energy — Stage 5 Clears All Combined Rewards!\n\n"
                f"_Earn 1 to 3 hard sparks per mini-game run to ascend the ladder!_"
            )
        elif active_fest == "christmas":
            ladder_text = (
                f"🏆 *Winter Wonderland Milestone Rewards Ladder*\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🌟 *Tier 0: Snow Cadet (0–499 Pts)* — Welcome Badge\n"
                f"⛄ *Tier 1: Frost Guardian (500 Pts)* — 🪙 Coins\n"
                f"🌨️ *Tier 2: Blizzard Ranger (1,500 Pts)* — 🔮 Pearl\n"
                f"❄️ *Tier 3: Ice Champion (2,750 Pts)* — 🎟 Ticket\n"
                f"💎 *Tier 4: Polar Grandmaster (4,000 Pts)* — 🐾 Pet\n"
                f"👑 *Tier 5: Winter Sovereign (5,000+ Pts)* — 🏆 ALL REWARDS: 🪙 Coins + 🔮 Pearl + 🎟 Ticket + 🐾 Pet!\n\n"
                f"❄️ *Community 200,000 Snowflakes (5 Stages):*\n"
                f"• 40,000 Snowflakes — Stage 1 Clears 🪙 Coins\n"
                f"• 80,000 Snowflakes — Stage 2 Clears 🔮 Pearls\n"
                f"• 120,000 Snowflakes — Stage 3 Clears 🎟 Tickets\n"
                f"• 160,000 Snowflakes — Stage 4 Clears 🐾 Pets\n"
                f"• 200,000 Snowflakes — Stage 5 Clears All Combined Rewards!\n\n"
                f"_Earn 1 to 3 snowflakes per mini-game run to ascend the ladder!_"
            )
        else:
            ladder_text = (
                f"🏆 *Maha Deepotsav Milestone Rewards Ladder*\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🌟 *Tier 0: Diya Spark (0–499 Pts)* — Welcome Badge\n"
                f"🪙 *Tier 1: Diya Sevak (500 Pts)* — 🪙 Coins\n"
                f"🔮 *Tier 2: Rangoli Artisan (1,500 Pts)* — 🔮 Pearl\n"
                f"🎟 *Tier 3: Spark Master (2,750 Pts)* — 🎟 Ticket\n"
                f"🐾 *Tier 4: Deep Mahant (4,000 Pts)* — 🐾 Pet\n"
                f"👑 *Tier 5: Akhand Sovereign (5,000+ Pts)* — 🏆 ALL REWARDS: 🪙 Coins + 🔮 Pearl + 🎟 Ticket + 🐾 Pet!\n\n"
                f"🔥 *Community 200,000 Sparks (5 Segments):*\n"
                f"• 40,000 Sparks — Segment 1 Clears 🪙 Coins\n"
                f"• 80,000 Sparks — Segment 2 Clears 🔮 Pearls\n"
                f"• 120,000 Sparks — Segment 3 Clears 🎟 Tickets\n"
                f"• 160,000 Sparks — Segment 4 Clears 🐾 Pets\n"
                f"• 200,000 Sparks — Segment 5 Clears All Combined Rewards!\n\n"
                f"_Earn 1 to 3 hard sparks per mini-game run to ascend the ladder!_"
            )
        await send_telegram_message(chat_id, ladder_text)
        return

    elif text in ("/mydata", "/profile", "/data"):
        conn = get_db_connection()
        with conn:
            update_user_stamina(conn, user_id)
            u = conn.execute("SELECT * FROM users WHERE telegram_id = ?", (user_id,)).fetchone()
            
            comp_row = conn.execute(
                '''SELECT u.first_name, u.username, u.tier_level
                   FROM referrals r
                   JOIN users u ON u.telegram_id = (
                       CASE WHEN r.referrer_id = ? THEN r.referred_id ELSE r.referrer_id END
                   )
                   WHERE (r.referrer_id = ? OR r.referred_id = ?) AND r.is_companion = 1''',
                (user_id, user_id, user_id)
            ).fetchone()
            
            total_refs = conn.execute("SELECT COUNT(*) as c FROM referrals WHERE referrer_id = ?", (user_id,)).fetchone()["c"]
            total_runs = conn.execute("SELECT COUNT(*) as c FROM game_sessions WHERE telegram_id = ? AND is_valid = 1", (user_id,)).fetchone()["c"]
            three_pts = conn.execute("SELECT COUNT(*) as c FROM game_sessions WHERE telegram_id = ? AND score_awarded = 3 AND is_valid = 1", (user_id,)).fetchone()["c"]
            two_pts = conn.execute("SELECT COUNT(*) as c FROM game_sessions WHERE telegram_id = ? AND score_awarded = 2 AND is_valid = 1", (user_id,)).fetchone()["c"]
            one_pt = conn.execute("SELECT COUNT(*) as c FROM game_sessions WHERE telegram_id = ? AND score_awarded = 1 AND is_valid = 1", (user_id,)).fetchone()["c"]
        conn.close()
        
        from app.festival_engine import get_active_festival
        active_fest = get_active_festival()
        tier = u["tier_level"]
        pts = u["points_total"]
        tier_name = get_tier_name(tier, active_fest)
        g_name = settings.GHARANAS.get(u["gharana_id"], "Surya Gharana")
        
        # Build reward progression
        rewards_status = []
        for t in [1, 2, 3, 4, 5]:
            req_pts = settings.TIER_THRESHOLDS[t]
            rew_sym = settings.TIER_REWARDS[t]
            if pts >= req_pts:
                rewards_status.append(f"• {rew_sym}: ✅ *Unlocked*")
            else:
                diff = req_pts - pts
                rewards_status.append(f"• {rew_sym}: 🔒 _({diff:,} more pts needed)_")
        rew_text = "\n".join(rewards_status)
        
        if comp_row:
            comp_display = comp_row['first_name'] or comp_row['username'] or f"Player {comp_row['telegram_id']}"
            comp_str = f"*{escape_md(comp_display)}*"
        else:
            comp_str = "_None yet (Use /squad)_" if active_fest == "arcade" else "_None yet (Use /shagun)_"
        today_str = datetime.date.today().isoformat()
        shubh_status = "✅ Claimed today" if u["shubh_refill_date"] == today_str else ("⚡ Available now (/refill)" if active_fest == "arcade" else "✨ Available now (/shubh)")
        
        safe_fname = escape_md(first_name)
        u_handle = f"@{username}" if username else "None"

        if active_fest == "arcade":
            mydata_msg = (
                f"👤 *PLAYER ARCADE DOSSIER: {safe_fname}*\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🆔 *Telegram ID*: `{user_id}`\n"
                f"🏷 *Username*: {u_handle}\n"
                f"⚔️ *Affiliated Clan*: *{g_name.replace('Gharana', 'Clan')}*\n"
                f"🛡 *Official Gate*: {'✅ Verified Gamer' if u['joined_groups'] else '⚠️ Unverified'}\n\n"
                f"⚡ *Arcade Sparks Contributed*: *{pts:,} Pts*\n"
                f"🏆 *Current Rank Tier*: *{tier_name} (Tier {tier})*\n\n"
                f"🎁 *Reward Milestones:*\n"
                f"{rew_text}\n\n"
                f"🔋 *Energy Stamina*: *{u['diya_wicks']}/10*\n"
                f"⚡ *Stamina Speed*: 1 energy every 1–3 mins randomly\n"
                f"🚀 *Daily Booster*: {shubh_status}\n\n"
                f"🎮 *Arcade Gameplay:*\n"
                f"• Completed Runs: *{total_runs}*\n"
                f"  - Flawless (3 Pts): `{three_pts}`\n"
                f"  - Skilled (2 Pts): `{two_pts}`\n"
                f"  - Base (1 Pt): `{one_pt}`\n\n"
                f"👥 *Squad & Duo Bonds:*\n"
                f"• Gaming Duo: {comp_str}\n"
                f"• Squad Recruits: *{total_refs}* ({u['referral_points_earned']}/{settings.MAX_REFERRAL_POINTS} pts)"
            )
        else:
            mydata_msg = (
                f"👤 *PLAYER EVENT DOSSIER: {safe_fname}*\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"🆔 *Telegram ID*: `{user_id}`\n"
                f"🏷 *Username*: {u_handle}\n"
                f"🏰 *Initiated House*: *{g_name}*\n"
                f"🛡 *Official Gate*: {'✅ Verified Member' if u['joined_groups'] else '⚠️ Unverified'}\n\n"
                f"🔥 *Sparks Contributed*: *{pts:,} Sparks*\n"
                f"🏆 *Current Rank Tier*: *{tier_name} (Tier {tier})*\n\n"
                f"🎁 *Reward Milestones:*\n"
                f"{rew_text}\n\n"
                f"🪔 *Diya Wicks*: *{u['diya_wicks']}/10*\n"
                f"⚡ *Stamina Speed*: 1 wick every 1–3 mins randomly\n"
                f"✨ *Daily Shubh Muhurat*: {shubh_status}\n\n"
                f"🎮 *Festival Gameplay:*\n"
                f"• Completed Runs: *{total_runs}*\n"
                f"  - Flawless (3 Pts): `{three_pts}`\n"
                f"  - Skilled (2 Pts): `{two_pts}`\n"
                f"  - Base (1 Pt): `{one_pt}`\n\n"
                f"🤝 *Community Bonds:*\n"
                f"• Diya Companion: {comp_str}\n"
                f"• Friends Invited: *{total_refs}* ({u['referral_points_earned']}/{settings.MAX_REFERRAL_POINTS} pts)"
            )
        from app.festival_engine import get_active_festival
        active_fest = get_active_festival()
        if active_fest == "arcade":
            kb = {
                "inline_keyboard": [
                    [{"text": "🕹️ Play Arcade Hub", "callback_data": f"cmd_arcade:{user_id}"},
                     {"text": "🚀 Launch Mini-App", "web_app": {"url": settings.MINI_APP_URL.rstrip("/") + "/arena"}}],
                    [{"text": "🎲 Play Ludo (2–8P)", "callback_data": f"ludo_prompt:{user_id}"},
                     {"text": "🔴 Connect 4", "callback_data": f"c4_prompt:{user_id}"}],
                    [{"text": "⚡ 2048 Satoshis", "callback_data": f"2048_start:{user_id}"},
                     {"text": "🔤 Crypto Wordle", "callback_data": f"wordle_start:{user_id}"}],
                    [{"text": "🤝 Invite Friends", "callback_data": f"cmd_shagun:{user_id}"},
                     {"text": "🎁 Daily Energy Refill", "callback_data": f"cmd_shubh:{user_id}"}]
                ]
            }
        else:
            kb = {
                "inline_keyboard": [
                    [{"text": "Play Mini-Games", "callback_data": f"menu_play:{user_id}"},
                     {"text": "Launch Mini-App", "web_app": {"url": settings.MINI_APP_URL.rstrip("/") + "/arena"}}],
                    [{"text": "Invite Friends", "callback_data": f"cmd_shagun:{user_id}"},
                     {"text": "Daily Refill", "callback_data": f"cmd_shubh:{user_id}"}]
                ]
            }
        await send_telegram_message(chat_id, mydata_msg, kb)
        return

    elif text in ("/syncbot", "/synccommands", "/sync"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        ok = await sync_telegram_bot_commands()
        from app.festival_engine import get_active_festival
        curr_fest = get_active_festival()
        if ok:
            await send_telegram_message(chat_id, f"✅ *Telegram Bot Commands Synchronized!* (Theme: `{curr_fest}`)\n\nAll player commands for `{curr_fest}` season are now registered with Telegram Bot API across DM & groups.")
        else:
            await send_telegram_message(chat_id, "⚠️ Failed to sync commands. Check bot token or server logs.")
        return

    elif text == "/restart":
        if not is_sudo(user_id):
            await send_telegram_message(chat_id, "⛔ <b>Access Denied</b>: Sudo owner privileges required.")
            return
        import subprocess
        repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        try:
            proc = subprocess.run(["git", "pull", "--ff-only"], cwd=repo_root, capture_output=True, text=True, timeout=30)
            out = (proc.stdout or proc.stderr or "No output").strip()[:1000]
            if proc.returncode != 0:
                await send_telegram_message(chat_id, f"⚠️ <b>git pull failed</b> (exit {proc.returncode}):\n<pre>{html.escape(out)}</pre>")
                return
            await send_telegram_message(chat_id, f"🔄 <b>Updates fetched!</b>\n<pre>{html.escape(out)}</pre>\n\nRestarting bot process now...")
        except Exception as e:
            await send_telegram_message(chat_id, f"⚠️ <b>Restart aborted:</b> {html.escape(str(e))}")
            return
        async def _delayed_exit():
            await asyncio.sleep(1.0)
            os._exit(0)
        asyncio.create_task(_delayed_exit())
        return

    elif text == "/syncreferrals":
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return
        from app.referral_engine import reconcile_all_referrals
        res = reconcile_all_referrals()
        await send_telegram_message(chat_id, f"✅ *Referral Reconciliation Complete*: Synced {res['synced_users']} user accounts with exact referral table records.")
        return

    elif text.startswith(("/recoverscores", "/restorescores", "/syncscores")):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return

        from app.game_engine import reconcile_and_recover_scores
        res = reconcile_and_recover_scores()

        audited = res["total_users_audited"]
        rec_count = res["users_recovered_count"]
        pts_rec = res["total_points_recovered"]
        new_comm = res["new_community_sparks"]

        msg = (
            "🛡️ <b>FESTIVAL SCORE RECOVERY AUDIT COMPLETE</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"• <b>Players Audited</b>: <code>{audited:,}</code>\n"
            f"• <b>Accounts Restored</b>: <code>{rec_count:,}</code>\n"
            f"• <b>Total Points Recovered</b>: <code>+{pts_rec:,} Sparks</code>\n"
            f"• <b>Maha Akhand Jyoti Beacon</b>: <code>{new_comm:,} Sparks</code>\n\n"
        )

        if rec_count > 0:
            msg += "🏆 <b>Restored Players Breakdown:</b>\n\n"
            for idx, r in enumerate(res["recovered_users"][:10], 1):
                u_tag = f"@{r['username']}" if r['username'] else html.escape(r['first_name'])
                msg += (
                    f"<b>{idx}. {u_tag}</b> (<code>{r['telegram_id']}</code>)\n"
                    f"   <code>{r['old_points']:,}</code> ➔ <b>{r['new_points']:,} Pts</b> "
                    f"(<b>+{r['points_recovered']:,} Pts</b>) | Tier {r['new_tier']}\n\n"
                )
            if rec_count > 10:
                msg += f"<i>...and {rec_count - 10} more players restored.</i>\n\n"
        else:
            msg += "✨ <i>All player scores are 100% synchronized! No points were lost or clipped.</i>\n\n"

        msg += "🔒 <i>Zero-Data-Loss Guarantee: Every valid game session and drop reward has been verified and permanently credited.</i>"

        await send_telegram_message(chat_id, msg)
        await send_bot_log(f"🛡️ <b>[SCORE AUDIT COMPLETE]</b> Admin <code>{user_id}</code> ran <code>/recoverscores</code>: Restored <b>{rec_count}</b> accounts with <b>+{pts_rec:,} Pts</b>! Community: <b>{new_comm:,} Sparks</b>.")
        return

    elif text.startswith(("/fixscores", "/rollbackscores")):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return

        from app.game_engine import rollback_and_fix_scores
        res = rollback_and_fix_scores()

        adj_count = res["adjusted_users_count"]
        excess_rem = res["total_excess_removed"]
        restored_comm = res["restored_community_sparks"]

        msg = (
            "🛡️ <b>SCORE CORRECTION & ROLLBACK EXECUTED</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"• <b>Inflated Accounts Corrected</b>: <code>{adj_count}</code>\n"
            f"• <b>Erroneous Points Removed</b>: <code>-{excess_rem:,} Pts</code>\n"
            f"• <b>Restored Community Sparks</b>: <code>{restored_comm:,} Sparks</code>\n\n"
        )

        if adj_count > 0:
            msg += "🏆 <b>Corrected Player Rosters:</b>\n\n"
            for idx, r in enumerate(res["adjusted_users"][:10], 1):
                u_tag = f"@{r['username']}" if r['username'] else html.escape(r['first_name'])
                msg += (
                    f"<b>{idx}. {u_tag}</b> (<code>{r['telegram_id']}</code>)\n"
                    f"   <code>{r['inflated_points']:,}</code> ➔ <b>{r['corrected_points']:,} Pts</b> "
                    f"(<b>-{r['excess_removed']:,} Pts</b>) | Rush Earned: +{r['rush_points_earned']} Pts\n\n"
                )
        else:
            msg += "✨ <i>No inflated accounts found. All scores are already correct.</i>\n\n"

        await send_telegram_message(chat_id, msg)
        await send_bot_log(f"🛡️ <b>[SCORE CORRECTION]</b> Admin <code>{user_id}</code> ran <code>/fixscores</code>: Adjusted <b>{adj_count}</b> accounts, removed <b>-{excess_rem:,} Pts</b>. Restored Community: <b>{restored_comm:,} Sparks</b>.")
        return

    elif text.startswith(("/recoverextra", "/restorediff")):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ *Access Denied*: Admin privileges required.")
            return

        from app.game_engine import recover_exact_deleted_points
        res = recover_exact_deleted_points()

        msg = (
            "🛡️ <b>EXACT DIFFERENCE RECOVERY EXECUTED</b>\n"
            "━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"• <b>Community Sparks Added</b>: <code>+{res['community_sparks_added']} Sparks</code>\n"
            f"• <b>New Community Akhand Total</b>: <code>{res['new_community_sparks']:,} Sparks</code>\n"
            f"• <b>Players Adjusted</b>: <code>{res['users_adjusted']}</code>\n\n"
        )
        if res.get("details"):
            msg += "🏆 <b>Restored Active Players:</b>\n\n"
            for idx, d in enumerate(res["details"][:10], 1):
                name = d.get("first_name") or f"Player {d['telegram_id']}"
                msg += f"<b>{idx}. {html.escape(name)}</b> (<code>{d['telegram_id']}</code>): <code>{d['old_points']:,}</code> ➔ <b>{d['new_points']:,} Pts</b> (<b>+{d['points_restored']} Pts</b>)\n"
        await send_telegram_message(chat_id, msg)
        await send_bot_log(f"🛡️ <b>[POINTS RESTORED]</b> Admin <code>{user_id}</code> ran <code>/recoverextra</code>: Added +449 Sparks. Community: {res['new_community_sparks']:,} Sparks.")
        return

    elif text in ("/stopevent", "/pauseevent"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ <b>Access Denied</b>: Admin privileges required.")
            return
        from app.database import set_event_paused
        set_event_paused(True)
        delete_cache("api_community_state")
        msg = (
            "⏸️ <b>Maha Deepotsav Games Frozen</b>\n\n"
            "All game plays across Telegram Chat and the Web Mini-App have been paused for score auditing.\n\n"
            "• Players can still view their final stats via /mydata and /top, but cannot start new game runs.\n"
            "• Use /auditscores to inspect the final score audit.\n"
            "• Use /tierusers &lt;level&gt; to list winners by tier.\n"
            "• Use /exportrewards to download the complete CSV winners list.\n"
            "• Use /resumeevent to unfreeze when ready."
        )
        await send_telegram_message(chat_id, msg)
        await send_bot_log(f"⏸️ <b>Event Frozen</b>: Admin `{user_id}` paused game plays for final score audit.")
        return

    elif text in ("/resumeevent", "/startevent", "/unpauseevent"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ <b>Access Denied</b>: Admin privileges required.")
            return
        from app.database import set_event_paused
        set_event_paused(False)
        delete_cache("api_community_state")
        msg = (
            "▶️ <b>Maha Deepotsav Games Resumed</b>\n\n"
            "Game plays in Chat and Mini-App are now active again!"
        )
        await send_telegram_message(chat_id, msg)
        await send_bot_log(f"▶️ <b>Event Resumed</b>: Admin `{user_id}` unpaused game plays.")
        return

    elif text in ("/adminstats", "/userstats", "/playerstats", "/eventstats") or text.startswith(("/adminstats ", "/userstats ", "/playerstats ", "/eventstats ")):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ <b>Access Denied</b>: Admin privileges required.")
            return

        conn = get_db_connection()
        total_users = conn.execute("SELECT COUNT(*) as c FROM users").fetchone()["c"]
        active_users = conn.execute("SELECT COUNT(*) as c FROM users WHERE points_total > 0").fetchone()["c"]
        verified_users = conn.execute("SELECT COUNT(*) as c FROM users WHERE joined_groups = 1").fetchone()["c"]
        
        unique_gamers = conn.execute("SELECT COUNT(DISTINCT telegram_id) as c FROM game_sessions WHERE is_valid = 1").fetchone()["c"]
        total_sessions = conn.execute("SELECT COUNT(*) as c FROM game_sessions WHERE is_valid = 1").fetchone()["c"]
        three_pts = conn.execute("SELECT COUNT(*) as c FROM game_sessions WHERE score_awarded = 3 AND is_valid = 1").fetchone()["c"]
        two_pts = conn.execute("SELECT COUNT(*) as c FROM game_sessions WHERE score_awarded = 2 AND is_valid = 1").fetchone()["c"]
        one_pt = conn.execute("SELECT COUNT(*) as c FROM game_sessions WHERE score_awarded = 1 AND is_valid = 1").fetchone()["c"]
        game_points = conn.execute("SELECT COALESCE(SUM(score_awarded), 0) as s FROM game_sessions WHERE is_valid = 1").fetchone()["s"]

        comm = conn.execute("SELECT total_sparks, target_sparks FROM community_state WHERE id = 1").fetchone()
        total_sparks = comm["total_sparks"] if comm else 0
        target_sparks = comm["target_sparks"] if comm else settings.GLOBAL_MILESTONE_TARGET
        comm_pct = min(100.0, (total_sparks / max(1, target_sparks)) * 100)
        stage_num, stage_name = get_stage_info(total_sparks)

        total_bank_points = conn.execute("SELECT COALESCE(SUM(points_total), 0) as s FROM users").fetchone()["s"]
        total_ref_points = conn.execute("SELECT COALESCE(SUM(referral_points_earned), 0) as s FROM users").fetchone()["s"]
        companions = conn.execute("SELECT COUNT(*) as c FROM referrals WHERE is_companion = 1").fetchone()["c"]

        today_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
        today_shubh = conn.execute("SELECT COUNT(*) as c FROM users WHERE shubh_refill_date = ?", (today_str,)).fetchone()["c"]

        tier_counts = conn.execute("SELECT tier_level, COUNT(*) as c FROM users GROUP BY tier_level").fetchall()
        tc_dict = {row["tier_level"]: row["c"] for row in tier_counts}

        gharana_stats = conn.execute(
            "SELECT gharana_id, COUNT(*) as members, COALESCE(SUM(points_total), 0) as total_pts FROM users GROUP BY gharana_id ORDER BY total_pts DESC"
        ).fetchall()

        top_mvps = conn.execute(
            "SELECT telegram_id, username, first_name, points_total, tier_level FROM users ORDER BY points_total DESC LIMIT 5"
        ).fetchall()
        
        from app.database import is_event_paused
        paused = is_event_paused()
        conn.close()

        status_str = "⏸️ <b>PAUSED FOR AUDIT</b>" if paused else "🟢 <b>ACTIVE & RUNNING</b>"
        active_pct = (active_users / total_users * 100) if total_users > 0 else 0.0

        lines = [
            "📊 <b>MAHA DEEPOTSAV — COMPREHENSIVE EVENT & USER AUDIT</b>",
            "━━━━━━━━━━━━━━━━━━━━━━━━━━",
            f"⚡ <b>Event State</b>: {status_str}",
            f"🔥 <b>Community Akhand Diya</b>: <code>{total_sparks:,} / {target_sparks:,} Sparks</code> (<b>{comm_pct:.1f}%</b>)",
            f"📍 <b>Milestone Stage</b>: <code>{stage_name}</code> (Stage {stage_num})\n",
            
            "👥 <b>USER PARTICIPATION STATS:</b>",
            f"• Total Registered: <b>{total_users:,} players</b>",
            f"• Active Scoring Users: <b>{active_users:,} players</b> (<b>{active_pct:.1f}%</b>)",
            f"• Zero-Score Inactive: <b>{(total_users - active_users):,} players</b>",
            f"• Group-Verified Members: <b>{verified_users:,} players</b>",
            f"• Unique Game Players: <b>{unique_gamers:,} players</b>\n",

            "🎯 <b>TOTAL CONTRIBUTIONS DONE:</b>",
            f"• Total Sparks Generated: <b>{total_sparks:,} Sparks</b>",
            f"• Total Points in Player Banks: <b>{total_bank_points:,} Pts</b>",
            f"• Game Runs Completed: <b>{total_sessions:,} runs</b> (<b>{game_points:,} Pts</b>)",
            f"   - 🌟 Flawless (3 Pts): <code>{three_pts:,}</code>",
            f"   - ✨ Skilled (2 Pts): <code>{two_pts:,}</code>",
            f"   - 🪔 Base (1 Pt): <code>{one_pt:,}</code>",
            f"• Referral Points Earned: <b>{total_ref_points:,} Pts</b> (<b>{companions:,}</b> bonded pairs)",
            f"• Today's Shubh Muhurat Claims: <b>{today_shubh:,} players</b>\n",

            "🏛️ <b>GHARANA CONTRIBUTIONS:</b>"
        ]

        gharana_names = {1: "☀️ Surya Gharana", 2: "🔥 Agni Gharana", 3: "🌙 Chandra Gharana", 4: "💨 Vayu Gharana"}
        for g in gharana_stats:
            g_name = gharana_names.get(g["gharana_id"], f"Gharana {g['gharana_id']}")
            lines.append(f"• {g_name}: <b>{g['total_pts']:,} Pts</b> ({g['members']:,} members)")

        lines.append("\n🎖️ <b>TIER LADDER DISTRIBUTION:</b>")
        lines.append(f"• Tier 5 (5,000+ Pts): <b>{tc_dict.get(5, 0):,}</b>")
        lines.append(f"• Tier 4 (4,000–4,999): <b>{tc_dict.get(4, 0):,}</b>")
        lines.append(f"• Tier 3 (2,750–3,999): <b>{tc_dict.get(3, 0):,}</b>")
        lines.append(f"• Tier 2 (1,500–2,749): <b>{tc_dict.get(2, 0):,}</b>")
        lines.append(f"• Tier 1 (500–1,499): <b>{tc_dict.get(1, 0):,}</b>")
        lines.append(f"• Tier 0 (0–499): <b>{tc_dict.get(0, 0):,}</b>\n")

        lines.append("🌟 <b>TOP 5 CONTRIBUTORS:</b>")
        medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣"]
        if not top_mvps:
            lines.append("<i>No scores recorded yet.</i>")
        else:
            for idx, mvp in enumerate(top_mvps):
                m = medals[idx] if idx < len(medals) else f"{idx+1}."
                if mvp["username"]:
                    name = f"@{mvp['username'].lstrip('@')}"
                elif mvp["first_name"]:
                    clean_mname = re.sub(r'[\r\n\t]+', ' ', mvp['first_name']).strip()
                    name = clean_mname or f"ID {mvp['telegram_id']}"
                else:
                    name = f"ID {mvp['telegram_id']}"
                contrib_pct = (mvp["points_total"] / total_sparks * 100) if total_sparks > 0 else 0.0
                lines.append(f"{m} <b>{html.escape(name)}</b> (<code>{mvp['telegram_id']}</code>): <b>{mvp['points_total']:,} Pts</b> ({contrib_pct:.1f}% of sparks)")

        lines.append("\n👉 Run <code>/exportrewards</code> to export complete user dataset as CSV.")
        await send_telegram_message(chat_id, "\n".join(lines))
        return

    elif text in ("/eventstatus", "/pausestatus"):
        from app.database import is_event_paused
        paused = is_event_paused()
        conn = get_db_connection()
        total_p = conn.execute("SELECT COUNT(*) as c FROM users").fetchone()["c"]
        active_p = conn.execute("SELECT COUNT(*) as c FROM users WHERE points_total > 0").fetchone()["c"]
        comm = conn.execute("SELECT total_sparks FROM community_state WHERE id = 1").fetchone()
        conn.close()
        sparks = comm["total_sparks"] if comm else 0
        status_str = "⏸️ <b>PAUSED FOR AUDIT</b>" if paused else "🟢 <b>ACTIVE & RUNNING</b>"
        msg = (
            f"📊 <b>Maha Deepotsav Arena Status</b>\n\n"
            f"• State: {status_str}\n"
            f"• Total Registered: <b>{total_p:,} Players</b>\n"
            f"• Active Scoring: <b>{active_p:,} Players</b>\n"
            f"• Total Sparks: <b>{sparks:,} Sparks</b>\n\n"
            f"{'👉 Games are currently frozen for auditing.' if paused else '👉 Games are actively playable in chat and mini-app.'}\n\n"
            f"💡 <i>Admin tip: Use /adminstats for complete deep-dive participation & contribution analytics.</i>"
        )
        await send_telegram_message(chat_id, msg)
        return

    elif text == "/auditscores":
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ <b>Access Denied</b>: Admin privileges required.")
            return
        conn = get_db_connection()
        top_players = conn.execute(
            "SELECT telegram_id, username, first_name, points_total, tier_level, gharana_id FROM users ORDER BY points_total DESC LIMIT 10"
        ).fetchall()
        tier_counts = conn.execute(
            "SELECT tier_level, COUNT(*) as c FROM users GROUP BY tier_level ORDER BY tier_level DESC"
        ).fetchall()
        comm = conn.execute("SELECT total_sparks, target_sparks FROM community_state WHERE id = 1").fetchone()
        conn.close()
        
        tc_dict = {row["tier_level"]: row["c"] for row in tier_counts}
        stage_num, stage_name = get_stage_info(comm["total_sparks"])
        
        lines = [
            "🏆 <b>FINAL SCORE AUDIT & WINNERS BREAKDOWN</b>\n",
            f"🔥 <b>Community Akhand Diya</b>: <code>{comm['total_sparks']:,} / {comm['target_sparks']:,} Sparks</code>",
            f"✨ <b>Community Stage</b>: <code>{stage_name}</code> (Stage {stage_num})\n",
            "🎖️ <b>Lampbearers by Tier</b>:",
            f"• Tier 5 (5,000+ Pts): <b>{tc_dict.get(5, 0)}</b> guardians",
            f"• Tier 4 (4,000–4,999): <b>{tc_dict.get(4, 0)}</b> lampbearers",
            f"• Tier 3 (2,750–3,999): <b>{tc_dict.get(3, 0)}</b> artisans",
            f"• Tier 2 (1,500–2,749): <b>{tc_dict.get(2, 0)}</b> initiates",
            f"• Tier 1 (500–1,499): <b>{tc_dict.get(1, 0)}</b> novices",
            f"• Tier 0 (0–499): <b>{tc_dict.get(0, 0)}</b> wanderers\n",
            "🌟 <b>Top 10 Final Standings</b>:"
        ]
        medals = ["🥇", "🥈", "🥉", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]
        for idx, p in enumerate(top_players):
            m = medals[idx] if idx < len(medals) else f"{idx+1}."
            if p["username"]:
                name = f"@{p['username'].lstrip('@')}"
            elif p["first_name"]:
                clean_pname = re.sub(r'[\r\n\t]+', ' ', p['first_name']).strip()
                name = clean_pname or f"Player {p['telegram_id']}"
            else:
                name = f"Player {p['telegram_id']}"
            lines.append(f"{m} <b>{html.escape(name)}</b> — <code>{p['points_total']} Pts</code> (Tier {p['tier_level']})")
        
        lines.append("\n👉 Run <code>/exportrewards</code> to download complete CSV spreadsheet!")
        await send_telegram_message(chat_id, "\n".join(lines))
        return

    elif text.startswith("/tierusers") or text.startswith("/tierplayers"):
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ <b>Access Denied</b>: Admin privileges required.")
            return
        parts = text.split()
        if len(parts) < 2 or not parts[1].isdigit():
            await send_telegram_message(chat_id, "Usage: <code>/tierusers &lt;tier_level&gt;</code> (e.g. <code>/tierusers 5</code>)")
            return
        t_level = int(parts[1])
        t_name = get_tier_name(t_level)
        conn = get_db_connection()
        rows = conn.execute(
            "SELECT telegram_id, username, first_name, points_total FROM users WHERE tier_level = ? ORDER BY points_total DESC LIMIT 50",
            (t_level,)
        ).fetchall()
        total_in_tier = conn.execute("SELECT COUNT(*) as c FROM users WHERE tier_level = ?", (t_level,)).fetchone()["c"]
        conn.close()
        
        lines = [f"🏅 <b>Lampbearers in Tier {t_level}: {t_name}</b> (Total: {total_in_tier})\n"]
        if not rows:
            lines.append("<i>No players in this tier yet.</i>")
        else:
            for idx, r in enumerate(rows, 1):
                if r["username"]:
                    u_tag = f"@{r['username'].lstrip('@')}"
                elif r["first_name"]:
                    clean_rname = re.sub(r'[\r\n\t]+', ' ', r['first_name']).strip()
                    u_tag = clean_rname or f"ID {r['telegram_id']}"
                else:
                    u_tag = f"ID {r['telegram_id']}"
                lines.append(f"{idx}. <b>{html.escape(u_tag)}</b> (<code>{r['telegram_id']}</code>): <b>{r['points_total']} Pts</b>")
        if total_in_tier > 50:
            lines.append(f"\n<i>...and {total_in_tier - 50} more. Use /exportrewards for full list.</i>")
        await send_telegram_message(chat_id, "\n".join(lines))
        return

    elif text == "/exportrewards":
        if not is_admin(user_id):
            await send_telegram_message(chat_id, "⛔ <b>Access Denied</b>: Admin privileges required.")
            return
        await send_telegram_message(chat_id, "⏳ Generating rewards CSV export...")
        from app.routes.admin_routes import export_rewards_rows
        rows = export_rewards_rows()
        csv_lines = ["Rank,Telegram ID,Username,First Name,Points Total,Tier Level,Tier Name,Reward Category,Reward Details"]
        for r in rows:
            uname = r.username or ""
            fname = (r.first_name or "").replace(",", " ")
            details = (r.details or "").replace(",", ";")
            csv_lines.append(f"{r.rank},{r.telegram_id},{uname},{fname},{r.points_total},{r.tier_level},{r.tier_name},{r.reward_category},{details}")
        csv_bytes = "\n".join(csv_lines).encode("utf-8")
        now_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
        filename = f"ordinal_event_rewards_{now_str}.csv"
        await send_telegram_document(chat_id, csv_bytes, filename, f"📊 <b>Ordinal Legacy Event Rewards Export</b> ({len(rows)} players)")
        await send_bot_log(f"📊 <b>Rewards Exported</b>: Admin `{user_id}` generated rewards CSV ({len(rows)} players).")
        return

    elif text in ("/commands", "/cmds"):
        from app import command_registry as _cr
        _role = _cr.role_of(user_id, is_admin(user_id), is_sudo(user_id))
        for _pg in _cr.commands_pages(_role):
            await send_telegram_message(chat_id, _pg)
        return

    elif text in ("/help", "/menu"):
        from app.festival_engine import get_active_festival
        active_fest = get_active_festival()
        if active_fest == "christmas":
            help_text = (
                f"🎄 <b>WINTER WONDERLAND: COMMAND GUIDE</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
                f"❄️ <b>Winter Mini-Games & Duels:</b>\n"
                f"• `/bet` — Bet Arena • `/ludo` • `/c4` • `/2048` • `/wordle`\n"
                f"• `/refill` or `/shubh` — Claim Santa's daily gift (+5 Snow Energy)\n"
                f"• `/gift` • `/mydata` • `/top` • `/status` • `/tiers` • `/festival`"
            )
        elif active_fest == "diwali":
            help_text = (
                f"🪔 <b>MAHA DEEPOTSAV: COMMAND GUIDE</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
                f"• `/play` — Play Chakri Whirl, Rangoli & Mithai (`/chakri`, `/rangoli`, `/mithai`)\n"
                f"• `/status` — View Akhand Jyoti community sparks\n"
                f"• `/shubh` • `/gift` • `/clash` • `/mydata` • `/top` • `/house` • `/boost` • `/tiers` • `/shagun` • `/festival`"
            )
        else:
            from app import command_registry as _cr
            help_text = _cr.arena_help_text(settings.DEPOSIT_ACCOUNT_ID, settings.DEPOSIT_ACCOUNT_USERNAME)
        if active_fest in ("christmas", "diwali"):
            help_text += "\n\n🎰 <b>Bet Arena</b>: <code>/bet</code> · <code>/blackjack</code> · <code>/roulette</code> · <code>/wallet</code> · <code>/convert</code> · <code>/commands</code>"
        _hk = {"inline_keyboard": ([[{"text": "🎰 Open Arena app", "web_app": {"url": settings.MINI_APP_URL.rstrip("/") + "/arena"}}]] if is_private else []) + [[{"text": "🎮 Games menu", "callback_data": "bet_menu:all"}, {"text": "📊 True odds", "callback_data": "noop_odds"}]]}
        await send_telegram_message(chat_id, help_text, _hk)
        return

    else:
        # 1) Verified Forward Auto-Credit:
        # Telegram blocks bots from seeing other bots' group messages directly,
        # so when a player FORWARDS @OrdinalLegacybot's confirmation message to Bot DM
        # (e.g. "<Name> sent 500 tickets 🎟 to OL Finance"), verify forward_from == OrdinalLegacybot and credit!
        fwd_from = message.get("forward_from") or message.get("forward_origin", {}).get("sender_user", {})
        fwd_uname = (fwd_from.get("username") or "").strip().lstrip("@").lower()
        sender_uname = (from_user.get("username") or "").strip().lstrip("@").lower()
        is_bot_transfer_msg = (fwd_uname == "ordinallegacybot") or (not is_private and (sender_uname == "ordinallegacybot" or from_user.get("is_bot")))

        if text and is_bot_transfer_msg:
            m_bot = re.search(
                r"(.+?)\s+sent\s+(\d+(?:\.\d+)?)\s+(pearls?|tickets?)\s+.*?\bto\s+(ol\s*finance|hang|@?ordinal_finance|8687313323)\b",
                text,
                re.IGNORECASE
            )
            if m_bot:
                sender_label = m_bot.group(1).strip()
                amt = float(m_bot.group(2))
                r_type = "pearls" if m_bot.group(3).lower().startswith("p") else "tickets"
                target_uid = user_id if fwd_uname == "ordinallegacybot" else None
                if not target_uid:
                    reply_msg = message.get("reply_to_message")
                    if reply_msg and reply_msg.get("from", {}).get("id") and not reply_msg["from"].get("is_bot"):
                        target_uid = reply_msg["from"]["id"]
                    else:
                        conn = get_db_connection()
                        try:
                            clean_lbl = sender_label.lstrip("@").strip()
                            u_row = conn.execute(
                                "SELECT telegram_id FROM users WHERE LOWER(username) = LOWER(?) OR first_name = ? ORDER BY id DESC LIMIT 1",
                                (clean_lbl, sender_label)
                            ).fetchone()
                            if u_row:
                                target_uid = u_row["telegram_id"]
                        finally:
                            conn.close()
                if target_uid:
                    try:
                        from app.betting_engine import admin_credit_user_resource
                        res = admin_credit_user_resource(target_uid, r_type, amt, settings.DEPOSIT_ACCOUNT_ID, f"Verified @OrdinalLegacybot Transfer to {m_bot.group(4)}")
                        icon = settings.SUPPORTED_RESOURCES[r_type]["icon"]
                        await send_telegram_message(
                            chat_id,
                            f"⚡ <b>INSTANT DEPOSIT CREDITED!</b>\n"
                            f"• Player: <b>{html.escape(sender_label)}</b> (<code>{target_uid}</code>)\n"
                            f"• Added: <b>+{amt:g} {icon} {r_type.title()}</b>\n"
                            f"• 💰 New Vault Balance: <b>{res['new_balance']} {icon}</b>"
                        )
                        await send_bot_log(f"⚡ <b>[AUTO DEPOSIT]</b> <code>{target_uid}</code> credited <b>+{amt:g} {icon}</b> via verified @OrdinalLegacybot forward.")
                        return
                    except Exception:
                        pass

        # 2) Instant Group Deposit Auto-Credit Listener (Reply by @OrdinaL_Finance or Admin):
        is_official_deposit_acct = (user_id == settings.DEPOSIT_ACCOUNT_ID) or (sender_uname == "ordinal_finance") or is_admin(user_id)
        if not is_private and is_official_deposit_acct:
            reply_msg = message.get("reply_to_message")
            reply_from = reply_msg.get("from", {}) if reply_msg else {}
            target_uid = reply_from.get("id")
            if target_uid and not reply_from.get("is_bot") and text:
                m = re.search(r"(?:^|\s)\+?(\d+(?:\.\d+)?)\s*(p|pearls?|t|tickets?)\b", text.lower())
                if m and any(kw in text.lower() for kw in ("+", "sent", "transfer", "credit", "received", "dep")):
                    amt = float(m.group(1))
                    r_raw = m.group(2)
                    r_type = "pearls" if r_raw.startswith("p") else "tickets"
                    try:
                        from app.betting_engine import admin_credit_user_resource
                        res = admin_credit_user_resource(target_uid, r_type, amt, user_id, "Instant Group Deposit Verified")
                        icon = settings.SUPPORTED_RESOURCES[r_type]["icon"]
                        t_name = html.escape(reply_from.get("first_name", f"Player_{target_uid}"))
                        await send_telegram_message(
                            chat_id,
                            f"⚡ <b>INSTANT DEPOSIT CREDITED!</b>\n"
                            f"• Player: <b>{t_name}</b> (<code>{target_uid}</code>)\n"
                            f"• Added: <b>+{amt} {icon} {r_type.title()}</b>\n"
                            f"• 💰 New Vault Balance: <b>{res['new_balance']} {icon}</b>"
                        )
                        return
                    except Exception:
                        pass

        # Ignore random chatter in groups and private chat.
        # Only notify for unrecognized slash commands in private chat.
        if is_private and text.startswith("/"):
            await send_telegram_message(chat_id, "❓ *Unrecognized Command*: Type /help to view all Bet Arena commands.")
        return

async def handle_bot_callback_query(callback_query: Dict[str, Any]):
    callback_id = callback_query.get("id")
    from_user = callback_query.get("from", {})
    user_id = from_user.get("id")
    chat = callback_query.get("message", {}).get("chat", {})
    chat_id = chat.get("id") or user_id
    raw_data = callback_query.get("data", "")

    if not user_id or not chat_id:
        return

    # 1. Anti-spam rate-limit guard (debounced at 200ms to keep clicks feeling instantaneous)
    global _BUTTON_CLICK_COOLDOWN
    now = time.time()
    last_click = _BUTTON_CLICK_COOLDOWN.get(user_id, 0.0)
    if now - last_click < 0.20:
        await answer_telegram_callback_query(
            callback_id,
            text="⏳ Please wait a moment before tapping again!",
            show_alert=False
        )
        return
    _BUTTON_CLICK_COOLDOWN[user_id] = now
    if len(_BUTTON_CLICK_COOLDOWN) > 2000:
        cutoff = now - 60.0
        _BUTTON_CLICK_COOLDOWN = {uid: ts for uid, ts in _BUTTON_CLICK_COOLDOWN.items() if ts > cutoff}

    # 2. Owner ID Guard: verify if button belongs to this user
    parts = raw_data.split(":")
    action = parts[0]
    owner_id = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None

    PUBLIC_GROUP_ACTIONS = {
        "claim_diya", "flash_diya", "trivia_ans", "open_box",
        "accept_duel", "switch_fest", "cmd_fest_menu", "cmd_arcade",
        "pvp_accept_bet", "pvp_cancel_bet", "bet_menu", "bet_rules", "hub", "showdown", "noop", "adminhelp_page", "betstats_page",
        "play_dice_ai", "play_rps_ai", "rps_ai", "play_coin_ai", "coin_ai", "menu_pvp",
        "ludo_prompt", "ludo_create", "ludo_join", "ludo_ai", "ludo_start", "ludo_roll", "ludo_move", "ludo_refresh", "ludo_new", "ludo_exit",
        "c4_prompt", "c4_drop", "c4_new", "c4_refresh", "c4_join", "c4_ai", "c4_rematch",
        "2048_start", "2048_move", "2048_new",
        "wordle_start", "wordle_guess", "wordle_new"
    }
    if action not in PUBLIC_GROUP_ACTIONS:
        if owner_id is not None and owner_id != user_id:
            await answer_telegram_callback_query(
                callback_id,
                text="⛔ This query belongs to another player. Please use the command yourself in private chat!",
                show_alert=True
            )
            return

    # 3. Stop Telegram loading spinner immediately
    await answer_telegram_callback_query(callback_id)

    # 4. Route action
    if action == "bet_repeat":
        # bet_repeat:<user_id>:<game>:<p|t>:<amt>:<choice>
        if len(parts) >= 6:
            g_id = parts[2]
            res_t = "pearls" if parts[3] == "p" else "tickets"
            amt = float(parts[4])
            extra = parts[5]
            payload = {}
            if g_id == "coinflip": payload = {"choice": extra}
            elif g_id == "dice": payload = {"choice": extra}
            elif g_id == "7up": payload = {"choice": extra}
            elif g_id == "rps": payload = {"move": extra}
            elif g_id == "crash": payload = {"target": float(extra) if extra.replace(".", "", 1).isdigit() else 1.5}
            elif g_id == "roulette": payload = {"bet": extra}
            elif g_id == "towers": payload = {"floors": int(extra) if extra.isdigit() else 2}
            try:
                from app.betting_engine import play_instant_bot_bet
                if g_id == "dice":
                    live_val = await send_telegram_dice(chat_id, "🎲")
                    if live_val is not None:
                        payload["forced_roll"] = live_val
                elif g_id == "7up":
                    d1 = await send_telegram_dice(chat_id, "🎲")
                    d2 = await send_telegram_dice(chat_id, "🎲")
                    if d1 is not None and d2 is not None:
                        payload["forced_d1"] = d1
                        payload["forced_d2"] = d2
                elif g_id == "dart":
                    dv = await send_telegram_dice(chat_id, "🎯")
                    if dv is not None:
                        payload["forced_dart"] = dv
                elif g_id == "slots":
                    sv = await send_telegram_dice(chat_id, "🎰")
                    if sv is not None:
                        payload["forced_slot"] = sv
                res = play_instant_bot_bet(user_id, g_id, res_t, amt, payload)
                icon = settings.SUPPORTED_RESOURCES[res_t]["icon"]
                send_bot_log_sync(f"🤖 <b>[BOT BET]</b> Player <code>{user_id}</code> bet <b>{res['stake']} {icon}</b> on <b>{g_id}</b> ➔ Payout: <b>{res['payout']} {icon}</b> ({res['multiplier']}x)")
                won = res["payout"] > res["stake"]
                rep_kb = _build_post_bet_keyboard(user_id, g_id, res_t, res["stake"], extra)
                out = res.get("outcome", {})
                detail_line, summary = _format_bet_outcome_lines(g_id, out, res, extra)

                _status_hdr = '🎉 <b>YOU WON!</b>' if won else ('🤝 <b>DRAW REFUND</b>' if abs(res['payout'] - res['stake']) < 0.01 else ('⚡ <b>PARTIAL RETURN</b>' if res['payout'] > 0 else '💥 <b>HOUSE WON</b>'))
                caption = (
                    f"{_status_hdr} (<code>{g_id.upper()}</code>)\n"
                    f"• {detail_line}\n"
                    f"• Stake: <b>{res['stake']:g} {icon}</b> | Payout: <b>{res['payout']:g} {icon} ({res['multiplier']}x)</b>\n"
                    f"• 💰 New Balance: <b>{res['new_balance']:g} {icon}</b>"
                )
                p_name = callback_query.get("from", {}).get("first_name", "Player")
                _clicked_mid = callback_query.get("message", {}).get("message_id")
                await _clear_old_game_buttons(chat_id, user_id, clicked_msg_id=_clicked_mid)
                try:
                    from app.banner_engine import generate_live_game_result_gif
                    gif = generate_live_game_result_gif(g_id, p_name, res_t, res["stake"], res["payout"], res["multiplier"], summary, out)
                    _sent = await send_telegram_animation(chat_id, gif, caption, rep_kb, filename=f"{g_id}_result.gif")
                    _register_active_game_msg(chat_id, user_id, _sent)
                except Exception:
                    _sent = await send_telegram_message(chat_id, caption, rep_kb)
                    _register_active_game_msg(chat_id, user_id, _sent)
            except Exception as e:
                await send_telegram_message(chat_id, f"❌ {getattr(e, 'detail', str(e))}")
        return

    if action == "hub":
        sub = parts[1] if len(parts) > 1 else "games"
        is_priv_cb = (chat.get("type") == "private")
        if sub == "games":
            games_kb = _build_bet_games_keyboard(user_id, is_private=is_priv_cb)
            await send_telegram_message(chat_id, "🎰 <b>ORDINAL BET ARENA — LIVE CASINO</b>\n\nChoose a game to play:", games_kb)
        elif sub == "wallet":
            from app.betting_engine import get_user_wallet_summary
            w = get_user_wallet_summary(user_id)
            w["first_name"] = callback_query.get("from", {}).get("first_name", "Player")
            w_text = (
                f"💰 <b>YOUR RESOURCE VAULT</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"• 🔮 <b>Pearls</b>: <code>{w['pearls_balance']:g}</code> (In Bets: {w['pearls_locked']:g})\n"
                f"• 🎟 <b>Tickets</b>: <code>{w['tickets_balance']:g}</code> (In Bets: {w['tickets_locked']:g})\n"
                f"• 📥 <b>Deposited</b>: {w['total_pearls_deposited']:g} 🔮 | {w['total_tickets_deposited']:g} 🎟\n"
                f"• 🏆 <b>Total Won</b>: +{w['total_pearls_won']:g} 🔮 | +{w['total_tickets_won']:g} 🎟\n\n"
                f"🏦 <b>Deposit To</b>: <code>{settings.DEPOSIT_ACCOUNT_ID}</code> ({settings.DEPOSIT_ACCOUNT_USERNAME})"
            )
            await send_telegram_message(chat_id, w_text, {"inline_keyboard": [[{"text": "🎮 Games", "callback_data": "hub:games"}, {"text": "👤 Profile", "callback_data": "hub:profile"}, {"text": "🏆 Top", "callback_data": "hub:leaderboard"}]]})
        elif sub == "profile":
            from app.betting_engine import get_user_wallet_summary, get_player_profile_stats
            from app.banner_engine import generate_profile_banner
            w = get_user_wallet_summary(user_id)
            p_name = callback_query.get("from", {}).get("first_name", "Player")
            w["first_name"] = p_name
            st = get_player_profile_stats(user_id)
            png = generate_profile_banner(w, st["played"], st["won"], stats=st)
            cap = _format_profile_caption(p_name, user_id, w, st)
            await send_telegram_photo(chat_id, png, cap, {"inline_keyboard": [[{"text": "🎮 Games", "callback_data": "hub:games"}, {"text": "💰 Vault", "callback_data": "hub:wallet"}, {"text": "🏆 Top", "callback_data": "hub:leaderboard"}]]})
        elif sub == "leaderboard":
            from app.betting_engine import get_bet_leaderboard_banner_rows
            from app.banner_engine import generate_leaderboard_banner
            lb_rows = get_bet_leaderboard_banner_rows(8)
            png = generate_leaderboard_banner(lb_rows)
            lines = ["🏆 <b>ORDINAL BET ARENA — TOP WINNERS</b>\n"]
            for i, r in enumerate(lb_rows, 1):
                medal = ["🥇", "🥈", "🥉"][i - 1] if i <= 3 else f"<b>#{i}</b>"
                lines.append(f"{medal} {html.escape(str(r['name']))} — <b>{r['score']:,.0f}</b> ({r['wins']}W)")
            if not lb_rows:
                lines.append("<i>No settled bets yet — play /bet to claim #1!</i>")
            await send_telegram_photo(chat_id, png, "\n".join(lines), {"inline_keyboard": [[{"text": "🎮 Games", "callback_data": "hub:games"}, {"text": "👤 Profile", "callback_data": "hub:profile"}]]})
        return

    if action == "showdown":
        sub = parts[1] if len(parts) > 1 else "home"
        if sub == "rules":
            rules_txt = (
                "📜 <b>ORDINAL VOTE EVENT — OFFICIAL RULES &amp; REWARDS</b>\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                "🗳️ <b>STRICT VOTING RULES:</b>\n"
                f"• Voters must <b>start @{settings.BOT_USERNAME}</b> AND be present in <b>{VOTE_GROUP_HANDLE}</b>.\n"
                "• <b>1 verified vote per Telegram user</b> — self-voting and duplicates are blocked.\n"
                f"• <b>Auto-Clean Protection:</b> If a voter leaves <b>{VOTE_GROUP_HANDLE}</b> or blocks the bot, their vote is <b>automatically removed</b>!\n"
                "• Minimum <b>25 valid votes</b> required to qualify.\n\n"
                "🏆 <b>ONLY TOP 3 VOTED WIN REWARDS (No Invite Rewards):</b>\n"
                "• 🥇 <b>Rank 1:</b> <b>15,000 🔮 Pearls + 1,500 🎟 Tickets</b>\n"
                "• 🥈 <b>Rank 2:</b> <b>10,000 🔮 Pearls + 1,000 🎟 Tickets</b>\n"
                "• 🥉 <b>Rank 3:</b> <b>5,000 🔮 Pearls + 500 🎟 Tickets</b>"
            )
            await send_telegram_message(chat_id, rules_txt, {"inline_keyboard": [[{"text": "🗳️ My Vote & Invite Links", "callback_data": "showdown:home"}, {"text": "🏆 Standings", "callback_data": "showdown:lb"}]]})
        elif sub == "lb":
            from app.betting_engine import get_showdown_leaderboards
            lbs = get_showdown_leaderboards(10)
            lines = ["🏆 <b>SHOWDOWN STANDINGS</b>\n", "🗳️ <b>TOP VOTED (Min 25 to Qualify):</b>"]
            for i, r in enumerate(lbs["top_votes"], 1):
                nm = html.escape(str(r["first_name"] or r["username"] or r["telegram_id"]))
                lines.append(f"<b>#{i}</b> {nm} — <b>{r['votes']} votes</b>")
            if not lbs["top_votes"]:
                lines.append("<i>No votes yet!</i>")
            lines.append("\n👥 <b>TOP VERIFIED INVITERS:</b>")
            for i, r in enumerate(lbs["top_invites"], 1):
                nm = html.escape(str(r["first_name"] or r["username"] or r["telegram_id"]))
                lines.append(f"<b>#{i}</b> {nm} — <b>{r['verified_invites']} verified</b>")
            if not lbs["top_invites"]:
                lines.append("<i>No verified invites yet!</i>")
            await send_telegram_message(chat_id, "\n".join(lines), {"inline_keyboard": [[{"text": "🗳️ My Links", "callback_data": "showdown:home"}, {"text": "📜 Rules", "callback_data": "showdown:rules"}]]})
        else:
            from app.betting_engine import get_showdown_user_summary
            sd = get_showdown_user_summary(user_id)
            vote_link = f"https://t.me/{settings.BOT_USERNAME}?start=vote_{user_id}"
            inv_link = f"https://t.me/{settings.BOT_USERNAME}?start=squad_{user_id}"
            await send_telegram_message(
                chat_id,
                f"🏆 <b>YOUR SHOWDOWN STATS</b>\n"
                f"• 🗳️ Votes: <b>{sd['votes']} / {sd['vote_qualify_min']}</b>\n"
                f"• 👥 Verified Invites: <b>{sd['verified_invites']}</b>\n\n"
                f"🔗 Vote Link: <code>{vote_link}</code>\n"
                f"🔗 Invite Link: <code>{inv_link}</code>",
                {"inline_keyboard": [[{"text": "🏆 Standings", "callback_data": "showdown:lb"}, {"text": "📜 Rules & Prizes", "callback_data": "showdown:rules"}]]},
            )
        return

    if action == "noop":
        return

    if action == "adminhelp_page":
        if not is_admin(user_id):
            await answer_telegram_callback_query(callback_id, text="⛔ Admin privileges required.", show_alert=True)
            return
        pg = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 1
        txt, kb = render_admin_help_page(pg)
        msg_id = callback_query.get("message", {}).get("message_id", 0)
        if msg_id:
            await edit_telegram_message(chat_id, msg_id, txt, kb)
        else:
            await send_telegram_message(chat_id, txt, kb)
        return

    if action == "betstats_page":
        if not is_admin(user_id):
            await answer_telegram_callback_query(callback_id, text="⛔ Admin privileges required.", show_alert=True)
            return
        tab = parts[1] if len(parts) > 1 else "overview"
        txt, kb = render_betstats_page(tab)
        msg_id = callback_query.get("message", {}).get("message_id", 0)
        if msg_id:
            await edit_telegram_message(chat_id, msg_id, txt, kb)
        else:
            await send_telegram_message(chat_id, txt, kb)
        return

    if action == "bj_start":
        # bj_start:<uid>:<p|t>:<stake>
        if len(parts) >= 4:
            try:
                from app.betting_engine import start_stateful_bot_game
                from app import chat_games as _cg
                res_t = "pearls" if parts[2] == "p" else "tickets"
                stake = float(parts[3])
                r = start_stateful_bot_game(user_id, "blackjack", res_t, stake)
                ps = r["public_state"]
                fin = bool(r.get("finished"))
                txt = _cg.bj_text(ps, stake, res_t, r if fin else None)
                kb = _cg.bj_keyboard(user_id, r["match_id"], ps, stake, res_t, fin)
                await send_telegram_message(chat_id, txt, kb)
            except Exception as e:
                await send_telegram_message(chat_id, f"❌ {getattr(e, 'detail', str(e))}")
        return

    if action == "bj_act":
        # bj_act:<uid>:<match_id>:<hit|stand|double>
        if len(parts) >= 4:
            msg_id = callback_query.get("message", {}).get("message_id", 0)
            try:
                from app.betting_engine import action_stateful_bot_game
                from app import chat_games as _cg
                from app.database import get_db_connection as _gdc
                _c = _gdc()
                try:
                    _row = _c.execute("SELECT stake, resource_type, p1_id FROM bet_matches WHERE id = ?", (parts[2],)).fetchone()
                finally:
                    _c.close()
                if not _row or int(_row["p1_id"]) != int(user_id):
                    await send_telegram_message(chat_id, "❌ That hand is not yours or no longer exists.")
                    return
                res_t = _row["resource_type"]
                base_stake = float(_row["stake"])
                r = action_stateful_bot_game(user_id, parts[2], {"action": parts[3]})
                ps = r["public_state"]
                fin = bool(r.get("finished"))
                shown = base_stake
                txt = _cg.bj_text(ps, shown, res_t, r if fin else None)
                kb = _cg.bj_keyboard(user_id, parts[2], ps, shown, res_t, fin)
                if msg_id:
                    await edit_telegram_message(chat_id, msg_id, txt, kb)
                else:
                    await send_telegram_message(chat_id, txt, kb)
            except Exception as e:
                await send_telegram_message(chat_id, f"❌ {getattr(e, 'detail', str(e))}")
        return

    if action == "bet_rules":
        g_id = parts[1] if len(parts) > 1 else "all"
        from app import chat_games as _cg
        await send_telegram_message(chat_id, _cg.rules_text(g_id) + "\n\n<i>Exact odds for every game: /odds</i>", {"inline_keyboard": [[{"text": f"🎮 Play", "callback_data": f"bet_menu:{g_id}"}, {"text": "⬅️ All games", "callback_data": "bet_menu:all"}]]})
        return
        rules_map = {
            "coinflip": (
                "🪙 <b>CYBER COINFLIP — RULES &amp; PAYOUTS</b>\n"
                "• Pick <b>HEADS</b> or <b>TAILS</b> and stake Pearls (min 100) or Tickets (min 50).\n"
                "• Server CSPRNG flips the coin (47.5% vs House Bot).\n"
                "• <b>Win Payout</b>: <b>1.90x</b> (+90% profit) vs Bot | <b>1.80x</b> in PvP."
            ),
            "dice": (
                "🎲 <b>1d6 DICE — RULES &amp; PAYOUTS</b>\n"
                "• Live Telegram 🎲 rolls 1–6.\n"
                "• <b>HIGH</b> wins on 4, 5, 6 | <b>LOW</b> wins on 1, 2, 3.\n"
                "• <b>ODD</b> wins on 1, 3, 5 | <b>EVEN</b> wins on 2, 4, 6.\n"
                "• <b>Win Payout</b>: <b>1.90x</b> vs Bot | <b>1.80x</b> in PvP."
            ),
            "mines": (
                "💣 <b>LIVE CYBER MINES — RULES &amp; PAYOUTS</b>\n"
                "• 25-tile grid with <b>6 hidden mines</b>.\n"
                "• Tap safe tiles to reveal 💎 Gems: <b>1 Gem = 1.20x</b>, <b>2 Gems = 1.50x</b>, <b>3 Gems = 1.90x</b> (auto-win!).\n"
                "• Tap <b>💰 Cashout</b> anytime after 1+ Gem to lock your payout. Hit a 💣 Mine = 0x."
            ),
            "hilo": (
                "🃏 <b>LIVE HI-LO CARD PREDICT — RULES &amp; PAYOUTS</b>\n"
                "• A card (A=1 to K=13) is dealt. Predict if the next card is <b>HIGHER</b> or <b>LOWER</b>.\n"
                "• Multipliers scale fairly with exact card probability (up to <b>1.90x</b> max).\n"
                "• Cash out after 1 correct hit, or win 2 hits in a row for automatic payout!"
            ),
            "wheel": (
                "🎡 <b>NEON RISK WHEEL — RULES &amp; PAYOUTS</b>\n"
                "• 8 equal segments: <code>0x, 0x, 0x, 0x, 1.1x, 1.3x, 1.5x, 1.9x</code>.\n"
                "• Land on any winning wedge for instant 1.1x to 1.9x payout!"
            ),
            "7up": (
                "7️⃣ <b>7UP / 7DOWN (2d6) — RULES &amp; PAYOUTS</b>\n"
                "• Two live Telegram 🎲 dice roll (sum 2–12).\n"
                "• <b>DOWN (2–6)</b> pays <b>1.90x</b> | <b>UP (8–12)</b> pays <b>1.90x</b>.\n"
                "• <b>LUCKY 7 (Exact 7)</b> pays a massive <b>4.50x</b>!"
            ),
            "dart": (
                "🎯 <b>BULLSEYE LIVE DART — RULES &amp; PAYOUTS</b>\n"
                "• Live Telegram 🎯 dartboard throw (1–6).\n"
                "• <b>Inner Ring (4–5)</b> pays <b>1.20x</b> | <b>Bullseye (6)</b> pays <b>2.50x</b>!\n"
                "• Miss / Outer Ring (1–3) = House Wins."
            ),
            "slots": (
                "🎰 <b>NEON LUCKY SLOTS — RULES &amp; PAYOUTS</b>\n"
                "• Live Telegram 🎰 3-reel spin (64 outcomes).\n"
                "• <b>2-of-a-Kind</b> pays <b>1.10x</b> | <b>Triple Match</b> pays <b>2.50x</b> | <b>777 Jackpot</b> pays <b>4.00x</b>!"
            ),
            "crash": (
                "🚀 <b>SATOSHI CRASH — RULES &amp; PAYOUTS</b>\n"
                "• Set a target multiplier (1.10x to 1.90x).\n"
                "• If the rocket reaches your target before crashing, you win <b>Target × Stake</b>!\n"
                "• If it crashes below your target, the house wins."
            ),
            "rps": (
                "✊ <b>RPS CLASH — RULES &amp; PAYOUTS</b>\n"
                "• Choose <b>Rock</b>, <b>Paper</b>, or <b>Scissors</b>.\n"
                "• House Bot round: coinflip 47.5% pays <b>1.85x</b> | PvP pays <b>1.80x</b>. See /odds for every game."
            ),
        }
        r_txt = rules_map.get(g_id, "📜 Use /bet to browse all games. Bot wins pay up to 1.90x; PvP duels pay 1.80x.")
        await send_telegram_message(chat_id, r_txt, {"inline_keyboard": [[{"text": f"🎮 Play {g_id.upper()}", "callback_data": f"bet_menu:{g_id}"}, {"text": "⬅️ All Games", "callback_data": "bet_menu:all"}]]})
        return

    if action == "noop_odds":
        from app.transparency import format_odds_text
        await send_telegram_message(chat_id, format_odds_text())
        return

    if action == "cnv_ok":
        if len(parts) >= 3:
            try:
                from app import enchant as _enc
                _r = "pearls" if parts[1] == "p" else "tickets"
                _res = _enc.convert(user_id, _r, float(parts[2]))
                await send_telegram_message(chat_id, f"✅ {_res['message']}\nWallet: {_enc.ICON[_r]} {_res['new_balance']:g} · 🧪 {_res['enchants_balance']:g}")
            except Exception as e:
                await send_telegram_message(chat_id, f"❌ {getattr(e, 'detail', str(e))}")
        return

    if action == "bet_mines_start":
        if len(parts) >= 4:
            res_t = "pearls" if parts[2] == "p" else "tickets"
            amt = float(parts[3])
            try:
                from app.betting_engine import start_stateful_bot_game
                st = start_stateful_bot_game(user_id, "mines", res_t, amt)
                mid = st["match_id"]
                icon = settings.SUPPORTED_RESOURCES[res_t]["icon"]
                grid_rows = []
                for r in range(5):
                    row_btns = []
                    for c in range(5):
                        idx = r * 5 + c
                        row_btns.append({"text": "⬜", "callback_data": f"bet_mines_pick:{user_id}:{mid}:{idx}"})
                    grid_rows.append(row_btns)
                grid_rows.append([{"text": "📜 Rules", "callback_data": "bet_rules:mines"}])
                await _clear_old_game_buttons(chat_id, user_id, clicked_msg_id=callback_query.get("message", {}).get("message_id"))
                _sent_m = await send_telegram_message(
                    chat_id,
                    f"💣 <b>LIVE CYBER MINES ({mid})</b>\n"
                    f"• Stake: <b>{amt:g} {icon}</b> | Hidden Mines: <b>{st['public_state']['count']}</b> of 25 tiles\n"
                    f"• Gems Found: <b>0</b> | Next gem pays: <b>{st['public_state']['next_mult']}x</b> (max {st['public_state']['cap']:g}x)\n\n"
                    f"<i>Tap a tile below to uncover a 💎 Gem!</i>",
                    {"inline_keyboard": grid_rows}
                )
            except Exception as e:
                await send_telegram_message(chat_id, f"❌ {getattr(e, 'detail', str(e))}")
        return

    if action in ("bet_mines_pick", "bet_mines_cash"):
        if len(parts) >= 3:
            mid = parts[2]
            msg_id = callback_query.get("message", {}).get("message_id", 0)
            try:
                from app.betting_engine import action_stateful_bot_game
                pl = {"action": "cashout"} if action == "bet_mines_cash" else {"action": "reveal", "tile": int(parts[3])}
                res = action_stateful_bot_game(user_id, mid, pl)
                ps = res["public_state"]
                revealed = set(ps.get("revealed", []))
                mines_set = set(ps.get("mines", []))
                hits = len(revealed)
                mult = ps.get("mult", res.get("multiplier", 1.0))

                grid_rows = []
                for r in range(5):
                    row_btns = []
                    for c in range(5):
                        idx = r * 5 + c
                        if idx in mines_set:
                            lbl = "💥" if (not res.get("won") and action == "bet_mines_pick" and idx == int(parts[3])) else "💣"
                            row_btns.append({"text": lbl, "callback_data": "noop"})
                        elif idx in revealed:
                            row_btns.append({"text": "💎", "callback_data": "noop"})
                        else:
                            row_btns.append({"text": "⬜", "callback_data": "noop" if res.get("finished") else f"bet_mines_pick:{user_id}:{mid}:{idx}"})
                    grid_rows.append(row_btns)

                if res.get("finished"):
                    won = res.get("won", False)
                    grid_rows.append([
                        {"text": "💣 Play Mines Again", "callback_data": "bet_menu:mines"},
                        {"text": "🎮 All Games", "callback_data": "bet_menu:all"}
                    ])
                    txt = (
                        f"{'🎉 <b>MINES VICTORY!</b>' if won else '💥 <b>BOOM! HIT A MINE</b>'} (<code>{mid}</code>)\n"
                        f"• Gems Cleared: <b>{hits}</b> | Multiplier: <b>{res.get('multiplier', 0)}x</b>{' (auto cash-out at the cap)' if res.get('auto_cashout') else ''}\n"
                        f"• Payout: <b>{res.get('payout', 0)}</b> | 💰 New Balance: <b>{res.get('new_balance')}</b>"
                    )
                else:
                    grid_rows.append([{"text": f"💰 CASHOUT NOW ({mult}x)", "callback_data": f"bet_mines_cash:{user_id}:{mid}"}])
                    txt = (
                        f"💣 <b>LIVE CYBER MINES ({mid})</b>\n"
                        f"• Gems Found: <b>{hits}</b> | Current Multiplier: <b>{mult}x</b> | Next gem: <b>{ps.get('next_mult')}x</b>\n"
                        f"<i>Pick another tile for higher multiplier or tap Cashout!</i>"
                    )
                if msg_id:
                    await edit_telegram_message(chat_id, msg_id, txt, {"inline_keyboard": grid_rows})
                else:
                    await send_telegram_message(chat_id, txt, {"inline_keyboard": grid_rows})
            except Exception as e:
                await send_telegram_message(chat_id, f"❌ {getattr(e, 'detail', str(e))}")
        return

    if action == "bet_hilo_start":
        if len(parts) >= 4:
            res_t = "pearls" if parts[2] == "p" else "tickets"
            amt = float(parts[3])
            try:
                from app.betting_engine import start_stateful_bot_game
                st = start_stateful_bot_game(user_id, "hilo", res_t, amt)
                mid = st["match_id"]
                card = st["public_state"]["current_card"]
                card_names = {1: "A", 11: "J", 12: "Q", 13: "K"}
                c_str = card_names.get(card, str(card))
                icon = settings.SUPPORTED_RESOURCES[res_t]["icon"]
                hi_mult = round(min(1.90, max(1.05, 0.90 / (max(1, 13 - card) / 13.0))), 2)
                lo_mult = round(min(1.90, max(1.05, 0.90 / (max(1, card - 1) / 13.0))), 2)
                kb = {
                    "inline_keyboard": [
                        [
                            {"text": f"⬆️ HIGHER ({hi_mult}x)", "callback_data": f"bet_hilo_guess:{user_id}:{mid}:high"},
                            {"text": f"⬇️ LOWER ({lo_mult}x)", "callback_data": f"bet_hilo_guess:{user_id}:{mid}:low"}
                        ],
                        [{"text": "📜 Rules", "callback_data": "bet_rules:hilo"}]
                    ]
                }
                await _clear_old_game_buttons(chat_id, user_id, clicked_msg_id=callback_query.get("message", {}).get("message_id"))
                _sent_h = await send_telegram_message(
                    chat_id,
                    f"🃏 <b>LIVE HI-LO CARD ARENA ({mid})</b>\n"
                    f"• Stake: <b>{amt:g} {icon}</b> | Streak: <b>0/2</b>\n"
                    f"• Current Card: <b>[ {c_str} ]</b> (Value: {card}/13)\n\n"
                    f"<i>Will the next card be HIGHER or LOWER?</i>",
                    kb
                )
            except Exception as e:
                await send_telegram_message(chat_id, f"❌ {getattr(e, 'detail', str(e))}")
        return

    if action in ("bet_hilo_guess", "bet_hilo_cash"):
        if len(parts) >= 3:
            mid = parts[2]
            msg_id = callback_query.get("message", {}).get("message_id", 0)
            try:
                from app.betting_engine import action_stateful_bot_game
                pl = {"action": "cashout"} if action == "bet_hilo_cash" else {"action": "guess", "guess": parts[3]}
                res = action_stateful_bot_game(user_id, mid, pl)
                ps = res["public_state"]
                card = ps["current_card"]
                card_names = {1: "A", 11: "J", 12: "Q", 13: "K"}
                hist_str = " → ".join(card_names.get(x, str(x)) for x in ps.get("history", [card]))
                if res.get("finished"):
                    won = res.get("won", False)
                    kb = {"inline_keyboard": [[{"text": "🃏 Play Hi-Lo Again", "callback_data": "bet_menu:hilo"}, {"text": "🎮 All Games", "callback_data": "bet_menu:all"}]]}
                    txt = (
                        f"{'🎉 <b>HI-LO VICTORY!</b>' if won else '💥 <b>WRONG CALL — HOUSE WON</b>'} (<code>{mid}</code>)\n"
                        f"• Cards: <code>{hist_str}</code>\n"
                        f"• Payout: <b>{res.get('payout', 0)} ({res.get('multiplier', 0)}x)</b> | 💰 New Balance: <b>{res.get('new_balance')}</b>"
                    )
                else:
                    mult = ps.get("mult", 1.05)
                    hi_mult = round(min(1.90, max(1.05, 0.90 / (max(1, 13 - card) / 13.0))), 2)
                    lo_mult = round(min(1.90, max(1.05, 0.90 / (max(1, card - 1) / 13.0))), 2)
                    kb = {
                        "inline_keyboard": [
                            [
                                {"text": f"⬆️ HIGHER ({hi_mult}x)", "callback_data": f"bet_hilo_guess:{user_id}:{mid}:high"},
                                {"text": f"⬇️ LOWER ({lo_mult}x)", "callback_data": f"bet_hilo_guess:{user_id}:{mid}:low"}
                            ],
                            [{"text": f"💰 CASHOUT NOW ({mult}x)", "callback_data": f"bet_hilo_cash:{user_id}:{mid}"}]
                        ]
                    }
                    txt = (
                        f"🃏 <b>LIVE HI-LO CARD ARENA ({mid})</b>\n"
                        f"• Cards: <code>{hist_str}</code>\n"
                        f"• Streak: <b>{ps.get('hits', 1)}/2</b> | Current Payout: <b>{mult}x</b>\n\n"
                        f"<i>Keep guessing (up to 1.90x) or Cash out now!</i>"
                    )
                if msg_id:
                    await edit_telegram_message(chat_id, msg_id, txt, kb)
                else:
                    await send_telegram_message(chat_id, txt, kb)
            except Exception as e:
                await send_telegram_message(chat_id, f"❌ {getattr(e, 'detail', str(e))}")
        return

    if action == "bet_menu":
        g_id = parts[1] if len(parts) > 1 else "all"
        msg_obj = callback_query.get("message", {})
        msg_id = msg_obj.get("message_id", 0)
        is_text_msg = bool(msg_obj.get("text"))
        is_priv_cb = (chat.get("type") == "private")
        if g_id == "all":
            games_kb = _build_bet_games_keyboard(user_id, is_private=is_priv_cb)
            menu_txt = "🎰 <b>ORDINAL BET ARENA — LIVE CASINO</b>\nSelect a game to play directly in Telegram:"
            if msg_id and is_text_msg:
                await edit_telegram_message(chat_id, msg_id, menu_txt, games_kb)
            else:
                await send_telegram_message(chat_id, menu_txt, games_kb)
            return

        if g_id in ("blackjack", "roulette", "towers", "mines", "hilo"):
            from app import chat_games as _cg
            _t, _kb = _cg.menu_for(g_id, user_id, is_priv_cb)
            if msg_id and is_text_msg:
                await edit_telegram_message(chat_id, msg_id, _t, _kb)
            else:
                await send_telegram_message(chat_id, _t, _kb)
            return

        if g_id in ("mines", "hilo"):
            cb_prefix = "bet_mines_start" if g_id == "mines" else "bet_hilo_start"
            rows = [
                [
                    {"text": "🔮 100 Pearls", "callback_data": f"{cb_prefix}:{user_id}:p:100"},
                    {"text": "🔮 250 Pearls", "callback_data": f"{cb_prefix}:{user_id}:p:250"},
                    {"text": "🔮 500 Pearls", "callback_data": f"{cb_prefix}:{user_id}:p:500"}
                ],
                [
                    {"text": "🎟 50 Tickets", "callback_data": f"{cb_prefix}:{user_id}:t:50"},
                    {"text": "🎟 100 Tickets", "callback_data": f"{cb_prefix}:{user_id}:t:100"},
                    {"text": "🎟 250 Tickets", "callback_data": f"{cb_prefix}:{user_id}:t:250"}
                ],
                [
                    {"text": "📜 Rules & Payouts", "callback_data": f"bet_rules:{g_id}"},
                    {"text": "⬅️ All Games", "callback_data": "bet_menu:all"}
                ]
            ]
            desc = "Uncover up to 3 💎 Gems (1.2x / 1.5x / 1.9x) and avoid 6 💣 Mines!" if g_id == "mines" else "Predict Higher/Lower cards with fair dynamic odds up to 1.90x!"
            await send_telegram_message(chat_id, f"🎮 <b>LIVE {g_id.upper()} — SELECT STAKE</b>\n{desc}", {"inline_keyboard": rows})
            return

        default_choice = "high" if g_id == "dice" else ("heads" if g_id == "coinflip" else ("rock" if g_id == "rps" else ("up" if g_id == "7up" else ("1.5" if g_id == "crash" else "play"))))
        rows = []
        if g_id == "dice":
            rows.append([
                {"text": "⬇️ Low (1-3) 100🔮", "callback_data": f"bet_repeat:{user_id}:dice:p:100:low"},
                {"text": "⬆️ High (4-6) 100🔮", "callback_data": f"bet_repeat:{user_id}:dice:p:100:high"}
            ])
            rows.append([
                {"text": "1️⃣ Odd 100🔮", "callback_data": f"bet_repeat:{user_id}:dice:p:100:odd"},
                {"text": "2️⃣ Even 100🔮", "callback_data": f"bet_repeat:{user_id}:dice:p:100:even"}
            ])
        elif g_id == "7up":
            rows.append([
                {"text": "⬇️ Down (2-6) 1.85x", "callback_data": f"bet_repeat:{user_id}:7up:p:100:down"},
                {"text": "7️⃣ Lucky 7 (4.5x!)", "callback_data": f"bet_repeat:{user_id}:7up:p:100:7"},
                {"text": "⬆️ Up (8-12) 1.85x", "callback_data": f"bet_repeat:{user_id}:7up:p:100:up"}
            ])
        elif g_id == "coinflip":
            rows.append([
                {"text": "🪙 Heads 100🔮", "callback_data": f"bet_repeat:{user_id}:coinflip:p:100:heads"},
                {"text": "🪙 Tails 100🔮", "callback_data": f"bet_repeat:{user_id}:coinflip:p:100:tails"}
            ])
        elif g_id == "rps":
            rows.append([
                {"text": "✊ Rock 100🔮", "callback_data": f"bet_repeat:{user_id}:rps:p:100:rock"},
                {"text": "✋ Paper 100🔮", "callback_data": f"bet_repeat:{user_id}:rps:p:100:paper"},
                {"text": "✌️ Scissors 100🔮", "callback_data": f"bet_repeat:{user_id}:rps:p:100:scissors"}
            ])
        elif g_id == "crash":
            rows.append([
                {"text": "🚀 1.25x (100🔮)", "callback_data": f"bet_repeat:{user_id}:crash:p:100:1.25"},
                {"text": "🚀 1.50x (100🔮)", "callback_data": f"bet_repeat:{user_id}:crash:p:100:1.5"},
                {"text": "🚀 1.90x (100🔮)", "callback_data": f"bet_repeat:{user_id}:crash:p:100:1.9"}
            ])
        rows.append([
            {"text": "🔮 100", "callback_data": f"bet_repeat:{user_id}:{g_id}:p:100:{default_choice}"},
            {"text": "🔮 250", "callback_data": f"bet_repeat:{user_id}:{g_id}:p:250:{default_choice}"},
            {"text": "🔮 500", "callback_data": f"bet_repeat:{user_id}:{g_id}:p:500:{default_choice}"}
        ])
        rows.append([
            {"text": "🎟 50", "callback_data": f"bet_repeat:{user_id}:{g_id}:t:50:{default_choice}"},
            {"text": "🎟 100", "callback_data": f"bet_repeat:{user_id}:{g_id}:t:100:{default_choice}"},
            {"text": "🎟 250", "callback_data": f"bet_repeat:{user_id}:{g_id}:t:250:{default_choice}"}
        ])
        rows.append([{"text": "📜 Rules & Payouts", "callback_data": f"bet_rules:{g_id}"}, {"text": "⬅️ All Games", "callback_data": "bet_menu:all"}])
        menu_txt = f"🎮 <b>{g_id.upper()} — QUICK PLAY</b>\nTap a stake below to play immediately:"
        if msg_id and is_text_msg:
            await edit_telegram_message(chat_id, msg_id, menu_txt, {"inline_keyboard": rows})
        else:
            await send_telegram_message(chat_id, menu_txt, {"inline_keyboard": rows})
        return

    if action == "pvp_accept_bet":
        match_id = parts[1] if len(parts) > 1 else ""
        try:
            from app.betting_engine import join_pvp_wager
            res = join_pvp_wager(user_id, match_id, {})
            msg_id = callback_query.get("message", {}).get("message_id", 0)
            if res.get("finished"):
                txt = (
                    f"🏆 <b>PVP WAGER SETTLED ({match_id})</b>\n"
                    f"• Game: <b>{res['game_type'].upper()}</b>\n"
                    f"• Winner: <b>{html.escape(str(res['winner_name']))}</b>\n"
                    f"• Payout: <b>{res['payout']} (1.80x)</b>\n"
                    f"• Result: <code>{res['result']}</code>"
                )
            else:
                txt = f"⚔️ <b>PVP MATCH {match_id} STARTED!</b> Open the Mini-App Duels tab to play live."
            if msg_id:
                await edit_telegram_message(chat_id, msg_id, txt)
            else:
                await send_telegram_message(chat_id, txt)
        except Exception as e:
            await send_telegram_message(chat_id, f"⚠️ {getattr(e, 'detail', str(e))}")
        return

    elif action == "pvp_cancel_bet":
        match_id = parts[1] if len(parts) > 1 else ""
        owner_uid = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
        if owner_uid and owner_uid != user_id:
            await answer_telegram_callback_query(callback_id, text="⛔ Only the host can cancel.", show_alert=True)
            return
        try:
            from app.betting_engine import cancel_pvp_wager
            cancel_pvp_wager(user_id, match_id)
            msg_id = callback_query.get("message", {}).get("message_id", 0)
            if msg_id:
                await edit_telegram_message(chat_id, msg_id, f"❌ <b>PvP Wager {match_id} Cancelled</b> (100% Stake Refunded).")
        except Exception as e:
            await send_telegram_message(chat_id, f"⚠️ {getattr(e, 'detail', str(e))}")
        return

    if action in ("dep_approve", "dep_reject"):
        if not is_admin(user_id):
            await answer_telegram_callback_query(callback_id, text="⛔ Admin privileges required.", show_alert=True)
            return
        dep_id = parts[1] if len(parts) > 1 else ""
        approve = (action == "dep_approve")
        try:
            from app.betting_engine import process_deposit_request
            res = process_deposit_request(dep_id, user_id, approve)
            msg_id = callback_query.get("message", {}).get("message_id", 0)
            icon = settings.SUPPORTED_RESOURCES[res["resource_type"]]["icon"]
            status_txt = f"✅ <b>APPROVED {dep_id}</b>\nCredited +{res['amount']} {icon} to <code>{res['telegram_id']}</code> (New Bal: {res.get('new_balance')})" if approve else f"❌ <b>REJECTED {dep_id}</b>"
            if msg_id:
                await edit_telegram_message(chat_id, msg_id, status_txt)
            if approve:
                try:
                    await send_telegram_message(res["telegram_id"], f"✅ <b>Deposit {dep_id} Approved!</b>\n+{res['amount']} {icon} added to your Bet Arena Vault! Balance: <code>{res['new_balance']} {icon}</code>")
                except Exception:
                    pass
        except Exception as e:
            await send_telegram_message(chat_id, f"⚠️ Deposit {dep_id}: {e}")
        return

    elif action in ("cmd_wallet", "cmd_deposit_info", "cmd_bet_help", "cmd_profile"):
        if action == "cmd_profile":
            from app.betting_engine import get_user_wallet_summary, get_player_profile_stats
            from app.banner_engine import generate_profile_banner
            w = get_user_wallet_summary(user_id)
            p_name = callback_query.get("from", {}).get("first_name", "Player")
            w["first_name"] = p_name
            st = get_player_profile_stats(user_id)
            png = generate_profile_banner(w, st["played"], st["won"], stats=st)
            await send_telegram_photo(chat_id, png, _format_profile_caption(p_name, user_id, w, st))
        elif action == "cmd_wallet":
            from app.betting_engine import get_user_wallet_summary
            w = get_user_wallet_summary(user_id)
            await send_telegram_message(chat_id, f"💰 <b>Vault</b>: {w['pearls_balance']} 🔮 Pearls | {w['tickets_balance']} 🎟 Tickets")
        elif action == "cmd_deposit_info":
            await send_telegram_message(chat_id, f"📥 Send 🔮 Pearls or 🎟 Tickets to <code>{settings.DEPOSIT_ACCOUNT_ID}</code> ({settings.DEPOSIT_ACCOUNT_USERNAME}), then run:\n<code>/deposit pearls 500 your_note</code> or <code>/deposit tickets 250 your_note</code> (Min: 500 🔮 / 250 🎟)")
        else:
            await send_telegram_message(
                chat_id,
                f"📖 <b>BET ARENA QUICK GUIDE</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━━━\n"
                f"• 📥 <b>Deposit</b>: Send 🔮 Pearls or 🎟 Tickets to <code>{settings.DEPOSIT_ACCOUNT_ID}</code> ({settings.DEPOSIT_ACCOUNT_USERNAME}) and claim via <code>/deposit</code> or the Vault tab.\n"
                f"• ⚔️ <b>PvP</b>: Both stake X ➔ Winner wins <b>1.80x</b>!\n"
                f"• 🤖 <b>vs Bot</b>: up to <b>1.85x–1.9x</b> (see /odds)\n"
                f"• 🎲 <b>1d6 Dice</b>: Pick High (H), Low (L), Odd, or Even.\n"
                f"• ⏸️ <b>Withdrawals</b>: Temporarily paused while pools scale.\n\n"
                f"Run <code>/help</code> anytime for all commands!"
            )
        return

    if action == "switch_fest":
        if not is_admin(user_id):
            await answer_telegram_callback_query(callback_id, text="⛔ Admin privileges required.", show_alert=True)
            return
        if len(parts) >= 2:
            new_theme = parts[1]
            from app.festival_engine import set_active_festival, render_festival_switch_menu
            set_active_festival(new_theme)
            await sync_telegram_bot_commands()
            text_menu, kb_menu = render_festival_switch_menu()
            msg_id = callback_query.get("message", {}).get("message_id", 0)
            if msg_id:
                await edit_telegram_message(chat_id, msg_id, text_menu, reply_markup=kb_menu)
            await answer_telegram_callback_query(callback_id, text=f"✅ Switched to {new_theme.title()} mode!", show_alert=False)
            await send_bot_log(f"🎛️ Admin <code>{user_id}</code> switched active festival theme to <b>{new_theme}</b> via button.")
        return

    elif action == "cmd_fest_menu":
        if not is_admin(user_id):
            await answer_telegram_callback_query(callback_id, text="⛔ Admin privileges required.", show_alert=True)
            return
        from app.festival_engine import render_festival_switch_menu
        text_menu, kb_menu = render_festival_switch_menu()
        msg_id = callback_query.get("message", {}).get("message_id", 0)
        if msg_id:
            await edit_telegram_message(chat_id, msg_id, text_menu, reply_markup=kb_menu)
        return

    elif action == "play_dice_ai":
        from app.arcade_engine import play_dice_vs_ai
        u_fn = from_user.get("first_name", f"Player_{user_id}")
        res = play_dice_vs_ai(user_id, u_fn)
        msg_obj = callback_query.get("message")
        if msg_obj and msg_obj.get("message_id"):
            await edit_telegram_message(chat_id, msg_obj["message_id"], res["message"], reply_markup=res["keyboard"])
        else:
            await send_telegram_message(chat_id, res["message"], res["keyboard"])
        return

    elif action == "play_rps_ai":
        rps_text = (
            f"⚔️ <b>ELEMENTAL CLASH (vs AI)</b> ⚔️\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"Choose your element to strike:\n"
            f"• 🔥 <b>Fire</b> beats 🌿 Earth\n"
            f"• 💧 <b>Water</b> beats 🔥 Fire\n"
            f"• 🌿 <b>Earth</b> beats 💧 Water\n\n"
            f"<i>Tap your element below:</i>"
        )
        rps_kb = {
            "inline_keyboard": [
                [
                    {"text": "🔥 Fire", "callback_data": f"rps_ai:{user_id}:fire"},
                    {"text": "💧 Water", "callback_data": f"rps_ai:{user_id}:water"},
                    {"text": "🌿 Earth", "callback_data": f"rps_ai:{user_id}:grass"}
                ],
                [{"text": "🎲 Play Dice Duel", "callback_data": f"play_dice_ai:{user_id}"}]
            ]
        }
        msg_obj = callback_query.get("message")
        if msg_obj and msg_obj.get("message_id"):
            await edit_telegram_message(chat_id, msg_obj["message_id"], rps_text, reply_markup=rps_kb)
        else:
            await send_telegram_message(chat_id, rps_text, rps_kb)
        return

    elif action == "rps_ai":
        if len(parts) >= 3:
            move = parts[2]
            from app.arcade_engine import play_rps_vs_ai
            u_fn = from_user.get("first_name", f"Player_{user_id}")
            res = play_rps_vs_ai(user_id, u_fn, move)
            msg_obj = callback_query.get("message")
            if msg_obj and msg_obj.get("message_id"):
                await edit_telegram_message(chat_id, msg_obj["message_id"], res["message"], reply_markup=res["keyboard"])
            else:
                await send_telegram_message(chat_id, res["message"], res["keyboard"])
        return

    elif action == "play_coin_ai":
        coin_text = (
            f"🪙 <b>SATOSHI COIN FLIP</b> 🪙\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"Predict the outcome:\n"
            f"• 🪙 <b>Heads</b> (+3 Sparks if correct)\n"
            f"• 🌕 <b>Tails</b> (+3 Sparks if correct)\n\n"
            f"<i>Tap below:</i>"
        )
        coin_kb = {
            "inline_keyboard": [
                [
                    {"text": "🪙 Pick Heads", "callback_data": f"coin_ai:{user_id}:heads"},
                    {"text": "🌕 Pick Tails", "callback_data": f"coin_ai:{user_id}:tails"}
                ],
                [{"text": "🎲 Play Dice Duel", "callback_data": f"play_dice_ai:{user_id}"}]
            ]
        }
        msg_obj = callback_query.get("message")
        if msg_obj and msg_obj.get("message_id"):
            await edit_telegram_message(chat_id, msg_obj["message_id"], coin_text, reply_markup=coin_kb)
        else:
            await send_telegram_message(chat_id, coin_text, coin_kb)
        return

    elif action == "coin_ai":
        if len(parts) >= 3:
            choice = parts[2]
            from app.arcade_engine import play_coin_vs_ai
            u_fn = from_user.get("first_name", f"Player_{user_id}")
            res = play_coin_vs_ai(user_id, u_fn, choice)
            msg_obj = callback_query.get("message")
            if msg_obj and msg_obj.get("message_id"):
                await edit_telegram_message(chat_id, msg_obj["message_id"], res["message"], reply_markup=res["keyboard"])
            else:
                await send_telegram_message(chat_id, res["message"], res["keyboard"])
        return

    elif action == "menu_pvp":
        from app.arcade_engine import create_pvp_dice_challenge
        u_fn = from_user.get("first_name", f"Player_{user_id}")
        t, kb = create_pvp_dice_challenge(chat_id, user_id, u_fn)
        await send_telegram_message(chat_id, t, kb)
        return

    elif action == "accept_duel":
        if len(parts) >= 2:
            duel_id = parts[1]
            from app.arcade_engine import accept_pvp_dice_challenge
            u_fn = from_user.get("first_name", f"Player_{user_id}")
            res = accept_pvp_dice_challenge(duel_id, user_id, u_fn)
            if not res["success"]:
                await answer_telegram_callback_query(callback_id, text=res["error"], show_alert=True)
                return
            msg_obj = callback_query.get("message")
            if msg_obj and msg_obj.get("message_id"):
                await edit_telegram_message(chat_id, msg_obj["message_id"], res["message"], reply_markup=res.get("keyboard"))
            else:
                await send_telegram_message(chat_id, res["message"], res.get("keyboard"))
        return

    elif action == "cmd_arcade":
        arcade_text = (
            f"🕹️ <b>ORDINAL LEGACY ARCADE ARENA</b> 🕹️\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"Welcome to the competitive mini-games hub! Play multiplayer tournaments, casual duels, or compete vs AI:\n\n"
            f"• 🎲 <b>Multiplayer Ludo (2–8 Players)</b>: /ludo [2-8]\n"
            f"• 🔴 <b>Connect 4 (Gravity 4-in-a-Row)</b>: /c4 or /connect4\n"
            f"• ⚡ <b>2048 Satoshis Merge Puzzle</b>: /2048\n"
            f"• 🔤 <b>Crypto Wordle (5-Letter Clash)</b>: /wordle\n"
            f"• 🎲 <b>Dice Duel & RPS Clash</b>: /duel, /rps, /flip\n\n"
            f"<i>Tap any game button below to start:</i>"
        )
        arcade_kb = {
            "inline_keyboard": [
                [
                    {"text": "🎲 Play Ludo (2–8P)", "callback_data": f"ludo_prompt:{user_id}"},
                    {"text": "🔴 Connect 4", "callback_data": f"c4_prompt:{user_id}"}
                ],
                [
                    {"text": "⚡ 2048 Satoshis", "callback_data": f"2048_start:{user_id}"},
                    {"text": "🔤 Crypto Wordle", "callback_data": f"wordle_start:{user_id}"}
                ],
                [
                    {"text": "🎲 Dice Duel (vs AI)", "callback_data": f"play_dice_ai:{user_id}"},
                    {"text": "⚔️ RPS Clash (vs AI)", "callback_data": f"play_rps_ai:{user_id}"}
                ],
                [
                    {"text": "🪙 Satoshi Flip", "callback_data": f"play_coin_ai:{user_id}"},
                    {"text": "👥 Create PvP Duel", "callback_data": f"menu_pvp:{user_id}"}
                ],
                [
                    {"text": "📊 My Stats & Rank", "callback_data": f"cmd_mydata:{user_id}"},
                    {"text": "🏆 Top Leaderboard", "callback_data": f"cmd_top:{user_id}"}
                ]
            ]
        }
        msg_obj = callback_query.get("message")
        if msg_obj and msg_obj.get("message_id"):
            await edit_telegram_message(chat_id, msg_obj["message_id"], arcade_text, reply_markup=arcade_kb)
        else:
            await send_telegram_message(chat_id, arcade_text, arcade_kb)
        return

    elif action == "ludo_prompt":
        prompt_text = (
            "🎲 <b>CHOOSE LUDO ARENA CAPACITY</b> 🎲\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "Select how many players will join this showdown (2 to 8 players supported!):\n\n"
            "• <b>2 Players</b>: 1v1 Fast Duel (Red vs Yellow)\n"
            "• <b>4 Players</b>: Classic 4-Corner Ludo (Red, Green, Yellow, Blue)\n"
            "• <b>6 Players</b>: Hexagonal Battle Royale\n"
            "• <b>8 Players</b>: Massive Octagon Grand Prix\n\n"
            "<i>Tap an option below:</i>"
        )
        prompt_kb = {
            "inline_keyboard": [
                [
                    {"text": "⚔️ 2 Players (1v1)", "callback_data": f"ludo_create:{user_id}:2"},
                    {"text": "🌟 4 Players (Classic)", "callback_data": f"ludo_create:{user_id}:4"}
                ],
                [
                    {"text": "🔥 6 Players (Hexagon)", "callback_data": f"ludo_create:{user_id}:6"},
                    {"text": "👑 8 Players (Octagon)", "callback_data": f"ludo_create:{user_id}:8"}
                ],
                [{"text": "« Back to Arcade", "callback_data": f"cmd_arcade:{user_id}"}]
            ]
        }
        msg_obj = callback_query.get("message")
        if msg_obj and msg_obj.get("message_id"):
            await edit_telegram_message(chat_id, msg_obj["message_id"], prompt_text, reply_markup=prompt_kb)
        else:
            await send_telegram_message(chat_id, prompt_text, prompt_kb)
        return

    elif action == "ludo_create":
        num_p = int(parts[2]) if len(parts) >= 3 and parts[2].isdigit() else 4
        from app.ludo_engine import create_ludo_game, render_ludo_view
        u_fn = from_user.get("first_name", f"Player_{user_id}")
        game = create_ludo_game(user_id, u_fn, num_players=num_p, chat_id=chat_id)
        msg_text, kb = render_ludo_view(game["id"])
        reply_kb = {"inline_keyboard": kb} if kb else None
        msg_obj = callback_query.get("message")
        if msg_obj and msg_obj.get("message_id"):
            await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        else:
            await send_telegram_message(chat_id, msg_text, reply_kb)
        return

    elif action == "ludo_join":
        if len(parts) >= 2:
            game_id = parts[1]
            from app.ludo_engine import join_ludo_game, render_ludo_view
            u_fn = from_user.get("first_name", f"Player_{user_id}")
            ok, resp_msg = join_ludo_game(game_id, user_id, u_fn)
            if not ok:
                await answer_telegram_callback_query(callback_id, text=resp_msg, show_alert=True)
                return
            msg_text, kb = render_ludo_view(game_id)
            reply_kb = {"inline_keyboard": kb} if kb else None
            msg_obj = callback_query.get("message")
            if msg_obj and msg_obj.get("message_id"):
                await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        return

    elif action == "ludo_ai":
        if len(parts) >= 2:
            game_id = parts[1]
            from app.ludo_engine import fill_ludo_with_ai, render_ludo_view, execute_ai_turn_if_needed
            ok, resp_msg = fill_ludo_with_ai(game_id)
            if not ok:
                await answer_telegram_callback_query(callback_id, text=resp_msg, show_alert=True)
                return
            execute_ai_turn_if_needed(game_id)
            msg_text, kb = render_ludo_view(game_id)
            reply_kb = {"inline_keyboard": kb} if kb else None
            msg_obj = callback_query.get("message")
            if msg_obj and msg_obj.get("message_id"):
                await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        return

    elif action == "ludo_start":
        if len(parts) >= 2:
            game_id = parts[1]
            from app.ludo_engine import start_ludo_game, render_ludo_view, execute_ai_turn_if_needed
            ok, resp_msg = start_ludo_game(game_id, user_id)
            if not ok:
                await answer_telegram_callback_query(callback_id, text=resp_msg, show_alert=True)
                return
            execute_ai_turn_if_needed(game_id)
            msg_text, kb = render_ludo_view(game_id)
            reply_kb = {"inline_keyboard": kb} if kb else None
            msg_obj = callback_query.get("message")
            if msg_obj and msg_obj.get("message_id"):
                await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        return

    elif action == "ludo_roll":
        if len(parts) >= 2:
            game_id = parts[1]
            from app.ludo_engine import roll_ludo_dice, render_ludo_view, execute_ai_turn_if_needed
            res = roll_ludo_dice(game_id, user_id)
            if not res["success"]:
                await answer_telegram_callback_query(callback_id, text=res["error"], show_alert=True)
                return
            roll_val = res.get("roll")
            toast = f"🎲 You rolled a {roll_val}!" if roll_val else "🎲 Dice rolled!"
            await answer_telegram_callback_query(callback_id, text=toast, show_alert=False)
            execute_ai_turn_if_needed(game_id)
            msg_text, kb = render_ludo_view(game_id)
            reply_kb = {"inline_keyboard": kb} if kb else None
            msg_obj = callback_query.get("message")
            if msg_obj and msg_obj.get("message_id"):
                await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        return

    elif action == "ludo_exit":
        if len(parts) >= 2:
            game_id = parts[1]
            from app.ludo_engine import forfeit_or_exit_ludo_game, render_ludo_view
            res = forfeit_or_exit_ludo_game(game_id, user_id)
            if not res["success"]:
                await answer_telegram_callback_query(callback_id, text=res["error"], show_alert=True)
                return
            await answer_telegram_callback_query(callback_id, text=res["message"], show_alert=True)
            msg_text, kb = render_ludo_view(game_id)
            reply_kb = {"inline_keyboard": kb} if kb else None
            msg_obj = callback_query.get("message")
            if msg_obj and msg_obj.get("message_id"):
                await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        return

    elif action == "ludo_move":
        if len(parts) >= 3:
            game_id = parts[1]
            pawn_id = int(parts[2])
            from app.ludo_engine import move_ludo_pawn, render_ludo_view, execute_ai_turn_if_needed
            res = move_ludo_pawn(game_id, user_id, pawn_id)
            if not res["success"]:
                await answer_telegram_callback_query(callback_id, text=res["error"], show_alert=True)
                return
            execute_ai_turn_if_needed(game_id)
            msg_text, kb = render_ludo_view(game_id)
            reply_kb = {"inline_keyboard": kb} if kb else None
            msg_obj = callback_query.get("message")
            if msg_obj and msg_obj.get("message_id"):
                await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        return

    elif action == "ludo_refresh":
        if len(parts) >= 2:
            game_id = parts[1]
            from app.ludo_engine import render_ludo_view, execute_ai_turn_if_needed
            execute_ai_turn_if_needed(game_id)
            msg_text, kb = render_ludo_view(game_id)
            reply_kb = {"inline_keyboard": kb} if kb else None
            msg_obj = callback_query.get("message")
            if msg_obj and msg_obj.get("message_id"):
                await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        return

    elif action == "ludo_new":
        from app.ludo_engine import create_ludo_game, render_ludo_view
        u_fn = from_user.get("first_name", f"Player_{user_id}")
        game = create_ludo_game(user_id, u_fn, num_players=4, chat_id=chat_id)
        msg_text, kb = render_ludo_view(game["id"])
        reply_kb = {"inline_keyboard": kb} if kb else None
        msg_obj = callback_query.get("message")
        if msg_obj and msg_obj.get("message_id"):
            await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        else:
            await send_telegram_message(chat_id, msg_text, reply_kb)
        return

    elif action == "c4_prompt":
        from app.arcade_engine import start_c4_game, render_c4_view
        u_fn = from_user.get("first_name", f"Player_{user_id}")
        # In groups, start open lobby so another player can join; in private DM, start vs AI
        is_ai_mode = (chat_id > 0)
        game = start_c4_game(user_id, u_fn, is_vs_ai=is_ai_mode)
        msg_text, kb = render_c4_view(game["id"])
        reply_kb = {"inline_keyboard": kb} if kb else None
        msg_obj = callback_query.get("message")
        if msg_obj and msg_obj.get("message_id"):
            await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        else:
            await send_telegram_message(chat_id, msg_text, reply_kb)
        return

    elif action == "c4_join":
        if len(parts) >= 2:
            game_id = parts[1]
            from app.arcade_engine import join_c4_game, render_c4_view
            u_fn = from_user.get("first_name", f"Player_{user_id}")
            ok, resp_msg = join_c4_game(game_id, user_id, u_fn)
            if not ok:
                await answer_telegram_callback_query(callback_id, text=resp_msg, show_alert=True)
                return
            msg_text, kb = render_c4_view(game_id)
            reply_kb = {"inline_keyboard": kb} if kb else None
            msg_obj = callback_query.get("message")
            if msg_obj and msg_obj.get("message_id"):
                await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        return

    elif action == "c4_ai":
        if len(parts) >= 2:
            game_id = parts[1]
            from app.arcade_engine import switch_c4_to_ai, render_c4_view
            ok, resp_msg = switch_c4_to_ai(game_id, user_id)
            if not ok:
                await answer_telegram_callback_query(callback_id, text=resp_msg, show_alert=True)
                return
            msg_text, kb = render_c4_view(game_id)
            reply_kb = {"inline_keyboard": kb} if kb else None
            msg_obj = callback_query.get("message")
            if msg_obj and msg_obj.get("message_id"):
                await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        return

    elif action == "c4_rematch":
        if len(parts) >= 2:
            old_game_id = parts[1]
            from app.arcade_engine import _ACTIVE_C4_GAMES, start_c4_game, render_c4_view
            old_g = _ACTIVE_C4_GAMES.get(old_game_id)
            if old_g and old_g.get("p2_id") and old_g["p2_id"] > 0:
                # Rematch swapping colors!
                rematch_game = start_c4_game(
                    p1_id=old_g["p2_id"],
                    p1_name=old_g["p2_name"],
                    p2_id=old_g["p1_id"],
                    p2_name=old_g["p1_name"],
                    is_vs_ai=False
                )
                msg_text, kb = render_c4_view(rematch_game["id"])
                reply_kb = {"inline_keyboard": kb} if kb else None
                msg_obj = callback_query.get("message")
                if msg_obj and msg_obj.get("message_id"):
                    await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        return

    elif action == "c4_drop":
        if len(parts) >= 3:
            game_id = parts[1]
            col = int(parts[2])
            from app.arcade_engine import play_c4_turn, render_c4_view
            res = play_c4_turn(game_id, user_id, col)
            if not res["success"]:
                await answer_telegram_callback_query(callback_id, text=res["error"], show_alert=True)
                return
            msg_text, kb = render_c4_view(game_id)
            reply_kb = {"inline_keyboard": kb} if kb else None
            msg_obj = callback_query.get("message")
            if msg_obj and msg_obj.get("message_id"):
                await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        return

    elif action == "c4_new":
        from app.arcade_engine import start_c4_game, render_c4_view
        u_fn = from_user.get("first_name", f"Player_{user_id}")
        game = start_c4_game(user_id, u_fn)
        msg_text, kb = render_c4_view(game["id"])
        reply_kb = {"inline_keyboard": kb} if kb else None
        msg_obj = callback_query.get("message")
        if msg_obj and msg_obj.get("message_id"):
            await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        return

    elif action == "c4_refresh":
        if len(parts) >= 2:
            game_id = parts[1]
            from app.arcade_engine import render_c4_view
            msg_text, kb = render_c4_view(game_id)
            reply_kb = {"inline_keyboard": kb} if kb else None
            msg_obj = callback_query.get("message")
            if msg_obj and msg_obj.get("message_id"):
                await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        return

    elif action == "2048_start" or action == "2048_new":
        from app.arcade_engine import start_2048_game, render_2048_view
        start_2048_game(user_id)
        msg_text, kb = render_2048_view(user_id)
        reply_kb = {"inline_keyboard": kb} if kb else None
        msg_obj = callback_query.get("message")
        if msg_obj and msg_obj.get("message_id"):
            await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        else:
            await send_telegram_message(chat_id, msg_text, reply_kb)
        return

    elif action == "2048_move":
        if len(parts) >= 3:
            if parts[1].isdigit() and int(parts[1]) != user_id:
                await answer_telegram_callback_query(callback_id, text="⛔ This 2048 game belongs to another player! Start yours with /2048", show_alert=True)
                return
            direction = parts[2]
            from app.arcade_engine import move_2048, render_2048_view
            move_2048(user_id, direction)
            msg_text, kb = render_2048_view(user_id)
            reply_kb = {"inline_keyboard": kb} if kb else None
            msg_obj = callback_query.get("message")
            if msg_obj and msg_obj.get("message_id"):
                await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        return

    elif action == "wordle_start" or action == "wordle_new":
        from app.arcade_engine import start_wordle_game, render_wordle_view
        start_wordle_game(user_id)
        msg_text, kb = render_wordle_view(user_id)
        reply_kb = {"inline_keyboard": kb} if kb else None
        msg_obj = callback_query.get("message")
        if msg_obj and msg_obj.get("message_id"):
            await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        else:
            await send_telegram_message(chat_id, msg_text, reply_kb)
        return

    elif action == "wordle_guess":
        if len(parts) >= 3:
            if parts[1].isdigit() and int(parts[1]) != user_id:
                await answer_telegram_callback_query(callback_id, text="⛔ This Wordle puzzle belongs to another player! Start yours with /wordle", show_alert=True)
                return
            guess_word = parts[2]
            from app.arcade_engine import submit_wordle_guess, render_wordle_view
            submit_wordle_guess(user_id, guess_word)
            msg_text, kb = render_wordle_view(user_id)
            reply_kb = {"inline_keyboard": kb} if kb else None
            msg_obj = callback_query.get("message")
            if msg_obj and msg_obj.get("message_id"):
                await edit_telegram_message(chat_id, msg_obj["message_id"], msg_text, reply_markup=reply_kb)
        return

    elif action == "open_box":
        if len(parts) < 2 or not parts[1].isdigit():
            await answer_telegram_callback_query(callback_id, "❌ Invalid box drop.", show_alert=True)
            return
        event_id = int(parts[1])
        from app.group_activities import claim_golden_box
        user_fn = from_user.get("first_name", f"Player_{user_id}")
        res = claim_golden_box(event_id, user_id, user_fn)
        if not res["ok"]:
            await answer_telegram_callback_query(callback_id, text=res["message"], show_alert=True)
            return

        alert_msg = f"🎁 {res['reward_tier']} Unlocked!\n+{res['wicks_awarded']} Wicks (Now: {res['new_wicks']}/10) & +{res['pts_awarded']} Pts added!"
        await answer_telegram_callback_query(callback_id, text=alert_msg, show_alert=True)

        grp_chat_id = res.get("chat_id")
        msg_id = res.get("message_id")
        if grp_chat_id and msg_id:
            if res["is_completed"]:
                winners_lines = [
                    f"• {html.escape(w['name'])} (ID: <code>{w['id']}</code>) &mdash; {w['reward']} (+{w['wicks']} Wicks, +{w['sparks']} Pts)"
                    for w in res["winners"]
                ]
                done_text = (
                    "🎁✨ <b>MAHA DEEPOTSAV: ALL 5 SACRED BOXES OPENED!</b> ✨🎁\n"
                    "━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                    "The celestial golden chests have bestowed their divine treasures!\n\n"
                    "👑 <b>Blessed Recipients:</b>\n" +
                    "\n".join(winners_lines) +
                    "\n\n<i>Use your wicks in Mini App or in-chat games before 12:00 AM IST!</i>"
                )
                await edit_telegram_message(grp_chat_id, msg_id, done_text, reply_markup={"inline_keyboard": []})
            else:
                updated_text = (
                    "🎁✨ <b>MAHA DEEPOTSAV: SACRED GOLDEN BOX DROPPED!</b> ✨🎁\n"
                    "━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                    "A celestial golden chest has appeared in @Ordinal_Legacy!\n\n"
                    f"The first <b>{res['max_claims']} Lampbearers</b> to open it will unlock randomized divine blessings:\n"
                    "• 🌟 <b>Golden Jackpot (20%)</b>: +5 Diya Wicks & +25 Sparks!\n"
                    "• 🔮 <b>Pearl Fortune (40%)</b>: +3 Diya Wicks & +15 Sparks!\n"
                    "• 🪙 <b>Silver Shagun (40%)</b>: +2 Diya Wicks & +10 Sparks!\n\n"
                    f"👉 <i>Tap below to unlock your lucky chest! ({res['remaining']}/{res['max_claims']} gifts remaining)</i>"
                )
                updated_kb = {
                    "inline_keyboard": [
                        [{"text": f"🎁 Open Sacred Box ({res['remaining']} left)", "callback_data": f"open_box:{event_id}"}]
                    ]
                }
                await edit_telegram_message(grp_chat_id, msg_id, updated_text, reply_markup=updated_kb)
        return

    elif action == "claim_diya":
        if len(parts) < 2 or not parts[1].isdigit():
            return
        event_id = int(parts[1])
        from app.group_activities import claim_flash_diya
        user_fn = from_user.get("first_name", f"Player_{user_id}")
        res = claim_flash_diya(event_id, user_id, user_fn)
        if not res["ok"]:
            await answer_telegram_callback_query(callback_id, text=res["message"], show_alert=True)
            return

        await answer_telegram_callback_query(
            callback_id,
            text=f"✨ Sacred Flame Claimed! +1 Diya Wick (Now: {res['new_wicks']}/10) & +5 Sparks added!",
            show_alert=True
        )

        # Update group message
        msg_id = res.get("message_id")
        grp_chat_id = res.get("chat_id")
        if msg_id and grp_chat_id:
            if res["is_completed"]:
                winners_lines = []
                medals = ["🥇", "🥈", "🥉"] + ["✨"] * 20
                for w_idx, w in enumerate(res["winners"]):
                    m = medals[w_idx] if w_idx < len(medals) else "✨"
                    winners_lines.append(f"{m} <b>#{w_idx+1}. {html.escape(w['name'])}</b> (+1 Wick, +5 Pts)")

                done_text = (
                    "🪔✨ <b>MAHA AARTI: ALL 10 SACRED SPARKS CLAIMED!</b> ✨🪔\n"
                    "━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                    "The celestial flame has illuminated our community!\n"
                    "Total <b>+50 Sparks</b> awakened for the Akhand Jyoti Beacon!\n\n"
                    "👑 <b>Blessed Lampbearers:</b>\n" +
                    "\n".join(winners_lines) +
                    "\n\n<i>Stay vigilant for the next sacred flash drop in @Ordinal_Legacy!</i>"
                )
                await edit_telegram_message(grp_chat_id, msg_id, done_text, reply_markup={"inline_keyboard": []})
            else:
                updated_text = (
                    "🪔✨ <b>MAHA AARTI: SACRED FLASH DIYA AWAKENED!</b> ✨🪔\n"
                    "━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                    "A celestial flame has descended into @Ordinal_Legacy!\n\n"
                    f"The first <b>{res['max_claims']} Lampbearers</b> to light their diya will be blessed with:\n"
                    "• <b>+1 Diya Wick 🪔</b> (Stamina refill)\n"
                    "• <b>+5 Sparks 🔥</b> for the Akhand Jyoti Beacon!\n\n"
                    f"👉 <i>Tap the button below to catch the flame! ({res['remaining']}/{res['max_claims']} sparks remaining)</i>"
                )
                updated_kb = {
                    "inline_keyboard": [
                        [{"text": f"🪔 Light the Sacred Diya ({res['remaining']} left)", "callback_data": f"claim_diya:{event_id}"}]
                    ]
                }
                await edit_telegram_message(grp_chat_id, msg_id, updated_text, reply_markup=updated_kb)
        return

    elif action == "trivia_ans":
        if len(parts) < 3 or not parts[1].isdigit() or not parts[2].isdigit():
            return
        event_id = int(parts[1])
        chosen_idx = int(parts[2])
        from app.group_activities import answer_trivia_drop
        user_fn = from_user.get("first_name", f"Player_{user_id}")
        res = answer_trivia_drop(event_id, user_id, user_fn, chosen_idx)
        if not res["ok"]:
            await answer_telegram_callback_query(callback_id, text=res["message"], show_alert=True)
            return

        await answer_telegram_callback_query(
            callback_id,
            text=res["message"],
            show_alert=True
        )

        msg_id = res.get("message_id")
        grp_chat_id = res.get("chat_id")
        if msg_id and grp_chat_id and res["is_completed"]:
            winners_lines = []
            medals = ["🥇", "🥈", "🥉"]
            for w in res["winners"]:
                rank = w["rank"]
                m = medals[rank - 1] if rank <= len(medals) else "✨"
                winners_lines.append(f"{m} <b>#{rank}. {html.escape(w['name'])}</b> (+1 Wick, +2 Sparks)")

            done_text = (
                "🏮✨ <b>SACRED FESTIVE TRIVIA COMPLETED!</b> ✨🏮\n"
                "━━━━━━━━━━━━━━━━━━━━━━━━━\n"
                f"❓ <b>Question:</b>\n{html.escape(res['question'])}\n\n"
                f"✅ <b>Correct Answer:</b> <b>{html.escape(res['correct_answer'])}</b>\n\n"
                "👑 <b>Fastest Wisdom Winners:</b>\n" +
                "\n".join(winners_lines) +
                "\n\n<i>Stay tuned for more trivia flash drops in @Ordinal_Legacy!</i>"
            )
            await edit_telegram_message(grp_chat_id, msg_id, done_text, reply_markup={"inline_keyboard": []})
        return
    if action == "verify_groups":
        is_ok, unjoined = await verify_user_all_groups(user_id)
        if not is_ok:
            unjoined_items = "\n".join([f"• {html.escape(name)}" for name, link in unjoined])
            warn_text = (
                f"⚠️ <b>Verification Incomplete!</b>\n\n"
                f"We couldn't confirm your membership in:\n"
                f"{unjoined_items}\n\n"
                f"👉 Please join the group(s) above using the buttons below, then tap <b>Verify & Enter Arena</b> again!"
            )
            kb = {
                "inline_keyboard": [
                    [{"text": f"Join {name}", "url": link}] for name, link in unjoined
                ] + [[{"text": "Verify & Enter Arena", "callback_data": f"verify_groups:{user_id}"}]]
            }
            await send_telegram_message(chat_id, warn_text, kb)
            return

        conn = get_db_connection()
        with conn:
            conn.execute("UPDATE users SET joined_groups = 1 WHERE telegram_id = ?", (user_id,))
            u = conn.execute("SELECT * FROM users WHERE telegram_id = ?", (user_id,)).fetchone()
        conn.close()
        
        gid = u["gharana_id"] if u else 1
        g_name = settings.GHARANAS.get(gid, "Surya Gharana")
        from app.festival_engine import render_welcome_for_current_festival
        welcome_text, keyboard = render_welcome_for_current_festival(dict(u), from_user.get("first_name", "Player"), is_verified=True)
        await send_telegram_message(
            chat_id,
            f"✅ <b>Verification Confirmed!</b> 🎉\n\n" + welcome_text,
            keyboard
        )
        return

    elif action == "menu_play":
        fake_msg = {"chat": {"id": chat_id}, "from": from_user, "text": "/play"}
        await handle_bot_message(fake_msg)
    elif action == "play_chakri":
        await run_in_chat_chakri(chat_id, user_id)
    elif action == "play_rangoli":
        await run_in_chat_rangoli(chat_id, user_id)
    elif action == "play_mithai":
        await run_in_chat_mithai(chat_id, user_id)

    elif action == "cmd_shagun":
        fake_msg = {"chat": {"id": chat_id}, "from": from_user, "text": "/shagun"}
        await handle_bot_message(fake_msg)
    elif action == "cmd_status":
        fake_msg = {"chat": {"id": chat_id}, "from": from_user, "text": "/status"}
        await handle_bot_message(fake_msg)
    elif action == "cmd_mydata":
        fake_msg = {"chat": {"id": chat_id}, "from": from_user, "text": "/mydata"}
        await handle_bot_message(fake_msg)
    elif action == "cmd_shubh":
        try:
            res = claim_shubh_refill(user_id)
            await send_telegram_message(chat_id, f"✨ *{res['message']}*")
        except Exception as e:
            await send_telegram_message(chat_id, f"⚠️ {getattr(e, 'detail', str(e))}")
    elif action == "cmd_gharanas":
        fake_msg = {"chat": {"id": chat_id}, "from": from_user, "text": "/gharanas"}
        await handle_bot_message(fake_msg)
    elif action == "cmd_tiers":
        fake_msg = {"chat": {"id": chat_id}, "from": from_user, "text": "/tiers"}
        await handle_bot_message(fake_msg)
    elif action == "cmd_boost":
        fake_msg = {"chat": {"id": chat_id}, "from": from_user, "text": "/boost"}
        await handle_bot_message(fake_msg)
    elif action == "cpa":
        # parts: ["cpa", <user_id>, <ans_idx>, <token>]
        if len(parts) >= 4:
            ans_idx = int(parts[2])
            tok = ":".join(parts[3:])
            from app.captcha_engine import verify_captcha_answer
            ok, msg = verify_captcha_answer(user_id, ans_idx, tok)
            if ok:
                await send_telegram_message(chat_id, f"✅ *Sacred Jyoti Check Passed!* 🎉\n\nYou are verified as a human Lampbearer. You can now freely play all mini-games!")
                await send_bot_log(f"✅ Player `{user_id}` successfully solved Sacred Jyoti Captcha.")
            else:
                await send_telegram_message(chat_id, f"❌ *Incorrect Answer!* Try this fresh check:")
                await send_captcha_prompt(chat_id, user_id, "Anti-Automation Verification Retry:")
        return

async def handle_bot_chat_member(chat_member_update: Dict[str, Any]):
    """
    Triggered when a user joins, leaves, or is removed from a group or channel.
    If a user leaves any official group chat, revoke verification and notify them to re-verify.
    """
    try:
        new_member = chat_member_update.get("new_chat_member", {})
        status = new_member.get("status")
        user_info = new_member.get("user", {})
        user_id = user_info.get("id")
        
        if not user_id or user_info.get("is_bot") or is_admin(user_id):
            return

        chat = chat_member_update.get("chat", {})
        chat_username = (chat.get("username") or "").lower()
        chat_title = chat.get("title") or "Official Community Group"
        chat_id_str = str(chat.get("id", ""))

        official_handles = {"ordinallegacy", "ordinallegacyeventinfo", "ordinal_legacy"}
        is_official = chat_username in official_handles or any(h in chat_title.lower() for h in ["ordinal legacy", "common discussion", "event info"])
        if not is_official:
            for glink in (settings.GROUP_LINK_1, settings.GROUP_LINK_2, settings.GROUP_LINK_3):
                h = glink.split("t.me/")[-1].strip("/").lower()
                if h and (h == chat_username or h in chat_id_str):
                    is_official = True
                    break
        
        if not is_official:
            return

        if status in ("left", "kicked", "banned"):
            conn = get_db_connection()
            with conn:
                conn.execute("UPDATE users SET joined_groups = 0 WHERE telegram_id = ?", (user_id,))
                conn.execute("DELETE FROM event_votes WHERE voter_id = ?", (user_id,))
            conn.close()
            
            print(f"[GROUP LEAVE DETECTED]: User {user_id} left {chat_title} (@{chat_username}). Verification reset to 0.")
            
            notice_msg = (
                f"⚠️ <b>Official Group Membership Update</b>\n\n"
                f"We noticed that you left our community group: <b>{html.escape(chat_title)}</b>.\n\n"
                f"Active membership in all official groups is required to participate in Maha Deepotsav and play mini-games.\n\n"
                f"👉 Please rejoin the group using the button below and tap <b>Verify & Enter Arena</b> to resume playing!"
            )
            rejoin_url = f"https://t.me/{chat_username}" if chat_username else settings.GROUP_LINK_1
            kb = {
                "inline_keyboard": [
                    [{"text": f"Rejoin {chat_title}", "url": rejoin_url}],
                    [{"text": "Verify & Enter Arena", "callback_data": f"verify_groups:{user_id}"}]
                ]
            }
            await send_telegram_message(user_id, notice_msg, reply_markup=kb)
            await send_bot_log(f"🚪 <b>Player Left Group</b>: User <code>{user_id}</code> left <b>{html.escape(chat_title)}</b>. Verification revoked.")
            
        elif status in ("member", "administrator", "creator", "restricted"):
            print(f"[GROUP JOIN DETECTED]: User {user_id} joined {chat_title}.")
    except Exception as e:
        print(f"[CHAT MEMBER UPDATE ERROR]: {e}")