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

    # 1b. Below minimum deposit rejected (<500 pearls / <250 tickets)
    low_dep_p = client.post("/api/bet/deposit", json={"resource_type": "pearls", "amount": 499}, headers=headers)
    assert low_dep_p.status_code == 400
    low_dep_t = client.post("/api/bet/deposit", json={"resource_type": "tickets", "amount": 249}, headers=headers)
    assert low_dep_t.status_code == 400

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
    admin_credit_user_resource(p1, "tickets", 100.0, settings.ADMIN_IDS[0])
    h1 = {"x-telegram-id": str(p1), "Authorization": f"dev_user_{p1}"}
    before = client.get("/api/bet/wallet", headers=h1).json()["wallet"]["tickets_balance"]

    c_resp = client.post(
        "/api/bet/pvp/create",
        json={"game_type": "dice", "resource_type": "tickets", "stake": 50},
        headers=h1
    )
    match_id = c_resp.json()["match_id"]
    during = client.get("/api/bet/wallet", headers=h1).json()["wallet"]["tickets_balance"]
    assert during == before - 50.0

    can_resp = client.post("/api/bet/pvp/cancel", json={"match_id": match_id}, headers=h1)
    assert can_resp.status_code == 200
    after = client.get("/api/bet/wallet", headers=h1).json()["wallet"]["tickets_balance"]
    assert after == before

def test_all_bot_games_instant_and_stateful():
    uid = 900112233 # Demo user gets 1000 Pearls & 500 Tickets
    admin_credit_user_resource(uid, "pearls", 1000.0, settings.ADMIN_IDS[0])
    admin_credit_user_resource(uid, "tickets", 500.0, settings.ADMIN_IDS[0])
    headers = {"x-telegram-id": str(uid), "Authorization": f"dev_user_{uid}"}

    # Below min bet rejected (<100 pearls / <50 tickets)
    assert client.post("/api/bet/bot/play", json={"game_type": "coinflip", "resource_type": "pearls", "stake": 99, "payload": {"choice": "heads"}}, headers=headers).status_code == 400
    assert client.post("/api/bet/bot/play", json={"game_type": "coinflip", "resource_type": "tickets", "stake": 49, "payload": {"choice": "heads"}}, headers=headers).status_code == 400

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
            json={"game_type": g_id, "resource_type": "pearls", "stake": 100, "payload": payload},
            headers=headers
        )
        assert r.status_code == 200
        assert r.json()["multiplier"] in (0.0, 0.4, 0.8, 1.1, 1.3, 1.5, 1.9)

    # 2. Stateful games: Mines, HiLo, Connect4, 2048 Sprint, Ludo
    for sg_id in ["mines", "hilo", "connect4", "sprint2048", "ludo"]:
        sr = client.post(
            "/api/bet/bot/start",
            json={"game_type": sg_id, "resource_type": "tickets", "stake": 50},
            headers=headers
        )
        assert sr.status_code == 200
        m_id = sr.json()["match_id"]
        assert sr.json()["game_type"] == sg_id

        if sg_id == "connect4":
            ar = client.post("/api/bet/bot/action", json={"match_id": m_id, "payload": {"col": 3}}, headers=headers)
            assert ar.status_code == 200
            ar2 = client.post("/api/bet/bot/action", json={"match_id": m_id, "payload": {"action": "forfeit"}}, headers=headers)
            assert ar2.status_code == 200
            assert ar2.json()["finished"] is True
        elif sg_id == "sprint2048":
            for d in ["left", "down", "right", "up"]:
                ar = client.post("/api/bet/bot/action", json={"match_id": m_id, "payload": {"direction": d}}, headers=headers)
                assert ar.status_code == 200
            fr = client.post("/api/bet/bot/action", json={"match_id": m_id, "payload": {"action": "finish"}}, headers=headers)
            assert fr.status_code == 200
            assert fr.json()["finished"] is True
        elif sg_id == "ludo":
            ar = client.post("/api/bet/bot/action", json={"match_id": m_id, "payload": {"action": "roll"}}, headers=headers)
            assert ar.status_code == 200
            fr = client.post("/api/bet/bot/action", json={"match_id": m_id, "payload": {"action": "forfeit"}}, headers=headers)
            assert fr.status_code == 200
            assert fr.json()["finished"] is True
        elif sg_id == "mines":
            ar = client.post("/api/bet/bot/action", json={"match_id": m_id, "payload": {"tile": 0}}, headers=headers)
            assert ar.status_code == 200
            if not ar.json()["finished"]:
                cr = client.post("/api/bet/bot/action", json={"match_id": m_id, "payload": {"action": "cashout"}}, headers=headers)
                assert cr.status_code == 200
                assert cr.json()["multiplier"] == 1.2
        elif sg_id == "hilo":
            ar = client.post("/api/bet/bot/action", json={"match_id": m_id, "payload": {"guess": "high"}}, headers=headers)
            assert ar.status_code == 200
            if not ar.json()["finished"]:
                cr = client.post("/api/bet/bot/action", json={"match_id": m_id, "payload": {"action": "cashout"}}, headers=headers)
                assert cr.status_code == 200
                assert cr.json()["multiplier"] == 1.35

