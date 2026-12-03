import io
import math
import os
import unicodedata
from typing import Dict, Any, Optional, Tuple, List
from PIL import Image, ImageDraw, ImageFont

# 2x Supersampling for crisp PNG cards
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
_FONT_CACHE: Dict[Tuple[int, bool, int], Any] = {}


def _get_font(size: int, bold: bool = False, scale: int = SS):
    key = (size, bold, scale)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    px = max(8, int(size * scale))
    path = _BOLD_PATH if bold else _REG_PATH
    font = None
    if path:
        try:
            font = ImageFont.truetype(path, size=px)
        except Exception:
            font = None
    if font is None:
        try:
            font = ImageFont.load_default(size=px)
        except TypeError:
            font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def _clean_text(val: Any, fallback: str = "Player") -> str:
    raw = str(val or "").strip()
    cleaned = unicodedata.normalize("NFKC", raw)
    safe = "".join(ch for ch in cleaned if 32 <= ord(ch) <= 126 or (160 <= ord(ch) <= 591))
    safe = " ".join(safe.split()).strip()
    return safe or fallback


def _draw_rr(draw: ImageDraw.ImageDraw, xy, radius: int, fill=None, outline=None, width: int = 2, scale: int = SS):
    x0, y0, x1, y1 = [int(v * scale) for v in xy]
    draw.rounded_rectangle(
        [x0, y0, x1, y1],
        radius=int(radius * scale),
        fill=fill,
        outline=outline,
        width=int(width * scale) if outline else 0,
    )


def _draw_text(draw: ImageDraw.ImageDraw, pos: Tuple[float, float], text: str, fill, font, anchor: str = "lt", scale: int = SS):
    draw.text((int(pos[0] * scale), int(pos[1] * scale)), text, fill=fill, font=font, anchor=anchor)


def _draw_centered_pill(draw: ImageDraw.ImageDraw, xy, radius: int, fill, outline, text: str, text_fill, font, width: int = 2, scale: int = SS):
    _draw_rr(draw, xy, radius=radius, fill=fill, outline=outline, width=width, scale=scale)
    cx = (xy[0] + xy[2]) / 2.0
    cy = (xy[1] + xy[3]) / 2.0
    draw.text((int(cx * scale), int(cy * scale)), text, fill=text_fill, font=font, anchor="mm")


def _draw_vertical_gradient(img: Image.Image, top_rgb: Tuple[int, int, int], bot_rgb: Tuple[int, int, int], step: int = 2):
    w, h = img.size
    draw = ImageDraw.Draw(img)
    for y in range(0, h, step):
        t = y / max(1, h - 1)
        r = int(top_rgb[0] + (bot_rgb[0] - top_rgb[0]) * t)
        g = int(top_rgb[1] + (bot_rgb[1] - top_rgb[1]) * t)
        b = int(top_rgb[2] + (bot_rgb[2] - top_rgb[2]) * t)
        draw.line([(0, y), (w, y)], fill=(r, g, b), width=step)


def _draw_glow_orb(img: Image.Image, cx: int, cy: int, max_r: int, rgb: Tuple[int, int, int], alpha_max: int = 60, scale: int = SS):
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    cxs, cys = int(cx * scale), int(cy * scale)
    steps = 6
    for i in range(steps, 0, -1):
        r = int(max_r * scale * (i / steps))
        a = int(alpha_max * ((steps - i + 1) / steps) ** 1.7)
        od.ellipse([cxs - r, cys - r, cxs + r, cys + r], fill=(rgb[0], rgb[1], rgb[2], a))
    blended = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    img.paste(blended)


