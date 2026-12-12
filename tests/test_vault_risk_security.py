"""Vault report, risk limits, ad budget/tickets, admin/webhook security, and a house-safety simulation.
Run from project/:  python ../tests/test_vault_risk_security.py   (stub DB, no internet)."""
import sys, types, sqlite3, os, time, json, hmac, hashlib, random, urllib.parse
class HTTPException(Exception):
    def __init__(s, status_code, detail): s.status_code = status_code; s.detail = detail
fa = types.ModuleType("fastapi"); fa.HTTPException = HTTPException
class Request:  # minimal stand-in
    def __init__(s, headers=None, query=None): s.headers = {k.lower(): v for k, v in (headers or {}).items()}; s.query_params = query or {}
fa.Request = Request; sys.modules["fastapi"] = fa
app = types.ModuleType("app"); app.__path__ = [os.path.abspath("app")]; sys.modules["app"] = app
BOT = "123456:TESTTOKEN"
cfg = types.ModuleType("app.config")
cfg.settings = types.SimpleNamespace(BOT_TOKEN=BOT, PVP_WIN_MULTIPLIER=1.8, DEPOSIT_ACCOUNT_USERNAME="@x", DEPOSIT_ACCOUNT_ID=1,
    AD_MIN_STEP_SECONDS=25, AD_COOLDOWN_SECONDS=3600, AD_DAILY_LIMIT=10, ADMIN_IDS=[111],
    SUPPORTED_RESOURCES={"pearls": {"icon": "P", "name": "Pearls", "min_bet": 100.0, "max_bot_bet": 5000.0, "min_deposit": 500},
                         "tickets": {"icon": "T", "name": "Tickets", "min_bet": 50.0, "max_bot_bet": 2500.0, "min_deposit": 250}})
sys.modules["app.config"] = cfg
os.environ.setdefault("BET_MIN_GAP_SECONDS", "0"); os.environ.setdefault("BET_MAX_PER_MINUTE", "0"); os.environ.setdefault("BET_STAKE_RAMP", "0")  # simulations: worst-case unthrottled players
DB = "/tmp/vrs.db"
def getconn():
    c = sqlite3.connect(DB, timeout=30); c.row_factory = sqlite3.Row; c.execute("PRAGMA synchronous=OFF"); return c
db = types.ModuleType("app.database"); db.get_db_connection = getconn; db.is_postgres = lambda: False
db.is_withdrawals_paused = lambda: False
SETTINGS = {}
db.get_system_setting = lambda k, d=None: SETTINGS.get(k, d); db.set_system_setting = lambda k, v: SETTINGS.__setitem__(k, v)
db.get_all_admin_ids = lambda: [111]; sys.modules["app.database"] = db
sys.path.insert(0, "."); import app.betting_engine as be, app.vault as vault, app.risk as risk, app.ad_rewards as ads
import app.security as sec, app.auth as auth

SCHEMA = """
CREATE TABLE users(telegram_id INTEGER, first_name TEXT, username TEXT);
CREATE TABLE resource_wallets(telegram_id INTEGER PRIMARY KEY, pearls_balance REAL DEFAULT 0, tickets_balance REAL DEFAULT 0,
  pearls_locked REAL DEFAULT 0, tickets_locked REAL DEFAULT 0, total_pearls_wagered REAL DEFAULT 0, total_tickets_wagered REAL DEFAULT 0,
  total_pearls_won REAL DEFAULT 0, total_tickets_won REAL DEFAULT 0, total_pearls_deposited REAL DEFAULT 0, total_tickets_deposited REAL DEFAULT 0, updated_at TEXT);
CREATE TABLE wallet_ledger(id INTEGER PRIMARY KEY, telegram_id, resource_type TEXT CHECK (resource_type IN ('pearls','tickets')), tx_type, amount, balance_after, ref_id, note, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE bet_matches(id TEXT PRIMARY KEY, game_type, mode, resource_type, stake REAL, p1_id, p1_name, p2_id, p2_name, status, winner_id, payout_amount, house_fee, state_json, finished_at TIMESTAMP);
CREATE TABLE house_treasury(id INTEGER PRIMARY KEY, pearls_reserve REAL DEFAULT 0, tickets_reserve REAL DEFAULT 0, pearls_rake_earned REAL DEFAULT 0, tickets_rake_earned REAL DEFAULT 0, pearls_bot_net REAL DEFAULT 0, tickets_bot_net REAL DEFAULT 0, updated_at TEXT);
CREATE TABLE deposit_requests(id TEXT PRIMARY KEY, telegram_id, resource_type, amount REAL, status TEXT, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
INSERT INTO house_treasury(id) VALUES(1);
"""
def set_position(pos, res="pearls"):
    """Anchor the vault so that (real holdings - owed) == pos right now. Later wins/losses move it."""
    c = sqlite3.connect(DB)
    l = c.execute(f"SELECT COALESCE(SUM({res}_balance + {res}_locked),0) FROM resource_wallets").fetchone()[0]
    lid = c.execute("SELECT COALESCE(MAX(id),0) FROM wallet_ledger").fetchone()[0]; c.close()
    SETTINGS[f"holdings_{res}"] = repr(float(l) + float(pos)); SETTINGS[f"holdings_{res}_lid"] = str(lid); risk.clear_cache()
