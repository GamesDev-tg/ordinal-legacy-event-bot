import io
import math
import os
import unicodedata
from typing import Dict, Any, Optional, Tuple
from PIL import Image, ImageDraw, ImageFont

# 2x Supersampling for razor-sharp anti-aliased edges and curves
SS = 2

_FONT_CANDIDATES_BOLD = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
]
_FONT_CANDIDATES_REG = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
]


def _find_font(candidates) -> Optional[str]:
    for path in candidates:
        if os.path.exists(path):
            return path
    return None


_BOLD_PATH = _find_font(_FONT_CANDIDATES_BOLD)
_REG_PATH = _find_font(_FONT_CANDIDATES_REG)


def _get_font(size: int, bold: bool = False):
    px = size * SS
    path = _BOLD_PATH if bold else _REG_PATH
    if path:
        try:
            return ImageFont.truetype(path, size=px)
        except Exception:
            pass
    try:
        return ImageFont.load_default(size=px)
    except TypeError:
        return ImageFont.load_default()


def _clean_text(val: Any, fallback: str = "Player") -> str:
    raw = str(val or "").strip()
    cleaned = unicodedata.normalize("NFKC", raw)
    safe = "".join(ch for ch in cleaned if 32 <= ord(ch) <= 126 or (160 <= ord(ch) <= 591))
    safe = " ".join(safe.split()).strip()
    return safe or fallback


def _draw_rr(draw: ImageDraw.ImageDraw, xy, radius: int, fill=None, outline=None, width: int = 2):
    x0, y0, x1, y1 = [v * SS for v in xy]
    draw.rounded_rectangle(
        [x0, y0, x1, y1],
        radius=radius * SS,
        fill=fill,
        outline=outline,
        width=width * SS if outline else 0,
    )


def _draw_text(draw: ImageDraw.ImageDraw, pos: Tuple[int, int], text: str, fill, font, anchor: str = "lt"):
    draw.text((pos[0] * SS, pos[1] * SS), text, fill=fill, font=font, anchor=anchor)


def _draw_centered_pill(draw: ImageDraw.ImageDraw, xy, radius: int, fill, outline, text: str, text_fill, font, width: int = 2):
    _draw_rr(draw, xy, radius=radius, fill=fill, outline=outline, width=width)
    cx = (xy[0] + xy[2]) // 2
    cy = (xy[1] + xy[3]) // 2
    draw.text((cx * SS, cy * SS), text, fill=text_fill, font=font, anchor="mm")


def _draw_vertical_gradient(img: Image.Image, top_rgb: Tuple[int, int, int], bot_rgb: Tuple[int, int, int]):
    w, h = img.size
    draw = ImageDraw.Draw(img)
    for y in range(0, h, 2):
        t = y / max(1, h - 1)
        r = int(top_rgb[0] + (bot_rgb[0] - top_rgb[0]) * t)
        g = int(top_rgb[1] + (bot_rgb[1] - top_rgb[1]) * t)
        b = int(top_rgb[2] + (bot_rgb[2] - top_rgb[2]) * t)
        draw.line([(0, y), (w, y)], fill=(r, g, b), width=2)