def _draw_pearl_icon(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int = 16, scale: int = SS):
    cxs, cys, rs = int(cx * scale), int(cy * scale), int(r * scale)
    draw.ellipse([cxs - rs, cys - rs, cxs + rs, cys + rs], fill="#6B21A8", outline="#E9D5FF", width=int(2 * scale))
    r2 = int(r * 0.74 * scale)
    draw.ellipse([cxs - r2, cys - r2, cxs + r2, cys + r2], fill="#A855F7")
    hr = max(2, int(r * 0.25 * scale))
    hx, hy = int((cx - r * 0.30) * scale), int((cy - r * 0.30) * scale)
    draw.ellipse([hx - hr, hy - hr, hx + hr, hy + hr], fill="#FAF5FF")


def _draw_ticket_icon(draw: ImageDraw.ImageDraw, cx: int, cy: int, scale: int = SS):
    _draw_rr(draw, [cx - 20, cy - 12, cx + 20, cy + 12], radius=5, fill="#B45309", outline="#FDE68A", width=2, scale=scale)
    draw.line([int((cx - 7) * scale), int((cy - 10) * scale), int((cx - 7) * scale), int((cy + 10) * scale)], fill="#FDE68A", width=int(2 * scale))
    _draw_text(draw, (cx + 6, cy), "T", "#FEF3C7", _get_font(13, bold=True, scale=scale), anchor="mm", scale=scale)


def _draw_die_face(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    size: int,
    value: int,
    bg_color: str,
    pip_color: str = "#FFFFFF",
    border_color: str = "#38BDF8",
    scale: int = SS,
):
    _draw_rr(draw, [x + 4, y + 6, x + size + 4, y + size + 6], radius=18, fill="#020617", scale=scale)
    _draw_rr(draw, [x, y, x + size, y + size], radius=18, fill=bg_color, outline=border_color, width=3, scale=scale)
    _draw_rr(draw, [x + 5, y + 5, x + size - 5, y + size - 5], radius=13, fill=None, outline="#334155", width=1, scale=scale)
    cx, cy = x + size / 2.0, y + size / 2.0
    off = size / 4.0
    r = max(4, int((size / 10.5) * scale))
    pip_positions = {
        1: [(cx, cy)],
        2: [(cx - off, cy - off), (cx + off, cy + off)],
        3: [(cx - off, cy - off), (cx, cy), (cx + off, cy + off)],
        4: [(cx - off, cy - off), (cx + off, cy - off), (cx - off, cy + off), (cx + off, cy + off)],
        5: [(cx - off, cy - off), (cx + off, cy - off), (cx, cy), (cx - off, cy + off), (cx + off, cy + off)],
        6: [(cx - off, cy - off), (cx + off, cy - off), (cx - off, cy), (cx + off, cy), (cx - off, cy + off), (cx + off, cy + off)],
    }
    for px, py in pip_positions.get(int(value), [(cx, cy)]):
        pxs, pys = int(px * scale), int(py * scale)
        draw.ellipse([pxs - r, pys - r, pxs + r, pys + r], fill=pip_color)


def _status_theme(stake: float, payout: float) -> Tuple[str, str, str, str, Tuple[int, int, int]]:
    """Returns (badge_text, header_text, accent_hex, badge_bg_hex, glow_rgb)."""
    if payout > stake:
        return "WIN", "VICTORY!", "#10B981", "#064E3B", (16, 185, 129)
    if stake > 0 and abs(payout - stake) < 0.01:
        return "DRAW", "STAKE REFUNDED", "#38BDF8", "#0C4A6E", (56, 189, 248)
    if payout > 0:
        return "PARTIAL", "PARTIAL RETURN", "#F59E0B", "#78350F", (245, 158, 11)
    return "LOSS", "HOUSE WON", "#EF4444", "#7F1D1D", (239, 68, 68)


