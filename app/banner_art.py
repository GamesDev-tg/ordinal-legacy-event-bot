"""Stage artwork for result banners. Every picture is drawn from the REAL outcome
(wheel lands on the real segment, roulette ball on the real pocket, crash curve ends at the
real crash point), so what the player sees is what the server decided."""
import math
import random
from typing import Any, Dict, Tuple
from PIL import ImageDraw

ROULETTE_ORDER = [0, 32, 15, 19, 4, 21, 2, 25, 17, 34, 6, 27, 13, 36, 11, 30, 8, 23, 10, 5, 24,
                  16, 33, 1, 20, 14, 31, 9, 22, 18, 29, 7, 28, 12, 35, 3, 26]
_RED = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}
SUPPORTED = ("roulette", "towers", "wheel", "crash", "rps")


def _pocket_color(n: int) -> str:
    return "#16A34A" if n == 0 else ("#DC2626" if n in _RED else "#111827")


def _mult_color(m: float) -> str:
    if m <= 0:
        return "#374151"
    if m < 1.0:
        return "#F97316"
    if m < 1.2:
        return "#0D9488"
    if m < 1.4:
        return "#2563EB"
    if m < 1.7:
        return "#7C3AED"
    return "#EAB308"


def _font(size: int, bold: bool = True):
    from app.banner_engine import _get_font
    return _get_font(size, bold=bold, scale=1)


def _label(draw, xy, text, fill, size=13, anchor="mm"):
    draw.text(xy, text, fill=fill, font=_font(size), anchor=anchor)


def _roulette(draw, cx, cy, out, is_final, fi, prog, border):
    r, step = 62, 360.0 / 37
    pocket = int(out.get("pocket", 0))
    idx = ROULETTE_ORDER.index(pocket) if pocket in ROULETTE_ORDER else 0
    rot = -90 - (idx + 0.5) * step + (0 if is_final else (1.0 - prog) * 540)
    draw.ellipse([cx - r - 7, cy - r - 7, cx + r + 7, cy + r + 7], fill="#78350F", outline="#FBBF24", width=3)
    for i, n in enumerate(ROULETTE_ORDER):
        a0 = rot + i * step
        draw.pieslice([cx - r, cy - r, cx + r, cy + r], start=a0, end=a0 + step, fill=_pocket_color(n), outline="#E5E7EB", width=1)
    draw.ellipse([cx - 38, cy - 38, cx + 38, cy + 38], fill="#0F172A", outline="#FBBF24", width=2)
    if is_final:
        _label(draw, (cx, cy - 2), str(pocket), "#FFFFFF", 26)
        _label(draw, (cx, cy + 22), str(out.get("color", "")).upper(), "#FDE68A", 10)
        ba = -90.0
    else:
        _label(draw, (cx, cy), "SPIN", "#FDE68A", 14)
        ba = -90.0 + (1.0 - prog) * -720 + 40
    bx, by = cx + math.cos(math.radians(ba)) * (r - 6), cy + math.sin(math.radians(ba)) * (r - 6)
    draw.ellipse([bx - 5, by - 5, bx + 5, by + 5], fill="#F8FAFC", outline="#94A3B8")
    draw.polygon([(cx, cy - r - 4), (cx - 7, cy - r - 17), (cx + 7, cy - r - 17)], fill="#FDE047", outline="#0F172A")
    if is_final:
        _label(draw, (cx, 276), f"BET: {str(out.get('bet', '')).upper()}", border, 12)


