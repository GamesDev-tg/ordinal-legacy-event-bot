import io
import math
import os
import unicodedata
from typing import Dict, Any, Optional, Tuple, List
from PIL import Image, ImageDraw, ImageFont

# 2x Supersampling for crisp PNG cards
SS = 2

import os as _os
_BUNDLED_DIR = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))), "static", "fonts")
# Bundled fonts come first so banners look the same on Vercel/Docker/Railway, where system fonts are missing.

_FONT_CANDIDATES_BOLD = [
    _os.path.join(_BUNDLED_DIR, "LiberationSans-Bold.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
]
_FONT_CANDIDATES_REG = [
    _os.path.join(_BUNDLED_DIR, "LiberationSans-Regular.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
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


def _fmt_num(val: float, signed: bool = False) -> str:
    v = float(val or 0.0)
    if abs(v - round(v)) < 0.005:
        s = f"{int(round(abs(v))):,}"
    else:
        s = f"{abs(v):,.2f}"
    if signed:
        if v > 0:
            return f"+{s}"
        if v < 0:
            return f"-{s}"
        return "0"
    return f"-{s}" if v < 0 else s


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


def _draw_text_shadow(draw: ImageDraw.ImageDraw, pos: Tuple[float, float], text: str, fill, font, anchor: str = "lt", scale: int = SS, offset: int = 2):
    x, y = int(pos[0] * scale), int(pos[1] * scale)
    off = max(1, int(offset * scale))
    draw.text((x + off, y + off), text, fill="#05060D", font=font, anchor=anchor)
    draw.text((x, y), text, fill=fill, font=font, anchor=anchor)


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


def _draw_diagonal_stripes(img: Image.Image, color_rgba=(255, 255, 255, 10), spacing: int = 44, width: int = 12):
    w, h = img.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for x in range(-h, w + h, spacing):
        od.line([(x, h), (x + h, 0)], fill=color_rgba, width=width)
    blended = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    img.paste(blended)


def _draw_glow_orb(img: Image.Image, cx: int, cy: int, max_r: int, rgb: Tuple[int, int, int], alpha_max: int = 64, scale: int = SS):
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    cxs, cys = int(cx * scale), int(cy * scale)
    steps = 7
    for i in range(steps, 0, -1):
        r = int(max_r * scale * (i / steps))
        a = int(alpha_max * ((steps - i + 1) / steps) ** 1.8)
        od.ellipse([cxs - r, cys - r, cxs + r, cys + r], fill=(rgb[0], rgb[1], rgb[2], a))
    blended = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    img.paste(blended)


def _draw_glass_panel(img: Image.Image, xy, radius: int, fill_rgba=(15, 20, 38, 185), outline=None, width: int = 2, scale: int = SS):
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    x0, y0, x1, y1 = [int(v * scale) for v in xy]
    od.rounded_rectangle([x0, y0, x1, y1], radius=int(radius * scale), fill=fill_rgba)
    # Subtle top highlight edge
    od.line([(x0 + int(radius * scale), y0 + max(1, scale)), (x1 - int(radius * scale), y0 + max(1, scale))], fill=(255, 255, 255, 36), width=max(1, scale))
    blended = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    img.paste(blended)
    if outline:
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([x0, y0, x1, y1], radius=int(radius * scale), fill=None, outline=outline, width=int(width * scale))


def _draw_pearl_icon(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int = 16, scale: int = SS):
    cxs, cys, rs = int(cx * scale), int(cy * scale), int(r * scale)
    draw.ellipse([cxs - rs, cys - rs, cxs + rs, cys + rs], fill="#6B21A8", outline="#E9D5FF", width=int(2 * scale))
    r2 = int(r * 0.74 * scale)
    draw.ellipse([cxs - r2, cys - r2, cxs + r2, cys + r2], fill="#A855F7")
    hr = max(2, int(r * 0.28 * scale))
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
    bg_color: str = "#F8FAFC",
    pip_color: str = "#0F172A",
    border_color: str = "#FBBF24",
    scale: int = SS,
):
    # Drop shadow
    _draw_rr(draw, [x + 5, y + 7, x + size + 5, y + size + 7], radius=16, fill="#020617", scale=scale)
    # 3D glossy body
    _draw_rr(draw, [x, y, x + size, y + size], radius=16, fill=bg_color, outline=border_color, width=3, scale=scale)
    _draw_rr(draw, [x + 5, y + 5, x + size - 5, y + size - 5], radius=12, fill=None, outline="#CBD5E1" if bg_color == "#F8FAFC" else "#334155", width=1, scale=scale)
    cx, cy = x + size / 2.0, y + size / 2.0
    off = size / 4.0
    r = max(4, int((size / 10.0) * scale))
    pip_positions = {
        1: [(cx, cy)],
        2: [(cx - off, cy - off), (cx + off, cy + off)],
        3: [(cx - off, cy - off), (cx, cy), (cx + off, cy + off)],
        4: [(cx - off, cy - off), (cx + off, cy - off), (cx - off, cy + off), (cx + off, cy + off)],
        5: [(cx - off, cy - off), (cx + off, cy - off), (cx, cy), (cx - off, cy + off), (cx + off, cy + off)],
        6: [(cx - off, cy - off), (cx + off, cy - off), (cx - off, cy), (cx + off, cy), (cx - off, cy + off), (cx + off, cy + off)],
    }
    v = max(1, min(6, int(value)))
    for px, py in pip_positions.get(v, [(cx, cy)]):
        pxs, pys = int(px * scale), int(py * scale)
        p_col = "#DC2626" if v in (1, 4) and bg_color == "#F8FAFC" else pip_color
        draw.ellipse([pxs - r, pys - r, pxs + r, pys + r], fill=p_col)


def _draw_dartboard(draw: ImageDraw.ImageDraw, cx: int, cy: int, r: int, dart_val: int, is_final: bool, frame_i: int):
    # Concentric vibrant casino dartboard rings
    rings = [
        (r, "#1E293B", "#F59E0B"),
        (int(r * 0.85), "#DC2626", "#F8FAFC"),
        (int(r * 0.65), "#16A34A", "#F8FAFC"),
        (int(r * 0.45), "#DC2626", "#F8FAFC"),
        (int(r * 0.25), "#F59E0B", "#FEF3C7"),
        (int(r * 0.12), "#EF4444", "#FFFFFF"),
    ]
    for rad, fill_c, out_c in rings:
        draw.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=fill_c, outline=out_c, width=2)

    # Crosshair
    draw.line([(cx - r, cy), (cx + r, cy)], fill="#0F172A", width=1)
    draw.line([(cx, cy - r), (cx, cy + r)], fill="#0F172A", width=1)

    # Dart impact point based on Telegram dart value (1=miss, 2-3=outer, 4-5=inner, 6=bullseye)
    val_offsets = {
        1: (int(r * 0.92), -int(r * 0.62)),
        2: (int(r * 0.68), int(r * 0.28)),
        3: (-int(r * 0.54), int(r * 0.34)),
        4: (int(r * 0.32), -int(r * 0.22)),
        5: (-int(r * 0.20), -int(r * 0.14)),
        6: (0, 0),
    }
    dx, dy = val_offsets.get(int(dart_val), (0, 0))
    if not is_final:
        # Dart flying in from upper right
        t = min(1.0, frame_i / 7.0)
        tx = int(cx + dx + (1.0 - t) * 70)
        ty = int(cy + dy - (1.0 - t) * 55)
    else:
        tx, ty = cx + dx, cy + dy

    # Dart shaft + golden flight
    draw.line([(tx, ty), (tx + 26, ty - 26)], fill="#F8FAFC", width=4)
    draw.polygon([(tx + 18, ty - 18), (tx + 34, ty - 22), (tx + 22, ty - 34)], fill="#38BDF8", outline="#FFFFFF")
    draw.ellipse([tx - 5, ty - 5, tx + 5, ty + 5], fill="#FDE047", outline="#0F172A", width=2)


def _draw_slot_machine(draw: ImageDraw.ImageDraw, cx: int, cy: int, reels: List[str], is_final: bool, frame_i: int, accent: str):
    # Machine bezel
    bx0, by0, bx1, by1 = cx - 84, cy - 48, cx + 84, cy + 48
    _draw_rr(draw, [bx0, by0, bx1, by1], radius=14, fill="#1E1035", outline="#FBBF24", width=3, scale=1)
    # Top neon marquee bulbs
    for i in range(7):
        lx = bx0 + 18 + i * 22
        col = "#FDE047" if (i + frame_i) % 2 == 0 else "#F472B6"
        draw.ellipse([lx - 3, by0 + 5, lx + 3, by0 + 11], fill=col)

    sym_colors = {"7": "#EF4444", "BAR": "#F59E0B", "GEM": "#38BDF8", "CHR": "#EC4899"}
    cycle = ["7", "BAR", "GEM", "CHR"]
    rw = 46
    for i in range(3):
        rx0 = bx0 + 11 + i * 50
        ry0 = by0 + 18
        rx1 = rx0 + rw
        ry1 = by1 - 12
        locked = is_final or (frame_i >= 4 + i * 2)
        sym = reels[i] if (locked and i < len(reels)) else cycle[(frame_i + i * 2) % 4]
        _draw_rr(draw, [rx0, ry0, rx1, ry1], radius=8, fill="#0F172A" if locked else "#1E293B", outline=accent if locked else "#64748B", width=2, scale=1)
        f_sz = 22 if sym == "7" else 14
        draw.text(((rx0 + rx1) // 2, (ry0 + ry1) // 2), sym, fill=sym_colors.get(sym, "#FFFFFF"), font=_get_font(f_sz, bold=True, scale=1), anchor="mm")


def _status_theme(stake: float, payout: float) -> Tuple[str, str, str, str, Tuple[int, int, int]]:
    """Returns (badge_text, header_text, accent_hex, badge_bg_hex, glow_rgb)."""
    if payout > stake:
        return "WIN", "VICTORY!", "#10B981", "#064E3B", (16, 185, 129)
    if stake > 0 and abs(payout - stake) < 0.01:
        return "DRAW", "STAKE REFUNDED", "#38BDF8", "#0C4A6E", (56, 189, 248)
    if payout > 0:
        return "PARTIAL", "PARTIAL RETURN", "#F59E0B", "#78350F", (245, 158, 11)
    return "LOSS", "HOUSE WON", "#EF4444", "#7F1D1D", (239, 68, 68)


# Distinct atmospheric color themes per game (top_rgb, bot_rgb, glow_rgb, title_accent, subtitle)
_GAME_THEMES: Dict[str, Tuple[Tuple[int, int, int], Tuple[int, int, int], Tuple[int, int, int], str, str]] = {
    "coinflip": ((62, 32, 8), (12, 9, 20), (245, 158, 11), "#FBBF24", "ROYAL COINFLIP ARENA"),
    "dice": ((8, 52, 42), (7, 13, 24), (16, 185, 129), "#34D399", "LIVE 1D6 DICE TABLE"),
    "7up": ((14, 34, 82), (8, 11, 24), (56, 189, 248), "#38BDF8", "7UP / 7DOWN 2D6 ARENA"),
    "dart": ((68, 14, 28), (10, 12, 24), (244, 63, 94), "#FB7185", "BULLSEYE DART ARENA"),
    "slots": ((56, 14, 82), (10, 7, 22), (192, 132, 252), "#E879F9", "NEON LUCKY SLOTS"),
    "crash": ((46, 14, 66), (8, 10, 22), (251, 146, 60), "#FB923C", "SATOSHI CRASH LAUNCH"),
    "roulette": ((10, 62, 38), (6, 14, 16), (34, 197, 94), "#4ADE80", "EUROPEAN ROULETTE"),
    "towers": ((34, 28, 88), (8, 8, 24), (129, 140, 248), "#A5B4FC", "TOWERS CLIMB"),
    "wheel": ((42, 18, 78), (9, 11, 24), (168, 85, 247), "#C084FC", "NEON RISK WHEEL"),
    "rps": ((14, 36, 68), (28, 10, 24), (56, 189, 248), "#7DD3FC", "RPS CLASH ARENA"),
    "mines": ((10, 48, 36), (10, 11, 20), (16, 185, 129), "#34D399", "CYBER MINES VAULT"),
    "hilo": ((58, 18, 32), (10, 11, 24), (251, 191, 36), "#FCD34D", "HI-LO CARD ARENA"),
}

# 8-Tier VIP Rank Palettes (inspired by Hexa Casino's rich crimson/gold trainer card aesthetic)
_RANK_THEMES = [
    ((118, 22, 32), (24, 14, 34), (239, 68, 68), "#F87171"),    # 0 Rookie (Rich Crimson)
    ((22, 48, 110), (14, 16, 36), (56, 189, 248), "#38BDF8"),   # 1 Challenger (Royal Sapphire)
    ((14, 78, 56), (12, 18, 28), (16, 185, 129), "#34D399"),    # 2 Tactician (Deep Emerald)
    ((76, 24, 118), (18, 12, 34), (168, 85, 247), "#C084FC"),   # 3 High Roller (Imperial Violet)
    ((12, 74, 96), (10, 16, 30), (34, 211, 238), "#22D3EE"),    # 4 Shark (Cyber Teal)
    ((116, 52, 12), (24, 14, 22), (245, 158, 11), "#FBBF24"),   # 5 Elite (Molten Amber)
    ((128, 18, 62), (22, 10, 28), (244, 63, 94), "#FB7185"),    # 6 Legend (Ruby Rose)
    ((96, 68, 12), (14, 12, 18), (250, 204, 21), "#FDE047"),    # 7 Ordinal Emperor (Gold Obsidian)
]


def _finalize_png(img: Image.Image, target_w: int, target_h: int) -> bytes:
    out = img.resize((target_w, target_h), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _encode_gif(frames: List[Image.Image], durations: List[int]) -> bytes:
    p_frames = [f.convert("P", palette=Image.Palette.ADAPTIVE, colors=160) for f in frames]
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
# 1. LIVE ANIMATED HERO LOGO GIF (Sent on /start and /bet Hub)
# ===========================================================================
def generate_live_logo_gif() -> bytes:
    """Generates a vibrant 16-frame neon hero banner with sweeping shimmer and animated crest."""
    W, H = 680, 340
    frames: List[Image.Image] = []
    n_frames = 16

    f_brand = _get_font(33, bold=True, scale=1)
    f_sub = _get_font(22, bold=True, scale=1)
    f_pill = _get_font(12, bold=True, scale=1)
    f_foot = _get_font(12, bold=False, scale=1)

    stars = [
        (48, 42), (96, 260), (218, 56), (254, 290), (340, 34),
        (590, 48), (636, 120), (620, 282), (410, 304), (520, 296),
        (36, 190), (230, 144),
    ]

    for fi in range(n_frames):
        phase = (fi / n_frames) * 2 * math.pi
        pulse = 0.5 + 0.5 * math.sin(phase)
        img = Image.new("RGB", (W, H), "#070916")
        _draw_vertical_gradient(img, (34, 16, 68), (8, 10, 24), step=2)
        _draw_diagonal_stripes(img, (255, 255, 255, 7), spacing=52, width=14)

        # Rich multi-tone neon ambiance
        _draw_glow_orb(img, 148, 170, int(112 + 18 * pulse), (245, 158, 11), alpha_max=84, scale=1)
        _draw_glow_orb(img, 495, 110, int(105 + 15 * math.cos(phase)), (168, 85, 247), alpha_max=66, scale=1)
        _draw_glow_orb(img, 460, 248, int(88 + 12 * pulse), (14, 165, 233), alpha_max=56, scale=1)

        # Sweeping specular light beam across hero banner
        sweep_x = int(-120 + (fi / n_frames) * (W + 240))
        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        od.polygon([(sweep_x, 0), (sweep_x + 70, 0), (sweep_x - 30, H), (sweep_x - 100, H)], fill=(255, 255, 255, 18))
        img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")

        draw = ImageDraw.Draw(img)

        # Twinkling stars
        for si, (sx, sy) in enumerate(stars):
            tw = 1 + ((fi + si) % 3)
            col = "#FEF08A" if si % 2 == 0 else "#BAE6FD"
            draw.ellipse([sx - tw, sy - tw, sx + tw, sy + tw], fill=col)

        # Luxury double neon border
        _draw_rr(draw, [10, 10, W - 10, H - 10], radius=24, fill=None, outline="#7C3AED", width=3, scale=1)
        _draw_rr(draw, [16, 16, W - 16, H - 16], radius=20, fill=None, outline="#FBBF24" if fi % 2 == 0 else "#F59E0B", width=1, scale=1)

        # Left Emblem: Animated Ordinal Legacy Crest
        ecx, ecy = 148, 170
        for seg in range(6):
            a0 = int((fi * (360 / n_frames) + seg * 60) % 360)
            draw.arc([ecx - 88, ecy - 88, ecx + 88, ecy + 88], start=a0, end=a0 + 38, fill="#38BDF8" if seg % 2 == 0 else "#FBBF24", width=5)

        draw.ellipse([ecx - 72, ecy - 72, ecx + 72, ecy + 72], fill="#11102B", outline="#FDE047", width=3)

        tri_r = 49 + int(2 * pulse)
        tri_pts = [
            (ecx, ecy - tri_r),
            (ecx - int(tri_r * 0.92), ecy + int(tri_r * 0.62)),
            (ecx + int(tri_r * 0.92), ecy + int(tri_r * 0.62)),
        ]
        draw.polygon(tri_pts, fill="#059669", outline="#6EE7B7", width=3)
        inner_r = 28
        inner_pts = [
            (ecx, ecy - inner_r + 4),
            (ecx - int(inner_r * 0.85), ecy + int(inner_r * 0.58) + 2),
            (ecx + int(inner_r * 0.85), ecy + int(inner_r * 0.58) + 2),
        ]
        draw.polygon(inner_pts, fill="#F59E0B", outline="#FEF3C7", width=2)
        cr = 9 + int(2 * pulse)
        draw.ellipse([ecx - cr, ecy + 4 - cr, ecx + cr, ecy + 4 + cr], fill="#FFFFFF")

        for k in range(8):
            ang = phase + (k * math.pi / 4.0)
            rad = 99 + 5 * math.sin(phase * 2 + k)
            sx = int(ecx + math.cos(ang) * rad)
            sy = int(ecy + math.sin(ang) * rad)
            sr = 3 if k % 2 == 0 else 2
            draw.ellipse([sx - sr, sy - sr, sx + sr, sy + sr], fill="#FDE047" if k % 2 == 0 else "#38BDF8")

        # Right Branding Panel
        rx = 276
        _draw_centered_pill(draw, [rx, 38, rx + 130, 66], radius=12, fill="#065F46", outline="#34D399", text="LIVE CASINO", text_fill="#A7F3D0", font=f_pill, width=2, scale=1)
        _draw_centered_pill(draw, [rx + 142, 38, W - 32, 66], radius=12, fill="#3B0764", outline="#C084FC", text="PROVABLY FAIR", text_fill="#E9D5FF", font=f_pill, width=2, scale=1)

        _draw_text_shadow(draw, (rx, 86), "ORDINAL LEGACY", "#FFFFFF", f_brand, scale=1, offset=2)
        _draw_text_shadow(draw, (rx, 128), "BET ARENA & VAULT", "#FBBF24", f_sub, scale=1, offset=2)

        # Payout highlight bar
        _draw_centered_pill(draw, [rx, 170, W - 32, 214], radius=12, fill="#1B1338", outline="#F59E0B", text="UP TO 4.50x PAYOUTS  |  INSTANT WINS", text_fill="#FEF08A", font=_get_font(13, bold=True, scale=1), width=2, scale=1)

        # 2 rows of live game chips
        tags = [("FLIP", "#FBBF24"), ("DICE", "#34D399"), ("7UP", "#38BDF8"), ("DART", "#FB7185"), ("SLOTS", "#E879F9"), ("CRASH", "#FB923C")]
        tx = rx
        for idx, (label, col) in enumerate(tags):
            tw = 56
            _draw_centered_pill(draw, [tx, 232, tx + tw, 260], radius=8, fill="#121633", outline=col, text=label, text_fill="#F8FAFC", font=_get_font(11, bold=True, scale=1), width=2, scale=1)
            tx += tw + 7

        _draw_text(draw, (rx, 282), "Pearls & Tickets  |  VIP Ranks  |  13 Live Games", "#CBD5E1", f_foot, scale=1)
        frames.append(img)

    return _encode_gif(frames, [85] * n_frames)


# ===========================================================================
# 2. VIP RANK PROFILE / VAULT BANNER (Hexa-Inspired Luxury Card, 2x PNG)
# ===========================================================================
def generate_profile_banner(
    wallet: Dict[str, Any],
    matches_played: int = 0,
    matches_won: int = 0,
    stats: Optional[Dict[str, Any]] = None,
) -> bytes:
    """Renders a bold, vibrant VIP Rank Profile Card with 2x3 KPIs & Rank XP progress bar."""
    W, H = 920, 540
    st = stats or {}
    rank_idx = int(st.get("rank_idx", 0))
    rank_idx = max(0, min(len(_RANK_THEMES) - 1, rank_idx))
    top_rgb, bot_rgb, glow_rgb, accent_hex = _RANK_THEMES[rank_idx]

    img = Image.new("RGB", (W * SS, H * SS), "#120A18")
    _draw_vertical_gradient(img, top_rgb, bot_rgb, step=2)
    _draw_diagonal_stripes(img, (255, 255, 255, 8), spacing=64, width=18)
    _draw_glow_orb(img, 180, 150, 210, glow_rgb, alpha_max=72)
    _draw_glow_orb(img, 760, 120, 200, (245, 158, 11), alpha_max=56)

    # Outer glossy frame
    _draw_glass_panel(img, [16, 16, W - 16, H - 16], radius=24, fill_rgba=(16, 12, 24, 150), outline=accent_hex, width=3)

    # Left Avatar Showcase Card
    _draw_glass_panel(img, [38, 38, 252, 342], radius=20, fill_rgba=(22, 26, 54, 215), outline="#94A3B8", width=2)

    draw = ImageDraw.Draw(img)

    fname = _clean_text(wallet.get("first_name") or wallet.get("username"), f"Player_{wallet.get('telegram_id')}")[:20]
    uid = wallet.get("telegram_id", "")
    initial = (fname[0] if fname else "P").upper()
    rank_name = str(st.get("rank_name", "ROOKIE")).upper()
    next_rank_name = str(st.get("next_rank_name", "CHALLENGER")).upper()
    wager_eq = float(st.get("wager_eq", 0.0))
    next_rank_wager = float(st.get("next_rank_wager", 2500.0))
    prev_rank_wager = float(st.get("prev_rank_wager", 0.0))
    streak = int(st.get("current_streak", 0))

    # Avatar monogram in center of left card
    acx, acy, ar = 145 * SS, 164 * SS, 66 * SS
    draw.ellipse([acx - ar, acy - ar, acx + ar, acy + ar], fill="#1E2952", outline="#FBBF24", width=4 * SS)
    draw.text((acx, acy), initial, fill="#FFFFFF", font=_get_font(62, bold=True), anchor="mm")

    # Rank Pill at bottom of Avatar Card
    _draw_centered_pill(
        draw,
        [52, 286, 238, 326],
        radius=12,
        fill="#0F172A",
        outline=accent_hex,
        text=f"RANK {rank_idx} · {rank_name[:12]}",
        text_fill="#F8FAFC",
        font=_get_font(12, bold=True),
        width=2,
    )

    # Top Right: Player Identity + Streak Pill
    _draw_text_shadow(draw, (280, 42), fname, "#FFFFFF", _get_font(30, bold=True), offset=2)
    _draw_text(draw, (280, 80), f"ID {uid}  ·  ORDINAL LEGACY BET ARENA", "#CBD5E1", _get_font(14, bold=False))

    win_rate = round((matches_won / matches_played) * 100, 1) if matches_played > 0 else 0.0
    if streak >= 2:
        _draw_centered_pill(draw, [W - 210, 42, W - 40, 76], radius=12, fill="#7C2D12", outline="#FB923C", text=f"HOT STREAK: {streak}W", text_fill="#FDE047", font=_get_font(13, bold=True))
    else:
        _draw_centered_pill(draw, [W - 210, 42, W - 40, 76], radius=12, fill="#064E3B", outline="#34D399", text=f"WIN RATE {win_rate}%", text_fill="#A7F3D0", font=_get_font(13, bold=True))

    # Dual Balance Hero Row (Pearls + Tickets)
    p_bal = float(wallet.get("pearls_balance", 0) or 0)
    t_bal = float(wallet.get("tickets_balance", 0) or 0)
    _draw_glass_panel(img, [280, 108, 570, 186], radius=14, fill_rgba=(24, 16, 48, 210), outline="#A855F7", width=2)
    _draw_glass_panel(img, [586, 108, W - 38, 186], radius=14, fill_rgba=(42, 24, 14, 210), outline="#F59E0B", width=2)
    draw = ImageDraw.Draw(img)

    _draw_pearl_icon(draw, 308, 147, 16)
    _draw_text(draw, (336, 118), "PEARLS BALANCE", "#D8B4FE", _get_font(11, bold=True))
    _draw_text(draw, (336, 138), f"{_fmt_num(p_bal)} P", "#FDE047", _get_font(28, bold=True))

    _draw_ticket_icon(draw, 618, 147)
    _draw_text(draw, (650, 118), "TICKETS BALANCE", "#FDE68A", _get_font(11, bold=True))
    _draw_text(draw, (650, 138), f"{_fmt_num(t_bal)} T", "#FDE047", _get_font(28, bold=True))

    # 2x3 KPI Grid (matching Hexa Casino's crisp, scannable layout)
    total_profit = float(st.get("total_profit", float(wallet.get("total_pearls_won", 0) or 0)))
    total_loss = float(st.get("total_loss", 0.0))
    net_pnl = float(st.get("net_pnl", total_profit - total_loss))
    biggest_win = float(st.get("biggest_win", 0.0))
    losses_cnt = max(0, matches_played - matches_won)

    kpis = [
        ("TOTAL WINS", f"{matches_won} / {matches_played}", "#F8FAFC"),
        ("TOTAL PROFIT", _fmt_num(total_profit, signed=True), "#34D399"),
        ("NET P/L", _fmt_num(net_pnl, signed=True), "#34D399" if net_pnl >= 0 else "#F87171"),
        ("TOTAL LOSS", f"-{_fmt_num(total_loss)}" if total_loss > 0 else "0", "#F87171"),
        ("BIGGEST WIN", f"+{_fmt_num(biggest_win)}" if biggest_win > 0 else "0", "#FBBF24"),
        ("WAGERED", _fmt_num(wager_eq), "#7DD3FC"),
    ]
    col_w = 192
    for idx, (lbl, val, col) in enumerate(kpis):
        r_i, c_i = divmod(idx, 3)
        kx = 280 + c_i * (col_w + 12)
        ky = 204 + r_i * 72
        _draw_text(draw, (kx, ky), lbl, "#94A3B8", _get_font(12, bold=True))
        _draw_text(draw, (kx, ky + 20), val, col, _get_font(24, bold=True))

    # Bottom Rank Progression Card
    _draw_glass_panel(img, [38, 362, W - 38, 492], radius=18, fill_rgba=(14, 16, 32, 215), outline="#475569", width=2)
    draw = ImageDraw.Draw(img)

    _draw_text(draw, (64, 380), f"RANK {rank_idx}/7  ·  {rank_name}", "#F8FAFC", _get_font(17, bold=True))
    if rank_idx < 7:
        _draw_text(draw, (W - 64, 380), f"NEXT: {next_rank_name}", accent_hex, _get_font(16, bold=True), anchor="rt")
    else:
        _draw_text(draw, (W - 64, 380), "MAX RANK ACHIEVED!", "#FDE047", _get_font(16, bold=True), anchor="rt")

    # Progress Bar
    bx0, bx1, by0, by1 = 64, W - 64, 418, 438
    _draw_rr(draw, [bx0, by0, bx1, by1], radius=10, fill="#1E293B", outline=None)
    span = max(1.0, next_rank_wager - prev_rank_wager)
    pct = 1.0 if rank_idx >= 7 else max(0.03, min(1.0, (wager_eq - prev_rank_wager) / span))
    fw = max(20, int((bx1 - bx0) * pct))
    _draw_rr(draw, [bx0, by0, bx0 + fw, by1], radius=10, fill=accent_hex, outline=None)

    remaining = max(0.0, next_rank_wager - wager_eq)
    if rank_idx < 7:
        prog_txt = f"Wager: {_fmt_num(wager_eq)} / {_fmt_num(next_rank_wager)}  ·  {_fmt_num(remaining)} more for {next_rank_name.title()}"
    else:
        prog_txt = f"Lifetime Wagered: {_fmt_num(wager_eq)}  ·  Losses: {losses_cnt}  ·  VIP Legend Status"
    _draw_text(draw, (64, 454), prog_txt, "#CBD5E1", _get_font(14, bold=False))

    # Branded Footer
    _draw_text(draw, (W - 42, 508), "ORDINAL LEGACY BET ARENA  —  PROVABLY FAIR", "#94A3B8", _get_font(12, bold=True), anchor="rt")
    _draw_text(draw, (42, 508), "Deposit: @OrdinaL_Finance (8687313323)", "#94A3B8", _get_font(12, bold=False))

    return _finalize_png(img, W, H)


# ===========================================================================
# 3. VISUAL BAR-CHART LEADERBOARD BANNER (2x PNG, Inspired by Ranking Bot)
# ===========================================================================
def generate_leaderboard_banner(rows: List[Dict[str, Any]], title: str = "BET ARENA LEADERBOARD") -> bytes:
    """Renders a sleek dark-crimson horizontal bar chart leaderboard for /betlb."""
    W, H = 900, 520
    img = Image.new("RGB", (W * SS, H * SS), "#14080E")
    _draw_vertical_gradient(img, (92, 16, 26), (14, 10, 18), step=2)
    _draw_diagonal_stripes(img, (255, 255, 255, 7), spacing=56, width=14)
    _draw_glow_orb(img, 760, 110, 190, (245, 158, 11), alpha_max=55)

    _draw_glass_panel(img, [18, 18, W - 18, H - 18], radius=24, fill_rgba=(16, 10, 18, 145), outline="#EF4444", width=3)
    draw = ImageDraw.Draw(img)

    _draw_text_shadow(draw, (W // 2, 48), title.upper(), "#FFFFFF", _get_font(30, bold=True), anchor="mm", offset=2)
    _draw_text(draw, (W // 2, 80), "TOP WINNERS BY TOTAL PEARLS & TICKETS WON", "#FCA5A5", _get_font(13, bold=True), anchor="mm")

    top_rows = (rows or [])[:8]
    if not top_rows:
        _draw_text(draw, (W // 2, H // 2), "No settled bets yet — be the first champion!", "#CBD5E1", _get_font(20, bold=True), anchor="mm")
    else:
        max_score = max(1.0, max(float(r.get("score", 0) or 0) for r in top_rows))
        bar_colors = ["#F59E0B", "#E2E8F0", "#D97706", "#EF4444", "#E11D48", "#DB2777", "#C026D3", "#9333EA"]
        start_y = 112
        row_h = 44
        for idx, r in enumerate(top_rows):
            y = start_y + idx * row_h
            name = _clean_text(r.get("name") or r.get("first_name"), f"Player_{idx+1}")[:16]
            score = float(r.get("score", 0) or 0)
            wins = int(r.get("wins", 0) or 0)
            col = bar_colors[idx % len(bar_colors)]

            # Rank medal pill
            _draw_centered_pill(draw, [44, y + 4, 86, y + 34], radius=8, fill="#1F1220", outline=col, text=f"#{idx+1}", text_fill=col, font=_get_font(14, bold=True))
            # Player name
            _draw_text(draw, (100, y + 19), name, "#F8FAFC", _get_font(16, bold=True), anchor="lm")
            # Horizontal bar
            bx0 = 285
            max_bw = 440
            bw = max(48, int(max_bw * (score / max_score)))
            _draw_rr(draw, [bx0, y + 6, bx0 + max_bw, y + 32], radius=12, fill="#1E1424", outline=None)
            _draw_rr(draw, [bx0, y + 6, bx0 + bw, y + 32], radius=12, fill=col, outline=None)
            # Score label
            _draw_text(draw, (bx0 + max_bw + 16, y + 19), f"{_fmt_num(score)} ({wins}W)", "#FDE68A", _get_font(14, bold=True), anchor="lm")

    _draw_text(draw, (W // 2, H - 34), "ORDINAL LEGACY BET ARENA  |  PLAY /BET TO CLIMB THE RANKS", "#94A3B8", _get_font(12, bold=True), anchor="mm")
    return _finalize_png(img, W, H)


# ===========================================================================
# 4. PER-GAME THEMED LIVE ANIMATED RESULT GIFS (12 Frames, Vibrant Arcade UI)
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
    """Generates a vibrant 12-frame per-game themed animated GIF with dramatic reveal."""
    W, H = 680, 350
    S = 1
    out = outcome or {}
    won = payout > stake
    badge_txt, hdr_txt, border, badge_bg, status_glow = _status_theme(stake, payout)
    clean_p = _clean_text(player_name, "Player")[:18]
    res_label = "PEARLS" if res_type == "pearls" else "TICKETS"
    clean_summary = _clean_text(summary, f"Multiplier: {mult}x")[:34]
    net_diff = payout - stake
    net_str = _fmt_num(net_diff, signed=True)
    g = game_type.lower()

    top_rgb, bot_rgb, theme_glow, title_accent, arena_title = _GAME_THEMES.get(
        g, ((16, 28, 60), (7, 10, 22), (56, 189, 248), "#38BDF8", f"{g.upper()} LIVE ARENA")
    )

    f_title = _get_font(22, bold=True, scale=S)
    f_badge = _get_font(16, bold=True, scale=S)
    f_sub = _get_font(13, bold=False, scale=S)
    f_hero = _get_font(30, bold=True, scale=S)
    f_big = _get_font(17, bold=True, scale=S)
    f_small = _get_font(11, bold=False, scale=S)

    frames: List[Image.Image] = []
    durations: List[int] = []
    n_frames = 12

    for fi in range(n_frames):
        is_final = (fi >= n_frames - 4)
        prog = min(1.0, fi / max(1, n_frames - 4))

        img = Image.new("RGB", (W, H), "#070914")
        if is_final and payout <= 0:
            # Blend game theme with crimson loss tint so each game keeps identity
            loss_top = (min(255, int(top_rgb[0] * 0.55 + 48)), int(top_rgb[1] * 0.45 + 6), int(top_rgb[2] * 0.55 + 10))
            _draw_vertical_gradient(img, loss_top, bot_rgb, step=2)
        else:
            _draw_vertical_gradient(img, top_rgb, bot_rgb, step=2)

        _draw_diagonal_stripes(img, (255, 255, 255, 7), spacing=48, width=12)
        _draw_glow_orb(img, 540, 188, 105 + (fi * 3 if is_final else 0), status_glow if is_final else theme_glow, alpha_max=82, scale=S)
        _draw_glow_orb(img, 140, 140, 95, theme_glow, alpha_max=44, scale=S)

        frame_border = border if is_final else title_accent
        _draw_glass_panel(img, [10, 10, W - 10, H - 10], radius=22, fill_rgba=(10, 12, 24, 155), outline=frame_border, width=3, scale=S)
        _draw_glass_panel(img, [24, 24, W - 24, 80], radius=14, fill_rgba=(18, 22, 44, 210), outline="#334155", width=2, scale=S)

        draw = ImageDraw.Draw(img)

        _draw_text_shadow(draw, (40, 38), arena_title, title_accent if not is_final else "#FFFFFF", f_title, scale=S, offset=2)

        if is_final:
            pill_lbl = f"WIN {mult}x" if won else badge_txt
            _draw_centered_pill(draw, [W - 166, 33, W - 36, 71], radius=12, fill=badge_bg, outline=border, text=pill_lbl, text_fill="#FFFFFF", font=f_badge, scale=S)
        else:
            _draw_centered_pill(draw, [W - 156, 33, W - 36, 71], radius=12, fill="#1E1B4B", outline=title_accent, text="PLAYING...", text_fill="#F8FAFC", font=_get_font(14, bold=True, scale=S), scale=S)

        _draw_text(draw, (40, 92), f"Player: {clean_p}   ·   Stake: {_fmt_num(stake)} {res_label}", "#E2E8F0", f_sub, scale=S)

        # Left Hero Result Panel
        _draw_glass_panel(img, [26, 118, 424, 294], radius=16, fill_rgba=(14, 18, 36, 210), outline=border if is_final else "#475569", width=2, scale=S)
        # Right Live Animated Stage
        _draw_glass_panel(img, [440, 118, W - 26, 294], radius=16, fill_rgba=(12, 16, 32, 220), outline=frame_border, width=2, scale=S)
        draw = ImageDraw.Draw(img)

        if is_final:
            if payout > stake:
                hero_val = f"+{_fmt_num(payout - stake)} {res_label}"
            elif abs(payout - stake) < 0.01:
                hero_val = "STAKE BACK"
            else:
                hero_val = f"-{_fmt_num(stake - payout)} {res_label}"
            hero_col = "#34D399" if won else ("#FBBF24" if payout > 0 else "#F87171")
            _draw_text(draw, (44, 134), hdr_txt, hero_col, _get_font(14, bold=True, scale=S), scale=S)
            _draw_text_shadow(draw, (44, 158), hero_val, "#FFFFFF", f_hero, scale=S, offset=2)
            _draw_text(draw, (44, 206), clean_summary, "#E2E8F0", f_big, scale=S)
            _draw_centered_pill(
                draw,
                [44, 242, 240, 276],
                radius=10,
                fill="#0F172A",
                outline=hero_col,
                text=f"NET: {net_str} {res_label}",
                text_fill=hero_col,
                font=_get_font(13, bold=True, scale=S),
                scale=S,
            )
            _draw_centered_pill(
                draw,
                [252, 242, 408, 276],
                radius=10,
                fill="#0F172A",
                outline="#64748B",
                text=f"MULT: {mult}x",
                text_fill="#FDE68A",
                font=_get_font(13, bold=True, scale=S),
                scale=S,
            )
        else:
            dots = "." * ((fi % 3) + 1)
            _draw_text(draw, (44, 146), "LIVE ROUND IN PROGRESS", title_accent, _get_font(13, bold=True, scale=S), scale=S)
            _draw_text_shadow(draw, (44, 174), f"Rolling{dots}" if g in ("dice", "7up") else (f"Spinning{dots}" if g in ("wheel", "slots", "coinflip") else f"Launching{dots}"), "#FFFFFF", f_hero, scale=S, offset=2)
            _draw_text(draw, (44, 224), f"Wager Locked: {_fmt_num(stake)} {res_label}", "#FDE68A", f_big, scale=S)
            _draw_text(draw, (44, 256), "Secure server RNG | odds: /odds", "#94A3B8", f_sub, scale=S)

        # Right Stage Center
        cx, cy = 547, 204

        from app.banner_art import draw_stage as _draw_stage, SUPPORTED as _ART_GAMES
        _handled = _draw_stage(draw, g, cx, cy, out, is_final, fi, prog, won, border) if g in _ART_GAMES else False
        if _handled:
            pass
        elif g == "coinflip":
            landed = str(out.get("landed", "heads")).upper()
            spin_cos = 1.0 if is_final else math.cos(fi * 1.2)
            rx = max(10, int(52 * abs(spin_cos)))
            ry = 52
            draw.ellipse([cx - rx + 4, cy - ry + 6, cx + rx + 4, cy + ry + 6], fill="#05060D")
            draw.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], fill="#B45309", outline="#FDE047", width=4)
            if rx > 20:
                draw.ellipse([cx - rx + 8, cy - ry + 8, cx + rx - 8, cy + ry - 8], fill="#D97706", outline="#FEF08A", width=2)
                face_letter = ("H" if landed == "HEADS" else "T") if is_final else ("H" if fi % 2 == 0 else "T")
                draw.text((cx, cy), face_letter, fill="#FFFFFF", font=_get_font(34, bold=True, scale=1), anchor="mm")
            if is_final:
                _draw_text(draw, (cx, 274), landed, "#FDE047", _get_font(14, bold=True, scale=1), anchor="mm", scale=1)

        elif g == "wheel":
            colors = ["#EF4444", "#F59E0B", "#10B981", "#3B82F6", "#8B5CF6", "#EC4899", "#14B8A6", "#F97316"]
            r = 58
            rot_offset = 0 if is_final else int((1.0 - prog) * 360)
            draw.ellipse([cx - r - 6, cy - r - 2, cx + r + 6, cy + r + 10], fill="#1E1B4B", outline="#FBBF24", width=3)
            for si, col in enumerate(colors):
                a0 = (si * 45 + rot_offset) % 360
                draw.pieslice([cx - r, cy - r + 4, cx + r, cy + r + 4], start=a0, end=a0 + 45, fill=col, outline="#0B1324", width=2)
            draw.ellipse([cx - 22, cy - 18, cx + 22, cy + 26], fill="#0F172A", outline="#FDE047", width=3)
            hub_txt = f"{mult}x" if is_final else "SPIN"
            draw.text((cx, cy + 4), hub_txt, fill="#FFFFFF", font=_get_font(12, bold=True, scale=1), anchor="mm")
            draw.polygon([(cx, cy - 48), (cx - 9, cy - 66), (cx + 9, cy - 66)], fill="#FDE047", outline="#0F172A")

        elif g == "crash":
            for gy in [148, 178, 208, 238]:
                draw.line([(456, gy), (636, gy)], fill="#1E293B", width=1)
            draw.line([(456, 182), (636, 182)], fill="#38BDF8", width=2)
            full_pts = [(460, 248), (490, 240), (522, 224), (556, 198), (590, 162), (622, 136)]
            n_show = len(full_pts) if is_final else max(2, int(2 + prog * (len(full_pts) - 2)))
            pts = full_pts[:n_show]
            draw.line(pts, fill=border if is_final else "#FB923C", width=5)
            ex, ey = pts[-1]
            draw.ellipse([ex - 9, ey - 9, ex + 9, ey + 9], fill="#FDE047" if won or not is_final else "#EF4444", outline="#FFFFFF", width=2)
            cp = out.get("crash_point", mult)
            live_m = f"{cp}x" if is_final else f"{round(1.0 + prog * 0.8, 2)}x"
            _draw_text(draw, (cx, 274), f"CRASH @ {live_m}" if is_final else f"CLIMBING {live_m}", border if is_final else "#FDE047", _get_font(13, bold=True, scale=1), anchor="mm", scale=1)

        elif g == "dice":
            roll = int(out.get("roll", 1))
            show_val = roll if is_final else ((fi % 6) + 1)
            _draw_die_face(draw, cx - 48, cy - 52, 96, show_val, "#F8FAFC", "#0F172A", border if is_final else "#34D399", scale=1)
            if is_final:
                _draw_text(draw, (cx, 274), f"ROLLED {roll}", "#34D399" if won else "#FCA5A5", _get_font(14, bold=True, scale=1), anchor="mm", scale=1)

        elif g == "7up":
            d1 = int(out.get("die1", 3))
            d2 = int(out.get("die2", 4))
            s1 = d1 if is_final else ((fi % 6) + 1)
            s2 = d2 if is_final else (((fi + 3) % 6) + 1)
            _draw_die_face(draw, cx - 78, cy - 42, 70, s1, "#F8FAFC", "#0F172A", "#38BDF8", scale=1)
            _draw_die_face(draw, cx + 8, cy - 42, 70, s2, "#F8FAFC", "#0F172A", "#FBBF24", scale=1)
            tot = s1 + s2
            _draw_text(draw, (cx, 274), f"TOTAL: {tot}" if is_final else f"ROLLING: {tot}", "#FDE047" if tot == 7 else "#38BDF8", _get_font(15, bold=True, scale=1), anchor="mm", scale=1)

        elif g == "dart":
            d_val = int(out.get("dart_val", 6))
            _draw_dartboard(draw, cx, cy - 6, 62, d_val, is_final, fi)
            lbl = str(out.get("zone", "BULLSEYE" if d_val == 6 else "HIT")).upper()
            if is_final:
                _draw_text(draw, (cx, 274), lbl, "#FDE047" if d_val == 6 else "#FB7185", _get_font(14, bold=True, scale=1), anchor="mm", scale=1)

        elif g == "slots":
            reels = list(out.get("reels", ["7", "7", "7"]))
            _draw_slot_machine(draw, cx, cy - 4, reels, is_final, fi, border if is_final else "#E879F9")
            if is_final:
                lbl = str(out.get("combo", "SPIN RESULT")).upper()
                _draw_text(draw, (cx, 274), lbl, "#FDE047" if won else "#E2E8F0", _get_font(13, bold=True, scale=1), anchor="mm", scale=1)

        elif g == "rps":
            p_move = str(out.get("player_move", "ROCK")).upper()[:8]
            b_move = str(out.get("bot_move", "SCISSORS")).upper()[:8]
            cycle = ["ROCK", "PAPER", "SCISSORS"]
            show_b = b_move if is_final else cycle[fi % 3]
            _draw_centered_pill(draw, [458, 140, 636, 180], radius=12, fill="#0C4A6E", outline="#38BDF8", text=f"YOU: {p_move}", text_fill="#E0F2FE", font=_get_font(14, bold=True, scale=1), scale=1)
            _draw_text(draw, (cx, 204), "VS", "#FDE047", _get_font(18, bold=True, scale=1), anchor="mm", scale=1)
            _draw_centered_pill(draw, [458, 226, 636, 266], radius=12, fill="#4C0519", outline=border if is_final else "#FB7185", text=f"BOT: {show_b}", text_fill="#FFE4E6", font=_get_font(14, bold=True, scale=1), scale=1)

        else:
            _draw_centered_pill(draw, [462, 174, 632, 234], radius=14, fill="#1E1B4B", outline=frame_border, text=g[:8].upper(), text_fill="#F8FAFC", font=_get_font(18, bold=True, scale=1), scale=1)

        # Celebratory gold/emerald confetti burst on WIN final frames
        if is_final and won:
            confetti_cols = ["#FDE047", "#34D399", "#38BDF8", "#F472B6", "#FB923C"]
            for k in range(10):
                ang = (k * 2 * math.pi / 10.0) + (fi * 0.22)
                rad = 56 + (fi - (n_frames - 4)) * 9
                sx = int(cx + math.cos(ang) * rad)
                sy = int((cy - 10) + math.sin(ang) * (rad * 0.82))
                if 126 <= sy <= 256 and 448 <= sx <= W - 34:
                    draw.ellipse([sx - 3, sy - 3, sx + 3, sy + 3], fill=confetti_cols[k % len(confetti_cols)])

        _draw_text(draw, (38, 314), "Ordinal Legacy Bet Arena  |  Secure server RNG  |  True odds: /odds", "#94A3B8", f_small, scale=S)

        frames.append(img)
        durations.append(1100 if fi == n_frames - 1 else (95 if not is_final else 170))

    return _encode_gif(frames, durations)


def generate_game_animation_gif(game_type: str) -> bytes:
    """Backwards-compatible quick animation helper."""
    return generate_live_logo_gif()


# ===========================================================================
# 5. BACKWARDS-COMPATIBLE STATIC PNG BANNERS
# ===========================================================================
def generate_dice_result_banner(player_name: str, res_type: str, stake: float, payout: float, won: bool, outcome: Dict[str, Any]) -> bytes:
    return generate_game_result_banner(
        "dice",
        player_name,
        res_type,
        stake,
        payout,
        round(payout / stake, 2) if stake > 0 else 0.0,
        f"Rolled {outcome.get('roll', 1)} ({str(outcome.get('choice', 'high')).upper()})",
        outcome,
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
    """Static PNG fallback wrapper (renders crisp final frame)."""
    gif_bytes = generate_live_game_result_gif(game_type, player_name, res_type, stake, payout, mult, summary, outcome)
    im = Image.open(io.BytesIO(gif_bytes))
    im.seek(im.n_frames - 1)
    buf = io.BytesIO()
    im.convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()
