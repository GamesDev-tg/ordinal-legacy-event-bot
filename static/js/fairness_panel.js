/* Fair Play panel: true odds, my bet history, and player-set limits.
   Add AFTER betting_app.js:  <script src="/static/js/fairness_panel.js"></script>
   Uses textContent only (no innerHTML) so server text can never inject markup. */
(function () {
  "use strict";
  function el(tag, props, kids) {
    var n = document.createElement(tag);
    Object.keys(props || {}).forEach(function (k) {
      if (k === "text") n.textContent = props[k]; else if (k === "style") n.style.cssText = props[k]; else n[k] = props[k];
    });
    (kids || []).forEach(function (c) { n.appendChild(c); });
    return n;
  }
  function hdrs() { return (window.BetApp && window.BetApp.headers) ? window.BetApp.headers() : { "Content-Type": "application/json" }; }
  async function api(path, opts) {
    var r = await fetch("/api/bet" + path, Object.assign({ headers: hdrs() }, opts || {}));
    var d = await r.json().catch(function () { return {}; });
    if (!r.ok) throw new Error(d.detail || "Request failed");
    return d;
  }
  var css = "#fp-btn{position:fixed;right:14px;bottom:calc(14px + env(safe-area-inset-bottom,0px));z-index:9998;border:0;border-radius:22px;padding:10px 14px;background:#2b6cb0;color:#fff;font:600 14px system-ui,sans-serif;box-shadow:0 2px 8px rgba(0,0,0,.35)}" +
    "#fp-wrap{position:fixed;inset:0;z-index:9999;background:rgba(0,0,0,.6);display:none;align-items:flex-end;justify-content:center}" +
    "#fp-wrap.open{display:flex}#fp-box{background:#14181f;color:#e8ecf2;width:min(560px,100%);max-height:88%;overflow:auto;border-radius:16px 16px 0 0;padding:14px;font:14px/1.45 system-ui,sans-serif}" +
    "#fp-box h3{margin:0 0 8px;font-size:17px}.fp-tabs{display:flex;gap:6px;margin-bottom:10px}.fp-tabs button{flex:1;padding:8px;border:0;border-radius:8px;background:#232a35;color:#e8ecf2;font:600 13px system-ui}" +
    ".fp-tabs button.on{background:#2b6cb0}.fp-card{background:#1c222c;border-radius:10px;padding:9px 10px;margin-bottom:7px}.fp-card b{display:block}" +
    ".fp-sub{color:#9aa7b8;font-size:12.5px}.fp-row{display:flex;gap:8px;margin:6px 0}.fp-row input,.fp-row select{flex:1;padding:8px;border-radius:8px;border:1px solid #3a4454;background:#0f1319;color:#e8ecf2}" +
    ".fp-act{padding:9px 12px;border:0;border-radius:8px;background:#2b6cb0;color:#fff;font-weight:600}.fp-warn{background:#8a3b12}.fp-msg{margin-top:6px;color:#9ad1a5}.fp-err{color:#f1a1a1}";
  document.head.appendChild(el("style", { text: css }));

  var body = el("div", {});
  var tabs = el("div", { className: "fp-tabs" });
  var box = el("div", { id: "fp-box" }, [el("h3", { text: "Fair Play" }), tabs, body]);
  var wrap = el("div", { id: "fp-wrap" }, [box]);
  wrap.addEventListener("click", function (e) { if (e.target === wrap) wrap.classList.remove("open"); });
  var btn = el("button", { id: "fp-btn", text: "Fair play" });
  btn.addEventListener("click", function () { wrap.classList.add("open"); show("odds"); });

  var names = { odds: "True odds", history: "My bets", limits: "My limits" };
  Object.keys(names).forEach(function (k) {
    var b = el("button", { text: names[k] }); b.dataset.k = k; b.addEventListener("click", function () { show(k); }); tabs.appendChild(b);
  });
  function clear() { while (body.firstChild) body.removeChild(body.firstChild); }
  function msg(t, bad) { body.appendChild(el("div", { className: bad ? "fp-err" : "fp-msg", text: t })); }

  async function show(k) {
    Array.prototype.forEach.call(tabs.children, function (b) { b.classList.toggle("on", b.dataset.k === k); });
    clear(); body.appendChild(el("div", { className: "fp-sub", text: "Loading..." }));
    try {
      if (k === "odds") {
        var d = await api("/odds"); clear();
        body.appendChild(el("div", { className: "fp-sub", text: d.disclaimer, style: "margin-bottom:8px" }));
        d.games.forEach(function (g) {
          body.appendChild(el("div", { className: "fp-card" }, [
            el("b", { text: g.name }),
            el("span", { text: "Win chance: " + g.win_chance + (typeof g.win_chance === "number" ? "%" : "%") + "  |  Pays: " + g.payout + (typeof g.payout === "number" ? "x" : "") }),
            el("div", { text: "Average return (RTP): " + g.rtp + "%" }),
            el("div", { className: "fp-sub", text: g.note })]));
        });
      } else if (k === "history") {
        var h = await api("/history?limit=40"); clear();
        if (!h.history.length) { msg("No bets yet."); return; }
        h.history.forEach(function (r) {
          var sign = r.amount > 0 ? "+" : "";
          body.appendChild(el("div", { className: "fp-card" }, [
            el("b", { text: r.type.replace(/_/g, " ") + "  " + sign + r.amount + " " + r.resource }),
            el("div", { className: "fp-sub", text: "Match " + r.match_id + "  |  Balance " + r.balance_after + "  |  " + r.at })]));
        });
        body.appendChild(el("div", { className: "fp-sub", text: "Found a problem? Send the Match ID to support." }));
      } else {
        var l = await api("/limits"); clear();
        body.appendChild(el("div", { className: "fp-card" }, [
          el("b", { text: "Daily loss limit" }),
          el("div", { className: "fp-sub", text: "Pearls: " + (l.daily_loss_pearls || "none") + "  |  Tickets: " + (l.daily_loss_tickets || "none") }),
          el("div", { className: "fp-sub", text: "Lowering a limit is instant. Raising or removing one takes 24 hours." })]));
        var res = el("select", {}, [el("option", { value: "pearls", text: "Pearls" }), el("option", { value: "tickets", text: "Tickets" })]);
        var amt = el("input", { type: "number", min: "0", placeholder: "Daily loss limit (0 = none)" });
        var save = el("button", { className: "fp-act", text: "Save limit" });
        save.addEventListener("click", async function () {
          try { var r = await api("/limits", { method: "POST", body: JSON.stringify({ resource_type: res.value, daily_loss: Number(amt.value || 0) }) }); show("limits"); setTimeout(function () { msg(r.message); }, 250); }
          catch (e) { msg(e.message, true); }
        });
        body.appendChild(el("div", { className: "fp-row" }, [res, amt])); body.appendChild(save);
        body.appendChild(el("h3", { text: "Take a break", style: "margin-top:16px" }));
        var days = el("select", {}, [1, 7, 30].map(function (n) { return el("option", { value: String(n), text: n + (n === 1 ? " day" : " days") }); }));
        var ex = el("button", { className: "fp-act fp-warn", text: "Pause my betting" });
        ex.addEventListener("click", async function () {
          if (!confirm("You will not be able to bet until the break ends. Continue?")) return;
          try { var r = await api("/limits", { method: "POST", body: JSON.stringify({ resource_type: "pearls", exclude_days: Number(days.value) }) }); msg(r.message); }
          catch (e) { msg(e.message, true); }
        });
        body.appendChild(el("div", { className: "fp-row" }, [days, ex]));
        if (l.excluded_until) msg("Break active until " + new Date(l.excluded_until * 1000).toLocaleString());
      }
    } catch (e) { clear(); msg(e.message, true); }
  }
  function mount() { document.body.appendChild(btn); document.body.appendChild(wrap); }
  if (document.body) mount(); else document.addEventListener("DOMContentLoaded", mount);
})();
