import time
import uuid
import random
from typing import Dict, Any, List, Optional, Tuple
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel
from app.routes.game_routes import extract_telegram_id
from app.arcade_engine import _ACTIVE_C4_GAMES, _check_c4_win, _get_c4_valid_cols, _drop_c4_piece, _award_arcade_win
from app.ludo_engine import _ACTIVE_LUDO_GAMES, roll_ludo_dice, move_ludo_pawn, forfeit_or_exit_ludo_game, join_ludo_game, start_ludo_game, fill_ludo_with_ai

router = APIRouter(prefix="/api/live", tags=["Live Gameplay"])

# In-memory store for live match spectator cheers & recent match feeds
_SPECTATOR_CHEERS: Dict[str, List[Dict[str, Any]]] = {} # game_id -> list of {emoji, sender, timestamp}
_RECENT_LIVE_EVENTS: List[Dict[str, Any]] = [
    {"type": "win", "game": "Connect 4", "winner": "SatoshiPro", "points": 3, "time": int(time.time()) - 120},
    {"type": "win", "game": "Ludo Arena", "winner": "CyberKnight", "points": 5, "time": int(time.time()) - 300},
    {"type": "win", "game": "2048 Satoshis", "winner": "PixelQueen", "points": 3, "time": int(time.time()) - 480}
]

# Matchmaking queue for quick pairing: game_type -> list of {user_id, user_name, queued_at}
_MATCHMAKING_QUEUES: Dict[str, List[Dict[str, Any]]] = {
    "c4": [],
    "ludo": []
}

class CreateRoomRequest(BaseModel):
    game_type: str # "c4" or "ludo"
    num_players: Optional[int] = 4 # for ludo

class JoinRoomRequest(BaseModel):
    game_id: str
    game_type: str # "c4" or "ludo"

class C4MoveRequest(BaseModel):
    game_id: str
    col: int

class LudoRollRequest(BaseModel):
    game_id: str

class LudoMoveRequest(BaseModel):
    game_id: str
    pawn_id: int

class CheerRequest(BaseModel):
    game_id: str
    emoji: str

@router.get("/ticker")
def get_live_ticker():
    """Returns active live games count and recent score feed ticker."""
    now = time.time()
    active_c4 = [
        {
            "id": g["id"],
            "type": "c4",
            "title": f"Connect 4: {g['p1_name']} vs {g['p2_name']}",
            "p1_name": g["p1_name"],
            "p2_name": g["p2_name"],
            "status": g["status"],
            "spectators": len(_SPECTATOR_CHEERS.get(g["id"], []))
        }
        for g in _ACTIVE_C4_GAMES.values()
        if g.get("status") in ("lobby", "playing")
    ]
    
    active_ludo = [
        {
            "id": g["id"],
            "type": "ludo",
            "title": f"Ludo Arena ({len(g['players'])}/{g['num_players']}P) - Host: {g['players'][0]['name']}",
            "players": [p["name"] for p in g["players"]],
            "status": g["status"],
            "spectators": len(_SPECTATOR_CHEERS.get(g["id"], []))
        }
        for g in _ACTIVE_LUDO_GAMES.values()
        if g.get("status") in ("lobby", "playing")
    ]

    return {
        "success": True,
        "active_matches": active_c4 + active_ludo,
        "active_matches_count": len(active_c4) + len(active_ludo),
        "recent_feed": _RECENT_LIVE_EVENTS[-10:]
    }

