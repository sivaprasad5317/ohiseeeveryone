"""Bundled OFL fonts with weight selection and a glyph fallback."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PIL import ImageFont
from fontTools.ttLib import TTFont

FONT_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts"

FILES = {
    "title": "Cinzel-VF.ttf",          # film / event names
    "deco": "CinzelDecorative-Black.ttf",
    "serif": "PlayfairDisplay-VF.ttf",  # headlines, slides
    "serif_italic": "PlayfairDisplay-Italic-VF.ttf",
    "number": "Oswald-VF.ttf",          # stat numbers
    "sans": "Montserrat-VF.ttf",        # labels, ribbon
}


@lru_cache(maxsize=None)
def _cmap(role: str) -> frozenset[int]:
    return frozenset(TTFont(FONT_DIR / FILES[role]).getBestCmap())


def supports(role: str, text: str) -> bool:
    cmap = _cmap(role)
    return all(ord(c) in cmap or c.isspace() for c in text)


@lru_cache(maxsize=512)
def font(role: str, size: int, weight: int | None = None) -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(FONT_DIR / FILES[role]), max(6, int(size)))
    if weight is not None:
        try:
            axes = f.get_variation_axes()
            lo, hi = axes[0]["minimum"], axes[0]["maximum"]
            f.set_variation_by_axes([max(lo, min(hi, weight))])
        except OSError:  # static font
            pass
    return f


def pick_role(role: str, text: str, fallback: str = "serif") -> str:
    """Use the fallback font when the preferred one lacks a glyph (e.g. Cinzel has no ₹)."""
    return role if supports(role, text) else fallback