def reset(sql_extra="", position=1e9):
    if os.path.exists(DB): os.remove(DB)
    c = sqlite3.connect(DB); c.executescript(SCHEMA + sql_extra); c.commit(); c.close(); risk.clear_cache()
    if position is not None: set_position(position, "pearls"); set_position(position, "tickets")
def q(sql, a=()):
    c = sqlite3.connect(DB); r = c.execute(sql, a).fetchall(); c.close(); return r
ok = True
def check(name, cond, extra=""):
    global ok; ok &= bool(cond); print(("PASS " if cond else "FAIL ") + name + (f"  {extra}" if extra else ""))
def raises(fn, code):
    try: fn(); return False
    except HTTPException as e: return e.status_code == code

# ---------------- 1. VAULT ----------------
reset("""INSERT INTO users VALUES(1,'Asha','asha'),(2,'Ravi',NULL);
INSERT INTO resource_wallets(telegram_id,pearls_balance,tickets_balance,total_pearls_deposited,total_tickets_deposited) VALUES(1,700,0,1300,0),(2,500,250,500,250);
INSERT INTO wallet_ledger(telegram_id,resource_type,tx_type,amount,ref_id) VALUES
 (1,'pearls','deposit',1000,'tx_9001'),(2,'pearls','deposit',500,'DEP-AAAA1111'),(1,'pearls','admin_credit',300,'ADM-111'),
 (1,'pearls','withdraw',-200,'wd_1_1'),(2,'tickets','deposit',250,'tx_9002');
INSERT INTO deposit_requests(id,telegram_id,resource_type,amount,status) VALUES('DEP-PEND0001',2,'pearls',700,'pending');""")
rep = vault.get_vault_report(); p = rep["resources"]["pearls"]
check("vault: real deposits exclude admin credits", p["deposited_total"] == 1500 and p["admin_credits"] == 300, f"dep={p['deposited_total']} adm={p['admin_credits']}")
check("vault: sources split auto/approved", p["by_source"]["auto"]["amount"] == 1000 and p["by_source"]["manual"]["amount"] == 500)
check("vault: withdrawn & pending", p["withdrawn"] == 200 and p["pending_count"] == 1 and p["pending_amount"] == 700)
check("vault: solvency math", p["liabilities"] == 1200 and p["expected_holdings"] == 1300 and p["house_position"] == 100 and p["coverage_pct"] == 108.3, str(p["coverage_pct"]))
check("vault: reconciles cleanly", p["reconcile_gap"] == 0)
check("vault: tickets tracked separately", rep["resources"]["tickets"]["deposited_total"] == 250)
check("vault: today window counts", p["windows"]["today"]["amount"] == 1500)
txt = vault.format_vault_text(rep); check("vault: text renders", "VAULT" in txt and "Expected in vault" in txt and "coverage" in txt)
check("vault: recent/top/user", len(vault.get_recent_deposits(10)) == 3 and vault.get_top_depositors(5)[0]["telegram_id"] == 1 and len(vault.get_recent_deposits(10, 2)) == 2)
csv_text = vault.deposits_csv().decode(); check("vault: csv has all 5 rows", csv_text.count("\n") == 6 and "admin_credit" in csv_text)
c = sqlite3.connect(DB); c.execute("UPDATE resource_wallets SET total_pearls_deposited = 1800 WHERE telegram_id = 1"); c.commit(); c.close()
check("vault: flags a counter mismatch", abs(vault.get_vault_report()["resources"]["pearls"]["reconcile_gap"]) == 500)

