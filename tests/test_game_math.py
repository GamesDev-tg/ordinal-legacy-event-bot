import sys, types, sqlite3, threading, os, importlib
class HTTPException(Exception):
    def __init__(s,status_code,detail): s.status_code=status_code; s.detail=detail
fa=types.ModuleType("fastapi"); fa.HTTPException=HTTPException; sys.modules["fastapi"]=fa
app=types.ModuleType("app"); app.__path__=[os.path.abspath("app")]; sys.modules["app"]=app
cfg=types.ModuleType("app.config")
cfg.settings=types.SimpleNamespace(PVP_WIN_MULTIPLIER=1.8,DEPOSIT_ACCOUNT_USERNAME="@x",DEPOSIT_ACCOUNT_ID=1,
  SUPPORTED_RESOURCES={"pearls":{"icon":"P","name":"Pearls","min_bet":1,"max_bot_bet":5000}})
sys.modules["app.config"]=cfg
os.environ.setdefault("BET_MIN_GAP_SECONDS","0"); os.environ.setdefault("BET_MAX_PER_MINUTE","0"); os.environ.setdefault("BET_STAKE_RAMP","0")
DB="/tmp/it.db"
def getconn():
    c=sqlite3.connect(DB,timeout=30); c.row_factory=sqlite3.Row; c.execute('PRAGMA synchronous=OFF'); return c
db=types.ModuleType("app.database"); db.get_db_connection=getconn; db.is_postgres=lambda:False
SETTINGS={"holdings_pearls":"1e18","holdings_tickets":"1e18"}
db.is_withdrawals_paused=lambda:False; db.get_system_setting=lambda k,d=None:SETTINGS.get(k,d); db.set_system_setting=lambda k,v:SETTINGS.__setitem__(k,v); db.get_all_admin_ids=lambda:[111]; sys.modules["app.database"]=db
sys.path.insert(0,"."); import app.betting_engine as be


import sqlite3, time
def reset():
    if os.path.exists(DB): os.remove(DB)
    c=sqlite3.connect(DB); c.executescript("""
    CREATE TABLE users(telegram_id INTEGER, first_name TEXT);
    CREATE TABLE resource_wallets(telegram_id INTEGER PRIMARY KEY,pearls_balance REAL DEFAULT 0,pearls_locked REAL DEFAULT 0,
      total_pearls_wagered REAL DEFAULT 0,total_pearls_won REAL DEFAULT 0,total_pearls_deposited REAL DEFAULT 0,updated_at TEXT);
    CREATE TABLE wallet_ledger(id INTEGER PRIMARY KEY,telegram_id,resource_type,tx_type,amount,balance_after,ref_id,note,created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE bet_matches(id TEXT PRIMARY KEY,game_type,mode,resource_type,stake REAL,p1_id,p1_name,p2_id,p2_name,status,winner_id,payout_amount,house_fee,state_json,finished_at);
    CREATE TABLE house_treasury(id INTEGER PRIMARY KEY,pearls_reserve REAL DEFAULT 0,pearls_rake_earned REAL DEFAULT 0,pearls_bot_net REAL DEFAULT 0,updated_at TEXT);
    INSERT INTO house_treasury(id,pearls_reserve) VALUES(1,1e9);
    INSERT INTO users VALUES(1,'A');
    INSERT INTO resource_wallets(telegram_id,pearls_balance) VALUES(1,1e12);""")
    c.commit(); c.close()
reset()
N=int(os.environ.get("N","8000")); STAKE=10.0
cases=[("coinflip",{"choice":"heads"},87.88),("crash",{"target":1.10},90.0),("crash",{"target":1.5},90.0),("crash",{"target":1.9},90.0),
 ("wheel",{},90.0),("rps",{"move":"rock"},90.0),("rps",{"move":"paper"},90.0),("roulette",{"bet":"red"},92.43),("roulette",{"bet":"even"},92.43),
 ("towers",{"floors":1},90.0),("towers",{"floors":3},89.9),("towers",{"floors":6},89.0),("roulette",{"bets":[{"type":"dozen2","amount":10}]},87.57),("roulette",{"bets":[{"type":"number","number":17,"amount":10}]},81.08),("roulette",{"bets":[{"type":"red","amount":5},{"type":"black","amount":5}]},92.43)]
ok=True; t0=time.time()
for g,pl,exp in cases:
    tot=0.0; ties=0
    for _ in range(N):
        r=be.play_instant_bot_bet(1,g,"pearls",STAKE,dict(pl)); tot+=r["payout"]
        ties+= 1 if r["outcome"].get("tie") else 0
    rtp=tot/(N*STAKE)*100; tol=max(4.0, 3.6*100/(N**0.5)); tol=tol*(3.2 if pl.get('bets') and pl['bets'][0].get('type')=='number' else (2.4 if pl.get('floors',0)>=4 else 1)); good=abs(rtp-exp)<tol; ok&=good
    print(f"{g:9s} {str(pl):22s} measured RTP {rtp:6.2f}%  expected {exp:6.2f}%  {'OK' if good else 'OUT OF RANGE'}")
# behaviour checks
r=be.play_instant_bot_bet(1,"roulette","pearls",STAKE,{"bet":"red"}); assert r["outcome"]["color"] in ("red","black","green")
bad=0
for _ in range(2000):
    r=be.play_instant_bot_bet(1,"roulette","pearls",STAKE,{"bet":"red"}); o=r["outcome"]
    if o["pocket"]==0 and o["won"]: bad+=1
print("zero never wins even-money bets:", "OK" if bad==0 else "FAIL"); ok&=bad==0
# forced_* must not change real-money games when called through the engine with a bogus flag for new mechanics
wins=sum(be.play_instant_bot_bet(1,"towers","pearls",STAKE,{"floors":3,"forced_emoji_win":True})["outcome"]["won"] for _ in range(400))
print("towers ignores forced_emoji_win (wins/400 =",wins,"expected ~170):","OK" if wins<260 else "FAIL"); ok&=wins<260
print(f"({time.time()-t0:.0f}s)  ", "ALL PASS" if ok else "FAILURES")
