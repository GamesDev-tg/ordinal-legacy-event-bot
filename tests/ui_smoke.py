"""Headless-browser smoke test of the Arena UI against the mock server (real engine). Saves screenshots to /tmp/ui."""
import os, sys
from playwright.sync_api import sync_playwright
BASE = f"http://127.0.0.1:{sys.argv[1] if len(sys.argv) > 1 else 8765}"
os.makedirs("/tmp/ui", exist_ok=True); errs = []
def shot(pg, n): pg.screenshot(path=f"/tmp/ui/{n}.png", full_page=False)
with sync_playwright() as p:
    b = p.chromium.launch(); ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
    pg = ctx.new_page()
    pg.on("pageerror", lambda e: errs.append("PAGEERROR " + str(e)[:200])); pg.on("console", lambda m: errs.append("CONSOLE " + m.text[:200]) if m.type == "error" else None)
    pg.on("requestfailed", lambda r: errs.append("REQFAIL " + r.url[-60:]))
    pg.goto(BASE + "/arena?tg_id=1"); pg.wait_for_selector(".gcard"); shot(pg, "01_lobby")
    def open_game(name, hash_):
        pg.goto(BASE + f"/arena?tg_id=1#g/{hash_}"); pg.wait_for_selector(".stage"); pg.wait_for_timeout(250)
    # dice
    open_game("dice", "dice"); shot(pg, "02_dice_ready"); pg.click("#go"); pg.wait_for_selector(".result", timeout=8000); shot(pg, "03_dice_result")
    # coinflip, rps, 7up, dart, slots, wheel, crash, towers: run once each
    for g in ("coinflip", "rps", "7up", "dart", "slots", "wheel", "crash", "towers"):
        open_game(g, g); pg.click("#go") if g != "rps" else pg.click("#go"); pg.wait_for_selector(".result", timeout=12000)
        if g in ("slots", "wheel", "crash", "towers"): shot(pg, f"04_{g}")
    # roulette with colour + number chips
    open_game("roulette", "roulette"); pg.click('.spot[data-k="red"]'); pg.click('.spot[data-k="odd"]'); pg.click('.spot[data-k="dozen2"]'); shot(pg, "05_roulette_chips")
    pg.click("#go"); pg.wait_for_selector(".result", timeout=12000); shot(pg, "06_roulette_result")
    # blackjack
    open_game("blackjack", "blackjack"); pg.click("#go"); pg.wait_for_timeout(500); shot(pg, "07_blackjack_deal")
    if pg.query_selector("#std"): pg.click("#std"); 
    pg.wait_for_selector(".result", timeout=8000); shot(pg, "08_blackjack_result")
    # mines
    open_game("mines", "mines"); pg.click("#go"); pg.wait_for_selector(".tile:not([disabled])"); pg.click(".tile:not([disabled]) >> nth=3"); pg.wait_for_timeout(300); shot(pg, "09_mines_play")
    if pg.query_selector("#co:not([disabled])"): pg.click("#co"); pg.wait_for_selector(".result", timeout=8000)
    shot(pg, "10_mines_end")
    # hilo
    open_game("hilo", "hilo"); pg.click("#go"); pg.wait_for_selector("#hi, #lo"); shot(pg, "11_hilo")
    # tabs
    pg.goto(BASE + "/arena?tg_id=1#convert"); pg.wait_for_selector("#camt"); pg.fill("#camt", "800"); pg.wait_for_timeout(200); shot(pg, "12_convert")
    pg.click("#cgo"); pg.wait_for_selector("#cok"); shot(pg, "13_convert_confirm"); pg.click("#cok"); pg.wait_for_timeout(700)
    pg.goto(BASE + "/arena?tg_id=1#odds"); pg.wait_for_selector(".oddscard"); shot(pg, "14_odds")
    pg.goto(BASE + "/arena?tg_id=1#me"); pg.wait_for_selector("#hist"); pg.wait_for_timeout(500); shot(pg, "15_me")
    b.close()
print("ERRORS:", errs if errs else "none")