def _wheel(draw, cx, cy, out, is_final, fi, prog, border):
    segs = out.get("segments") or [0, 0, 0.3, 1.1, 1.1, 1.3, 1.5, 1.9]
    n = len(segs)
    step = 360.0 / n
    idx = int(out.get("landed_index", 0)) % n
    rot = -90 - (idx + 0.5) * step + (0 if is_final else (1.0 - prog) * 540)
    r = 60
    draw.ellipse([cx - r - 7, cy - r - 7, cx + r + 7, cy + r + 7], fill="#1E1B4B", outline="#FBBF24", width=3)
    for i, m in enumerate(segs):
        a0 = rot + i * step
        draw.pieslice([cx - r, cy - r, cx + r, cy + r], start=a0, end=a0 + step, fill=_mult_color(float(m)), outline="#0B1324", width=2)
        am = math.radians(a0 + step / 2)
        _label(draw, (cx + math.cos(am) * 41, cy + math.sin(am) * 41), f"{m:g}x", "#FFFFFF", 9)
    draw.ellipse([cx - 17, cy - 17, cx + 17, cy + 17], fill="#0F172A", outline="#FDE047", width=2)
    _label(draw, (cx, cy), f"{float(out.get('multiplier', 0)):g}x" if is_final else "GO", "#FFFFFF", 11)
    draw.polygon([(cx, cy - r + 2), (cx - 8, cy - r - 13), (cx + 8, cy - r - 13)], fill="#FDE047", outline="#0F172A")


def _crash(draw, cx, cy, out, is_final, fi, prog, border, won):
    x0, x1, yb, yt = 456, 636, 262, 138
    cp = float(out.get("crash_point", 1.0))
    tg = float(out.get("target", 1.5))
    ymax = min(8.0, max(2.0, cp * 1.15, tg * 1.2))
    def ypix(m): return yb - (min(m, ymax) - 1.0) / (ymax - 1.0) * (yb - yt)
    for g in range(5):
        y = yb - g * (yb - yt) / 4
        draw.line([(x0, y), (x1, y)], fill="#1E293B", width=1)
    ty = ypix(tg)
    for x in range(x0, x1, 10):
        draw.line([(x, ty), (x + 5, ty)], fill="#38BDF8", width=2)
    _label(draw, (x1 - 2, ty - 9), f"TARGET {tg:g}x", "#7DD3FC", 9, "rm")
    t_end = 1.0 if is_final else max(0.05, prog)
    pts = []
    for k in range(41):
        t = t_end * k / 40
        m = max(1.0, cp) ** t if cp > 1.0 else 1.0
        pts.append((x0 + t * (x1 - x0 - 10) , ypix(m)))
    if len(pts) > 1:
        draw.line(pts, fill=(border if is_final else "#FB923C"), width=4)
    ex, ey = pts[-1]
    if is_final and not won:
        for d in (-1, 1):
            draw.line([(ex - 8, ey - 8 * d), (ex + 8, ey + 8 * d)], fill="#EF4444", width=4)
        _label(draw, (cx, 276), f"CRASHED @ {cp:g}x", "#FCA5A5", 12)
    elif is_final:
        draw.ellipse([ex - 7, ey - 7, ex + 7, ey + 7], fill="#34D399", outline="#FFFFFF", width=2)
        _label(draw, (cx, 276), f"CASHED OUT {tg:g}x (crash {cp:g}x)", "#6EE7B7", 11)
    else:
        draw.ellipse([ex - 6, ey - 6, ex + 6, ey + 6], fill="#FDE047", outline="#FFFFFF", width=2)
        _label(draw, (cx, 276), f"CLIMBING {max(1.0, cp) ** t_end:.2f}x", "#FDE047", 12)


def _towers(draw, cx, cy, out, is_final, fi, prog, border):
    target = int(out.get("floors_target", 1))
    cleared = int(out.get("floors_cleared", 0))
    rng = random.Random(f"{target}-{cleared}-{out.get('won')}")
    shown = target if is_final else int(prog * (target + 1))
    dw, dh, gap = 38, 30, 6
    left = cx - (4 * dw + 3 * gap) / 2
    for f in range(3):                       # floor 1 at the bottom
        y = 252 - f * 44
        active = f < target
        trap_at = rng.randrange(4)
        pick = rng.choice([i for i in range(4) if i != trap_at])
        for d in range(4):
            x = left + d * (dw + gap)
            fill, ol = "#1F2937", "#374151"
            mark = None
            if active and f < shown:
                if f < cleared:
                    if d == pick: fill, ol, mark = "#065F46", "#34D399", "ok"
                elif f == cleared and not out.get("won"):
                    if d == trap_at: fill, ol, mark = "#7F1D1D", "#F87171", "x"
                    else: fill, ol = "#312E81", "#6366F1"
                else:
                    fill, ol = "#312E81", "#6366F1"
            elif active:
                fill, ol = "#312E81", "#6366F1"
            draw.rounded_rectangle([x, y - dh, x + dw, y], radius=7, fill=fill, outline=ol, width=2)
            if mark == "ok":
                draw.line([(x + 10, y - 15), (x + 17, y - 8), (x + 29, y - 23)], fill="#A7F3D0", width=4)
            elif mark == "x":
                draw.line([(x + 11, y - 22), (x + 27, y - 8)], fill="#FECACA", width=4)
                draw.line([(x + 11, y - 8), (x + 27, y - 22)], fill="#FECACA", width=4)
        _label(draw, (left - 12, y - dh / 2), str(f + 1), "#94A3B8" if active else "#475569", 11)
    _label(draw, (cx, 276), f"CLIMBED {cleared}/{target} FLOORS" if is_final else "CLIMBING...", border if is_final else "#C7D2FE", 11)


