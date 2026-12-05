"""Card layouts. All text is drawn here; the AI only supplies the background."""
from __future__ import annotations

from PIL import Image

from . import effects as fx
from . import ornaments as orn
from .spec import H, W, CardSpec
from .themes import BRAND_GOLD, Theme, get

COL_CX = 752           # right text column centre (boxoffice / announcement)
COL_W = 520
SAFE_BOTTOM = 1088     # nothing but ribbon + footer below this
RIBBON_CY = 1158
CREAM = [(0.0, (255, 253, 244)), (0.6, (250, 238, 212)), (1.0, (232, 210, 170))]


# ---------------------------------------------------------------- shared pieces
def _base(bg: Image.Image, theme: Theme, layout: str) -> Image.Image:
    img = fx.cover(bg, W, H)
    img = fx.grade(img, theme.tint, theme.tint_strength)
    if layout == "right":
        img = fx.scrim(img, theme.scrim, "right", 0.30, 0.95, 0.62)
    img = fx.scrim(img, theme.scrim, "bottom", 0.55 if layout == "right" else 0.38, 0.92, 0.80)
    img = fx.vignette(img, 0.55)
    return img.convert("RGBA")


def _finish(canvas: Image.Image, spec: CardSpec, theme: Theme, ribbon: bool = True) -> Image.Image:
    if ribbon and spec.ribbon_text:
        r = orn.ribbon(spec.ribbon_text, theme, width=860, height=74)
        fx.paste(canvas, r, (W - r.width) / 2, RIBBON_CY - 4 - 37)
    orn.bottom_band(canvas, 150)
    orn.footer(canvas)
    if spec.is_rumour:
        s = orn.seal(spec.rumour_word, theme, size=250)
        fx.paste(canvas, s, 10, 14)
    return canvas.convert("RGB")


def _kicker(canvas, text: str, theme: Theme, cx: float, top: int, width: int, align="center") -> int:
    """Serif caps kicker + ornament divider. Returns bottom y."""
    if not text:
        return top
    fit = fx.fit_text(text.upper(), "title", width, 56, 40, 30, max_lines=1, weight=700,
                      tracking_em=0.07, spacing=1.08, balance=False)
    if fit.truncated or fit.size < 30:
        fit = fx.fit_text(text.upper(), "title", width, 104, 40, 22, max_lines=2, weight=700,
                          tracking_em=0.07, spacing=1.08)
    m, _ = fx.text_mask(fit, align=align, pad=10)
    layer = fx.shadow_text_layer(m, theme.kicker, shadow=0.9, blur=5)
    if align == "right":
        x = cx + width / 2 - m.width + 10
        block_cx = x + m.width / 2
    else:
        x = cx - m.width / 2
        block_cx = cx
    fx.paste(canvas, layer, x, top - 10)
    y = top - 10 + m.height + 6
    dv = orn.divider(min(320, max(220, fit.width)), theme.line)
    fx.paste(canvas, dv, block_cx - dv.width / 2, y)
    return y + dv.height


def _title_fit(text: str, box_w: int, box_h: int, max_lines: int, big: int, role="title", weight=900):
    return fx.fit_text(text.upper(), role, box_w, box_h, big, 60, max_lines=max_lines, weight=weight,
                       tracking_em=0.015, spacing=0.92)


def _draw_title(canvas, fit, theme: Theme, cx: float, top: float, underline: bool = True) -> float:
    """Gold title with optional red brush underline. Returns bottom y (including brush)."""
    pad = 46
    m, bands = fx.text_mask(fit, align="center", pad=pad)
    asc, desc = fit.font.getmetrics()
    lh = fx.line_height(fit.font, fit.spacing)
    baseline = top + (len(fit.lines) - 1) * lh + asc
    bottom = baseline + 6
    if underline:
        last_w = fx.text_width(fit.lines[-1], fit.font, fit.tracking)
        bw = int(min(COL_W + 70, max(320, last_w * 1.15, fit.width * 0.92)))
        bh = int(max(60, min(104, bw * 0.19)))
        b = orn.brush(bw, bh, theme.accent)
        by = baseline - bh * 0.22
        fx.paste(canvas, b, cx - bw / 2 + 6, by)
        bottom = by + bh
    layer = fx.fancy_text(m, theme.title_grad, bands, edge=theme.title_edge, stroke=4, bevel=1.0,
                          shadow=0.85, shadow_offset=(0, 9), shadow_blur=12,
                          glow=theme.title_glow, glow_alpha=0.32, glow_blur=26)
    fx.paste(canvas, layer, cx - m.width / 2, top - pad)
    return bottom