def _draw_pearl_icon(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int = 18):
    cxs, cys, rs = cx * SS, cy * SS, r * SS
    draw.ellipse([cxs - rs, cys - rs, cxs + rs, cys + rs], fill="#7E22CE", outline="#D8B4FE", width=2 * SS)
    r2 = int(r * 0.72) * SS
    draw.ellipse([cxs - r2, cys - r2, cxs + r2, cys + r2], fill="#A855F7")
    hr = max(3, r // 4) * SS
    hx, hy = (cx - r // 3) * SS, (cy - r // 3) * SS
    draw.ellipse([hx - hr, hy - hr, hx + hr, hy + hr], fill="#F3E8FF")


def _draw_ticket_icon(draw: ImageDraw.ImageDraw, cx: int, cy: int):
    _draw_rr(draw, [cx - 20, cy - 12, cx + 20, cy + 12], radius=5, fill="#B45309", outline="#FDE68A", width=2)
    draw.line([((cx - 7) * SS, (cy - 10) * SS), ((cx - 7) * SS, (cy + 10) * SS)], fill="#FDE68A", width=2 * SS)
    _draw_text(draw, (cx + 6, cy), "T", "#FEF3C7", _get_font(13, bold=True), anchor="mm")


def _draw_die_face(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    size: int,
    value: int,
    bg_color: str,
    pip_color: str = "#FFFFFF",
    border_color: str = "#38BDF8",
):
    _draw_rr(draw, [x + 5, y + 7, x + size + 5, y + size + 7], radius=20, fill="#020617")
    _draw_rr(draw, [x, y, x + size, y + size], radius=20, fill=bg_color, outline=border_color, width=3)
    _draw_rr(draw, [x + 6, y + 6, x + size - 6, y + size - 6], radius=14, fill=None, outline="#334155", width=1)
    cx, cy = x + size // 2, y + size // 2
    off = size // 4
    r = max(6, size // 10) * SS
    pip_positions = {
        1: [(cx, cy)],
        2: [(cx - off, cy - off), (cx + off, cy + off)],
        3: [(cx - off, cy - off), (cx, cy), (cx + off, cy + off)],
        4: [(cx - off, cy - off), (cx + off, cy - off), (cx - off, cy + off), (cx + off, cy + off)],
        5: [(cx - off, cy - off), (cx + off, cy - off), (cx, cy), (cx - off, cy + off), (cx + off, cy + off)],
        6: [(cx - off, cy - off), (cx + off, cy - off), (cx - off, cy), (cx + off, cy), (cx - off, cy + off), (cx + off, cy + off)],
    }
    for px, py in pip_positions.get(int(value), [(cx, cy)]):
        pxs, pys = px * SS, py * SS
        draw.ellipse([pxs - r, pys - r, pxs + r, pys + r], fill=pip_color)


def _finalize_png(img: Image.Image, target_w: int, target_h: int) -> bytes:
    out = img.resize((target_w, target_h), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _status_theme(stake: float, payout: float) -> Tuple[str, str, str, str]:
    """Returns (badge_text, header_text, accent_hex, badge_bg_hex)."""
    if payout > stake:
        return "WIN", "VICTORY!", "#10B981", "#064E3B"
    if stake > 0 and abs(payout - stake) < 0.01:
        return "DRAW", "STAKE REFUNDED", "#38BDF8", "#0C4A6E"
    if payout > 0:
        return "PARTIAL", "PARTIAL RETURN", "#F59E0B", "#78350F"
    return "LOSS", "HOUSE WON", "#EF4444", "#7F1D1D"


def generate_profile_banner(wallet: Dict[str, Any], matches_played: int = 0, matches_won: int = 0) -> bytes:
    W, H = 880, 460
    img = Image.new("RGB", (W * SS, H * SS), "#050914")
    _draw_vertical_gradient(img, (12, 20, 44), (5, 9, 18))
    draw = ImageDraw.Draw(img)

    # Outer frame + top accent bar
    _draw_rr(draw, [14, 14, W - 14, H - 14], radius=24, fill="#0A1224", outline="#1E293B", width=3)
    _draw_rr(draw, [28, 28, W - 28, 108], radius=16, fill="#111E3A", outline="#38BDF8", width=2)

    f_title = _get_font(26, bold=True)
    f_sub = _get_font(16, bold=False)
    f_label = _get_font(14, bold=True)
    f_big = _get_font(38, bold=True)
    f_med = _get_font(22, bold=True)
    f_small = _get_font(14, bold=False)

    fname = _clean_text(wallet.get("first_name") or wallet.get("username"), f"Player_{wallet.get('telegram_id')}")[:24]
    uid = wallet.get("telegram_id", "")

    _draw_text(draw, (48, 44), "ORDINAL LEGACY  |  BET ARENA VAULT", "#F59E0B", f_title)
    _draw_text(draw, (48, 78), f"Player: {fname}   |   ID: {uid}", "#BAE6FD", f_sub)

    win_rate = round((matches_won / matches_played) * 100, 1) if matches_played > 0 else 0.0
    _draw_centered_pill(
        draw,
        [W - 220, 46, W - 46, 90],
        radius=12,
        fill="#0F2942",
        outline="#38BDF8",
        text=f"WIN RATE {win_rate}%",
        text_fill="#7DD3FC",
        font=_get_font(15, bold=True),
    )

    # Pearls Card
    p_bal = float(wallet.get("pearls_balance", 0) or 0)
    p_lock = float(wallet.get("pearls_locked", 0) or 0)
    p_dep = float(wallet.get("total_pearls_deposited", 0) or 0)
    p_won = float(wallet.get("total_pearls_won", 0) or 0)

    _draw_rr(draw, [28, 126, 428, 282], radius=18, fill="#151B36", outline="#A855F7", width=2)
    _draw_pearl_icon(draw, 62, 156, 15)
    _draw_text(draw, (88, 148), "PEARLS BALANCE", "#D8B4FE", f_label)
    _draw_text(draw, (48, 184), f"{p_bal:,.0f}" if p_bal == int(p_bal) else f"{p_bal:,.2f}", "#FFFFFF", f_big)
    _draw_text(draw, (48, 244), f"Total Won: +{p_won:g}", "#34D399", f_small)
    _draw_text(draw, (240, 244), f"In Bets: {p_lock:g}", "#C4B5FD", f_small)

    # Tickets Card
    t_bal = float(wallet.get("tickets_balance", 0) or 0)
    t_lock = float(wallet.get("tickets_locked", 0) or 0)
    t_dep = float(wallet.get("total_tickets_deposited", 0) or 0)
    t_won = float(wallet.get("total_tickets_won", 0) or 0)

    _draw_rr(draw, [452, 126, W - 28, 282], radius=18, fill="#1E1A30", outline="#F59E0B", width=2)
    _draw_ticket_icon(draw, 490, 156)
    _draw_text(draw, (520, 148), "TICKETS BALANCE", "#FDE68A", f_label)
    _draw_text(draw, (472, 184), f"{t_bal:,.0f}" if t_bal == int(t_bal) else f"{t_bal:,.2f}", "#FFFFFF", f_big)
    _draw_text(draw, (472, 244), f"Total Won: +{t_won:g}", "#34D399", f_small)
    _draw_text(draw, (664, 244), f"In Bets: {t_lock:g}", "#FCD34D", f_small)

    # Bottom Stats Strip
    _draw_rr(draw, [28, 300, W - 28, 390], radius=16, fill="#0D162B", outline="#334155", width=2)
    _draw_text(draw, (54, 316), "MATCHES PLAYED", "#94A3B8", f_label)
    _draw_text(draw, (54, 344), f"{matches_played}", "#F8FAFC", f_med)

    _draw_text(draw, (310, 316), "VICTORIES", "#94A3B8", f_label)
    _draw_text(draw, (310, 344), f"{matches_won} / {matches_played}", "#34D399", f_med)

    _draw_text(draw, (560, 316), "TOTAL DEPOSITED", "#94A3B8", f_label)
    _draw_text(draw, (560, 344), f"{p_dep:g} P  |  {t_dep:g} T", "#38BDF8", f_med)

    # Footer
    _draw_text(draw, (44, 412), "Deposit ID: 8687313323 (@OrdinaL_Finance)  |  PvP 1.80x  |  House Bot 1.90x", "#64748B", f_small)

    return _finalize_png(img, W, H)


def generate_dice_result_banner(player_name: str, res_type: str, stake: float, payout: float, won: bool, outcome: Dict[str, Any]) -> bytes:
    W, H = 880, 420
    badge_txt, _, border, badge_bg = _status_theme(stake, payout)
    img = Image.new("RGB", (W * SS, H * SS), "#050914")
    _draw_vertical_gradient(img, (8, 30, 24) if won else (32, 10, 18), (5, 9, 18))
    draw = ImageDraw.Draw(img)

    _draw_rr(draw, [14, 14, W - 14, H - 14], radius=24, fill="#0A1224", outline=border, width=4)
    _draw_rr(draw, [28, 28, W - 28, 104], radius=16, fill="#111C35", outline="#1E293B", width=2)

    f_title = _get_font(28, bold=True)
    f_med = _get_font(20, bold=True)
    f_sub = _get_font(16, bold=False)

    res_label = "PEARLS" if res_type == "pearls" else "TICKETS"
    clean_p = _clean_text(player_name, "Player")[:22]
    status_txt = f"YOU WON +{payout:g} {res_label}!" if won else f"HOUSE WON (-{stake:g} {res_label})"
    _draw_text(draw, (48, 42), status_txt, "#34D399" if won else "#F87171", f_title)

    choice = str(outcome.get("choice", "high")).upper()
    _draw_text(draw, (48, 76), f"Player: {clean_p}  |  1d6 DICE ({choice})  |  Stake: {stake:g} {res_label}", "#CBD5E1", f_sub)

    _draw_centered_pill(draw, [W - 170, 44, W - 46, 90], radius=12, fill=badge_bg, outline=border, text=badge_txt, text_fill=border, font=_get_font(22, bold=True))

    if choice in ("HIGH", "LOW") and "player_roll" in outcome and "bot_roll" in outcome:
        p_roll = int(outcome.get("player_roll", 1))
        b_roll = int(outcome.get("bot_roll", 1))
        _draw_text(draw, (250, 136), "YOUR DIE", "#38BDF8", f_med, anchor="mm")
        _draw_die_face(draw, 186, 160, 128, p_roll, "#1E293B", "#FFFFFF", "#38BDF8")

        _draw_text(draw, (440, 224), "VS", "#F59E0B", _get_font(32, bold=True), anchor="mm")

        _draw_text(draw, (630, 136), "BOT DIE", "#F59E0B", f_med, anchor="mm")
        _draw_die_face(draw, 566, 160, 128, b_roll, "#1E293B", "#FDE68A", "#F59E0B")
    else:
        roll = int(outcome.get("roll", 1))
        parity = str(outcome.get("parity", "odd" if roll % 2 else "even")).upper()
        zone = "HIGH (4-6)" if roll >= 4 else "LOW (1-3)"
        _draw_text(draw, (440, 134), f"ROLLED: {roll}   |   {zone}   |   {parity}", "#38BDF8", f_med, anchor="mm")
        _draw_die_face(draw, 376, 154, 128, roll, "#1E293B", "#FFFFFF", border)

        # 1..6 number strip at bottom
        for n in range(1, 7):
            bx = 248 + (n - 1) * 66
            active = (n == roll)
            _draw_centered_pill(
                draw,
                [bx, 304, bx + 54, 344],
                radius=10,
                fill=border if active else "#131D36",
                outline=border if active else "#334155",
                text=str(n),
                text_fill="#050914" if active else "#94A3B8",
                font=_get_font(18, bold=True),
            )

    _draw_text(draw, (48, 372), "Ordinal Legacy Bet Arena  |  Telegram Live Dice (CSPRNG Verified)", "#64748B", _get_font(14))

    return _finalize_png(img, W, H)


def _draw_game_artwork(draw: ImageDraw.ImageDraw, game_type: str, won: bool, border: str, outcome: Optional[Dict[str, Any]] = None):
    g = game_type.lower()
    cx, cy = 710, 224

    _draw_rr(draw, [604, 130, 816, 318], radius=18, fill="#0D172E", outline="#334155", width=2)

    if g == "coinflip":
        landed = str((outcome or {}).get("landed", "heads")).upper()
        cxs, cys = cx * SS, (cy - 6) * SS
        r1, r2 = 58 * SS, 46 * SS
        draw.ellipse([cxs - r1, cys - r1, cxs + r1, cys + r1], fill="#92400E", outline="#FBBF24", width=4 * SS)
        draw.ellipse([cxs - r2, cys - r2, cxs + r2, cys + r2], fill="#B45309", outline="#FDE68A", width=2 * SS)
        # Specular arc highlight
        draw.arc([cxs - r2 + 6 * SS, cys - r2 + 6 * SS, cxs + r2 - 6 * SS, cys + r2 - 6 * SS], start=200, end=290, fill="#FEF3C7", width=3 * SS)
        letter = "H" if landed == "HEADS" else "T"
        draw.text((cxs, cys), letter, fill="#FEF3C7", font=_get_font(42, bold=True), anchor="mm")
        _draw_text(draw, (cx, 296), landed, "#FDE68A", _get_font(14, bold=True), anchor="mm")

    elif g == "wheel":
        colors = ["#EF4444", "#F59E0B", "#10B981", "#3B82F6", "#8B5CF6", "#EC4899", "#14B8A6", "#F97316"]
        r = 62 * SS
        cxs, cys = cx * SS, (cy + 4) * SS
        for i, col in enumerate(colors):
            draw.pieslice([cxs - r, cys - r, cxs + r, cys + r], start=i * 45, end=(i + 1) * 45, fill=col, outline="#0B1324", width=2 * SS)
        hub = 22 * SS
        draw.ellipse([cxs - hub, cys - hub, cxs + hub, cys + hub], fill="#0F172A", outline="#F8FAFC", width=3 * SS)
        mult_txt = f"{(outcome or {}).get('multiplier', '')}x" if (outcome or {}).get("multiplier") is not None else "SPIN"
        draw.text((cxs, cys), mult_txt, fill="#F8FAFC", font=_get_font(13, bold=True), anchor="mm")
        draw.polygon([(cxs, (cy - 50) * SS), ((cx - 10) * SS, (cy - 70) * SS), ((cx + 10) * SS, (cy - 70) * SS)], fill="#F8FAFC")

    elif g == "crash":
        for gy in [164, 200, 236, 272]:
            draw.line([(624 * SS, gy * SS), (796 * SS, gy * SS)], fill="#1E293B", width=1 * SS)
        # Target line
        draw.line([(624 * SS, 208 * SS), (796 * SS, 208 * SS)], fill="#38BDF8", width=2 * SS)
        _draw_text(draw, (628, 192), "TARGET", "#38BDF8", _get_font(11, bold=True))
        pts = [(626, 278), (662, 270), (696, 250), (732, 214), (768, 168), (788, 150)]
        pts_s = [(px * SS, py * SS) for px, py in pts]
        draw.line(pts_s, fill=border, width=5 * SS)
        ex, ey = pts_s[-1]
        er = 11 * SS
        draw.ellipse([ex - er, ey - er, ex + er, ey + er], fill="#F59E0B", outline="#FFFFFF", width=2 * SS)
        cp = (outcome or {}).get("crash_point", "")
        if cp:
            _draw_text(draw, (cx, 296), f"CRASHED @ {cp}x", border, _get_font(13, bold=True), anchor="mm")

    elif g == "rps":
        p_move = str((outcome or {}).get("player_move", "ROCK")).upper()[:8]
        b_move = str((outcome or {}).get("bot_move", "SCISSORS")).upper()[:8]
        _draw_centered_pill(draw, [624, 152, 796, 198], radius=12, fill="#1E293B", outline="#38BDF8", text=f"YOU: {p_move}", text_fill="#7DD3FC", font=_get_font(15, bold=True))
        _draw_text(draw, (cx, 224), "VS", "#F59E0B", _get_font(20, bold=True), anchor="mm")
        _draw_centered_pill(draw, [624, 250, 796, 296], radius=12, fill="#1E293B", outline="#F59E0B", text=f"BOT: {b_move}", text_fill="#FDE68A", font=_get_font(15, bold=True))

    elif g == "mines":
        for row_i in range(3):
            for col_i in range(3):
                bx = 648 + col_i * 44
                by = 160 + row_i * 44
                is_center = (row_i == 1 and col_i == 1)
                fill_c = "#065F46" if (won and is_center) else ("#7F1D1D" if (not won and is_center) else "#1E293B")
                out_c = "#10B981" if (won and is_center) else ("#EF4444" if (not won and is_center) else "#475569")
                _draw_rr(draw, [bx, by, bx + 36, by + 36], radius=8, fill=fill_c, outline=out_c, width=2)

    else:
        _draw_centered_pill(draw, [628, 188, 792, 260], radius=16, fill="#13223F", outline=border, text=g[:8].upper(), text_fill="#F8FAFC", font=_get_font(22, bold=True))


def generate_game_result_banner(
    game_type: str,
    player_name: str,
    res_type: str,
    stake: float,
    payout: float,
    mult: float,
    summary: str,
    outcome: Optional[Dict[str, Any]] = None,
) -> bytes:
    W, H = 880, 400
    won = payout > stake
    badge_txt, _, border, badge_bg = _status_theme(stake, payout)

    img = Image.new("RGB", (W * SS, H * SS), "#050914")
    _draw_vertical_gradient(img, (8, 28, 24) if won else (30, 10, 16), (5, 9, 18))
    draw = ImageDraw.Draw(img)

    _draw_rr(draw, [14, 14, W - 14, H - 14], radius=24, fill="#0A1224", outline=border, width=4)
    _draw_rr(draw, [28, 28, W - 28, 102], radius=16, fill="#121E38", outline="#1E293B", width=2)

    f_title = _get_font(28, bold=True)
    f_big = _get_font(24, bold=True)
    f_sub = _get_font(16, bold=False)
    f_small = _get_font(14, bold=False)

    clean_p = _clean_text(player_name, "Player")[:22]
    res_label = "PEARLS" if res_type == "pearls" else "TICKETS"
    _draw_text(draw, (48, 48), f"{game_type.upper()} ARENA", "#F8FAFC", f_title)

    _draw_centered_pill(draw, [W - 176, 42, W - 46, 88], radius=12, fill=badge_bg, outline=border, text=badge_txt, text_fill=border, font=_get_font(21, bold=True))

    _draw_text(draw, (48, 114), f"Player: {clean_p}   |   Stake: {stake:g} {res_label}", "#CBD5E1", f_sub)

    # Outcome detail card on left
    _draw_rr(draw, [36, 142, 582, 314], radius=18, fill="#111C33", outline="#334155", width=2)
    clean_summary = _clean_text(summary, f"Multiplier: {mult}x")[:38]
    _draw_text(draw, (58, 168), clean_summary, "#F8FAFC", f_big)

    net_diff = payout - stake
    net_str = f"+{net_diff:g}" if net_diff >= 0 else f"{net_diff:g}"
    _draw_text(draw, (58, 224), f"Payout: {payout:g} {res_label} ({mult}x)", border, _get_font(20, bold=True))
    _draw_text(draw, (58, 260), f"Net Profit/Loss: {net_str} {res_label}", "#94A3B8", f_sub)

    _draw_game_artwork(draw, game_type, won, border, outcome)

    _draw_text(draw, (48, 348), "Ordinal Legacy Bet Arena  |  Provably Fair Server CSPRNG", "#64748B", f_small)

    return _finalize_png(img, W, H)


def generate_game_animation_gif(game_type: str) -> bytes:
    """Generates a lightweight 6-frame animated GIF for Coinflip, Wheel, or Crash."""
    W, H = 360, 180
    frames = []
    f_title = _get_font(22)
    g = game_type.lower()
    for i in range(6):
        img = Image.new("RGB", (W, H), "#070B14")
        draw = ImageDraw.Draw(img)
        _draw_rounded_rect(draw, [8, 8, W - 8, H - 8], radius=16, fill="#0D1426", outline="#38BDF8", width=2)
        if g == "coinflip":
            w_scale = [36, 22, 8, 22, 36, 28][i]
            cx, cy = W // 2, 80
            draw.ellipse([cx - w_scale, cy - 36, cx + w_scale, cy + 36], fill="#B45309", outline="#F59E0B", width=3)
            draw.text((cx, H - 30), "FLIPPING COIN...", fill="#FDE68A", font=f_title, anchor="mm")
        elif g == "wheel":
            cx, cy = W // 2, 78
            colors = ["#EF4444", "#10B981", "#F59E0B", "#3B82F6"]
            for s in range(4):
                col = colors[(s + i) % 4]
                draw.pieslice([cx - 42, cy - 42, cx + 42, cy + 42], start=s * 90, end=(s + 1) * 90, fill=col, outline="#070B14")
            draw.polygon([(cx - 8, cy - 48), (cx + 8, cy - 48), (cx, cy - 36)], fill="#FFFFFF")
            draw.text((cx, H - 24), "SPINNING WHEEL...", fill="#F8FAFC", font=f_title, anchor="mm")
        else:
            pts = [(40 + k * 45, 130 - k * (12 + i * 2)) for k in range(i + 2)]
            if len(pts) >= 2:
                draw.line(pts, fill="#10B981", width=4)
            lx, ly = pts[-1]
            draw.ellipse([lx - 6, ly - 6, lx + 6, ly + 6], fill="#F59E0B")
            draw.text((W // 2, H - 24), "LAUNCHING...", fill="#34D399", font=f_title, anchor="mm")
        frames.append(img.convert("P", palette=Image.ADAPTIVE))

    buf = io.BytesIO()
    frames[0].save(buf, format="GIF", save_all=True, append_images=frames[1:], duration=110, loop=0)
    return buf.getvalue()
