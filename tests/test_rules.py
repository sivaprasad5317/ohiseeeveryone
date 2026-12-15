"""Dedupe, rumour rules, sensitive topics, the person-name filter and the draft schema."""
from datetime import timedelta

import pytest
from pydantic import ValidationError

from app import ranker, safety
from app.config import now_ist
from app.models import Draft
from app.sheets import MemoryBackend, Store
from fakes import good_draft


def item(title, source="Hindustan Times", hours=1, kind="news", stype="rss"):
    return {"title": title, "url": "https://x/" + title[:5], "source": source, "source_type": stype,
            "published": now_ist() - timedelta(hours=hours), "summary": title, "kind": kind}


# ---------------------------------------------------------------- dedupe + ranking
def test_normalise_strips_outlet_and_noise():
    assert ranker.normalise_title("Nritya Box Office Day 1: Rs 5 crore! - Pinkvilla") == "nritya box office day 1 rs 5 crore"


def test_similar_titles_merge_and_count_sources():
    store = Store(MemoryBackend())
    ranker.merge_items(store, [
        item("Nritya box office day 1: Shraddha Kapoor film earns Rs 6 crore"),
        item("Nritya Box Office Day 1: Shraddha Kapoor's film earns Rs 6 crore", source="Times of India"),
        item("Raaka trailer releases this Friday", source="Variety"),
    ])
    rows = store.rows("Stories")
    assert len(rows) == 2
    nritya = next(r for r in rows if "Nritya" in r["title"])
    assert nritya["n_sources"] == 2 and "Times of India" in nritya["outlets"]


def test_old_items_ignored_and_freshness_ranking():
    store = Store(MemoryBackend())
    ranker.merge_items(store, [item("Old news about a film", hours=50)])
    assert store.rows("Stories") == []
    ranker.merge_items(store, [item("Fresh film story", hours=1), item("Older film gossip today", hours=20)])
    top = ranker.ranked(store)
    assert top[0]["title"] == "Fresh film story"


def test_my_links_rank_first():
    store = Store(MemoryBackend())
    ranker.merge_items(store, [item("Big outlet story", hours=0), item("My pet topic", source="", stype="me", kind="gossip")])
    assert ranker.ranked(store)[0]["title"] == "My pet topic"


def test_gemini_groups_merge():
    store = Store(MemoryBackend())
    ranker.merge_items(store, [item("Star couple announces wedding date"), item("Wedding bells: duo to marry in March", source="Variety")])
    ids = [s["id"] for s in store.rows("Stories")]
    assert ranker.apply_groups(store, [ids]) == 1
    assert store.rows("Stories")[0]["n_sources"] == 2


# ---------------------------------------------------------------- rumour + legal rules
def test_confirmed_needs_established_outlet():
    assert safety.story_status(["Hindustan Times"]) == "confirmed"
    assert safety.story_status(["https://www.variety.com/2026/film"]) == "confirmed"
    assert safety.story_status(["@somegossippage"]) == "rumour"
    assert safety.story_status([]) == "rumour"


def test_instagram_only_story_is_rumour():
    store = Store(MemoryBackend())
    ranker.merge_items(store, [item("Two stars spotted together", source="@gossipgirl", kind="gossip", stype="ig")])
    assert store.rows("Stories")[0]["status"] == "rumour"


@pytest.mark.parametrize("text", ["Actor hospitalised after accident", "Singer arrested in drugs case",
                                  "Actress is pregnant, say insiders", "Veteran star passes away at 80"])
def test_sensitive_topics_need_major_outlet(text):
    ok, why = safety.check_story(text, ["Pinkvilla"], "confirmed")
    assert not ok and "sensitive" in why
    ok, _ = safety.check_story(text, ["Reuters"], "confirmed")
    assert ok


def test_minors_never_in_gossip():
    ok, why = safety.check_story("Star's 12-year-old spotted at party", ["Pinkvilla"], "rumour")
    assert not ok and "minors" in why


def test_rumour_draft_must_hedge():
    bad = good_draft(status="rumour")  # captions state it as fact
    with pytest.raises(ValidationError):
        Draft.model_validate(bad)
    ok = good_draft(status="rumour", instagram_caption=good_draft()["instagram_caption"].replace("Day 1 looks", "Buzz is Day 1 looks"),
                    facebook_caption="Reportedly a strong start.\nSource: Pinkvilla #Bollywood")
    assert Draft.model_validate(ok).status == "rumour"


