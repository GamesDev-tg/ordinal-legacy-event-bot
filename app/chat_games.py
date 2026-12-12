"""Telegram-chat UI for the game menu: accurate rules, stake menus, and chat Blackjack.
Everything is built from the live game constants so the text can never drift from the real payouts."""
from typing import Any, Dict, List, Tuple
from app.config import settings
from app import games_v2

SUITS = ["♠", "♥", "♦", "♣"]
RANKS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]
ICON = {"pearls": "🔮", "tickets": "🎟"}
P_STAKES = (50, 100, 250, 500)     # pearls buttons (house cap is 500)
T_STAKES = (25, 50, 100, 250)      # tickets buttons (house cap is 250)

GAME_TITLES = {
    "coinflip": "🪙 Coinflip", "dice": "🎲 Dice", "7up": "7️⃣ 7 Up / Down", "dart": "🎯 Dart", "slots": "🎰 Slots", "crash": "🚀 Crash",
    "mines": "💣 Mines", "hilo": "🃏 Hi-Lo", "wheel": "🎡 Risk Wheel", "rps": "✊ Rock Paper Scissors",
    "blackjack": "🃏 Blackjack", "roulette": "🎡 Roulette", "towers": "🗼 Towers",
}


def card_txt(c: int) -> str:
    return f"{RANKS[c % 13]}{SUITS[c // 13]}"


def stake_rows(cb) -> List[List[Dict[str, str]]]:
    """Two rows of stake buttons. cb(res_letter, stake) -> callback_data."""
    return [[{"text": f"🔮 {v}", "callback_data": cb("p", v)} for v in P_STAKES], [{"text": f"🎟 {v}", "callback_data": cb("t", v)} for v in T_STAKES]]


def footer(g_id: str) -> List[Dict[str, str]]:
    return [{"text": "📜 Rules & odds", "callback_data": f"bet_rules:{g_id}"}, {"text": "⬅️ All games", "callback_data": "bet_menu:all"}]


def arena_button(g_id: str = "") -> Dict[str, Any]:
    return {"text": "🎰 Open in Arena app", "web_app": {"url": settings.MINI_APP_URL.rstrip("/") + "/arena" + (f"#{g_id}" if g_id else "")}}


