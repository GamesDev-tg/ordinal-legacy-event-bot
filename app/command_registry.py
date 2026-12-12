"""Single source of truth for every bot command: who can run it and what it does.
Drives /help, /commands, the Telegram command menus (setMyCommands) and COMMANDS.md.
Roles: "user" (everyone), "admin" (ADMIN_TELEGRAM_IDS + /addadmin), "sudo" (owners, see SUDO_TELEGRAM_IDS)."""
from typing import Any, Dict, List

U, A, S = "user", "admin", "sudo"
# (names, role, category, description)
_R = [
 # ---- Bet Arena ----
 (["/bet", "/b", "/arena"], U, "🎰 Bet Arena", "Open the games menu. Quick bet: /b dice p 100 h"),
 (["/casino"], U, "🎰 Bet Arena", "Open the Arena (menu + app button)"),
 (["/blackjack", "/21"], U, "🎰 Bet Arena", "Play Blackjack: hit, stand or double (1.85x win, 2.2x natural)"),
 (["/roulette"], U, "🎰 Bet Arena", "Roulette: tap a colour, or /roulette p 100 red|17|dozen2"),
 (["/towers"], U, "🎰 Bet Arena", "Towers: climb 1-6 floors, /towers p 100 3"),
 (["/mines"], U, "🎰 Bet Arena", "Mines: reveal gems, cash out any time (up to 5x)"),
 (["/hilo"], U, "🎰 Bet Arena", "Hi-Lo: guess higher or lower, cash out"),
 (["/dice", "/flip", "/coin", "/rps", "/wheel", "/crash", "/7up", "/dart", "/slots"], U, "🎰 Bet Arena", "Quick bets, e.g. /dice p 100 high, /flip p 50 heads"),
 (["/odds"], U, "🎰 Bet Arena", "True odds and RTP of every game"),
 (["/convert"], U, "💰 Wallet", "Pearls/tickets to 🧪 enchants (80 / 40 per enchant, one-way): /convert p 800"),
 (["/wallet", "/balance", "/bal", "/w"], U, "💰 Wallet", "Your pearls, tickets and enchants"),
 (["/deposit", "/dep"], U, "💰 Wallet", "Submit a deposit claim: /dep p 500"),
 (["/withdraw"], U, "💰 Wallet", "Withdrawal status and request"),
 (["/tip"], U, "💰 Wallet", "Tip another player (reply to them): /tip p 100"),
 (["/earn", "/ads", "/free"], U, "💰 Wallet", "Watch ads for free pearls"),
 (["/profile"], U, "💰 Wallet", "Your Bet Arena profile card"),
 (["/betlb", "/betleaderboard"], U, "🏆 Rankings", "Top Bet Arena winners"),
 # ---- Festival / event ----
 (["/start", "/shagun", "/bind"], U, "🪔 Event", "Start, referral links and the main menu"),
 (["/verify"], U, "🪔 Event", "Verify you joined the official groups"),
 (["/play"], U, "🪔 Event", "Event mini-games (chat or app)"),
 (["/chakri", "/rangoli", "/mithai"], U, "🪔 Event", "Event mini-games in chat"),
 (["/status"], U, "🪔 Event", "Community progress"),
 (["/mydata", "/data"], U, "🪔 Event", "Your event stats and tier rewards"),
 (["/house", "/mygharana"], U, "🪔 Event", "Your Gharana (house) standing"),
 (["/gharanas", "/leaderboard"], U, "🏆 Rankings", "Gharana standings"),
 (["/top", "/tops", "/topusers"], U, "🏆 Rankings", "Top players"),
 (["/tiers"], U, "🪔 Event", "Milestone ladder and rewards"),
 (["/stats"], U, "🪔 Event", "Event statistics"),
 (["/boost"], U, "🪔 Event", "Gharana surge schedule"),
 (["/squad", "/invite"], U, "🪔 Event", "Your invite link"),
 (["/widget", "/akhand"], U, "🪔 Event", "Akhand Jyoti widget"),
 (["/gifts", "/gift"], U, "🪔 Event", "Claim group gifts"),
 (["/shubh", "/refill", "/booster"], U, "🪔 Event", "Daily refill"),
 (["/deepotsav", "/aartioffer", "/offering"], U, "🪔 Event", "Daily offering"),
 (["/clash", "/gharanaclash"], U, "🪔 Event", "Gharana clash card"),
 (["/eventstatus", "/pausestatus"], U, "🪔 Event", "Is the event running or paused?"),
 (["/rush", "/aarti", "/finalrush"], U, "🪔 Event", "Claim the Final Rush wick blessing (when it is active)"),
 (["/promoter", "/promo"], U, "🪔 Event", "Your promoter link and referral count"),
 (["/captcha", "/testcaptcha", "/verifyhuman"], U, "🪔 Event", "Human check"),
 (["/resetgate", "/testgate"], U, "🪔 Event", "Reset YOUR OWN group-verification flag (testing)"),
 (["/arcade", "/arcadegames", "/games"], U, "🎮 Arcade", "Arcade game menu"),
 (["/duel", "/clash_rps"], U, "🎮 Arcade", "Duel and RPS clash"),
 (["/ludo", "/ludogame"], U, "🎮 Arcade", "Ludo"),
 (["/c4", "/connect4"], U, "🎮 Arcade", "Connect 4"),
 (["/2048", "/game2048", "/play2048", "/satoshis", "/satoshi2048"], U, "🎮 Arcade", "2048"),
 (["/wordle"], U, "🎮 Arcade", "Wordle"),
 (["/help", "/menu"], U, "ℹ️ Help", "Player guide"),
 (["/commands", "/cmds"], U, "ℹ️ Help", "Every command you are allowed to use"),
 (["/showdown", "/vote", "/event", "/votetop", "/cleanvotes"], U, "ℹ️ Help", "Vote Event (ended)"),
 # ---- Admin: money & security ----
 (["/vault"], A, "🏦 Vault & security", "Every deposit, owed vs real holdings, insolvency, biggest holders. /vault recent|top|user ID|csv"),
 (["/balances"], A, "🏦 Vault & security", "All non-zero balances (private chat)"),
 (["/trace"], A, "🏦 Vault & security", "Money trail of a player: /trace ID"),
 (["/freeze", "/unfreeze"], A, "🏦 Vault & security", "Block/unblock a player's bets, tips, conversions and withdrawals"),
 (["/watch"], A, "🏦 Vault & security", "Fairness watch: who wins more than the odds allow. /watch user|restrict|clear ID"),
 (["/credit"], A, "🏦 Vault & security", "Credit a player: /credit ID pearls|tickets AMOUNT (admins: up to 2,000🔮/1,000🎟 per action and 6,000/3,000 per day; sudo unlimited)"),
 (["/approve", "/reject"], A, "🏦 Vault & security", "Approve/reject a deposit claim (admins up to the same limits)"),
 (["/pendingdeposits", "/deposits"], A, "🏦 Vault & security", "Pending deposit claims"),
 (["/housestats"], A, "🏦 Vault & security", "House treasury statistics"),
 (["/betstats", "/botstats"], A, "🏦 Vault & security", "Betting statistics"),
 (["/setwithdraw"], A, "🏦 Vault & security", "Pause/open withdrawals: /setwithdraw pause|open"),
 # ---- Admin: event ops ----
 (["/admin", "/adminhelp"], A, "🛠 Admin tools", "Admin panel and help pages"),
 (["/admins", "/findadmins"], A, "🛠 Admin tools", "List admins"),
 (["/adminstats", "/userstats", "/playerstats", "/eventstats"], A, "🛠 Admin tools", "Event and player totals"),
 (["/userinfo", "/user"], A, "🛠 Admin tools", "Look up a player: /user ID|@name"),
 (["/findtier", "/tierusers", "/tierplayers"], A, "🛠 Admin tools", "List players by tier: /findtier 0-5"),
 (["/broadcast"], A, "🛠 Admin tools", "Message all players"),
 (["/backup", "/snapshot"], A, "🛠 Admin tools", "Create a database backup"),
 (["/syncbot", "/synccommands", "/sync"], A, "🛠 Admin tools", "Refresh the Telegram command menus (per role) and the Arena menu button"),
 (["/restart"], S, "👑 Owner / Sudo", "Pull latest git updates and restart the bot"),
 (["/syncreferrals"], A, "🛠 Admin tools", "Reconcile referral counters"),
 (["/exportrewards"], A, "🛠 Admin tools", "Export the rewards CSV"),
 (["/setlogschat", "/setlogs", "/setlog"], A, "🛠 Admin tools", "Set the log group"),
 (["/setbackupchat", "/setbackup"], A, "🛠 Admin tools", "Set the backup group"),
 (["/getchats", "/channels"], A, "🛠 Admin tools", "Show configured chats"),
 (["/testlog", "/testlogs"], A, "🛠 Admin tools", "Send a test log"),
 (["/bypassverify", "/unverify"], A, "🛠 Admin tools", "Bypass or reset a player's group verification"),
 (["/setcaptcha", "/unlockcaptcha", "/clearcaptcha", "/unlockallcaptcha", "/clearcaptchas", "/resetcaptcha"], A, "🛠 Admin tools", "Captcha controls"),
 (["/add", "/addpoints"], A, "🎪 Event ops", "Add event points to a player"),
 (["/setwicks", "/resetwicks", "/refillallwicks", "/resetallwicks"], A, "🎪 Event ops", "Set/reset diya wicks"),
 (["/setgharana", "/setsparks", "/settarget", "/resetshubh", "/resetallshubh"], A, "🎪 Event ops", "Set gharana, sparks, target; reset refills"),
 (["/setfestival", "/switchfestival", "/festival", "/festivals"], A, "🎪 Event ops", "Switch the festival theme (also changes the command menu)"),
 (["/dropbox", "/luckybox", "/shubhbox", "/dropdiya", "/flashdiya", "/droptrivia", "/riddle"], A, "🎪 Event ops", "Drop boxes, diyas and trivia in the group"),
 (["/rush on|off"], A, "🎪 Event ops", "Start or stop the Final Rush: /rush on, /rush off"),
 (["/stopevent", "/pauseevent", "/resumeevent", "/startevent", "/unpauseevent"], A, "🎪 Event ops", "Pause or resume the event"),
 (["/recoverscores", "/restorescores", "/syncscores", "/fixscores", "/rollbackscores", "/recoverextra", "/restorediff", "/auditscores"], A, "🎪 Event ops", "Score audit, recovery and rollback"),
 # ---- Sudo ----
 (["/addadmin"], S, "👑 Sudo (owners)", "Add an admin: /addadmin ID"),
 (["/deladmin"], S, "👑 Sudo (owners)", "Remove an admin: /deladmin ID"),
 (["/vault set"], S, "👑 Sudo (owners)", "Record the REAL deposit-account balance: /vault set pearls 3200"),
 (["/clawback"], S, "👑 Sudo (owners)", "Reverse a wrong credit: /clawback LEDGER_ID"),
 (["/setreserve"], S, "👑 Sudo (owners)", "Set the house reserve: /setreserve p 10000"),
 (["/query"], S, "👑 Sudo (owners)", "Run SQL (SELECT by default)"),
 (["/restore"], S, "👑 Sudo (owners)", "Restore the database from a backup file"),
 (["/resetevent", "/resetscores", "/resetpoints", "/resetreferrals"], S, "👑 Sudo (owners)", "Reset event data"),
 (["/setpoints"], S, "👑 Sudo (owners)", "Set a player's points"),
 (["/deleteuser"], S, "👑 Sudo (owners)", "Delete a player"),
 (["/cleandummy", "/purgedummy"], S, "👑 Sudo (owners)", "Purge test accounts"),
]
REGISTRY: List[Dict[str, Any]] = [{"names": n, "role": r, "cat": c, "desc": d} for n, r, c, d in _R]
ORDER = {U: 0, A: 1, S: 2}


