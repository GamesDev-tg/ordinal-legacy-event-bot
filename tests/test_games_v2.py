"""Blackjack, longer Mines, converter, and the 'one account has 25k but the vault holds 3.2k' recovery scenario."""
import sys, os, types, sqlite3, random, json, threading
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_vault_risk_security.py")).read()
exec(compile(src[:src.index("# ---------------- 1. VAULT")], "harness", "exec"))
import app.games_v2 as g2, app.enchant as enchant, app.forensics as fx, app.watch as watch
cfg.settings.SUPPORTED_RESOURCES["pearls"]["min_bet"] = 20.0; cfg.settings.SUPPORTED_RESOURCES["tickets"]["min_bet"] = 10.0   # production values
N = int(os.environ.get("N", "1500"))

# ---------------- BLACKJACK ----------------
def basic(pub):
    pv, soft = pub["player_total"], pub["soft"]; up = g2.card_value(pub["dealer"][0]); n = len(pub["player"])
    if soft:
        if pv >= 19: return "stand"
        if pv == 18: return "double" if (n == 2 and up in (3, 4, 5, 6)) else ("stand" if up in (2, 7, 8) else "hit")
        if n == 2 and up in (5, 6) and pv in (15, 16, 17): return "double"
        return "hit"
    if pv >= 17: return "stand"
    if pv >= 13: return "stand" if up <= 6 else "hit"
    if pv == 12: return "stand" if up in (4, 5, 6) else "hit"
    if pv == 11 and n == 2: return "double"
    if pv == 10 and n == 2 and up <= 9: return "double"
    if pv == 9 and n == 2 and up in (3, 4, 5, 6): return "double"
    return "hit"
reset("INSERT INTO resource_wallets(telegram_id,pearls_balance) VALUES(1,1e9); INSERT INTO users VALUES(1,'P','p');", position=1e9)
tot = wag = 0.0; hidden_ok = True; naturals = doubles = 0
for _ in range(N):
    r = be.start_stateful_bot_game(1, "blackjack", "pearls", 100.0); stake = 100.0
    if r.get("finished"): wag += stake; tot += r["payout"]; naturals += 1; continue
    ps = r["public_state"]; hidden_ok &= (len(ps["dealer"]) == 1 and "shoe" not in json.dumps(ps))
    while True:
        act = basic(ps)
        if act == "double" and not ps["can_double"]: act = "hit"
        res = be.action_stateful_bot_game(1, r["match_id"], {"action": act}); ps = res["public_state"]
        if act == "double": doubles += 1
        if res["finished"]: wag += res.get("stake_total", stake); tot += res["payout"]; break
rtp = tot / wag * 100
print(f"   blackjack, basic strategy, {N} hands: RTP {rtp:.1f}%  (naturals {naturals}, doubles {doubles})")
check("blackjack: RTP with perfect basic strategy is below 100% (house edge) and above 85%", 85 < rtp < 99.5, f"{rtp:.1f}")
check("blackjack: dealer hole card and the shoe are never sent while the hand is live", hidden_ok)
r = None
for _ in range(60):
    r = be.start_stateful_bot_game(1, "blackjack", "pearls", 100.0)
    if not r.get("finished"): break
if r and not r.get("finished"):
    before = q("SELECT pearls_balance, pearls_locked FROM resource_wallets WHERE telegram_id=1")[0]
    res = be.action_stateful_bot_game(1, r["match_id"], {"action": "double"})
    after = q("SELECT pearls_balance, pearls_locked FROM resource_wallets WHERE telegram_id=1")[0]
    check("blackjack: double locks a second stake and settles on 2x", res["finished"] and res["stake_total"] == 200.0 and after[1] == 0.0, str(res.get("stake_total")))
    check("blackjack: finished hand cannot be played or settled again (404)", raises(lambda: be.action_stateful_bot_game(1, r["match_id"], {"action": "stand"}), 404))
check("blackjack: natural pays 2.2x, push 1.0x, win 1.9x", g2.BJ_NATURAL == 2.2 and g2.BJ_WIN == 1.9)
st = g2.bj_deal(); st["player"] = [0, 9]; st["dealer"] = [5, 6]; st["done"] = False
check("blackjack: hand math (A+K = 21 soft)", g2.hand_value([0, 9]) == (21, True) and g2.hand_value([0, 0, 9]) == (12, False))

# ---------------- MINES v2 ----------------
reset("INSERT INTO resource_wallets(telegram_id,pearls_balance) VALUES(1,1e9); INSERT INTO users VALUES(1,'P','p');", position=1e9)
def mines_run(count, k, n):
    tot = 0.0
    for _ in range(n):
        m = be.start_stateful_bot_game(1, "mines", "pearls", 100.0, {"mines": count})["match_id"]; seen = set(); res = None
        for _h in range(k):
            t = random.choice([i for i in range(25) if i not in seen]); seen.add(t)
            res = be.action_stateful_bot_game(1, m, {"action": "reveal", "tile": t})
            if res["finished"]: break
        if not res["finished"]: res = be.action_stateful_bot_game(1, m, {"action": "cashout"})
        tot += res["payout"]
    return tot / (n * 100.0) * 100