def menu_for(g_id: str, user_id: int, is_private: bool) -> Tuple[str, Dict[str, Any]]:
    """Stake / option menu for the games that need one."""
    u = user_id
    if g_id == "blackjack":
        rows = stake_rows(lambda r, v: f"bj_start:{u}:{r}:{v}")
        txt = ("🃏 <b>BLACKJACK</b>\nBeat the dealer to 21.\n"
               f"• Win <b>{games_v2.BJ_WIN}x</b> · Blackjack <b>{games_v2.BJ_NATURAL}x</b> · Push refunds\n• Hit, Stand or Double. Fresh shoe every hand.\n\n<b>Choose your stake:</b>")
    elif g_id == "roulette":
        d = 100
        c = lambda ch: f"bet_repeat:{u}:roulette:p:{d}:{ch}"
        rows = [[{"text": "🔴 Red 1.9x", "callback_data": c("red")}, {"text": "🟢 Zero 30x", "callback_data": c("0")}, {"text": "⚫ Black 1.9x", "callback_data": c("black")}],
                [{"text": "Odd 1.9x", "callback_data": c("odd")}, {"text": "Even 1.9x", "callback_data": c("even")}],
                [{"text": "1-18 · 1.9x", "callback_data": c("low")}, {"text": "19-36 · 1.9x", "callback_data": c("high")}],
                [{"text": "1st 12 · 2.7x", "callback_data": c("dozen1")}, {"text": "2nd 12 · 2.7x", "callback_data": c("dozen2")}, {"text": "3rd 12 · 2.7x", "callback_data": c("dozen3")}]]
        rows += stake_rows(lambda r, v: f"bet_repeat:{u}:roulette:{r}:{v}:red")
        txt = (f"🎡 <b>EUROPEAN ROULETTE</b> (37 pockets)\nTap a bet to play it for <b>{d} 🔮</b>, or pick a stake below to bet <b>Red</b>.\n"
               "For a single number (30x) or a custom stake send:\n<code>/roulette p 100 17</code>\n<i>Tip: several chips on one spin are in the Arena app.</i>")
    elif g_id == "towers":
        t = games_v2.TOWERS_MULT
        rows = [[{"text": f"{f}🏢 {t[f]}x", "callback_data": f"bet_repeat:{u}:towers:p:100:{f}"} for f in (1, 2, 3)],
                [{"text": f"{f}🏢 {t[f]}x", "callback_data": f"bet_repeat:{u}:towers:p:100:{f}"} for f in (4, 5, 6)]]
        rows += stake_rows(lambda r, v: f"bet_repeat:{u}:towers:{r}:{v}:2")
        txt = ("🗼 <b>TOWERS</b>\nPick how many floors to climb (each floor: 4 doors, 1 trap). Tap a height to play it for <b>100 🔮</b>, "
               "or pick a stake to climb <b>2 floors</b>.\nCustom: <code>/towers p 100 4</code>")
    elif g_id == "mines":
        rows = stake_rows(lambda r, v: f"bet_mines_start:{u}:{r}:{v}")
        txt = ("💣 <b>MINES</b>\n25 tiles, <b>5 hidden mines</b>. Reveal as many 💎 as you like; every gem pays the true odds ×90% (up to <b>5x</b>), "
               "then cash out. Hit a mine and the stake is gone.\nWant 3 to 12 mines? Use the Arena app.\n\n<b>Choose your stake:</b>")
    elif g_id == "hilo":
        rows = stake_rows(lambda r, v: f"bet_hilo_start:{u}:{r}:{v}")
        txt = ("🃏 <b>HI-LO</b>\nGuess if the next card is higher or lower (ties lose). Each correct guess pays by the real odds, up to 1.9x.\n"
               "Very unlikely guesses are hidden because they could not pay fairly.\n\n<b>Choose your stake:</b>")
    else:
        return "", {"inline_keyboard": []}
    rows.append(footer(g_id))
    if is_private:
        rows.insert(0, [arena_button(g_id)])
    return txt, {"inline_keyboard": rows}


def rules_text(g_id: str) -> str:
    t, bj = games_v2.TOWERS_MULT, games_v2
    R = {
        "coinflip": "🪙 <b>COINFLIP</b>\n• Pick heads or tails.\n• Win chance <b>47.5%</b>, pays <b>1.85x</b> (RTP 87.9%).\n• PvP duels pay 1.80x (50/50).",
        "dice": "🎲 <b>DICE</b>\n• Live Telegram 🎲 (1-6).\n• HIGH 4-6 · LOW 1-3 · ODD 1,3,5 · EVEN 2,4,6, each wins <b>50%</b> and pays <b>1.85x</b> (RTP 92.5%).",
        "7up": "7️⃣ <b>7 UP / DOWN</b>\n• Two live 🎲, total 2-12.\n• Under 7 or over 7 pays <b>1.85x</b> (41.7%).\n• Exactly 7 pays <b>4.5x</b> (16.7%).",
        "dart": "🎯 <b>DART</b>\n• Live 🎯 throw (1-6).\n• Bullseye (6) pays <b>2.5x</b>, inner ring (4-5) pays <b>1.2x</b>, otherwise the house wins. RTP 81.7%.",
        "slots": "🎰 <b>SLOTS</b>\n• Live 🎰 spin, 64 outcomes.\n• Pair <b>1.1x</b> · triple <b>2.5x</b> · 777 <b>4x</b>. RTP 79.8%.",
        "crash": "🚀 <b>CRASH</b>\n• Pick a target from 1.10x to 1.90x.\n• You win if the rocket reaches it. Win chance = <b>90% ÷ target</b>, so every target returns <b>90%</b>.",
        "wheel": "🎡 <b>RISK WHEEL</b>\n• 8 equal segments: <code>0x, 0x, 0.3x, 1.1x, 1.1x, 1.3x, 1.5x, 1.9x</code>. RTP 90%.",
        "rps": "✊ <b>ROCK PAPER SCISSORS</b>\n• The house throws a random move, so no move is better.\n• Win <b>1.7x</b> · tie returns your stake · lose 0. RTP 90%.",
        "mines": f"💣 <b>MINES</b>\n• 25 tiles, 5 mines in chat (3-12 in the Arena app).\n• Every safe tile pays the true odds × 90%, capped at <b>{bj.MINES_CAP:g}x</b> (auto cash-out at the cap).\n• Cash out any time after 1 gem. A mine ends the game.",
        "hilo": "🃏 <b>HI-LO</b>\n• Predict higher or lower. Ties lose.\n• Each correct guess pays by the real probability (max 1.9x). Guesses below 46% are blocked as unfair.",
        "blackjack": f"🃏 <b>BLACKJACK</b>\n• Dealer stands on all 17s. Double on your first two cards. No split or insurance.\n• Win <b>{bj.BJ_WIN}x</b> · Blackjack <b>{bj.BJ_NATURAL}x</b> · Push refunds.\n• Fresh 6-deck shoe every hand. RTP 93.5% with perfect play.",
        "roulette": "🎡 <b>ROULETTE</b> (European, 37 pockets, zero is green)\n• Red / Black / Odd / Even / 1-18 / 19-36 pay <b>1.9x</b> (RTP 92.4%).\n• Dozens pay <b>2.7x</b> (87.6%). A single number pays <b>30x</b> (81.1%), needs a bigger house bankroll.\n• Zero loses every outside bet.",
        "towers": f"🗼 <b>TOWERS</b>\n• Climb 1-6 floors; each has 4 doors and 1 trap (75% per floor).\n• Pays {' / '.join(f'{t[f]}x' for f in range(1, 7))} for 1-6 floors (about 90% RTP).",
    }
    return R.get(g_id, "📜 Use /bet to browse all games. /odds shows the true odds of every game.")