def _hand(draw, kind, cx, cy, col, edge):
    if kind == "rock":
        draw.rounded_rectangle([cx - 22, cy - 14, cx + 22, cy + 22], radius=12, fill=col, outline=edge, width=2)
        for i in range(4):
            draw.ellipse([cx - 22 + i * 11, cy - 22, cx - 22 + i * 11 + 12, cy - 6], fill=col, outline=edge, width=2)
    elif kind == "paper":
        draw.rounded_rectangle([cx - 22, cy - 4, cx + 22, cy + 24], radius=8, fill=col, outline=edge, width=2)
        for i in range(4):
            draw.rounded_rectangle([cx - 22 + i * 11, cy - 28, cx - 22 + i * 11 + 9, cy], radius=4, fill=col, outline=edge, width=2)
    else:
        draw.rounded_rectangle([cx - 14, cy + 4, cx + 14, cy + 26], radius=8, fill=col, outline=edge, width=2)
        draw.line([(cx - 4, cy + 6), (cx - 18, cy - 24)], fill=edge, width=9)
        draw.line([(cx + 4, cy + 6), (cx + 18, cy - 24)], fill=edge, width=9)
        draw.line([(cx - 4, cy + 6), (cx - 18, cy - 24)], fill=col, width=5)
        draw.line([(cx + 4, cy + 6), (cx + 18, cy - 24)], fill=col, width=5)


def _rps(draw, cx, cy, out, is_final, fi, prog, border):
    p = str(out.get("player_move", "rock")).lower()
    b = str(out.get("bot_move", "rock")).lower()
    cycle = ["rock", "paper", "scissors"]
    show_b = b if is_final else cycle[fi % 3]
    show_p = p if is_final else cycle[(fi + 1) % 3] if fi < 3 else p
    _hand(draw, "rock" if False else show_p, cx - 48, cy - 6, "#38BDF8", "#0C4A6E")
    _hand(draw, show_b, cx + 48, cy - 6, "#FB7185", "#4C0519")
    _label(draw, (cx, cy - 6), "VS", "#FDE047", 16)
    _label(draw, (cx - 48, 252), "YOU", "#7DD3FC", 11)
    _label(draw, (cx + 48, 252), "BOT", "#FDA4AF", 11)
    if is_final:
        _label(draw, (cx, 276), "TIE: STAKE BACK" if out.get("tie") else ("YOU WIN" if out.get("won") else "BOT WINS"), border, 12)


def draw_stage(draw: ImageDraw.ImageDraw, g: str, cx: int, cy: int, out: Dict[str, Any], is_final: bool,
               fi: int, prog: float, won: bool, border: str) -> bool:
    """Draws the right-hand stage for the games above. Returns True if it handled `g`."""
    if g == "roulette": _roulette(draw, cx, cy - 4, out, is_final, fi, prog, border)
    elif g == "wheel": _wheel(draw, cx, cy - 4, out, is_final, fi, prog, border)
    elif g == "crash": _crash(draw, cx, cy, out, is_final, fi, prog, border, won)
    elif g == "towers": _towers(draw, cx, cy, out, is_final, fi, prog, border)
    elif g == "rps": _rps(draw, cx, cy, out, is_final, fi, prog, border)
    else: return False
    return True
