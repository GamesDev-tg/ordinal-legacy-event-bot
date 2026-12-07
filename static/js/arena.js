/* Ordinal Arena core: API, router, lobby, wallet, converter, odds. Games live in arena_games.js. */
(() => {
"use strict";
const tg = window.Telegram && Telegram.WebApp;
if (tg) { try { tg.ready(); tg.expand(); tg.setHeaderColor && tg.setHeaderColor("secondary_bg_color"); } catch (e) {} }
const $ = (s, el = document) => el.querySelector(s);
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmt = n => { n = Number(n) || 0; return Math.abs(n - Math.round(n)) < 0.005 ? Math.round(n).toLocaleString("en-US") : n.toLocaleString("en-US", { maximumFractionDigits: 2 }); };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const ICON = { pearls: "🔮", tickets: "🎟", enchants: "✨" };
let store = {}; try { store = localStorage; } catch (e) {}
const S = { res: store.ol_res || "pearls", wallet: null, table: null, stake: Number(store.ol_stake) || 0, busy: false };

/* ---------- API ---------- */
function authHeaders() {
  const h = { "Content-Type": "application/json" };
  if (tg && tg.initData) h.Authorization = tg.initData;
  else { const id = new URLSearchParams(location.search).get("tg_id") || "900000001"; h.Authorization = "dev_user_" + id; h["x-telegram-id"] = id; }
  return h;
}
async function api(path, opt = {}) {
  const r = await fetch("/api/bet" + path, { ...opt, headers: { ...authHeaders(), ...(opt.headers || {}) } });
  let d = {}; try { d = await r.json(); } catch (e) {}
  if (!r.ok) { const e = new Error(typeof d.detail === "string" ? d.detail : (d.detail && d.detail[0] && d.detail[0].msg) || "Something went wrong"); e.status = r.status; throw e; }
  return d;
}
const post = (p, b) => api(p, { method: "POST", body: JSON.stringify(b || {}) });
const rid = () => (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : String(Date.now()) + Math.random();

/* ---------- feedback ---------- */
let tt; function toast(msg, bad) { const t = $("#toast"); t.textContent = msg; t.className = "toast show" + (bad ? " bad" : ""); clearTimeout(tt); tt = setTimeout(() => t.className = "toast", 3200); if (bad) haptic("error"); }
function haptic(kind) { try { const h = tg && tg.HapticFeedback; if (!h) return; if (kind === "win") h.notificationOccurred("success"); else if (kind === "error") h.notificationOccurred("error"); else h.impactOccurred(kind || "light"); } catch (e) {} }
function modal(html) { $("#sheet").innerHTML = html; $("#modal").hidden = false; }
function closeModal() { $("#modal").hidden = true; }
$("#modal").addEventListener("click", e => { if (e.target.id === "modal") closeModal(); });

/* ---------- wallet / table ---------- */
async function refresh() {
  try {
    const [w, t] = await Promise.all([api("/wallet"), api("/table?resource=" + S.res)]);
    S.wallet = w.wallet; S.table = t; renderTop();
  } catch (e) { banner(e.message, true); throw e; }
}
function renderTop() {
  const w = S.wallet || {};
  $("#who").textContent = w.first_name || "Player"; $("#avatar").textContent = (w.first_name || "P").trim().charAt(0).toUpperCase();
  $("#whoSub").textContent = w.username ? "@" + w.username : "Ordinal Arena";
  $("#bPearls").textContent = fmt(w.pearls_balance); $("#bTickets").textContent = fmt(w.tickets_balance); $("#bEnch").textContent = fmt(w.enchants_balance || 0);
  document.querySelectorAll(".pill[data-res]").forEach(p => p.classList.toggle("on", p.dataset.res === S.res));
  const lv = S.table && S.table.level;
  if (lv === "closed") banner("🏦 House tables are closed while the vault rebalances. PvP duels in the bot stay open.", true);
  else if (lv === "caution" || lv === "protect") banner("🛡 Table limits are lower for a little while after a big run. Everything still works.");
  else banner("");
}
function banner(msg, bad) { const b = $("#banner"); if (!msg) { b.hidden = true; return; } b.hidden = false; b.className = "banner" + (bad ? " bad" : ""); b.textContent = msg; }
document.querySelectorAll(".pill[data-res]").forEach(p => p.addEventListener("click", async () => { S.res = p.dataset.res; try { store.ol_res = S.res; } catch (e) {} haptic("light"); S.stake = 0; await refresh().catch(() => {}); route(); }));

/* ---------- games registry ---------- */
const GAMES = {
  blackjack: { name: "Blackjack", ic: "🃏", rtp: "93.5%", tag: "Beat the dealer to 21", group: "table", feature: true },
  roulette: { name: "Roulette", ic: "🎡", rtp: "92.4%", tag: "Pick colours, numbers, dozens", group: "table", feature: true },
  dice: { name: "Dice", ic: "🎲", rtp: "95%", tag: "High, low, odd or even", group: "quick" },
  coinflip: { name: "Coinflip", ic: "🪙", rtp: "90%", tag: "Heads or tails", group: "quick" },
  crash: { name: "Crash", ic: "🚀", rtp: "90%", tag: "Pick your exit", group: "quick" },
  wheel: { name: "Risk Wheel", ic: "🎡", rtp: "90%", tag: "Spin for up to 1.9×", group: "quick" },
  slots: { name: "Slots", ic: "🎰", rtp: "80%", tag: "Match the symbols", group: "quick" },
  rps: { name: "Rock Paper Scissors", ic: "✊", rtp: "90%", tag: "Tie refunds your stake", group: "quick" },
  "7up": { name: "7 Up / Down", ic: "🎯", rtp: "79%", tag: "Two dice, over or under 7", group: "quick" },
  dart: { name: "Dart", ic: "🏹", rtp: "82%", tag: "Bullseye pays 2.5×", group: "quick" },
  mines: { name: "Mines", ic: "💣", rtp: "90%", tag: "Choose mines, cash out any time", group: "skill" },
  towers: { name: "Towers", ic: "🗼", rtp: "90%", tag: "Climb 1 to 6 floors", group: "skill" },
  hilo: { name: "Hi-Lo", ic: "🃏", rtp: "91%", tag: "Higher or lower, cash out", group: "skill" },
};
const G = window.ArenaGames = window.ArenaGames || {};   // filled by arena_games.js (loaded first)
const ctx = window.ArenaCtx = { S, api, post, rid, esc, fmt, sleep, toast, haptic, refresh, ICON, $, GAMES, modal, closeModal };

/* ---------- views ---------- */
const view = () => $("#view");
const VIEWS = {};
VIEWS.lobby = () => {
  const by = g => Object.entries(GAMES).filter(([, v]) => v.group === g);
  const card = ([id, g]) => {
    const t = S.table && S.table.games && S.table.games[id]; const closed = t && !t.open;
    return `<button class="gcard${g.feature ? " feature" : ""}${closed ? " closed" : ""}" data-g="${id}"><span class="ic">${g.ic}</span><div><b>${esc(g.name)}</b><small>${esc(closed ? "Needs a bigger house bankroll right now" : g.tag)}</small></div><span class="rtp">RTP ${g.rtp}</span></button>`;
  };
  view().innerHTML = `<h2>Table games</h2><div class="grid">${by("table").map(card).join("")}</div><h2>Quick games</h2><div class="grid">${by("quick").map(card).join("")}</div><h2>Strategy</h2><div class="grid">${by("skill").map(card).join("")}</div>
  <p class="hint" style="text-align:center;margin:18px 0 4px">Every result is decided by the server's secure random generator.<br>See <a href="#odds" style="color:var(--accent)">true odds</a> for every game.</p>`;
  view().querySelectorAll("[data-g]").forEach(b => b.addEventListener("click", () => { haptic("light"); location.hash = "#g/" + b.dataset.g; }));
};
function openGame(id) {
  const g = GAMES[id], impl = G[id];
  if (!impl) { view().innerHTML = `<p class="hint">This game is coming soon.</p>`; return; }
  view().innerHTML = `<div class="back"><button id="bk" aria-label="Back">‹</button><h1>${g.ic} ${esc(g.name)}</h1><span class="chip">RTP ${g.rtp}</span></div><div id="gs"></div>`;
  $("#bk").addEventListener("click", () => { location.hash = "#lobby"; });
  impl($("#gs"), ctx);
}
VIEWS.convert = async () => {
  const rates = { pearls: 80, tickets: 40 }; const w = S.wallet || {};
  view().innerHTML = `<h2>Enchant converter</h2><div class="panel"><b>✨ Turn resources into enchants</b><p class="hint" style="margin:6px 0 0">🔮 80 pearls = 1 ✨ · 🎟 40 tickets = 1 ✨<br><b>One way only.</b> Enchants cannot be turned back.</p></div>
  <div class="panel"><div class="seg" id="cres"><button data-r="pearls" class="${S.res === "pearls" ? "on" : ""}">🔮 Pearls<small>${fmt(w.pearls_balance)}</small></button><button data-r="tickets" class="${S.res === "tickets" ? "on" : ""}">🎟 Tickets<small>${fmt(w.tickets_balance)}</small></button></div>
  <div style="margin-top:12px"><input class="input" id="camt" type="number" inputmode="numeric" placeholder="Amount to convert"></div>
  <div class="row" style="margin-top:8px"><button class="chip" data-p="25">25%</button><button class="chip" data-p="50">50%</button><button class="chip" data-p="100">All</button></div>
  <div class="panel" style="background:var(--bg)" id="cprev"><span class="hint">Enter an amount to preview</span></div><button class="cta" id="cgo" disabled>Convert</button></div>
  <div class="panel"><div class="kv"><span>Your enchants</span><b>✨ ${fmt(w.enchants_balance || 0)}</b></div></div>`;
  let res = S.res; const amt = $("#camt"), prev = $("#cprev"), go = $("#cgo");
  const bal = () => Number((S.wallet || {})[res + "_balance"] || 0);
  const upd = () => { const a = Number(amt.value) || 0, n = Math.floor(a / rates[res]), cost = n * rates[res]; go.disabled = n < 1 || cost > bal();
    prev.innerHTML = n < 1 ? `<span class="hint">You need at least ${rates[res]} ${ICON[res]} for 1 ✨</span>` : `<b>${fmt(cost)} ${ICON[res]} → ${fmt(n)} ✨</b>${a - cost > 0 ? `<div class="hint">${fmt(a - cost)} stays in your wallet</div>` : ""}${cost > bal() ? `<div class="neg">Not enough ${res}</div>` : ""}`; };
  amt.addEventListener("input", upd);
  $("#cres").querySelectorAll("button").forEach(b => b.addEventListener("click", () => { res = b.dataset.r; $("#cres").querySelectorAll("button").forEach(x => x.classList.toggle("on", x === b)); upd(); }));
  view().querySelectorAll("[data-p]").forEach(b => b.addEventListener("click", () => { amt.value = Math.floor(bal() * Number(b.dataset.p) / 100 / rates[res]) * rates[res]; upd(); }));
  go.addEventListener("click", () => {
    const a = Number(amt.value), n = Math.floor(a / rates[res]), cost = n * rates[res];
    modal(`<h3>Confirm conversion</h3><p>${fmt(cost)} ${ICON[res]} becomes <b>${fmt(n)} ✨</b>.</p><p class="hint">⚠️ This cannot be undone. Enchants cannot be converted back to ${res}.</p><button class="cta" id="cok">Yes, convert</button><button class="cta alt" id="cno">Cancel</button>`);
    $("#cno").onclick = closeModal;
    $("#cok").onclick = async () => { $("#cok").disabled = true; try { const r = await post("/convert", { resource_type: res, amount: cost }); closeModal(); haptic("win"); toast(r.message); await refresh(); VIEWS.convert(); } catch (e) { closeModal(); toast(e.message, true); } };
  });
};
VIEWS.odds = async () => {
  view().innerHTML = `<h2>True odds</h2><div class="skel"></div>`;
  try {
    const d = await api("/odds");
    view().innerHTML = `<h2>True odds</h2><p class="hint" style="margin:0 2px 10px">${esc(d.disclaimer)}</p>` + d.games.map(g => {
      const rtp = parseFloat(String(g.rtp)); return `<div class="oddscard"><b><span>${esc(g.name)}</span><span style="color:var(--good)">RTP ${esc(g.rtp)}${typeof g.rtp === "number" ? "%" : ""}</span></b><div class="bar"><i style="width:${isNaN(rtp) ? 0 : Math.min(100, rtp)}%"></i></div><div class="hint">Win chance: ${esc(g.win_chance)}${typeof g.win_chance === "number" ? "%" : ""} · Pays: ${esc(g.payout)}${typeof g.payout === "number" ? "×" : ""}</div><div class="hint" style="margin-top:4px">${esc(g.note)}</div></div>`; }).join("");
  } catch (e) { view().innerHTML = `<p class="neg">${esc(e.message)}</p>`; }
};
VIEWS.me = async () => {
  const w = S.wallet || {}; const cfg = await api("/config").catch(() => ({}));
  view().innerHTML = `<h2>My wallet</h2><div class="panel">
   <div class="kv"><span>🔮 Pearls</span><b>${fmt(w.pearls_balance)}${w.pearls_locked ? ` <span class="hint">(+${fmt(w.pearls_locked)} in play)</span>` : ""}</b></div>
   <div class="kv"><span>🎟 Tickets</span><b>${fmt(w.tickets_balance)}${w.tickets_locked ? ` <span class="hint">(+${fmt(w.tickets_locked)} in play)</span>` : ""}</b></div>
   <div class="kv"><span>✨ Enchants</span><b>${fmt(w.enchants_balance || 0)}</b></div></div>
  <h2>Deposit</h2><div class="panel"><p style="margin:0 0 8px">Send pearls or tickets to <b>${esc(w.deposit_account_username || cfg.deposit_account_username || "")}</b> (ID <code>${esc(w.deposit_account_id || cfg.deposit_account_id || "")}</code>), then tell us how much:</p>
   <div class="seg" id="dres"><button data-r="pearls" class="on">🔮 Pearls</button><button data-r="tickets">🎟 Tickets</button></div>
   <input class="input" id="damt" type="number" inputmode="numeric" placeholder="Amount you sent" style="margin-top:8px"><input class="input" id="dnote" placeholder="Note or transaction proof (optional)" style="margin-top:8px">
   <button class="cta" id="dgo">I sent it</button><p class="hint" style="margin:8px 0 0">Deposits are credited after an admin checks the receipt.</p></div>
  <h2>Play responsibly</h2><div class="panel"><div class="kv"><span>Daily winning limit (house games)</span><b>${fmt((S.table || {}).win_cap || 0)} ${ICON[S.res]}</b></div><p class="hint" style="margin:2px 0 8px">This keeps the vault safe for everyone. It resets within 24h and does not apply to PvP duels.</p><div class="kv"><span>Daily loss limit</span><span class="hint" id="lim">…</span></div>
   <div class="row" style="margin-top:8px"><input class="input" id="limv" type="number" placeholder="Limit (0 = none)"><button class="cta alt" id="lims" style="margin:0">Save</button></div>
   <div class="row" style="margin-top:8px"><button class="cta alt" id="brk" style="margin:0">Take a 24h break</button></div></div>
  <h2>Recent activity</h2><div class="panel"><div class="hist" id="hist"><div class="skel" style="height:50px"></div></div></div>`;
  let dres = "pearls"; $("#dres").querySelectorAll("button").forEach(b => b.onclick = () => { dres = b.dataset.r; $("#dres").querySelectorAll("button").forEach(x => x.classList.toggle("on", x === b)); });
  $("#dgo").onclick = async () => { try { const r = await post("/deposit", { resource_type: dres, amount: Number($("#damt").value), tx_note: $("#dnote").value }); toast(r.message ? "Claim sent. An admin will verify it." : "Claim sent"); haptic("win"); } catch (e) { toast(e.message, true); } };
  api("/limits").then(l => { $("#lim").textContent = l.daily_loss_pearls ? fmt(l.daily_loss_pearls) + " 🔮" : "none"; }).catch(() => {});
  $("#lims").onclick = async () => { try { const r = await post("/limits", { resource_type: S.res, daily_loss: Number($("#limv").value || 0) }); toast(r.message); } catch (e) { toast(e.message, true); } };
  $("#brk").onclick = () => { modal(`<h3>Take a break?</h3><p class="hint">You will not be able to bet for 24 hours. This cannot be undone early.</p><button class="cta" id="bok">Pause my betting</button><button class="cta alt" id="bno">Cancel</button>`); $("#bno").onclick = closeModal; $("#bok").onclick = async () => { try { const r = await post("/limits", { resource_type: S.res, exclude_days: 1 }); closeModal(); toast(r.message); } catch (e) { closeModal(); toast(e.message, true); } }; };
  api("/history?limit=15").then(h => { $("#hist").innerHTML = (h.history || []).length ? h.history.map(r => `<div class="hrow"><span>${esc(String(r.type).replace(/_/g, " "))}<br><span class="hint">${esc(String(r.match_id || ""))}</span></span><b class="${r.amount > 0 ? "pos" : "neg"}">${r.amount > 0 ? "+" : ""}${fmt(r.amount)} ${ICON[r.resource] || ""}</b></div>`).join("") : `<span class="hint">No bets yet. Pick a game!</span>`; }).catch(() => { $("#hist").innerHTML = ""; });
};

/* ---------- router ---------- */
function setTab(t) { document.querySelectorAll("#tabs a").forEach(a => a.classList.toggle("on", a.dataset.tab === t)); }
function route() {
  let h = (location.hash || "#lobby").slice(1) || "lobby"; if (GAMES[h]) h = "g/" + h;
  const [a, b] = h.split("/");
  setTab(a === "g" ? "lobby" : a); window.scrollTo(0, 0);
  if (tg && tg.BackButton) { if (a === "g") tg.BackButton.show(); else tg.BackButton.hide(); }
  if (a === "g" && GAMES[b]) openGame(b); else (VIEWS[a] || VIEWS.lobby)();
}
if (tg && tg.BackButton) tg.BackButton.onClick(() => { location.hash = "#lobby"; });
window.addEventListener("hashchange", route);
ctx.route = route;
(async function boot() { view().innerHTML = `<div class="skel"></div><div class="skel" style="margin-top:10px"></div>`; try { await refresh(); } catch (e) {} route(); })();
})();
