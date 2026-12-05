"""Generate bundled ornament PNGs (run once; output is committed).

    python tools/make_assets.py
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).resolve().parents[1] / "assets" / "ornaments"


def brush_stroke(w: int = 1600, h: int = 240, seed: int = 11) -> Image.Image:
    """A dry-brush paint stroke: white RGB, shape in alpha. Tinted per theme at render time."""
    rng = np.random.default_rng(seed)
    ss = 2
    W, H = w * ss, h * ss
    m = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(m)
    xs = np.linspace(0.03 * W, 0.97 * W, 700)
    t = (xs - xs[0]) / (xs[-1] - xs[0])
    centre = H * 0.52 + np.sin(t * np.pi * 1.1 + 0.3) * H * 0.07 - t * H * 0.05
    # pressure: quick attack, full body, long dry tail
    press = np.clip(t / 0.06, 0, 1) ** 0.6 * np.clip((1 - t) / 0.35, 0, 1) ** 0.5
    half = H * 0.30 * (0.35 + 0.65 * press)
    # solid core
    top = [(x, c - hh * 0.75) for x, c, hh in zip(xs, centre, half)]
    bot = [(x, c + hh * 0.70) for x, c, hh in zip(xs[::-1], centre[::-1], half[::-1])]
    d.polygon(top + bot, fill=235)
    # bristles that run dry at random points
    for _ in range(140):
        off = rng.uniform(-1.05, 1.05)
        end = rng.uniform(0.55, 1.0) if abs(off) < 0.8 else rng.uniform(0.3, 0.95)
        start = rng.uniform(0.0, 0.08)
        wdt = rng.uniform(1.5, 5.0) * ss
        val = int(rng.uniform(150, 255))
        sel = (t >= start) & (t <= end)
        pts = [(x, c + off * hh) for x, c, hh in zip(xs[sel], centre[sel], half[sel])]
        if len(pts) > 2:
            d.line(pts, fill=val, width=int(wdt))
    m = m.filter(ImageFilter.GaussianBlur(1.0 * ss))
    a = np.asarray(m, np.float32)
    # paper/bristle texture: streaky noise stretched horizontally
    noise = rng.random((H // 8, W // 64)).astype(np.float32)
    noise = np.asarray(Image.fromarray((noise * 255).astype(np.uint8)).resize((W, H), Image.BICUBIC), np.float32) / 255
    a = a * (0.72 + 0.28 * noise)
    # ragged dry tail: knock out more toward the end
    tail = np.clip((np.linspace(0, 1, W) - 0.7) / 0.3, 0, 1)[None, :]
    speck = rng.random((H, W)).astype(np.float32)
    a = np.where(speck < tail * 0.55, a * 0.15, a)
    m = Image.fromarray(a.clip(0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.6))
    m = m.resize((w, h), Image.LANCZOS)
    img = Image.new("RGBA", (w, h), (255, 255, 255, 0))
    img.putalpha(m)
    return img


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    brush_stroke().save(OUT / "brush_stroke.png", optimize=True)
    print("wrote", OUT / "brush_stroke.png")