def for_role(role: str) -> List[Dict[str, Any]]:
    """Entries a user of this role may use (sudo > admin > user)."""
    return [e for e in REGISTRY if ORDER[e["role"]] <= ORDER[role]]


def role_of(user_id: int, is_admin: bool, is_sudo: bool) -> str:
    return S if is_sudo else (A if is_admin else U)


def commands_pages(role: str, limit: int = 3500) -> List[str]:
    cats: Dict[str, List[Dict[str, Any]]] = {}
    for e in for_role(role):
        cats.setdefault(e["cat"], []).append(e)
    head = {U: "📖 <b>YOUR COMMANDS</b>", A: "📖 <b>YOUR COMMANDS</b> (admin)", S: "📖 <b>YOUR COMMANDS</b> (sudo owner)"}[role]
    blocks = [f"{head}\n<i>Tap a command to copy. Players see only the 🎰 💰 🏆 🪔 🎮 ℹ️ sections.</i>"]
    for cat, es in cats.items():
        lines = [f"\n<b>{cat}</b>"]
        for e in es:
            lines.append(f"• <code>{e['names'][0]}</code>" + (f" ({' '.join(e['names'][1:4])})" if len(e["names"]) > 1 else "") + f" — {e['desc']}")
        blocks.append("\n".join(lines))
    pages, cur = [], ""
    for b in blocks:
        if len(cur) + len(b) > limit and cur:
            pages.append(cur); cur = ""
        cur += b + "\n"
    if cur.strip():
        pages.append(cur)
    return pages


