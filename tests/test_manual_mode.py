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


def _auto(pipeline, net, hh, mm, msgs=()):
    _at(pipeline, hh, mm)
    net.telegram_updates = [owner_msg(m) for m in msgs]
    pipeline.force_fetch = pipeline.report_run = False
    pipeline.run()


def _new_story(net, title):
    net.rss_items = [(title, "https://ht.example/" + title.replace(" ", "-"), "Hindustan Times")]


def test_auto_check_at_set_times_then_approve_posts_right_away(pipeline, net):
    pipeline.s.dry_run = False
    pipeline.store.set_cfg("auto", "yes")
    _auto(pipeline, net, 8, 50)                       # before 09:00: nothing
    assert pipeline.store.rows("Posts") == []
    _auto(pipeline, net, 9, 5)                        # 09:00 check: one draft, asks for approval
    posts = pipeline.store.rows("Posts")
    assert len(posts) == 1 and posts[0]["state"] == "drafted"
    preview = [t for t in tg_texts(net) if "Draft #" in t][-1]
    assert "NEWS CHECK" in preview and "✅ Approve" in preview  # the ask is ON the draft, with its buttons
    _auto(pipeline, net, 9, 20)                       # same check again: no second draft
    assert len(pipeline.store.rows("Posts")) == 1
    pid = posts[0]["id"]
    net.telegram_updates = [owner_btn(f"ap:{pid}")]
    _at(pipeline, 9, 40)
    pipeline.run()                                    # approve -> posted in the same run
    assert posts[0]["state"] == "posted" and posts[0]["ig_url"] and posts[0]["fb_url"]


def test_unapproved_auto_draft_is_skipped_at_next_check(pipeline, net):
    pipeline.s.dry_run = False
    pipeline.store.set_cfg("auto", "yes")
    _new_story(net, "Raaka trailer out")
    _auto(pipeline, net, 9, 5)
    first = pipeline.store.rows("Posts")[0]
    _new_story(net, "Jalwa sequel confirmed")
    _auto(pipeline, net, 13, 5)
    assert first["state"] == "skipped"
    second = pipeline.store.rows("Posts")[1]
    assert second["state"] == "drafted" and "Jalwa" in second["title"] + str(pipeline.store.story(second["story_id"]))
    assert net.count(r"graph\.facebook\.com/v[\d.]+/(?!debug_token)") == 0  # nothing posted without approval
    assert any("wasn't approved" in t for t in tg_texts(net))


def test_approved_auto_post_is_not_skipped(pipeline, net):
    pipeline.store.set_cfg("auto", "yes")
    pipeline.s.dry_run = True
    _auto(pipeline, net, 9, 5)
    post = pipeline.store.rows("Posts")[0]
    net.telegram_updates = [owner_msg(f"/post {post['id']} later")]
    pipeline.step_updates()
    _auto(pipeline, net, 13, 5)
    assert post["state"] == "approved"


def test_auto_off_and_paused_do_nothing(pipeline, net):
    _auto(pipeline, net, 9, 5)
    assert pipeline.store.rows("Posts") == []
    pipeline.store.set_cfg("auto", "yes")
    _auto(pipeline, net, 13, 5, ["/pause"])
    assert pipeline.store.rows("Posts") == []
    _auto(pipeline, net, 16, 30)          # still paused
    assert pipeline.store.rows("Posts") == []


def test_missed_check_is_not_done_late(pipeline, net):
    pipeline.store.set_cfg("auto", "yes")
    _auto(pipeline, net, 11, 30)           # 09:00 check was 2.5h ago
    assert pipeline.store.rows("Posts") == []


def test_autotimes_command(pipeline, net):
    net.telegram_updates = [owner_msg("/autotimes 10:00, 18:30"), owner_msg("/auto on")]
    pipeline.step_updates()
    assert pipeline.store.cfg("auto_times") == "10:00,18:30" and pipeline.store.cfg("auto") == "yes"
    _auto(pipeline, net, 18, 40)
    assert len(pipeline.store.rows("Posts")) == 1


def test_auto_check_off_hours_costs_nothing(pipeline, net):
    pipeline.store.set_cfg("auto", "yes")
    _auto(pipeline, net, 15, 30)  # 13:00 check window has closed, 16:00 not yet
    assert pipeline.store.rows("Posts") == [] and net.count("generativelanguage") == 0


def test_quiet_run_costs_nothing(pipeline, net):
    """A scheduled run with nothing to do: no AI, no Meta, no image download."""
    from app.storage import Media

    pipeline.media = Media(pipeline.s, root=pipeline.media.root)
    pipeline.store.set_cfg("last_token_check", f"{pipeline.now:%Y-%m-%d}")  # the once-a-day token check is done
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


def test_run_during_a_check_makes_one_draft(pipeline, net):
    pipeline.store.set_cfg("auto", "yes")
    _auto(pipeline, net, 13, 10, ["/run"])
    assert len(pipeline.store.rows("Posts")) == 1
    assert str(pipeline.store.cfg("auto_pending")) == str(pipeline.store.rows("Posts")[0]["id"])
    _auto(pipeline, net, 13, 25)
    assert len(pipeline.store.rows("Posts")) == 1


def test_slow_gemini_switches_model(pipeline, net):
    import requests

    real = net.__call__

    def route(method, url, **kw):
        if "gemini-flash-latest:generateContent" in url:
            net.calls.append((method, url, kw))
            raise requests.ReadTimeout("read timed out")
        return real(method, url, **kw)

    from app import http
    http.TRANSPORT = route
    pipeline.step_fetch()
    assert pipeline.step_draft()
    assert net.count(r"gemini-3\.5-flash:generateContent") >= 1
    assert pipeline.store.cfg("gemini_good_model").startswith("gemini-3.5-flash@")


def test_failed_check_retries_next_run(pipeline, net):
    pipeline.store.set_cfg("auto", "yes")
    net.gemini_busy = {"gemini-flash-latest", "gemini-3.5-flash"}
    _auto(pipeline, net, 16, 5)
    assert pipeline.store.rows("Posts") == [] and pipeline.store.cfg("auto_done") == ""
    assert any("try again in 15 minutes" in t for t in tg_texts(net))
    net.gemini_busy = set()
    _auto(pipeline, net, 16, 20)
    assert len(pipeline.store.rows("Posts")) == 1 and pipeline.store.cfg("auto_done").endswith("16:00")


def test_default_format_single(pipeline, net):
    net.telegram_updates = [owner_msg("/format default single")]
    pipeline.step_updates()
    pipeline.step_fetch()
    assert pipeline.step_draft()[0]["format"] == "single"