# ---------------- 2. RISK (limits follow the REAL vault position) ----------------
reset("INSERT INTO resource_wallets(telegram_id,pearls_balance) VALUES(1,1000);", position=10000)
c = getconn(); st = risk.table_state(c, "pearls", "dice"); c.close()
check("risk: position 10,000 -> per-bet exposure 3% -> dice max stake 353 (profit 0.85x)", abs(st["limit"] - 352.94) < 0.5 and st["level"] == "normal", str(st))
c = getconn(); st7 = risk.table_state(c, "pearls", "7up"); stm = risk.table_state(c, "pearls", "mines"); c.close()
check("risk: riskier payouts get smaller max stakes (7up < dice, mines < 7up)", stm["limit"] < st7["limit"] < st["limit"], f"{stm['limit']} < {st7['limit']} < {st['limit']}")
reset("INSERT INTO resource_wallets(telegram_id,pearls_balance) VALUES(1,30000);", position=-5000)
c = getconn(); stc = risk.table_state(c, "pearls", "dice"); c.close()
check("risk: INSOLVENT vault (position < 0) closes house tables", stc["level"] == "closed" and stc["limit"] == 0)
check("risk: engine refuses house bets while closed (400)", raises(lambda: be.play_instant_bot_bet(1, "dice", "pearls", 100.0, {"choice": "high"}), 400))
c = getconn(); ok_w, why = risk.withdrawals_open(c, "pearls"); c.close()
check("risk: withdrawals auto-paused while insolvent", ok_w is False and "rebalancing" in why, why[:60])
reset("INSERT INTO resource_wallets(telegram_id,pearls_balance) VALUES(1,1000);", position=10000)
c = sqlite3.connect(DB); c.execute("INSERT INTO bet_matches(id,game_type,mode,resource_type,stake,p1_id,status,payout_amount,finished_at) VALUES('X1','dice','bot','pearls',100,5,'finished',1000,CURRENT_TIMESTAMP)"); c.commit(); c.close(); risk.clear_cache()
c = getconn(); lvl = risk.risk_level(c, "pearls"); c.close()
check("risk: house down 900 (9% of position) -> caution", lvl[0] == "caution" and lvl[1] == 0.5, str(lvl))
reset("INSERT INTO resource_wallets(telegram_id,pearls_balance) VALUES(1,1000); INSERT INTO users VALUES(1,'A','a');", position=10000)
c = sqlite3.connect(DB)
for i in range(12): c.execute("INSERT INTO bet_matches(id,game_type,mode,resource_type,stake,p1_id,status,payout_amount,finished_at) VALUES(?,'dice','bot','pearls',100,1,'finished',190,CURRENT_TIMESTAMP)", (f"W{i}",))
c.commit(); c.close(); risk.clear_cache()
check("risk: one player already won 1,080 today (>= 10% of position) -> blocked (400)", raises(lambda: be.play_instant_bot_bet(1, "dice", "pearls", 100.0, {"choice": "high"}), 400))
reset("INSERT INTO resource_wallets(telegram_id,pearls_balance) VALUES(1,1000); INSERT INTO users VALUES(1,'A','a');", position=10000)
check("risk: engine refuses a bet above the table limit (400)", raises(lambda: be.play_instant_bot_bet(1, "dice", "pearls", 400.0, {"choice": "high"}), 400))
r = be.play_instant_bot_bet(1, "dice", "pearls", 300.0, {"choice": "high"}); check("risk: engine accepts a bet inside the limit", "payout" in r)

# ---------------- 3. AD BUDGET + TICKETS ----------------
reset("INSERT INTO resource_wallets(telegram_id) VALUES(1); INSERT INTO wallet_ledger(telegram_id,resource_type,tx_type,amount) VALUES(7,'pearls','ad_reward',4950);")
c = getconn(); check("ads: global budget blocks over-spend", raises(lambda: risk.check_ad_budget(c, "pearls", 100.0), 429)); risk.check_ad_budget(c, "pearls", 40.0); c.close()
check("ads: budget passes under the cap", True)
t = ads.start_ad(1)["ticket"]
check("ads: ticket cannot be used instantly", raises(lambda: ads.consume_ticket(1, t), 429))
check("ads: ticket belongs to its player", raises(lambda: ads.consume_ticket(2, t), 400))
cfg.settings.AD_MIN_STEP_SECONDS = 0
ads.consume_ticket(1, t); check("ads: ticket works once after the wait", True)
check("ads: ticket cannot be replayed", raises(lambda: ads.consume_ticket(1, t), 400))
cfg.settings.AD_MIN_STEP_SECONDS = 25
for _ in range(3): ads.start_ad(1)
check("ads: at most 3 open tickets", raises(lambda: ads.start_ad(1), 429))

# ---------------- 4. SECURITY ----------------
def signed(uid, age=0):
    user = json.dumps({"id": uid, "first_name": "T"}, separators=(",", ":"))
    d = {"auth_date": str(int(time.time()) - age), "user": user}
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
    sk = hmac.new(b"WebAppData", BOT.encode(), hashlib.sha256).digest()
    d["hash"] = hmac.new(sk, dcs.encode(), hashlib.sha256).hexdigest()
    return urllib.parse.urlencode(d)
