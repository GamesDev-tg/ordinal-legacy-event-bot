import pytest
from fastapi.testclient import TestClient
from app.main import app

client = TestClient(app)

def test_live_ticker_endpoint():
    resp = client.get("/api/live/ticker")
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    assert "active_matches" in data
    assert "recent_feed" in data

def test_live_c4_room_creation_and_move():
    headers = {"Authorization": "dev_user_999901"}
    resp = client.post("/api/live/room/create", json={"game_type": "c4"}, headers=headers)
    assert resp.status_code == 200
    room_data = resp.json()
    game_id = room_data["game_id"]
    assert room_data["success"] is True

    # P2 joins
    headers_p2 = {"Authorization": "dev_user_999902"}
    resp_join = client.post("/api/live/room/join", json={"game_id": game_id, "game_type": "c4"}, headers=headers_p2)
    assert resp_join.status_code == 200

    # Get room state
    resp_state = client.get(f"/api/live/room/{game_id}?game_type=c4", headers=headers)
    assert resp_state.status_code == 200
    state = resp_state.json()
    assert state["status"] == "playing"
    assert state["turn"] == 1
    assert state["my_role"] == "p1"

    # P1 plays col 3
    resp_move = client.post("/api/live/c4/move", json={"game_id": game_id, "col": 3}, headers=headers)
    assert resp_move.status_code == 200
    move_data = resp_move.json()
    assert move_data["board"][5][3] == 1
    assert move_data["turn"] == 2

    # Cheer from spectator
    cheer_resp = client.post("/api/live/cheer", json={"game_id": game_id, "emoji": "🔥"}, headers={"Authorization": "dev_user_999903"})
    assert cheer_resp.status_code == 200
    assert cheer_resp.json()["emoji"] == "🔥"
