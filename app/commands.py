"""Telegram commands and button callbacks. Only the owner's chat ever reaches this module."""
from __future__ import annotations

import html
import json
import re
from urllib.parse import urlparse

from . import http, ranker, safety, scheduler, sources_rss
from .config import HARD_CAP_POSTS_PER_DAY, now_ist
from .meta import MetaError

THEMES = ["maroon_gold", "teal_navy", "neon", "festive"]
TEMPLATES = ["boxoffice", "announcement", "headline", "event"]
EDITABLE = {"kicker", "title", "stat_value", "stat_label", "ribbon_text", "headline", "ig", "fb"}

HELP = """📖 Commands
• /run: find ONE fresh story + draft it · /check: test all keys
• /auto on|off: check news at set times and ask you to approve · /autotimes 09:00,13:00,16:00,21:00
• /cleanup: tidy the Sheet
• /live: start really posting · /dryrun: test mode (never posts)
• Paste a link, or /topic <text>: draft it now
• /find: top 5 fresh stories
• /next · /queue
• /post <id>: post it NOW · /post <id> later: next slot · /skip <id>
• /format <id> single|carousel · /format default single (all new drafts)
• /theme <id> maroon_gold|teal_navy|neon|festive
• /template <id> boxoffice|announcement|headline|event
• /edit <id> <field> <text>  (kicker, title, stat_value, stat_label, ribbon_text, headline, ig, fb)
• /delete <id>
• Your image + caption, posted EXACTLY as you wrote it: send the photo/video with the caption
  starting /direct (posts now) or /asis (shows it first, with Post now / Approve buttons).
• Different captions: /ig <Instagram caption> and /fb <Facebook caption>, each on its own line in the
  same caption. Only /ig → Instagram only; only /fb → Facebook only.
• Several photos at once (up to 10, as one album): put the caption on any one of them → one carousel post.
• Send your own photo or video with a caption (link and/or words): captions are written, photo posts as is,
  video posts as a Reel. Only media you own or may use. Max 20 MB.
• /watch @handle · /unwatch @handle · /watchlist
• /feeds · /feedadd <url> · /feedremove <url or number>
• /limit [N] · /slots HH:MM,HH:MM
• /pause · /resume · /status · /help
With instant control on, replies take about a minute (👀 = got it). Otherwise up to ~15 minutes."""


def handle(p, update: dict) -> None:
    if "callback_query" in update:
        cq = update["callback_query"]
        p.bot.answer(cq["id"], "Got it")
        on_button(p, cq.get("data", ""), (cq.get("message") or {}).get("message_id"))
        return
    msg = update.get("message") or {}
    from .own_media import album_add, handle_upload, media_in

    if media_in(msg) and msg.get("media_group_id"):  # one photo of an album: collected, posted together
        album_add(p, msg)
        return
    if media_in(msg):  # your own photo/video with a caption
        handle_upload(p, msg)
        return
    text = (msg.get("text") or "").strip()
    if text:
        on_text(p, text)


# ---------------------------------------------------------------- helpers
def _post(p, pid: str) -> dict | None:
    post = p.store.post(pid.lstrip("#"))
    if not post:
        p.bot.send(f"❓ No post #{pid}.")
    return post


def _own(p, post: dict) -> bool:
    """True (and tells you) if this is your own photo/video, where card looks don't apply."""
    if post.get("template") == "own":
        p.bot.send(f"ℹ️ #{post['id']} uses your own {post.get('media_kind') or 'media'}, so themes, templates, "
                   "formats and AI images don't apply. You can use ✍️ New text or /edit with ig / fb.")
        return True
    return False


def _editable(p, post: dict) -> bool:
    if post["state"] not in ("drafted", "approved", "expired", "skipped", "failed"):
        p.bot.send(f"#{post['id']} is {post['state']}; it can't be changed now.")
        return False
    return True


