"""Colour themes. The footer always uses BRAND_GOLD regardless of theme."""
from __future__ import annotations

from dataclasses import dataclass

RGB = tuple[int, int, int]

BRAND_GOLD: list[tuple[float, RGB]] = [
    (0.0, (255, 236, 170)), (0.45, (231, 186, 92)), (0.55, (196, 140, 48)), (1.0, (245, 210, 120)),
]


@dataclass(frozen=True)
class Theme:
    name: str
    title_grad: list[tuple[float, RGB]]   # big title fill (top → bottom)
    title_edge: RGB                       # outline under the gradient
    title_glow: RGB
    accent: RGB                           # brush underline, seal
    panel: RGB                            # stat box fill
    panel_alpha: int
    line: list[tuple[float, RGB]]         # ornaments, frames
    kicker: RGB
    label: RGB
    ribbon_grad: list[tuple[float, RGB]]
    ribbon_text: RGB
    ribbon_fold: RGB
    tint: RGB                             # colour grade pushed into the background
    tint_strength: float
    scrim: RGB                            # darkening behind text areas


GOLD = [
    (0.0, (255, 246, 205)), (0.22, (247, 214, 128)), (0.48, (214, 158, 58)),
    (0.52, (176, 116, 30)), (0.78, (236, 190, 96)), (1.0, (255, 232, 160)),
]
GOLD_RIBBON = [(0.0, (250, 222, 140)), (0.5, (214, 162, 66)), (1.0, (160, 108, 34))]

THEMES: dict[str, Theme] = {
    "maroon_gold": Theme(
        name="maroon_gold", title_grad=GOLD, title_edge=(70, 24, 8), title_glow=(255, 170, 60),
        accent=(214, 24, 32), panel=(46, 6, 10), panel_alpha=200, line=BRAND_GOLD,
        kicker=(255, 238, 200), label=(255, 230, 190), ribbon_grad=GOLD_RIBBON,
        ribbon_text=(80, 10, 12), ribbon_fold=(120, 70, 20), tint=(90, 12, 20), tint_strength=0.22,
        scrim=(22, 2, 4),
    ),
    "teal_navy": Theme(
        name="teal_navy",
        title_grad=[(0.0, (255, 250, 225)), (0.3, (240, 212, 150)), (0.5, (196, 150, 80)),
                    (0.55, (160, 116, 52)), (0.8, (232, 200, 140)), (1.0, (255, 240, 200))],
        title_edge=(6, 24, 38), title_glow=(90, 210, 220), accent=(18, 160, 168),
        panel=(4, 26, 40), panel_alpha=205, line=BRAND_GOLD, kicker=(214, 244, 246),
        label=(200, 236, 240), ribbon_grad=GOLD_RIBBON, ribbon_text=(6, 32, 48),
        ribbon_fold=(90, 70, 30), tint=(6, 40, 60), tint_strength=0.28, scrim=(2, 12, 22),
    ),
    "neon": Theme(
        name="neon",
        title_grad=[(0.0, (255, 245, 255)), (0.3, (255, 150, 220)), (0.5, (236, 60, 170)),
                    (0.55, (160, 40, 200)), (0.8, (230, 130, 255)), (1.0, (255, 220, 255))],
        title_edge=(40, 0, 50), title_glow=(255, 40, 180), accent=(255, 40, 150),
        panel=(26, 4, 44), panel_alpha=205,
        line=[(0.0, (255, 170, 240)), (0.5, (200, 90, 255)), (1.0, (255, 120, 200))],
        kicker=(255, 225, 250), label=(250, 220, 255),
        ribbon_grad=[(0.0, (255, 90, 190)), (0.5, (190, 40, 200)), (1.0, (110, 30, 180))],
        ribbon_text=(255, 255, 255), ribbon_fold=(70, 10, 100), tint=(60, 10, 90),
        tint_strength=0.26, scrim=(14, 2, 26),
    ),
    "festive": Theme(
        name="festive",
        title_grad=[(0.0, (255, 248, 200)), (0.25, (255, 210, 100)), (0.48, (240, 150, 30)),
                    (0.53, (196, 96, 10)), (0.8, (255, 190, 70)), (1.0, (255, 230, 150))],
        title_edge=(80, 20, 0), title_glow=(255, 140, 20), accent=(214, 40, 20),
        panel=(60, 18, 2), panel_alpha=200, line=BRAND_GOLD, kicker=(255, 240, 210),
        label=(255, 232, 196), ribbon_grad=[(0.0, (255, 214, 110)), (0.5, (236, 150, 40)), (1.0, (180, 90, 14))],
        ribbon_text=(90, 14, 0), ribbon_fold=(130, 60, 10), tint=(120, 40, 0), tint_strength=0.22,
        scrim=(30, 8, 0),
    ),
}


def get(name: str) -> Theme:
    return THEMES[name]
