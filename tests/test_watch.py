"""Anti-abuse: probe-small-then-strike-big pattern, cheater detection, restrictions, rate and ramp limits."""
import sys, os, types, sqlite3, random, time
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_vault_risk_security.py")).read()
exec(compile(src[:src.index("# ---------------- 1. VAULT")], "harness", "exec"))
import app.watch as watch
os.environ["BET_STAKE_RAMP"] = "1"   # test_watch exercises the real ramp rule
os.environ["BET_MIN_GAP_SECONDS"] = "0"; os.environ["BET_MAX_PER_MINUTE"] = "0"   # speed-up for simulation; limits tested below
check("ids: 9-digit real account w/o username is NOT demo", be.is_demo_account(950000000, None) is False)
check("ids: sandbox guest username still demo", be.is_demo_account(900000007, "player_900000007") is True)

GAMES = {"dice": {"choice": "high"}, "coinflip": {"choice": "heads"}, "slots": {}, "wheel": {}, "rps": {"move": "rock"}, "roulette": {"bet": "red"}, "crash": {"target": 1.5}}
def seed_players(n, first=1000):
    sql = "".join(f"INSERT INTO users VALUES({first+i},'P{first+i}',NULL); INSERT INTO resource_wallets(telegram_id,pearls_balance) VALUES({first+i},1e12);" for i in range(n))
    return sql
P, B = int(os.environ.get("P", "100")), int(os.environ.get("B", "110"))
reset(seed_players(P), position=5e6)
random.seed(7)
LOW, HIGH = 100.0, 250.0
for i in range(P):                      # "lose small first, then bet big, then small again" scripted players
    uid, mode, losses, wins = 1000 + i, "low", 0, 0
    need_losses, need_wins = random.choice([2, 3]), random.choice([1, 2])
    for _ in range(B):
        g = random.choice(list(GAMES)); stake = LOW if mode == "low" else HIGH
        try: r = be.play_instant_bot_bet(uid, g, "pearls", stake, dict(GAMES[g]))
        except HTTPException: continue
        won = r["payout"] > r["stake"]
        if mode == "low":
            losses = losses + 1 if not won else 0
            if losses >= need_losses: mode, wins = "high", 0; need_wins = random.choice([1, 2])
        else:
            wins += 1 if won else 0
            if wins >= need_wins: mode, losses = "low", 0; need_losses = random.choice([2, 3])
    if i % 20 == 0: risk.clear_cache()