def approve(p, post: dict, quiet: bool = False) -> None:
    if post["state"] not in ("drafted", "expired", "skipped", "failed"):
        p.bot.send(f"#{post['id']} is already {post['state']}.")
        return
    post["state"] = "approved"
    post["approved_at"] = now_ist().isoformat(timespec="minutes")
    p.stamp(post)
    if quiet:
        return
    extra = " (posting is paused: /resume)" if p.store.cfg("paused") == "yes" else ""
    p.bot.send(f"✅ #{post['id']} approved ({post['format']}). It posts at the next free slot: "
               f"{scheduler.slot_label(p.store, p.now)}{extra}. Want it now? /post {post['id']}")


def story_from_link(url: str) -> dict:
    title, desc, site = "", "", ""
    try:
        r = http.request("GET", url, timeout=20, retries=1, headers={"Accept": "text/html"})
        page = r.text[:400_000] if r.status_code < 400 else ""

        def meta(prop: str) -> str:
            m = re.search(rf'<meta[^>]+(?:property|name)=["\']{prop}["\'][^>]+content=["\']([^"\']+)', page, re.I) \
                or re.search(rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\']{prop}["\']', page, re.I)
            return html.unescape(m.group(1)).strip() if m else ""

        title = meta("og:title") or (html.unescape(m.group(1)).strip() if (m := re.search(r"<title[^>]*>([^<]+)", page, re.I)) else "")
        desc = meta("og:description") or meta("description")
        site = meta("og:site_name")
    except Exception:
        pass
    host = urlparse(url).netloc.removeprefix("www.")
    outlet = site or host
    if host.endswith("instagram.com"):
        title, desc, outlet = _instagram_meta(url, title, desc)
    return {"title": title or url, "url": url, "source": outlet, "source_type": "me", "published": now_ist(),
            "summary": desc[:600], "kind": "news" if safety.outlet_tier(url) else "gossip"}


def _instagram_meta(url: str, title: str, desc: str) -> tuple[str, str, str]:
    """Instagram link previews look like 'Page on Instagram: "caption"' and
    '12K likes, 30 comments - handle on December 10, 2026: "caption"'. Keep just the caption as the story."""
    def quoted(s: str) -> str:
        m = re.search(r':\s*["\u201c](.+)', s, re.S)
        return m.group(1).rstrip().rstrip('"\u201d').strip() if m else ""

    caption = quoted(desc) or quoted(title) or desc or title
    handle = m.group(1) if (m := re.search(r" - ([\w.]+) on ", desc)) else ""
    if not handle:
        handle = m.group(1) if (m := re.match(r"https?://(?:www\.)?instagram\.com/([\w.]+)/(?:p|reel)/", url)) else ""
    first = re.split(r"(?<=[.!?])\s|\n", caption.strip(), maxsplit=1)[0]
    return (first[:200] or url), caption[:600], (f"Instagram @{handle}" if handle else "Instagram")


def draft_from_item(p, item: dict) -> None:
    ranker.merge_items(p.store, [item], p.now)
    story = ranker.find_similar(p.store.rows("Stories"), item["title"])
    if not story:
        p.bot.send("❓ Couldn't save that story.")
        return
    story["source_type"] = "me"
    if story.get("used") and str(story["used"]).isdigit():
        p.bot.send(f"ℹ️ Already drafted as #{story['used']}.")
        return
    story["used"] = ""
    p.bot.send(f"⏳ Drafting: {story['title'][:120]}"
               + ("\n⚠️ No established outlet found, so this will be marked RUMOUR." if story["status"] == "rumour" else ""))
    p.draft_story(story, announce_block=True)


