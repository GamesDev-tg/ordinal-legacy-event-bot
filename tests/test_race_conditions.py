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

# 1) double cashout on same bot match (player staked 100, wins 1.9x -> must pay once = 190)
reset()
def cash(i):
    c=getconn()
    try:
        with c: return be._settle_bot_match(c,"M1",1,"pearls",100,1.9,"mines")
    finally: c.close()
r,e=run(8,cash); print("1 double-cashout: payouts=",len(r),"rejected=",len(e),"balance=",q("select pearls_balance,pearls_locked from resource_wallets where telegram_id=1"))

# 2) tip race: B has 500; 10 concurrent tips of 500 -> only one may succeed; total money conserved
reset(); q("select 1")
def tip(i): return be.transfer_player_tip(2,1,"pearls",500)
c=sqlite3.connect(DB); c.execute("UPDATE resource_wallets SET pearls_balance=0 WHERE telegram_id=1"); c.commit(); c.close()
r,e=run(10,tip); print("2 tip race: ok=",len(r),"rejected=",len(e),"A,B=",q("select telegram_id,pearls_balance from resource_wallets order by 1"))

# 3) PvP double settle
reset()
c=sqlite3.connect(DB); c.execute("UPDATE resource_wallets SET pearls_locked=100 WHERE telegram_id=2"); c.execute("INSERT INTO bet_matches(id,game_type,mode,resource_type,stake,p1_id,p1_name,p2_id,p2_name,status) VALUES('P1','coinflip','pvp','pearls',100,1,'A',2,'B','active')"); c.commit(); c.close()
def pvp(i):
    c=getconn()
    try:
        with c:
            row=dict(c.execute("select * from bet_matches where id='P1'").fetchone()); return be._release_and_settle_pvp(c,row,1)
    finally: c.close()
r,e=run(6,pvp); print("3 pvp double-settle: settled=",len(r),"rejected=",len(e),"A bal=",q("select pearls_balance from resource_wallets where telegram_id=1"),"rake=",q("select pearls_rake_earned from house_treasury"))

# 4) cancel vs join race on a waiting match
reset()
c=sqlite3.connect(DB); c.execute("UPDATE resource_wallets SET pearls_balance=0, pearls_locked=100 WHERE telegram_id=1"); c.execute("INSERT INTO bet_matches(id,game_type,mode,resource_type,stake,p1_id,p1_name,status,state_json) VALUES('W1','coinflip','pvp','pearls',100,1,'A','waiting','{}')"); c.commit(); c.close()
def cj(i):
    return be.cancel_pvp_wager(1,"W1") if i%2==0 else be.join_pvp_wager(2,"W1",{})
r,e=run(6,cj); print("4 cancel/join race: succeeded=",len(r),"status=",q("select status from bet_matches where id='W1'"))
tot=q("select sum(pearls_balance+pearls_locked) from resource_wallets")[0][0]; rk=q("select pearls_rake_earned from house_treasury")[0][0]
print("   total in wallets + rake =",tot+rk,"(started 600)")