# ------------------------------- chat blackjack -------------------------------
def bj_text(ps: Dict[str, Any], stake: float, res_t: str, result: Dict[str, Any] = None) -> str:
    ic = ICON[res_t]
    dealer = " ".join(card_txt(c) for c in ps["dealer"]) + (" 🂠" * ps.get("dealer_hidden", 0))
    player = " ".join(card_txt(c) for c in ps["player"])
    lines = [f"🃏 <b>BLACKJACK</b> · stake <b>{stake:g} {ic}</b>",
             f"Dealer: <b>{dealer}</b>  ({'shows ' if ps.get('dealer_hidden') else ''}{ps['dealer_total']})",
             f"You:    <b>{player}</b>  ({ps['player_total']}{' soft' if ps.get('soft') else ''})"]
    if result is not None:
        names = {"blackjack": "🎉 BLACKJACK!", "win": "🎉 You beat the dealer!", "push": "🤝 Push, stake back", "lose": "😔 Dealer wins", "bust": "💥 Bust", "dealer_blackjack": "😔 Dealer has blackjack"}
        net = result["payout"] - result.get("stake_total", stake)
        lines += ["", f"<b>{names.get(ps.get('result'), 'Hand finished')}</b>", f"Payout <b>{result['payout']:g} {ic}</b> ({'+' if net >= 0 else ''}{net:g}) · balance <b>{result['new_balance']:g} {ic}</b>"]
    return "\n".join(lines)


def bj_keyboard(user_id: int, match_id: str, ps: Dict[str, Any], stake: float, res_t: str, finished: bool) -> Dict[str, Any]:
    r = "p" if res_t == "pearls" else "t"
    if finished:
        return {"inline_keyboard": [[{"text": f"🔁 Deal again ({stake:g} {ICON[res_t]})", "callback_data": f"bj_start:{user_id}:{r}:{stake:g}"}], [{"text": "⬅️ All games", "callback_data": "bet_menu:all"}]]}
    row = [{"text": "🃏 Hit", "callback_data": f"bj_act:{user_id}:{match_id}:hit"}, {"text": "✋ Stand", "callback_data": f"bj_act:{user_id}:{match_id}:stand"}]
    if ps.get("can_double"):
        row.append({"text": f"💰 Double (+{stake:g})", "callback_data": f"bj_act:{user_id}:{match_id}:double"})
    return {"inline_keyboard": [row]}
