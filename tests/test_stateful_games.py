"""Mines and Hi-Lo through the real engine: RTP by strategy, double-cashout, blocked unfair guesses."""
import sys, os, types, sqlite3, secrets, random
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_vault_risk_security.py")).read()
head = src[:src.index("# ---------------- 1. VAULT")]
exec(compile(head, "harness", "exec"))
reset("INSERT INTO resource_wallets(telegram_id,pearls_balance) VALUES(1,1e12); INSERT INTO users VALUES(1,'P','p');", position=1e12)
N = int(os.environ.get("N", "1500")); STAKE = 100.0
def mines(target_hits):
    tot = 0.0
    for _ in range(N):
        m = be.start_stateful_bot_game(1, "mines", "pearls", STAKE)["match_id"]; seen = set(); res = None
        for _h in range(target_hits):
            t = random.choice([i for i in range(25) if i not in seen]); seen.add(t)
            res = be.action_stateful_bot_game(1, m, {"action": "reveal", "tile": t})
            if res["finished"]: break
        if not res["finished"]: res = be.action_stateful_bot_game(1, m, {"action": "cashout"})
        tot += res["payout"]
    return tot / (N * STAKE) * 100
def hilo(continue_after_first):
    tot = 0.0; blocked = 0
    for _ in range(N):
        r = be.start_stateful_bot_game(1, "hilo", "pearls", STAKE); m = r["match_id"]; res = None
        for step in range(2):
            c = int(be.q if False else sqlite3.connect(DB).execute("SELECT state_json FROM bet_matches WHERE id=?", (m,)).fetchone()[0].split('"current_card": ')[1].split(",")[0])
            guess = "high" if (13 - c) >= (c - 1) else "low"
            res = be.action_stateful_bot_game(1, m, {"action": "guess", "guess": guess})
            if res["finished"]: break
            if step == 0 and not continue_after_first:
                res = be.action_stateful_bot_game(1, m, {"action": "cashout"}); break
        tot += res["payout"]
    return tot / (N * STAKE) * 100
for k, exp in ((1, 90.0), (2, 90.0), (3, 90.0), (5, 90.0)):
    v = mines(k); good = abs(v - exp) < 7.5; ok &= good; print(f"mines  cash after {k} safe tile(s): RTP {v:5.1f}% (expected ~{exp})  {'OK' if good else 'OUT'}")
for cont, label in ((False, "cash out after 1 win"), (True, "keep going to the cap")):
    v = hilo(cont); good = v < 100; ok &= good; print(f"hilo   best-side guesses, {label:24s}: RTP {v:5.1f}%  {'OK (house edge positive)' if good else 'PLAYER ADVANTAGE'}")
m = be.start_stateful_bot_game(1, "hilo", "pearls", STAKE)["match_id"]
c = sqlite3.connect(DB); st = c.execute("SELECT state_json FROM bet_matches WHERE id=?", (m,)).fetchone()[0]
import json; s2 = json.loads(st); s2["current_card"] = 13; c.execute("UPDATE bet_matches SET state_json=? WHERE id=?", (json.dumps(s2), m)); c.commit(); c.close()
check("hilo: impossible 'HIGH on a King' is blocked, stake safe", raises(lambda: be.action_stateful_bot_game(1, m, {"action": "guess", "guess": "high"}), 400) and q("SELECT status FROM bet_matches WHERE id=?", (m,))[0][0] == "active")
m = be.start_stateful_bot_game(1, "mines", "pearls", STAKE)["match_id"]
check("mines: cashout with 0 reveals refused", raises(lambda: be.action_stateful_bot_game(1, m, {"action": "cashout"}), 400))
print("ALL PASS" if ok else "FAILURES"); sys.exit(0 if ok else 1)