@router.post("/room/create")
def create_live_room(
    req: CreateRoomRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    """Creates a new live PvP room for Connect 4 or Ludo."""
    user_id = extract_telegram_id(authorization, x_telegram_id)
    from app.database import get_db_connection
    conn = get_db_connection()
    u = conn.execute("SELECT first_name, username FROM users WHERE telegram_id = ?", (user_id,)).fetchone()
    conn.close()
    user_name = u["first_name"] if u and u["first_name"] else f"Player_{user_id}"

    if req.game_type == "c4":
        from app.arcade_engine import start_c4_game
        game = start_c4_game(p1_id=user_id, p1_name=user_name, is_vs_ai=False)
        return {
            "success": True,
            "game_id": game["id"],
            "game_type": "c4",
            "status": game["status"],
            "room_url": f"?room={game['id']}&type=c4"
        }
    elif req.game_type == "ludo":
        from app.ludo_engine import create_ludo_game
        num = req.num_players or 4
        game = create_ludo_game(host_id=user_id, host_name=user_name, num_players=num)
        return {
            "success": True,
            "game_id": game["id"],
            "game_type": "ludo",
            "status": game["status"],
            "room_url": f"?room={game['id']}&type=ludo"
        }
    else:
        raise HTTPException(status_code=400, detail="Invalid game type for live room.")

@router.post("/room/join")
def join_live_room(
    req: JoinRoomRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    """Joins an existing live room."""
    user_id = extract_telegram_id(authorization, x_telegram_id)
    from app.database import get_db_connection
    conn = get_db_connection()
    u = conn.execute("SELECT first_name, username FROM users WHERE telegram_id = ?", (user_id,)).fetchone()
    conn.close()
    user_name = u["first_name"] if u and u["first_name"] else f"Player_{user_id}"

    if req.game_type == "c4":
        from app.arcade_engine import join_c4_game
        ok, msg = join_c4_game(req.game_id, user_id, user_name)
        if not ok and "already has 2 players" in msg:
            # Let them enter as spectator
            return {"success": True, "spectating": True, "message": "Room is full. Entering as spectator."}
        if not ok:
            raise HTTPException(status_code=400, detail=msg)
        return {"success": True, "spectating": False, "message": msg}
    elif req.game_type == "ludo":
        ok, msg = join_ludo_game(req.game_id, user_id, user_name)
        if not ok and ("started" in msg or "full" in msg):
            return {"success": True, "spectating": True, "message": "Match active. Entering as spectator."}
        if not ok:
            raise HTTPException(status_code=400, detail=msg)
        return {"success": True, "spectating": False, "message": msg}
    else:
        raise HTTPException(status_code=400, detail="Invalid game type.")

@router.post("/quickmatch")
def quickmatch(
    req: CreateRoomRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    """Matchmakes player with another waiting player or creates a lobby."""
    user_id = extract_telegram_id(authorization, x_telegram_id)
    from app.database import get_db_connection
    conn = get_db_connection()
    u = conn.execute("SELECT first_name, username FROM users WHERE telegram_id = ?", (user_id,)).fetchone()
    conn.close()
    user_name = u["first_name"] if u and u["first_name"] else f"Player_{user_id}"

    q = _MATCHMAKING_QUEUES.setdefault(req.game_type, [])
    # Clean expired entries (> 60 seconds)
    now = time.time()
    _MATCHMAKING_QUEUES[req.game_type] = [item for item in q if now - item["queued_at"] < 60 and item["user_id"] != user_id]
    q = _MATCHMAKING_QUEUES[req.game_type]

    if req.game_type == "c4":
        # Look for open active c4 lobbies first
        for g_id, g in _ACTIVE_C4_GAMES.items():
            if g["status"] == "lobby" and g["p1_id"] != user_id:
                from app.arcade_engine import join_c4_game
                join_c4_game(g_id, user_id, user_name)
                return {"success": True, "matched": True, "game_id": g_id, "game_type": "c4"}

        # If anyone in queue, pair up
        if q:
            opponent = q.pop(0)
            from app.arcade_engine import start_c4_game
            game = start_c4_game(p1_id=opponent["user_id"], p1_name=opponent["user_name"], p2_id=user_id, p2_name=user_name, is_vs_ai=False)
            return {"success": True, "matched": True, "game_id": game["id"], "game_type": "c4"}
        else:
            # Enqueue and create lobby
            from app.arcade_engine import start_c4_game
            game = start_c4_game(p1_id=user_id, p1_name=user_name, is_vs_ai=False)
            _MATCHMAKING_QUEUES[req.game_type].append({"user_id": user_id, "user_name": user_name, "queued_at": now})
            return {"success": True, "matched": False, "game_id": game["id"], "game_type": "c4", "waiting": True}

    elif req.game_type == "ludo":
        for g_id, g in _ACTIVE_LUDO_GAMES.items():
            if g["status"] == "lobby" and len(g["players"]) < g["num_players"] and not any(p["id"] == user_id for p in g["players"]):
                join_ludo_game(g_id, user_id, user_name)
                return {"success": True, "matched": True, "game_id": g_id, "game_type": "ludo"}

        from app.ludo_engine import create_ludo_game
        game = create_ludo_game(host_id=user_id, host_name=user_name, num_players=req.num_players or 4)
        return {"success": True, "matched": False, "game_id": game["id"], "game_type": "ludo", "waiting": True}

@router.get("/room/{game_id}")
def get_live_room_state(
    game_id: str,
    game_type: str = "c4",
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    """Fetches real-time game state, board, turns, and cheers for players & spectators."""
    caller_id = 0
    try:
        caller_id = extract_telegram_id(authorization, x_telegram_id)
    except Exception:
        pass

    cheers = _SPECTATOR_CHEERS.get(game_id, [])
    # Return last 10 cheers within 30 seconds
    now = time.time()
    recent_cheers = [c for c in cheers if now - c.get("timestamp", 0) < 30][-10:]

    if game_type == "c4":
        game = _ACTIVE_C4_GAMES.get(game_id)
        if not game:
            raise HTTPException(status_code=404, detail="Connect 4 room expired or not found.")
        
        my_role = "spectator"
        if caller_id == game["p1_id"]:
            my_role = "p1"
        elif caller_id == game["p2_id"]:
            my_role = "p2"

        return {
            "success": True,
            "game_type": "c4",
            "game_id": game_id,
            "board": game["board"],
            "turn": game["turn"],
            "status": game["status"],
            "winner": game["winner"],
            "p1_id": game["p1_id"],
            "p1_name": game["p1_name"],
            "p2_id": game["p2_id"],
            "p2_name": game["p2_name"],
            "is_vs_ai": game["is_vs_ai"],
            "my_role": my_role,
            "cheers": recent_cheers
        }

    elif game_type == "ludo":
        game = _ACTIVE_LUDO_GAMES.get(game_id)
        if not game:
            raise HTTPException(status_code=404, detail="Ludo room expired or not found.")

        my_role = "spectator"
        my_idx = -1
        for idx, p in enumerate(game["players"]):
            if p["id"] == caller_id:
                my_role = "player"
                my_idx = idx
                break

        return {
            "success": True,
            "game_type": "ludo",
            "game_id": game_id,
            "status": game["status"],
            "host_id": game["host_id"],
            "num_players": game["num_players"],
            "turn_idx": game["turn_idx"],
            "last_roll": game["last_roll"],
            "awaiting_pawn_choice": game["awaiting_pawn_choice"],
            "movable_pawns": game["movable_pawns"],
            "players": [
                {
                    "id": p["id"],
                    "name": p["name"],
                    "color_idx": p["color_idx"],
                    "color_name": p["color_name"],
                    "color_emoji": p["color_emoji"],
                    "is_ai": p["is_ai"],
                    "pawns": p["pawns"],
                    "rank": p.get("rank")
                }
                for p in game["players"]
            ],
            "winners": game.get("winners", []),
            "logs": game.get("logs", [])[-8:],
            "my_role": my_role,
            "my_idx": my_idx,
            "cheers": recent_cheers
        }
    else:
        raise HTTPException(status_code=400, detail="Unsupported game type.")

@router.post("/c4/move")
def live_c4_move(
    req: C4MoveRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    """Executes a live move in Connect 4."""
    user_id = extract_telegram_id(authorization, x_telegram_id)
    from app.arcade_engine import play_c4_turn
    res = play_c4_turn(req.game_id, user_id, req.col)
    if not res.get("success"):
        raise HTTPException(status_code=400, detail=res.get("error", "Invalid move."))

    game = _ACTIVE_C4_GAMES.get(req.game_id)
    if res.get("game_over") and game:
        winner_name = game["p1_name"] if game["winner"] == 1 else (game["p2_name"] if game["winner"] == 2 else "Tie")
        _RECENT_LIVE_EVENTS.append({
            "type": "win",
            "game": "Connect 4",
            "winner": winner_name,
            "points": 3 if game["winner"] in (1, 2) else 2,
            "time": int(time.time())
        })

    return {
        "success": True,
        "board": game["board"],
        "turn": game["turn"],
        "status": game["status"],
        "winner": game["winner"],
        "game_over": res.get("game_over", False)
    }

@router.post("/ludo/roll")
def live_ludo_roll(
    req: LudoRollRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    """Rolls dice in a live Ludo match."""
    user_id = extract_telegram_id(authorization, x_telegram_id)
    game = _ACTIVE_LUDO_GAMES.get(req.game_id)
    if not game:
        raise HTTPException(status_code=404, detail="Game not found.")
    curr_player = game["players"][game["turn_idx"]]
    if curr_player["id"] != user_id:
        raise HTTPException(status_code=400, detail=f"It is {curr_player['name']}'s turn!")

    res = roll_ludo_dice(req.game_id, user_id)
    return res

@router.post("/ludo/move")
def live_ludo_move(
    req: LudoMoveRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    """Moves pawn in a live Ludo match."""
    user_id = extract_telegram_id(authorization, x_telegram_id)
    game = _ACTIVE_LUDO_GAMES.get(req.game_id)
    if not game:
        raise HTTPException(status_code=404, detail="Game not found.")
    curr_player = game["players"][game["turn_idx"]]
    if curr_player["id"] != user_id:
        raise HTTPException(status_code=400, detail=f"It is {curr_player['name']}'s turn!")

    res = move_ludo_pawn(req.game_id, user_id, req.pawn_id)
    if game["status"] == "finished" and game.get("winners"):
        first_winner = game["winners"][0]
        _RECENT_LIVE_EVENTS.append({
            "type": "win",
            "game": "Ludo Arena",
            "winner": first_winner.get("name", "Player"),
            "points": 5,
            "time": int(time.time())
        })
    return res

@router.post("/ludo/start")
def live_ludo_start(
    req: LudoRollRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    """Host launches Ludo game immediately (auto-filling remaining slots with AI)."""
    user_id = extract_telegram_id(authorization, x_telegram_id)
    ok, msg = start_ludo_game(req.game_id, user_id)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return {"success": True, "message": msg}

@router.post("/cheer")
def send_live_cheer(
    req: CheerRequest,
    authorization: Optional[str] = Header(None),
    x_telegram_id: Optional[str] = Header(None)
):
    """Spectator or player drops a floating emoji cheer into the match."""
    caller_id = 0
    caller_name = "Spectator"
    try:
        caller_id = extract_telegram_id(authorization, x_telegram_id)
        from app.database import get_db_connection
        conn = get_db_connection()
        u = conn.execute("SELECT first_name FROM users WHERE telegram_id = ?", (caller_id,)).fetchone()
        conn.close()
        if u and u["first_name"]:
            caller_name = u["first_name"]
    except Exception:
        pass

    allowed = ["🔥", "👏", "💥", "👑", "🚀", "❤️", "🎲"]
    emoji = req.emoji if req.emoji in allowed else "🔥"

    q = _SPECTATOR_CHEERS.setdefault(req.game_id, [])
    q.append({
        "emoji": emoji,
        "sender": caller_name,
        "timestamp": time.time()
    })
    # Keep last 25 cheers
    if len(q) > 25:
        _SPECTATOR_CHEERS[req.game_id] = q[-25:]

    return {"success": True, "emoji": emoji}