def _stat_box(canvas, value: str, label: str, theme: Theme, cx: float, top: float, w=520, h=236) -> float:
    panel = orn.ornate_panel(w, h, theme)
    fx.paste(canvas, panel, cx - w / 2, top)
    vfit = fx.fit_text(value, "number", w - 90, 118, 124, 40, max_lines=1, weight=700,
                       tracking_em=0.0, spacing=1.0, balance=False)
    pad = 24
    m, bands = fx.text_mask(vfit, pad=pad)
    asc, desc = vfit.font.getmetrics()
    layer = fx.fancy_text(m, theme.title_grad, bands, edge=theme.title_edge, stroke=3, bevel=0.9,
                          shadow=0.8, shadow_offset=(0, 5), shadow_blur=8)
    # place by cap height so digits sit optically centred in the upper part
    cap = asc * 0.72
    vy = top + h * 0.40 - cap / 2 - (asc - cap) - pad
    fx.paste(canvas, layer, cx - m.width / 2, vy)
    if label:
        lfit = fx.fit_text(label.upper(), "sans", w - 110, 34, 27, 14, max_lines=1, weight=700,
                           tracking_em=0.26, balance=False)
        lm, _ = fx.text_mask(lfit, pad=6)
        ly = top + h * 0.72
        dv = orn.divider(min(260, w - 140), theme.line, height=22)
        fx.paste(canvas, dv, cx - dv.width / 2, ly - 26)
        fx.paste(canvas, fx.shadow_text_layer(lm, theme.label, blur=3), cx - lm.width / 2, ly)
    return top + h


# ---------------------------------------------------------------- templates
def _right_column(spec: CardSpec, bg: Image.Image, with_stat: bool) -> Image.Image:
    theme = get(spec.theme)
    canvas = _base(bg, theme, "right")
    k_bottom = _kicker(canvas, spec.kicker, theme, COL_CX + COL_W / 2 - 330, 64, 660, align="right")
    zone_top = max(k_bottom + 40, 190)
    stat = with_stat and bool(spec.stat_value)
    title_h = 300 if stat else 460
    fit = _title_fit(spec.title, COL_W, title_h, 2 if stat else 3, 190 if stat else 200)
    lh = fx.line_height(fit.font, fit.spacing)
    brush_extra = 70
    group_h = fit.height + brush_extra + (40 + 236 if stat else 0)
    zone_bottom = SAFE_BOTTOM - (10 if stat else 60)
    top = zone_top + max(0, (zone_bottom - zone_top - group_h) / 2)
    bottom = _draw_title(canvas, fit, theme, COL_CX, top)
    if stat:
        _stat_box(canvas, spec.stat_value, spec.stat_label, theme, COL_CX, min(bottom + 36, SAFE_BOTTOM - 236))
    return _finish(canvas, spec, theme)


def boxoffice(spec: CardSpec, bg: Image.Image) -> Image.Image:
    return _right_column(spec, bg, with_stat=True)


def announcement(spec: CardSpec, bg: Image.Image) -> Image.Image:
    return _right_column(spec, bg, with_stat=False)