def test_dice_high_low_odd_even_bot_and_pvp():
    p1 = 900223344
    p2 = 900223355
    admin_credit_user_resource(p1, "pearls", 2000.0, settings.ADMIN_IDS[0])
    admin_credit_user_resource(p2, "pearls", 2000.0, settings.ADMIN_IDS[0])
    h1 = {"x-telegram-id": str(p1), "Authorization": f"dev_user_{p1}"}
    h2 = {"x-telegram-id": str(p2), "Authorization": f"dev_user_{p2}"}

    # Bot Mode: Test h, l, odd, even (1d6)
    for choice in ["h", "high", "l", "low", "o", "odd", "e", "even"]:
        r = client.post(
            "/api/bet/bot/play",
            json={"game_type": "dice", "resource_type": "pearls", "stake": 100, "payload": {"choice": choice}},
            headers=h1
        )
        assert r.status_code == 200
        oc = r.json()["outcome"]
        if oc["choice"] in ("high", "low"):
            assert 1 <= oc["player_roll"] <= 6
            assert 1 <= oc["bot_roll"] <= 6
            if oc["won"]:
                if oc["choice"] == "high":
                    assert oc["player_roll"] > oc["bot_roll"]
                else:
                    assert oc["player_roll"] < oc["bot_roll"]
        else:
            assert 1 <= oc["roll"] <= 6
            expected_parity = "odd" if oc["roll"] % 2 == 1 else "even"
            assert oc["parity"] == expected_parity

    # PvP Mode: Test High, Low, Odd, Even 1d6 resolution
    for pvp_choice in ["high", "low", "odd", "even"]:
        c = client.post(
            "/api/bet/pvp/create",
            json={"game_type": "dice", "resource_type": "pearls", "stake": 100, "choice_payload": {"choice": pvp_choice}},
            headers=h1
        )
        assert c.status_code == 200
        m_id = c.json()["match_id"]
        j = client.post("/api/bet/pvp/join", json={"match_id": m_id}, headers=h2)
        assert j.status_code == 200
        jd = j.json()
        assert jd["finished"] is True
        assert jd["payout"] == 180.0
        res = jd["result"]
        if pvp_choice in ("high", "low"):
            assert 1 <= res["p1_roll"] <= 6
            assert 1 <= res["p2_roll"] <= 6
            assert res["p1_roll"] != res["p2_roll"]
            if pvp_choice == "high":
                assert jd["winner_id"] == (p1 if res["p1_roll"] > res["p2_roll"] else p2)
            else:
                assert jd["winner_id"] == (p1 if res["p1_roll"] < res["p2_roll"] else p2)
        else:
            assert 1 <= res["roll"] <= 6
            expected_winner = p1 if res["parity"] == pvp_choice else p2
            assert jd["winner_id"] == expected_winner