check("admin: forged admin_id with no login -> 401", raises(lambda: auth.require_admin_caller(111, None, None), 401))
check("admin: bare X-Telegram-Id header is NOT proof (production)", raises(lambda: auth.require_admin_caller(111, None, "111"), 401))
check("admin: bare number login rejected", raises(lambda: auth.require_admin_caller(111, "111", None), 401))
check("admin: signed login of a NON-admin -> 403", raises(lambda: auth.require_admin_caller(222, signed(222), None), 403))
check("admin: signed non-admin claiming admin id -> 403", raises(lambda: auth.require_admin_caller(111, signed(222), None), 403))
check("admin: real signed admin accepted", auth.require_admin_caller(111, signed(111), None) == 111)
check("admin: stale (2 days old) login rejected", raises(lambda: auth.require_admin_caller(111, signed(111, age=172800), None), 401))
bad = signed(111).replace("hash=", "hash=00")
check("admin: tampered signature rejected", raises(lambda: auth.require_admin_caller(111, bad, None), 403))
check("webhook: forged update (no secret) rejected", raises(lambda: sec.verify_webhook(Request()), 403))
check("webhook: wrong secret rejected", raises(lambda: sec.verify_webhook(Request({"X-Telegram-Bot-Api-Secret-Token": "nope"})), 403))
sec.verify_webhook(Request({"X-Telegram-Bot-Api-Secret-Token": sec.webhook_secret()})); check("webhook: correct secret accepted", True)
check("ops: anonymous caller rejected", raises(lambda: sec.guard_ops(Request()), 403))
check("ops: wrong key rejected", raises(lambda: sec.guard_ops(Request(query={"key": "x"})), 403))
sec.guard_ops(Request(query={"key": sec.ops_secret()})); check("ops: correct key accepted", True)
os.environ["CRON_SECRET"] = "cronsecret123"; sec.guard_ops(Request({"Authorization": "Bearer cronsecret123"})); check("ops: Vercel cron bearer accepted", True)
check("ops: signed admin accepted", (sec.guard_ops(Request({"Authorization": signed(111)})) is None))
check("ops: signed non-admin rejected", raises(lambda: sec.guard_ops(Request({"Authorization": signed(222)})), 403))

# ---------------- 5. HOUSE-SAFETY SIMULATION (limits follow the vault position) ----------------
GAMES = {"coinflip": {"choice": "heads"}, "dice": {"choice": "high"}, "7up": {"choice": "up"}, "dart": {}, "slots": {}, "wheel": {},
         "crash": {"target": 1.5}, "rps": {"move": "rock"}, "roulette": {"bet": "red"}, "towers": {"floors": 1}}
POS0 = 20000.0
def current_position():
    risk.clear_cache(); c = getconn()
    try: return risk.house_position(c, "pearls")["position"]
    finally: c.close()
def sim(name, picker, n, seed):
    random.seed(seed)
    reset("INSERT INTO resource_wallets(telegram_id,pearls_balance) VALUES(1,500000); INSERT INTO users VALUES(1,'W','w');", position=POS0)
    low, wagered, closed = POS0, 0.0, 0
    for i in range(n):
        g = picker(i); c = getconn(); lim = risk.table_state(c, "pearls", g)["limit"]; c.close()
        stake = float(int(min(lim, 5000)))
        if stake < 100: closed += 1; continue
        try: be.play_instant_bot_bet(1, g, "pearls", stake, dict(GAMES[g])); wagered += stake
        except HTTPException: closed += 1
        if i % 25 == 0: low = min(low, current_position())
    final = current_position(); low = min(low, final)
    print(f"   {name:36s} wagered {wagered:>11,.0f}  vault position {POS0:,.0f} -> {final:>9,.0f}  lowest {low:>9,.0f}  (refused/closed {closed})")
    return final, low
N = int(os.environ.get("N", "3000")); print(f"\nHouse-safety simulation ({N} max-stake bets per profile, real engine, vault position starts at {POS0:,.0f}):")
res = [sim("whale: always dice (best odds)", lambda i: "dice", N, 1), sim("whale: random mix of all games", lambda i: random.choice(list(GAMES)), N, 2),
       sim("grinder: towers 1 floor", lambda i: "towers", N, 3), sim("risk-lover: 7up", lambda i: "7up", N, 4)]
check("sim: the house position never goes negative for any profile", all(l > 0 for _, l in res), str([round(l) for _, l in res]))
check("sim: across all profiles the house ends well ahead of where it started", sum(f for f, _ in res) > POS0 * len(res) * 1.1, str([round(f) for f, _ in res]))
check("sim: worst dip never exceeds 25% of the starting position", all(l > POS0 * 0.75 for _, l in res), str([round(l) for _, l in res]))
print("\nALL PASS" if ok else "\nFAILURES"); sys.exit(0 if ok else 1)
