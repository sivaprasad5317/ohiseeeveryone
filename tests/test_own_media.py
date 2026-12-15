"""Your own photo/video from Telegram → captions by Gemini → posted (photo) or Reel (video)."""
import io
import json

from PIL import Image

from app.own_media import fit_for_instagram
from fakes import good_draft
from test_flow import _UPD, owner_btn, owner_msg, tg_texts
import pytest


@pytest.fixture(autouse=True)
def rumour_drafts(net):
    """Your own words aren't an outlet, so drafts are hedged as RUMOUR (same rule as /topic)."""
    d = good_draft(status="rumour", template="announcement", stat_value=None, stat_label=None,
                   instagram_caption="Raaka team reportedly launched the trailer today! 🎬\nSource: our page\n"
                                     + " ".join(f"#tag{i}" for i in range(5)),
                   facebook_caption="The Raaka trailer was reportedly launched today.\nSource: our page\n#Raaka")
    net.gemini_queue = [d] * 6


def jpeg(w, h):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 30)).save(buf, "JPEG")
    return buf.getvalue()


def photo_msg(caption="Raaka trailer launch in Mumbai today", w=1080, h=1350, group=None):
    m = {"chat": {"id": 42}, "from": {"id": 42}, "caption": caption,
         "photo": [{"file_id": "small", "file_size": 1000}, {"file_id": "BIG", "file_size": 200_000, "width": w, "height": h}]}
    if group:
        m["media_group_id"] = group
    return {"update_id": next(_UPD), "message": m}


def video_msg(caption="Behind the scenes from the Raaka shoot", size=5_000_000):
    return {"update_id": next(_UPD), "message": {"chat": {"id": 42}, "from": {"id": 42}, "caption": caption,
                                           "video": {"file_id": "VID", "file_size": size, "duration": 20,
                                                     "mime_type": "video/mp4"}}}


def test_photo_becomes_single_post(pipeline, net):
    pipeline.s.dry_run = False
    net.tg_file = jpeg(1080, 1350)
    net.telegram_updates = [photo_msg()]
    pipeline.step_updates()
    post = pipeline.store.rows("Posts")[-1]
    assert post["template"] == "own" and post["format"] == "single" and post["media_kind"] == "photo"
    assert net.count("api.cloudflare.com") == 0          # no AI image for your own photo
    assert json.loads(post["image_urls"])[0].endswith("/own.jpg")
    assert any("your photo" in t and "Draft #" in t for t in tg_texts(net))
    net.telegram_updates = [owner_btn(f"pn:{post['id']}")]
    pipeline.step_updates()
    assert post["state"] == "posted" and post["ig_url"] and post["fb_url"]
    assert net.count(r"/photos$") == 1                   # Facebook single photo


def test_video_becomes_reel(pipeline, net):
    pipeline.s.dry_run = False
    net.tg_file = b"\x00\x00\x00 ftypmp42 fake video"
    net.telegram_updates = [video_msg()]
    pipeline.step_updates()
    post = pipeline.store.rows("Posts")[-1]
    assert post["format"] == "reel" and post["media_kind"] == "video"
    assert net.count("/sendVideo") == 1                  # preview re-sends your video by id (no upload)
    net.telegram_updates = [owner_msg(f"/post {post['id']}")]
    pipeline.step_updates()
    assert post["state"] == "posted" and post["ig_url"] and post["fb_url"]
    reel = [kw for m, u, kw in net.calls if u.endswith("/media") and (kw.get("data") or {}).get("media_type") == "REELS"]
    assert reel and reel[0]["data"]["video_url"].endswith("/own.mp4")
    assert net.count(r"/videos$") == 1


def test_photo_without_caption_asks_for_one(pipeline, net):
    net.telegram_updates = [photo_msg(caption="")]
    pipeline.step_updates()
    assert pipeline.store.rows("Posts") == [] and any("caption" in t for t in tg_texts(net))


def test_album_without_caption_asks_for_one(pipeline, net):
    net.telegram_updates = [photo_msg(caption="", group="g1"), photo_msg(caption="", group="g1", w=900)]
    pipeline.step_updates()
    assert pipeline.store.rows("Posts") == [] and any("no caption" in t for t in tg_texts(net))