# ---------------------------------------------------------------- buttons
def on_button(p, data: str, message_id: int | None) -> None:
    parts = data.split(":")
    kind, pid = parts[0], parts[1] if len(parts) > 1 else ""
    if kind == "lv":
        if pid == "yes":
            p.set_mode(True)
            p.bot.send("🔴 LIVE mode is on. Approved posts will really publish at your slots.\n/dryrun to switch back.")
        else:
            p.bot.send("OK, staying in dry-run mode.")
        if message_id:
            p.bot.clear_buttons(message_id)
        return
    if kind == "dr":
        story = p.store.story(pid)
        if not story:
            p.bot.send("❓ That story is gone.")
            return
        p.bot.send(f"⏳ Drafting: {story['title'][:120]}")
        p.draft_story(story, announce_block=True)
        return
    post = _post(p, pid)
    if not post:
        return
    if kind == "ap":
        approve(p, post)
    elif kind == "pn":
        post_now(p, post)
    elif kind in ("f1", "fc", "ni", "th", "tp", "st", "sp") and _own(p, post):
        pass
    elif kind in ("f1", "fc"):
        if _editable(p, post):
            post["format"] = "single" if kind == "f1" else "carousel"
            p.stamp(post)
            p.bot.send(f"👍 #{post['id']} will post as {post['format']}.")
    elif kind == "ni":
        if _editable(p, post):
            note = p.new_image(post)
            p.send_preview(post, note)
    elif kind == "nt":
        if _editable(p, post):
            p.new_text(post)
            p.send_preview(post)
    elif kind == "th":
        p.bot.send(f"🎭 Theme for #{post['id']}:", buttons=[[(t, f"st:{post['id']}:{t}") for t in THEMES[:2]],
                                                            [(t, f"st:{post['id']}:{t}") for t in THEMES[2:]]])
    elif kind == "tp":
        p.bot.send(f"🧩 Template for #{post['id']}:", buttons=[[(t, f"sp:{post['id']}:{t}") for t in TEMPLATES[:2]],
                                                               [(t, f"sp:{post['id']}:{t}") for t in TEMPLATES[2:]]])
    elif kind == "st" and len(parts) == 3:
        set_look(p, post, theme=parts[2])
    elif kind == "sp" and len(parts) == 3:
        set_look(p, post, template=parts[2])
    elif kind == "sk":
        skip(p, post)
    if message_id and kind in ("ap", "sk", "pn"):
        p.bot.clear_buttons(message_id)


def set_look(p, post: dict, theme: str = "", template: str = "") -> None:
    if _own(p, post):
        return
    if not _editable(p, post):
        return
    if theme and theme not in THEMES:
        p.bot.send("Themes: " + ", ".join(THEMES))
        return
    if template and template not in TEMPLATES:
        p.bot.send("Templates: " + ", ".join(TEMPLATES))
        return
    if template == "boxoffice" and not post.get("stat_value"):
        p.bot.send("📊 boxoffice needs a number. Add one first: /edit "
                   f"{post['id']} stat_value ₹10 CR (only figures an outlet reported).")
        return
    if theme:
        post["theme"] = theme
    if template:
        post["template"] = template
        if template == "headline" and not post.get("headline"):
            post["headline"] = post.get("title", "")
    p.render(post)
    p.send_preview(post)


def skip(p, post: dict) -> None:
    if post["state"] in ("posted", "posting"):
        p.bot.send(f"#{post['id']} is already {post['state']}.")
        return
    post["state"] = "skipped"
    p.stamp(post)
    p.bot.send(f"⏭ #{post['id']} skipped.")


# ---------------------------------------------------------------- text commands
def on_text(p, text: str) -> None:
    url = re.match(r"https?://\S+", text)
    if url:
        draft_from_item(p, story_from_link(url.group(0)))
        return
    if not text.startswith("/"):
        p.bot.send("Send a link, /topic <text>, or /help.")
        return
    cmd, _, rest = text.partition(" ")
    cmd = cmd.split("@")[0].lower()
    args = rest.split()
    fn = COMMANDS.get(cmd)
    if not fn:
        p.bot.send("Unknown command. /help")
        return
    fn(p, args, rest.strip())


def c_help(p, a, r):
    p.bot.send(HELP)


def c_topic(p, a, rest):
    if not rest:
        p.bot.send("Usage: /topic <what happened>")
        return
    draft_from_item(p, {"title": rest[:200], "url": "", "source": "", "source_type": "me", "published": now_ist(),
                        "summary": rest, "kind": "gossip"})