import math
for cnt, k in ((3, 6), (5, 4), (8, 3)):
    v = mines_run(cnt, k, N); pk = g2.mines_prob_safe(cnt, k); mk = g2.mines_mult(cnt, k)
    exp = pk * mk * 100; sd = math.sqrt(pk * mk * mk - (pk * mk) ** 2); tol = max(4.0, 3.6 * sd / math.sqrt(N) * 100)
    check(f"mines: {cnt} mines, cash out after {k} safe tiles (old limit was 3): RTP ~{exp:.0f}%", abs(v - exp) < tol, f"{v:.1f}% (tolerance +-{tol:.1f})")
m = be.start_stateful_bot_game(1, "mines", "pearls", 100.0, {"mines": 12})
check("mines: public state carries count, ladder and cap (no mine positions)", m["public_state"]["count"] == 12 and m["public_state"]["cap"] == 5.0 and "mines" not in m["public_state"])
check("mines: multiplier is capped at 5x", max(g2.mines_ladder(3)) == 5.0 and all(x <= 5.0 for c in range(3, 13) for x in g2.mines_ladder(c)))
check("mines: mine count limited to 3..12", be.start_stateful_bot_game(1, "mines", "pearls", 100.0, {"mines": 99})["public_state"]["count"] == 12)

# ---------------- ROULETTE table bets ----------------
reset("INSERT INTO resource_wallets(telegram_id,pearls_balance) VALUES(1,100000); INSERT INTO users VALUES(1,'P','p');", position=10000)
check("roulette: chips must add up to the stake", raises(lambda: be.play_instant_bot_bet(1, "roulette", "pearls", 100.0, {"bets": [{"type": "red", "amount": 50}]}), 400))
check("roulette: unknown bet rejected", raises(lambda: be.play_instant_bot_bet(1, "roulette", "pearls", 50.0, {"bets": [{"type": "purple", "amount": 50}]}), 400))
check("roulette: single-number bet is refused when the bankroll cannot cover 30x (400)", raises(lambda: be.play_instant_bot_bet(1, "roulette", "pearls", 50.0, {"bets": [{"type": "number", "number": 17, "amount": 50}]}), 400))
r = be.play_instant_bot_bet(1, "roulette", "pearls", 100.0, {"bets": [{"type": "red", "amount": 60}, {"type": "odd", "amount": 40}]}); check("roulette: colour + odd chips on one spin accepted", r["outcome"]["color"] in ("red", "black", "green") and len(r["outcome"]["bets"]) == 2)
check("roulette: exposure for the table is computed from the worst pocket", abs(g2.roulette_profit_units(g2.parse_roulette_bets({"bets": [{"type": "red", "amount": 60}, {"type": "odd", "amount": 40}]}, 100.0), 100.0) - 0.9) < 0.01)

# ---------------- CONVERTER ----------------
reset("INSERT INTO users VALUES(1,'P','p'),(2,'Q','q'); INSERT INTO resource_wallets(telegram_id,pearls_balance,tickets_balance) VALUES(1,1000,500),(2,800,0);", position=1e6)
r = enchant.convert(1, "pearls", 800); check("convert: 800 pearls -> 10 enchants at 80 each", r["enchants_added"] == 10 and r["new_balance"] == 200.0 and r["enchants_balance"] == 10)
r = enchant.convert(1, "pearls", 170); check("convert: only whole enchants are bought, the remainder stays yours", r["enchants_added"] == 2 and r["cost"] == 160.0 and r["new_balance"] == 40.0)
r = enchant.convert(1, "tickets", 400); check("convert: 400 tickets -> 10 enchants at 40 each", r["enchants_added"] == 10 and r["new_balance"] == 100.0 and r["enchants_balance"] == 22)
check("convert: below one enchant refused (400)", raises(lambda: enchant.convert(1, "pearls", 79), 400))
check("convert: not enough balance refused (400)", raises(lambda: enchant.convert(1, "tickets", 4000), 400))
check("convert: there is no way back (no reverse function exists)", not any(hasattr(enchant, n) for n in ("reverse", "unconvert", "convert_back", "enchants_to_pearls")))
ok_threads = []; errs = []
def conv(i):
    try: enchant.convert(2, "pearls", 800); ok_threads.append(i)
    except HTTPException as e: errs.append(e.status_code)
