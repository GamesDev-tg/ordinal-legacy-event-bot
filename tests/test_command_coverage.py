"""Every command the bot handles must be in the registry (so /help, /commands and the menus are complete)."""
import re, sys, os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import importlib.util
spec = importlib.util.spec_from_file_location("cr", os.path.join(ROOT, "app/command_registry.py")); cr = importlib.util.module_from_spec(spec); spec.loader.exec_module(cr)
src = open(os.path.join(ROOT, "app/bot.py"), encoding="utf-8", errors="replace").read().replace("\r", "")
lines = src.split("\n")
start = next(i for i, l in enumerate(lines) if l.startswith("async def handle_bot_message"))
end = next((i for i in range(start + 1, len(lines)) if re.match(r"(async )?def |^@", lines[i])), len(lines))
handled = set()
for i in range(start, end):
    m = re.match(r"^    (elif|if) (.*):\s*$", lines[i])
    if m and "text" in m.group(2) and "/" in m.group(2):
        for c in re.findall(r'"(/[a-z0-9_]+)', m.group(2)): handled.add(c)
documented = {n.split(" ")[0].split("|")[0] for e in cr.REGISTRY for n in e["names"]}
internal = {"/start vote_"}   # deep-link variants
missing = sorted(c for c in handled - documented if c not in internal)
print(f"handled commands: {len(handled)} | documented: {len(documented)}")
print("UNDOCUMENTED:", missing if missing else "none")
phantom = sorted(documented - handled)
print("documented but not handled by the main dispatcher (may live in other handlers):", phantom if phantom else "none")
sys.exit(1 if missing else 0)
