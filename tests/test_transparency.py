import sys, types, sqlite3, threading, os, importlib
class HTTPException(Exception):
    def __init__(s,status_code,detail): s.status_code=status_code; s.detail=detail
fa=types.ModuleType("fastapi"); fa.HTTPException=HTTPException; sys.modules["fastapi"]=fa
app=types.ModuleType("app"); app.__path__=[os.path.abspath("app")]; sys.modules["app"]=app
cfg=types.ModuleType("app.config")
cfg.settings=types.SimpleNamespace(PVP_WIN_MULTIPLIER=1.8,DEPOSIT_ACCOUNT_USERNAME="@x",DEPOSIT_ACCOUNT_ID=1,
  SUPPORTED_RESOURCES={"pearls":{"icon":"P","name":"Pearls","min_bet":1,"max_bot_bet":5000}})
sys.modules["app.config"]=cfg
DB="/tmp/it.db"
def getconn():
    c=sqlite3.connect(DB,timeout=30); c.row_factory=sqlite3.Row; return c
db=types.ModuleType("app.database"); db.get_db_connection=getconn; db.is_postgres=lambda:False
db.is_withdrawals_paused=lambda:False; db.get_system_setting=lambda k,d=None:d; sys.modules["app.database"]=db
sys.path.insert(0,"."); import app.betting_engine as be

def reset():
    if os.path.exists(DB): os.remove(DB)
    c=sqlite3.connect(DB); c.executescript("""
    CREATE TABLE users(telegram_id INTEGER, first_name TEXT);
    CREATE TABLE resource_wallets(telegram_id INTEGER PRIMARY KEY,pearls_balance REAL DEFAULT 0,pearls_locked REAL DEFAULT 0,
      total_pearls_wagered REAL DEFAULT 0,total_pearls_won REAL DEFAULT 0,total_pearls_deposited REAL DEFAULT 0,updated_at TEXT);
    CREATE TABLE wallet_ledger(id INTEGER PRIMARY KEY,telegram_id,resource_type,tx_type,amount,balance_after,ref_id,note,created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE bet_matches(id TEXT PRIMARY KEY,game_type,mode,resource_type,stake REAL,p1_id,p1_name,p2_id,p2_name,status,winner_id,payout_amount,house_fee,state_json,finished_at);
    CREATE TABLE house_treasury(id INTEGER PRIMARY KEY,pearls_reserve REAL DEFAULT 0,pearls_rake_earned REAL DEFAULT 0,pearls_bot_net REAL DEFAULT 0,updated_at TEXT);
    INSERT INTO house_treasury(id) VALUES(1);
    INSERT INTO users VALUES(1,'A'),(2,'B');
    INSERT INTO resource_wallets(telegram_id,pearls_balance,pearls_locked) VALUES(1,0,100),(2,500,0);
    INSERT INTO bet_matches(id,game_type,mode,resource_type,stake,p1_id,p1_name,p2_id,p2_name,status) VALUES('M1','mines','bot','pearls',100,1,'A',-99,'bot','active');
    """); c.commit(); c.close()
def run(n,fn):
    res=[];errs=[]
    def w(i):
        try: res.append(fn(i))
        except HTTPException as e: errs.append(e.status_code)
        except Exception as e: errs.append(repr(e)[:60])
    ts=[threading.Thread(target=w,args=(i,)) for i in range(n)]
    [t.start() for t in ts]; [t.join() for t in ts]; return res,errs
def q(sql):
    c=sqlite3.connect(DB); r=c.execute(sql).fetchall(); c.close(); return r


import app.transparency as tr, time, sqlite3
def seed():
    reset()
    c=sqlite3.connect(DB); c.execute("UPDATE resource_wallets SET pearls_balance=1000,pearls_locked=0 WHERE telegram_id=1"); c.commit(); c.close()
def lose(stake, mid):
    c=getconn()
    try:
        with c:
            c.execute("INSERT INTO bet_matches(id,game_type,mode,resource_type,stake,p1_id,p1_name,p2_id,p2_name,status) VALUES(?,?,?,?,?,?,?,?,?,?)",(mid,"coinflip","bot","pearls",stake,1,"A",-99,"bot","active"))
            be._lock_user_stake(c,1,"pearls",stake,mid,"t"); be._settle_bot_match(c,mid,1,"pearls",stake,0.0,"coinflip")
    finally: c.close()
def expect_block(fn):
    try: fn(); return "NOT BLOCKED"
    except HTTPException as e: return f"blocked {e.status_code}"
ok=True
# A) daily loss limit
seed(); tr.set_player_limits(1,"pearls",daily_loss=300)
lose(100,"L1"); lose(100,"L2"); lose(100,"L3")
r=expect_block(lambda: lose(100,"L4")); print("A limit 300 after losing 300 ->",r); ok&=r.startswith("blocked")
# B) raising limit is delayed 24h, lowering is instant
print("B raise:",tr.set_player_limits(1,"pearls",daily_loss=5000)["message"]); print("  effective limit still:",tr.get_player_limits(1)["daily_loss_pearls"]); ok&=tr.get_player_limits(1)["daily_loss_pearls"]==300
print("  lower:",tr.set_player_limits(1,"pearls",daily_loss=100)["message"]); ok&=tr.get_player_limits(1)["daily_loss_pearls"]==100
# C) self-exclusion
seed(); tr.set_player_limits(1,"pearls",exclude_days=1)
r=expect_block(lambda: lose(10,"X1")); print("C self-exclusion ->",r); ok&=r.startswith("blocked")
# D) no limits set: bets work; history lists them
seed(); lose(50,"H1"); h=tr.get_bet_history(1); print("D history rows:",len(h["history"]),"first:",h["history"][0]["type"]); ok&=len(h["history"])>=2
# E) odds table matches exact math
import secrets
def rtp_slots():
    t=0
    for v in range(1,65):
        v0=v-1; r=[v0&3,(v0>>2)&3,(v0>>4)&3]
        t+=4.0 if v==64 else 2.5 if v in (1,22,43) else 1.1 if len(set(r))<3 else 0
    return t/64*100
checks={"coinflip":.475*1.85*100,"dice":.5*1.85*100,"dart":(1/6*2.5+2/6*1.2)*100,"slots":rtp_slots(),"wheel":sum([0,0,0.3,1.1,1.1,1.3,1.5,1.9])/8*100,"rps":(1.7+1)/3*100,"roulette":18/37*1.9*100,"crash":90.0}
tbl={g["id"]:g["rtp"] for g in tr.get_odds_table()["games"]}
for k,v in checks.items():
    good=abs(tbl[k]-v)<0.06; ok&=good; print("E odds",k,tbl[k],round(v,2),"OK" if good else "MISMATCH")
print("ALL PASS" if ok else "FAILURES")