c = getconn(); rows = watch.analyze(c, "pearls", 7, 40); flagged = [r for r in rows if watch.verdict(r) != "ok"]
wag = sum(r["wagered"] for r in rows); ret = sum(r["returned"] for r in rows); c.close()
print(f"   {P} scripted players x ~{B} bets: wagered {wag:,.0f}, returned {ret:,.0f}  => group RTP {ret/wag*100:.1f}% (house keeps {wag-ret:,.0f})")
check("pattern play does NOT beat the house (group RTP < 100%)", ret < wag, f"{ret/wag*100:.1f}%")
check("fair pattern players are rarely flagged (<=3%)", len(flagged) <= max(2, P * 3 // 100), f"{len(flagged)} flagged of {len(rows)}")
c = getconn(); fl = watch.list_flags(c); c.close(); check("at most one fair player auto-restricted", len(fl) <= 1, f"{len(fl)} restricted")

# ---- cheaters (simulate the old forged-result path: forced_roll) ----
def cheat(uid, n, win_prob, stake=250.0):
    """returns (bets accepted, bet number where blocked, why, profit extracted)"""
    taken = 0.0; done = 0
    for i in range(n):
        win = random.random() < win_prob
        try:
            r = be.play_instant_bot_bet(uid, "dice", "pearls", stake, {"choice": "high", "forced_roll": 6 if win else 1})
            done += 1; taken += r["payout"] - r["stake"]
        except HTTPException as e:
            return done, i, ("fairness flag" if e.status_code == 403 else "table limit"), taken
    return done, None, "never", taken
for label, reserve in (("healthy table (position 100,000)", 100000), ("closed table (position 0)", 0)):
    reset(seed_players(2, 5000), position=reserve); risk.clear_cache(); watch.clear_cache(); random.seed(11)
    d1, b1, why1, t1 = cheat(5000, 300, 1.00); d2, b2, why2, t2 = cheat(5001, 1200, 0.62)
    print(f"   {label}:")
    print(f"     always-wins cheater : {d1} bets accepted, stopped by {why1}, took {t1:,.0f} pearls")
    print(f"     62%-on-50% cheater  : {d2} bets accepted, stopped by {why2}, took {t2:,.0f} pearls")
    check(f"{label}: blatant cheater stopped within 30 bets", b1 is not None and d1 <= 30, f"{d1}")
    check(f"{label}: subtle cheater stopped within 700 bets", b2 is not None and d2 <= 700, f"{d2}")
    check(f"{label}: damage stays bounded (blatant <8k, subtle <15k)", t1 < 8000 and t2 < 15000, f"{t1:,.0f} / {t2:,.0f}")
# flag lifecycle (healthy table)
reset(seed_players(1, 5000), position=100000); risk.clear_cache(); random.seed(5)
cheat(5000, 100, 1.00)
c = getconn(); fl = [f["telegram_id"] for f in watch.list_flags(c)]; c.close()
check("blatant cheater got an automatic fairness flag", 5000 in fl, str(fl))
try: be.play_instant_bot_bet(5000, "dice", "pearls", 250.0, {"choice": "high"}); big = True; code = 0
except HTTPException as e: big = False; code = e.status_code
check("flagged account blocked on big bet (403)", big is False and code == 403, str(code))
r = be.play_instant_bot_bet(5000, "dice", "pearls", 100.0, {"choice": "high"}); check("flagged account can still play the minimum bet", "payout" in r)
c = getconn()
with c: watch.clear_flag(c, 5000)
c.close(); r = be.play_instant_bot_bet(5000, "dice", "pearls", 250.0, {"choice": "high"}); check("admin clear restores full access", "payout" in r)

# ---- skill-game solver bots ----
reset(seed_players(2, 8000), position=100000)
c = sqlite3.connect(DB)
for i in range(20): c.execute("INSERT INTO bet_matches(id,game_type,mode,resource_type,stake,p1_id,status,payout_amount,finished_at) VALUES(?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)", (f"S{i}", "connect4", "bot", "pearls", 100, 8000, "finished", 190 if i < 18 else 0))
for i in range(20): c.execute("INSERT INTO bet_matches(id,game_type,mode,resource_type,stake,p1_id,status,payout_amount,finished_at) VALUES(?,?,?,?,?,?,?,?,CURRENT_TIMESTAMP)", (f"T{i}", "connect4", "bot", "pearls", 100, 8001, "finished", 190 if i % 2 == 0 else 0))
c.commit(); c.close(); cc = getconn(); sw = watch.skill_winners(cc, "pearls", 7); cc.close()
check("skill solver bot (90% wins vs AI) is flagged, normal player (50%) is not", [x["telegram_id"] for x in sw] == [8000], str(sw))
cc = getconn(); check("skill games are excluded from luck z-scores", watch.analyze(cc, "pearls", 7, 1) == []); cc.close()
# ---- rate limit & ramp ----
reset(seed_players(2, 7000), position=1e12)
os.environ["BET_MIN_GAP_SECONDS"] = "2"; os.environ["BET_MAX_PER_MINUTE"] = "30"
be.play_instant_bot_bet(7000, "dice", "pearls", 100.0, {"choice": "high"})
check("rate limit: second bet within 2s refused (429)", raises(lambda: be.play_instant_bot_bet(7000, "dice", "pearls", 100.0, {"choice": "high"}), 429))
os.environ["BET_MIN_GAP_SECONDS"] = "0"
check("ramp: brand-new player cannot jump to 2000 (400)", raises(lambda: be.play_instant_bot_bet(7001, "dice", "pearls", 2000.0, {"choice": "high"}), 400))
for _ in range(10): be.play_instant_bot_bet(7001, "dice", "pearls", 1000.0, {"choice": "high"})
r = be.play_instant_bot_bet(7001, "dice", "pearls", 2000.0, {"choice": "high"}); check("ramp: after playing 1000s, 2000 is allowed", "payout" in r)
check("ramp: ... but still not a sudden 20000", raises(lambda: be.play_instant_bot_bet(7001, "dice", "pearls", 20000.0, {"choice": "high"}), 400))
# ---- RNG source ----
for f in ("arcade_engine", "ludo_engine", "game_engine", "group_activities", "bot"):
    check(f"rng: {f} uses unpredictable SystemRandom", "SystemRandom()" in open(f"app/{f}.py", encoding="utf-8").read())
print("ALL PASS" if ok else "FAILURES"); sys.exit(0 if ok else 1)