def album(caption, n=2, group="g7", date=0):
    msgs = []
    for i in range(n):
        u = photo_msg(caption=caption if i == 0 else "", group=group, w=1000 + i)
        u["message"]["photo"][-1]["file_id"] = f"P{i}"
        u["message"]["message_id"] = 50 + i
        u["message"]["date"] = date
        msgs.append(u)
    return msgs


def test_album_direct_posts_one_carousel(pipeline, net):
    pipeline.s.dry_run = False
    net.tg_file = jpeg(1080, 1080)
    net.telegram_updates = album("/direct Two looks from the premiere ✨ #Premiere", n=3)
    pipeline.step_updates()
    posts = pipeline.store.rows("Posts")
    assert len(posts) == 1 and posts[0]["format"] == "carousel" and posts[0]["state"] == "posted"
    assert len(json.loads(posts[0]["image_urls"])) == 3
    assert net.count(r"/media_publish$") == 1 and net.count(r"/feed$") == 1  # one IG carousel, one FB post
    for path in json.loads(posts[0]["image_urls"]):   # every slide padded to 4:5 so Instagram accepts them
        im = Image.open(pipeline.media.dir / path)
        assert abs(im.width / im.height - 0.8) < 0.01


def test_album_plain_caption_gets_written_captions(pipeline, net):
    net.tg_file = jpeg(1080, 1350)
    net.telegram_updates = album("Raaka premiere in Mumbai tonight", n=2)
    pipeline.step_updates()
    post = pipeline.store.rows("Posts")[-1]
    assert post["format"] == "carousel" and post["story_id"] and post["state"] == "drafted"
    assert net.count("sendMediaGroup") >= 1


def test_album_waits_until_all_photos_arrived(pipeline, net):
    import time

    net.tg_file = jpeg(1080, 1080)
    net.telegram_updates = album("/asis Fresh pics", n=2, date=int(time.time()))  # just sent
    pipeline.step_updates()
    assert pipeline.store.rows("Posts") == [] and pipeline.store.cfg("albums")  # kept for the next run
    from app.own_media import finish_albums

    finish_albums(pipeline, now=time.time() + 60)
    assert len(pipeline.store.rows("Posts")) == 1 and pipeline.store.cfg("albums") == "{}"


def test_too_big_video_is_refused(pipeline, net):
    net.telegram_updates = [video_msg(size=60_000_000)]
    pipeline.step_updates()
    assert pipeline.store.rows("Posts") == [] and any("20 MB" in t for t in tg_texts(net))


def test_card_buttons_dont_apply(pipeline, net):
    net.tg_file = jpeg(800, 800)
    net.telegram_updates = [photo_msg()]
    pipeline.step_updates()
    post = pipeline.store.rows("Posts")[-1]
    net.telegram_updates = [owner_msg(f"/theme {post['id']} neon"), owner_btn(f"ni:{post['id']}")]
    pipeline.step_updates()
    assert post["theme"] == "" and net.count("api.cloudflare.com") == 0
    assert sum("don't apply" in t for t in tg_texts(net)) == 2


def test_edit_caption_and_dry_run(pipeline, net):
    pipeline.s.dry_run = True
    net.tg_file = jpeg(800, 800)
    net.telegram_updates = [photo_msg()]
    pipeline.step_updates()
    post = pipeline.store.rows("Posts")[-1]
    net.telegram_updates = [owner_msg(f"/edit {post['id']} ig New caption here"), owner_msg(f"/post {post['id']}")]
    pipeline.step_updates()
    assert post["ig_caption"] == "New caption here" and net.count("graph.facebook.com") == 0


def test_fit_for_instagram():
    tall = Image.open(io.BytesIO(fit_for_instagram(jpeg(1000, 2000))))
    assert abs(tall.width / tall.height - 0.8) < 0.01 and tall.height == 2000
    wide = Image.open(io.BytesIO(fit_for_instagram(jpeg(2000, 500))))
    assert wide.width == 1440 and abs(wide.width / wide.height - 1.91) < 0.01
    ok = Image.open(io.BytesIO(fit_for_instagram(jpeg(1080, 1080))))
    assert ok.size == (1080, 1080)


