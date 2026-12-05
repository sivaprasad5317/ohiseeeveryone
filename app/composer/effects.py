"""Low-level drawing: gradients, text masks, gold text effects, auto-fit, grading."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from . import fonts

Stops = list[tuple[float, tuple[int, int, int]]]


# ---------------------------------------------------------------- gradients
def _ramp(n: int, stops: Stops) -> np.ndarray:
    t = np.linspace(0.0, 1.0, max(n, 1))
    pos = [s[0] for s in stops]
    cols = np.array([s[1] for s in stops], dtype=np.float32)
    return np.stack([np.interp(t, pos, cols[:, c]) for c in range(3)], axis=1)


def vgrad(w: int, h: int, stops: Stops) -> Image.Image:
    ramp = _ramp(h, stops)
    arr = np.repeat(ramp[:, None, :], w, axis=1)
    return Image.fromarray(arr.clip(0, 255).astype(np.uint8), "RGB")


def hgrad(w: int, h: int, stops: Stops) -> Image.Image:
    ramp = _ramp(w, stops)
    arr = np.repeat(ramp[None, :, :], h, axis=0)
    return Image.fromarray(arr.clip(0, 255).astype(np.uint8), "RGB")


def colorize(mask: Image.Image, stops: Stops, horizontal: bool = False) -> Image.Image:
    """Fill an L mask with a gradient → RGBA."""
    w, h = mask.size
    g = (hgrad if horizontal else vgrad)(w, h, stops).convert("RGBA")
    g.putalpha(mask)
    return g


def solid(mask: Image.Image, color: tuple[int, int, int], alpha: float = 1.0) -> Image.Image:
    layer = Image.new("RGBA", mask.size, color + (0,))
    layer.putalpha(mask if alpha >= 1 else mask.point(lambda v: int(v * alpha)))
    return layer


# ---------------------------------------------------------------- text layout
def text_width(text: str, font: ImageFont.FreeTypeFont, tracking: float = 0) -> float:
    if not text:
        return 0.0
    return font.getlength(text) + tracking * (len(text) - 1)


def line_height(font: ImageFont.FreeTypeFont, spacing: float = 1.0) -> int:
    asc, desc = font.getmetrics()
    return int((asc + desc) * spacing)


def wrap(text: str, font: ImageFont.FreeTypeFont, max_w: float, tracking: float = 0) -> list[str]:
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        cand = f"{cur} {w}".strip()
        if not cur or text_width(cand, font, tracking) <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


@dataclass
class Fit:
    font: ImageFont.FreeTypeFont
    lines: list[str]
    size: int
    tracking: float
    spacing: float
    width: int
    height: int
    truncated: bool = False


def _balanced(lines: list[str], font, max_w, tracking) -> list[str]:
    """Re-wrap so lines are roughly equal (nicer than one long + one short)."""
    if len(lines) < 2:
        return lines
    text = " ".join(lines)
    best = lines
    widest = max(text_width(l, font, tracking) for l in lines)
    lo = widest * 0.5
    for trial_w in np.linspace(lo, widest, 12):
        cand = wrap(text, font, trial_w, tracking)
        if len(cand) == len(lines) and max(text_width(l, font, tracking) for l in cand) <= max_w:
            return cand
    return best


def fit_text(
    text: str,
    role: str,
    box_w: int,
    box_h: int,
    max_size: int,
    min_size: int,
    max_lines: int = 3,
    weight: int | None = None,
    tracking_em: float = 0.0,
    spacing: float = 1.0,
    balance: bool = True,
) -> Fit:
    """Largest font size whose wrapped text fits box_w × box_h in ≤ max_lines.

    Never overflows: below min_size it keeps shrinking to a hard floor and, as a
    last resort, truncates with an ellipsis.
    """
    text = " ".join(text.split())
    role = fonts.pick_role(role, text)
    floor = max(10, min_size // 2)
    size = max_size
    while size >= floor:
        f = fonts.font(role, size, weight)
        tr = tracking_em * size
        lines = wrap(text, f, box_w, tr)
        lh = line_height(f, spacing)
        widest = max((text_width(l, f, tr) for l in lines), default=0)
        if len(lines) <= max_lines and widest <= box_w and lh * len(lines) <= box_h:
            if balance:
                lines = _balanced(lines, f, box_w, tr)
                widest = max((text_width(l, f, tr) for l in lines), default=0)
            return Fit(f, lines, size, tr, spacing, int(widest), lh * len(lines))
        size -= 2 if size > min_size else 1
    # truncate at the floor size
    f = fonts.font(role, floor, weight)
    tr = tracking_em * floor
    lh = line_height(f, spacing)
    keep = max(1, min(max_lines, box_h // max(lh, 1)))
    lines = wrap(text, f, box_w, tr)[:keep]
    last = lines[-1]
    while last and text_width(last + "…", f, tr) > box_w:
        last = last[:-1]
    lines[-1] = last.rstrip() + "…"
    widest = max(text_width(l, f, tr) for l in lines)
    return Fit(f, lines, floor, tr, spacing, int(widest), lh * len(lines), truncated=True)


def draw_line(draw: ImageDraw.ImageDraw, x: float, y: float, text: str, font, tracking: float = 0,
              fill=255, stroke_width: int = 0) -> None:
    """Draw one line at baseline-left (x, y) with letter spacing (kerning kept)."""
    if tracking == 0:
        draw.text((x, y), text, font=font, fill=fill, anchor="ls", stroke_width=stroke_width, stroke_fill=fill)
        return
    for i, ch in enumerate(text):
        cx = x + font.getlength(text[:i]) + tracking * i
        draw.text((cx, y), ch, font=font, fill=fill, anchor="ls", stroke_width=stroke_width, stroke_fill=fill)


def text_mask(fit: Fit, align: str = "center", pad: int = 0, stroke: int = 0) -> tuple[Image.Image, list[tuple[int, int]]]:
    """Render a Fit into an L mask. Returns mask and each line's (top, bottom) y in the mask."""
    f = fit.font
    asc, desc = f.getmetrics()
    lh = line_height(f, fit.spacing)
    w = fit.width + 2 * pad
    h = fit.height + 2 * pad + max(0, asc + desc - lh)
    m = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(m)
    bands = []
    for i, line in enumerate(fit.lines):
        lw = text_width(line, f, fit.tracking)
        if align == "center":
            x = pad + (fit.width - lw) / 2
        elif align == "right":
            x = pad + fit.width - lw
        else:
            x = pad
        top = pad + i * lh
        draw_line(d, x, top + asc, line, f, fit.tracking, 255, stroke)
        bands.append((top, top + asc + desc))
    return m, bands


