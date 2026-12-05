"""Render design-review samples: every template × theme, rumour, carousel.

    python tools/render_samples.py [--bg path/to/background.jpg]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.composer import THEMES, CardSpec, render_carousel, render_cover, save_jpeg  # noqa: E402
from app.composer.fonts import font  # noqa: E402
from app.composer.placeholder import stage  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "samples"

SPECS = {
    "boxoffice": dict(kicker="Shraddha Kapoor's new film", title="Nritya", stat_value="₹5.5–6.15 CR",
                      stat_label="India Net", ribbon_text="Day 1 • Early trade estimates"),
    "announcement": dict(kicker="Allu Arjun's next big one", title="Raaka", ribbon_text="Trailer out this Friday"),
    "headline": dict(kicker="Bollywood buzz", headline="Two superstars spotted at the same Mumbai studio, sparking collab buzz",
                     ribbon_text="Spotted • Mumbai"),
    "event": dict(kicker="The biggest night in cinema", title="Awards Night 2026", ribbon_text="Red carpet • Live updates"),
}
SLIDES = ["The period drama opened to packed evening shows across Maharashtra and Gujarat.",
          "Trade trackers say word of mouth could push Day 2 past ₹8 crore.",
          "What did you think of the trailer? Tell us in the comments!"]


def contact_sheet(paths: list[Path], cols: int, out: Path, labels: list[str]) -> None:
    tw, th = 360, 450
    rows = (len(paths) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * tw, rows * (th + 30)), (18, 18, 18))
    d = ImageDraw.Draw(sheet)
    f = font("sans", 18, 600)
    for i, (p, lab) in enumerate(zip(paths, labels)):
        im = Image.open(p).resize((tw, th), Image.LANCZOS)
        x, y = (i % cols) * tw, (i // cols) * (th + 30)
        sheet.paste(im, (x, y + 30))
        d.text((x + 8, y + 6), lab, font=f, fill=(230, 230, 230))
    sheet.save(out, quality=88)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bg", help="real background image to use instead of the placeholder")
    ap.add_argument("--tag", default="placeholder")
    a = ap.parse_args()
    out = OUT / a.tag
    paths, labels = [], []
    for theme in THEMES:
        bg = Image.open(a.bg) if a.bg else stage(theme)
        for tpl, fields in SPECS.items():
            spec = CardSpec(template=tpl, theme=theme, **fields)
            p = save_jpeg(render_cover(spec, bg), out / f"{tpl}_{theme}.jpg")
            paths.append(p)
            labels.append(f"{tpl} / {theme}")
    contact_sheet(paths, 4, out / "_sheet_all.jpg", labels)
    # rumour variants + carousel on the default theme
    bg = Image.open(a.bg) if a.bg else stage("maroon_gold")
    extra = []
    for tpl in ("headline", "boxoffice"):
        spec = CardSpec(template=tpl, theme="maroon_gold", status="rumour",
                        rumour_word="REPORTEDLY" if tpl == "headline" else "RUMOUR", **SPECS[tpl])
        extra.append(save_jpeg(render_cover(spec, bg), out / f"rumour_{tpl}.jpg"))
    spec = CardSpec(template="boxoffice", theme="maroon_gold", slides=SLIDES, **SPECS["boxoffice"])
    for i, im in enumerate(render_carousel(spec, bg), 1):
        extra.append(save_jpeg(im, out / f"carousel_{i}.jpg"))
    contact_sheet(extra, 4, out / "_sheet_rumour_carousel.jpg",
                  ["rumour / headline", "rumour / boxoffice"] + [f"carousel {i}" for i in range(1, 6)])
    print("wrote", out)


if __name__ == "__main__":
    main()