def test_draft_schema_limits():
    with pytest.raises(ValidationError):
        Draft.model_validate(good_draft(title="Way Too Long Title Here"))
    with pytest.raises(ValidationError):
        Draft.model_validate(good_draft(instagram_caption="No tags. Source: X"))
    with pytest.raises(ValidationError):
        Draft.model_validate(good_draft(slides=["only one"]))
    with pytest.raises(ValidationError):
        Draft.model_validate(good_draft(stat_value=None))  # boxoffice needs a number


def test_stat_must_come_from_source():
    assert safety.stat_supported("₹5.5–6.15 CR", "earns Rs 5.5-6.15 crore on day one")
    assert not safety.stat_supported("₹9 CR", "earns Rs 5.5 crore")
    assert safety.stat_supported("₹1,200 CR", "crosses Rs 1200 crore worldwide")


# ---------------------------------------------------------------- person-name filter
@pytest.mark.parametrize("prompt", [
    "shah rukh khan standing on a red carpet",
    "a portrait of deepika padukone in a saree",
    "a woman who looks like Taylor Swift on stage",
    "Priya Sharma dancing under lights",          # capitalised name pair
    "a lookalike of a famous actor",
])
def test_name_filter_rejects(prompt):
    assert safety.prompt_name_problems(prompt)


def test_name_filter_rejects_names_from_story():
    story = "Meera Nair Joshi's new film opens big"
    assert safety.prompt_name_problems("joshi dancing on a stage", story)


@pytest.mark.parametrize("prompt", [
    "a classical dancer on a grand stage with drapes, diyas and dhols, golden spotlight",
    "a red carpet with spotlights and a rose petal path, silhouettes in gowns",
    "neon city street in the rain with Mumbai skyline, bokeh",
])
def test_name_filter_allows_generic_scenes(prompt):
    assert safety.prompt_name_problems(prompt) == []


def test_day_numbers_keep_stories_apart():
    store = Store(MemoryBackend())
    ranker.merge_items(store, [item("Nritya box office day 1: film earns Rs 6 crore"),
                               item("Nritya box office day 2: film earns Rs 8 crore", source="Times of India")])
    assert len(store.rows("Stories")) == 2


def test_odd_categories_are_mapped_not_rejected():
    from app.models import normalise_category

    assert normalise_category("SPORTS") == "SPORTS"
    assert normalise_category("Cricket") == "SPORTS"
    assert normalise_category("television") == "TV"
    assert normalise_category("ENTERTAINMENT") == "BOLLYWOOD"
    assert normalise_category("Awards ceremony") == "EVENT"


def test_instagram_link_preview_is_cleaned():
    from app.commands import _instagram_meta

    title, desc, outlet = _instagram_meta(
        "https://www.instagram.com/p/ABC123/",
        'Instant Bollywood on Instagram: "The KSCA is considering a special farewell. More soon!"',
        '12K likes, 30 comments - instantbollywood on December 10, 2026: "The KSCA is considering a special '
        'farewell. More soon!"')
    assert title == "The KSCA is considering a special farewell."
    assert "Instagram" not in title and outlet == "Instagram @instantbollywood"


def test_instagram_hashtags_capped_at_five():
    from app.models import Draft, limit_hashtags
    from fakes import good_draft

    many = "Big news!\nSource: HT\n" + " ".join(f"#t{i}" for i in range(18))
    assert limit_hashtags(many).count("#") == 5
    d = Draft.model_validate(good_draft(instagram_caption=many))
    assert d.instagram_caption.count("#") == 5 and d.instagram_caption.endswith("#t4")


def test_old_drafts_are_trimmed_when_posting(pipeline, net):
    pipeline.s.dry_run = False
    pipeline.step_fetch()
    post = pipeline.step_draft()[0]
    post["ig_caption"] += " " + " ".join(f"#extra{i}" for i in range(15))
    pipeline.publish(post, force=True)
    sent = [kw["data"]["caption"] for m, u, kw in net.calls if u.endswith("/media") and "caption" in (kw.get("data") or {})]
    assert sent and all(c.count("#") <= 5 for c in sent)



def test_token_health():
    from app.meta import token_health

    now = 1_800_000_000
    assert token_health({"is_valid": True, "expires_at": 0}, now) == (True, "never expires")
    ok, txt = token_health({"is_valid": True, "expires_at": now + 3 * 86400}, now)
    assert not ok and "3 days" in txt
    ok, txt = token_health({"is_valid": False, "error": {"message": "Session has expired"}}, now)
    assert not ok and "Session has expired" in txt
