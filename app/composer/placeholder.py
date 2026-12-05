"""Offline stand-in for the AI background (tests, samples, and if Cloudflare is down).

Mimics the composition we ask the AI for: lit subject area on the left/top,
calmer darker space on the right and bottom.
"""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .themes import get

PALETTES = {
    "maroon_gold": ((40, 4, 8), (150, 30, 30), (255, 170, 80)),
    "teal_navy": ((2, 14, 28), (14, 70, 96), (120, 220, 230)),
    "neon": ((12, 2, 26), (110, 20, 140), (255, 70, 190)),
    "festive": ((40, 10, 0), (180, 70, 10), (255, 190, 70)),
}


def stage(theme: str = "maroon_gold", w: int = 1080, h: int = 1350, seed: int = 3) -> Image.Image:
    rng = np.random.default_rng(seed)
    dark, mid, light = PALETTES[theme]
    y = np.linspace(0, 1, h)[:, None]
    x = np.linspace(0, 1, w)[None, :]
    base = np.zeros((h, w, 3), np.float32)
    for c in range(3):
        base[..., c] = dark[c] + (mid[c] - dark[c]) * np.clip(1.1 - y * 0.9, 0, 1) * 0.55
    # drapes: vertical folds on both sides
    folds = 0.5 + 0.5 * np.sin(x * 70 + np.sin(y * 3) * 0.6)
    drape = np.clip(1 - np.abs(x - 0.5) * 2.0 - 0.55, -1, 0) * -2.2  # 0 in middle, up to 1 at edges
    drape = np.clip(drape, 0, 1) * (1 - y * 0.25)
    for c in range(3):
        base[..., c] = base[..., c] * (1 - drape * 0.6) + mid[c] * drape * (0.45 + 0.55 * folds) * 0.9
    # spotlight pool on the left third
    d = np.sqrt(((x - 0.33) / 0.30) ** 2 + ((y - 0.48) / 0.42) ** 2)
    spot = np.clip(1 - d, 0, 1) ** 1.6
    for c in range(3):
        base[..., c] += light[c] * spot * 0.55
    # beam from the top
    beam = np.clip(1 - np.abs(x - (0.33 + (0.12 - y * 0.12))) / (0.05 + y * 0.18), 0, 1) * (1 - y) * 0.35
    for c in range(3):
        base[..., c] += light[c] * beam
    img = Image.fromarray(base.clip(0, 255).astype(np.uint8), "RGB")

    # a stylised figure silhouette (generic, not anyone in particular)
    fig = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(fig)
    cx, top = int(w * 0.33), int(h * 0.30)
    d.ellipse([cx - 34, top, cx + 34, top + 78], fill=255)
    d.polygon([(cx - 60, top + 95), (cx + 60, top + 95), (cx + 40, top + 330), (cx - 40, top + 330)], fill=255)
    d.polygon([(cx - 40, top + 300), (cx + 40, top + 300), (cx + 190, top + 690), (cx - 190, top + 690)], fill=255)
    d.line([(cx - 55, top + 110), (cx - 190, top + 10), (cx - 230, top - 40)], fill=255, width=30)
    d.line([(cx + 55, top + 110), (cx + 170, top + 230), (cx + 230, top + 200)], fill=255, width=28)
    fig = fig.filter(ImageFilter.GaussianBlur(3))
    rim = fig.filter(ImageFilter.GaussianBlur(14))
    img = Image.composite(Image.new("RGB", (w, h), tuple(int(v * 0.8) for v in light)), img,
                          rim.point(lambda v: int(v * 0.5)))
    img = Image.composite(Image.new("RGB", (w, h), tuple(int(v * 0.35) for v in dark)), img, fig)

    # bokeh
    bok = Image.new("RGB", (w, h), (0, 0, 0))
    bd = ImageDraw.Draw(bok)
    for _ in range(70):
        bx, by = rng.uniform(0, w), rng.uniform(0, h * 0.75)
        r = rng.uniform(6, 34)
        k = rng.uniform(0.25, 0.8)
        bd.ellipse([bx - r, by - r, bx + r, by + r], fill=tuple(int(v * k) for v in light))
    bok = bok.filter(ImageFilter.GaussianBlur(5))
    a = np.asarray(img, np.float32) + np.asarray(bok, np.float32) * 0.6
    # floor glow
    fl = np.clip(1 - np.abs(y - 0.86) / 0.1, 0, 1) * np.clip(1 - np.abs(x - 0.35) / 0.5, 0, 1)
    a += np.array(light, np.float32)[None, None, :] * fl[..., None] * 0.25
    _ = get(theme)
    return Image.fromarray(a.clip(0, 255).astype(np.uint8), "RGB")
