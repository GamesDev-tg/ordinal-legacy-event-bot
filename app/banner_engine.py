import io
from typing import Dict, Any
from PIL import Image, ImageDraw, ImageFont

def _get_font(size: int):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()

def _draw_rounded_rect(draw: ImageDraw.ImageDraw, xy, radius: int, fill, outline=None, width: int = 2):
    draw.rounded_rectangle(xy, radius=radius, fill=fill, outline=outline, width=width)

def _draw_die_face(draw: ImageDraw.ImageDraw, x: int, y: int, size: int, value: int, bg_color: str, pip_color: str = "#FFFFFF", border_color: str = "#38BDF8"):
    _draw_rounded_rect(draw, [x, y, x + size, y + size], radius=16, fill=bg_color, outline=border_color, width=3)
    cx, cy = x + size // 2, y + size // 2
    off = size // 4
    r = max(5, size // 11)
    pip_positions = {
        1: [(cx, cy)],
        2: [(cx - off, cy - off), (cx + off, cy + off)],
        3: [(cx - off, cy - off), (cx, cy), (cx + off, cy + off)],
        4: [(cx - off, cy - off), (cx + off, cy - off), (cx - off, cy + off), (cx + off, cy + off)],
        5: [(cx - off, cy - off), (cx + off, cy - off), (cx, cy), (cx - off, cy + off), (cx + off, cy + off)],
        6: [(cx - off, cy - off), (cx + off, cy - off), (cx - off, cy), (cx + off, cy), (cx - off, cy + off), (cx + off, cy + off)],
    }
    for px, py in pip_positions.get(int(value), [(cx, cy)]):
        draw.ellipse([px - r, py - r, px + r, py + r], fill=pip_color)

def generate_profile_banner(wallet: Dict[str, Any], matches_played: int = 0, matches_won: int = 0) -> bytes:
    W, H = 800, 420
    img = Image.new("RGB", (W, H), "#070B14")
    draw = ImageDraw.Draw(img)

    # Subtle cyber border & header strip
    _draw_rounded_rect(draw, [12, 12, W - 12, H - 12], radius=22, fill="#0D1424", outline="#1E293B", width=3)
    _draw_rounded_rect(draw, [24, 24, W - 24, 92], radius=14, fill="#111C33", outline="#38BDF8", width=2)

    f_title = _get_font(28)
    f_sub = _get_font(18)
    f_big = _get_font(36)
    f_med = _get_font(22)
    f_small = _get_font(15)

    import unicodedata
    raw_name = str(wallet.get("first_name") or "")
    ascii_name = unicodedata.normalize("NFKD", raw_name).encode("ascii", "ignore").decode("ascii").strip()
    fname = (ascii_name or str(wallet.get("username") or "") or f"Player_{wallet.get('telegram_id')}")[:22]
    uid = wallet.get("telegram_id", "")
    draw.text((42, 34), "ORDINAL LEGACY • BET ARENA", fill="#F59E0B", font=f_title)
    draw.text((42, 66), f"Player: {fname}   |   ID: {uid}", fill="#BAE6FD", font=f_sub)

    # Pearls Card
    p_bal = float(wallet.get("pearls_balance", 0) or 0)
    p_lock = float(wallet.get("pearls_locked", 0) or 0)
    p_dep = float(wallet.get("total_pearls_deposited", 0) or 0)
    p_won = float(wallet.get("total_pearls_won", 0) or 0)
    p_loss = max(0.0, p_dep - p_bal - p_lock)
    _draw_rounded_rect(draw, [24, 112, 388, 250], radius=16, fill="#161E35", outline="#A855F7", width=2)
    draw.text((42, 126), "PEARLS BALANCE", fill="#D8B4FE", font=f_sub)
    draw.text((42, 162), f"{p_bal:g}", fill="#FFFFFF", font=f_big)
    draw.text((42, 214), f"Net Profit: +{p_won:g}", fill="#10B981", font=f_small)
    draw.text((210, 214), f"Loss: -{p_loss:g}", fill="#EF4444", font=f_small)

    # Tickets Card
    t_bal = float(wallet.get("tickets_balance", 0) or 0)
    t_lock = float(wallet.get("tickets_locked", 0) or 0)
    t_dep = float(wallet.get("total_tickets_deposited", 0) or 0)
    t_won = float(wallet.get("total_tickets_won", 0) or 0)
    t_loss = max(0.0, t_dep - t_bal - t_lock)
    _draw_rounded_rect(draw, [412, 112, W - 24, 250], radius=16, fill="#1E1B2E", outline="#F59E0B", width=2)
    draw.text((430, 126), "TICKETS BALANCE", fill="#FDE68A", font=f_sub)
    draw.text((430, 162), f"{t_bal:g}", fill="#FFFFFF", font=f_big)
    draw.text((430, 214), f"Net Profit: +{t_won:g}", fill="#10B981", font=f_small)
    draw.text((598, 214), f"Loss: -{t_loss:g}", fill="#EF4444", font=f_small)

    # Stats Row
    win_rate = round((matches_won / matches_played) * 100, 1) if matches_played > 0 else 0.0
    _draw_rounded_rect(draw, [24, 268, W - 24, 348], radius=14, fill="#0B1120", outline="#334155", width=2)
    draw.text((48, 282), "MATCHES PLAYED", fill="#94A3B8", font=f_small)
    draw.text((48, 306), f"{matches_played}", fill="#F8FAFC", font=f_med)

    draw.text((285, 282), "VICTORIES", fill="#94A3B8", font=f_small)
    draw.text((285, 306), f"{matches_won} ({win_rate}%)", fill="#10B981", font=f_med)

    draw.text((530, 282), "TOTAL DEPOSITED", fill="#94A3B8", font=f_small)
    draw.text((530, 306), f"{wallet.get('total_pearls_deposited', 0):g} P / {wallet.get('total_tickets_deposited', 0):g} T", fill="#38BDF8", font=f_med)

    # Footer
    draw.text((40, 368), "Deposit ID: 8687313323 (@OrdinaL_Finance)  •  PvP 1.80x  •  Bot 1.90x", fill="#64748B", font=f_small)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()

def generate_dice_result_banner(player_name: str, res_type: str, stake: float, payout: float, won: bool, outcome: Dict[str, Any]) -> bytes:
    W, H = 800, 380
    bg = "#071712" if won else "#1A0B10"
    border = "#10B981" if won else "#EF4444"
    img = Image.new("RGB", (W, H), bg)
    draw = ImageDraw.Draw(img)

    _draw_rounded_rect(draw, [12, 12, W - 12, H - 12], radius=22, fill="#0D1424", outline=border, width=4)

    f_title = _get_font(30)
    f_med = _get_font(22)
    f_sub = _get_font(18)

    res_label = "PEARLS" if res_type == "pearls" else "TICKETS"
    status_txt = f"YOU WON +{payout:g} {res_label}!" if won else f"HOUSE WON (-{stake:g} {res_label})"
    draw.text((40, 32), status_txt, fill="#10B981" if won else "#F87171", font=f_title)

    choice = str(outcome.get("choice", "high")).upper()
    draw.text((40, 72), f"Player: {player_name[:18]}  •  1d6 DICE ({choice} MODE)  •  Stake: {stake:g} {res_label}", fill="#CBD5E1", font=f_sub)

    if choice in ("HIGH", "LOW"):
        p_roll = int(outcome.get("player_roll", 1))
        b_roll = int(outcome.get("bot_roll", 1))
        draw.text((195, 118), "YOUR DIE", fill="#38BDF8", font=f_med)
        _draw_die_face(draw, 180, 152, 120, p_roll, "#1E293B", "#FFFFFF", "#38BDF8")

        draw.text((382, 195), "VS", fill="#F59E0B", font=f_title)

        draw.text((515, 118), "BOT DIE", fill="#F59E0B", font=f_med)
        _draw_die_face(draw, 500, 152, 120, b_roll, "#1E293B", "#FDE68A", "#F59E0B")
    else:
        roll = int(outcome.get("roll", 1))
        parity = str(outcome.get("parity", "")).upper()
        draw.text((310, 118), f"ROLLED: {roll} ({parity})", fill="#38BDF8", font=f_med)
        _draw_die_face(draw, 340, 152, 120, roll, "#1E293B", "#FFFFFF", border)

    draw.text((40, 318), "Ordinal Legacy Bet Arena  •  Server-Verified CSPRNG", fill="#64748B", font=f_sub)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()

def generate_game_result_banner(game_type: str, player_name: str, res_type: str, stake: float, payout: float, mult: float, summary: str) -> bytes:
    import unicodedata
    W, H = 800, 340
    won = payout > stake
    border = "#10B981" if won else "#EF4444"
    img = Image.new("RGB", (W, H), "#060913")
    draw = ImageDraw.Draw(img)

    _draw_rounded_rect(draw, [12, 12, W - 12, H - 12], radius=24, fill="#0D1426", outline=border, width=4)
    _draw_rounded_rect(draw, [28, 28, W - 28, 96], radius=14, fill="#131D36", outline="#1E293B", width=2)

    f_title = _get_font(30)
    f_big = _get_font(28)
    f_sub = _get_font(18)

    clean_p = unicodedata.normalize("NFKD", str(player_name or "")).encode("ascii", "ignore").decode("ascii").strip() or "Player"
    res_label = "PEARLS" if res_type == "pearls" else "TICKETS"
    draw.text((46, 44), f"{game_type.upper()} ARENA", fill="#F8FAFC", font=f_title)

    # Status pill badge on top right
    badge_bg = "#064E3B" if won else "#7F1D1D"
    badge_txt = "WIN" if won else "LOSS"
    _draw_rounded_rect(draw, [W - 150, 38, W - 44, 84], radius=12, fill=badge_bg, outline=border, width=2)
    draw.text((W - 118, 48), badge_txt, fill=border, font=f_big)

    draw.text((46, 114), f"Player: {clean_p[:22]}   |   Stake: {stake:g} {res_label}", fill="#CBD5E1", font=f_sub)

    _draw_rounded_rect(draw, [36, 150, W - 190, 256], radius=16, fill="#111C33", outline="#334155", width=2)
    draw.text((56, 168), summary[:38], fill="#F8FAFC", font=f_big)
    net_diff = payout - stake
    net_str = f"+{net_diff:g}" if net_diff >= 0 else f"{net_diff:g}"
    draw.text((56, 214), f"Payout: {payout:g} {res_label} ({mult}x)  |  Net: {net_str}", fill="#10B981" if won else "#FCA5A5", font=f_sub)

    # Custom Game Artwork on the right
    ax, ay = W - 110, 203
    g = game_type.lower()
    if g in ("roulette", "wheel"):
        for r, col in [(46, "#F59E0B"), (36, "#EF4444"), (24, "#10B981"), (10, "#F8FAFC")]:
            draw.ellipse([ax - r, ay - r, ax + r, ay + r], outline=col, width=4)
    elif g == "towers":
        for row_i in range(4):
            for col_i in range(3):
                bx = (W - 160) + col_i * 34
                by = 158 + row_i * 23
                fill_c = "#10B981" if (won and row_i >= 1 and col_i == 1) else ("#EF4444" if (not won and row_i == 2 and col_i == 1) else "#1E293B")
                _draw_rounded_rect(draw, [bx, by, bx + 28, by + 18], radius=4, fill=fill_c, outline="#475569", width=1)
    elif g == "crash":
        pts = [(W - 165, 240), (W - 135, 225), (W - 105, 195), (W - 65, 162)]
        draw.line(pts, fill=border, width=4)
        draw.ellipse([W - 71, 156, W - 59, 168], fill="#F59E0B")
    elif g == "coinflip":
        draw.ellipse([ax - 40, ay - 40, ax + 40, ay + 40], fill="#78350F", outline="#F59E0B", width=4)
        draw.text((ax - 12, ay - 16), "O", fill="#FDE68A", font=f_title)
    else:
        _draw_rounded_rect(draw, [W - 165, 160, W - 55, 246], radius=12, fill="#064E3B", outline="#10B981", width=3)
        draw.line([(W - 110, 160), (W - 110, 246)], fill="#34D399", width=2)
        draw.ellipse([ax - 12, ay - 12, ax + 12, ay + 12], fill="#FFFFFF")

    draw.text((46, 286), "Ordinal Legacy Bet Arena  •  Provably Fair", fill="#64748B", font=f_sub)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
