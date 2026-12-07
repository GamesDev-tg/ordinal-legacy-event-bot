/* Ordinal Arena games, part 2: wheel, crash, towers, mines, hi-lo. */
(() => {
"use strict";
const G = window.ArenaGames, H = G._h, $ = (s, el = document) => el.querySelector(s), TAU = Math.PI * 2;
const { frame, stakeBar, choice, lock, showResult, instant, kindOf, cardEl, cardOf } = H;
const wheelColor = m => m <= 0 ? "#374151" : m < 1 ? "#f97316" : m < 1.2 ? "#0d9488" : m < 1.4 ? "#2563eb" : m < 1.7 ? "#7c3aed" : "#eab308";
function drawWheel(cv, n, rot, color, label, fs) {
  const x = cv.getContext("2d"), W = cv.width, R = W / 2 - 8, st = TAU / n; x.clearRect(0, 0, W, W);
  x.beginPath(); x.arc(W / 2, W / 2, R + 6, 0, TAU); x.fillStyle = "#3b2a10"; x.fill(); x.strokeStyle = "#ffc857"; x.lineWidth = 3; x.stroke();
  for (let i = 0; i < n; i++) {
    x.beginPath(); x.moveTo(W / 2, W / 2); x.arc(W / 2, W / 2, R, rot + i * st, rot + (i + 1) * st); x.closePath(); x.fillStyle = color(i); x.fill(); x.strokeStyle = "rgba(255,255,255,.35)"; x.lineWidth = 1; x.stroke();
    x.save(); x.translate(W / 2, W / 2); x.rotate(rot + (i + .5) * st); x.fillStyle = "#fff"; x.font = `bold ${fs}px sans-serif`; x.textAlign = "center"; x.fillText(label(i), R * .8, fs / 3); x.restore();
  }
  x.beginPath(); x.arc(W / 2, W / 2, R * .3, 0, TAU); x.fillStyle = "#0f1117"; x.fill(); x.strokeStyle = "#ffc857"; x.lineWidth = 2; x.stroke();
}
function spinTo(cv, n, idx, rot0, ms, redraw) {
  const base = -Math.PI / 2 - (idx + .5) * TAU / n, delta = (((base - rot0) % TAU) + TAU) % TAU + TAU * 5, t0 = performance.now();
  return new Promise(res => (function f(t) { const p = Math.min(1, (t - t0) / ms), e = 1 - Math.pow(1 - p, 3), r = rot0 + delta * e; redraw(r, p); if (p < 1) requestAnimationFrame(f); else res(r); })(t0));
}
H.drawWheel = drawWheel; H.spinTo = spinTo; H.wheelColor = wheelColor;

/* ---------- RISK WHEEL ---------- */
G.wheel = (host, c) => {
  const u = frame(host, `<div class="wheelbox"><div class="pin"></div><canvas id="cv" width="440" height="440"></canvas></div>`, "", "");
  const cv = $("#cv", host), segs = [0, 0, 0.3, 1.1, 1.1, 1.3, 1.5, 1.9]; let rot = 0;
  const redraw = (r, hub) => { drawWheel(cv, segs.length, r, i => wheelColor(segs[i]), i => segs[i] + "×", 22); }; redraw(0);
  const sb = stakeBar(u.sb, c, "wheel", () => {}); u.sb.parentElement.insertAdjacentHTML("afterend", `<button class="cta" id="go">Spin the wheel</button>`); const go = $("#go", host); go.disabled = !sb.open;
  go.onclick = async () => { if (c.S.busy) return; lock(c, host, true); u.res.innerHTML = ""; try {
    const r = await instant(c, "wheel", sb.get(), {}); rot = await spinTo(cv, segs.length, r.outcome.landed_index, rot, 2800, redraw);
    await c.refresh(); showResult(c, u.res, { ...kindOf(r), title: `Landed on ${r.outcome.multiplier}×` }); } catch (e) { c.toast(e.message, true); } finally { lock(c, host, false); go.disabled = !sb.open; } };
};

/* ---------- CRASH ---------- */
G.crash = (host, c) => {
  const u = frame(host, `<div style="position:relative;width:100%;max-width:340px"><canvas id="cv" width="340" height="190" style="width:100%"></canvas><div id="mx" style="position:absolute;inset:0;display:grid;place-items:center;font-size:40px;font-weight:800;pointer-events:none">1.00×</div></div>`,
    `<div class="row" style="align-items:center"><span>Cash out at <b id="tv">1.50×</b></span><span class="hint" id="wc" style="text-align:right"></span></div><input id="tg" type="range" min="1.1" max="1.9" step="0.05" value="1.5" style="width:100%;margin-top:8px">`, "");
  const cv = $("#cv", host), x = cv.getContext("2d"), tg = $("#tg", host), mx = $("#mx", host); let target = 1.5;
  const base = (cp, tgt, t, state) => { x.clearRect(0, 0, 340, 190); x.strokeStyle = "rgba(255,255,255,.08)"; for (let i = 1; i < 5; i++) { x.beginPath(); x.moveTo(0, i * 38); x.lineTo(340, i * 38); x.stroke(); }
    const ymax = Math.min(8, Math.max(2, (cp || 2) * 1.15, tgt * 1.2)), Y = m => 180 - (Math.min(m, ymax) - 1) / (ymax - 1) * 165;
    x.setLineDash([6, 5]); x.strokeStyle = "#38bdf8"; x.beginPath(); x.moveTo(0, Y(tgt)); x.lineTo(340, Y(tgt)); x.stroke(); x.setLineDash([]); x.fillStyle = "#7dd3fc"; x.font = "11px sans-serif"; x.fillText(`target ${tgt.toFixed(2)}×`, 6, Y(tgt) - 5);
    if (cp) { x.strokeStyle = state === "bad" ? "#ff5c6c" : state === "good" ? "#2fd47a" : "#ffc857"; x.lineWidth = 4; x.beginPath(); for (let k = 0; k <= 60; k++) { const tt = t * k / 60, m = Math.pow(Math.max(1, cp), tt), px = 10 + tt * 320; k ? x.lineTo(px, Y(m)) : x.moveTo(px, Y(m)); } x.stroke(); x.lineWidth = 1; } };
  const upd = () => { target = Number(tg.value); $("#tv", host).textContent = target.toFixed(2) + "×"; $("#wc", host).textContent = `win chance ${(90 / target).toFixed(1)}%`; if (!c.S.busy) base(0, target, 0); }; tg.oninput = upd; upd();
  const sb = stakeBar(u.sb, c, "crash", () => {}); u.sb.parentElement.insertAdjacentHTML("afterend", `<button class="cta" id="go">Launch</button>`); const go = $("#go", host); go.disabled = !sb.open;
  go.onclick = async () => { if (c.S.busy) return; lock(c, host, true); tg.disabled = true; u.res.innerHTML = ""; try {
    const r = await instant(c, "crash", sb.get(), { target }), cp = r.outcome.crash_point, t0 = performance.now(), ms = 2400;
    await new Promise(res => (function f(t) { const p = Math.min(1, (t - t0) / ms); base(cp, target, p, ""); mx.textContent = Math.pow(Math.max(1, cp), p).toFixed(2) + "×"; if (p < 1) requestAnimationFrame(f); else res(); })(t0));
    const win = r.outcome.won; base(cp, target, 1, win ? "good" : "bad"); mx.style.color = win ? "var(--good)" : "var(--bad)"; mx.textContent = cp.toFixed(2) + "×"; await c.sleep(350);
    await c.refresh(); showResult(c, u.res, { ...kindOf(r), title: win ? `Crashed at ${cp}×, you cashed out at ${target}×` : `Crashed at ${cp}× before your ${target}× exit` }); } catch (e) { c.toast(e.message, true); } finally { mx.style.color = ""; tg.disabled = false; lock(c, host, false); go.disabled = !sb.open; } };
};

/* ---------- TOWERS ---------- */
G.towers = (host, c) => {
  const MULT = [1.2, 1.6, 2.13, 2.84, 3.79, 5.0]; let floors = 2;
  const u = frame(host, `<div class="tower" id="tw"></div>`, `<span class="hint">How high will you climb?</span><div id="o" style="margin-top:8px"></div>`, "");
  const draw = (cleared, lost, picks) => { const tw = $("#tw", host); tw.innerHTML = ""; for (let f = floors; f >= 1; f--) { const row = document.createElement("div"); row.className = "floor"; row.innerHTML = `<span>${f}</span>` + [0, 1, 2, 3].map(d => { let cls = "door", t = ""; if (f <= cleared) { if (picks[f] === d) { cls += " ok"; t = "✓"; } } else if (lost && f === cleared + 1 && picks[f] === d) { cls += " trap"; t = "💀"; } return `<div class="${cls}">${t}</div>`; }).join(""); tw.appendChild(row); } };
  const ch = choice($("#o", u.op), MULT.map((m, i) => ({ v: i + 1, l: `${i + 1} floor${i ? "s" : ""}`, s: `${m}× · ${(Math.pow(.75, i + 1) * 100).toFixed(0)}%` })), 2, v => { floors = Number(v); draw(0, false, {}); upd(); });
  const sb = stakeBar(u.sb, c, "towers", () => upd()); u.sb.parentElement.insertAdjacentHTML("afterend", `<button class="cta" id="go"></button>`); const go = $("#go", host);
  const upd = () => go.textContent = `Climb ${floors} · win ${c.fmt(sb.get() * MULT[floors - 1])} ${c.ICON[c.S.res]}`; draw(0, false, {}); upd(); go.disabled = !sb.open;
  go.onclick = async () => { if (c.S.busy) return; lock(c, host, true); u.res.innerHTML = ""; try {
    const r = await instant(c, "towers", sb.get(), { floors }), cl = r.outcome.floors_cleared, picks = {}; for (let f = 1; f <= floors; f++) picks[f] = Math.floor(Math.random() * 4);
    for (let f = 0; f <= cl; f++) { draw(Math.min(f, cl), !r.outcome.won && f === cl, picks); if (f < cl) c.haptic("light"); await c.sleep(420); }
    await c.refresh(); showResult(c, u.res, { ...kindOf(r), title: r.outcome.won ? `Climbed all ${floors} floors` : `Fell on floor ${cl + 1}` }); } catch (e) { c.toast(e.message, true); } finally { lock(c, host, false); go.disabled = !sb.open; } };
};

/* ---------- MINES (multi-step) ---------- */
G.mines = (host, c) => {
  let mid = null, count = 5, state = null, stake = 0;
  const u = frame(host, `<div style="width:100%;display:grid;gap:10px;place-items:center"><div id="mi" class="hint">Choose how many mines hide on the board</div><div class="mines" id="mg"></div><div class="ladder" id="ld"></div></div>`, `<div id="o"></div>`, "");
  const grid = $("#mg", host), ld = $("#ld", host), mi = $("#mi", host);
  const ch = choice($("#o", u.op), [3, 5, 8, 12].map(n => ({ v: n, l: `${n} mines`, s: n === 3 ? "safer" : n === 12 ? "wild" : "" })), 5, v => { count = Number(v); });
  const sb = stakeBar(u.sb, c, "mines", () => {}); u.sb.parentElement.insertAdjacentHTML("afterend", `<div class="row" id="ac"><button class="cta" id="go">Start game</button></div>`); const go = $("#go", host); go.disabled = !sb.open;
  const paint = (ps, over) => { grid.innerHTML = ""; const rev = new Set(ps.revealed || []), mines = new Set(ps.mines || []);
    for (let i = 0; i < 25; i++) { const b = document.createElement("button"); b.className = "tile"; if (rev.has(i)) { b.classList.add("gem"); b.textContent = "💎"; } else if (over && mines.has(i)) { b.classList.add("bomb"); b.textContent = i === ps.hit_tile ? "💥" : "💣"; if (i === ps.hit_tile) b.classList.add("boom"); }
      b.disabled = over || rev.has(i); b.onclick = () => pick(i); grid.appendChild(b); }
    ld.innerHTML = (ps.ladder || []).map((m, k) => `<span class="${k < (ps.hits || 0) ? "hit" : ""}">${m}×</span>`).join(""); };
  const hud = ps => { mi.innerHTML = ps.hits ? `💎 ${ps.hits} found · <b>${ps.mult}×</b> now${ps.next_mult ? ` · next gem ${ps.next_mult}×` : ""}` : `${ps.count} mines hidden · first gem pays ${ps.next_mult}×`;
    $("#ac", host).innerHTML = `<button class="cta good" id="co" ${ps.hits ? "" : "disabled"}>Cash out ${c.fmt(stake * ps.mult)} ${c.ICON[c.S.res]}</button>`; $("#co", host).onclick = cash; };
  async function start() { if (c.S.busy) return; lock(c, host, true); u.res.innerHTML = ""; try { stake = sb.get(); const r = await c.post("/bot/start", { game_type: "mines", resource_type: c.S.res, stake, options: { mines: count } }); mid = r.match_id; state = r.public_state; u.op.hidden = true; u.sb.parentElement.hidden = true; paint(state, false); hud(state); await c.refresh(); } catch (e) { c.toast(e.message, true); go.disabled = !sb.open; } finally { c.S.busy = false; } }
  async function step(payload) { if (c.S.busy) return null; c.S.busy = true; try { return await c.post("/bot/action", { match_id: mid, payload }); } catch (e) { c.toast(e.message, true); return null; } finally { c.S.busy = false; } }
  async function finish(r) { const ps = r.public_state; paint(ps, true); await c.refresh(); const net = r.payout - stake;
    $("#ac", host).innerHTML = `<button class="cta" id="again">Play again</button>`; $("#again", host).onclick = () => G.mines(host, c);
    showResult(c, u.res, { net, mult: r.multiplier || 0, id: mid, title: r.won ? (r.auto_cashout ? `Reached the ${ps.cap}× cap, cashed out for you` : `Cashed out with ${ps.hits} gem${ps.hits === 1 ? "" : "s"}`) : "Boom, you hit a mine" }); mid = null; }
  async function pick(i) { const r = await step({ action: "reveal", tile: i }); if (!r) return; c.haptic("light"); if (r.finished) return finish(r); state = r.public_state; paint(state, false); hud(state); }
  async function cash() { const r = await step({ action: "cashout" }); if (r) finish(r); }
  paint({ revealed: [], ladder: [] }, false); [...grid.children].forEach(b => b.disabled = true); go.onclick = start;
};

/* ---------- HI-LO (multi-step) ---------- */
G.hilo = (host, c) => {
  let mid = null, stake = 0;
  const L = v => ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"][v - 1];
  const u = frame(host, `<div style="display:grid;gap:12px;place-items:center"><div class="cards hi" id="cd"></div><div id="hs" class="hint">Guess if the next card is higher or lower. Ties lose.</div></div>`, "", "");
  const sb = stakeBar(u.sb, c, "hilo", () => {}); u.sb.parentElement.insertAdjacentHTML("afterend", `<div id="ac"><button class="cta" id="go">Deal first card</button></div>`); const go = $("#go", host); go.disabled = !sb.open;
  const card = v => { const e = cardEl(cardOf(v)); e.className = e.className; return e; };
  const show = ps => { const cd = $("#cd", host); cd.innerHTML = ""; cd.appendChild(card(ps.current_card)); const n = ps.next || {};
    $("#hs", host).innerHTML = ps.hits ? `🔥 ${ps.hits} right · <b>${ps.mult}×</b> now` : "Guess if the next card is higher or lower. Ties lose.";
    $("#ac", host).innerHTML = `<div class="row"><button class="cta alt" id="lo" ${n.low && n.low.allowed ? "" : "disabled"}>▼ Lower<br><small>${n.low ? n.low.win_chance + "% · " + n.low.pays + "×" : ""}</small></button><button class="cta alt" id="hi" ${n.high && n.high.allowed ? "" : "disabled"}>▲ Higher<br><small>${n.high ? n.high.win_chance + "% · " + n.high.pays + "×" : ""}</small></button></div>${ps.hits ? `<button class="cta good" id="co">Cash out ${c.fmt(stake * ps.mult)} ${c.ICON[c.S.res]}</button>` : ""}<p class="hint" style="text-align:center;margin:6px 0 0">Very unlikely guesses are hidden because they could not pay fairly.</p>`;
    $("#lo", host).onclick = () => act({ action: "guess", guess: "low" }); $("#hi", host).onclick = () => act({ action: "guess", guess: "high" }); if (ps.hits) $("#co", host).onclick = () => act({ action: "cashout" }); };
  async function act(p) { if (c.S.busy) return; c.S.busy = true; try { const r = await c.post("/bot/action", { match_id: mid, payload: p }); const ps = r.public_state; if (ps.current_card) { const cd = $("#cd", host); cd.innerHTML = ""; cd.appendChild(card(ps.current_card)); }
      if (r.finished) { await c.refresh(); $("#ac", host).innerHTML = `<button class="cta" id="again">Play again</button>`; $("#again", host).onclick = () => G.hilo(host, c); showResult(c, u.res, { net: r.payout - stake, mult: r.multiplier || 0, id: mid, title: r.won ? `Cashed out with ${ps.hits} correct` : "Wrong guess" }); mid = null; } else { c.haptic("light"); show(ps); } } catch (e) { c.toast(e.message, true); } finally { c.S.busy = false; } }
  go.onclick = async () => { if (c.S.busy) return; lock(c, host, true); u.res.innerHTML = ""; try { stake = sb.get(); const r = await c.post("/bot/start", { game_type: "hilo", resource_type: c.S.res, stake }); mid = r.match_id; u.sb.parentElement.hidden = true; show(r.public_state); await c.refresh(); } catch (e) { c.toast(e.message, true); go.disabled = !sb.open; } finally { c.S.busy = false; } };
};
})();
