"""Text auto-fit and template rendering."""
import pytest

from app.composer import TEMPLATES, THEMES, CardSpec, render_carousel, render_cover
from app.composer import effects as fx
from app.composer.placeholder import stage


@pytest.mark.parametrize("text", ["Nritya", "Jawan Returns", "A Ridiculously Long Film Name That Goes On",
                                  "Supercalifragilisticexpialidocious", "₹5.5–6.15 CR"])
@pytest.mark.parametrize("box", [(520, 300), (300, 80), (900, 120)])
def test_fit_never_overflows(text, box):
    fit = fx.fit_text(text, "title", box[0], box[1], 200, 40, max_lines=2, weight=900)
    assert fit.width <= box[0]
    assert fit.height <= box[1]
    assert 1 <= len(fit.lines) <= 2
    mask, _ = fx.text_mask(fit)
    assert mask.width <= box[0] + 2


def test_fit_prefers_big_and_truncates_as_last_resort():
    short = fx.fit_text("Raaka", "title", 520, 300, 200, 60, max_lines=2)
    assert short.size >= 120 and not short.truncated
    huge = fx.fit_text("word " * 80, "serif", 300, 60, 60, 30, max_lines=1)
    assert huge.truncated and huge.lines[0].endswith("…")


def test_rupee_falls_back_to_a_font_that_has_it():
    fit = fx.fit_text("₹100 CR", "title", 500, 200, 120, 30, max_lines=1)
    assert "Playfair" in fit.font.path or "Oswald" in fit.font.path or "Montserrat" in fit.font.path


SPEC = dict(kicker="Shraddha Kapoor's new film", title="Nritya", stat_value="₹5.5–6.15 CR", stat_label="India Net",
            ribbon_text="Day 1 • Early trade estimates", headline="Two superstars spotted at the same studio",
            slides=["Slide one text.", "Slide two text here."])


@pytest.mark.parametrize("template", TEMPLATES)
@pytest.mark.parametrize("theme", THEMES)
def test_every_template_and_theme_renders(template, theme):
    img = render_cover(CardSpec(template=template, theme=theme, **SPEC), stage(theme, 540, 675))
    assert img.size == (1080, 1350) and img.mode == "RGB"


def test_rumour_seal_changes_the_card():
    bg = stage("maroon_gold", 540, 675)
    a = render_cover(CardSpec(template="headline", **SPEC), bg)
    b = render_cover(CardSpec(template="headline", status="rumour", **SPEC), bg)
    assert a.crop((0, 0, 300, 300)).tobytes() != b.crop((0, 0, 300, 300)).tobytes()
    assert a.crop((600, 1000, 1080, 1350)).tobytes() == b.crop((600, 1000, 1080, 1350)).tobytes()


def test_footer_is_identical_across_themes():
    crops = []
    for theme in THEMES:
        img = render_cover(CardSpec(template="headline", theme=theme, **SPEC), stage("maroon_gold", 540, 675))
        crops.append(img.crop((300, 1290, 780, 1316)).convert("L").point(lambda v: 255 if v > 150 else 0).tobytes())
    assert all(c == crops[0] for c in crops)


def test_carousel_has_cover_slides_and_follow():
    imgs = render_carousel(CardSpec(template="boxoffice", **SPEC), stage("maroon_gold", 540, 675))
    assert len(imgs) == 4  # cover + 2 slides + follow


def test_bad_template_rejected():
    with pytest.raises(ValueError):
        CardSpec(template="nope")