def _finalize_png(img: Image.Image, target_w: int, target_h: int) -> bytes:
    out = img.resize((target_w, target_h), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _encode_gif(frames: List[Image.Image], durations: List[int]) -> bytes:
    p_frames = [f.convert("P", palette=Image.Palette.ADAPTIVE, colors=128) for f in frames]
    buf = io.BytesIO()
    p_frames[0].save(
        buf,
        format="GIF",
        save_all=True,
        append_images=p_frames[1:],
        duration=durations,
        loop=0,
        optimize=True,
    )
    return buf.getvalue()


# ===========================================================================
# 1. LIVE ANIMATED LOGO GIF (Sent on /start and /bet Hub)
# ===========================================================================
def generate_live_logo_gif() -> bytes:
    """Generates a sleek 14-frame looping neon animated logo for Ordinal Legacy Bet Arena."""
    W, H = 640, 320
    frames: List[Image.Image] = []
    n_frames = 14

    f_brand = _get_font(30, bold=True, scale=1)
    f_sub = _get_font(15, bold=True, scale=1)
    f_pill = _get_font(13, bold=True, scale=1)
    f_foot = _get_font(12, bold=False, scale=1)

    for fi in range(n_frames):
        phase = (fi / n_frames) * 2 * math.pi
        img = Image.new("RGB", (W, H), "#050914")
        _draw_vertical_gradient(img, (12, 22, 50), (5, 8, 18), step=2)

        # Pulsing radial neon auras
        pulse = 0.5 + 0.5 * math.sin(phase)
        _draw_glow_orb(img, 145, 158, int(92 + 16 * pulse), (245, 158, 11), alpha_max=72, scale=1)
        _draw_glow_orb(img, 480, 120, int(85 + 14 * math.cos(phase)), (168, 85, 247), alpha_max=48, scale=1)
        _draw_glow_orb(img, 450, 230, int(70 + 10 * pulse), (56, 189, 248), alpha_max=40, scale=1)

        draw = ImageDraw.Draw(img)

        # Outer neon border
        _draw_rr(draw, [10, 10, W - 10, H - 10], radius=22, fill=None, outline="#1E3A5F", width=3, scale=1)
        _draw_rr(draw, [16, 16, W - 16, H - 16], radius=18, fill=None, outline="#F59E0B" if fi % 2 == 0 else "#FBBF24", width=1, scale=1)

        # Left Emblem: Animated Ordinal Legacy Triangular Crest + Orbiting Sparks
        ecx, ecy = 145, 158
        # Outer rotating segmented halo ring
        for seg in range(6):
            a0 = int((fi * (360 / n_frames) + seg * 60) % 360)
            draw.arc([ecx - 82, ecy - 82, ecx + 82, ecy + 82], start=a0, end=a0 + 36, fill="#38BDF8" if seg % 2 == 0 else "#F59E0B", width=4)

        # Inner dark emblem disc
        draw.ellipse([ecx - 68, ecy - 68, ecx + 68, ecy + 68], fill="#0B1328", outline="#FBBF24", width=3)

        # Metallic Triangle Crest (signature Ordinal Legacy motif)
        tri_r = 46 + int(2 * pulse)
        tri_pts = [
            (ecx, ecy - tri_r),
            (ecx - int(tri_r * 0.92), ecy + int(tri_r * 0.62)),
            (ecx + int(tri_r * 0.92), ecy + int(tri_r * 0.62)),
        ]
        draw.polygon(tri_pts, fill="#065F46", outline="#34D399", width=3)
        inner_r = 26
        inner_pts = [
            (ecx, ecy - inner_r + 4),
            (ecx - int(inner_r * 0.85), ecy + int(inner_r * 0.58) + 2),
            (ecx + int(inner_r * 0.85), ecy + int(inner_r * 0.58) + 2),
        ]
        draw.polygon(inner_pts, fill="#F59E0B", outline="#FEF3C7", width=2)
        # Glowing center core
        cr = 8 + int(2 * pulse)
        draw.ellipse([ecx - cr, ecy + 4 - cr, ecx + cr, ecy + 4 + cr], fill="#FFFFFF")

        # Orbiting golden spark dots
        for k in range(8):
            ang = phase + (k * math.pi / 4.0)
            rad = 94 + 5 * math.sin(phase * 2 + k)
            sx = int(ecx + math.cos(ang) * rad)
            sy = int(ecy + math.sin(ang) * rad)
            sr = 3 if k % 2 == 0 else 2
            draw.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill="#FDE68A" if k % 2 == 0 else "#7DD3FC")

        # Right Branding Panel
        rx = 266
        _draw_centered_pill(draw, [rx, 42, rx + 132, 68], radius=12, fill="#064E3B", outline="#10B981", text="LIVE ARENA", text_fill="#34D399", font=f_pill, width=2, scale=1)
        _draw_centered_pill(draw, [rx + 144, 42, rx + 340, 68], radius=12, fill="#1E1B4B", outline="#A855F7", text="PROVABLY FAIR CSPRNG", text_fill="#D8B4FE", font=f_pill, width=2, scale=1)

        _draw_text(draw, (rx, 88), "ORDINAL LEGACY", "#FFFFFF", f_brand, scale=1)
        _draw_text(draw, (rx, 126), "BET ARENA & VAULT", "#F59E0B", _get_font(22, bold=True, scale=1), scale=1)

        # Feature chips
        _draw_centered_pill(draw, [rx, 166, W - 34, 212], radius=12, fill="#0E1830", outline="#334155", text="PvP DUELS 1.80x  |  HOUSE BOT 1.90x", text_fill="#7DD3FC", font=_get_font(13, bold=True, scale=1), width=2, scale=1)

        # Mini game tags
        tags = [("DICE", "#38BDF8"), ("FLIP", "#F59E0B"), ("MINES", "#10B981"), ("CRASH", "#EF4444"), ("HI-LO", "#A855F7")]
        tx = rx
        for label, col in tags:
            tw = 62
            _draw_centered_pill(draw, [tx, 228, tx + tw, 256], radius=8, fill="#111C33", outline=col, text=label, text_fill="#F8FAFC", font=_get_font(11, bold=True, scale=1), width=1, scale=1)
            tx += tw + 8

        # Footer
        _draw_text(draw, (rx, 276), "Pearls & Tickets  |  Instant Payouts  |  10 Live Games", "#94A3B8", f_foot, scale=1)

        frames.append(img)

    return _encode_gif(frames, [90] * n_frames)


