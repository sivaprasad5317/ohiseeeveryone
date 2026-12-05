"""Decorative pieces, drawn supersampled for clean anti-aliasing."""
from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import effects as fx
from . import fonts
from .themes import BRAND_GOLD, Theme

SS = 3  # supersample factor
ORN_DIR = Path(__file__).resolve().parents[2] / "assets" / "ornaments"


def _down(mask: Image.Image, w: int, h: int) -> Image.Image:
    return mask.resize((w, h), Image.LANCZOS)


def _diamond(d: ImageDraw.ImageDraw, cx, cy, rx, ry, fill=255, width=0):
    pts = [(cx, cy - ry), (cx + rx, cy), (cx, cy + ry), (cx - rx, cy)]
    if width:
        d.polygon(pts, outline=fill, width=width)
    else:
        d.polygon(pts, fill=fill)


# ---------------------------------------------------------------- divider
def divider(width: int, stops=BRAND_GOLD, height: int = 30) -> Image.Image:
    """─────◆ ◈ ◆───── with tapering lines, scroll curls and dots."""
    W, H = width * SS, height * SS
    m = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(m)
    cx, cy = W / 2, H / 2
    # tapering lines
    gap = 34 * SS
    for side in (-1, 1):
        x0 = cx + side * gap
        x1 = cx + side * (W / 2 - 4 * SS)
        th = 2.2 * SS
        d.polygon([(x0, cy - th), (x1, cy - 0.3 * SS), (x1, cy + 0.3 * SS), (x0, cy + th)], fill=255)
        # little curls near the centre
        r = 7 * SS
        ccx = cx + side * (gap - 2 * SS)
        d.arc([ccx - r, cy - 2 * r, ccx + r, cy], 90 if side > 0 else 0, 270 if side > 0 else 180,
              fill=255, width=int(1.6 * SS))
        d.arc([ccx - r, cy, ccx + r, cy + 2 * r], -90 if side > 0 else 180, 90 if side > 0 else 360,
              fill=255, width=int(1.6 * SS))
        # dots
        for k, rr in ((0.55, 2.4), (0.78, 1.8)):
            px = cx + side * (W / 2) * k
            d.ellipse([px - rr * SS, cy - rr * SS - 5 * SS, px + rr * SS, cy + rr * SS - 5 * SS], fill=0)
        _diamond(d, cx + side * (W / 2 - 4 * SS), cy, 3 * SS, 3 * SS)
    _diamond(d, cx, cy, 11 * SS, 11 * SS)
    _diamond(d, cx, cy, 6 * SS, 6 * SS, fill=0)
    _diamond(d, cx, cy, 3 * SS, 3 * SS)
    for side in (-1, 1):
        _diamond(d, cx + side * 17 * SS, cy, 4 * SS, 4 * SS)
    return fx.colorize(_down(m, width, height), stops, horizontal=False)


# ---------------------------------------------------------------- ornate panel
def _chamfer(x0, y0, x1, y1, c):
    return [(x0 + c, y0), (x1 - c, y0), (x1, y0 + c), (x1, y1 - c), (x1 - c, y1), (x0 + c, y1),
            (x0, y1 - c), (x0, y0 + c)]