def c_find(p, a, r):
    top = ranker.ranked(p.store, p.now, limit=5)
    if not top:
        p.bot.send("No fresh stories right now. Try again after the next fetch.")
        return
    lines, rows = [], []
    for i, s in enumerate(top, 1):
        badge = "⚠️" if s.get("status") == "rumour" else "✅"
        lines.append(f"{i}. {badge} {s['title'][:110]} ({s.get('n_sources') or 1} src, score {s['score']})")
        rows.append([(f"✍️ Draft {i}", f"dr:{s['id']}")])
    p.bot.send("🔎 Top stories\n" + "\n".join(lines), buttons=rows)


def c_queue(p, a, r):
    rows = [x for x in p.store.rows("Posts") if x.get("state") in ("drafted", "approved", "posting")]
    if not rows:
        p.bot.send("📭 Queue is empty.")
        return
    p.bot.send("📋 Queue\n" + "\n".join(f"#{x['id']} {x['state']} · {x['format']} · {x['title']}" for x in rows))


def c_next(p, a, r):
    approved = sorted((x for x in p.store.rows("Posts") if x.get("state") == "approved"),
                      key=lambda x: str(x.get("approved_at")))
    when = scheduler.slot_label(p.store, p.now)
    if not approved:
        p.bot.send(f"Nothing approved. Next slot: {when}.")
    else:
        p.bot.send(f"⏭ Next: #{approved[0]['id']} {approved[0]['title']} at ~{when}.")


def c_post(p, a, r):
    if not a:
        p.bot.send("Usage: /post <id> (posts now) · /post <id> later (next slot). /queue shows the ids.")
        return
    post = _post(p, a[0])
    if not post:
        return
    if post["state"] != "approved" and not (post["state"] == "posted" and (not post.get("ig_url") or not post.get("fb_url"))):
        approve(p, post)
    if len(a) > 1 and a[1].lower() in ("later", "slot"):
        return  # approved above: posts at the next free slot
    post_now(p, post)


def post_now(p, post: dict) -> None:
    """Publish right away, whatever the slots say."""
    if post["state"] in ("drafted", "expired", "skipped", "failed"):
        approve(p, post, quiet=True)
    from .main import platforms_of

    links = [post.get("ig_url" if x == "ig" else "fb_url") for x in platforms_of(post)]
    if post["state"] == "posted" and all(links):
        p.bot.send(f"#{post['id']} is already posted:\n" + "\n".join(links))
        return
    if not p.s.dry_run:
        p.bot.send(f"🚀 Posting #{post['id']} now…")
    p.publish(post, force=True)


def c_skip(p, a, r):
    if a and (post := _post(p, a[0])):
        skip(p, post)


def c_format(p, a, r):
    if len(a) >= 2 and a[0].lower() == "default" and a[1] in ("single", "carousel"):
        p.store.set_cfg("default_format", a[1])
        p.bot.send(f"👍 New drafts will be {a[1]} from now on. Change one draft: /format <id> single|carousel")
        return
    if len(a) < 2 or a[1] not in ("single", "carousel"):
        p.bot.send("Usage: /format <id> single|carousel · /format default single|carousel")
        return
    if (post := _post(p, a[0])) and not _own(p, post) and _editable(p, post):
        post["format"] = a[1]
        p.stamp(post)
        p.bot.send(f"👍 #{post['id']} → {a[1]}")


def c_theme(p, a, r):
    if len(a) < 2:
        p.bot.send("Usage: /theme <id> " + "|".join(THEMES))
        return
    if post := _post(p, a[0]):
        set_look(p, post, theme=a[1])


def c_template(p, a, r):
    if len(a) < 2:
        p.bot.send("Usage: /template <id> " + "|".join(TEMPLATES))
        return
    if post := _post(p, a[0]):
        set_look(p, post, template=a[1])


