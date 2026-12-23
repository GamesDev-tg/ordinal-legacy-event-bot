from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field
from typing import Optional, Dict, Any
from app.config import settings
from app.database import is_withdrawals_paused, get_all_admin_ids, get_db_connection
from app.routes.game_routes import extract_telegram_id
from app.betting_engine import (
    BETTING_GAMES,
    get_user_wallet_summary,
    create_deposit_request,
    process_deposit_request,
    admin_credit_user_resource,
    get_house_treasury_stats,
    play_instant_bot_bet,
    start_stateful_bot_game,
    action_stateful_bot_game,
    create_pvp_wager,
    cancel_pvp_wager,
    join_pvp_wager,
    action_pvp_live_game,
    get_bet_match_state,
    get_open_pvp_lobbies,
    get_bet_leaderboard,
)


def _require_mini_app_betting_enabled():
    if not settings.MINI_APP_BETTING_ENABLED:
        raise HTTPException(
            status_code=403,
            detail="🎰 The Arena is switched off right now. Use /bet in @OrdinalLegacyEventBot chat to play, or ask an admin to enable it.",
        )

router = APIRouter(prefix="/api/bet", tags=["Betting Arena"])

class DepositCreateRequest(BaseModel):
    resource_type: str
    amount: float = Field(..., gt=0)
    tx_note: Optional[str] = ""

class BotInstantPlayRequest(BaseModel):
    game_type: str
    resource_type: str
    stake: float = Field(..., gt=0)
    payload: Dict[str, Any] = {}
    request_id: Optional[str] = None

class ConvertRequest(BaseModel):
    resource_type: str
    amount: float


class BotStartRequest(BaseModel):
    game_type: str
    resource_type: str
    stake: float = Field(..., gt=0)
    options: Optional[Dict[str, Any]] = None

class MatchActionRequest(BaseModel):
    match_id: str
    payload: Dict[str, Any] = {}

class PvpCreateRequest(BaseModel):
    game_type: str
    resource_type: str
    stake: float = Field(..., gt=0)
    choice_payload: Dict[str, Any] = {}

class PvpJoinRequest(BaseModel):
    match_id: str
    payload: Dict[str, Any] = {}

class PvpCancelRequest(BaseModel):
    match_id: str

class AdminCreditRequest(BaseModel):
    admin_telegram_id: int
    target_telegram_id: int
    resource_type: str
    amount: float
    note: Optional[str] = "Admin Deposit Verification"

class AdminProcessDepositRequest(BaseModel):
    admin_telegram_id: int
    deposit_id: str
    approve: bool = True

@router.get("/config")
def api_bet_config():
    return {
        "success": True,
        "mode": "betting_arena",
        "deposit_account_id": settings.DEPOSIT_ACCOUNT_ID,
        "deposit_account_username": settings.DEPOSIT_ACCOUNT_USERNAME,
        "withdrawals_paused": is_withdrawals_paused(),
        "pvp_multiplier": settings.PVP_WIN_MULTIPLIER,
        "bot_multiplier": settings.BOT_WIN_MULTIPLIER,
        "resources": settings.SUPPORTED_RESOURCES,
        "games": list(BETTING_GAMES.values()),
        "ads": {
            "adsgram_block_id": settings.ADSGRAM_BLOCK_ID,
            "adsgram_task_block_id": settings.ADSGRAM_TASK_BLOCK_ID,
            "adsgram_debug": settings.ADSGRAM_DEBUG,
            "monetag_zone_id": settings.MONETAG_ZONE_ID,
            "monetag_sdk_url": settings.MONETAG_SDK_URL,
            "reward_pearls": settings.AD_REWARD_PEARLS,
            "reward_tickets": settings.AD_REWARD_TICKETS,
            "daily_limit": settings.AD_DAILY_LIMIT,
            "ads_required": settings.ADS_REQUIRED_PER_CLAIM,
        },
    }