def test_all_10_pvp_games_complete_lifecycle():
    p1 = 900334455
    p2 = 900334466
    admin_credit_user_resource(p1, "pearls", 2000.0, settings.ADMIN_IDS[0])
    admin_credit_user_resource(p2, "pearls", 2000.0, settings.ADMIN_IDS[0])
    admin_credit_user_resource(p1, "tickets", 1000.0, settings.ADMIN_IDS[0])
    admin_credit_user_resource(p2, "tickets", 1000.0, settings.ADMIN_IDS[0])
    h1 = {"x-telegram-id": str(p1), "Authorization": f"dev_user_{p1}"}
    h2 = {"x-telegram-id": str(p2), "Authorization": f"dev_user_{p2}"}

    # All 7 instant PvP games
    instant_configs = [
        ("coinflip", {"choice": "heads"}, {}),
        ("dice", {"choice": "h"}, {}),
        ("mines", {"tile": 3}, {"tile": 12}),
        ("crash", {"target": 1.4}, {"target": 1.8}),
        ("wheel", {}, {}),
        ("hilo", {}, {}),
        ("rps", {"move": "rock"}, {"move": "scissors"}),
    ]
    for g_id, c_payload, j_payload in instant_configs:
        cr = client.post(
            "/api/bet/pvp/create",
            json={"game_type": g_id, "resource_type": "pearls", "stake": 100, "choice_payload": c_payload},
            headers=h1
        )
        assert cr.status_code == 200
        m_id = cr.json()["match_id"]
        jr = client.post("/api/bet/pvp/join", json={"match_id": m_id, "payload": j_payload}, headers=h2)
        assert jr.status_code == 200
        assert jr.json()["finished"] is True

    # 8. Connect 4 live PvP (P1 wins with 4 in a row down column 0)
    c4 = client.post("/api/bet/pvp/create", json={"game_type": "connect4", "resource_type": "tickets", "stake": 50}, headers=h1)
    assert c4.status_code == 200
    c4_id = c4.json()["match_id"]
    client.post("/api/bet/pvp/join", json={"match_id": c4_id}, headers=h2)
    for step in range(3):
        client.post("/api/bet/pvp/action", json={"match_id": c4_id, "payload": {"col": 0}}, headers=h1)
        client.post("/api/bet/pvp/action", json={"match_id": c4_id, "payload": {"col": 1}}, headers=h2)
    win_move = client.post("/api/bet/pvp/action", json={"match_id": c4_id, "payload": {"col": 0}}, headers=h1)
    assert win_move.status_code == 200
    assert win_move.json()["finished"] is True
    assert win_move.json()["winner_id"] == p1
    assert win_move.json()["payout"] == 90.0

    # 9. Ludo live PvP (start, roll, forfeit)
    lu = client.post("/api/bet/pvp/create", json={"game_type": "ludo", "resource_type": "tickets", "stake": 50}, headers=h1)
    lu_id = lu.json()["match_id"]
    client.post("/api/bet/pvp/join", json={"match_id": lu_id}, headers=h2)
    client.post("/api/bet/pvp/action", json={"match_id": lu_id, "payload": {"action": "roll"}}, headers=h1)
    lu_end = client.post("/api/bet/pvp/action", json={"match_id": lu_id, "payload": {"action": "forfeit"}}, headers=h2)
    assert lu_end.status_code == 200
    assert lu_end.json()["finished"] is True
    assert lu_end.json()["winner_id"] == p1

    # 10. 2048 Sprint live PvP (slide & forfeit)
    sp = client.post("/api/bet/pvp/create", json={"game_type": "sprint2048", "resource_type": "pearls", "stake": 100}, headers=h1)
    sp_id = sp.json()["match_id"]
    client.post("/api/bet/pvp/join", json={"match_id": sp_id}, headers=h2)
    mv = client.post("/api/bet/pvp/action", json={"match_id": sp_id, "payload": {"direction": "left"}}, headers=h1)
    assert mv.status_code == 200
    sp_end = client.post("/api/bet/pvp/action", json={"match_id": sp_id, "payload": {"action": "forfeit"}}, headers=h2)
    assert sp_end.status_code == 200
    assert sp_end.json()["winner_id"] == p1

def test_all_bot_betting_commands_dm_and_group():
    import asyncio
    from unittest.mock import patch
    from app.bot import handle_bot_message

    uid = 888444111
    admin_id = settings.ADMIN_IDS[0]
    admin_credit_user_resource(uid, "pearls", 1000.0, admin_id)
    admin_credit_user_resource(uid, "tickets", 500.0, admin_id)

    sent = []
    async def mock_send(chat_id, text, reply_markup=None):
        sent.append({"chat_id": chat_id, "text": text, "kb": reply_markup})
        return True

    async def run_all():
        with patch("app.bot.send_telegram_message", side_effect=mock_send):
            for chat_type, cid in [("private", uid), ("group", -100999888)]:
                for cmd in ["/bal", "/w", "/wallet", "/balance", "/b", "/b dice p 100 h", "/b pvp dice p 100 h", "/dep", "/dep p 500", "/withdraw", "/help", "/start"]:
                    sent.clear()
                    await handle_bot_message({
                        "chat": {"id": cid, "type": chat_type},
                        "from": {"id": uid, "first_name": "Tester", "username": "tester"},
                        "text": cmd
                    })
                    assert len(sent) >= 1, f"Command {cmd} in {chat_type} produced no response!"

            # Admin commands
            for acmd in ["/housestats", f"/credit {uid} pearls 100", "/setwithdraw pause", "/adminhelp"]:
                sent.clear()
                await handle_bot_message({
                    "chat": {"id": admin_id, "type": "private"},
                    "from": {"id": admin_id, "first_name": "Admin"},
                    "text": acmd
                })
                assert len(sent) >= 1, f"Admin command {acmd} produced no response!"

    asyncio.run(run_all())
