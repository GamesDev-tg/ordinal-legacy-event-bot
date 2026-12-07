/* Ordinal Arena games, part 3: roulette (colour and table bets) and blackjack. */
(() => {
"use strict";
const G = window.ArenaGames, H = G._h, $ = (s, el = document) => el.querySelector(s);
const { frame, stakeBar, lock, showResult, instant, kindOf, cardEl } = H;
const ORDER = [0, 32, 15, 19, 4, 21, 2, 25, 17, 34, 6, 27, 13, 36, 11, 30, 8, 23, 10, 5, 24, 16, 33, 1, 20, 14, 31, 9, 22, 18, 29, 7, 28, 12, 35, 3, 26];
const RED = new Set([1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36]);
const col = n => n === 0 ? "green" : RED.has(n) ? "red" : "black";
const hex = n => n === 0 ? "#16a34a" : RED.has(n) ? "#b71f33" : "#1d2130";
const NAMES = { red: "Red", black: "Black", odd: "Odd", even: "Even", low: "1-18", high: "19-36", dozen1: "1st 12", dozen2: "2nd 12", dozen3: "3rd 12" };
const MULT = k => k.startsWith("n") ? 30 : k.startsWith("dozen") ? 2.7 : 1.9;

G.roulette = (host, c) => {
  const t = (c.S.table && c.S.table.games && c.S.table.games.roulette) || { min: 20, max: 0, open: true }, icon = c.ICON[c.S.res];
  const chipVals = [t.min, 50, 100, 250, 500].filter((v, i, a) => v >= t.min && a.indexOf(v) === i).slice(0, 5); let chip = chipVals[0], bets = {}, hist = [], rot = 0;
  host.innerHTML = `<div class="stage"><div class="wheelbox"><div class="pin"></div><canvas id="cv" width="440" height="440"></canvas></div><div id="rl" class="hint" style="margin-top:8px">Place your chips, then spin</div></div>
  <div class="panel"><div class="hint" style="margin-bottom:6px">Chip value (tap a spot to add it)</div><div class="stakebar" id="chips">${chipVals.map(v => `<button class="c" data-v="${v}">${c.fmt(v)}</button>`).join("")}<button class="c" id="undo">↶ Undo</button><button class="c" id="clr">Clear</button></div></div>
  <div class="panel rtable" id="tb"></div>
  <div class="limit" id="tl"></div><button class="cta" id="go">Spin</button><div id="res"></div>`;
  const cv = $("#cv", host), redraw = r => H.drawWheel(cv, 37, r, i => hex(ORDER[i]), i => String(ORDER[i]), 15); redraw(0);
  const spot = (k, cls, label, sub) => `<button class="spot ${cls}" data-k="${k}">${label}${sub ? `<small>${sub}</small>` : ""}<span class="stack" hidden></span></button>`;
  const rows = [3, 2, 1].map(r => Array.from({ length: 12 }, (_, i) => { const n = i * 3 + r; return spot("n" + n, col(n), n); }).join("")).join("");
  $("#tb", host).innerHTML = `<div class="rrow c3">${spot("red", "red", "Red", "1.9×")}${spot("n0", "green", "0 Green", "30×")}${spot("black", "black", "Black", "1.9×")}</div>
   <div class="rrow c2">${spot("odd", "", "Odd", "1.9×")}${spot("even", "", "Even", "1.9×")}</div><div class="rrow c2">${spot("low", "", "1-18", "1.9×")}${spot("high", "", "19-36", "1.9×")}</div>
   <div class="rrow c3">${spot("dozen1", "", "1st 12", "2.7×")}${spot("dozen2", "", "2nd 12", "2.7×")}${spot("dozen3", "", "3rd 12", "2.7×")}</div>
   <div class="hint" style="margin-top:2px">Single numbers pay 30× (they need a bigger house bankroll)</div><div class="nums">${rows}</div>`;
  const total = () => Object.values(bets).reduce((a, b) => a + b, 0);
  const paint = () => { host.querySelectorAll(".spot").forEach(s => { const a = bets[s.dataset.k], st = $(".stack", s); s.classList.toggle("has", !!a); st.hidden = !a; if (a) st.textContent = c.fmt(a); });
    host.querySelectorAll("#chips .c[data-v]").forEach(b => b.classList.toggle("on", Number(b.dataset.v) === chip));
    const tot = total(); $("#go", host).textContent = tot ? `Spin · ${c.fmt(tot)} ${icon} on the table` : "Place a chip to spin"; $("#go", host).disabled = !tot || !t.open;
    $("#tl", host).textContent = t.open === false ? "🔒 Roulette is closed right now (house bankroll)." : `Min total ${c.fmt(t.min)} · table max ${c.fmt(Math.floor(t.max))} ${icon} · balance ${c.fmt((c.S.wallet || {})[c.S.res + "_balance"])}`; };
  host.querySelectorAll("#chips .c[data-v]").forEach(b => b.onclick = () => { chip = Number(b.dataset.v); c.haptic("light"); paint(); });
  $("#undo", host).onclick = () => { const k = hist.pop(); if (k) { bets[k] -= chip; if (bets[k] <= 0) delete bets[k]; paint(); } };
  $("#clr", host).onclick = () => { bets = {}; hist = []; paint(); };
  host.querySelectorAll(".spot").forEach(s => s.onclick = () => { if (c.S.busy) return; bets[s.dataset.k] = (bets[s.dataset.k] || 0) + chip; hist.push(s.dataset.k); c.haptic("light"); paint(); });
  paint();
  $("#go", host).onclick = async () => { if (c.S.busy || !total()) return; lock(c, host, true); $("#res", host).innerHTML = ""; host.querySelectorAll(".spot").forEach(s => s.classList.remove("win"));
    try { const list = Object.entries(bets).map(([k, a]) => k.startsWith("n") ? { type: "number", number: Number(k.slice(1)), amount: a } : { type: k, amount: a });
      const r = await instant(c, "roulette", total(), { bets: list }), p = r.outcome.pocket;
      rot = await H.spinTo(cv, 37, ORDER.indexOf(p), rot, 3200, redraw); $("#rl", host).innerHTML = `<b style="font-size:20px">${p}</b> ${col(p)}`;
      const won = r.outcome.bets.filter(b => b.won).map(b => b.type === "number" ? "#" + b.number : NAMES[b.type]);
      await c.refresh(); showResult(c, $("#res", host), { ...kindOf(r), title: won.length ? `Pocket ${p} ${col(p)} · won on ${won.join(", ")}` : `Pocket ${p} ${col(p)} · no winning chips` });
      bets = {}; hist = []; paint(); } catch (e) { c.toast(e.message, true); } finally { lock(c, host, false); paint(); } };
};

G.blackjack = (host, c) => {
  let mid = null, stake = 0, psNow = null; const icon = c.ICON[c.S.res];
  const TITLES = { blackjack: "Blackjack! pays 2.2×", win: "You beat the dealer", push: "Push, stake back", lose: "Dealer wins", bust: "Bust", dealer_blackjack: "Dealer has blackjack" };
  const u = frame(host, `<div class="table"><div class="zone"><div class="total" id="dt">Dealer</div><div class="cards" id="dc"></div></div><div class="zone"><div class="cards" id="pc"></div><div class="total" id="pt">You</div></div></div>`, "", "");
  const sb = stakeBar(u.sb, c, "blackjack", () => {}); u.sb.parentElement.insertAdjacentHTML("afterend", `<div id="ac"><button class="cta" id="go">Deal</button></div>`); const go = $("#go", host); go.disabled = !sb.open;
  const draw = (ps, prev) => { const dc = $("#dc", host), pc = $("#pc", host); dc.innerHTML = ""; pc.innerHTML = "";
    ps.dealer.forEach(x => dc.appendChild(cardEl(x))); for (let i = 0; i < ps.dealer_hidden; i++) dc.appendChild(cardEl(0, true)); ps.player.forEach(x => pc.appendChild(cardEl(x)));
    $("#dt", host).textContent = ps.dealer_hidden ? `Dealer shows ${ps.dealer_total}` : `Dealer ${ps.dealer_total}`; $("#pt", host).textContent = `You ${ps.player_total}${ps.soft ? " (soft)" : ""}`; };
  const controls = ps => { $("#ac", host).innerHTML = `<div class="row"><button class="cta alt" id="hit">Hit</button><button class="cta" id="std">Stand</button>${ps.can_double ? `<button class="cta alt" id="dbl">Double<br><small>+${c.fmt(stake)} ${icon}</small></button>` : ""}</div>`;
    $("#hit", host).onclick = () => act("hit"); $("#std", host).onclick = () => act("stand"); if (ps.can_double) $("#dbl", host).onclick = () => act("double"); };
  const over = (ps, payout, stk) => { draw(ps); const net = payout - stk; $("#ac", host).innerHTML = `<button class="cta" id="again">Deal again</button>`; $("#again", host).onclick = () => G.blackjack(host, c);
    showResult(c, u.res, { net, mult: ps.mult, push: ps.result === "push", id: mid, title: TITLES[ps.result] || "Hand finished" }); c.refresh().catch(() => {}); };
  async function act(a) { if (c.S.busy) return; lock(c, host, true); try { const r = await c.post("/bot/action", { match_id: mid, payload: { action: a } }); psNow = r.public_state;
      if (r.finished) over(psNow, r.payout, r.stake_total || stake); else { draw(psNow); controls(psNow); c.haptic("light"); } } catch (e) { c.toast(e.message, true); if (psNow) controls(psNow); } finally { lock(c, host, false); } }
  go.onclick = async () => { if (c.S.busy) return; lock(c, host, true); u.res.innerHTML = ""; try { stake = sb.get(); const r = await c.post("/bot/start", { game_type: "blackjack", resource_type: c.S.res, stake }); mid = r.match_id; psNow = r.public_state; u.sb.parentElement.hidden = true;
      if (r.finished) { over(psNow, r.payout, stake); } else { draw(psNow); controls(psNow); await c.refresh(); } } catch (e) { c.toast(e.message, true); go.disabled = !sb.open; } finally { lock(c, host, false); } };
};
})();