def arena_help_text(deposit_id, deposit_user) -> str:
    return (
        "🎰 <b>ORDINAL LEGACY: BET ARENA COMMANDS & GUIDE</b>\n━━━━━━━━━━━━━━━━━━━━━━\n\n"
        "<b>1️⃣ Deposit</b> pearls or tickets to "
        f"<code>{deposit_id}</code> ({deposit_user}), then <code>/dep p 500</code> or <code>/dep t 250</code>.\n"
        "<b>2️⃣ Play</b> in the Arena app or with buttons: Blackjack, Roulette (pick colours), Mines, Towers, Hi-Lo, Dice, Coinflip, Crash, Wheel, Slots, RPS, 7 Up/Down, Dart.\n"
        "<b>3️⃣ Convert</b> 80 pearls or 40 tickets into 1 🧪 enchant with <code>/convert</code> (one-way).\n\n"
        "⚔️ <b>PvP duels</b> pay 1.80x · 🤖 <b>House games</b> show their exact odds in <code>/odds</code>.\n"
        "🛡 House games have a daily winning limit that keeps the vault safe for everyone; PvP has none.\n\n"
        "<b>Handy commands</b>\n"
        "• <code>/bet</code> games menu · <code>/blackjack</code> · <code>/roulette</code> · <code>/towers</code> · <code>/mines</code> · <code>/hilo</code>\n"
        "• <code>/bal</code> balances · <code>/dep</code> deposit · <code>/withdraw</code> cash out · <code>/convert</code> enchants · <code>/odds</code> true odds\n"
        "• <code>/b dice p 100 h</code> quick bet · <code>/tip</code> · <code>/betlb</code> leaderboard · <code>/profile</code>\n"
        "• <code>/commands</code> every command you can use"
    )