# ---------------------------------------------------------------- effects
def _shift(a: np.ndarray, dx: int, dy: int) -> np.ndarray:
    out = np.zeros_like(a)
    h, w = a.shape
    ys, yd = (slice(0, h - dy), slice(dy, h)) if dy >= 0 else (slice(-dy, h), slice(0, h + dy))
    xs, xd = (slice(0, w - dx), slice(dx, w)) if dx >= 0 else (slice(-dx, w), slice(0, w + dx))
    out[yd, xd] = a[ys, xs]
    return out


def dilate(mask: Image.Image, r: int) -> Image.Image:
    if r <= 0:
        return mask
    out = mask
    while r > 0:  # MaxFilter sizes must be odd; chain small ones for speed
        k = min(r, 4)
        out = out.filter(ImageFilter.MaxFilter(2 * k + 1))
        r -= k
    return out


def fancy_text(
    mask: Image.Image,
    fill_stops: Stops,
    bands: list[tuple[int, int]] | None = None,
    edge: tuple[int, int, int] = (40, 16, 4),
    stroke: int = 3,
    bevel: float = 1.0,
    shadow: float = 0.8,
    shadow_offset: tuple[int, int] = (0, 8),
    shadow_blur: int = 10,
    glow: tuple[int, int, int] | None = None,
    glow_alpha: float = 0.5,
    glow_blur: int = 24,
    outer_line: Stops | None = None,
) -> Image.Image:
    """Gradient-filled text with bevel, outline, drop shadow and glow. Mask must be padded."""
    w, h = mask.size
    a = np.asarray(mask, dtype=np.float32) / 255.0

    # gradient fill, restarted per line so every line gets the full gold sweep
    fill = np.zeros((h, w, 3), np.float32)
    if bands:
        for i, (t, b) in enumerate(bands):
            y0 = t if i == 0 else (bands[i - 1][1] + t) // 2
            y1 = b if i == len(bands) - 1 else (b + bands[i + 1][0]) // 2
            y0, y1 = max(0, y0), min(h, max(y0 + 1, y1))
            seg = _ramp(b - t, fill_stops)
            idx = np.clip(np.arange(y0, y1) - t, 0, len(seg) - 1)
            fill[y0:y1] = seg[idx][:, None, :]
        fill[: max(0, bands[0][0])] = _ramp(2, fill_stops)[0]
        fill[min(h, bands[-1][1]):] = _ramp(2, fill_stops)[-1]
    else:
        fill[:] = _ramp(h, fill_stops)[:, None, :]

    if bevel:
        soft = np.asarray(mask.filter(ImageFilter.GaussianBlur(2.2)), dtype=np.float32) / 255.0
        light = np.clip(soft - _shift(soft, 2, 3), 0, 1)
        dark = np.clip(soft - _shift(soft, -2, -3), 0, 1)
        fill += (255 - fill) * (light[..., None] * 0.9 * bevel)
        fill *= 1 - dark[..., None] * 0.55 * bevel

    face = Image.fromarray(fill.clip(0, 255).astype(np.uint8), "RGB").convert("RGBA")
    face.putalpha(mask)

    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    outline = dilate(mask, stroke)
    if glow:
        g = outline.filter(ImageFilter.GaussianBlur(glow_blur))
        out = Image.alpha_composite(out, solid(g, glow, glow_alpha))
    if shadow:
        s = outline.filter(ImageFilter.GaussianBlur(shadow_blur))
        sl = Image.new("L", (w, h), 0)
        sl.paste(s, shadow_offset)
        out = Image.alpha_composite(out, solid(sl, (0, 0, 0), shadow))
    if outer_line:
        ring = dilate(mask, stroke + 2)
        out = Image.alpha_composite(out, colorize(ring, outer_line))
    if stroke:
        out = Image.alpha_composite(out, solid(outline, edge))
    out = Image.alpha_composite(out, face)
    return out


