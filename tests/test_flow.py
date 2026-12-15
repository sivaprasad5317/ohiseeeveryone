"""End-to-end with mocked HTTP: fetch → draft → approve → post, plus commands and failures."""
import json

from app import http, imagegen
from app.gemini import Gemini, pick_model
from app.usage import Usage
from fakes import FakeResponse, good_draft


_UPD = iter(range(100, 10_000))


def owner_msg(text, uid=42):
    return {"update_id": next(_UPD), "message": {"chat": {"id": uid}, "from": {"id": uid}, "text": text}}


def owner_btn(data, uid=42, upd=None):
    return {"update_id": upd or next(_UPD), "callback_query": {"id": "cb", "data": data, "from": {"id": uid},
                                                 "message": {"message_id": 5, "chat": {"id": uid}}}}


def tg_texts(net):
    return [kw.get("data", {}).get("text", "") for m, u, kw in net.calls if u.endswith("/sendMessage")]


def test_fetch_and_draft_sends_preview(pipeline, net):
    pipeline.step_fetch()
    stories = pipeline.store.rows("Stories")
    nritya = [s for s in stories if "Nritya" in s["title"]]
    assert len(nritya) == 1 and nritya[0]["status"] == "confirmed" and int(nritya[0]["n_sources"]) == 2
    made = pipeline.step_draft()
    assert len(made) == 1
    post = made[0]
    assert post["state"] == "drafted" and len(json.loads(post["image_urls"])) == 4
    assert net.count("sendMediaGroup") == 1
    assert any("Draft #1" in t for t in tg_texts(net))
    # Cloudflare got a multipart request with the right size and no real names
    cf = [kw for m, u, kw in net.calls if "api.cloudflare.com" in u][0]
    assert cf["files"]["width"][1] == "1024" and cf["files"]["height"][1] == "1280"
    assert "no text" in cf["files"]["prompt"][1]


def test_max_three_waiting_drafts(pipeline, net):
    names = ["Raaka trailer out", "Jalwa sequel confirmed", "Sitara wedding photos", "Ghoomar song hits 10M",
             "Prem Leela release date", "Neon Nights casting news"]
    net.rss_items = [(n, f"https://ht.example/{i}", "Hindustan Times") for i, n in enumerate(names)]
    pipeline.store.set_cfg("stories_per_fetch", 10)
    pipeline.step_fetch()
    for _ in range(5):
        pipeline.step_draft()
    assert sum(1 for p in pipeline.store.rows("Posts") if p["state"] == "drafted") == 3


def test_gemini_retries_invalid_json_then_succeeds(pipeline, net):
    net.gemini_queue = ["not json at all", good_draft(title="Too Many Words Here"), good_draft()]
    pipeline.step_fetch()
    post = pipeline.step_draft()[0]
    assert post["title"] == "Nritya"
    assert net.count(r":generateContent") >= 3


def test_unsupported_box_office_number_is_dropped(pipeline, net):
    net.gemini_queue = [good_draft(stat_value="₹99 CR")] * 3
    pipeline.step_fetch()
    post = pipeline.step_draft()[0]
    assert post["template"] == "announcement" and post["stat_value"] == ""


def test_real_name_in_prompt_is_replaced(pipeline, net):
    net.gemini_queue = [good_draft(image_prompt="shraddha kapoor dancing on a grand stage with drapes and lights")] * 3
    pipeline.step_fetch()
    post = pipeline.step_draft()[0]
    assert "shraddha" not in post["image_prompt"].lower()
    cf = [kw for m, u, kw in net.calls if "api.cloudflare.com" in u][0]
    assert "shraddha" not in cf["files"]["prompt"][1].lower()


def test_strangers_are_ignored(pipeline, net):
    net.telegram_updates = [owner_msg("/pause", uid=999)]
    pipeline.step_updates()
    assert pipeline.store.cfg("paused") == "no"
    net.telegram_updates = [owner_msg("/pause")]
    pipeline.step_updates()
    assert pipeline.store.cfg("paused") == "yes"