def menu_commands(role: str, theme: str = "arcade") -> List[Dict[str, str]]:
    """Telegram setMyCommands payload (max 100, names a-z0-9_)."""
    user_core = [
        ("start", "Open the main menu"), ("bet", "Games menu: blackjack, roulette, dice and more"), ("blackjack", "Play Blackjack"),
        ("roulette", "Roulette with colour bets"), ("towers", "Towers: climb 1-6 floors"), ("mines", "Mines: reveal gems, cash out"),
        ("hilo", "Hi-Lo card game"), ("wallet", "Your pearls, tickets and enchants"), ("dep", "Deposit pearls or tickets"),
        ("convert", "Convert to enchants (one-way)"), ("odds", "True odds of every game"), ("withdraw", "Withdrawal status"),
        ("tip", "Tip another player"), ("betlb", "Top Bet Arena winners"), ("profile", "Your Bet Arena profile card"), ("earn", "Free pearls from ads"),
    ]
    festival = {
        "diwali": [("play", "Event mini-games"), ("chakri", "Chakri Whirl"), ("rangoli", "Rangoli"), ("mithai", "Mithai"), ("mydata", "Your event stats"), ("status", "Community sparks"), ("shubh", "Daily refill"), ("top", "Leaderboard")],
        "christmas": [("play", "Holiday mini-games"), ("mydata", "Your winter stats"), ("status", "Community snowflakes"), ("gift", "Send a gift"), ("top", "Leaderboard")],
        "arcade": [("ludo", "Ludo"), ("c4", "Connect 4"), ("2048", "2048 Sprint"), ("wordle", "Wordle"), ("top", "Top players")],
    }.get(theme, [])
    base = user_core + festival + [("help", "Player guide"), ("commands", "Every command you can use")]
    admin = [("vault", "Deposits, solvency, biggest holders"), ("balances", "All player balances"), ("trace", "Money trail of a player"), ("freeze", "Freeze a player"), ("unfreeze", "Unfreeze a player"),
             ("watch", "Fairness watch"), ("credit", "Credit a player"), ("pendingdeposits", "Pending deposit claims"), ("housestats", "House statistics"), ("betstats", "Betting statistics"),
             ("adminhelp", "Admin help"), ("broadcast", "Message all players"), ("backup", "Database backup"), ("sync", "Refresh command menus")]
    sudo = [("addadmin", "Add an admin"), ("deladmin", "Remove an admin"), ("clawback", "Reverse a wrong credit"), ("setreserve", "Set house reserve"), ("query", "Run SQL")]
    pairs = base + (admin if role in (A, S) else []) + (sudo if role == S else [])
    return [{"command": c, "description": d[:120]} for c, d in pairs][:100]