def ornate_panel(w: int, h: int, theme: Theme, fill_alpha: int | None = None) -> Image.Image:
    """Dark panel with double gold border, cut corners and corner jewels."""
    W, H = w * SS, h * SS
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    # fill
    fm = Image.new("L", (W, H), 0)
    ImageDraw.Draw(fm).polygon(_chamfer(6 * SS, 6 * SS, W - 6 * SS, H - 6 * SS, 22 * SS), fill=255)
    fm = _down(fm, w, h)
    inner = fx.vgrad(w, h, [(0, tuple(min(255, int(c * 1.6)) for c in theme.panel)), (0.5, theme.panel),
                            (1, tuple(int(c * 0.6) for c in theme.panel))]).convert("RGBA")
    inner.putalpha(fm.point(lambda v: v * (fill_alpha or theme.panel_alpha) // 255))
    # soft shadow behind the panel
    sh = fm.filter(ImageFilter.GaussianBlur(14))
    out = Image.alpha_composite(out, fx.solid(sh, (0, 0, 0), 0.6))
    out = Image.alpha_composite(out, inner)
    # borders
    lm = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(lm)
    d.polygon(_chamfer(6 * SS, 6 * SS, W - 6 * SS, H - 6 * SS, 22 * SS), outline=255, width=int(3.2 * SS))
    d.polygon(_chamfer(15 * SS, 15 * SS, W - 15 * SS, H - 15 * SS, 16 * SS), outline=255, width=int(1.2 * SS))
    # corner jewels and notches
    for (cx, cy) in ((6, 6), (w - 6, 6), (6, h - 6), (w - 6, h - 6)):
        jx = cx * SS + (11 * SS if cx < w / 2 else -11 * SS)
        jy = cy * SS + (11 * SS if cy < h / 2 else -11 * SS)
        _diamond(d, jx, jy, 6 * SS, 6 * SS)
    # mid-edge diamonds breaking the border
    for (cx, cy) in ((W / 2, 6 * SS), (W / 2, H - 6 * SS)):
        _diamond(d, cx, cy, 14 * SS, 9 * SS, fill=0)
        _diamond(d, cx, cy, 14 * SS, 9 * SS, width=int(2 * SS))
        _diamond(d, cx, cy, 5 * SS, 4 * SS)
    lm = _down(lm, w, h)
    sh2 = lm.filter(ImageFilter.GaussianBlur(3))
    out = Image.alpha_composite(out, fx.solid(sh2, (0, 0, 0), 0.7))
    out = Image.alpha_composite(out, fx.colorize(lm, theme.line))
    return out


def frame(w: int, h: int, stops=BRAND_GOLD, chamfer: int = 26, width: float = 2.0) -> Image.Image:
    """Thin full-card frame with corner diamonds (event + slides)."""
    W, H = w * SS, h * SS
    m = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(m)
    d.polygon(_chamfer(0, 0, W - 1, H - 1, chamfer * SS), outline=255, width=int(width * SS))
    d.polygon(_chamfer(9 * SS, 9 * SS, W - 9 * SS, H - 9 * SS, (chamfer - 6) * SS), outline=255, width=int(0.9 * SS))
    for (cx, cy) in ((chamfer * 0.45, chamfer * 0.45), (w - chamfer * 0.45, chamfer * 0.45),
                     (chamfer * 0.45, h - chamfer * 0.45), (w - chamfer * 0.45, h - chamfer * 0.45)):
        _diamond(d, cx * SS, cy * SS, 5 * SS, 5 * SS)
    m = _down(m, w, h)
    return fx.colorize(m, stops)


# ---------------------------------------------------------------- ribbon
def ribbon(text: str, theme: Theme, width: int = 900, height: int = 76) -> Image.Image:
    """Gold banner with folded swallow-tail ends and stitched edges."""
    tail = int(height * 0.95)
    drop = int(height * 0.28)
    total_w, total_h = width + 2 * tail, height + drop + 24
    W, H = total_w * SS, total_h * SS
    out = Image.new("RGBA", (total_w, total_h), (0, 0, 0, 0))
    bx0, bx1 = tail * SS, (tail + width) * SS
    by0, by1 = 4 * SS, (4 + height) * SS

    # tails (behind)
    tm = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(tm)
    notch = tail * 0.45 * SS
    ty0, ty1 = by0 + drop * SS, by1 + drop * SS
    d.polygon([(bx0 + 30 * SS, ty0), (0, ty0), (notch, (ty0 + ty1) / 2), (0, ty1), (bx0 + 30 * SS, ty1)], fill=255)
    d.polygon([(bx1 - 30 * SS, ty0), (W, ty0), (W - notch, (ty0 + ty1) / 2), (W, ty1), (bx1 - 30 * SS, ty1)], fill=255)
    tm = _down(tm, total_w, total_h)
    dark_stops = [(0, tuple(int(c * 0.86) for c in theme.ribbon_grad[1][1])),
                  (1, tuple(int(c * 0.62) for c in theme.ribbon_grad[-1][1]))]
    # folds (darkest triangles linking band to tails)
    fm = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(fm)
    d.polygon([(bx0, by1), (bx0 + 30 * SS, by1 + drop * SS), (bx0 + 30 * SS, by1)], fill=255)
    d.polygon([(bx1, by1), (bx1 - 30 * SS, by1 + drop * SS), (bx1 - 30 * SS, by1)], fill=255)
    fm = _down(fm, total_w, total_h)

    # main band
    bm = Image.new("L", (W, H), 0)
    ImageDraw.Draw(bm).rectangle([bx0, by0, bx1, by1], fill=255)
    bm = _down(bm, total_w, total_h)

    shadow = Image.new("L", (total_w, total_h), 0)
    shadow.paste(fx.dilate(Image.composite(bm, tm, bm), 2).filter(ImageFilter.GaussianBlur(9)), (0, 7))
    out = Image.alpha_composite(out, fx.solid(shadow, (0, 0, 0), 0.65))
    out = Image.alpha_composite(out, fx.colorize(tm, dark_stops))
    out = Image.alpha_composite(out, fx.solid(fm, theme.ribbon_fold))
    band = fx.colorize(bm, theme.ribbon_grad)
    # metallic sheen: brighter in the middle horizontally
    sheen = fx.hgrad(total_w, total_h, [(0, (0, 0, 0)), (0.5, (60, 50, 30)), (1, (0, 0, 0))])
    band_rgb = Image.fromarray(np.clip(np.asarray(band.convert("RGB"), np.int16) + np.asarray(sheen, np.int16), 0, 255).astype(np.uint8))
    band_rgb = band_rgb.convert("RGBA")
    band_rgb.putalpha(bm)
    out = Image.alpha_composite(out, band_rgb)

    # stitched edge lines
    sm = Image.new("L", (total_w, total_h), 0)
    d = ImageDraw.Draw(sm)
    for yy in (4 + 6, 4 + height - 7):
        for x in range(tail + 10, tail + width - 10, 12):
            d.line([(x, yy), (x + 6, yy)], fill=160, width=1)
    out = Image.alpha_composite(out, fx.solid(sm, theme.ribbon_text, 0.55))

    # text
    if text:
        fit = fx.fit_text(text.upper(), "sans", width - 70, int(height * 0.62), int(height * 0.48), 16,
                          max_lines=1, weight=800, tracking_em=0.12, balance=False)
        tmask, _ = fx.text_mask(fit, pad=4)
        light = (255, 248, 220) if sum(theme.ribbon_text) < 300 else (60, 0, 60)
        emb = fx.solid(tmask, light, 0.45)
        tx = tail + (width - tmask.width) / 2
        asc, desc = fit.font.getmetrics()
        cap_center = 4 + (asc - desc * 0.2) * 0.5  # visual centre of caps inside the mask
        ty = 4 + height / 2 - cap_center - 2
        fx.paste(out, emb, tx, ty + 1.5)
        fx.paste(out, fx.solid(tmask, theme.ribbon_text), tx, ty)
    return out


# ---------------------------------------------------------------- rumour seal
def seal(word: str, theme: Theme, size: int = 230, angle: float = -14) -> Image.Image:
    S = size * SS
    m = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(m)
    c = S / 2
    pts = []
    n = 56
    for i in range(n * 2):
        r = (c - 2 * SS) if i % 2 == 0 else (c - 13 * SS)
        a = math.pi * i / n
        pts.append((c + r * math.cos(a), c + r * math.sin(a)))
    d.polygon(pts, fill=255)
    body = _down(m, size, size)

    ring = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(ring)
    r1, r2 = c - 24 * SS, c - 33 * SS
    d.ellipse([c - r1, c - r1, c + r1, c + r1], outline=255, width=int(3 * SS))
    d.ellipse([c - r2, c - r2, c + r2, c + r2], outline=255, width=int(1.3 * SS))
    for side in (-1, 1):  # small stars
        for k, rr in ((0.0, 9), (0.16, 6)):
            sx, sy = c + side * (k * S), c - 0.25 * S + (abs(k) * 0.3 * S)
            _star(d, sx, sy - 0 * SS, rr * SS)
    ring = _down(ring, size, size)

    out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    sh = Image.new("L", (size, size), 0)
    sh.paste(body.filter(ImageFilter.GaussianBlur(8)), (0, 6))
    out = Image.alpha_composite(out, fx.solid(sh, (0, 0, 0), 0.6))
    acc = theme.accent
    out = Image.alpha_composite(out, fx.colorize(body, [(0, tuple(min(255, int(v * 1.25)) for v in acc)),
                                                        (1, tuple(int(v * 0.6) for v in acc))]))
    cream = (255, 240, 214)
    out = Image.alpha_composite(out, fx.solid(ring, cream))

    word = word.upper()
    fit = fx.fit_text(word, "sans", int(size * 0.64), int(size * 0.22), int(size * 0.19), 14,
                      max_lines=1, weight=900, tracking_em=0.04, balance=False)
    tm, _ = fx.text_mask(fit, pad=2)
    fx.paste(out, fx.solid(tm, cream), (size - tm.width) / 2, size / 2 - tm.height / 2)
    sub = fx.fit_text("UNCONFIRMED", "sans", int(size * 0.5), int(size * 0.1), int(size * 0.07), 9,
                      max_lines=1, weight=700, tracking_em=0.18, balance=False)
    sm, _ = fx.text_mask(sub, pad=2)
    fx.paste(out, fx.solid(sm, cream), (size - sm.width) / 2, size / 2 + tm.height / 2 + 2)

    # stamp grunge: knock out random specks
    rng = np.random.default_rng(7)
    a = np.asarray(out.getchannel("A"), np.float32)
    noise = rng.random(a.shape)
    noise = np.asarray(Image.fromarray((noise * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.2)), np.float32) / 255
    a = a * np.clip((noise - 0.30) * 5, 0.55, 1.0)
    out.putalpha(Image.fromarray(a.clip(0, 255).astype(np.uint8)))
    return out.rotate(angle, resample=Image.BICUBIC, expand=True)


def _star(d: ImageDraw.ImageDraw, cx, cy, r, points=5, fill=255):
    pts = []
    for i in range(points * 2):
        rr = r if i % 2 == 0 else r * 0.45
        a = -math.pi / 2 + math.pi * i / points
        pts.append((cx + rr * math.cos(a), cy + rr * math.sin(a)))
    d.polygon(pts, fill=fill)


def sparkle(size: int, color=(255, 244, 210)) -> Image.Image:
    """Four-point glint for the event template."""
    S = size * SS
    m = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(m)
    c = S / 2
    w = S * 0.07
    d.polygon([(c, 0), (c + w, c - w), (S, c), (c + w, c + w), (c, S), (c - w, c + w), (0, c), (c - w, c - w)], fill=255)
    m = _down(m, size, size)
    glow = m.filter(ImageFilter.GaussianBlur(size * 0.12))
    out = fx.solid(glow, color, 0.9)
    return Image.alpha_composite(out, fx.solid(m, color))


# ---------------------------------------------------------------- brush stroke
@lru_cache(maxsize=1)
def _brush_alpha() -> Image.Image:
    return Image.open(ORN_DIR / "brush_stroke.png").getchannel("A")


def brush(width: int, height: int, color) -> Image.Image:
    a = _brush_alpha().resize((width, height), Image.LANCZOS)
    a = a.point(lambda v: int(255 * (v / 255) ** 0.55))  # denser paint
    rgb = np.asarray(Image.new("RGB", (width, height), color), np.float32)
    # lighter top edge, deeper bottom: wet-paint depth
    shade = np.linspace(1.3, 0.85, height)[:, None, None]
    img = Image.fromarray(np.clip(rgb * shade, 0, 255).astype(np.uint8), "RGB").convert("RGBA")
    img.putalpha(a)
    sh = Image.new("L", (width, height), 0)
    sh.paste(a.filter(ImageFilter.GaussianBlur(6)), (0, 5))
    out = fx.solid(sh, (0, 0, 0), 0.45)
    return Image.alpha_composite(out, img)


# ---------------------------------------------------------------- footer
FOOTER_TEXT = "OH I SEE EVERYONE"


def footer(canvas: Image.Image, y_center: int = 1302) -> None:
    """Brand footer: identical in every theme."""
    w, h = canvas.size
    fit = fx.fit_text(FOOTER_TEXT, "title", 520, 40, 31, 20, max_lines=1, weight=700,
                      tracking_em=0.42, balance=False)
    tm, bands = fx.text_mask(fit, pad=12)
    layer = fx.fancy_text(tm, BRAND_GOLD, bands, edge=(30, 14, 4), stroke=1, bevel=0.5,
                          shadow=0.9, shadow_offset=(0, 3), shadow_blur=5)
    asc, _ = fit.font.getmetrics()
    tx = (w - tm.width) / 2
    ty = y_center - 12 - asc * 0.62
    fx.paste(canvas, layer, tx, ty)
    # thin gold lines either side
    gap = 26
    line_w = int((w - tm.width + 24) / 2 - gap - 70)
    for side in (-1, 1):
        lm = Image.new("L", (line_w * SS, 12 * SS), 0)
        d = ImageDraw.Draw(lm)
        cy = 6 * SS
        if side < 0:
            d.polygon([(0, cy - 0.4 * SS), (line_w * SS - 10 * SS, cy - 1.2 * SS),
                       (line_w * SS - 10 * SS, cy + 1.2 * SS), (0, cy + 0.4 * SS)], fill=255)
            _diamond(d, line_w * SS - 5 * SS, cy, 5 * SS, 4 * SS)
        else:
            d.polygon([(10 * SS, cy - 1.2 * SS), (line_w * SS, cy - 0.4 * SS),
                       (line_w * SS, cy + 0.4 * SS), (10 * SS, cy + 1.2 * SS)], fill=255)
            _diamond(d, 5 * SS, cy, 5 * SS, 4 * SS)
        lm = _down(lm, line_w, 12)
        layer = fx.colorize(lm, BRAND_GOLD, horizontal=True)
        x = tx + 12 - gap - line_w if side < 0 else tx + tm.width - 12 + gap
        fx.paste(canvas, layer, x, y_center - 6)


def bottom_band(canvas: Image.Image, height: int = 120) -> None:
    """Darken the bottom so the footer always reads."""
    w, h = canvas.size
    g = fx.vgrad(1, height, [(0, (0, 0, 0)), (1, (255, 255, 255))]).convert("L").resize((w, height))
    g = g.point(lambda v: int(v * 0.8))
    band = Image.new("RGBA", (w, height), (0, 0, 0, 0))
    band.putalpha(g)
    canvas.alpha_composite(band, (0, h - height))