def test_direct_posts_exact_caption_now(pipeline, net):
    pipeline.s.dry_run = False
    net.tg_file = jpeg(1080, 1350)
    cap = "Raaka trailer is OUT! 🎬\nWho's watching?\n#Raaka #Bollywood #Trailer #Film #Cinema #India #Movies"
    net.telegram_updates = [photo_msg(caption="/direct " + cap)]
    pipeline.step_updates()
    post = pipeline.store.rows("Posts")[-1]
    assert post["state"] == "posted" and post["ig_url"] and post["fb_url"]
    assert net.count("generativelanguage") == 0 and net.count("api.cloudflare.com") == 0  # no AI at all
    ig = [kw["data"]["caption"] for m, u, kw in net.calls if u.endswith("/media") and (kw.get("data") or {}).get("caption")]
    fb = [kw["data"]["caption"] for m, u, kw in net.calls if u.endswith("/photos")]
    assert ig[0].startswith("Raaka trailer is OUT! 🎬\nWho's watching?") and ig[0].count("#") == 5
    assert fb[0] == cap  # Facebook gets your caption word for word


def test_asis_shows_preview_first(pipeline, net):
    pipeline.s.dry_run = False
    net.tg_file = jpeg(1080, 1080)
    net.telegram_updates = [photo_msg(caption="/asis Big night at the awards ✨ #Awards")]
    pipeline.step_updates()
    post = pipeline.store.rows("Posts")[-1]
    assert post["state"] == "drafted" and post["ig_caption"] == "Big night at the awards ✨ #Awards"
    assert net.count("graph.facebook.com") == 0
    assert any("your caption, as is" in t for t in tg_texts(net))
    net.telegram_updates = [owner_btn(f"pn:{post['id']}")]
    pipeline.step_updates()
    assert post["state"] == "posted"


def test_direct_video_is_reel_and_dry_run_respected(pipeline, net):
    pipeline.s.dry_run = True
    net.tg_file = b"fake mp4"
    net.telegram_updates = [video_msg(caption="/direct@ohiseeeveryonebot Behind the scenes 🎥")]
    pipeline.step_updates()
    post = pipeline.store.rows("Posts")[-1]
    assert post["format"] == "reel" and post["fb_caption"] == "Behind the scenes 🎥"
    assert net.count("graph.facebook.com") == 0 and any("dry run" in t for t in tg_texts(net))


def test_direct_without_caption_explains(pipeline, net):
    net.telegram_updates = [photo_msg(caption="/direct")]
    pipeline.step_updates()
    assert pipeline.store.rows("Posts") == [] and any("Put your caption after the command" in t for t in tg_texts(net))


def test_direct_still_blocks_sensitive_without_outlet(pipeline, net):
    net.tg_file = jpeg(800, 800)
    net.telegram_updates = [photo_msg(caption="/direct Famous actor arrested in drugs case")]
    pipeline.step_updates()
    assert pipeline.store.rows("Posts") == [] and any("Not posting this one" in t for t in tg_texts(net))


def test_normal_photo_upload_unchanged(pipeline, net):
    net.tg_file = jpeg(800, 800)
    net.telegram_updates = [photo_msg(caption="Raaka trailer launch in Mumbai today")]
    pipeline.step_updates()
    post = pipeline.store.rows("Posts")[-1]
    assert post["story_id"] and net.count("generativelanguage") >= 1  # captions still written for you



def _captions(net):
    ig = [kw["data"]["caption"] for m, u, kw in net.calls if u.endswith("/media") and (kw.get("data") or {}).get("caption")]
    fb = [kw["data"]["caption"] for m, u, kw in net.calls if u.endswith("/photos") and (kw.get("data") or {}).get("caption")]
    return ig, fb