def shadow_text_layer(mask: Image.Image, color, shadow: float = 0.85, blur: int = 4,
                      offset=(0, 3)) -> Image.Image:
    """Flat-colour text with a soft drop shadow (for small text)."""
    w, h = mask.size
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    s = Image.new("L", (w, h), 0)
    s.paste(dilate(mask, 1).filter(ImageFilter.GaussianBlur(blur)), offset)
    out = Image.alpha_composite(out, solid(s, (0, 0, 0), shadow))
    return Image.alpha_composite(out, solid(mask, color))


def paste(canvas: Image.Image, layer: Image.Image, x: float, y: float) -> None:
    canvas.alpha_composite(layer, (int(round(x)), int(round(y))))


# ---------------------------------------------------------------- background grading
def cover(img: Image.Image, w: int, h: int) -> Image.Image:
    img = img.convert("RGB")
    s = max(w / img.width, h / img.height)
    img = img.resize((max(w, round(img.width * s)), max(h, round(img.height * s))), Image.LANCZOS)
    x = (img.width - w) // 2
    y = (img.height - h) // 2
    return img.crop((x, y, x + w, y + h))


def grade(img: Image.Image, tint: tuple[int, int, int], strength: float) -> Image.Image:
    """Cinematic grade: slight contrast, soft-light colour tint."""
    a = np.asarray(img.convert("RGB"), np.float32) / 255.0
    t = np.array(tint, np.float32) / 255.0
    soft = np.where(t < 0.5, 2 * a * t + a * a * (1 - 2 * t), 2 * a * (1 - t) + np.sqrt(a) * (2 * t - 1))
    a = a * (1 - strength) + soft * strength
    a = np.clip((a - 0.5) * 1.08 + 0.5, 0, 1)  # gentle contrast
    return Image.fromarray((a * 255).astype(np.uint8), "RGB")


def vignette(img: Image.Image, strength: float = 0.55, power: float = 2.2) -> Image.Image:
    w, h = img.size
    y, x = np.ogrid[:h, :w]
    d = np.sqrt(((x - w / 2) / (w / 2)) ** 2 + ((y - h / 2) / (h / 2)) ** 2) / np.sqrt(2)
    m = 1 - strength * np.clip(d, 0, 1) ** power
    a = np.asarray(img.convert("RGB"), np.float32) * m[..., None]
    return Image.fromarray(a.clip(0, 255).astype(np.uint8), "RGB")


def scrim(img: Image.Image, color, side: str, start: float, end: float, max_alpha: float) -> Image.Image:
    """Darken toward one side for text legibility. start/end are 0..1 along that axis."""
    w, h = img.size
    n = w if side in ("left", "right") else h
    t = np.linspace(0, 1, n)
    if side in ("left", "top"):
        t = 1 - t
    ramp = np.clip((t - start) / max(end - start, 1e-6), 0, 1) ** 1.4 * max_alpha
    alpha = np.tile(ramp, (h, 1)) if side in ("left", "right") else np.tile(ramp[:, None], (1, w))
    a = np.asarray(img.convert("RGB"), np.float32)
    c = np.array(color, np.float32)
    a = a * (1 - alpha[..., None]) + c * alpha[..., None]
    return Image.fromarray(a.clip(0, 255).astype(np.uint8), "RGB")


def blur_darken(img: Image.Image, radius: int = 22, dark: float = 0.5) -> Image.Image:
    b = img.filter(ImageFilter.GaussianBlur(radius))
    return ImageChops.multiply(b, Image.new("RGB", b.size, tuple(int(255 * (1 - dark)) for _ in range(3))))
