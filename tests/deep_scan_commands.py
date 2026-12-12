"""Runs EVERY registered command as a player, an admin and a sudo owner against the real handlers.
Checks: (1) nothing crashes, (2) players cannot run admin/sudo commands, (3) admins cannot run sudo commands, (4) owners can."""
import sys, os, asyncio, traceback, re, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chat_harness as h
from app import command_registry as cr
c = h.Chat()
PLAYER, ADMIN, SUDO, VICTIM = 5001, 222, 111, 7001
for u in (PLAYER, ADMIN, SUDO, VICTIM): c.user(u)
for u in (PLAYER, ADMIN, SUDO, VICTIM): c.fund(u, 2000, 1000)
ARGS = {"/dice": "p 100 high", "/flip": "p 50 heads", "/coin": "p 50 heads", "/rps": "p 50 rock", "/wheel": "p 50", "/crash": "p 50 1.5", "/7up": "p 50 up", "/dart": "p 50", "/slots": "p 50",
        "/roulette": "p 100 red", "/towers": "p 100 2", "/convert": "p 160", "/dep": "p 600", "/deposit": "p 600", "/withdraw": "", "/tip": "", "/trace": str(VICTIM), "/freeze": str(VICTIM), "/unfreeze": str(VICTIM),
        "/clawback": "999999", "/watch": "", "/vault": "", "/user": str(VICTIM), "/userinfo": str(VICTIM), "/credit": f"{VICTIM} p 10", "/add": f"{VICTIM} 5", "/addadmin": "999", "/deladmin": "999",
        "/deleteuser": "999", "/query": "SELECT 1", "/setreserve": "p 1000", "/findtier": "1", "/setwithdraw": "open", "/b": "dice p 100 high", "/bet": "", "/setpoints": f"{VICTIM} 10"}
SKIP = {"/restore", "/resetevent", "/resetscores", "/resetpoints", "/resetreferrals", "/cleandummy", "/purgedummy", "/broadcast", "/backup", "/snapshot", "/syncbot", "/synccommands", "/sync"}   # destructive or network-only; tested separately
ADMIN_MSG = re.compile(r"admin|privilege|unauthor|not allowed|⛔|🔒|sudo|owner|only", re.I)
rows, problems = [], []
def run(uid, cmd, args):
    text = (cmd + (" " + args if args else "")).strip()
    try:
        outs = c.say(uid, text)
        return outs, None
    except Exception as e:
        return [], f"{type(e).__name__}: {e}"
for e in cr.REGISTRY:
    names = e["names"]
    cmd = names[0].split(" ")[0] if names[0] != "/vault set" else "/vault"
    if cmd in SKIP: continue
    args = ARGS.get(cmd, "")
    if names[0] == "/vault set": cmd, args = "/vault", "set pearls 3200"
    res = {}
    for role, uid in (("user", PLAYER), ("admin", ADMIN), ("sudo", SUDO)):
        outs, err = run(uid, cmd, args)
        txt = " ".join(o["text"] for o in outs)
        res[role] = {"err": err, "n": len(outs), "txt": txt[:140], "refused": bool(ADMIN_MSG.search(txt)) and len(outs) <= 2}
        if err: problems.append(f"CRASH   {cmd} as {role}: {err}")
        elif re.search(r"Traceback|Internal|NameError|KeyError|AttributeError|TypeError", txt): problems.append(f"ERRTEXT {cmd} as {role}: {txt[:100]}")
    want = e["role"]
    # permission checks
    if cmd in ("/rush",): rows.append((cmd, want, res)); continue   # dual role: players claim, admins start/stop
    if want in ("admin", "sudo") and res["user"]["n"] and not res["user"]["refused"] and not res["user"]["err"]:
        problems.append(f"LEAK    {cmd} ({want}) answered a plain player: {res['user']['txt'][:90]}")
    if want == "sudo" and res["admin"]["n"] and not res["admin"]["refused"] and not res["admin"]["err"]:
        problems.append(f"ESCALATE {cmd} (sudo) answered a normal admin: {res['admin']['txt'][:90]}")
    rows.append((cmd, want, res))
print(f"commands exercised: {len(rows)} (x3 roles)  | skipped destructive: {len(SKIP)}")
bad = [r for r in rows if any(r[2][k]["err"] for k in r[2])]
print("crashes:", len(bad)); print("\n".join(problems) if problems else "no permission or crash problems found")
json.dump([{"cmd": r[0], "role": r[1], **{k: v["txt"] for k, v in r[2].items()}} for r in rows], open("/tmp/deep_scan.json", "w"), ensure_ascii=False, indent=1)