def test_commands_limit_slots_watch(pipeline, net):
    for t in ("/limit 5", "/slots 10:00, 18:45", "/watch @SomePage", "/limit 40"):
        net.telegram_updates = [owner_msg(t)]
        pipeline.step_updates()
    assert pipeline.store.cfg("max_posts_per_day") == "5"
    assert pipeline.store.cfg("post_slots") == "10:00,18:45"
    assert pipeline.store.rows("Watchlist")[0]["handle"] == "somepage"
    assert any("1–25" in t for t in tg_texts(net))


def test_approve_then_post_carousel(pipeline, net, monkeypatch):
    pipeline.step_fetch()
    post = pipeline.step_draft()[0]
    net.telegram_updates = [owner_btn(f"ap:{post['id']}")]
    pipeline.step_updates()
    assert post["state"] == "approved"
    pipeline.publish(post)
    assert post["state"] == "posted"
    assert post["ig_url"].startswith("https://www.instagram.com/p/") and post["fb_url"].startswith("https://www.facebook.com/")
    assert net.count(r"/media_publish$") == 1
    assert net.count(r"/feed$") == 1
    # raw URLs are commit-pinned and were checked
    assert net.count(r"raw\.githubusercontent\.com/owner/repo/abc123/images/") == 4
    # idempotent: publishing again does nothing new
    pipeline.publish(post)
    assert net.count(r"/media_publish$") == 1


def test_single_format_posts_one_photo(pipeline, net):
    pipeline.step_fetch()
    post = pipeline.step_draft()[0]
    post["format"], post["state"] = "single", "approved"
    pipeline.publish(post)
    assert net.count(r"/photos$") == 1 and net.count(r"/feed$") == 0
    assert post["state"] == "posted"


def test_one_platform_fails_other_still_posts(pipeline, net):
    pipeline.step_fetch()
    post = pipeline.step_draft()[0]
    post["state"] = "approved"
    net.meta_fail = {"ig"}
    pipeline.publish(post)
    assert post["state"] == "posted" and post["fb_url"] and not post["ig_url"]
    assert "Instagram" in post["error"]
    # retry later only does the missing platform
    net.meta_fail = set()
    pipeline.publish(post)
    assert post["ig_url"] and net.count(r"/feed$") == 1


def test_dry_run_never_calls_meta(pipeline, net):
    pipeline.s.dry_run = True
    pipeline.step_fetch()
    post = pipeline.step_draft()[0]
    post["state"] = "approved"
    pipeline.publish(post)
    assert net.count("graph.facebook.com") == 0 and post["state"] == "approved"


def test_edit_rerenders_and_resends(pipeline, net):
    pipeline.step_fetch()
    post = pipeline.step_draft()[0]
    v = post["version"]
    net.telegram_updates = [owner_msg(f"/edit {post['id']} title Big Win")]
    pipeline.step_updates()
    assert post["title"] == "Big Win" and post["version"] == v + 1
    assert net.count("sendMediaGroup") == 2
    assert net.count("api.cloudflare.com") == 1  # background reused, no new AI image


def test_theme_button_and_new_image(pipeline, net):
    pipeline.step_fetch()
    post = pipeline.step_draft()[0]
    net.telegram_updates = [owner_btn(f"st:{post['id']}:neon"), owner_btn(f"ni:{post['id']}")]
    pipeline.step_updates()
    assert post["theme"] == "neon"
    assert net.count("api.cloudflare.com") == 2


def test_pasted_link_drafts_with_priority(pipeline, net):
    net.telegram_updates = [owner_msg("https://www.hindustantimes.com/entertainment/some-story")]
    pipeline.step_updates()
    stories = [s for s in pipeline.store.rows("Stories") if s["source_type"] == "me"]
    assert stories and pipeline.store.rows("Posts")


def test_delete_uses_api(pipeline, net):
    pipeline.store.rows("Posts").append({"id": 7, "state": "posted", "fb_post_id": "page_1", "ig_media_id": "m1",
                                         "fb_url": "u", "ig_url": "https://www.instagram.com/p/m1/"})
    net.telegram_updates = [owner_msg("/delete 7")]
    pipeline.step_updates()
    assert any(m == "DELETE" for m, u, kw in net.calls)