# ===========================================================================
# 2. LUXURY PROFILE / VAULT BANNER (2x Supersampled PNG)
# ===========================================================================
def generate_profile_banner(wallet: Dict[str, Any], matches_played: int = 0, matches_won: int = 0) -> bytes:
    W, H = 880, 480
    img = Image.new("RGB", (W * SS, H * SS), "#050914")
    _draw_vertical_gradient(img, (14, 24, 52), (5, 9, 18))
    _draw_glow_orb(img, 180, 120, 160, (168, 85, 247), alpha_max=45)
    _draw_glow_orb(img, 700, 130, 160, (245, 158, 11), alpha_max=45)
    draw = ImageDraw.Draw(img)

    # Outer frame
    _draw_rr(draw, [14, 14, W - 14, H - 14], radius=24, fill="#0A1224", outline="#1E3A5F", width=3)
    # Header bar
    _draw_rr(draw, [28, 28, W - 28, 116], radius=16, fill="#111E3A", outline="#38BDF8", width=2)

    f_title = _get_font(24, bold=True)
    f_sub = _get_font(15, bold=False)
    f_label = _get_font(13, bold=True)
    f_big = _get_font(38, bold=True)
    f_med = _get_font(22, bold=True)
    f_small = _get_font(14, bold=False)

    fname = _clean_text(wallet.get("first_name") or wallet.get("username"), f"Player_{wallet.get('telegram_id')}")[:22]
    uid = wallet.get("telegram_id", "")
    initial = (fname[0] if fname else "P").upper()

    # Avatar monogram circle
    acx, acy, ar = 74 * SS, 72 * SS, 28 * SS
    draw.ellipse([acx - ar, acy - ar, acx + ar, acy + ar], fill="#1E1B4B", outline="#F59E0B", width=3 * SS)
    draw.text((acx, acy), initial, fill="#FEF3C7", font=_get_font(26, bold=True), anchor="mm")

    _draw_text(draw, (118, 44), f"{fname.upper()}", "#FFFFFF", f_title)
    _draw_text(draw, (118, 76), f"ORDINAL LEGACY ARENA  |  ID: {uid}", "#7DD3FC", f_sub)

    win_rate = round((matches_won / matches_played) * 100, 1) if matches_played > 0 else 0.0
    rank_lbl = "VIP HIGH ROLLER" if (float(wallet.get("pearls_balance", 0) or 0) >= 2000 or matches_won >= 15) else "ARENA CHALLENGER"
    _draw_centered_pill(draw, [W - 235, 42, W - 46, 74], radius=10, fill="#1E1B4B", outline="#F59E0B", text=rank_lbl, text_fill="#FDE68A", font=_get_font(12, bold=True))
    _draw_centered_pill(draw, [W - 235, 80, W - 46, 106], radius=8, fill="#064E3B", outline="#10B981", text=f"WIN RATE: {win_rate}%", text_fill="#34D399", font=_get_font(12, bold=True))

    # Pearls Card
    p_bal = float(wallet.get("pearls_balance", 0) or 0)
    p_lock = float(wallet.get("pearls_locked", 0) or 0)
    p_dep = float(wallet.get("total_pearls_deposited", 0) or 0)
    p_won = float(wallet.get("total_pearls_won", 0) or 0)

    _draw_rr(draw, [28, 134, 428, 290], radius=18, fill="#151B36", outline="#A855F7", width=2)
    _draw_pearl_icon(draw, 62, 164, 15)
    _draw_text(draw, (88, 156), "PEARLS VAULT", "#D8B4FE", f_label)
    _draw_text(draw, (48, 192), f"{p_bal:,.0f}" if p_bal == int(p_bal) else f"{p_bal:,.2f}", "#FFFFFF", f_big)
    _draw_text(draw, (48, 252), f"Net Profit: +{p_won:g}", "#34D399", f_small)
    _draw_text(draw, (240, 252), f"In Bets: {p_lock:g}", "#C4B5FD", f_small)

    # Tickets Card
    t_bal = float(wallet.get("tickets_balance", 0) or 0)
    t_lock = float(wallet.get("tickets_locked", 0) or 0)
    t_dep = float(wallet.get("total_tickets_deposited", 0) or 0)
    t_won = float(wallet.get("total_tickets_won", 0) or 0)

    _draw_rr(draw, [452, 134, W - 28, 290], radius=18, fill="#1E1A30", outline="#F59E0B", width=2)
    _draw_ticket_icon(draw, 490, 164)
    _draw_text(draw, (520, 156), "TICKETS VAULT", "#FDE68A", f_label)
    _draw_text(draw, (472, 192), f"{t_bal:,.0f}" if t_bal == int(t_bal) else f"{t_bal:,.2f}", "#FFFFFF", f_big)
    _draw_text(draw, (472, 252), f"Net Profit: +{t_won:g}", "#34D399", f_small)
    _draw_text(draw, (664, 252), f"In Bets: {t_lock:g}", "#FCD34D", f_small)

    # Bottom Stats + Win Rate Bar
    _draw_rr(draw, [28, 308, W - 28, 412], radius=16, fill="#0D162B", outline="#334155", width=2)
    _draw_text(draw, (54, 322), "MATCHES PLAYED", "#94A3B8", f_label)
    _draw_text(draw, (54, 346), f"{matches_played}", "#F8FAFC", f_med)

    _draw_text(draw, (305, 322), "VICTORIES", "#94A3B8", f_label)
    _draw_text(draw, (305, 346), f"{matches_won} / {matches_played}", "#34D399", f_med)

    _draw_text(draw, (555, 322), "TOTAL DEPOSITED", "#94A3B8", f_label)
    _draw_text(draw, (555, 346), f"{p_dep:g} P  |  {t_dep:g} T", "#38BDF8", f_med)

    # Progress bar along bottom of stats box
    bar_x0, bar_x1, bar_y0, bar_y1 = 54, W - 54, 384, 396
    _draw_rr(draw, [bar_x0, bar_y0, bar_x1, bar_y1], radius=6, fill="#1E293B", outline=None)
    fill_w = max(14, int((bar_x1 - bar_x0) * (win_rate / 100.0)))
    _draw_rr(draw, [bar_x0, bar_y0, bar_x0 + fill_w, bar_y1], radius=6, fill="#10B981", outline=None)

    # Footer
    _draw_text(draw, (44, 432), "Deposit ID: 8687313323 (@OrdinaL_Finance)  |  PvP 1.80x  |  House Bot 1.90x", "#64748B", f_small)

    return _finalize_png(img, W, H)


