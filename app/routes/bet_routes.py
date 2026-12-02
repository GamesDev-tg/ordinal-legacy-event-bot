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

class BotStartRequest(BaseModel):
    game_type: str
    resource_type: str
    stake: float = Field(..., gt=0)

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
        "games": list(BETTING_GAMES.values())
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
    uid = extract_telegram_id(authorization, x_telegram_id)
    res = create_deposit_request(uid, req.resource_type, req.amount, req.tx_note or "")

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
    extract_telegram_id(authorization, x_telegram_id)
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
    uid = extract_telegram_id(authorization, x_telegram_id)
    return play_instant_bot_bet(uid, req.game_type, req.resource_type, req.stake, req.payload)

@router.post("/bot/start")
def api_bot_stateful_start(
    req: BotStartRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    uid = extract_telegram_id(authorization, x_telegram_id)
    return start_stateful_bot_game(uid, req.game_type, req.resource_type, req.stake)

@router.post("/bot/action")
def api_bot_stateful_action(
    req: MatchActionRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    uid = extract_telegram_id(authorization, x_telegram_id)
    return action_stateful_bot_game(uid, req.match_id, req.payload)

@router.post("/pvp/create")
def api_pvp_create(
    req: PvpCreateRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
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
    uid = extract_telegram_id(authorization, x_telegram_id)
    return join_pvp_wager(uid, req.match_id, req.payload)

@router.post("/pvp/action")
def api_pvp_action(
    req: MatchActionRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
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
def api_admin_treasury(admin_id: int):
    if admin_id not in get_all_admin_ids():
        raise HTTPException(status_code=403, detail="Unauthorized: Admin required.")
    return {"success": True, "treasury": get_house_treasury_stats()}

@router.post("/admin/credit")
def api_admin_credit(req: AdminCreditRequest):
    if req.admin_telegram_id not in get_all_admin_ids():
        raise HTTPException(status_code=403, detail="Unauthorized: Admin required.")
    return admin_credit_user_resource(req.target_telegram_id, req.resource_type, req.amount, req.admin_telegram_id, req.note or "Admin Deposit Credit")

@router.post("/admin/approve_deposit")
def api_admin_approve_deposit(req: AdminProcessDepositRequest):
    if req.admin_telegram_id not in get_all_admin_ids():
        raise HTTPException(status_code=403, detail="Unauthorized: Admin required.")
    return process_deposit_request(req.deposit_id, req.admin_telegram_id, req.approve)