def test_usage_limits_stop_and_alert(pipeline, net):
    pipeline.store.set_cfg("cf_neurons_today", 6950)
    pipeline.step_fetch()
    post = pipeline.step_draft()[0]
    assert net.count("api.cloudflare.com") == 0  # over the safe limit, no call made
    assert any("safe limit" in t for t in tg_texts(net))
    assert "Placeholder" in "".join(tg_texts(net))
    assert post["state"] == "drafted"


def test_image_request_shape(settings, net):
    from app.sheets import MemoryBackend, Store

    img = imagegen.generate(settings, Usage(Store(MemoryBackend())), "a dancer on a stage with drapes and diyas lit",
                            "event", seed=5)
    assert img.size == (1024, 1280)
    prompt = net.calls[-1][2]["files"]["prompt"][1]
    assert "lower 45 percent" in prompt


def test_model_picking():
    assert pick_model(["gemini-3.5-pro", "gemini-flash-latest"]) == "gemini-flash-latest"
    assert pick_model(["gemini-2.5-flash", "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-3.6-flash-preview"]) == "gemini-3.5-flash"


def test_gemini_model_must_exist(settings, net):
    from app.sheets import MemoryBackend, Store

    settings.gemini_model = "gemini-does-not-exist"
    g = Gemini(settings, Usage(Store(MemoryBackend())))
    try:
        g.model()
        raise AssertionError("should fail")
    except RuntimeError as e:
        assert "not found" in str(e)


def test_retries_on_server_errors(monkeypatch):
    seq = [FakeResponse(503), FakeResponse(429), FakeResponse(200, {"ok": True})]
    monkeypatch.setattr(http, "TRANSPORT", lambda *a, **k: seq.pop(0))
    assert http.request("GET", "https://x").status_code == 200


def test_secrets_are_redacted(monkeypatch, caplog):
    import logging

    monkeypatch.setenv("CF_API_TOKEN", "supersecrettoken123")
    f = http.RedactFilter()
    rec = logging.LogRecord("x", logging.INFO, "", 0, "token is supersecrettoken123", (), None)
    f.filter(rec)
    assert "supersecret" not in rec.getMessage()
    assert http._safe_url("https://api.telegram.org/bot123:ABC/sendMessage?x=1") == "https://api.telegram.org/bot***/sendMessage"


def test_wrong_ig_user_id_is_corrected_from_page(settings, net):
    from app.meta import resolve_ig_user_id
    from fakes import FakeResponse

    real = net.__call__

    def route(method, url, **kw):
        if url.endswith("/page") and "instagram_business_account" in str((kw.get("params") or {}).get("fields")):
            return FakeResponse(200, {"instagram_business_account": {"id": "17841400000000001"}, "id": "page"})
        return real(method, url, **kw)

    from app import http
    http.TRANSPORT = route
    settings.ig_user_id = "1234"  # wrong id, e.g. a personal Instagram id
    assert resolve_ig_user_id(settings) == "17841400000000001"
    settings.ig_user_id = ""
    settings._ig_checked = False  # normally checked once per run
    assert resolve_ig_user_id(settings) == "17841400000000001"



def test_daily_token_check_warns_once(pipeline, net):
    net.token_debug = {"is_valid": False, "error": {"message": "Error validating access token: Session has expired"}}
    pipeline.step_token()
    pipeline.step_token()  # same day: no second call
    warns = [t for t in tg_texts(net) if "Meta token problem" in t]
    assert len(warns) == 1 and "META_PAGE_TOKEN" in warns[0]
    assert net.count("debug_token") == 1


def test_expired_token_failure_explains_renewal(pipeline, net):
    pipeline.s.dry_run = False
    pipeline.step_fetch()
    post = pipeline.step_draft()[0]
    real = net.__call__

    def route(method, url, **kw):
        if "graph.facebook.com" in url and "debug_token" not in url:
            net.calls.append((method, url, kw))
            return FakeResponse(400, {"error": {"message": "Error validating access token: Session has expired",
                                                "code": 190}})
        return real(method, url, **kw)

    http.TRANSPORT = route
    pipeline.publish(post, force=True)
    msg = [t for t in tg_texts(net) if "FAILED" in t][-1]
    assert "Meta token has stopped working" in msg and f"/post {post['id']}" in msg
