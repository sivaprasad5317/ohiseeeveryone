"""Manual mode: one story per /run, /post posts on the spot, nothing found unless asked."""
from test_flow import owner_btn, owner_msg, tg_texts


def test_fetch_saves_only_the_best_story(pipeline, net):
    names = ["Raaka trailer out", "Jalwa sequel confirmed", "Sitara wedding photos"]
    net.rss_items = [(n, f"https://ht.example/{i}", "Hindustan Times") for i, n in enumerate(names)] + [
        ("Jalwa sequel confirmed by makers", "https://toi.example/9", "Times of India")]
    new = pipeline.step_fetch()
    assert len(new) == 1 and len(pipeline.store.rows("Stories")) == 1
    assert "Jalwa" in new[0]["title"] and int(new[0]["n_sources"]) == 2  # most-covered story wins


def test_messages_dont_trigger_news_in_manual_mode(pipeline, net):
    net.telegram_updates = [owner_msg("/status")]
    pipeline.run()
    assert pipeline.store.rows("Stories") == [] and pipeline.store.rows("Posts") == []


def test_run_makes_exactly_one_draft(pipeline, net):
    for _ in range(2):
        net.telegram_updates = [owner_msg("/run")]
        pipeline.force_fetch = False
        pipeline.run()
    assert len(pipeline.store.rows("Posts")) == 2  # one per /run, even with drafts waiting
    assert len(pipeline.store.rows("Stories")) <= 2


def _at(pipeline, hh, mm):
    pipeline.now = pipeline.now.replace(hour=hh, minute=mm, second=0, microsecond=0)


def test_auto_mode_drafts_one_post_before_a_slot(pipeline, net):
    pipeline.store.set_cfg("post_slots", "09:00,19:30")
    _at(pipeline, 8, 0)  # an hour before the 09:00 slot
    net.telegram_updates = [owner_msg("/auto on")]
    pipeline.run()
    assert pipeline.store.cfg("auto") == "yes" and len(pipeline.store.rows("Posts")) == 1
    pipeline.run()  # one is already waiting: no more AI spent
    assert len(pipeline.store.rows("Posts")) == 1


def test_auto_mode_stays_quiet_far_from_slots(pipeline, net):
    pipeline.store.set_cfg("post_slots", "09:00,19:30")
    pipeline.store.set_cfg("auto", "yes")
    _at(pipeline, 13, 0)
    pipeline.run()
    assert pipeline.store.rows("Posts") == [] and net.count("generativelanguage") == 0


def test_quiet_run_costs_nothing(pipeline, net):
    """A scheduled run with nothing to do: no AI, no Meta, no image download."""
    from app.storage import Media

    pipeline.media = Media(pipeline.s, root=pipeline.media.root)
    pipeline.run()
    assert net.count("generativelanguage|cloudflare|graph.facebook.com") == 0
    assert not pipeline.media.opened


def test_post_publishes_on_the_spot(pipeline, net):
    pipeline.s.dry_run = False
    pipeline.step_fetch()
    post = pipeline.step_draft()[0]
    net.telegram_updates = [owner_msg(f"/post #{post['id']}")]
    pipeline.step_updates()
    assert post["state"] == "posted" and net.count(r"/media_publish$") == 1


def test_post_later_waits_for_slot(pipeline, net):
    pipeline.s.dry_run = False
    pipeline.step_fetch()
    post = pipeline.step_draft()[0]
    net.telegram_updates = [owner_msg(f"/post {post['id']} later")]
    pipeline.step_updates()
    assert post["state"] == "approved" and net.count("graph.facebook.com") == 0


def test_post_now_button(pipeline, net):
    pipeline.s.dry_run = False
    pipeline.step_fetch()
    post = pipeline.step_draft()[0]
    net.telegram_updates = [owner_btn(f"pn:{post['id']}")]
    pipeline.step_updates()
    assert post["state"] == "posted"


def test_post_now_in_dry_run_says_so(pipeline, net):
    pipeline.s.dry_run = True
    pipeline.step_fetch()
    post = pipeline.step_draft()[0]
    net.telegram_updates = [owner_msg(f"/post {post['id']}")]
    pipeline.step_updates()
    assert net.count("graph.facebook.com") == 0
    assert any("dry run" in t for t in tg_texts(net))


def test_cleanup(pipeline, net):
    pipeline.store.rows("Stories").extend([{"id": "a", "title": "x", "used": ""}, {"id": "b", "title": "y", "used": "3"}])
    pipeline.store.rows("Posts").extend([{"id": 3, "state": "posted"}, {"id": 4, "state": "expired"}])
    net.telegram_updates = [owner_msg("/cleanup")]
    pipeline.step_updates()
    assert [s["id"] for s in pipeline.store.rows("Stories")] == ["b"]
    assert [x["id"] for x in pipeline.store.rows("Posts")] == [3]


def test_busy_gemini_switches_model(pipeline, net):
    net.gemini_busy = {"gemini-flash-latest"}
    pipeline.step_fetch()
    assert pipeline.step_draft()  # drafted with the backup model
    assert net.count(r"gemini-3\.5-flash:generateContent") >= 1


def test_run_reports_errors_every_time(pipeline, net):
    net.gemini_busy = {"gemini-flash-latest", "gemini-3.5-flash"}
    for _ in range(2):
        net.telegram_updates = [owner_msg("/run")]
        pipeline.force_fetch = pipeline.report_run = False
        pipeline.stats = {}
        pipeline.run()
    msgs = [t for t in tg_texts(net) if "Run finished with problems" in t]
    assert len(msgs) == 2 and "overloaded" in msgs[-1]


def test_facebook_uses_the_page_token(pipeline, net):
    pipeline.s.dry_run = False
    pipeline.step_fetch()
    post = pipeline.step_draft()[0]
    net.telegram_updates = [owner_msg(f"/post {post['id']}")]
    pipeline.step_updates()
    assert post["fb_url"] and post["ig_url"] and not post["error"]
    fb = [kw for m, u, kw in net.calls if u.endswith(("/photos", "/feed"))]
    assert fb and all(kw["data"]["access_token"] == "PAGE-TOKEN" for kw in fb)
    ig = [kw for m, u, kw in net.calls if u.endswith("/media_publish")]
    assert ig[0]["data"]["access_token"] != "PAGE-TOKEN"  # Instagram keeps the token that already works


def test_retry_posts_only_facebook(pipeline, net):
    pipeline.s.dry_run = False
    pipeline.step_fetch()
    post = pipeline.step_draft()[0]
    net.meta_fail = {"fb"}
    net.telegram_updates = [owner_msg(f"/post {post['id']}")]
    pipeline.step_updates()
    assert post["ig_url"] and not post["fb_url"]
    net.meta_fail = set()
    net.telegram_updates = [owner_msg(f"/post {post['id']}")]
    pipeline.step_updates()
    assert post["fb_url"] and net.count(r"/media_publish$") == 1