def test_ig_and_fb_get_their_own_captions(pipeline, net):
    pipeline.s.dry_run = False
    net.tg_file = jpeg(1080, 1350)
    net.telegram_updates = [photo_msg(caption="/ig Insta vibes ✨ #Raaka\n/fb Longer Facebook story about the Raaka trailer.")]
    pipeline.step_updates()
    post = pipeline.store.rows("Posts")[-1]
    ig, fb = _captions(net)
    assert ig == ["Insta vibes ✨ #Raaka"] and fb == ["Longer Facebook story about the Raaka trailer."]
    assert post["state"] == "posted" and post["ig_url"] and post["fb_url"]


def test_ig_only(pipeline, net):
    pipeline.s.dry_run = False
    net.tg_file = jpeg(1080, 1080)
    net.telegram_updates = [photo_msg(caption="/ig Only for Insta #one")]
    pipeline.step_updates()
    post = pipeline.store.rows("Posts")[-1]
    assert post["state"] == "posted" and post["ig_url"] and not post["fb_url"]
    assert net.count(r"/photos$") == 0 and net.count(r"/feed$") == 0 and not post["error"]
    net.telegram_updates = [owner_msg(f"/post {post['id']}")]
    pipeline.step_updates()
    assert net.count(r"/media_publish$") == 1  # not posted twice
    assert any("already posted" in t for t in tg_texts(net))


def test_fb_only_video(pipeline, net):
    pipeline.s.dry_run = False
    net.tg_file = b"fake mp4"
    net.telegram_updates = [video_msg(caption="/fb Watch the full clip on our page")]
    pipeline.step_updates()
    post = pipeline.store.rows("Posts")[-1]
    assert post["state"] == "posted" and post["fb_url"] and not post["ig_url"]
    assert net.count("/media_publish") == 0 and net.count(r"/videos$") == 1


def test_asis_with_split_captions_previews_both(pipeline, net):
    net.tg_file = jpeg(1080, 1080)
    net.telegram_updates = [photo_msg(caption="/asis\n/ig IG text #a\n/fb FB text")]
    pipeline.step_updates()
    post = pipeline.store.rows("Posts")[-1]
    assert post["state"] == "drafted" and post["ig_caption"] == "IG text #a" and post["fb_caption"] == "FB text"
    preview = [t for t in tg_texts(net) if "Draft #" in t][-1]
    assert "IG text #a" in preview and "FB text" in preview


def test_ig_only_preview_and_dry_run_mention_one_platform(pipeline, net):
    pipeline.s.dry_run = True
    net.tg_file = jpeg(1080, 1080)
    net.telegram_updates = [photo_msg(caption="/asis\n/ig Just Insta")]
    pipeline.step_updates()
    post = pipeline.store.rows("Posts")[-1]
    preview = [t for t in tg_texts(net) if "Draft #" in t][-1]
    assert "only Instagram" in preview and "FACEBOOK" not in preview
    net.telegram_updates = [owner_msg(f"/post {post['id']}")]
    pipeline.step_updates()
    assert any("to Instagram. Nothing was posted" in t for t in tg_texts(net))


def test_album_with_split_captions(pipeline, net):
    pipeline.s.dry_run = False
    net.tg_file = jpeg(1080, 1080)
    net.telegram_updates = album("/ig Carousel for Insta #c\n/fb Album for Facebook", n=2, group="g9")
    pipeline.step_updates()
    post = pipeline.store.rows("Posts")[-1]
    assert post["format"] == "carousel" and post["state"] == "posted"
    assert post["ig_caption"] == "Carousel for Insta #c" and post["fb_caption"] == "Album for Facebook"


def test_run_waits_for_a_fresh_album_and_posts_it(pipeline, net):
    """Run started 20s after the photos were sent: it must wait and post, not leave it for a later run."""
    import time

    pipeline.s.dry_run = False
    net.tg_file = jpeg(1080, 1080)
    net.telegram_updates = album("/ig Three looks #fashion", n=3, group="g11", date=int(time.time()) - 20)
    pipeline.run()
    post = pipeline.store.rows("Posts")[-1]
    assert post["format"] == "carousel" and post["state"] == "posted" and post["ig_url"] and not post["fb_url"]
    assert pipeline.store.cfg("albums") == "{}"
