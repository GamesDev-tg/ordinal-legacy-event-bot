/* Ordinal Arena games. Every outcome comes from the server; the animations only play back the real result. */
(() => {
"use strict";
const G = window.ArenaGames = window.ArenaGames || {};
const $ = (s, el = document) => el.querySelector(s);
const PIPS = { 1: [4], 2: [0, 8], 3: [0, 4, 8], 4: [0, 2, 6, 8], 5: [0, 2, 4, 6, 8], 6: [0, 2, 3, 5, 6, 8] };
const SUITS = ["♠", "♥", "♦", "♣"], RANKS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"];

/* ---------- shared pieces ---------- */
function frame(host, stageHTML, optsHTML, cta) {
  host.innerHTML = `<div class="stage" id="st">${stageHTML}</div>${optsHTML ? `<div class="panel" id="op">${optsHTML}</div>` : ""}<div class="panel"><div id="sb"></div></div>${cta ? `<button class="cta" id="go">${cta}</button>` : ""}<div id="res"></div>`;
  return { st: $("#st", host), op: $("#op", host), sb: $("#sb", host), go: $("#go", host), res: $("#res", host) };
}
function stakeBar(box, c, gid, onChange) {
  const S = c.S, t = (S.table && S.table.games && S.table.games[gid]) || { max: 0, min: 20, open: true };
  const min = Number(t.min), max = Math.max(min, Math.floor(Number(t.max))), icon = c.ICON[S.res];
  const clamp = v => Math.max(min, Math.min(max, Math.round(Number(v) * 100) / 100 || min));
  S.stake = clamp(S.stake || min);
  const chips = [min, 50, 100, 250, 500, 1000, 2500].filter((v, i, a) => v >= min && v <= max && a.indexOf(v) === i).slice(0, 5);
  box.innerHTML = `<div class="stakebar">${chips.map(v => `<button class="c" data-v="${v}">${c.fmt(v)}</button>`).join("")}<button class="c" data-k="h">½</button><button class="c" data-k="d">2×</button><input id="stk" type="number" inputmode="decimal" aria-label="Stake"></div>
  <div class="limit">${t.open === false ? "🔒 This game is closed right now (house bankroll)." : `Min ${c.fmt(min)} · table max ${c.fmt(max)} ${icon} · balance ${c.fmt((S.wallet || {})[S.res + "_balance"])}`}</div>`;
  const inp = $("#stk", box);
  const set = (v, silent) => { S.stake = clamp(v); inp.value = S.stake; box.querySelectorAll(".c[data-v]").forEach(b => b.classList.toggle("on", Number(b.dataset.v) === S.stake)); if (!silent && onChange) onChange(S.stake); };
  box.querySelectorAll(".c[data-v]").forEach(b => b.onclick = () => { c.haptic("light"); set(b.dataset.v); });
  box.querySelector('[data-k="h"]').onclick = () => set(S.stake / 2); box.querySelector('[data-k="d"]').onclick = () => set(S.stake * 2);
  inp.onchange = () => set(inp.value); set(S.stake, true);
  return { get: () => S.stake, set, open: t.open !== false, min, max };
}
function choice(op, items, def, onPick) {
  op.innerHTML = `<div class="seg">${items.map(i => `<button data-v="${i.v}">${i.l}${i.s ? `<small>${i.s}</small>` : ""}</button>`).join("")}</div>`;
  let cur = def; const paint = () => op.querySelectorAll("button").forEach(b => b.classList.toggle("on", String(b.dataset.v) === String(cur)));
  op.querySelectorAll("button").forEach(b => b.onclick = () => { cur = b.dataset.v; paint(); onPick && onPick(cur); });
  paint(); return { get: () => cur };
}
function lock(c, host, on) { c.S.busy = on; host.querySelectorAll("button.cta,.seg button,.c,.tile,.spot").forEach(b => { if (on) b.dataset.was = b.disabled ? "1" : "", b.disabled = true; else if (b.dataset.was !== "1") b.disabled = false; }); }
function showResult(c, box, r) {
  const net = Number(r.net), kind = r.push ? "push" : (net > 0 ? "win" : "lose"), icon = c.ICON[c.S.res];
  box.innerHTML = `<div class="result ${kind}"><div class="big" id="rb">0</div><small>${r.title || ""}${r.mult ? ` · ×${r.mult}` : ""}</small>${r.id ? `<small>Match ${c.esc(r.id)} · server-side result</small>` : ""}</div>`;
  const el = $("#rb", box), t0 = performance.now(), to = Math.abs(net), sign = r.push ? "±" : (net > 0 ? "+" : "−");
  (function tick(t) { const p = Math.min(1, (t - t0) / 650); el.textContent = `${sign}${c.fmt(to * (1 - Math.pow(1 - p, 3)))} ${icon}`; if (p < 1) requestAnimationFrame(tick); })(t0);
  c.haptic(kind === "win" ? "win" : "light");
  try { box.scrollIntoView({ behavior: "smooth", block: "nearest" }); } catch (e) {}
}
async function instant(c, gid, stake, payload) { return c.post("/bot/play", { game_type: gid, resource_type: c.S.res, stake, payload, request_id: c.rid() }); }
const kindOf = r => ({ net: r.net_profit, push: Math.abs(r.net_profit) < 0.005 && r.payout > 0, mult: r.multiplier, id: r.match_id });
function dieEl(n) { const d = document.createElement("div"); d.className = "die"; d.innerHTML = "<i></i>".repeat(9); setDie(d, n || 1); return d; }
function setDie(d, n) { [...d.children].forEach((x, i) => x.classList.toggle("p", PIPS[n].includes(i))); }
async function roll(c, dies, finals, done) {
  dies.forEach(d => d.classList.add("rolling")); const iv = setInterval(() => dies.forEach(d => setDie(d, 1 + Math.floor(Math.random() * 6))), 90);
  try { const out = await done; await c.sleep(450); return out; } finally { clearInterval(iv); dies.forEach(d => d.classList.remove("rolling")); }
}
function cardEl(code, hidden) {
  const d = document.createElement("div");
  if (hidden) { d.className = "card back"; d.textContent = "?"; return d; }
  const r = code % 13, s = Math.floor(code / 13); d.className = "card" + (s === 1 || s === 2 ? " r" : ""); d.innerHTML = `${RANKS[r]}<small>${SUITS[s]}</small>`; return d;
}
const cardOf = v => (v - 1) + 13 * (v * 7 % 4);   // Hi-Lo values 1..13 -> a displayable card

/* ---------- DICE ---------- */
G.dice = (host, c) => {
  const u = frame(host, "", `<span class="hint">Pick your bet</span><div id="o" style="margin-top:8px"></div>`, "");
  u.st.innerHTML = ""; const die = dieEl(1); u.st.appendChild(die);
  const ch = choice($("#o", u.op), [{ v: "high", l: "High", s: "4-6" }, { v: "low", l: "Low", s: "1-3" }, { v: "odd", l: "Odd", s: "1 3 5" }, { v: "even", l: "Even", s: "2 4 6" }], "high");
  const sb = stakeBar(u.sb, c, "dice", () => upd()); u.sb.parentElement.insertAdjacentHTML("afterend", `<button class="cta" id="go"></button>`); const go = $("#go", host);
  const upd = () => go.textContent = `Roll · win ${c.fmt(sb.get() * 1.85)} ${c.ICON[c.S.res]}`; upd(); go.disabled = !sb.open;
  go.onclick = async () => { if (c.S.busy) return; lock(c, host, true); u.res.innerHTML = ""; try {
    const r = await roll(c, [die], null, instant(c, "dice", sb.get(), { choice: ch.get() })); setDie(die, r.outcome.roll);
    await c.refresh(); showResult(c, u.res, { ...kindOf(r), title: `You rolled ${r.outcome.roll}` }); } catch (e) { c.toast(e.message, true); } finally { lock(c, host, false); go.disabled = !sb.open; } };
};

/* ---------- COINFLIP ---------- */
G.coinflip = (host, c) => {
  const u = frame(host, `<div class="coinwrap"><div class="coin" id="coin"><div>H</div><div class="t">T</div></div></div>`, `<div id="o"></div>`, "");
  const ch = choice($("#o", u.op), [{ v: "heads", l: "Heads" }, { v: "tails", l: "Tails" }], "heads");
  const sb = stakeBar(u.sb, c, "coinflip", () => upd()); u.sb.parentElement.insertAdjacentHTML("afterend", `<button class="cta" id="go"></button>`); const go = $("#go", host), coin = $("#coin", host);
  const upd = () => go.textContent = `Flip · win ${c.fmt(sb.get() * 1.85)} ${c.ICON[c.S.res]}`; upd(); go.disabled = !sb.open; let ang = 0;
  go.onclick = async () => { if (c.S.busy) return; lock(c, host, true); u.res.innerHTML = ""; try {
    ang += 720; coin.style.transform = `rotateY(${ang}deg)`; const r = await instant(c, "coinflip", sb.get(), { choice: ch.get() });
    ang = Math.ceil(ang / 360) * 360 + 1080 + (r.outcome.landed === "tails" ? 180 : 0); coin.style.transform = `rotateY(${ang}deg)`; await c.sleep(1500);
    await c.refresh(); showResult(c, u.res, { ...kindOf(r), title: `It landed ${r.outcome.landed}` }); } catch (e) { c.toast(e.message, true); } finally { lock(c, host, false); go.disabled = !sb.open; } };
};

/* ---------- ROCK PAPER SCISSORS ---------- */
G.rps = (host, c) => {
  const E = { rock: "🪨", paper: "📄", scissors: "✂️" };
  const u = frame(host, `<div style="display:flex;gap:28px;align-items:center;font-size:64px"><div id="me">❔</div><span style="font-size:18px;color:var(--hint)">VS</span><div id="bot">❔</div></div>`, `<div id="o"></div>`, "");
  const ch = choice($("#o", u.op), [{ v: "rock", l: "🪨 Rock" }, { v: "paper", l: "📄 Paper" }, { v: "scissors", l: "✂️ Scissors" }], "rock", v => { $("#me", host).textContent = E[v]; });
  const sb = stakeBar(u.sb, c, "rps", () => upd()); u.sb.parentElement.insertAdjacentHTML("afterend", `<button class="cta" id="go"></button>`); const go = $("#go", host);
  const upd = () => go.textContent = `Throw · win ${c.fmt(sb.get() * 1.7)} ${c.ICON[c.S.res]}`; upd(); go.disabled = !sb.open; $("#me", host).textContent = E.rock;
  go.onclick = async () => { if (c.S.busy) return; lock(c, host, true); u.res.innerHTML = ""; const bot = $("#bot", host); let i = 0; const iv = setInterval(() => bot.textContent = Object.values(E)[i++ % 3], 100); try {
    const r = await instant(c, "rps", sb.get(), { move: ch.get() }); await c.sleep(700); clearInterval(iv); $("#me", host).textContent = E[r.outcome.player_move]; bot.textContent = E[r.outcome.bot_move];
    await c.refresh(); showResult(c, u.res, { ...kindOf(r), title: r.outcome.tie ? "Tie, stake back" : (r.outcome.won ? "You win" : "Bot wins") }); } catch (e) { clearInterval(iv); bot.textContent = "❔"; c.toast(e.message, true); } finally { lock(c, host, false); go.disabled = !sb.open; } };
};

/* ---------- 7 UP / DOWN ---------- */
G["7up"] = (host, c) => {
  const u = frame(host, `<div class="dice2"></div>`, `<div id="o"></div>`, ""); const d1 = dieEl(3), d2 = dieEl(4); $(".dice2", host).append(d1, d2);
  const ch = choice($("#o", u.op), [{ v: "down", l: "Under 7", s: "pays 1.85×" }, { v: "7", l: "Exactly 7", s: "pays 4.5×" }, { v: "up", l: "Over 7", s: "pays 1.85×" }], "up");
  const sb = stakeBar(u.sb, c, "7up", () => {}); u.sb.parentElement.insertAdjacentHTML("afterend", `<button class="cta" id="go">Roll both dice</button>`); const go = $("#go", host); go.disabled = !sb.open;
  go.onclick = async () => { if (c.S.busy) return; lock(c, host, true); u.res.innerHTML = ""; try {
    const r = await roll(c, [d1, d2], null, instant(c, "7up", sb.get(), { choice: ch.get() })); setDie(d1, r.outcome.die1); setDie(d2, r.outcome.die2);
    await c.refresh(); showResult(c, u.res, { ...kindOf(r), title: `Total ${r.outcome.total}` }); } catch (e) { c.toast(e.message, true); } finally { lock(c, host, false); go.disabled = !sb.open; } };
};

/* ---------- DART ---------- */
G.dart = (host, c) => {
  const u = frame(host, `<svg viewBox="0 0 200 200" width="190" height="190"><circle cx="100" cy="100" r="92" fill="#27304a"/><circle cx="100" cy="100" r="68" fill="#3a2f66"/><circle cx="100" cy="100" r="42" fill="#d3263c"/><circle cx="100" cy="100" r="16" fill="#ffc857"/><text id="dt" x="100" y="100" font-size="26" text-anchor="middle" dominant-baseline="central" style="transition:all .5s;opacity:0">🎯</text></svg>`, "", "");
  const sb = stakeBar(u.sb, c, "dart", () => {}); u.sb.parentElement.insertAdjacentHTML("afterend", `<button class="cta" id="go">Throw the dart</button>`); const go = $("#go", host); go.disabled = !sb.open;
  const dt = $("#dt", host);
  go.onclick = async () => { if (c.S.busy) return; lock(c, host, true); u.res.innerHTML = ""; dt.style.opacity = 0; try {
    const r = await instant(c, "dart", sb.get(), {}); const v = r.outcome.dart_val, a = Math.random() * 6.28, rad = v === 6 ? 4 : (v >= 4 ? 30 : (v >= 2 ? 56 : 82 + Math.random() * 8));
    dt.setAttribute("x", 100 + Math.cos(a) * rad); dt.setAttribute("y", 100 + Math.sin(a) * rad); dt.style.opacity = 1; await c.sleep(650);
    await c.refresh(); showResult(c, u.res, { ...kindOf(r), title: r.outcome.zone }); } catch (e) { c.toast(e.message, true); } finally { lock(c, host, false); go.disabled = !sb.open; } };
};

/* ---------- SLOTS ---------- */
G.slots = (host, c) => {
  const SYM = { BAR: "🔔", CHR: "🍒", GEM: "💎", "7": "7️⃣" }, ALL = Object.values(SYM);
  const u = frame(host, `<div class="reels">${[0, 1, 2].map(i => `<div class="reel"><div class="strip" id="s${i}"></div></div>`).join("")}</div>`, "", "");
  const strips = [0, 1, 2].map(i => $("#s" + i, host)); strips.forEach(s => { s.innerHTML = `<div class="sym">❔</div>`; });
  const sb = stakeBar(u.sb, c, "slots", () => {}); u.sb.parentElement.insertAdjacentHTML("afterend", `<button class="cta" id="go">Spin</button>`); const go = $("#go", host); go.disabled = !sb.open;
  go.onclick = async () => { if (c.S.busy) return; lock(c, host, true); u.res.innerHTML = ""; try {
    const r = await instant(c, "slots", sb.get(), {});
    strips.forEach((s, i) => { const n = 14 + i * 4, seq = Array.from({ length: n }, () => ALL[Math.floor(Math.random() * 4)]); seq[n - 1] = SYM[r.outcome.reels[i]]; s.style.transition = "none"; s.style.transform = "translateY(0)"; s.innerHTML = seq.map(x => `<div class="sym">${x}</div>`).join(""); void s.offsetHeight; s.style.transition = `transform ${1.1 + i * .35}s cubic-bezier(.2,.9,.3,1)`; s.style.transform = `translateY(${-(n - 1) * 92}px)`; });
    await c.sleep(1900); await c.refresh(); showResult(c, u.res, { ...kindOf(r), title: r.outcome.combo }); } catch (e) { c.toast(e.message, true); } finally { lock(c, host, false); go.disabled = !sb.open; } };
};
Object.assign(G, { _h: { frame, stakeBar, choice, lock, showResult, instant, kindOf, cardEl, cardOf, dieEl, setDie } });
})();