def c_edit(p, a, rest):
    m = re.match(r"#?(\d+)\s+(\w+)\s+(.+)", rest, re.S)
    if not m or m.group(2) not in EDITABLE:
        p.bot.send("Usage: /edit <id> <field> <text>\nFields: " + ", ".join(sorted(EDITABLE)))
        return
    post = _post(p, m.group(1))
    if not post or not _editable(p, post):
        return
    field, value = m.group(2), m.group(3).strip()
    if field in ("ig", "fb"):
        if field == "ig" and value.count("#") > 5:
            from .models import limit_hashtags

            value = limit_hashtags(value)
            p.bot.send("ℹ️ Instagram allows 5 hashtags, so I kept the first 5.")
        post["ig_caption" if field == "ig" else "fb_caption"] = value
        p.stamp(post)
        p.send_preview(post)
        return
    if _own(p, post):
        return
    post[field] = value
    if field == "stat_value" and value and post["template"] != "boxoffice":
        p.bot.send("ℹ️ Number saved. Use /template <id> boxoffice to show it in a stat box.")
    p.render(post)
    p.send_preview(post)


def c_delete(p, a, r):
    if not a or not (post := _post(p, a[0])):
        p.bot.send("Usage: /delete <id>")
        return
    msgs = []
    if post.get("fb_post_id"):
        try:
            p.meta.fb_delete(post["fb_post_id"])
            post["fb_url"] = ""
            msgs.append("📘 Facebook post deleted.")
        except MetaError as e:
            msgs.append(f"📘 Facebook delete failed: {e}")
    if post.get("ig_media_id"):
        try:
            p.meta.ig_delete(post["ig_media_id"])
            msgs.append("📸 Instagram post deleted.")
            post["ig_url"] = ""
        except MetaError as e:
            msgs.append(f"📸 Instagram API wouldn't delete it ({e}). Delete it in the app: {post.get('ig_url')}")
    post["state"] = "deleted" if not (post.get("fb_url") or post.get("ig_url")) else post["state"]
    p.stamp(post)
    p.bot.send("\n".join(msgs) or "Nothing published for that post.")


def c_watch(p, a, r):
    if not a:
        p.bot.send("Usage: /watch @handle")
        return
    h = a[0].lstrip("@").lower()
    if not re.fullmatch(r"[a-z0-9._]{1,30}", h):
        p.bot.send("That doesn't look like an Instagram handle.")
        return
    if any(w["handle"].lower() == h for w in p.store.rows("Watchlist")):
        p.bot.send(f"Already watching @{h}.")
        return
    p.store.rows("Watchlist").append({"handle": h, "added_at": now_ist().isoformat(timespec="minutes"),
                                      "last_checked": "", "last_post_id": ""})
    p.store.touch("Watchlist")
    p.bot.send(f"👀 Watching @{h} (checked every 2h; must be a Business/Creator account). Their posts are leads only.")


def c_unwatch(p, a, r):
    if not a:
        p.bot.send("Usage: /unwatch @handle")
        return
    h = a[0].lstrip("@").lower()
    before = len(p.store.rows("Watchlist"))
    p.store.tables["Watchlist"] = [w for w in p.store.rows("Watchlist") if w["handle"].lower() != h]
    p.store.touch("Watchlist")
    p.bot.send(f"🙈 Stopped watching @{h}." if len(p.store.rows("Watchlist")) < before else f"Wasn't watching @{h}.")


def c_watchlist(p, a, r):
    rows = p.store.rows("Watchlist")
    p.bot.send("👀 Watchlist\n" + "\n".join(f"@{w['handle']} (last check {w.get('last_checked') or 'never'})" for w in rows)
               if rows else "Watchlist is empty. /watch @handle")


def c_feeds(p, a, r):
    sources_rss.ensure_default_feeds(p.store)
    lines = [f"{i}. {'✅' if not int(f.get('fails') or 0) else '❌'} {f.get('name') or f['url']}"
             f"{'' if str(f.get('enabled', 'yes')).lower() in ('yes', 'true', '1') else ' (off)'}"
             for i, f in enumerate(p.store.rows("Feeds"), 1)]
    p.bot.send("📰 Feeds\n" + "\n".join(lines))