def headline(spec: CardSpec, bg: Image.Image) -> Image.Image:
    theme = get(spec.theme)
    canvas = _base(bg, theme, "bottom")
    text = spec.headline or spec.title
    fit = fx.fit_text(text, "serif", 940, 340, 104, 44, max_lines=3, weight=900, spacing=1.04)
    pad = 30
    m, bands = fx.text_mask(fit, pad=pad)
    top = SAFE_BOTTOM - fit.height - 4
    # kicker above the headline
    if spec.kicker:
        kfit = fx.fit_text(spec.kicker.upper(), "title", 760, 44, 34, 20, max_lines=1, weight=700,
                           tracking_em=0.14, balance=False)
        km, _ = fx.text_mask(kfit, pad=8)
        ky = top - km.height - 34
        dv = orn.divider(120, theme.line, height=24)
        fx.paste(canvas, fx.shadow_text_layer(km, theme.kicker), (W - km.width) / 2, ky)
        for side in (-1, 1):
            x = W / 2 + side * (km.width / 2 + 10) - (dv.width if side < 0 else 0)
            fx.paste(canvas, dv.crop((0, 0, dv.width // 2, dv.height)) if side > 0 else
                     dv.crop((dv.width // 2, 0, dv.width, dv.height)),
                     x + (dv.width // 2 if side < 0 else 0), ky + km.height / 2 - dv.height / 2)
        # accent bar
        bar = orn.brush(180, 26, theme.accent)
        fx.paste(canvas, bar, (W - 180) / 2, ky + km.height + 2)
    layer = fx.fancy_text(m, CREAM, bands, edge=(20, 8, 4), stroke=2, bevel=0.35,
                          shadow=0.95, shadow_offset=(0, 6), shadow_blur=10,
                          glow=theme.title_glow, glow_alpha=0.18, glow_blur=30)
    fx.paste(canvas, layer, (W - m.width) / 2, top - pad)
    return _finish(canvas, spec, theme)


def event(spec: CardSpec, bg: Image.Image) -> Image.Image:
    theme = get(spec.theme)
    canvas = _base(bg, theme, "bottom")
    fr = orn.frame(W - 52, 1236 - 26, theme.line, chamfer=30, width=2.2)
    fx.paste(canvas, fr, 26, 26)
    fit = fx.fit_text(spec.title.upper(), "deco", 900, 290, 150, 56, max_lines=2, weight=None,
                      tracking_em=0.02, spacing=0.95)
    dv = orn.divider(460, theme.line)
    top = SAFE_BOTTOM - dv.height - 18 - fit.height
    pad = 46
    m, bands = fx.text_mask(fit, pad=pad)
    layer = fx.fancy_text(m, theme.title_grad, bands, edge=theme.title_edge, stroke=4, bevel=1.0,
                          shadow=0.85, shadow_offset=(0, 9), shadow_blur=12,
                          glow=theme.title_glow, glow_alpha=0.38, glow_blur=30)
    if spec.kicker:
        kfit = fx.fit_text(spec.kicker.upper(), "title", 820, 92, 40, 22, max_lines=2, weight=700,
                           tracking_em=0.16, spacing=1.1)
        km, _ = fx.text_mask(kfit, pad=8)
        ky = top - km.height - 26
        fx.paste(canvas, fx.shadow_text_layer(km, theme.kicker), (W - km.width) / 2, ky)
        sm = orn.divider(300, theme.line, height=24)
        fx.paste(canvas, sm, (W - sm.width) / 2, ky - 30)
    fx.paste(canvas, layer, (W - m.width) / 2, top - pad)
    # glints at the title corners
    sp = orn.sparkle(58)
    fx.paste(canvas, sp, (W - fit.width) / 2 - 66, top - 44)
    fx.paste(canvas, orn.sparkle(40), (W + fit.width) / 2 + 22, top + fit.height - 30)
    fx.paste(canvas, dv, (W - dv.width) / 2, top + fit.height + 12)
    return _finish(canvas, spec, theme)


RENDERERS = {"boxoffice": boxoffice, "announcement": announcement, "headline": headline, "event": event}


# ---------------------------------------------------------------- carousel slides
def _slide_base(bg: Image.Image, theme: Theme) -> Image.Image:
    img = fx.cover(bg, W, H)
    img = fx.blur_darken(img, 24, 0.55)
    img = fx.grade(img, theme.tint, theme.tint_strength)
    img = fx.vignette(img, 0.6)
    canvas = img.convert("RGBA")
    fr = orn.frame(W - 120, 1150, theme.line, chamfer=30, width=2.0)
    fx.paste(canvas, fr, 60, 70)
    return canvas


def slide(spec: CardSpec, bg: Image.Image, text: str, index: int, total: int) -> Image.Image:
    theme = get(spec.theme)
    canvas = _slide_base(bg, theme)
    # header: title in small gold caps
    if spec.title:
        hfit = fx.fit_text(spec.title.upper(), "title", 760, 70, 54, 26, max_lines=1, weight=900,
                           tracking_em=0.06, balance=False)
        hm, hb = fx.text_mask(hfit, pad=20)
        hl = fx.fancy_text(hm, theme.title_grad, hb, edge=theme.title_edge, stroke=2, bevel=0.7,
                           shadow=0.8, shadow_offset=(0, 4), shadow_blur=6)
        fx.paste(canvas, hl, (W - hm.width) / 2, 150 - 20)
    dv = orn.divider(380, theme.line)
    fx.paste(canvas, dv, (W - dv.width) / 2, 230)
    fit = fx.fit_text(text, "serif", 800, 640, 78, 36, max_lines=7, weight=600, spacing=1.22)
    m, _ = fx.text_mask(fit, pad=10)
    top = 300 + (720 - fit.height) / 2
    fx.paste(canvas, fx.shadow_text_layer(m, (255, 246, 228), shadow=0.9, blur=6), (W - m.width) / 2, top - 10)
    dv2 = orn.divider(380, theme.line)
    fx.paste(canvas, dv2, (W - dv2.width) / 2, 1060)
    cfit = fx.fit_text(f"{index} / {total}", "sans", 200, 30, 24, 14, max_lines=1, weight=600,
                       tracking_em=0.3, balance=False)
    cm, _ = fx.text_mask(cfit, pad=4)
    fx.paste(canvas, fx.shadow_text_layer(cm, theme.label), (W - cm.width) / 2, 1110)
    orn.bottom_band(canvas, 150)
    orn.footer(canvas)
    if spec.is_rumour:
        fx.paste(canvas, orn.seal(spec.rumour_word, theme, size=170), 8, 8)
    return canvas.convert("RGB")


def follow_slide(spec: CardSpec, bg: Image.Image, index: int, total: int) -> Image.Image:
    theme = get(spec.theme)
    canvas = _slide_base(bg, theme)
    y = 360
    f1 = fx.fit_text("FOLLOW", "title", 600, 70, 56, 30, max_lines=1, weight=700, tracking_em=0.4, balance=False)
    m1, _ = fx.text_mask(f1, pad=8)
    fx.paste(canvas, fx.shadow_text_layer(m1, theme.kicker), (W - m1.width) / 2, y)
    y += m1.height + 20
    f2 = fx.fit_text("@ohiseeeveryone", "serif", 860, 150, 120, 50, max_lines=1, weight=900, balance=False)
    m2, b2 = fx.text_mask(f2, pad=40)
    l2 = fx.fancy_text(m2, theme.title_grad, b2, edge=theme.title_edge, stroke=4, bevel=1.0,
                       shadow=0.85, glow=theme.title_glow, glow_alpha=0.35)
    fx.paste(canvas, l2, (W - m2.width) / 2, y - 40)
    y += f2.height + 8
    b = orn.brush(560, 72, theme.accent)
    fx.paste(canvas, b, (W - 560) / 2, y - 22)
    y += 90
    f3 = fx.fit_text("for daily celebrity news", "serif_italic", 800, 80, 56, 30, max_lines=1, weight=500, balance=False)
    m3, _ = fx.text_mask(f3, pad=8)
    fx.paste(canvas, fx.shadow_text_layer(m3, (255, 246, 228)), (W - m3.width) / 2, y)
    y += m3.height + 60
    dv = orn.divider(420, theme.line)
    fx.paste(canvas, dv, (W - dv.width) / 2, y)
    y += 60
    f4 = fx.fit_text("BOLLYWOOD. HOLLYWOOD. SOUTH CINEMA.", "sans", 820, 40, 28, 14, max_lines=1, weight=700,
                     tracking_em=0.16, balance=False)
    m4, _ = fx.text_mask(f4, pad=4)
    fx.paste(canvas, fx.shadow_text_layer(m4, theme.label), (W - m4.width) / 2, y)
    y += m4.height + 14
    f5 = fx.fit_text("EVERYTHING CELEBRITIES.", "sans", 820, 40, 28, 14, max_lines=1, weight=700,
                     tracking_em=0.16, balance=False)
    m5, _ = fx.text_mask(f5, pad=4)
    fx.paste(canvas, fx.shadow_text_layer(m5, theme.label), (W - m5.width) / 2, y)
    cfit = fx.fit_text(f"{index} / {total}", "sans", 200, 30, 24, 14, max_lines=1, weight=600,
                       tracking_em=0.3, balance=False)
    cm, _ = fx.text_mask(cfit, pad=4)
    fx.paste(canvas, fx.shadow_text_layer(cm, theme.label), (W - cm.width) / 2, 1110)
    orn.bottom_band(canvas, 150)
    orn.footer(canvas)
    return canvas.convert("RGB")