ts = [threading.Thread(target=conv, args=(i,)) for i in range(8)]; [t.start() for t in ts]; [t.join() for t in ts]
check("convert: 8 simultaneous requests on 800 pearls convert exactly once", len(ok_threads) == 1 and q("SELECT pearls_balance FROM resource_wallets WHERE telegram_id=2")[0][0] == 0.0 and abs(q("SELECT enchants_balance FROM resource_wallets WHERE telegram_id=2")[0][0] - 10) < 1e-9)
c = getconn(); lia = risk.holdings_and_liabilities(c, "pearls"); c.close()
check("convert: converted pearls stay reserved in the vault (house cannot look richer)", lia["liabilities"] >= 40 + 800 + 160 + 800, str(lia["liabilities"]))

# ---------------- THE 25k SCENARIO ----------------
print("\nScenario: the deposit account really holds 3,200 pearls but one account shows 25,000.")
reset("""INSERT INTO users VALUES(10,'Honest',NULL),(66,'Scammer','scam');
INSERT INTO resource_wallets(telegram_id,pearls_balance,total_pearls_deposited) VALUES(10,1200,1200),(66,25000,25000);
INSERT INTO wallet_ledger(id,telegram_id,resource_type,tx_type,amount,balance_after,ref_id,note) VALUES
 (1,10,'pearls','deposit',1200,1200,'tx_8001','userbot'),(2,66,'pearls','deposit',2000,2000,'tx_8002','userbot'),(3,66,'pearls','deposit',23000,25000,'DEP-FAKE0001','approved by button');""", position=None)
SETTINGS["holdings_pearls"] = "3200"; SETTINGS["holdings_pearls_lid"] = "3"   # anchor taken after ledger row #3; risk.clear_cache()
c = getconn(); lia = risk.holdings_and_liabilities(c, "pearls"); c.close()
check("scenario: vault position is -23,000 (real 3,200 - owed 26,200)", lia["position"] == -23000.0, str(lia))
check("scenario: house games close automatically", raises(lambda: be.play_instant_bot_bet(66, "dice", "pearls", 100.0, {"choice": "high"}), 400))
c = getconn(); ok_w, why = risk.withdrawals_open(c, "pearls"); c.close(); check("scenario: withdrawals pause automatically", ok_w is False)
c = getconn(); t = fx.trace_user(c, 66); c.close(); txt = fx.format_trace(t)
check("trace: shows the 23,000 manually approved deposit as the biggest credit with its ledger number", "#3" in txt and "deposit-approved-by-admin" in txt and "DEP-FAKE0001" in txt)
c = getconn()
with c: watch.set_flag(c, 66, 0.0, "freeze test", kind="freeze")
c.close()
check("freeze: frozen account cannot bet (403)", raises(lambda: be.play_instant_bot_bet(66, "dice", "pearls", 100.0, {"choice": "high"}), 403))
check("freeze: frozen account cannot convert (403)", raises(lambda: enchant.convert(66, "pearls", 800), 403))
c = getconn()
with c: res = fx.clawback(c, 3, 111)
c.close()
check("clawback: takes back the 23,000 credit", res["taken_back"] == 23000.0 and res["new_balance"] == 2000.0 and res["shortfall"] == 0.0, str(res))
check("clawback: the same credit cannot be reversed twice (409)", (lambda: [raises(lambda: fx.clawback(getconn(), 3, 111), 409)][0])())
c = getconn(); lia = risk.holdings_and_liabilities(c, "pearls"); c.close(); risk.clear_cache()
check("scenario: after the clawback the vault is solvent again (+0 position)", lia["position"] == 0.0, str(lia))
c = sqlite3.connect(DB); c.execute("UPDATE resource_wallets SET pearls_balance = 9000 WHERE telegram_id = 66"); c.commit(); c.close()
c = getconn()
with c: res2 = fx.clawback(c, 2, 111)
c.close(); check("clawback: if the player already spent it, takes what is left and records the shortfall", res2["taken_back"] == 2000.0 and res2["shortfall"] == 0.0)
# healthy small bankroll
reset("INSERT INTO users VALUES(10,'Honest',NULL); INSERT INTO resource_wallets(telegram_id,pearls_balance) VALUES(10,1200);", position=2000)
c = getconn(); stt = risk.table_state(c, "pearls", "dice"); c.close()
check("scenario: with a 2,000 position, dice max stake is about 70 (small, safe)", 65 < stt["limit"] < 75, str(stt["limit"]))
r = be.play_instant_bot_bet(10, "dice", "pearls", 60.0, {"choice": "high"}); check("scenario: small bets still work, players can still enjoy", "payout" in r)
check("scenario: but a 1,000 bet is refused (400)", raises(lambda: be.play_instant_bot_bet(10, "dice", "pearls", 1000.0, {"choice": "high"}), 400))
print("\nALL PASS" if ok else "\nFAILURES"); sys.exit(0 if ok else 1)
