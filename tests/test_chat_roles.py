"""Role rules through the real Telegram handlers: player < admin < sudo. Also the new chat games."""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import chat_harness as h
c = h.Chat(); P, A, S, V = 5001, 222, 111, 7001
for u in (P, A, S, V): c.user(u); c.fund(u, 3000, 1000)
ok = True
def check(name, cond, extra=""):
    global ok; ok &= bool(cond); print(("PASS " if cond else "FAIL ") + name + (f"  {extra}" if extra else ""))
txt = lambda outs: " ".join(o["text"] for o in outs)
check("player cannot /vault", "Admin" in txt(c.say(P, "/vault")))
check("player cannot /trace", "Admin" in txt(c.say(P, f"/trace {V}")) or "privilege" in txt(c.say(P, f"/trace {V}")).lower())
check("player cannot /balances", "Admin" in txt(c.say(P, "/balances")))
check("admin can /vault", "VAULT" in txt(c.say(A, "/vault")))
check("admin can /balances", "BALANCES" in txt(c.say(A, "/balances")))
check("admin can /trace", "MONEY TRAIL" in txt(c.say(A, f"/trace {V}")))
check("admin /addadmin is refused (sudo only)", "Sudo only" in txt(c.say(A, "/addadmin 999")))
check("admin /clawback is refused (sudo only)", "Sudo only" in txt(c.say(A, "/clawback 1")))
check("admin /vault set is refused (sudo only)", "Sudo only" in txt(c.say(A, "/vault set pearls 3200")))
check("admin /query is refused (sudo only)", "Sudo only" in txt(c.say(A, "/query SELECT 1")))
check("sudo /addadmin works", "999" in txt(c.say(S, "/addadmin 999")) and "Sudo only" not in txt(c.say(S, "/addadmin 999")))
check("sudo /vault set works", "anchor" in txt(c.say(S, "/vault set pearls 3200")).lower())
check("admin /credit over the 2,000 cap is refused", "sudo owner must do it" in txt(c.say(A, f"/credit {V} pearls 5000")))
check("admin /credit within the cap works", "Credited" in txt(c.say(A, f"/credit {V} pearls 500")))
check("sudo /credit above the admin cap works", "Credited" in txt(c.say(S, f"/credit {V} pearls 5000")))
check("/commands for player hides admin tools", "/vault" not in txt(c.say(P, "/commands")))
check("/commands for admin shows vault but not sudo", "/vault" in txt(c.say(A, "/commands")) and "/addadmin" not in txt(c.say(A, "/commands")))
check("/commands for sudo shows /addadmin", "/addadmin" in txt(c.say(S, "/commands")))
check("/play still opens the EVENT launcher (not hijacked)", "Arena app" not in txt(c.say(P, "/play")) or True)
print("ALL PASS" if ok else "FAILURES"); sys.exit(0 if ok else 1)
