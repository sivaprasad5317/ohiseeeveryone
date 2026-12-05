"""Card composer: AI background in, finished 1080×1350 JPEGs out."""
from __future__ import annotations

from pathlib import Path

from PIL import Image

from .spec import H, TEMPLATES, THEMES, W, CardSpec
from .templates import RENDERERS, follow_slide, slide

__all__ = ["CardSpec", "TEMPLATES", "THEMES", "render_cover", "render_carousel", "save_jpeg", "W", "H"]


def render_cover(spec: CardSpec, bg: Image.Image) -> Image.Image:
    return RENDERERS[spec.template](spec, bg)


def render_carousel(spec: CardSpec, bg: Image.Image) -> list[Image.Image]:
    """Cover + 2–3 text slides + follow slide."""
    texts = [t for t in spec.slides if t.strip()][:3]
    total = 1 + len(texts) + 1
    out = [render_cover(spec, bg)]
    for i, t in enumerate(texts, start=2):
        out.append(slide(spec, bg, t, i, total))
    out.append(follow_slide(spec, bg, total, total))
    return out


def save_jpeg(img: Image.Image, path: str | Path, quality: int = 92) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(path, "JPEG", quality=quality, optimize=True, progressive=True, subsampling=0)
    return path