# ===========================================================================
# 3. LIVE ANIMATED GAME RESULT GIFS (Fast 10-frame GIFs for Telegram Chat)
# ===========================================================================
def generate_live_game_result_gif(
    game_type: str,
    player_name: str,
    res_type: str,
    stake: float,
    payout: float,
    mult: float,
    summary: str,
    outcome: Optional[Dict[str, Any]] = None,
) -> bytes:
    """Generates a fast 10-frame animated GIF showing live motion + exact verified result."""
    W, H = 640, 320
    S = 1
    out = outcome or {}
    won = payout > stake
    badge_txt, _, border, badge_bg, glow_rgb = _status_theme(stake, payout)
    clean_p = _clean_text(player_name, "Player")[:20]
    res_label = "PEARLS" if res_type == "pearls" else "TICKETS"
    clean_summary = _clean_text(summary, f"Multiplier: {mult}x")[:34]
    net_diff = payout - stake
    net_str = f"+{net_diff:g}" if net_diff >= 0 else f"{net_diff:g}"
    g = game_type.lower()

    f_title = _get_font(22, bold=True, scale=S)
    f_badge = _get_font(16, bold=True, scale=S)
    f_sub = _get_font(13, bold=False, scale=S)
    f_big = _get_font(19, bold=True, scale=S)
    f_pay = _get_font(16, bold=True, scale=S)
    f_small = _get_font(11, bold=False, scale=S)

    frames: List[Image.Image] = []
    durations: List[int] = []
    n_frames = 10

    for fi in range(n_frames):
        is_final = (fi >= n_frames - 3)
        prog = min(1.0, fi / max(1, n_frames - 3))
        img = Image.new("RGB", (W, H), "#050914")
        _draw_vertical_gradient(img, (10, 26, 24) if (is_final and won) else ((28, 10, 18) if is_final else (12, 20, 44)), (5, 9, 18), step=2)

        if is_final:
            _draw_glow_orb(img, 515, 178, 86 + (fi - 7) * 6, glow_rgb, alpha_max=70, scale=S)

        draw = ImageDraw.Draw(img)
        frame_border = border if is_final else "#38BDF8"
        _draw_rr(draw, [10, 10, W - 10, H - 10], radius=20, fill="#0A1224", outline=frame_border, width=3, scale=S)
        _draw_rr(draw, [22, 22, W - 22, 78], radius=12, fill="#111D38", outline="#1E293B", width=2, scale=S)

        _draw_text(draw, (38, 36), f"{g.upper()} LIVE ARENA", "#F8FAFC", f_title, scale=S)

        if is_final:
            _draw_centered_pill(draw, [W - 140, 32, W - 34, 68], radius=10, fill=badge_bg, outline=border, text=badge_txt, text_fill=border, font=f_badge, scale=S)
        else:
            _draw_centered_pill(draw, [W - 150, 32, W - 34, 68], radius=10, fill="#0F2942", outline="#38BDF8", text="LIVE...", text_fill="#7DD3FC", font=f_badge, scale=S)

        _draw_text(draw, (38, 88), f"Player: {clean_p}  |  Stake: {stake:g} {res_label}", "#CBD5E1", f_sub, scale=S)

        # Left Info Card
        _draw_rr(draw, [26, 112, 412, 256], radius=14, fill="#101B32", outline="#334155", width=2, scale=S)
        if is_final:
            _draw_text(draw, (44, 134), clean_summary, "#FFFFFF", f_big, scale=S)
            _draw_text(draw, (44, 178), f"Payout: {payout:g} {res_label} ({mult}x)", border, f_pay, scale=S)
            _draw_text(draw, (44, 210), f"Net Profit/Loss: {net_str} {res_label}", "#94A3B8", f_sub, scale=S)
        else:
            dots = "." * ((fi % 3) + 1)
            _draw_text(draw, (44, 146), f"Verifying Result{dots}", "#7DD3FC", f_big, scale=S)
            _draw_text(draw, (44, 186), f"Wager Locked: {stake:g} {res_label}", "#FDE68A", f_pay, scale=S)
            _draw_text(draw, (44, 216), "Server CSPRNG Active", "#64748B", f_sub, scale=S)

        # Right Live Animated Stage
        _draw_rr(draw, [428, 112, W - 26, 256], radius=14, fill="#0D162C", outline=frame_border if is_final else "#334155", width=2, scale=S)
        cx, cy = 521, 184

        if g == "coinflip":
            landed = str(out.get("landed", "heads")).upper()
            # Simulate 3D horizontal coin spin by modulating ellipse width
            spin_cos = 1.0 if is_final else math.cos(fi * 1.15)
            rx = max(8, int(46 * abs(spin_cos)))
            ry = 46
            draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill="#92400E", outline="#FBBF24", width=4)
            if rx > 18:
                draw.ellipse([cx - rx + 7, cy - ry + 7, cx + rx - 7, cy + ry - 7], fill="#B45309", outline="#FDE68A", width=2)
                face_letter = ("H" if landed == "HEADS" else "T") if is_final else ("H" if fi % 2 == 0 else "T")
                draw.text((cx, cy), face_letter, fill="#FEF3C7", font=_get_font(30, bold=True, scale=1), anchor="mm")
            if is_final:
                _draw_text(draw, (cx, 242), landed, "#FDE68A", _get_font(12, bold=True, scale=1), anchor="mm", scale=1)

        elif g == "wheel":
            colors = ["#EF4444", "#F59E0B", "#10B981", "#3B82F6", "#8B5CF6", "#EC4899", "#14B8A6", "#F97316"]
            r = 50
            rot_offset = 0 if is_final else int((1.0 - prog) * 320)
            for si, col in enumerate(colors):
                a0 = (si * 45 + rot_offset) % 360
                draw.pieslice([cx - r, cy - r + 4, cx + r, cy + r + 4], start=a0, end=a0 + 45, fill=col, outline="#0B1324", width=2)
            draw.ellipse([cx - 19, cy - 15, cx + 19, cy + 23], fill="#0F172A", outline="#F8FAFC", width=2)
            hub_txt = f"{mult}x" if is_final else "SPIN"
            draw.text((cx, cy + 4), hub_txt, fill=border if is_final else "#7DD3FC", font=_get_font(11, bold=True, scale=1), anchor="mm")
            draw.polygon([(cx, cy - 42), (cx - 8, cy - 58), (cx + 8, cy - 58)], fill="#F8FAFC")

        elif g == "crash":
            for gy in [138, 168, 198, 228]:
                draw.line([(444, gy), (598, gy)], fill="#1E293B", width=1)
            draw.line([(444, 174), (598, 174)], fill="#38BDF8", width=2)
            full_pts = [(448, 232), (474, 226), (500, 212), (528, 188), (558, 156), (586, 132)]
            n_show = len(full_pts) if is_final else max(2, int(2 + prog * (len(full_pts) - 2)))
            pts = full_pts[:n_show]
            draw.line(pts, fill=border if is_final else "#F59E0B", width=4)
            ex, ey = pts[-1]
            draw.ellipse([ex - 8, ey - 8, ex + 8, ey + 8], fill="#F59E0B", outline="#FFFFFF", width=2)
            if is_final:
                cp = out.get("crash_point", mult)
                _draw_text(draw, (cx, 244), f"CRASHED @ {cp}x", border, _get_font(11, bold=True, scale=1), anchor="mm", scale=1)

        elif g == "dice":
            roll = int(out.get("roll", 1))
            show_val = roll if is_final else ((fi % 6) + 1)
            _draw_die_face(draw, cx - 44, cy - 44, 88, show_val, "#1E293B", "#FFFFFF", border if is_final else "#38BDF8", scale=1)
            if is_final:
                _draw_text(draw, (cx, 244), f"ROLLED {roll}", "#7DD3FC", _get_font(12, bold=True, scale=1), anchor="mm", scale=1)

        elif g == "rps":
            p_move = str(out.get("player_move", "ROCK")).upper()[:8]
            b_move = str(out.get("bot_move", "SCISSORS")).upper()[:8]
            cycle = ["ROCK", "PAPER", "SCISSORS"]
            show_b = b_move if is_final else cycle[fi % 3]
            _draw_centered_pill(draw, [446, 130, 596, 166], radius=10, fill="#1E293B", outline="#38BDF8", text=f"YOU: {p_move}", text_fill="#7DD3FC", font=_get_font(13, bold=True, scale=1), scale=1)
            _draw_text(draw, (cx, 184), "VS", "#F59E0B", _get_font(15, bold=True, scale=1), anchor="mm", scale=1)
            _draw_centered_pill(draw, [446, 202, 596, 238], radius=10, fill="#1E293B", outline=border if is_final else "#F59E0B", text=f"BOT: {show_b}", text_fill="#FDE68A", font=_get_font(13, bold=True, scale=1), scale=1)

        else:
            _draw_centered_pill(draw, [450, 156, 592, 212], radius=14, fill="#13223F", outline=frame_border, text=g[:8].upper(), text_fill="#F8FAFC", font=_get_font(16, bold=True, scale=1), scale=1)

        # Sparkle burst on final WIN frames
        if is_final and won:
            for k in range(6):
                ang = (k * math.pi / 3.0) + (fi * 0.25)
                rad = 58 + (fi - 7) * 6
                sx = int(cx + math.cos(ang) * rad)
                sy = int(cy + math.sin(ang) * rad)
                draw.ellipse([sx - 3, sy - 3, sx + 3, sy + 3], fill="#FDE68A")

        _draw_text(draw, (38, 276), "Ordinal Legacy Bet Arena  |  Provably Fair Live Verification", "#64748B", f_small, scale=S)

        frames.append(img)
        durations.append(900 if fi == n_frames - 1 else (110 if not is_final else 180))

    return _encode_gif(frames, durations)


# ===========================================================================
# 4. BACKWARDS-COMPATIBLE STATIC PNG BANNERS
# ===========================================================================
def generate_dice_result_banner(player_name: str, res_type: str, stake: float, payout: float, won: bool, outcome: Dict[str, Any]) -> bytes:
    W, H = 880, 420
    badge_txt, _, border, badge_bg, _ = _status_theme(stake, payout)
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

    roll = int(outcome.get("roll", 1))
    parity = str(outcome.get("parity", "odd" if roll % 2 else "even")).upper()
    zone = "HIGH (4-6)" if roll >= 4 else "LOW (1-3)"
    _draw_text(draw, (440, 134), f"ROLLED: {roll}   |   {zone}   |   {parity}", "#38BDF8", f_med, anchor="mm")
    _draw_die_face(draw, 376, 154, 128, roll, "#1E293B", "#FFFFFF", border)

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
    """Static PNG fallback wrapper (renders crisp final frame)."""
    gif_bytes = generate_live_game_result_gif(game_type, player_name, res_type, stake, payout, mult, summary, outcome)
    im = Image.open(io.BytesIO(gif_bytes))
    im.seek(im.n_frames - 1)
    buf = io.BytesIO()
    im.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()
