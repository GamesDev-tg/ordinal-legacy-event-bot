import io
import math
import os
import unicodedata
from typing import Dict, Any, Optional, Tuple
from PIL import Image, ImageDraw, ImageFont

# Supersampling factor for crisp anti-aliased edges and shapes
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
    # Keep printable ASCII + common Latin characters; strip emojis/unsupported glyphs that render as boxes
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
    x, y = pos[0] * SS, pos[1] * SS
    draw.text((x, y), text, fill=fill, font=font, anchor=anchor)


def _draw_centered_pill(draw: ImageDraw.ImageDraw, xy, radius: int, fill, outline, text: str, text_fill, font):
    _draw_rr(draw, xy, radius=radius, fill=fill, outline=outline, width=2)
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
    # Subtle drop shadow
    _draw_rr(draw, [x + 4, y + 6, x + size + 4, y + size + 6], radius=18, fill="#030712")
    _draw_rr(draw, [x, y, x + size, y + size], radius=18, fill=bg_color, outline=border_color, width=3)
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


def generate_profile_banner(wallet: Dict[str, Any], matches_played: int = 0, matches_won: int = 0) -> bytes:
    W, H = 840, 440
    img = Image.new("RGB", (W * SS, H * SS), "#060B16")
    _draw_vertical_gradient(img, (10, 17, 36), (5, 9, 18))
    draw = ImageDraw.Draw(img)

    # Outer frame
    _draw_rr(draw, [14, 14, W - 14, H - 14], radius=22, fill="#0B1324", outline="#1E293B", width=3)
    # Header bar
    _draw_rr(draw, [28, 28, W - 28, 102], radius=14, fill="#111D38", outline="#38BDF8", width=2)

    f_title = _get_font(26, bold=True)
    f_sub = _get_font(16, bold=False)
    f_label = _get_font(14, bold=True)
    f_big = _get_font(38, bold=True)
    f_med = _get_font(22, bold=True)
    f_small = _get_font(14, bold=False)

    fname = _clean_text(wallet.get("first_name") or wallet.get("username"), f"Player_{wallet.get('telegram_id')}")[:24]
    uid = wallet.get("telegram_id", "")

    _draw_text(draw, (48, 44), "ORDINAL LEGACY  |  BET ARENA VAULT", "#F59E0B", f_title)
    _draw_text(draw, (48, 76), f"Player: {fname}   |   ID: {uid}", "#BAE6FD", f_sub)

    # Tier/Rank pill on header right
    win_rate = round((matches_won / matches_played) * 100, 1) if matches_played > 0 else 0.0
    _draw_centered_pill(
        draw,
        [W - 210, 44, W - 44, 86],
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

    _draw_rr(draw, [28, 120, 410, 266], radius=16, fill="#151B33", outline="#A855F7", width=2)
    _draw_text(draw, (48, 136), "PEARLS BALANCE", "#D8B4FE", f_label)
    _draw_text(draw, (48, 166), f"{p_bal:,.0f}" if p_bal == int(p_bal) else f"{p_bal:,.2f}", "#FFFFFF", f_big)
    _draw_text(draw, (48, 226), f"Total Won: +{p_won:g}", "#34D399", f_small)
    _draw_text(draw, (230, 226), f"In Bets: {p_lock:g}", "#C4B5FD", f_small)

    # Tickets Card
    t_bal = float(wallet.get("tickets_balance", 0) or 0)
    t_lock = float(wallet.get("tickets_locked", 0) or 0)
    t_dep = float(wallet.get("total_tickets_deposited", 0) or 0)
    t_won = float(wallet.get("total_tickets_won", 0) or 0)

    _draw_rr(draw, [430, 120, W - 28, 266], radius=16, fill="#1D1A2F", outline="#F59E0B", width=2)
    _draw_text(draw, (450, 136), "TICKETS BALANCE", "#FDE68A", f_label)
    _draw_text(draw, (450, 166), f"{t_bal:,.0f}" if t_bal == int(t_bal) else f"{t_bal:,.2f}", "#FFFFFF", f_big)
    _draw_text(draw, (450, 226), f"Total Won: +{t_won:g}", "#34D399", f_small)
    _draw_text(draw, (630, 226), f"In Bets: {t_lock:g}", "#FCD34D", f_small)

    # Stats Row
    _draw_rr(draw, [28, 284, W - 28, 370], radius=14, fill="#0D162B", outline="#334155", width=2)
    _draw_text(draw, (52, 298), "MATCHES PLAYED", "#94A3B8", f_label)
    _draw_text(draw, (52, 326), f"{matches_played}", "#F8FAFC", f_med)

    _draw_text(draw, (295, 298), "VICTORIES", "#94A3B8", f_label)
    _draw_text(draw, (295, 326), f"{matches_won} / {matches_played}", "#34D399", f_med)

    _draw_text(draw, (540, 298), "TOTAL DEPOSITED", "#94A3B8", f_label)
    _draw_text(draw, (540, 326), f"{p_dep:g} P  |  {t_dep:g} T", "#38BDF8", f_med)

    # Footer
    _draw_text(draw, (42, 392), "Deposit ID: 8687313323 (@OrdinaL_Finance)  |  PvP 1.80x  |  House Bot 1.90x", "#64748B", f_small)

    return _finalize_png(img, W, H)


def generate_dice_result_banner(player_name: str, res_type: str, stake: float, payout: float, won: bool, outcome: Dict[str, Any]) -> bytes:
    W, H = 840, 400
    img = Image.new("RGB", (W * SS, H * SS), "#060B16")
    _draw_vertical_gradient(img, (8, 28, 22) if won else (30, 10, 16), (6, 10, 18))
    draw = ImageDraw.Draw(img)

    border = "#10B981" if won else "#EF4444"
    _draw_rr(draw, [14, 14, W - 14, H - 14], radius=22, fill="#0B1324", outline=border, width=4)
    _draw_rr(draw, [28, 28, W - 28, 100], radius=14, fill="#111C33", outline="#1E293B", width=2)

    f_title = _get_font(28, bold=True)
    f_med = _get_font(20, bold=True)
    f_sub = _get_font(16, bold=False)

    res_label = "PEARLS" if res_type == "pearls" else "TICKETS"
    clean_p = _clean_text(player_name, "Player")[:20]
    status_txt = f"YOU WON +{payout:g} {res_label}!" if won else f"HOUSE WON (-{stake:g} {res_label})"
    _draw_text(draw, (46, 42), status_txt, "#34D399" if won else "#F87171", f_title)

    choice = str(outcome.get("choice", "high")).upper()
    _draw_text(draw, (46, 74), f"Player: {clean_p}  |  1d6 DICE ({choice})  |  Stake: {stake:g} {res_label}", "#CBD5E1", f_sub)

    _draw_centered_pill(
        draw,
        [W - 160, 42, W - 44, 86],
        radius=12,
        fill="#064E3B" if won else "#7F1D1D",
        outline=border,
        text="WIN" if won else "LOSS",
        text_fill="#34D399" if won else "#FCA5A5",
        font=_get_font(22, bold=True),
    )

    if choice in ("HIGH", "LOW") and "player_roll" in outcome and "bot_roll" in outcome:
        p_roll = int(outcome.get("player_roll", 1))
        b_roll = int(outcome.get("bot_roll", 1))
        _draw_text(draw, (240, 134), "YOUR DIE", "#38BDF8", f_med, anchor="mm")
        _draw_die_face(draw, 178, 158, 124, p_roll, "#1E293B", "#FFFFFF", "#38BDF8")

        _draw_text(draw, (420, 220), "VS", "#F59E0B", _get_font(30, bold=True), anchor="mm")

        _draw_text(draw, (600, 134), "BOT DIE", "#F59E0B", f_med, anchor="mm")
        _draw_die_face(draw, 538, 158, 124, b_roll, "#1E293B", "#FDE68A", "#F59E0B")
    else:
        roll = int(outcome.get("roll", 1))
        parity = str(outcome.get("parity", "odd" if roll % 2 else "even")).upper()
        zone = "HIGH (4-6)" if roll >= 4 else "LOW (1-3)"
        _draw_text(draw, (420, 134), f"ROLLED: {roll}  |  {zone}  |  {parity}", "#38BDF8", f_med, anchor="mm")
        _draw_die_face(draw, 358, 158, 124, roll, "#1E293B", "#FFFFFF", border)

    _draw_text(draw, (46, 344), "Ordinal Legacy Bet Arena  |  Telegram Live Dice (CSPRNG Verified)", "#64748B", _get_font(14))

    return _finalize_png(img, W, H)


def _draw_game_artwork(draw: ImageDraw.ImageDraw, game_type: str, won: bool, border: str, outcome: Optional[Dict[str, Any]] = None):
    g = game_type.lower()
    cx, cy = 685, 220

    # Backdrop card for artwork
    _draw_rr(draw, [588, 132, 782, 308], radius=18, fill="#0D172E", outline="#334155", width=2)

    if g == "coinflip":
        landed = str((outcome or {}).get("landed", "heads")).upper()
        # Outer coin glow & rim
        r1 = 56 * SS
        r2 = 46 * SS
        cxs, cys = cx * SS, cy * SS
        draw.ellipse([cxs - r1, cys - r1, cxs + r1, cys + r1], fill="#92400E", outline="#FBBF24", width=4 * SS)
        draw.ellipse([cxs - r2, cys - r2, cxs + r2, cys + r2], fill="#B45309", outline="#FDE68A", width=2 * SS)
        letter = "H" if landed == "HEADS" else "T"
        draw.text((cxs, cys - 4 * SS), letter, fill="#FEF3C7", font=_get_font(40, bold=True), anchor="mm")
        _draw_text(draw, (cx, 290), landed, "#FDE68A", _get_font(13, bold=True), anchor="mm")

    elif g == "wheel":
        colors = ["#EF4444", "#F59E0B", "#10B981", "#3B82F6", "#8B5CF6", "#EC4899", "#14B8A6", "#F97316"]
        r = 58 * SS
        cxs, cys = cx * SS, cy * SS
        for i, col in enumerate(colors):
            draw.pieslice([cxs - r, cys - r, cxs + r, cys + r], start=i * 45, end=(i + 1) * 45, fill=col, outline="#0B1324", width=2 * SS)
        hub = 16 * SS
        draw.ellipse([cxs - hub, cys - hub, cxs + hub, cys + hub], fill="#0F172A", outline="#F8FAFC", width=3 * SS)
        # Pointer triangle at top
        draw.polygon([(cxs, (cy - 48) * SS), ((cx - 10) * SS, (cy - 68) * SS), ((cx + 10) * SS, (cy - 68) * SS)], fill="#F8FAFC")

    elif g == "crash":
        # Grid lines
        for gy in [165, 200, 235, 270]:
            draw.line([(606 * SS, gy * SS), (764 * SS, gy * SS)], fill="#1E293B", width=1 * SS)
        # Curve
        pts = [(610, 274), (642, 266), (674, 248), (706, 218), (738, 176), (758, 154)]
        pts_s = [(px * SS, py * SS) for px, py in pts]
        draw.line(pts_s, fill=border, width=5 * SS)
        ex, ey = pts_s[-1]
        er = 10 * SS
        draw.ellipse([ex - er, ey - er, ex + er, ey + er], fill="#F59E0B", outline="#FFFFFF", width=2 * SS)

    elif g == "rps":
        p_move = str((outcome or {}).get("player_move", "ROCK")).upper()[:5]
        b_move = str((outcome or {}).get("bot_move", "SCIS")).upper()[:5]
        _draw_centered_pill(draw, [608, 156, 762, 198], radius=10, fill="#1E293B", outline="#38BDF8", text=f"YOU: {p_move}", text_fill="#7DD3FC", font=_get_font(15, bold=True))
        _draw_text(draw, (cx, 220), "VS", "#F59E0B", _get_font(18, bold=True), anchor="mm")
        _draw_centered_pill(draw, [608, 242, 762, 284], radius=10, fill="#1E293B", outline="#F59E0B", text=f"BOT: {b_move}", text_fill="#FDE68A", font=_get_font(15, bold=True))

    elif g == "mines":
        for row_i in range(3):
            for col_i in range(3):
                bx = 623 + col_i * 44
                by = 158 + row_i * 44
                is_center = (row_i == 1 and col_i == 1)
                fill_c = "#065F46" if (won and is_center) else ("#7F1D1D" if (not won and is_center) else "#1E293B")
                out_c = "#10B981" if (won and is_center) else ("#EF4444" if (not won and is_center) else "#475569")
                _draw_rr(draw, [bx, by, bx + 36, by + 36], radius=8, fill=fill_c, outline=out_c, width=2)

    else:
        # Generic sleek trophy / arena emblem
        _draw_centered_pill(
            draw,
            [612, 185, 758, 255],
            radius=16,
            fill="#13223F",
            outline=border,
            text=g[:8].upper(),
            text_fill="#F8FAFC",
            font=_get_font(20, bold=True),
        )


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
    W, H = 840, 380
    won = payout > stake
    border = "#10B981" if won else "#EF4444"

    img = Image.new("RGB", (W * SS, H * SS), "#060B16")
    _draw_vertical_gradient(img, (8, 26, 22) if won else (28, 10, 16), (6, 10, 18))
    draw = ImageDraw.Draw(img)

    _draw_rr(draw, [14, 14, W - 14, H - 14], radius=22, fill="#0B1324", outline=border, width=4)
    _draw_rr(draw, [28, 28, W - 28, 98], radius=14, fill="#121E38", outline="#1E293B", width=2)

    f_title = _get_font(28, bold=True)
    f_big = _get_font(26, bold=True)
    f_sub = _get_font(16, bold=False)
    f_small = _get_font(14, bold=False)

    clean_p = _clean_text(player_name, "Player")[:22]
    res_label = "PEARLS" if res_type == "pearls" else "TICKETS"
    _draw_text(draw, (48, 48), f"{game_type.upper()} ARENA", "#F8FAFC", f_title)

    # Centered WIN / LOSS pill
    _draw_centered_pill(
        draw,
        [W - 164, 40, W - 44, 86],
        radius=12,
        fill="#064E3B" if won else "#7F1D1D",
        outline=border,
        text="WIN" if won else "LOSS",
        text_fill="#34D399" if won else "#FCA5A5",
        font=_get_font(22, bold=True),
    )

    _draw_text(draw, (48, 114), f"Player: {clean_p}   |   Stake: {stake:g} {res_label}", "#CBD5E1", f_sub)

    # Outcome detail card on left
    _draw_rr(draw, [36, 146, 566, 294], radius=16, fill="#111C33", outline="#334155", width=2)
    clean_summary = _clean_text(summary, f"Multiplier: {mult}x")[:36]
    _draw_text(draw, (58, 170), clean_summary, "#F8FAFC", f_big)

    net_diff = payout - stake
    net_str = f"+{net_diff:g}" if net_diff >= 0 else f"{net_diff:g}"
    _draw_text(draw, (58, 224), f"Payout: {payout:g} {res_label} ({mult}x)", "#34D399" if won else "#FCA5A5", _get_font(20, bold=True))
    _draw_text(draw, (58, 256), f"Net Profit/Loss: {net_str} {res_label}", "#94A3B8", f_sub)

    _draw_game_artwork(draw, game_type, won, border, outcome)

    _draw_text(draw, (48, 330), "Ordinal Legacy Bet Arena  |  Provably Fair Server CSPRNG", "#64748B", f_small)

    return _finalize_png(img, W, H)