@router.get("/wallet")
def api_bet_wallet(
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    uid = extract_telegram_id(authorization, x_telegram_id)
    return {"success": True, "wallet": get_user_wallet_summary(uid)}

@router.post("/deposit")
async def api_bet_deposit(
    req: DepositCreateRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    raise HTTPException(status_code=400, detail="🎮 Free-Play Mode is active — deposits are disabled.")

    # Notify Admins in Telegram DM with 1-tap Approve/Reject inline buttons
    try:
        from app.bot import send_telegram_message
        res_icon = settings.SUPPORTED_RESOURCES[req.resource_type]["icon"]
        res_name = settings.SUPPORTED_RESOURCES[req.resource_type]["name"]
        conn = get_db_connection()
        u_row = conn.execute("SELECT first_name, username FROM users WHERE telegram_id = ?", (uid,)).fetchone()
        conn.close()
        uname = f"@{u_row['username']}" if u_row and u_row["username"] else (u_row["first_name"] if u_row else f"User_{uid}")
        admin_text = (
            f"📥 <b>NEW DEPOSIT CLAIM ({res['deposit_id']})</b>\n\n"
            f"👤 Player: <b>{uname}</b> (<code>{uid}</code>)\n"
            f"💎 Resource: <b>{res_icon} {req.amount} {res_name}</b>\n"
            f"🏦 Sent To: <b>{settings.DEPOSIT_ACCOUNT_USERNAME}</b> (<code>{settings.DEPOSIT_ACCOUNT_ID}</code>)\n"
            f"📝 Proof / Note: <code>{req.tx_note or 'None provided'}</code>\n\n"
            f"Verify receipt in {settings.DEPOSIT_ACCOUNT_USERNAME} and approve below:"
        )
        kb = {
            "inline_keyboard": [[
                {"text": f"✅ Approve +{req.amount} {res_icon}", "callback_data": f"dep_approve:{res['deposit_id']}"},
                {"text": "❌ Reject", "callback_data": f"dep_reject:{res['deposit_id']}"}
            ]]
        }
        for adm_id in get_all_admin_ids():
            await send_telegram_message(adm_id, admin_text, reply_markup=kb)
    except Exception:
        pass

    return res

@router.post("/withdraw")
def api_bet_withdraw(
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    raise HTTPException(status_code=400, detail="🎮 Free-Play Mode is active — withdrawals are disabled.")
    if is_withdrawals_paused():
        raise HTTPException(
            status_code=403,
            detail="⏸️ Withdrawals are currently PAUSED while Arena liquidity pools are scaling. Deposits and Live Betting remain 100% active, and all your winnings are safely saved in your Vault."
        )
    raise HTTPException(status_code=400, detail="Contact @OrdinaL_Finance admin for withdrawal processing.")

@router.post("/bot/play")
def api_bot_instant_play(
    req: BotInstantPlayRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    _require_mini_app_betting_enabled()
    uid = extract_telegram_id(authorization, x_telegram_id)
    # SECURITY: web clients must never choose the outcome. Only the Telegram bot
    # (which passes Telegram's own dice value) may use forced_* keys.
    safe_payload = {k: v for k, v in (req.payload or {}).items()
                    if not str(k).lower().startswith("forced_")}
    if req.request_id:
        safe_payload["request_id"] = req.request_id
    res = play_instant_bot_bet(uid, req.game_type, req.resource_type, req.stake, safe_payload)
    try:
        from app.bot import send_bot_log_sync
        icon = settings.SUPPORTED_RESOURCES[req.resource_type]["icon"]
        send_bot_log_sync(f"🤖 <b>[BOT BET]</b> Player <code>{uid}</code> bet <b>{req.stake} {icon}</b> on <b>{req.game_type}</b> ➔ Payout: <b>{res['payout']} {icon}</b> ({res['multiplier']}x)")
    except Exception:
        pass
    return res

@router.post("/bot/start")
def api_bot_stateful_start(
    req: BotStartRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    _require_mini_app_betting_enabled()
    uid = extract_telegram_id(authorization, x_telegram_id)
    return start_stateful_bot_game(uid, req.game_type, req.resource_type, req.stake, req.options)

@router.post("/bot/action")
def api_bot_stateful_action(
    req: MatchActionRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    _require_mini_app_betting_enabled()
    uid = extract_telegram_id(authorization, x_telegram_id)
    return action_stateful_bot_game(uid, req.match_id, req.payload)

@router.post("/pvp/create")
def api_pvp_create(
    req: PvpCreateRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    _require_mini_app_betting_enabled()
    uid = extract_telegram_id(authorization, x_telegram_id)
    return create_pvp_wager(uid, req.game_type, req.resource_type, req.stake, req.choice_payload)

@router.post("/pvp/cancel")
def api_pvp_cancel(
    req: PvpCancelRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    uid = extract_telegram_id(authorization, x_telegram_id)
    return cancel_pvp_wager(uid, req.match_id)

@router.post("/pvp/join")
def api_pvp_join(
    req: PvpJoinRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    _require_mini_app_betting_enabled()
    uid = extract_telegram_id(authorization, x_telegram_id)
    res = join_pvp_wager(uid, req.match_id, req.payload)
    try:
        from app.bot import send_bot_log_sync
        if res.get("finished"):
            send_bot_log_sync(f"⚔️ <b>[PVP SETTLED]</b> Match <code>{req.match_id}</code> ({res['game_type']}) ➔ Winner: <b>{res.get('winner_name')}</b> (Payout: <b>{res.get('payout')}</b>, House Rake: <b>{res.get('house_fee')}</b>)")
        else:
            send_bot_log_sync(f"⚔️ <b>[PVP STARTED]</b> Player <code>{uid}</code> joined match <code>{req.match_id}</code> ({res['game_type']}).")
    except Exception:
        pass
    return res

@router.post("/pvp/action")
def api_pvp_action(
    req: MatchActionRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    _require_mini_app_betting_enabled()
    uid = extract_telegram_id(authorization, x_telegram_id)
    return action_pvp_live_game(uid, req.match_id, req.payload)

@router.get("/lobbies")
def api_bet_lobbies():
    return get_open_pvp_lobbies()

@router.get("/match/{match_id}")
def api_bet_match_state(
    match_id: str,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    caller_id = 0
    try:
        caller_id = extract_telegram_id(authorization, x_telegram_id)
    except Exception:
        pass
    return get_bet_match_state(match_id, caller_id)

@router.get("/leaderboard")
def api_bet_leaderboard():
    return get_bet_leaderboard()

@router.get("/admin/treasury")
def api_admin_treasury(admin_id: int, authorization: Optional[str] = Header(None), x_telegram_id: Optional[str] = Header(None)):
    from app.auth import require_admin_caller
    require_admin_caller(admin_id, authorization, x_telegram_id)
    return {"success": True, "treasury": get_house_treasury_stats()}

@router.post("/admin/credit")
def api_admin_credit(req: AdminCreditRequest, authorization: Optional[str] = Header(None), x_telegram_id: Optional[str] = Header(None)):
    from app.auth import require_admin_caller
    require_admin_caller(req.admin_telegram_id, authorization, x_telegram_id)
    return admin_credit_user_resource(req.target_telegram_id, req.resource_type, req.amount, req.admin_telegram_id, req.note or "Admin Deposit Credit")

@router.post("/admin/approve_deposit")
def api_admin_approve_deposit(req: AdminProcessDepositRequest, authorization: Optional[str] = Header(None), x_telegram_id: Optional[str] = Header(None)):
    from app.auth import require_admin_caller
    require_admin_caller(req.admin_telegram_id, authorization, x_telegram_id)
    res = process_deposit_request(req.deposit_id, req.admin_telegram_id, req.approve)
    try:
        from app.bot import send_bot_log_sync
        icon = settings.SUPPORTED_RESOURCES[res["resource_type"]]["icon"]
        send_bot_log_sync(f"🏦 <b>[DEPOSIT {res['status'].upper()}]</b> <code>{req.deposit_id}</code> for <code>{res['telegram_id']}</code>: <b>{res['amount']} {icon}</b> (Admin: <code>{req.admin_telegram_id}</code>)")
    except Exception:
        pass
    return res


class AdClaimRequest(BaseModel):
    resource_type: str = "pearls"
    provider: str = "adsgram"
    ticket: Optional[str] = None


@router.post("/ads/start")
def api_ads_start(authorization: Optional[str] = Header(None), x_telegram_id: Optional[str] = Header(None)):
    uid = extract_telegram_id(authorization, x_telegram_id)
    from app.ad_rewards import start_ad
    return start_ad(uid)


def _check_ticket(uid, req):
    import os
    if req.ticket or os.getenv("AD_REQUIRE_TICKET", "") == "1":
        from app.ad_rewards import consume_ticket
        consume_ticket(uid, req.ticket or "")


@router.get("/ads/status")
def api_ads_status(
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None),
):
    uid = extract_telegram_id(authorization, x_telegram_id)
    from app.betting_engine import get_user_ad_status
    return {"success": True, **get_user_ad_status(uid)}



def _client_ad_claims_allowed():
    import os
    # Browser-side ad claims are ON (Adsgram is not available), protected by per-user limits,
    # a global daily budget (AD_DAILY_BUDGET_*) and optional one-time tickets (AD_REQUIRE_TICKET=1).
    # Set ALLOW_CLIENT_AD_CLAIMS=0 to switch them off.
    return os.getenv("ALLOW_CLIENT_AD_CLAIMS", "1") != "0"

@router.post("/ads/claim")
def api_ads_claim(
    req: AdClaimRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None),
):
    uid = extract_telegram_id(authorization, x_telegram_id)
    if not _client_ad_claims_allowed():
        raise HTTPException(status_code=403, detail="Ad rewards are credited automatically after the ad finishes.")
    _check_ticket(uid, req)
    from app.betting_engine import claim_ad_reward
    return claim_ad_reward(uid, req.resource_type, req.provider)


@router.get("/ads/adsgram-callback")
def api_adsgram_s2s_callback(userid: int, resource: str = "pearls", secret: str = ""):
    """Server-to-Server (S2S) reward webhook for Adsgram rewarded ads."""
    import hmac as _hmac
    # Fail closed: if no secret is configured, the webhook is disabled (not open to everyone).
    if not settings.ADSGRAM_WEBHOOK_SECRET or not _hmac.compare_digest(secret.encode(), settings.ADSGRAM_WEBHOOK_SECRET.encode()):
        raise HTTPException(status_code=403, detail="Invalid webhook secret")
    from app.betting_engine import claim_ad_reward
    return claim_ad_reward(int(userid), resource, provider="adsgram_s2s")


@router.post("/ads/step")
def api_ads_step(
    req: AdClaimRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None),
):
    uid = extract_telegram_id(authorization, x_telegram_id)
    if not _client_ad_claims_allowed():
        raise HTTPException(status_code=403, detail="Ad rewards are credited automatically after the ad finishes.")
    _check_ticket(uid, req)
    from app.betting_engine import record_ad_step
    return record_ad_step(uid, req.resource_type, req.provider)


# ---------------- Fairness, history and player limits ----------------
class LimitsRequest(BaseModel):
    resource_type: str
    daily_loss: Optional[float] = None
    exclude_days: Optional[int] = None

@router.get("/odds")
def api_odds():
    from app.transparency import get_odds_table
    return get_odds_table()

@router.get("/history")
def api_history(limit: int = 30, authorization: Optional[str] = Header(None), x_telegram_id: Optional[str] = Header(None)):
    uid = extract_telegram_id(authorization, x_telegram_id)
    from app.transparency import get_bet_history
    return get_bet_history(uid, limit)

@router.get("/limits")
def api_get_limits(authorization: Optional[str] = Header(None), x_telegram_id: Optional[str] = Header(None)):
    uid = extract_telegram_id(authorization, x_telegram_id)
    from app.transparency import get_player_limits
    return get_player_limits(uid)

@router.post("/limits")
def api_set_limits(req: LimitsRequest, authorization: Optional[str] = Header(None), x_telegram_id: Optional[str] = Header(None)):
    uid = extract_telegram_id(authorization, x_telegram_id)
    from app.transparency import set_player_limits
    return set_player_limits(uid, req.resource_type, req.daily_loss, req.exclude_days)


@router.get("/admin/vault")
def api_admin_vault(admin_id: int, authorization: Optional[str] = Header(None), x_telegram_id: Optional[str] = Header(None)):
    from app.auth import require_admin_caller
    require_admin_caller(admin_id, authorization, x_telegram_id)
    from app.vault import get_vault_report, get_recent_deposits
    return {**get_vault_report(), "recent": get_recent_deposits(25)}


# ---------------- Converter (one-way) ----------------
@router.get("/convert/rates")
def api_convert_rates():
    from app.enchant import RATES
    return {"success": True, "rates": RATES, "reversible": False}


@router.post("/convert")
def api_convert(req: ConvertRequest, authorization: Optional[str] = Header(None), x_telegram_id: Optional[str] = Header(None)):
    uid = extract_telegram_id(authorization, x_telegram_id)
    from app.enchant import convert
    return convert(uid, req.resource_type, req.amount)


# ---------------- Live table limits for the Arena UI ----------------
@router.get("/table")
def api_table(resource: str = "pearls", authorization: Optional[str] = Header(None), x_telegram_id: Optional[str] = Header(None)):
    extract_telegram_id(authorization, x_telegram_id)
    if resource not in settings.SUPPORTED_RESOURCES:
        raise HTTPException(status_code=400, detail="Unknown resource.")
    from app import risk
    from app.betting_engine import _fmt_amt
    cfg = settings.SUPPORTED_RESOURCES[resource]
    conn = get_db_connection()
    try:
        games, level = {}, "normal"
        for gid in ("dice", "coinflip", "rps", "7up", "dart", "slots", "wheel", "crash", "roulette", "towers", "mines", "hilo", "blackjack"):
            pu = {"mines": 4.0, "blackjack": 2.8, "towers": 4.0}.get(gid)
            st = risk.table_state(conn, resource, gid, pu)
            level = st["level"]
            games[gid] = {"max": _fmt_amt(st["limit"]), "min": cfg["min_bet"], "open": st["limit"] >= cfg["min_bet"]}
        return {"success": True, "resource": resource, "level": level, "games": games, "win_cap": risk.daily_win_cap(conn, resource)}
    finally:
        conn.close()