def c_feedadd(p, a, r):
    if not a or not a[0].startswith("http"):
        p.bot.send("Usage: /feedadd <rss url>")
        return
    if any(f["url"] == a[0] for f in p.store.rows("Feeds")):
        p.bot.send("Already in the list.")
        return
    kind = "news" if safety.outlet_tier(a[0]) else "gossip"
    p.store.rows("Feeds").append({"url": a[0], "name": urlparse(a[0]).netloc, "kind": kind, "enabled": "yes",
                                  "last_ok": "", "fails": 0})
    p.store.touch("Feeds")
    p.bot.send(f"➕ Feed added ({kind}). It's checked on the next run.")


def c_feedremove(p, a, r):
    if not a:
        p.bot.send("Usage: /feedremove <url or number from /feeds>")
        return
    feeds = p.store.rows("Feeds")
    if a[0].isdigit() and 1 <= int(a[0]) <= len(feeds):
        gone = feeds.pop(int(a[0]) - 1)
    else:
        match = [f for f in feeds if f["url"] == a[0]]
        if not match:
            p.bot.send("No such feed. See /feeds")
            return
        gone = match[0]
        feeds.remove(gone)
    p.store.touch("Feeds")
    p.bot.send(f"➖ Removed {gone.get('name') or gone['url']}")


def c_limit(p, a, r):
    if not a:
        n = scheduler.posted_last_24h(p.store.rows("Posts"), p.now)
        p.bot.send(f"📊 {n}/{scheduler.daily_limit(p.store)} posts in the last 24h (hard cap {HARD_CAP_POSTS_PER_DAY}).")
        return
    if not a[0].isdigit() or not 1 <= int(a[0]) <= HARD_CAP_POSTS_PER_DAY:
        p.bot.send(f"Limit must be 1–{HARD_CAP_POSTS_PER_DAY}.")
        return
    p.store.set_cfg("max_posts_per_day", int(a[0]))
    p.bot.send(f"👍 Max {a[0]} posts per 24h.")


def c_slots(p, a, rest):
    try:
        slots = scheduler.parse_slots(rest.replace(" ", ""))
    except ValueError as e:
        p.bot.send(f"{e}\nCurrent: {p.store.cfg('post_slots')}")
        return
    p.store.set_cfg("post_slots", ",".join(f"{h:02d}:{m:02d}" for h, m in slots))
    p.bot.send("🕒 Slots (IST): " + p.store.cfg("post_slots"))


def c_pause(p, a, r):
    p.store.set_cfg("paused", "yes")
    p.bot.send("⏸ Paused: no new drafts and no posting. /resume to continue.")


def c_resume(p, a, r):
    p.store.set_cfg("paused", "no")
    p.bot.send("▶️ Resumed.")


def c_run(p, a, r):
    p.report_run = True
    p.force_fetch = True
    p.bot.send("🏃 Finding one fresh story and drafting it…")


def c_auto(p, a, r):
    if a and a[0].lower() in ("on", "off"):
        p.store.set_cfg("auto", "yes" if a[0].lower() == "on" else "no")
    on = p.store.cfg("auto") == "yes"
    p.bot.send(f"🤖 Auto is ON: at {p.store.cfg('auto_times')} IST the bot checks the news and sends you ONE draft. "
               "Approve it and it posts right away; ignore it and it's skipped. Nothing posts without your OK. "
               "/autotimes to change the times, /auto off to stop."
               if on else "✋ Manual: the bot only finds news when you send /run (or paste a link / use /topic). "
                          "/auto on to let it run by itself.")


def c_autotimes(p, a, rest):
    if not rest.strip():
        p.bot.send(f"🕘 Automatic news checks (IST): {p.store.cfg('auto_times')}\n"
                   "Change: /autotimes 09:00,13:00,16:00,21:00")
        return
    try:
        times = scheduler.parse_slots(rest.replace(" ", ""))
    except ValueError as e:
        p.bot.send(f"{e}\nCurrent: {p.store.cfg('auto_times')}")
        return
    p.store.set_cfg("auto_times", ",".join(f"{h:02d}:{m:02d}" for h, m in times))
    note = "" if p.store.cfg("auto") == "yes" else " (send /auto on to start them)"
    p.bot.send(f"🕘 Automatic news checks (IST): {p.store.cfg('auto_times')}{note}")


