import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.database import init_db, get_db_connection
from app.config import settings
from app.betting_engine import admin_credit_user_resource, get_house_treasury_stats, BETTING_GAMES

client = TestClient(app)

@pytest.fixture(autouse=True)
def setup_db():
    init_db()
    yield

def test_bet_config_has_10_games_and_deposit_account():
    resp = client.get("/api/bet/config")
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    assert data["deposit_account_id"] == 8687313323
    assert data["deposit_account_username"] == "@OrdinaL_Finance"
    assert data["pvp_multiplier"] == 1.80
    assert data["bot_multiplier"] == 1.90
    assert len(data["games"]) == 10
    assert set(BETTING_GAMES.keys()) == {
        "coinflip", "dice", "mines", "crash", "wheel", "hilo", "rps", "connect4", "ludo", "sprint2048"
    }

def test_deposit_approval_and_paused_withdrawal():
    uid = 7771001
    headers = {"x-telegram-id": str(uid), "Authorization": f"dev_user_{uid}"}

    # 1. Withdraw is paused
    w_resp = client.post("/api/bet/withdraw", headers=headers)
    assert w_resp.status_code == 403
    assert "PAUSED" in w_resp.json()["detail"].upper()

    # 2. Submit deposit request for 500 Pearls
    dep_resp = client.post(
        "/api/bet/deposit",
        json={"resource_type": "pearls", "amount": 500, "tx_note": "tx_hash_abc"},
        headers=headers
    )
    assert dep_resp.status_code == 200
    dep_id = dep_resp.json()["deposit_id"]
    assert dep_resp.json()["deposit_target_id"] == 8687313323

    # 3. Admin approves deposit
    admin_id = settings.ADMIN_IDS[0]
    app_resp = client.post(
        "/api/bet/admin/approve_deposit",
        json={"admin_telegram_id": admin_id, "deposit_id": dep_id, "approve": True}
    )
    assert app_resp.status_code == 200
    assert app_resp.json()["status"] == "credited"
    assert app_resp.json()["new_balance"] >= 500

def test_pvp_1_8x_payout_and_10_percent_house_rake():
    p1 = 7772001
    p2 = 7772002
    admin_id = settings.ADMIN_IDS[0]

    # Reset wallets for clean math check
    conn = get_db_connection()
    with conn:
        conn.execute("DELETE FROM resource_wallets WHERE telegram_id IN (?, ?)", (p1, p2))
    conn.close()

    admin_credit_user_resource(p1, "pearls", 200.0, admin_id)
    admin_credit_user_resource(p2, "pearls", 200.0, admin_id)
    before_stats = get_house_treasury_stats()

    h1 = {"x-telegram-id": str(p1), "Authorization": f"dev_user_{p1}"}
    h2 = {"x-telegram-id": str(p2), "Authorization": f"dev_user_{p2}"}

    # P1 creates Coinflip PvP challenge for 100 Pearls
    c_resp = client.post(
        "/api/bet/pvp/create",
        json={"game_type": "coinflip", "resource_type": "pearls", "stake": 100, "choice_payload": {"choice": "heads"}},
        headers=h1
    )
    assert c_resp.status_code == 200
    match_id = c_resp.json()["match_id"]
    assert c_resp.json()["potential_win"] == 180.0

    # P2 joins
    j_resp = client.post("/api/bet/pvp/join", json={"match_id": match_id}, headers=h2)
    assert j_resp.status_code == 200
    j_data = j_resp.json()
    assert j_data["finished"] is True
    assert j_data["payout"] == 180.0
    assert j_data["house_fee"] == 20.0

    after_stats = get_house_treasury_stats()
    assert round(after_stats["pearls_rake_earned"] - before_stats["pearls_rake_earned"], 2) == 20.0
    assert round(after_stats["pearls_reserve"] - before_stats["pearls_reserve"], 2) == 20.0

    # Winner balance is 200 - 100 + 180 = 280; loser is 200 - 100 = 100
    w1 = client.get("/api/bet/wallet", headers=h1).json()["wallet"]["pearls_balance"]
    w2 = client.get("/api/bet/wallet", headers=h2).json()["wallet"]["pearls_balance"]
    assert sorted([w1, w2]) == [100.0, 280.0]

def test_pvp_cancel_refunds_100_percent():
    p1 = 7773001
    admin_credit_user_resource(p1, "tickets", 50.0, settings.ADMIN_IDS[0])
    h1 = {"x-telegram-id": str(p1), "Authorization": f"dev_user_{p1}"}
    before = client.get("/api/bet/wallet", headers=h1).json()["wallet"]["tickets_balance"]

    c_resp = client.post(
        "/api/bet/pvp/create",
        json={"game_type": "dice", "resource_type": "tickets", "stake": 25},
        headers=h1
    )
    match_id = c_resp.json()["match_id"]
    during = client.get("/api/bet/wallet", headers=h1).json()["wallet"]["tickets_balance"]
    assert during == before - 25.0

    can_resp = client.post("/api/bet/pvp/cancel", json={"match_id": match_id}, headers=h1)
    assert can_resp.status_code == 200
    after = client.get("/api/bet/wallet", headers=h1).json()["wallet"]["tickets_balance"]
    assert after == before

def test_all_bot_games_instant_and_stateful():
    uid = 900112233 # Demo user gets 150 Pearls & 75 Tickets automatically
    headers = {"x-telegram-id": str(uid), "Authorization": f"dev_user_{uid}"}

    # 1. Instant bot games
    for g_id, payload in [
        ("coinflip", {"choice": "heads"}),
        ("dice", {"direction": "high"}),
        ("wheel", {}),
        ("crash", {"target": 1.5}),
        ("rps", {"move": "rock"}),
    ]:
        r = client.post(
            "/api/bet/bot/play",
            json={"game_type": g_id, "resource_type": "pearls", "stake": 5, "payload": payload},
            headers=headers
        )
        assert r.status_code == 200
        assert r.json()["multiplier"] in (0.0, 0.4, 0.8, 1.1, 1.3, 1.5, 1.9)

    # 2. Stateful games: Mines, HiLo, Connect4, 2048 Sprint, Ludo
    for sg_id in ["mines", "hilo", "connect4", "sprint2048", "ludo"]:
        sr = client.post(
            "/api/bet/bot/start",
            json={"game_type": sg_id, "resource_type": "tickets", "stake": 2},
            headers=headers
        )
        assert sr.status_code == 200
        m_id = sr.json()["match_id"]
        assert sr.json()["game_type"] == sg_id

        if sg_id == "connect4":
            ar = client.post("/api/bet/bot/action", json={"match_id": m_id, "payload": {"col": 3}}, headers=headers)
            assert ar.status_code == 200
        elif sg_id == "sprint2048":
            ar = client.post("/api/bet/bot/action", json={"match_id": m_id, "payload": {"direction": "left"}}, headers=headers)
            assert ar.status_code == 200
        elif sg_id == "ludo":
            ar = client.post("/api/bet/bot/action", json={"match_id": m_id, "payload": {"action": "roll"}}, headers=headers)
            assert ar.status_code == 200
        elif sg_id == "mines":
            ar = client.post("/api/bet/bot/action", json={"match_id": m_id, "payload": {"tile": 0}}, headers=headers)
            assert ar.status_code == 200
        elif sg_id == "hilo":
            ar = client.post("/api/bet/bot/action", json={"match_id": m_id, "payload": {"guess": "high"}}, headers=headers)
            assert ar.status_code == 200
