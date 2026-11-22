/**
 * Ordinal Legacy - Live Match & Spectator Engine
 * Handles real-time polling, live room creation, matchmaking, spectators, and floating cheers.
 */

window.LiveEngine = {
    activePolling: null,
    currentRoomId: null,
    currentRoomType: null,
    currentRole: null, // "p1", "p2", "player", "spectator"
    lastKnownState: null,
    floatingCheersQueue: [],

    init() {
        this.startTickerPolling();
        this.checkUrlForRoom();
    },

    checkUrlForRoom() {
        const params = new URLSearchParams(window.location.search);
        const roomId = params.get('room');
        const roomType = params.get('type') || 'c4';
        if (roomId) {
            this.joinLiveRoom(roomId, roomType);
        }
    },

    async startTickerPolling() {
        this.fetchTicker();
        setInterval(() => this.fetchTicker(), 6000);
    },

    async fetchTicker() {
        try {
            const resp = await fetch('/api/live/ticker');
            if (!resp.ok) return;
            const data = await resp.json();
            this.renderTicker(data);
        } catch (e) {
            // Silently ignore ticker network lags
        }
    },

    renderTicker(data) {
        const tickerContainer = document.getElementById('live-matches-ticker');
        const feedContainer = document.getElementById('live-feed-ticker-text');
        const countBadge = document.getElementById('live-matches-count');
        if (!tickerContainer) return;

        if (countBadge) {
            countBadge.innerText = `${data.active_matches_count || 0} LIVE`;
        }

        // Render feed banner
        if (feedContainer && data.recent_feed && data.recent_feed.length > 0) {
            const latest = data.recent_feed[data.recent_feed.length - 1];
            feedContainer.innerHTML = `⚡ <b>${latest.winner}</b> won <b>+${latest.points} Sparks</b> in ${latest.game}!`;
        }

        // Render active matches list
        const listEl = document.getElementById('live-matches-list');
        if (!listEl) return;

        if (!data.active_matches || data.active_matches.length === 0) {
            listEl.innerHTML = `<div style="font-size:0.75rem; color:#64748B; padding:6px 0;">No live PvP battles right now. Create one below!</div>`;
            return;
        }

        let html = '';
        data.active_matches.forEach(m => {
            html += `
                <div class="live-match-chip" onclick="window.LiveEngine.joinLiveRoom('${m.id}', '${m.type}')">
                    <span class="live-pulse-dot"></span>
                    <span style="font-weight:700; color:#F8FAFC;">${m.title}</span>
                    <span class="live-spec-badge">👁️ ${m.spectators}</span>
                    <button class="live-watch-btn">WATCH / JOIN</button>
                </div>
            `;
        });
        listEl.innerHTML = html;
    },

    async createLiveMatch(gameType) {
        let uid = window.getCurrentUserId ? window.getCurrentUserId() : null;
        if (!uid) {
            if (window.startGuestSession) await window.startGuestSession();
            uid = window.getCurrentUserId();
        }

        try {
            const resp = await fetch('/api/live/room/create', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': window.authHeader,
                    'x-telegram-id': String(uid)
                },
                body: JSON.stringify({ game_type: gameType, num_players: 4 })
            });
            const data = await resp.json();
            if (!resp.ok) {
                alert(data.detail || "Failed to create live room");
                return;
            }
            this.openLiveRoomModal(data.game_id, gameType, true);
        } catch (e) {
            alert("Network error creating live match");
        }
    },

    async quickMatch(gameType) {
        let uid = window.getCurrentUserId ? window.getCurrentUserId() : null;
        if (!uid) {
            if (window.startGuestSession) await window.startGuestSession();
            uid = window.getCurrentUserId();
        }

        const modal = document.getElementById('live-hub-modal');
        if (modal) modal.style.display = 'none';

        try {
            const resp = await fetch('/api/live/quickmatch', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': window.authHeader,
                    'x-telegram-id': String(uid)
                },
                body: JSON.stringify({ game_type: gameType })
            });
            const data = await resp.json();
            if (!resp.ok) {
                alert(data.detail || "Quickmatch error");
                return;
            }
            this.openLiveRoomModal(data.game_id, gameType, !data.matched);
        } catch (e) {
            alert("Matchmaking error");
        }
    },

    async joinLiveRoom(gameId, gameType) {
        let uid = window.getCurrentUserId ? window.getCurrentUserId() : null;
        if (!uid) {
            if (window.startGuestSession) await window.startGuestSession();
            uid = window.getCurrentUserId();
        }

        try {
            const resp = await fetch('/api/live/room/join', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': window.authHeader,
                    'x-telegram-id': String(uid)
                },
                body: JSON.stringify({ game_id: gameId, game_type: gameType })
            });
            const data = await resp.json();
            this.openLiveRoomModal(gameId, gameType, false);
        } catch (e) {
            this.openLiveRoomModal(gameId, gameType, false);
        }
    },

    openLiveRoomModal(gameId, gameType, isHost) {
        this.currentRoomId = gameId;
        this.currentRoomType = gameType;

        const overlay = document.getElementById('live-room-overlay');
        if (!overlay) return;
        overlay.classList.add('active');

        // Update share link
        const roomUrl = `${window.location.origin}${window.location.pathname}?room=${gameId}&type=${gameType}`;
        const linkInput = document.getElementById('live-share-link-input');
        if (linkInput) linkInput.value = roomUrl;

        // Share button action
        const tgShareBtn = document.getElementById('live-tg-share-btn');
        if (tgShareBtn) {
            tgShareBtn.onclick = () => {
                const text = encodeURIComponent(`🎮 Join my LIVE ${gameType === 'c4' ? 'Connect 4' : 'Ludo'} Arena match on Ordinal Legacy!\n\nRoom ID: ${gameId}`);
                const tgUrl = `https://t.me/share/url?url=${encodeURIComponent(roomUrl)}&text=${text}`;
                if (window.Telegram?.WebApp?.openTelegramLink) {
                    window.Telegram.WebApp.openTelegramLink(tgUrl);
                } else {
                    window.open(tgUrl, '_blank');
                }
            };
        }

        // Start real-time room sync loop (every 1 second)
        if (this.activePolling) clearInterval(this.activePolling);
        this.syncLiveRoom();
        this.activePolling = setInterval(() => this.syncLiveRoom(), 1000);
    },

    closeLiveRoom() {
        if (this.activePolling) {
            clearInterval(this.activePolling);
            this.activePolling = null;
        }
        this.currentRoomId = null;
        this.currentRoomType = null;
        this.currentRole = null;
        const overlay = document.getElementById('live-room-overlay');
        if (overlay) overlay.classList.remove('active');
        // Clear url params
        window.history.replaceState({}, document.title, window.location.pathname);
    },

    async syncLiveRoom() {
        if (!this.currentRoomId) return;
        try {
            const uid = window.getCurrentUserId ? window.getCurrentUserId() : 0;
            const resp = await fetch(`/api/live/room/${this.currentRoomId}?game_type=${this.currentRoomType}`, {
                headers: {
                    'Authorization': window.authHeader,
                    'x-telegram-id': String(uid)
                }
            });
            if (!resp.ok) return;
            const data = await resp.json();
            this.lastKnownState = data;
            this.currentRole = data.my_role;
            this.renderLiveRoomState(data);
        } catch (e) {}
    },

    renderLiveRoomState(state) {
        const titleEl = document.getElementById('live-room-title');
        const roleEl = document.getElementById('live-role-badge');
        const statusEl = document.getElementById('live-status-banner');
        const canvas = document.getElementById('live-game-canvas');
        if (!canvas) return;

        if (roleEl) {
            if (state.my_role === 'p1' || state.my_role === 'p2' || state.my_role === 'player') {
                roleEl.innerHTML = `<span style="color:#10B981;">⚔️ PLAYER (${state.my_role.toUpperCase()})</span>`;
            } else {
                roleEl.innerHTML = `<span style="color:#F59E0B;">👁️ SPECTATING</span>`;
            }
        }

        if (state.game_type === 'c4') {
            if (titleEl) titleEl.innerText = `🔴 Connect 4: ${state.p1_name} vs ${state.p2_name || 'Waiting...'}`;
            if (statusEl) {
                if (state.status === 'lobby') {
                    statusEl.innerHTML = `<span style="color:#F59E0B;">⏳ Waiting for an opponent to join... Share room link!</span>`;
                } else if (state.status === 'playing') {
                    const isMyTurn = (state.turn === 1 && state.my_role === 'p1') || (state.turn === 2 && state.my_role === 'p2');
                    const turnName = state.turn === 1 ? state.p1_name : state.p2_name;
                    statusEl.innerHTML = isMyTurn 
                        ? `<span style="color:#10B981; font-weight:800; animation:pulse 1s infinite;">👉 YOUR TURN! Tap a column to drop chip.</span>`
                        : `<span style="color:#94A3B8;">⏳ Waiting for ${turnName}'s move...</span>`;
                } else if (state.status === 'finished') {
                    const winnerName = state.winner === 1 ? state.p1_name : (state.winner === 2 ? state.p2_name : "Tie Match");
                    statusEl.innerHTML = `<span style="color:var(--gold); font-weight:800;">🏆 GAME OVER: ${winnerName} Wins!</span>`;
                }
            }
            this.renderC4Canvas(canvas, state);
        } else if (state.game_type === 'ludo') {
            if (titleEl) titleEl.innerText = `🎲 Ludo Arena (${state.players.length}/${state.num_players} Players)`;
            if (statusEl) {
                if (state.status === 'lobby') {
                    statusEl.innerHTML = `<span style="color:#F59E0B;">⏳ Waiting in lobby (${state.players.length}/${state.num_players} joined)...</span>`;
                } else if (state.status === 'playing') {
                    const currPlayer = state.players[state.turn_idx];
                    const isMyTurn = state.my_role === 'player' && state.my_idx === state.turn_idx;
                    statusEl.innerHTML = isMyTurn
                        ? `<span style="color:#10B981; font-weight:800;">🎲 YOUR TURN! Roll the dice below.</span>`
                        : `<span style="color:#94A3B8;">🎲 Waiting for ${currPlayer.name} to roll (${currPlayer.color_name})...</span>`;
                } else {
                    statusEl.innerHTML = `<span style="color:var(--gold); font-weight:800;">🏆 LUDO MATCH FINISHED!</span>`;
                }
            }
            this.renderLudoStateControls(state);
        }

        // Render floating spectator cheers
        this.renderCheers(state.cheers);
    },

    renderC4Canvas(canvas, state) {
        const ctx = canvas.getContext('2d');
        const w = canvas.width = Math.min(window.innerWidth - 32, 420);
        const h = canvas.height = 360;

        ctx.clearRect(0, 0, w, h);

        const cols = 7;
        const rows = 6;
        const pad = 12;
        const cellW = (w - pad * 2) / cols;
        const cellH = (h - pad * 2) / rows;
        const radius = Math.min(cellW, cellH) * 0.42;

        // Draw blue grid board
        ctx.fillStyle = '#1E3A8A';
        ctx.beginPath();
        if (ctx.roundRect) ctx.roundRect(pad - 4, pad - 4, w - (pad * 2) + 8, h - (pad * 2) + 8, 12);
        else ctx.rect(pad - 4, pad - 4, w - (pad * 2) + 8, h - (pad * 2) + 8);
        ctx.fill();

        for (let r = 0; r < rows; r++) {
            for (let c = 0; c < cols; c++) {
                const cx = pad + c * cellW + cellW / 2;
                const cy = pad + r * cellH + cellH / 2;
                const val = state.board[r][c];

                ctx.beginPath();
                ctx.arc(cx, cy, radius, 0, Math.PI * 2);
                if (val === 0) {
                    ctx.fillStyle = '#0F172A';
                } else if (val === 1) {
                    ctx.fillStyle = '#EF4444'; // Red P1
                } else if (val === 2) {
                    ctx.fillStyle = '#F59E0B'; // Yellow P2
                }
                ctx.fill();

                // Specular highlight
                if (val !== 0) {
                    ctx.beginPath();
                    ctx.arc(cx - radius * 0.3, cy - radius * 0.3, radius * 0.25, 0, Math.PI * 2);
                    ctx.fillStyle = 'rgba(255, 255, 255, 0.4)';
                    ctx.fill();
                }
            }
        }

        // Bind interactive click for player turn
        canvas.onclick = (e) => {
            if (state.status !== 'playing') return;
            const isMyTurn = (state.turn === 1 && state.my_role === 'p1') || (state.turn === 2 && state.my_role === 'p2');
            if (!isMyTurn) return;

            const rect = canvas.getBoundingClientRect();
            const clickX = e.clientX - rect.left;
            const col = Math.floor((clickX - pad) / cellW);
            if (col >= 0 && col < cols) {
                this.makeC4Move(col);
            }
        };
    },

    async makeC4Move(col) {
        const uid = window.getCurrentUserId ? window.getCurrentUserId() : 0;
        try {
            const resp = await fetch('/api/live/c4/move', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': window.authHeader,
                    'x-telegram-id': String(uid)
                },
                body: JSON.stringify({ game_id: this.currentRoomId, col: col })
            });
            if (resp.ok) {
                this.syncLiveRoom();
            } else {
                const err = await resp.json();
                alert(err.detail || "Invalid move");
            }
        } catch (e) {}
    },

    renderLudoStateControls(state) {
        const controlBox = document.getElementById('live-ludo-controls');
        if (!controlBox) return;
        controlBox.style.display = 'block';

        const isHost = (window.getCurrentUserId() === state.host_id);
        const isMyTurn = state.my_role === 'player' && state.my_idx === state.turn_idx;

        let html = '';
        if (state.status === 'lobby') {
            if (isHost) {
                html += `<button class="play-action-btn" style="width:100%; margin-bottom:8px;" onclick="window.LiveEngine.startLudoMatch()">🚀 START MATCH (FILL AI)</button>`;
            } else {
                html += `<div style="font-size:0.8rem; color:#94A3B8;">Waiting for host to launch the game...</div>`;
            }
        } else if (state.status === 'playing') {
            if (isMyTurn) {
                if (!state.awaiting_pawn_choice) {
                    html += `<button class="play-action-btn" style="width:100%; padding:14px; font-weight:800;" onclick="window.LiveEngine.rollLudoDice()">🎲 ROLL DICE</button>`;
                } else {
                    html += `<div style="font-weight:700; color:#F59E0B; margin-bottom:6px;">Rolled a ${state.last_roll}! Choose pawn to advance:</div><div style="display:flex; gap:8px; justify-content:center;">`;
                    state.movable_pawns.forEach(pid => {
                        html += `<button class="play-action-btn" style="padding:10px 16px;" onclick="window.LiveEngine.moveLudoPawn(${pid})">Pawn #${pid + 1}</button>`;
                    });
                    html += `</div>`;
                }
            } else {
                const curr = state.players[state.turn_idx];
                html += `<div style="font-size:0.85rem; color:#CBD5E1;">Currently <b>${curr.name}'s</b> turn (${curr.color_name}).</div>`;
            }
        }

        // Add recent game logs
        if (state.logs && state.logs.length > 0) {
            html += `<div style="margin-top:12px; background:#0F172A; border-radius:8px; padding:8px; font-size:0.75rem; color:#94A3B8; text-align:left; max-height:80px; overflow-y:auto;">`;
            state.logs.forEach(l => {
                html += `<div>• ${l}</div>`;
            });
            html += `</div>`;
        }

        controlBox.innerHTML = html;
    },

    async startLudoMatch() {
        const uid = window.getCurrentUserId ? window.getCurrentUserId() : 0;
        try {
            await fetch('/api/live/ludo/start', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': window.authHeader,
                    'x-telegram-id': String(uid)
                },
                body: JSON.stringify({ game_id: this.currentRoomId })
            });
            this.syncLiveRoom();
        } catch (e) {}
    },

    async rollLudoDice() {
        const uid = window.getCurrentUserId ? window.getCurrentUserId() : 0;
        try {
            await fetch('/api/live/ludo/roll', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': window.authHeader,
                    'x-telegram-id': String(uid)
                },
                body: JSON.stringify({ game_id: this.currentRoomId })
            });
            this.syncLiveRoom();
        } catch (e) {}
    },

    async moveLudoPawn(pawnId) {
        const uid = window.getCurrentUserId ? window.getCurrentUserId() : 0;
        try {
            await fetch('/api/live/ludo/move', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': window.authHeader,
                    'x-telegram-id': String(uid)
                },
                body: JSON.stringify({ game_id: this.currentRoomId, pawn_id: pawnId })
            });
            this.syncLiveRoom();
        } catch (e) {}
    },

    async sendCheer(emoji) {
        if (!this.currentRoomId) return;
        const uid = window.getCurrentUserId ? window.getCurrentUserId() : 0;
        this.spawnFloatingEmoji(emoji);
        try {
            await fetch('/api/live/cheer', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'Authorization': window.authHeader,
                    'x-telegram-id': String(uid)
                },
                body: JSON.stringify({ game_id: this.currentRoomId, emoji: emoji })
            });
        } catch (e) {}
    },

    renderCheers(cheersList) {
        if (!cheersList || cheersList.length === 0) return;
        const last = cheersList[cheersList.length - 1];
        if (!this._lastCheerTime || last.timestamp > this._lastCheerTime) {
            this._lastCheerTime = last.timestamp;
            this.spawnFloatingEmoji(last.emoji);
        }
    },

    spawnFloatingEmoji(emoji) {
        const container = document.getElementById('live-cheers-container');
        if (!container) return;
        const el = document.createElement('div');
        el.className = 'floating-cheer-item';
        el.innerText = emoji;
        el.style.left = `${30 + Math.random() * 40}%`;
        container.appendChild(el);
        setTimeout(() => el.remove(), 2500);
    },

    copyRoomLink() {
        const input = document.getElementById('live-share-link-input');
        if (input) {
            input.select();
            document.execCommand('copy');
            alert("📋 Room Link copied to clipboard!");
        }
    }
};

window.addEventListener('DOMContentLoaded', () => {
    window.LiveEngine.init();
});