def c_cleanup(p, a, r):
    """Tidy the Sheet: drop stories never drafted and posts that were skipped, expired or failed."""
    before_s, before_p = len(p.store.rows("Stories")), len(p.store.rows("Posts"))
    p.store.tables["Stories"] = [s for s in p.store.rows("Stories") if s.get("used")]
    p.store.tables["Posts"] = [x for x in p.store.rows("Posts") if x.get("state") not in ("skipped", "expired", "failed")]
    p.store.touch("Stories")
    p.store.touch("Posts")
    p.bot.send(f"🧹 Removed {before_s - len(p.store.rows('Stories'))} unused stories and "
               f"{before_p - len(p.store.rows('Posts'))} skipped/expired posts.")


def c_check(p, a, r):
    from .__main__ import run_checks

    ok, lines = run_checks(notify=False)
    p.bot.send(("✅ All checks passed" if ok else "❌ Some checks failed") + "\n" + "\n".join(lines))


def c_live(p, a, r):
    if p.forced_dry:
        p.bot.send("This run was started in dry-run mode from GitHub, so it can't switch to live. Send /live again.")
        return
    if p.store.cfg("mode") == "live":
        p.bot.send("🔴 Already LIVE. /dryrun to stop real posting.")
        return
    p.bot.send("⚠️ Go LIVE? Approved posts will really be published to Instagram and Facebook.",
               buttons=[[("🔴 Yes, go live", "lv:yes"), ("Stay in dry run", "lv:no")]])


def c_dryrun(p, a, r):
    p.set_mode(False)
    p.bot.send("🧪 Dry-run mode: nothing will be posted. Drafts and previews keep coming. /live to go live.")


def c_status(p, a, r):
    posts = p.store.rows("Posts")
    count = lambda st: sum(1 for x in posts if x.get("state") == st)  # noqa: E731
    p.bot.send(
        f"📟 Status ({'PAUSED' if p.store.cfg('paused') == 'yes' else 'running'}) · "
        f"{'🧪 dry run' if p.s.dry_run else '🔴 LIVE'} · "
        f"{'⚡ instant control' if p.store.cfg('bridge_url') else '⏱ checks every 15 min'} · "
        f"{'🤖 auto, next check ' + scheduler.next_auto_check(p.store, p.now) if p.store.cfg('auto') == 'yes' else '✋ manual (/run)'}\n"
        f"Drafts waiting: {count('drafted')} · Approved (waiting for a slot): {count('approved')}\n"
        f"Posted last 24h: {scheduler.posted_last_24h(posts, p.now)}/{scheduler.daily_limit(p.store)}\n"
        f"Next slot: {scheduler.slot_label(p.store, p.now)}\n"
        f"Slots: {p.store.cfg('post_slots')}\nDefault format: {p.store.cfg('default_format')}\n"
        f"Free-tier usage today:\n{p.usage.summary()}")


COMMANDS = {
    "/help": c_help, "/start": c_help, "/topic": c_topic, "/find": c_find, "/queue": c_queue, "/next": c_next,
    "/post": c_post, "/postnow": c_post, "/skip": c_skip, "/format": c_format, "/theme": c_theme, "/template": c_template,
    "/edit": c_edit, "/delete": c_delete, "/watch": c_watch, "/unwatch": c_unwatch, "/watchlist": c_watchlist,
    "/feeds": c_feeds, "/feedadd": c_feedadd, "/feedremove": c_feedremove, "/limit": c_limit, "/slots": c_slots,
    "/pause": c_pause, "/resume": c_resume, "/status": c_status, "/run": c_run, "/check": c_check,
    "/live": c_live, "/dryrun": c_dryrun, "/auto": c_auto, "/autotimes": c_autotimes, "/cleanup": c_cleanup,
}
