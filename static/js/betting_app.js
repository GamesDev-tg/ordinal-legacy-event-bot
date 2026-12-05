/**
 * Ordinal Legacy — Resource Betting & PvP Arena Frontend Controller
 * Supports 🔮 Pearls & 🎟 Tickets across 10 server-verified games (PvP 1.80x & Bot 1.90x).
 */

window.BetApp = {
    authHeader: "",
    currentUserId: null,
    wallet: null,
    config: null,
    selectedResource: "pearls", // 'pearls' or 'tickets'
    selectedMode: "bot",        // 'bot' or 'pvp'
    stake: 100,
    activeMatchId: null,
    activeGameType: null,
    activeMatchPoll: null,
    tickerPoll: null,
    botStatefulMatch: null,

    async init() {
        await this.authenticate();
        await this.loadConfig();
        await this.refreshWallet();
        await this.refreshLobbies();
        await this.refreshLeaderboard();
        this.renderGamesGrid();
        this.updateWagerPreview();

        // Check if user opened a shared PvP match link (?match=PVP-...)
        const params = new URLSearchParams(window.location.search);
        const matchParam = params.get("match");
        if (matchParam) {
            this.openOrJoinMatchFromLink(matchParam);
        }

        if (this.tickerPoll) clearInterval(this.tickerPoll);
        this.tickerPoll = setInterval(() => this.refreshLobbies(), 6000);

        if (this.walletPoll) clearInterval(this.walletPoll);
        this.walletPoll = setInterval(() => {
            const onVault = document.getElementById("tab-vault")?.style.display !== "none";
            const hasPending = (this.wallet?.deposits || []).some(d => d.status === "pending");
            if (onVault || hasPending) {
                this.refreshWallet();
            }
        }, 5000);
    },

    async authenticate() {
        const tg = window.Telegram?.WebApp;
        if (tg) {
            try {
                tg.ready();
                tg.expand();
            } catch (e) {}
        }

        const initData = tg?.initData || "";
        if (initData) {
            try {
                const resp = await fetch("/api/auth/telegram", {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({ init_data: initData })
                });
                const data = await resp.json();
                if (resp.ok && data.success) {
                    this.authHeader = initData;
                    this.currentUserId = data.user.telegram_id;
                    return;
                }
            } catch (e) {}
        }

        // Check stored guest session
        let guestId = localStorage.getItem("ord_bet_guest_id");
        if (!guestId) {
            this.showWelcomeModal();
            // Auto-initialize sandbox guest state in background so controls never crash
            guestId = String(900000000 + Math.floor(Math.random() * 89999999));
            localStorage.setItem("ord_bet_guest_id", guestId);
        }
        this.currentUserId = parseInt(guestId, 10);
        this.authHeader = `dev_user_${guestId}`;
    },

    showWelcomeModal() {
        const m = document.getElementById("welcome-modal");
        if (m) m.classList.add("active");
    },

    closeWelcomeModal() {
        const m = document.getElementById("welcome-modal");
        if (m) m.classList.remove("active");
    },

    async startGuestMode() {
        let guestId = localStorage.getItem("ord_bet_guest_id");
        if (!guestId) {
            guestId = String(900000000 + Math.floor(Math.random() * 89999999));
            localStorage.setItem("ord_bet_guest_id", guestId);
        }
        this.currentUserId = parseInt(guestId, 10);
        this.authHeader = `dev_user_${guestId}`;
        this.closeWelcomeModal();
        await this.refreshWallet();
    },

    headers() {
        return {
            "Content-Type": "application/json",
            "Authorization": this.authHeader || `dev_user_${this.currentUserId || 900000001}`,
            "x-telegram-id": String(this.currentUserId || 900000001)
        };
    },

    async loadConfig() {
        try {
            const resp = await fetch("/api/bet/config");
            if (resp.ok) {
                this.config = await resp.json();
            }
        } catch (e) {}
    },

    async refreshWallet() {
        if (!this.currentUserId) return;
        try {
            const resp = await fetch("/api/bet/wallet", { headers: this.headers() });
            if (!resp.ok) return;
            const data = await resp.json();
            if (data.success && data.wallet) {
                this.wallet = data.wallet;
                this.renderWalletUI();
            }
        } catch (e) {}
    },

    renderWalletUI() {
        const w = this.wallet;
        if (!w) return;
        const pEl = document.getElementById("hdr-pearls");
        const tEl = document.getElementById("hdr-tickets");
        if (pEl) pEl.innerText = this.fmt(w.pearls_balance);
        if (tEl) tEl.innerText = this.fmt(w.tickets_balance);

        const demoStrip = document.getElementById("demo-strip");
        if (demoStrip) {
            demoStrip.style.display = w.is_demo ? "flex" : "none";
        }

        // Vault tab values
        const vp = document.getElementById("vault-pearls-bal");
        const vt = document.getElementById("vault-tickets-bal");
        const vpl = document.getElementById("vault-pearls-locked");
        const vtl = document.getElementById("vault-tickets-locked");
        if (vp) vp.innerText = `${this.fmt(w.pearls_balance)} 🔮`;
        if (vt) vt.innerText = `${this.fmt(w.tickets_balance)} 🎟`;
        if (vpl) vpl.innerText = `${this.fmt(w.pearls_locked)} locked`;
        if (vtl) vtl.innerText = `${this.fmt(w.tickets_locked)} locked`;

        // Dynamic Withdrawal Status (Paused vs Open via /setwithdraw)
        const wTitle = document.getElementById("withdraw-status-title");
        const wBadge = document.getElementById("withdraw-status-badge");
        const wDesc = document.getElementById("withdraw-status-desc");
        const wBtn = document.getElementById("withdraw-action-btn");
        if (wTitle && wBadge && wDesc && wBtn) {
            if (w.withdrawals_paused) {
                wTitle.innerText = "⏸️ Withdrawals Temporarily Paused";
                wBadge.innerText = "PAUSED";
                wBadge.style.color = "#FDE68A";
                wDesc.innerText = "Withdrawals are paused temporarily while liquidity pools scale. Deposits and live betting remain active, and all winnings are permanently recorded in your ledger.";
                wBtn.innerText = "⏸️ Withdrawals Paused (Info)";
            } else {
                wTitle.innerText = "🟢 Withdrawals Active";
                wBadge.innerText = "OPEN";
                wBadge.style.color = "#6EE7B7";
                wDesc.innerText = "Withdrawals are currently OPEN! Tap below or contact @OrdinaL_Finance to settle your Vault balance.";
                wBtn.innerText = "💸 Request Withdrawal";
            }
        }

        // Deposit requests history
        const depList = document.getElementById("deposit-history-list");
        if (depList) {
            if (!w.deposits || w.deposits.length === 0) {
                depList.innerHTML = `<div style="font-size:0.76rem; color:#64748B;">No deposit claims submitted yet.</div>`;
            } else {
                depList.innerHTML = w.deposits.map(d => {
                    const badge = d.status === "credited"
                        ? `<span style="color:#10B981;">✅ CREDITED</span>`
                        : (d.status === "rejected" ? `<span style="color:#EF4444;">❌ REJECTED</span>` : `<span style="color:#F59E0B;">⏳ PENDING</span>`);
                    const icon = d.resource_type === "pearls" ? "🔮" : "🎟";
                    return `
                        <div style="display:flex; justify-content:space-between; align-items:center; padding:8px 0; border-bottom:1px solid rgba(148,163,184,0.12); font-size:0.78rem;">
                            <div>
                                <div style="font-weight:700;">${d.id} • ${icon} ${this.fmt(d.amount)}</div>
                                <div style="font-size:0.7rem; color:#64748B;">${d.tx_note || "No ref note"}</div>
                            </div>
                            <div style="font-weight:800;">${badge}</div>
                        </div>`;
                }).join("");
            }
        }

        // Ledger history
        const ledList = document.getElementById("wallet-ledger-list");
        if (ledList) {
            if (!w.ledger || w.ledger.length === 0) {
                ledList.innerHTML = `<div style="font-size:0.76rem; color:#64748B;">No betting transactions yet.</div>`;
            } else {
                ledList.innerHTML = w.ledger.slice(0, 12).map(l => {
                    const icon = l.resource_type === "pearls" ? "🔮" : "🎟";
                    const pos = l.amount > 0;
                    return `
                        <div style="display:flex; justify-content:space-between; padding:6px 0; border-bottom:1px solid rgba(148,163,184,0.1); font-size:0.75rem;">
                            <div>
                                <div style="font-weight:700; color:#E2E8F0;">${l.note || l.tx_type}</div>
                                <div style="font-size:0.68rem; color:#64748B;">${l.tx_type} • Bal: ${this.fmt(l.balance_after)} ${icon}</div>
                            </div>
                            <div style="font-weight:800; color:${pos ? '#10B981' : '#F87171'};">
                                ${pos ? '+' : ''}${this.fmt(l.amount)} ${icon}
                            </div>
                        </div>`;
                }).join("");
            }
        }
    },

    fmt(n) {
        const v = Number(n || 0);
        return Number.isInteger(v) ? String(v) : v.toFixed(2).replace(/\.?0+$/, "");
    },

    selectResource(res) {
        this.selectedResource = res;
        document.getElementById("res-btn-pearls")?.classList.toggle("active-pearl", res === "pearls");
        document.getElementById("res-btn-tickets")?.classList.toggle("active-ticket", res === "tickets");
        this.updateWagerPreview();
    },

    selectMode(mode) {
        this.selectedMode = mode;
        document.getElementById("mode-btn-bot")?.classList.toggle("active-bot", mode === "bot");
        document.getElementById("mode-btn-pvp")?.classList.toggle("active-pvp", mode === "pvp");
        this.renderGamesGrid();
        this.updateWagerPreview();
    },

    setStake(val) {
        const num = parseFloat(val);
        this.stake = isNaN(num) || num <= 0 ? 1 : Math.round(num * 100) / 100;
        const inp = document.getElementById("stake-input");
        if (inp) {
            inp.value = this.stake;
        }
        document.querySelectorAll(".preset-pill").forEach(el => {
            el.classList.toggle("active", parseFloat(el.dataset.val) === this.stake);
        });
        this.updateWagerPreview();
    },

    doubleStake() {
        this.setStake(this.stake * 2);
    },

    halfStake() {
        const minBet = this.selectedResource === "tickets" ? 50 : 100;
        this.setStake(Math.max(minBet, Math.floor(this.stake / 2)));
    },

    updateWagerPreview() {
        const inp = document.getElementById("stake-input");
        if (inp) {
            const v = parseFloat(inp.value);
            if (!isNaN(v) && v > 0) this.stake = Math.round(v * 100) / 100;
        }
        const mult = this.selectedMode === "pvp" ? 1.80 : 1.90;
        const winAmt = this.fmt(this.stake * mult);
        const icon = this.selectedResource === "pearls" ? "🔮" : "🎟";
        const el = document.getElementById("payout-preview-txt");
        if (el) {
            el.innerText = `Win: ${winAmt} ${icon} (${mult.toFixed(2)}x)`;
        }
    },

    switchTab(tabName) {
        document.querySelectorAll(".tab-view").forEach(el => el.style.display = "none");
        const target = document.getElementById(`tab-${tabName}`);
        if (target) target.style.display = "block";
        document.querySelectorAll(".nav-item").forEach(el => {
            el.classList.toggle("active", el.dataset.tab === tabName);
        });
        if (tabName === "duels") this.refreshLobbies();
        if (tabName === "vault") this.refreshWallet();
        if (tabName === "leaders") this.refreshLeaderboard();
    },

    renderGamesGrid() {
        const grid = document.getElementById("games-grid-10");
        if (!grid || !this.config?.games) return;
        const isPvp = this.selectedMode === "pvp";
        const badgeTxt = isPvp ? "1.80x PvP" : "1.90x Bot";
        const btnTxt = isPvp ? "⚔️ CREATE DUEL" : "🤖 BET VS BOT";

        grid.innerHTML = this.config.games.map(g => `
            <div class="bet-game-card" onclick="BetApp.launchGame('${g.id}')">
                <div>
                    <div class="bet-game-top">
                        <span class="bet-game-icon">${g.icon}</span>
                        <span class="bet-mult-badge">${badgeTxt}</span>
                    </div>
                    <div class="bet-game-title" style="margin-top:6px;">${g.name}</div>
                    <div class="bet-game-sub">${isPvp ? g.tagline : g.bot_odds_info}</div>
                </div>
                <button class="bet-play-cta">${btnTxt}</button>
            </div>
        `).join("");
    },

    async refreshLobbies() {
        try {
            const resp = await fetch("/api/bet/lobbies");
            if (!resp.ok) return;
            const data = await resp.json();

            // Ticker feed
            const feedEl = document.getElementById("live-feed-text");
            if (feedEl) {
                if (data.recent_wins && data.recent_wins.length > 0) {
                    const w = data.recent_wins[0];
                    const icon = w.resource_type === "pearls" ? "🔮" : "🎟";
                    feedEl.innerHTML = `<b>${w.winner_name}</b> won <b>${this.fmt(w.payout)} ${icon}</b> in ${w.game_name} (${w.mode.toUpperCase()})!`;
                } else {
                    feedEl.innerText = "Arena Open • Stake 🔮 Pearls or 🎟 Tickets to win up to 1.90x!";
                }
            }

            // Duels badge count
            const badge = document.getElementById("open-duels-badge");
            if (badge) {
                const count = (data.open_challenges || []).length;
                badge.innerText = count > 0 ? `(${count})` : "";
            }

            // Open Challenges list
            const openEl = document.getElementById("open-challenges-list");
            if (openEl) {
                if (!data.open_challenges || data.open_challenges.length === 0) {
                    openEl.innerHTML = `<div style="font-size:0.8rem; color:#64748B; padding:10px 0;">No open PvP bets waiting. Switch to ⚔️ vs Any Player in Bet Arena to host one!</div>`;
                } else {
                    openEl.innerHTML = data.open_challenges.map(c => {
                        const icon = c.resource_type === "pearls" ? "🔮" : "🎟";
                        const gInfo = (this.config?.games || []).find(x => x.id === c.game_type) || { name: c.game_type, icon: "🎮" };
                        const isMine = c.p1_id === this.currentUserId;
                        const potWin = this.fmt(c.stake * 1.80);
                        return `
                            <div class="panel-card" style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
                                <div>
                                    <div style="font-weight:800; font-size:0.88rem;">${gInfo.icon} ${gInfo.name}</div>
                                    <div style="font-size:0.75rem; color:#94A3B8;">Host: <b>${c.p1_name}</b> • Stake: <b>${this.fmt(c.stake)} ${icon}</b></div>
                                    <div style="font-size:0.72rem; color:#10B981;">Winner Takes: <b>${potWin} ${icon} (1.80x)</b></div>
                                </div>
                                ${isMine
                                    ? `<div style="display:flex; flex-direction:column; gap:5px;">
                                         <button class="btn-secondary" style="font-size:0.72rem; padding:6px 10px;" onclick="BetApp.shareDuelLink('${c.id}')">📲 Invite</button>
                                         <button class="btn-danger" style="font-size:0.72rem;" onclick="BetApp.cancelPvp('${c.id}')">Cancel</button>
                                       </div>`
                                    : `<button class="btn-green" style="padding:8px 12px; font-size:0.78rem;" onclick="BetApp.promptJoinPvp('${c.id}', '${c.game_type}', ${c.stake}, '${c.resource_type}')">⚔️ BET ${this.fmt(c.stake)} ${icon}</button>`
                                }
                            </div>`;
                    }).join("");
                }
            }

            // Active live matches
            const activeEl = document.getElementById("active-duels-list");
            if (activeEl) {
                if (!data.live_duels || data.live_duels.length === 0) {
                    activeEl.innerHTML = `<div style="font-size:0.78rem; color:#64748B;">No live multi-turn duels running right now.</div>`;
                } else {
                    activeEl.innerHTML = data.live_duels.map(a => {
                        const icon = a.resource_type === "pearls" ? "🔮" : "🎟";
                        return `
                            <div class="panel-card" style="display:flex; justify-content:space-between; align-items:center;">
                                <div style="font-size:0.8rem;">
                                    <div style="font-weight:800;">🔴 ${a.p1_name} vs ${a.p2_name}</div>
                                    <div style="color:#94A3B8; font-size:0.72rem;">${a.game_type} • Pot: ${this.fmt(a.stake * 1.8)} ${icon}</div>
                                </div>
                                <button class="btn-secondary" onclick="BetApp.openLiveMatchRoom('${a.id}')">👁️ OPEN</button>
                            </div>`;
                    }).join("");
                }
            }
        } catch (e) {}
    },

    async refreshLeaderboard() {
        try {
            const resp = await fetch("/api/bet/leaderboard");
            if (!resp.ok) return;
            const data = await resp.json();
            const pBox = document.getElementById("top-pearls-list");
            const tBox = document.getElementById("top-tickets-list");
            if (pBox) {
                pBox.innerHTML = (!data.top_pearls || data.top_pearls.length === 0)
                    ? `<div style="font-size:0.78rem; color:#64748B;">No Pearls winners ranked yet. Be the first!</div>`
                    : data.top_pearls.map((u, i) => `
                        <div style="display:flex; justify-content:space-between; padding:7px 0; border-bottom:1px solid rgba(148,163,184,0.12); font-size:0.82rem;">
                            <span><b>#${i + 1}</b> ${u.first_name || 'Player'}</span>
                            <span style="color:#E9D5FF; font-weight:800;">${this.fmt(u.won)} 🔮</span>
                        </div>`).join("");
            }
            if (tBox) {
                tBox.innerHTML = (!data.top_tickets || data.top_tickets.length === 0)
                    ? `<div style="font-size:0.78rem; color:#64748B;">No Tickets winners ranked yet. Be the first!</div>`
                    : data.top_tickets.map((u, i) => `
                        <div style="display:flex; justify-content:space-between; padding:7px 0; border-bottom:1px solid rgba(148,163,184,0.12); font-size:0.82rem;">
                            <span><b>#${i + 1}</b> ${u.first_name || 'Player'}</span>
                            <span style="color:#FEF08A; font-weight:800;">${this.fmt(u.won)} 🎟</span>
                        </div>`).join("");
            }
        } catch (e) {}
    },

    // -----------------------------------------------------------------------
    // Vault Deposit & Withdraw Handling
    // -----------------------------------------------------------------------
    copyDepositId() {
        const idStr = "8687313323";
        navigator.clipboard?.writeText(idStr).catch(() => {});
        alert(`📋 Deposit Account ID copied: ${idStr} (@OrdinaL_Finance)`);
    },

    async submitDeposit() {
        const res = document.getElementById("dep-resource").value;
        const amt = parseFloat(document.getElementById("dep-amount").value);
        const note = document.getElementById("dep-note").value.trim();

        if (isNaN(amt) || amt <= 0) {
            alert("Enter a valid resource amount greater than 0.");
            return;
        }
        try {
            const resp = await fetch("/api/bet/deposit", {
                method: "POST",
                headers: this.headers(),
                body: JSON.stringify({ resource_type: res, amount: amt, tx_note: note })
            });
            const data = await resp.json();
            if (!resp.ok) {
                alert(data.detail || "Deposit submission failed.");
                return;
            }
            document.getElementById("dep-amount").value = "";
            document.getElementById("dep-note").value = "";
            alert(`✅ ${data.message}`);
            this.refreshWallet();
        } catch (e) {
            alert("Network error submitting deposit claim.");
        }
    },

    async attemptWithdraw() {
        try {
            const resp = await fetch("/api/bet/withdraw", { method: "POST", headers: this.headers() });
            const data = await resp.json();
            alert(data.detail || "Withdrawals are temporarily paused.");
        } catch (e) {
            alert("⏸️ Withdrawals are temporarily paused. Your resources & winnings are safely recorded.");
        }
    },

    // -----------------------------------------------------------------------
    // Launching Any of the 10 Betting Games
    // -----------------------------------------------------------------------
    launchGame(gameId) {
        this.activeGameType = gameId;
        this.botStatefulMatch = null;
        this.stopMatchPolling();

        const modal = document.getElementById("bet-game-modal");
        const gInfo = (this.config?.games || []).find(g => g.id === gameId) || { name: gameId, icon: "🎮" };
        document.getElementById("bgm-title").innerText = `${gInfo.icon} ${gInfo.name}`;
        document.getElementById("bgm-subtitle").innerText =
            this.selectedMode === "pvp"
                ? `PvP Wager: Stake ${this.stake} ${this.selectedResource.toUpperCase()} • Win ${this.fmt(this.stake * 1.8)} (1.80x)`
                : `vs House Bot: Stake ${this.stake} ${this.selectedResource.toUpperCase()} • Win ${this.fmt(this.stake * 1.9)} (1.90x)`;

        const body = document.getElementById("bgm-body");
        const guideMap = {
            coinflip: "Pick Heads or Tails. Match the coin flip to win!",
            dice: "1d6 Die: Pick High (H) to roll higher, Low (L) to roll lower, or Odd/Even!",
            mines: "Tap safe tiles to raise multiplier (1.2x→1.9x). Cash Out before hitting a bomb!",
            crash: "Set your auto-cashout target. If the rocket passes it before crashing, you win!",
            wheel: "Spin the 8-segment wheel. Land on 1.1x–1.90x to profit!",
            hilo: "Guess if the next card is Higher or Lower. Chain 2 hits for 1.90x or Cash Out after 1!",
            rps: "Rock beats Scissors, Paper beats Rock, Scissors beats Paper!",
            connect4: "Tap any column to drop a chip. Connect 4 in a row (horizontal, vertical, diagonal) to win!",
            ludo: "Roll the dice and move your pawns to Home before your opponent!",
            sprint2048: "Slide tiles with arrows to merge matching numbers. Reach 450+ score in 35 moves!"
        };
        const guideBanner = document.getElementById("bgm-guide");
        if (guideBanner) guideBanner.innerText = `💡 ${guideMap[gameId] || gInfo.tagline || ""}`;
        modal.classList.add("active");

        if (this.selectedMode === "bot") {
            this.renderBotGameSetup(gameId, body);
        } else {
            this.renderPvpCreateSetup(gameId, body);
        }
    },

    closeGameModal() {
        this.stopMatchPolling();
        document.getElementById("bet-game-modal")?.classList.remove("active");
        this.refreshWallet();
        this.refreshLobbies();
    },

    stopMatchPolling() {
        if (this.activeMatchPoll) {
            clearInterval(this.activeMatchPoll);
            this.activeMatchPoll = null;
        }
    },

    // -----------------------------------------------------------------------
    // BOT MODE UI FOR ALL 10 GAMES
    // -----------------------------------------------------------------------
    renderBotGameSetup(gameId, container) {
        const icon = this.selectedResource === "pearls" ? "🔮" : "🎟";
        const stakeStr = `${this.fmt(this.stake)} ${icon}`;

        if (gameId === "coinflip") {
            container.innerHTML = `
                <div style="text-align:center; padding:10px 0;">
                    <div style="font-size:3.5rem; margin-bottom:8px;">🪙</div>
                    <p style="font-size:0.82rem; color:#94A3B8; margin-bottom:14px;">Pick Heads or Tails to bet ${stakeStr} for <b>1.90x</b> return!</p>
                    <div style="display:grid; grid-template-columns:1fr 1fr; gap:10px;">
                        <button class="btn-primary" onclick="BetApp.playInstantBot('coinflip', {choice:'heads'})">🦅 HEADS</button>
                        <button class="btn-secondary" style="border-color:#38BDF8; color:#38BDF8;" onclick="BetApp.playInstantBot('coinflip', {choice:'tails'})">🪙 TAILS</button>
                    </div>
                </div><div id="bgm-result"></div>`;
        } else if (gameId === "dice") {
            container.innerHTML = `
                <div style="text-align:center; padding:10px 0;">
                    <div style="font-size:3.5rem; margin-bottom:8px;">🎲</div>
                    <p style="font-size:0.8rem; color:#94A3B8; margin-bottom:12px;">
                        1d6 Die (1–6): <b>Low (L)</b> = 1, 2, 3 • <b>High (H)</b> = 4, 5, 6 • <b>Odd</b> = 1, 3, 5 • <b>Even</b> = 2, 4, 6 (<b>1.90x</b>)!
                    </p>
                    <div style="display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-bottom:8px;">
                        <button class="btn-green" onclick="BetApp.playInstantBot('dice', {choice:'l'})">⬇️ LOW (1–3)</button>
                        <button class="btn-primary" onclick="BetApp.playInstantBot('dice', {choice:'h'})">⬆️ HIGH (4–6)</button>
                    </div>
                    <div style="display:grid; grid-template-columns:1fr 1fr; gap:8px;">
                        <button class="btn-secondary" style="border-color:#A855F7; color:#E9D5FF;" onclick="BetApp.playInstantBot('dice', {choice:'odd'})">🔢 ODD (1,3,5)</button>
                        <button class="btn-secondary" style="border-color:#38BDF8; color:#BAE6FD;" onclick="BetApp.playInstantBot('dice', {choice:'even'})">✨ EVEN (2,4,6)</button>
                    </div>
                </div><div id="bgm-result"></div>`;
        } else if (gameId === "wheel") {
            container.innerHTML = `
                <div style="text-align:center; padding:10px 0;">
                    <div style="font-size:3.8rem; margin-bottom:8px;" id="wheel-emoji">🎡</div>
                    <p style="font-size:0.78rem; color:#94A3B8; margin-bottom:14px;">Segments: 0x, 0x, 0.4x, 0.8x, 1.1x, 1.3x, 1.5x, <b>1.90x</b></p>
                    <button class="btn-primary" onclick="BetApp.playInstantBot('wheel', {})">⚡ SPIN WHEEL (${stakeStr})</button>
                </div><div id="bgm-result"></div>`;
        } else if (gameId === "crash") {
            container.innerHTML = `
                <div style="text-align:center; padding:10px 0;">
                    <div style="font-size:3.5rem; margin-bottom:6px;">🚀</div>
                    <p style="font-size:0.8rem; color:#94A3B8; margin-bottom:10px;">Pick your Auto-Cashout Multiplier (1.10x – 1.90x):</p>
                    <input type="range" id="crash-target-range" min="1.10" max="1.90" step="0.05" value="1.50" style="width:100%; margin-bottom:8px;"
                        oninput="document.getElementById('crash-val-lbl').innerText = Number(this.value).toFixed(2) + 'x'">
                    <div id="crash-val-lbl" style="font-size:1.3rem; font-weight:900; color:#38BDF8; margin-bottom:12px;">1.50x</div>
                    <button class="btn-primary" onclick="BetApp.playInstantBot('crash', {target: parseFloat(document.getElementById('crash-target-range').value)})">🚀 LAUNCH ROCKET (${stakeStr})</button>
                </div><div id="bgm-result"></div>`;
        } else if (gameId === "rps") {
            container.innerHTML = `
                <div style="text-align:center; padding:10px 0;">
                    <div style="font-size:3rem; margin-bottom:8px;">✊ ✋ ✌️</div>
                    <p style="font-size:0.8rem; color:#94A3B8; margin-bottom:14px;">Beat the House Bot to win <b>1.90x</b>!</p>
                    <div style="display:grid; grid-template-columns:repeat(3,1fr); gap:8px;">
                        <button class="btn-secondary" onclick="BetApp.playInstantBot('rps', {move:'rock'})">✊ ROCK</button>
                        <button class="btn-secondary" onclick="BetApp.playInstantBot('rps', {move:'paper'})">✋ PAPER</button>
                        <button class="btn-secondary" onclick="BetApp.playInstantBot('rps', {move:'scissors'})">✌️ SCISSORS</button>
                    </div>
                </div><div id="bgm-result"></div>`;
        } else {
            // Stateful games: mines, hilo, connect4, sprint2048, ludo
            container.innerHTML = `
                <div style="text-align:center; padding:16px 0;">
                    <p style="font-size:0.84rem; color:#CBD5E1; margin-bottom:16px;">Stake <b>${stakeStr}</b> to start vs House Bot (Win up to <b>1.90x</b>)!</p>
                    <button class="btn-primary" onclick="BetApp.startStatefulBot('${gameId}')">🔒 LOCK ${stakeStr} & START GAME</button>
                </div><div id="bgm-result"></div>`;
        }
    },

    async playInstantBot(gameId, payload) {
        this.lastInstantBet = { gameId, payload };
        const resBox = document.getElementById("bgm-result");
        if (resBox) resBox.innerHTML = `<div style="text-align:center; color:#94A3B8; padding:10px;">⏳ Rolling on server...</div>`;
        try {
            const resp = await fetch("/api/bet/bot/play", {
                method: "POST",
                headers: this.headers(),
                body: JSON.stringify({
                    game_type: gameId,
                    resource_type: this.selectedResource,
                    stake: this.stake,
                    payload,
                    request_id: (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : String(Date.now()) + Math.random()
                })
            });
            const data = await resp.json();
            if (!resp.ok) {
                if (resBox) resBox.innerHTML = `<div class="result-banner loss">⚠️ ${data.detail || 'Error'}</div>`;
                return;
            }
            const icon = this.selectedResource === "pearls" ? "🔮" : "🎟";
            const isWin = data.payout > data.stake;
            let detailLine = JSON.stringify(data.outcome);
            if (gameId === "coinflip") detailLine = `Landed: <b>${data.outcome.landed.toUpperCase()}</b> (Picked ${data.outcome.choice.toUpperCase()})`;
            if (gameId === "dice") {
                const oc = data.outcome;
                if (oc.player_roll !== undefined && oc.bot_roll !== undefined) {
                    detailLine = `🎲 You Rolled: <b>${oc.player_roll}</b> vs Bot Rolled: <b>${oc.bot_roll}</b> (${(oc.choice || "").toUpperCase()} Rule)`;
                } else {
                    detailLine = `🎲 Rolled: <b>${oc.roll}</b> (${(oc.parity || "").toUpperCase()}) • Picked ${(oc.choice || "").toUpperCase()}`;
                }
            }
            if (gameId === "wheel") detailLine = `Wheel Landed on <b>${data.multiplier}x</b>`;
            if (gameId === "crash") detailLine = `Rocket Crashed at <b>${data.outcome.crash_point}x</b> (Your Target: ${data.outcome.target}x)`;
            if (gameId === "rps") detailLine = `You: <b>${data.outcome.player_move.toUpperCase()}</b> vs Bot: <b>${data.outcome.bot_move.toUpperCase()}</b>`;

            if (resBox) {
                const doubleAmt = this.fmt(this.stake * 2);
                resBox.innerHTML = `
                    <div class="result-banner ${isWin ? 'win' : 'loss'}">
                        <div style="font-size:1.1rem; margin-bottom:4px;">${isWin ? '🎉 YOU WON!' : (data.payout > 0 ? '⚡ PARTIAL RETURN' : '💥 HOUSE WON')}</div>
                        <div style="font-size:0.82rem; font-weight:600; margin-bottom:6px;">${detailLine}</div>
                        <div>Payout: <b>${this.fmt(data.payout)} ${icon}</b> (${data.multiplier}x)</div>
                    </div>
                    <div style="display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-top:8px;">
                        <button class="btn-primary" onclick="BetApp.repeatInstantBet(false)">🔄 PLAY AGAIN (${this.fmt(this.stake)} ${icon})</button>
                        <button class="btn-green" onclick="BetApp.repeatInstantBet(true)">⚡ 2X BET (${doubleAmt} ${icon})</button>
                    </div>`;
            }
            this.refreshWallet();
            this.refreshLobbies();
        } catch (e) {
            if (resBox) resBox.innerHTML = `<div class="result-banner loss">Network error</div>`;
        }
    },

    repeatInstantBet(doubleStake) {
        if (!this.lastInstantBet) return;
        if (doubleStake) this.doubleStake();
        const { gameId, payload } = this.lastInstantBet;
        document.getElementById("bgm-subtitle").innerText = `vs House Bot: Stake ${this.stake} ${this.selectedResource.toUpperCase()} • Win ${this.fmt(this.stake * 1.9)} (1.90x)`;
        this.playInstantBot(gameId, payload);
    },

    repeatStatefulBet(gameType, doubleStake) {
        if (doubleStake) this.doubleStake();
        document.getElementById("bgm-subtitle").innerText = `vs House Bot: Stake ${this.stake} ${this.selectedResource.toUpperCase()} • Win ${this.fmt(this.stake * 1.9)} (1.90x)`;
        this.startStatefulBot(gameType);
    },

    async startStatefulBot(gameId) {
        const body = document.getElementById("bgm-body");
        body.innerHTML = `<div style="text-align:center; padding:24px; color:#94A3B8;">⏳ Locking Escrow & Starting ${gameId}...</div>`;
        try {
            const resp = await fetch("/api/bet/bot/start", {
                method: "POST",
                headers: this.headers(),
                body: JSON.stringify({
                    game_type: gameId,
                    resource_type: this.selectedResource,
                    stake: this.stake
                })
            });
            const data = await resp.json();
            if (!resp.ok) {
                body.innerHTML = `<div class="result-banner loss">⚠️ ${data.detail || 'Could not start'}</div>
                    <button class="btn-secondary" style="width:100%;" onclick="BetApp.launchGame('${gameId}')">Try Again</button>`;
                return;
            }
            this.botStatefulMatch = data;
            this.refreshWallet();
            this.renderStatefulBotBoard(gameId, data.match_id, data.public_state, false, null);
        } catch (e) {
            body.innerHTML = `<div class="result-banner loss">Network error</div>`;
        }
    },

    async sendStatefulBotAction(payload) {
        if (!this.botStatefulMatch) return;
        const { game_type, match_id } = this.botStatefulMatch;
        try {
            const resp = await fetch("/api/bet/bot/action", {
                method: "POST",
                headers: this.headers(),
                body: JSON.stringify({ match_id, payload })
            });
            const data = await resp.json();
            if (!resp.ok) {
                alert(data.detail || "Invalid move");
                return;
            }
            this.renderStatefulBotBoard(game_type, match_id, data.public_state, data.finished, data);
            if (data.finished) {
                this.refreshWallet();
                this.refreshLobbies();
            }
        } catch (e) {}
    },

    renderStatefulBotBoard(gameType, matchId, state, finished, finishData) {
        const body = document.getElementById("bgm-body");
        const icon = this.selectedResource === "pearls" ? "🔮" : "🎟";
        let html = "";

        if (gameType === "mines") {
            const revealed = state.revealed || [];
            const mines = state.mines || [];
            html += `<div style="display:flex; justify-content:space-between; font-size:0.82rem; margin-bottom:6px;">
                <span>Safe Hits: <b>${revealed.length}/3</b></span>
                <span style="color:#10B981; font-weight:800;">Current: ${state.mult || 1.0}x</span>
            </div><div class="mines-grid">`;
            for (let i = 0; i < 25; i++) {
                const isRev = revealed.includes(i);
                const isMine = mines.includes(i);
                const cls = isMine ? "bomb" : (isRev ? "safe" : "");
                const sym = isMine ? "💣" : (isRev ? "💎" : "?");
                const click = (!finished && !isRev) ? `onclick="BetApp.sendStatefulBotAction({tile:${i}})"` : "";
                html += `<div class="mine-tile ${cls}" ${click}>${sym}</div>`;
            }
            html += `</div>`;
            if (!finished && revealed.length > 0) {
                html += `<button class="btn-green" style="width:100%;" onclick="BetApp.sendStatefulBotAction({action:'cashout'})">💰 CASH OUT NOW (${this.fmt(this.stake * state.mult)} ${icon})</button>`;
            }
        } else if (gameType === "hilo") {
            const cardNames = {1:'A',11:'J',12:'Q',13:'K'};
            const cLabel = cardNames[state.current_card] || state.current_card;
            html += `<div style="text-align:center;">
                <div style="font-size:0.8rem; color:#94A3B8;">Hits: <b>${state.hits}/2</b> • Current Multiplier: <b style="color:#10B981;">${state.mult}x</b></div>
                <div style="margin:14px auto; width:90px; height:120px; background:#F8FAFC; color:#0F172A; border-radius:12px; display:flex; align-items:center; justify-content:center; font-size:2.6rem; font-weight:900;">${cLabel}</div>`;
            if (!finished) {
                html += `<div style="display:grid; grid-template-columns:1fr 1fr; gap:8px; margin-bottom:8px;">
                    <button class="btn-primary" onclick="BetApp.sendStatefulBotAction({guess:'high'})">⬆️ HIGHER</button>
                    <button class="btn-secondary" style="border-color:#38BDF8; color:#38BDF8;" onclick="BetApp.sendStatefulBotAction({guess:'low'})">⬇️ LOWER</button>
                </div>`;
                if (state.hits > 0) {
                    html += `<button class="btn-green" style="width:100%;" onclick="BetApp.sendStatefulBotAction({action:'cashout'})">💰 CASH OUT (${this.fmt(this.stake * state.mult)} ${icon})</button>`;
                }
            }
            html += `</div>`;
        } else if (gameType === "connect4") {
            html += `<div style="font-size:0.8rem; text-align:center; color:#CBD5E1;">You: 🔴 Red • AI Bot: 🟡 Yellow (Tap any column to drop)</div>`;
            html += this.renderC4GridHtml(state.board, !finished, "BetApp.sendStatefulBotAction");
            if (!finished) {
                html += `<button class="btn-danger" style="width:100%;" onclick="BetApp.sendStatefulBotAction({action:'forfeit'})">🚪 Forfeit Match</button>`;
            }
        } else if (gameType === "sprint2048") {
            html += `<div style="display:flex; justify-content:space-between; font-size:0.82rem; font-weight:700;">
                <span>Score: <b style="color:#F59E0B;">${state.score}</b> / ${state.target_score}</span>
                <span>Moves: <b>${state.moves}</b> / ${state.max_moves}</span>
            </div>`;
            html += this.render2048GridHtml(state.board);
            if (!finished) {
                html += `
                <div style="display:grid; grid-template-columns:repeat(3,1fr); gap:6px; max-width:220px; margin:8px auto;">
                    <div></div><button class="btn-secondary" onclick="BetApp.sendStatefulBotAction({direction:'up'})">⬆️</button><div></div>
                    <button class="btn-secondary" onclick="BetApp.sendStatefulBotAction({direction:'left'})">⬅️</button>
                    <button class="btn-secondary" onclick="BetApp.sendStatefulBotAction({direction:'down'})">⬇️</button>
                    <button class="btn-secondary" onclick="BetApp.sendStatefulBotAction({direction:'right'})">➡️</button>
                </div>`;
            }
        } else if (gameType === "ludo") {
            html += this.renderLudoHtml(state.ludo_snapshot || state.ludo_game, true, !finished);
        }

        if (finished && finishData) {
            const won = finishData.won;
            const doubleAmt = this.fmt(this.stake * 2);
            html += `<div class="result-banner ${won ? 'win' : 'loss'}">
                <div>${won ? '🎉 VICTORY! YOU WON!' : (finishData.tie ? '🤝 DRAW REFUND' : '💥 BOT WON THIS ROUND')}</div>
                <div>Payout: <b>${this.fmt(finishData.payout)} ${icon}</b></div>
            </div>
            <div style="display:grid; grid-template-columns:1fr 1fr; gap:8px;">
                <button class="btn-primary" onclick="BetApp.repeatStatefulBet('${gameType}', false)">🔄 PLAY AGAIN (${this.fmt(this.stake)} ${icon})</button>
                <button class="btn-green" onclick="BetApp.repeatStatefulBet('${gameType}', true)">⚡ 2X BET (${doubleAmt} ${icon})</button>
            </div>`;
        }
        body.innerHTML = html;
    },

    // -----------------------------------------------------------------------
    // PVP LIVE DUELS (1.80x) CREATION, JOINING & LIVE PLAY
    // -----------------------------------------------------------------------
    renderPvpCreateSetup(gameId, container) {
        const icon = this.selectedResource === "pearls" ? "🔮" : "🎟";
        const stakeStr = `${this.fmt(this.stake)} ${icon}`;
        const winStr = `${this.fmt(this.stake * 1.80)} ${icon}`;

        let extraChoiceHtml = "";
        if (gameId === "coinflip") {
            extraChoiceHtml = `<select id="pvp-choice-val" class="form-field"><option value="heads">Heads</option><option value="tails">Tails</option></select>`;
        } else if (gameId === "dice") {
            extraChoiceHtml = `<select id="pvp-choice-val" class="form-field">
                <option value="high">⬆️ High Die Wins (H — Highest 1–6)</option>
                <option value="low">⬇️ Low Die Wins (L — Lowest 1–6)</option>
                <option value="odd">🔢 Odd Wins (You: Odd • Opp: Even)</option>
                <option value="even">✨ Even Wins (You: Even • Opp: Odd)</option>
            </select>`;
        } else if (gameId === "crash") {
            extraChoiceHtml = `<label style="font-size:0.75rem; color:#94A3B8;">Your Secret Auto-Cashout Target (e.g. 1.60):</label>
                <input type="number" id="pvp-choice-val" class="form-field" value="1.50" step="0.1" min="1.1" max="10">`;
        } else if (gameId === "rps") {
            extraChoiceHtml = `<select id="pvp-choice-val" class="form-field"><option value="rock">✊ Rock</option><option value="paper">✋ Paper</option><option value="scissors">✌️ Scissors</option></select>`;
        }

        container.innerHTML = `
            <div style="text-align:center; padding:8px 0;">
                <p style="font-size:0.85rem; color:#CBD5E1; margin-bottom:10px;">
                    Create a Live 1v1 Wager Challenge!<br>
                    Stake: <b>${stakeStr}</b> • Winner Receives: <b style="color:#10B981;">${winStr} (1.80x)</b>
                </p>
                ${extraChoiceHtml}
                <button class="btn-primary" onclick="BetApp.createPvpMatch('${gameId}')">⚔️ POST OPEN CHALLENGE (${stakeStr})</button>
            </div><div id="bgm-result"></div>`;
    },

    async createPvpMatch(gameId) {
        let choicePayload = {};
        const choiceEl = document.getElementById("pvp-choice-val");
        if (choiceEl) {
            if (gameId === "coinflip") choicePayload = { choice: choiceEl.value };
            if (gameId === "dice") choicePayload = { choice: choiceEl.value };
            if (gameId === "crash") choicePayload = { target: parseFloat(choiceEl.value || "1.5") };
            if (gameId === "rps") choicePayload = { move: choiceEl.value };
        }
        try {
            const resp = await fetch("/api/bet/pvp/create", {
                method: "POST",
                headers: this.headers(),
                body: JSON.stringify({
                    game_type: gameId,
                    resource_type: this.selectedResource,
                    stake: this.stake,
                    choice_payload: choicePayload
                })
            });
            const data = await resp.json();
            if (!resp.ok) {
                alert(data.detail || "Could not create PvP duel");
                return;
            }
            this.refreshWallet();
            this.refreshLobbies();
            this.openLiveMatchRoom(data.match_id);
        } catch (e) {
            alert("Network error creating duel");
        }
    },

    async cancelPvp(matchId) {
        try {
            const resp = await fetch("/api/bet/pvp/cancel", {
                method: "POST",
                headers: this.headers(),
                body: JSON.stringify({ match_id: matchId })
            });
            const data = await resp.json();
            if (!resp.ok) {
                alert(data.detail || "Cannot cancel");
                return;
            }
            this.closeGameModal();
            this.refreshWallet();
            this.refreshLobbies();
        } catch (e) {}
    },

    async promptJoinPvp(matchId, gameType, stake, resourceType) {
        let payload = {};
        if (gameType === "rps") {
            const pick = prompt("Enter your move (rock, paper, or scissors):", "rock");
            if (!pick) return;
            payload = { move: pick.trim().toLowerCase() };
        } else if (gameType === "crash") {
            const target = prompt("Enter your Crash cashout target (e.g. 1.6):", "1.6");
            if (!target) return;
            payload = { target: parseFloat(target) || 1.5 };
        }
        try {
            const resp = await fetch("/api/bet/pvp/join", {
                method: "POST",
                headers: this.headers(),
                body: JSON.stringify({ match_id: matchId, payload })
            });
            const data = await resp.json();
            if (!resp.ok) {
                alert(data.detail || "Could not join duel");
                return;
            }
            this.refreshWallet();
            this.refreshLobbies();
            if (data.finished) {
                this.openLiveMatchRoom(matchId);
            } else {
                this.openLiveMatchRoom(matchId);
            }
        } catch (e) {
            alert("Network error joining duel");
        }
    },

    async openOrJoinMatchFromLink(matchId) {
        try {
            const resp = await fetch(`/api/bet/match/${matchId}`, { headers: this.headers() });
            if (!resp.ok) return;
            const m = await resp.json();
            if (m.status === "waiting" && m.p1_id !== this.currentUserId) {
                if (confirm(`⚔️ Accept ${m.p1_name}'s ${m.game_type} wager for ${this.fmt(m.stake)} ${m.resource_type}?`)) {
                    await this.promptJoinPvp(matchId, m.game_type, m.stake, m.resource_type);
                    return;
                }
            }
            this.openLiveMatchRoom(matchId);
        } catch (e) {}
    },

    openLiveMatchRoom(matchId) {
        this.activeMatchId = matchId;
        this.stopMatchPolling();
        document.getElementById("bet-game-modal").classList.add("active");
        this.syncLiveMatchRoom();
        this.activeMatchPoll = setInterval(() => this.syncLiveMatchRoom(), 1200);
    },

    async syncLiveMatchRoom() {
        if (!this.activeMatchId) return;
        try {
            const resp = await fetch(`/api/bet/match/${this.activeMatchId}`, { headers: this.headers() });
            if (!resp.ok) return;
            const m = await resp.json();
            this.renderLivePvpRoom(m);
            if (m.status === "finished" || m.status === "cancelled") {
                this.stopMatchPolling();
                this.refreshWallet();
                this.refreshLobbies();
            }
        } catch (e) {}
    },

    renderLivePvpRoom(m) {
        const icon = m.resource_type === "pearls" ? "🔮" : "🎟";
        const gInfo = (this.config?.games || []).find(g => g.id === m.game_type) || { name: m.game_type, icon: "⚔️" };
        document.getElementById("bgm-title").innerText = `${gInfo.icon} ${gInfo.name} (${m.match_id})`;
        document.getElementById("bgm-subtitle").innerText = `${m.p1_name} vs ${m.p2_name || 'Waiting...'} • Pot: ${this.fmt(m.stake * 1.8)} ${icon}`;

        const body = document.getElementById("bgm-body");
        if (m.status === "waiting") {
            body.innerHTML = `
                <div style="text-align:center; padding:12px 0;">
                    <div style="font-size:2.5rem; margin-bottom:8px;">⏳</div>
                    <div style="font-weight:800; color:#F59E0B; margin-bottom:6px;">WAITING FOR CHALLENGER...</div>
                    <p style="font-size:0.8rem; color:#94A3B8; margin-bottom:14px;">Share this room link so any player can join your ${this.fmt(m.stake)} ${icon} wager!</p>
                    <button class="btn-primary" style="margin-bottom:8px;" onclick="BetApp.shareDuelLink('${m.match_id}')">📲 SHARE INVITE LINK</button>
                    ${m.p1_id === this.currentUserId ? `<button class="btn-danger" style="width:100%;" onclick="BetApp.cancelPvp('${m.match_id}')">Cancel & Refund ${this.fmt(m.stake)} ${icon}</button>` : ''}
                </div>`;
            return;
        }

        let html = "";
        const st = m.state || {};
        if (m.game_type === "connect4" && st.board) {
            const isMyTurn = (m.status === "active") && ((st.turn === 1 && m.my_role === "p1") || (st.turn === 2 && m.my_role === "p2"));
            html += `<div style="text-align:center; font-size:0.82rem; font-weight:700; color:${isMyTurn ? '#10B981' : '#94A3B8'};">
                ${m.status === 'active' ? (isMyTurn ? '👉 YOUR TURN! Drop a chip' : '⏳ Waiting for opponent...') : 'Match Complete'}
            </div>`;
            html += this.renderC4GridHtml(st.board, isMyTurn, "BetApp.sendPvpAction");
            if (m.status === "active" && (m.my_role === "p1" || m.my_role === "p2")) {
                html += `<button class="btn-danger" style="width:100%;" onclick="BetApp.sendPvpAction({action:'forfeit'})">🚪 Forfeit Match</button>`;
            }
        } else if (m.game_type === "sprint2048" && st.p1_board) {
            const isP1 = m.my_role === "p1";
            const board = isP1 ? st.p1_board : st.p2_board;
            const myScore = isP1 ? st.p1_score : st.p2_score;
            const oppScore = isP1 ? st.p2_score : st.p1_score;
            const myMoves = isP1 ? st.p1_moves : st.p2_moves;
            html += `<div style="display:flex; justify-content:space-between; font-size:0.8rem; font-weight:700;">
                <span>You: <b style="color:#F59E0B;">${myScore}</b> (${myMoves}/35)</span>
                <span>Opponent: <b style="color:#38BDF8;">${oppScore}</b></span>
            </div>`;
            html += this.render2048GridHtml(board);
            if (m.status === "active" && (m.my_role === "p1" || m.my_role === "p2")) {
                html += `
                <div style="display:grid; grid-template-columns:repeat(3,1fr); gap:6px; max-width:220px; margin:8px auto;">
                    <div></div><button class="btn-secondary" onclick="BetApp.sendPvpAction({direction:'up'})">⬆️</button><div></div>
                    <button class="btn-secondary" onclick="BetApp.sendPvpAction({direction:'left'})">⬅️</button>
                    <button class="btn-secondary" onclick="BetApp.sendPvpAction({direction:'down'})">⬇️</button>
                    <button class="btn-secondary" onclick="BetApp.sendPvpAction({direction:'right'})">➡️</button>
                </div>`;
            }
        } else if (m.game_type === "ludo" && st.ludo_snapshot) {
            html += this.renderLudoHtml(st.ludo_snapshot, false, m.status === "active");
        } else {
            // Instant game outcome summary formatted cleanly
            let summaryHtml = JSON.stringify(st);
            if (m.game_type === "dice") {
                if (st.mode === "high" || st.mode === "low") {
                    summaryHtml = `🎲 <b>${m.p1_name}</b> rolled <b>${st.p1_roll}</b> vs <b>${m.p2_name}</b> rolled <b>${st.p2_roll}</b> (${String(st.mode).toUpperCase()} Wins)`;
                } else {
                    summaryHtml = `🎲 Die Rolled: <b>${st.roll}</b> (${String(st.parity || "").toUpperCase()}) • ${m.p1_name}: ${st.p1_side} vs ${m.p2_name}: ${st.p2_side}`;
                }
            } else if (m.game_type === "coinflip") {
                summaryHtml = `🪙 Landed: <b>${String(st.landed || "").toUpperCase()}</b> (${m.p1_name}: ${st.p1_side} vs ${m.p2_name}: ${st.p2_side})`;
            } else if (m.game_type === "wheel") {
                summaryHtml = `🎡 ${m.p1_name}: <b>${st.p1_spin}x</b> vs ${m.p2_name}: <b>${st.p2_spin}x</b>`;
            } else if (m.game_type === "crash") {
                summaryHtml = `🚀 Rocket Crashed at <b>${st.crash_point}x</b> (${m.p1_name}: ${st.p1_target}x vs ${m.p2_name}: ${st.p2_target}x)`;
            } else if (m.game_type === "hilo") {
                summaryHtml = `🃏 ${m.p1_name} drew <b>${st.p1_card}</b> vs ${m.p2_name} drew <b>${st.p2_card}</b>`;
            } else if (m.game_type === "rps") {
                summaryHtml = `✊ ${m.p1_name}: <b>${st.p1_move}</b> vs ${m.p2_name}: <b>${st.p2_move}</b>`;
            } else if (m.game_type === "mines") {
                summaryHtml = `💣 ${m.p1_name} tile #${st.p1_tile} (${st.p1_bombed ? 'BOOM' : 'SAFE'}) vs ${m.p2_name} tile #${st.p2_tile} (${st.p2_bombed ? 'BOOM' : 'SAFE'})`;
            }
            html += `<div style="background:#0B1120; padding:12px; border-radius:8px; font-size:0.84rem; color:#E2E8F0; text-align:center; margin-bottom:10px;">
                ${summaryHtml}
            </div>`;
        }

        if (m.status === "finished") {
            const iWon = m.winner_id === this.currentUserId;
            const wName = m.winner_id === m.p1_id ? m.p1_name : (m.winner_id === m.p2_id ? m.p2_name : "Draw");
            html += `<div class="result-banner ${iWon ? 'win' : 'loss'}">
                <div>🏆 ${m.winner_id === 0 ? 'DRAW (100% Refunded)' : `WINNER: ${wName}`}</div>
                <div>Payout: <b>${this.fmt(m.payout_amount)} ${icon}</b></div>
            </div>`;
        }
        body.innerHTML = html;
    },

    async sendPvpAction(payload) {
        if (!this.activeMatchId) return;
        try {
            const resp = await fetch("/api/bet/pvp/action", {
                method: "POST",
                headers: this.headers(),
                body: JSON.stringify({ match_id: this.activeMatchId, payload })
            });
            const data = await resp.json();
            if (!resp.ok) alert(data.detail || "Invalid action");
            this.syncLiveMatchRoom();
        } catch (e) {}
    },

    shareDuelLink(matchId) {
        const url = `${window.location.origin}${window.location.pathname}?match=${matchId}`;
        navigator.clipboard?.writeText(url).catch(() => {});
        const tgUrl = `https://t.me/share/url?url=${encodeURIComponent(url)}&text=${encodeURIComponent("⚔️ Accept my 1.80x PvP Wager on Ordinal Bet Arena!")}`;
        if (window.Telegram?.WebApp?.openTelegramLink) window.Telegram.WebApp.openTelegramLink(tgUrl);
        else {
            window.open(tgUrl, "_blank");
        }
    },

    // -----------------------------------------------------------------------
    // UI Render Helpers (Connect4, 2048, Ludo)
    // -----------------------------------------------------------------------
    renderC4GridHtml(board, clickable, handlerFnName) {
        let html = `<div class="c4-board-grid">`;
        for (let r = 0; r < 6; r++) {
            for (let c = 0; c < 7; c++) {
                const v = board[r][c];
                const cls = v === 1 ? "p1" : (v === 2 ? "p2" : "");
                const onclk = clickable ? `onclick="${handlerFnName}({col:${c}})"` : "";
                html += `<div class="c4-cell ${cls}" ${onclk}></div>`;
            }
        }
        html += `</div>`;
        return html;
    },

    render2048GridHtml(board) {
        const colors = { 0: "#1E293B", 2: "#334155", 4: "#475569", 8: "#D97706", 16: "#EA580C", 32: "#DC2626", 64: "#B91C1C", 128: "#2563EB", 256: "#7C3AED", 512: "#059669" };
        let html = `<div class="grid-2048">`;
        for (let r = 0; r < 4; r++) {
            for (let c = 0; c < 4; c++) {
                const v = board[r][c];
                const bg = colors[v] || "#F59E0B";
                html += `<div class="cell-2048" style="background:${bg};">${v > 0 ? v : ""}</div>`;
            }
        }
        html += `</div>`;
        return html;
    },

    renderLudoHtml(snap, isBotMode, isActive) {
        if (!snap) return `<div>Loading Ludo board...</div>`;
        const currPlayer = snap.players[snap.turn_idx] || {};
        const isMyTurn = isActive && currPlayer.id === this.currentUserId;
        const fnName = isBotMode ? "BetApp.sendStatefulBotAction" : "BetApp.sendPvpAction";

        let html = `<div style="margin-bottom:10px;">`;
        snap.players.forEach((p, idx) => {
            const turnMark = idx === snap.turn_idx ? " 👈 TURN" : "";
            const homeCnt = (p.pawns || []).filter(x => x.state === "home").length;
            const activeCnt = (p.pawns || []).filter(x => x.state === "active" || x.state === "home_stretch").length;
            html += `<div style="display:flex; justify-content:space-between; background:#0B1120; border:1px solid ${idx === snap.turn_idx ? '#F59E0B' : '#1E293B'}; border-radius:8px; padding:8px; margin-bottom:6px; font-size:0.78rem;">
                <span>${p.color_emoji} <b>${p.name}</b>${turnMark}</span>
                <span>Active: ${activeCnt} | Home: <b>${homeCnt}/4</b></span>
            </div>`;
        });
        html += `</div>`;

        if (isMyTurn) {
            if (!snap.awaiting_pawn_choice) {
                html += `<button class="btn-primary" style="margin-bottom:8px;" onclick="${fnName}({action:'roll'})">🎲 ROLL LUDO DICE</button>`;
            } else {
                html += `<div style="font-weight:700; color:#F59E0B; margin-bottom:6px; text-align:center;">Rolled ${snap.last_roll}! Pick pawn to move:</div><div style="display:flex; gap:6px; justify-content:center; margin-bottom:8px;">`;
                (snap.movable_pawns || []).forEach(pid => {
                    html += `<button class="btn-green" onclick="${fnName}({action:'move', pawn_id:${pid}})">Pawn #${pid + 1}</button>`;
                });
                html += `</div>`;
            }
        } else if (isActive) {
            html += `<div style="text-align:center; font-size:0.8rem; color:#94A3B8; margin-bottom:8px;">⏳ Waiting for ${currPlayer.name}...</div>`;
        }

        if (snap.logs && snap.logs.length > 0) {
            html += `<div style="background:#0B1120; border-radius:8px; padding:8px; font-size:0.72rem; color:#94A3B8; max-height:90px; overflow-y:auto; margin-bottom:8px;">
                ${snap.logs.map(l => `<div>• ${l}</div>`).join("")}
            </div>`;
        }
        if (isActive) {
            html += `<button class="btn-danger" style="width:100%;" onclick="${fnName}({action:'forfeit'})">🚪 Forfeit Ludo</button>`;
        }
        return html;
    }
};

window.addEventListener("DOMContentLoaded", () => {
    window.BetApp.init();
});
