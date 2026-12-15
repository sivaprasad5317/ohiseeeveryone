"""One run: Telegram updates → fetch → draft → expire → post. Each step fails independently."""
from __future__ import annotations

import json
import logging
import random
import os
import re
import time
import traceback
from datetime import datetime, timedelta

from . import bridge, commands, http, ranker, scheduler, sources_ig, sources_rss
from .composer import CardSpec, render_carousel
from .composer.placeholder import stage
from .models import limit_hashtags
from .config import MAX_WAITING_DRAFTS, Settings, now_ist
from .gemini import Gemini, GeminiError
from .imagegen import ImageError, generate
from .meta import Meta, MetaError
from .safety import check_story
from .sheets import Store
from .storage import Media
from .telegram_bot import Bot
from .usage import LimitReached, Usage

log = logging.getLogger("main")
THEMES = ["maroon_gold", "teal_navy", "neon", "festive"]
TEMPLATES = ["boxoffice", "announcement", "headline", "event"]


def platforms_of(post: dict) -> list[str]:
    """Where this post goes: ['ig', 'fb'] normally; one of them for /ig- or /fb-only posts."""
    p = [x for x in str(post.get("platforms") or "").split(",") if x in ("ig", "fb")]
    return p or ["ig", "fb"]


class Pipeline:
    def __init__(self, settings: Settings, store: Store, bot: Bot, media: Media) -> None:
        self.s = settings
        self.store = store
        self.bot = bot
        self.media = media
        self.usage = Usage(store, notify=self._notify_quiet)
        self.gemini = Gemini(settings, self.usage)
        self.meta = Meta(settings, self.usage)
        self.now = now_ist()
        self.forced_dry = settings.dry_run  # e.g. GitHub "dry run" tick
        self.report_run = False
        self.force_fetch = False
        self.stats: dict = {}
        self.preview_note = ""  # shown at the top of the next draft preview

    # ---------------------------------------------------------------- helpers
    def _notify_quiet(self, text: str) -> None:
        try:
            self.bot.send(text)
        except Exception:
            log.exception("telegram notify failed")

    def report_error(self, step: str, e: Exception) -> None:
        """Tell the owner, but don't repeat the same error more than once every 3 hours."""
        sig = f"{step}:{type(e).__name__}:{str(e)[:80]}"
        last_sig, _, last_at = self.store.cfg("last_error").partition("@")
        try:
            recent = last_sig == sig and self.now - datetime.fromisoformat(last_at) < timedelta(hours=3)
        except ValueError:
            recent = False
        log.error("%s failed: %s\n%s", step, e, traceback.format_exc(limit=3))
        if self.report_run:  # you asked for this run (/run): always tell, in the summary
            self.stats.setdefault("errors", []).append(f"{step}: {str(e)[:300]}")
            return
        if not recent:
            self.store.set_cfg("last_error", f"{sig}@{self.now.isoformat(timespec='minutes')}")
            self._notify_quiet(f"⚠️ {step} failed: {str(e)[:500]}")

    def stamp(self, post: dict) -> None:
        post["updated_at"] = now_ist().isoformat(timespec="minutes")
        self.store.touch("Posts")

    # ---------------------------------------------------------------- drafting
    def draft_story(self, story: dict, announce_block: bool = False) -> dict | None:
        text = f"{story.get('title', '')} {story.get('summary', '')}"
        outlets = [o for o in str(story.get("outlets", "")).split(" | ") if o] + [story.get("url", "")]
        ok, why = check_story(text, outlets, story.get("status", "rumour"))
        if not ok:
            story["used"] = f"blocked: {why}"
            self.store.touch("Stories")
            if announce_block:
                self.bot.send(f"🚫 Not drafting this one: {why}.\n{story.get('title')}")
            log.info("blocked story %s: %s", story["id"], why)
            return None
        hint = f"Default theme preference: {self.store.cfg('default_theme')} (change it if the mood clearly fits another)."
        d = self.gemini.draft(story, extra=hint)
        pid = self.store.next_post_id()
        post = {
            "id": pid, "story_id": story["id"], "format": self.store.cfg("default_format") or "carousel",
            "template": d.template, "theme": d.theme, "kicker": d.kicker, "title": d.title,
            "stat_value": d.stat_value or "", "stat_label": d.stat_label or "", "ribbon_text": d.ribbon_text,
            "headline": d.headline or "", "slides": json.dumps(d.slides, ensure_ascii=False),
            "ig_caption": d.instagram_caption, "fb_caption": d.facebook_caption, "image_urls": "[]",
            "state": "drafted", "ig_url": "", "fb_url": "", "error": "", "created_at": self.now.isoformat(timespec="minutes"),
            "approved_at": "", "posted_at": "", "status": d.status, "image_prompt": d.image_prompt,
            "seed": random.randint(1, 2**31 - 1), "version": 0, "ig_media_id": "", "fb_post_id": "",
            "category": d.category, "outlet": d.source_outlet or story.get("source", ""),
            "rumour_word": "RUMOUR" if story.get("source_type") == "ig" else "REPORTEDLY",
        }
        self.store.rows("Posts").append(post)
        story["used"] = str(pid)
        self.store.touch("Stories")
        self.stamp(post)
        note = self.render(post, new_background=True)
        self.send_preview(post, note)
        return post

    @staticmethod
    def _own_format(kind: str, data) -> str:
        if kind == "video":
            return "reel"
        return "carousel" if isinstance(data, list) and len(data) > 1 else "single"

    def draft_own(self, item: dict, kind: str, data, file_id: str) -> dict | None:
        """Your own photo/video + your words → a draft (captions by Gemini, no AI image)."""
        ranker.merge_items(self.store, [item], self.now)
        story = ranker.find_similar(self.store.rows("Stories"), item["title"]) or {
            "id": f"own{self.now:%m%d%H%M%S}", "title": item["title"], "status": "rumour", "summary": item["summary"]}
        story["source_type"] = "me"
        text = f"{story.get('title', '')} {story.get('summary', '')}"
        outlets = [o for o in str(story.get("outlets", "")).split(" | ") if o] + [story.get("url", "")]
        ok, why = check_story(text, outlets, story.get("status", "rumour"))
        if not ok:
            self.bot.send(f"🚫 Not drafting this one: {why}.")
            return None
        d = self.gemini.draft(story, extra=(
            f"This post uses the owner's own {kind}, not an AI card. Only the captions matter: write them from "
            "the story text. Do not describe what the photo/video shows beyond what the text says."))
        pid = self.store.next_post_id()
        post = {
            "id": pid, "story_id": story["id"], "format": self._own_format(kind, data),
            "template": "own", "theme": "", "kicker": "", "title": d.title, "stat_value": "", "stat_label": "",
            "ribbon_text": "", "headline": "", "slides": "[]", "ig_caption": d.instagram_caption,
            "fb_caption": d.facebook_caption, "image_urls": "[]", "state": "drafted", "ig_url": "", "fb_url": "",
            "error": "", "created_at": self.now.isoformat(timespec="minutes"), "approved_at": "", "posted_at": "",
            "status": d.status, "image_prompt": "", "seed": 0, "version": 1, "ig_media_id": "", "fb_post_id": "",
            "category": d.category, "outlet": d.source_outlet or story.get("source", ""), "rumour_word": "",
            "media_kind": kind, "tg_file_id": file_id,
        }
        post["image_urls"] = json.dumps(self.media.save_own(post, data, "jpg" if kind == "photo" else "mp4"))
        self.store.rows("Posts").append(post)
        story["used"] = str(pid)
        self.store.touch("Stories")
        self.stamp(post)
        self.send_preview(post)
        return post

    def draft_exact(self, kind: str, data, file_id: str, caption: str = "", post_now: bool = False,
                    ig: str | None = None, fb: str | None = None) -> dict | None:
        """Your own media with your own caption(s), word for word (Instagram keeps only the first 5 hashtags).
        caption = same text on both; or ig / fb = per platform (None = don't post there).
        post_now=True publishes straight away (/direct, /ig, /fb)."""
        if caption:
            ig, fb = caption, caption
        ig, fb = (ig or "").strip(), (fb or "").strip()
        caption = ig + "\n" + fb
        links = [u for u in re.findall(r"https?://\S+", caption)]
        ok, why = check_story(caption, links, "confirmed")
        if not ok:
            self.bot.send(f"🚫 Not posting this one: {why}. Add a link to a major news outlet in the caption, "
                          "or post it from the Instagram/Facebook apps yourself.")
            return None
        ig_full, ig = ig, limit_hashtags(ig)
        platforms = ",".join(x for x, t in (("ig", ig), ("fb", fb)) if t)
        pid = self.store.next_post_id()
        first = (ig or fb).splitlines()[0] if (ig or fb) else ""
        post = {
            "id": pid, "story_id": "", "format": self._own_format(kind, data),
            "template": "own", "theme": "", "kicker": "", "title": first[:80], "stat_value": "", "stat_label": "",
            "ribbon_text": "", "headline": "", "slides": "[]", "ig_caption": ig, "fb_caption": fb,
            "image_urls": "[]", "state": "drafted", "ig_url": "", "fb_url": "", "error": "",
            "created_at": self.now.isoformat(timespec="minutes"), "approved_at": "", "posted_at": "",
            "status": "confirmed", "image_prompt": "", "seed": 0, "version": 1, "ig_media_id": "", "fb_post_id": "",
            "category": "", "outlet": "", "rumour_word": "", "media_kind": kind, "tg_file_id": file_id,
            "platforms": "" if platforms == "ig,fb" else platforms,
        }
        post["image_urls"] = json.dumps(self.media.save_own(post, data, "jpg" if kind == "photo" else "mp4"))
        self.store.rows("Posts").append(post)
        self.stamp(post)
        if ig != ig_full:
            self.bot.send("ℹ️ Instagram allows 5 hashtags, so Instagram gets the first 5."
                          + (" Facebook gets them all." if fb else ""))
        if post_now:
            commands.post_now(self, post)
        else:
            self.send_preview(post)
        return post

    def spec(self, post: dict) -> CardSpec:
        return CardSpec(template=post["template"], theme=post["theme"], kicker=post.get("kicker", ""),
                        title=post.get("title", ""), stat_value=post.get("stat_value", ""),
                        stat_label=post.get("stat_label", ""), ribbon_text=post.get("ribbon_text", ""),
                        headline=post.get("headline", ""), status=post.get("status", "confirmed"),
                        rumour_word=post.get("rumour_word") or "RUMOUR",
                        slides=json.loads(post.get("slides") or "[]"))

    def render(self, post: dict, new_background: bool = False) -> str:
        """(Re)render all cards. Returns a note for the preview (e.g. placeholder warning)."""
        note = ""
        if post.get("template") == "own":  # your own photo/video: nothing to draw
            return note
        bg = None if new_background else self.media.load_bg(post)
        if bg is None:
            story = self.store.story(post["story_id"]) or {}
            try:
                bg = generate(self.s, self.usage, post["image_prompt"], post["template"], int(post["seed"]),
                              story_text=f"{story.get('title', '')} {story.get('summary', '')}")
            except (ImageError, LimitReached, OSError) as e:
                log.warning("image generation failed: %s", e)
                bg = stage(post["theme"])
                note = f"⚠️ Placeholder background ({str(e)[:120]}). Tap 🎨 New image to retry."
        if post.get("template") == "boxoffice" and not post.get("stat_value"):
            post["template"] = "announcement"
        post["version"] = int(post.get("version") or 0) + 1
        images = render_carousel(self.spec(post), bg)
        paths = self.media.save(post, images, bg)
        post["image_urls"] = json.dumps(paths)
        self.stamp(post)
        return note

    def send_preview(self, post: dict, note: str = "") -> None:
        if post.get("template") == "own":
            return self.send_own_preview(post)
        files = self.media.files(post)
        if post.get("format") == "single":
            files = files[:1]
        self.bot.album(files)
        badge = "⚠️ RUMOUR" if post.get("status") == "rumour" else "✅ CONFIRMED"
        head = (f"{self.preview_note}\n\n" if self.preview_note else "") + (f"📝 Draft #{post['id']} · {post.get('category', '')} · {badge}\n"
                f"Format: {post['format']} · Template: {post['template']} · Theme: {post['theme']}\n")
        if note:
            head += note + "\n"
        body = f"\n📸 INSTAGRAM\n{post['ig_caption']}\n\n📘 FACEBOOK\n{post['fb_caption']}"
        text = head + body
        if len(text) > 4000:
            text = text[:3990] + "…"
        pid = post["id"]
        self.bot.send(text, buttons=[
            [("🚀 Post now", f"pn:{pid}"), ("✅ Approve (slot)", f"ap:{pid}")],
            [("🖼 Single", f"f1:{pid}"), ("🎠 Carousel", f"fc:{pid}")],
            [("🎨 New image", f"ni:{pid}"), ("🎭 Change theme", f"th:{pid}"), ("🧩 Change template", f"tp:{pid}")],
            [("✍️ New text", f"nt:{pid}"), ("⏭ Skip", f"sk:{pid}")],
        ])

    def send_own_preview(self, post: dict) -> None:
        if post.get("media_kind") == "video":
            self.bot.video(post["tg_file_id"])
        else:
            files = self.media.files(post)
            self.bot.album(files if post.get("format") == "carousel" else files[:1])
        badge = "⚠️ RUMOUR" if post.get("status") == "rumour" else "✅ CONFIRMED"
        if not post.get("story_id"):
            badge = "✍️ your words"
        what = "🎬 your video → Reel" if post.get("media_kind") == "video" else "🖼 your photo"
        if not post.get("story_id"):
            what += " · your caption, as is"
        if post.get("format") == "carousel":
            what = what.replace("your photo", f"your {len(self.media.files(post))} photos (carousel)")
        plats = platforms_of(post)
        text = f"{self.preview_note + chr(10) * 2 if self.preview_note else ''}📝 Draft #{post['id']} · {what} · {badge}\n"
        if "ig" in plats:
            text += f"\n📸 INSTAGRAM\n{post['ig_caption']}\n"
        if "fb" in plats:
            text += f"\n📘 FACEBOOK\n{post['fb_caption']}"
        if len(plats) == 1:
            text += f"\n\n(only {'Instagram' if plats == ['ig'] else 'Facebook'})"
        pid = post["id"]
        self.bot.send(text[:4000], buttons=[
            [("🚀 Post now", f"pn:{pid}"), ("✅ Approve (slot)", f"ap:{pid}")],
            [("✍️ New text", f"nt:{pid}"), ("⏭ Skip", f"sk:{pid}")],
        ])

    def new_text(self, post: dict) -> None:
        story = self.store.story(post["story_id"]) or {
            "title": post["title"], "summary": post.get("fb_caption", ""),
            # your own caption isn't a news outlet: an AI rewrite of it is hedged like /topic
            "status": post["status"] if post.get("story_id") else "rumour"}
        d = self.gemini.draft(story, extra="Write a fresh angle: different hook, kicker and slides.",
                              keep={"template": post["template"], "theme": post["theme"]})
        post.update({"kicker": d.kicker, "title": d.title, "stat_value": d.stat_value or "",
                     "stat_label": d.stat_label or "", "ribbon_text": d.ribbon_text, "headline": d.headline or "",
                     "slides": json.dumps(d.slides, ensure_ascii=False), "ig_caption": d.instagram_caption,
                     "fb_caption": d.facebook_caption})
        self.render(post)

    def new_image(self, post: dict) -> str:
        story = self.store.story(post["story_id"]) or {"title": post["title"]}
        post["image_prompt"] = self.gemini.new_image_prompt(story, post["template"], post["theme"])
        post["seed"] = random.randint(1, 2**31 - 1)
        return self.render(post, new_background=True)

    # ---------------------------------------------------------------- posting
    def publish(self, post: dict, force: bool = False) -> None:
        if self.s.dry_run:
            where = " + ".join({"ig": "Instagram", "fb": "Facebook"}[x] for x in platforms_of(post))
            self.bot.send(f"🧪 Would publish #{post['id']} now ({post['format']}) to {where}. "
                          "Nothing was posted (dry run).")
            log.info("dry run: would publish %s", post["id"])
            return
        if not scheduler.can_post_more(self.store, self.now) and not post.get("ig_url") and not post.get("fb_url"):
            self.bot.send(f"⏸ Daily limit reached ({scheduler.daily_limit(self.store)} in 24h). #{post['id']} waits.")
            return
        prev_state = post["state"]
        post["state"] = "posting"
        self.stamp(post)
        self.store.flush("Posts")
        self.media.sync(f"post {post['id']}")
        urls = self.media.urls(post)
        reel = post.get("format") == "reel"
        if post.get("format") in ("single", "reel"):
            urls = urls[:1]
        bad = self.media.check_urls(urls)
        if bad:
            post["state"] = prev_state
            post["error"] = "image URLs not reachable yet; will retry next run"
            self.stamp(post)
            self.store.flush("Posts")
            return
        errors = []
        capped = limit_hashtags(post.get("ig_caption", ""))  # older drafts / your edits: Instagram allows 5
        if capped != post.get("ig_caption"):
            post["ig_caption"] = capped
            self.stamp(post)
        plats = platforms_of(post)
        if "ig" in plats and not post.get("ig_url"):
            try:
                if self.meta.ig_quota_left() <= 0:
                    raise MetaError("Instagram 24h publishing quota used up")
                media_id, link = (self.meta.ig_publish_reel(urls[0], post["ig_caption"]) if reel
                                  else self.meta.ig_publish(urls, post["ig_caption"]))
                post["ig_media_id"], post["ig_url"] = media_id, link or "posted"
                self.stamp(post)
                self.store.flush("Posts")  # record at once so we never double-post
            except (MetaError, LimitReached) as e:
                errors.append(f"Instagram: {e}")
        if "fb" in plats and not post.get("fb_url"):
            try:
                fb_id, link = (self.meta.fb_publish_video(urls[0], post["fb_caption"]) if reel
                               else self.meta.fb_publish(urls, post["fb_caption"]))
                post["fb_post_id"], post["fb_url"] = fb_id, link
                self.stamp(post)
                self.store.flush("Posts")
            except (MetaError, LimitReached) as e:
                errors.append(f"Facebook: {e}")
        post["error"] = " | ".join(errors)
        if post.get("ig_url") or post.get("fb_url"):
            post["state"] = "posted"
            post["posted_at"] = post.get("posted_at") or now_ist().isoformat(timespec="minutes")
        else:
            post["state"] = "failed"
        self.stamp(post)
        self.store.flush("Posts")
        lines = [f"🚀 #{post['id']} {'posted' if post['state'] == 'posted' else 'FAILED'}"]
        if post.get("ig_url"):
            lines.append(f"📸 {post['ig_url']}")
        if post.get("fb_url"):
            lines.append(f"📘 {post['fb_url']}")
        if errors:
            lines.append("⚠️ " + "\n⚠️ ".join(errors))
            if any("code 190" in e for e in errors):  # expired / cancelled token
                from .meta import RENEW_HINT

                lines.append(f"🔑 Your Meta token has stopped working. {RENEW_HINT} Then send /post {post['id']}.")
        self.bot.send("\n".join(lines))

    # ---------------------------------------------------------------- run steps
    def step_updates(self) -> int:
        """Handle new Telegram messages/taps. Returns how many were handled."""
        offset = self.store.cfg_int("telegram_update_offset", 0)
        url = self.store.cfg("bridge_url")
        if url:  # instant mode: Telegram delivers to the bridge Worker, we pull from it
            updates = bridge.pull(url, self.s.telegram_token)
        else:
            updates = self.bot.updates(offset)
        handled = 0
        for u in sorted(updates, key=lambda x: int(x["update_id"])):
            if int(u["update_id"]) < offset:  # already handled (e.g. redelivered)
                continue
            offset = int(u["update_id"]) + 1
            self.store.set_cfg("telegram_update_offset", offset)
            if not self.bot.is_owner(u):
                continue
            handled += 1
            try:
                commands.handle(self, u)
            except Exception as e:
                self.report_error("command", e)
            self.store.flush("Config")
        if url and updates:
            bridge.ack(url, self.s.telegram_token, [int(u["update_id"]) for u in updates])
        try:  # photo albums arrive as one message per photo: post them together once all have arrived
            from .own_media import finish_albums

            finish_albums(self)
        except Exception as e:
            self.report_error("photo album", e)
        return handled

    def set_mode(self, live: bool) -> None:
        """Switch dry-run/live from Telegram. A run started with --dry-run always stays dry."""
        self.store.set_cfg("mode", "live" if live else "dry")
        if not self.forced_dry:
            self.s.dry_run = not live
            self.bot.dry_run = not live

    def step_fetch(self, force: bool = False) -> list[dict]:
        last = self.store.cfg("last_fetch_at")
        try:
            recent = bool(last) and self.now - datetime.fromisoformat(last) < timedelta(minutes=10)
        except ValueError:
            recent = False
        if recent and not force:  # Telegram-triggered runs come often; feeds don't change that fast
            log.info("fetch skipped (fetched %s)", last)
            return []
        self.store.set_cfg("last_fetch_at", self.now.isoformat(timespec="minutes"))
        items = sources_rss.fetch_all(self.store)
        try:
            items += sources_ig.fetch_watchlist(self.s, self.store, self.usage)
        except Exception as e:
            self.report_error("instagram watchlist", e)
        new = ranker.merge_items(self.store, items, self.now, limit=max(1, self.store.cfg_int("stories_per_fetch", 1)))
        last = self.store.cfg("last_group_at")
        try:
            hour_passed = not last or self.now - datetime.fromisoformat(last) >= timedelta(hours=1)
        except ValueError:
            hour_passed = True
        if len(new) >= 3 and hour_passed and self.usage.left("gemini") > 40:  # at most one grouping call per hour
            fresh = [s for s in self.store.rows("Stories") if not s.get("used")][-40:]
            self.store.set_cfg("last_group_at", self.now.isoformat(timespec="minutes"))
            try:
                ranker.apply_groups(self.store, self.gemini.group(fresh))
            except (GeminiError, LimitReached) as e:
                log.info("grouping skipped: %s", e)
        log.info("fetch: %d items, %d new stories", len(items), len(new))
        return new

    def auto(self) -> bool:
        """Auto mode finds and drafts news on the schedule. Manual mode (default) waits for /run."""
        return self.store.cfg("auto") == "yes"

    def step_draft(self, max_new: int = 1, manual: bool = False) -> list[dict]:
        if self.store.cfg("paused") == "yes" and not manual:
            return []
        made = []
        while len(made) < max_new and (manual or scheduler.waiting_drafts(self.store) < MAX_WAITING_DRAFTS):
            if not scheduler.can_post_more(self.store, self.now):
                break
            top = ranker.ranked(self.store, self.now, limit=5)
            if not top:
                break
            post = self.draft_story(top[0])
            if post:
                made.append(post)
            self.store.flush("Stories", "Posts", "Config")
        return made

    def step_token(self) -> None:
        """Once a day: is the Meta token still good? Warn a week before it expires, so posting never just stops."""
        from .meta import RENEW_HINT, token_health

        today = f"{self.now:%Y-%m-%d}"
        if self.store.cfg("last_token_check") == today or not self.s.meta_token:
            return
        self.store.set_cfg("last_token_check", today)
        self.usage.check("meta")
        r = http.request("GET", f"https://graph.facebook.com/{self.s.graph_version}/debug_token",
                         params={"input_token": self.s.meta_token, "access_token": self.s.meta_token},
                         timeout=30, retries=1)
        self.usage.add("meta")
        try:
            dd = (r.json() or {}).get("data") or {}
        except ValueError:
            return
        if not dd and r.status_code < 500:  # debug_token itself refused: the token is dead
            err = ((r.json() or {}).get("error") or {}).get("message", "")
            dd = {"is_valid": False, "error": {"message": err}}
        ok, detail = token_health(dd)
        if not ok:
            self.bot.send(f"🔑 Meta token problem: {detail}.\nInstagram/Facebook posting will fail until it's renewed.\n"
                          + RENEW_HINT)

    def step_expire(self) -> None:
        for p in scheduler.expire(self.store, self.now):
            log.info("expired #%s", p["id"])

    def step_post(self) -> None:
        post = scheduler.due_post(self.store, self.now)
        if post:
            self.publish(post)

    def settle_albums(self) -> None:
        """An album (several photos) is still arriving: wait for it in THIS run, then pick up the rest of
        its photos and post it. Never leave it for a later run, which may not come for hours at night."""
        from .own_media import album_wait_left

        left = album_wait_left(self)
        if left is None:
            return
        if left > 0:
            log.info("photo album arriving: waiting %.0fs for the rest of it", left)
            if not os.environ.get("OISE_NO_SLEEP"):
                time.sleep(min(left, 60) + 2)
        self.step_updates()  # pulls any photos that came in meanwhile, then posts complete albums
        if album_wait_left(self) is not None:  # clock skew etc.: post what we have rather than wait for hours
            from .own_media import finish_albums

            finish_albums(self, now=float("inf"))

    # ---------------------------------------------------------------- automatic checks (/auto on)
    def skip_unapproved_auto_draft(self) -> None:
        """The draft from the previous automatic check wasn't approved: skip it so it never posts."""
        pid = self.store.cfg("auto_pending")
        post = self.store.post(pid) if pid else None
        if post and post.get("state") == "drafted":
            post["state"] = "skipped"
            self.stamp(post)
            self.bot.send(f"⏭ #{post['id']} wasn't approved, so it was skipped.")
        self.store.set_cfg("auto_pending", "")

    def auto_draft(self, key: str) -> list[dict]:
        tries_key, _, n = self.store.cfg("auto_try").partition("#")
        tries = int(n) + 1 if tries_key == key and n.isdigit() else 1
        self.preview_note = (f"🕘 {key[-5:]} NEWS CHECK: tap ✅ Approve or 🚀 Post now to post this. "
                             f"Ignore it and it's skipped at the next check ({scheduler.next_auto_check(self.store, self.now)}).")
        made: list[dict] = []
        try:
            made = self.step_draft(manual=True)
        except LimitReached:
            raise
        except Exception as e:  # Gemini down etc.: tell, and try again next run (max 3 tries per check)
            self.report_error("news check", e)
        finally:
            self.preview_note = ""
        if made or tries >= 3:  # don't keep spending quota on a check that keeps failing
            self.store.set_cfg("auto_done", key)
        self.store.set_cfg("auto_try", f"{key}#{tries}")
        if made:
            self.store.set_cfg("auto_pending", made[0]["id"])
        elif tries < 3:
            self.bot.send(f"🕘 {key[-5:]} news check couldn't make a draft yet. I'll try again in 15 minutes.")
        else:
            self.bot.send(f"🕘 {key[-5:]} news check gave up after 3 tries. Send /run to try by hand.")
        return made

    def run(self) -> None:
        handled = 0
        auto_key: str | None = None

        def fetch():
            nonlocal auto_key  # decided after your Telegram messages are handled (e.g. /auto on, /pause)
            if self.store.cfg("paused") != "yes" and scheduler.can_post_more(self.store, self.now):
                auto_key = scheduler.auto_check_due(self.store, self.now)
            if auto_key:
                self.skip_unapproved_auto_draft()
            if self.force_fetch or auto_key:
                return self.step_fetch(True)
            log.info("no news check this run (manual mode, or not a check time)")
            return []

        def draft():
            if auto_key:  # a news check is due (also when you sent /run at that moment: one draft, not two)
                return self.auto_draft(auto_key)
            if self.force_fetch:  # /run: exactly one new draft
                return self.step_draft(manual=True)
            return []

        def telegram():
            n = self.step_updates()
            self.settle_albums()
            return n

        steps = (("telegram", telegram), ("token", self.step_token), ("fetch", fetch), ("draft", draft),
                 ("expire", self.step_expire), ("post", self.step_post))
        for name, fn in steps:
            try:
                out = fn()
                if name == "telegram":
                    handled = out or 0
                elif name == "fetch":
                    self.stats["new_stories"] = len(out or [])
                elif name == "draft":
                    self.stats["new_drafts"] = len(out or [])
            except LimitReached as e:
                log.warning("%s stopped: limit reached for %s", name, e)
            except Exception as e:
                self.report_error(name, e)
            finally:
                try:
                    self.store.flush()
                except Exception as e:
                    log.error("sheet flush failed: %s", e)
        if handled and self.store.cfg("bridge_url"):
            try:  # pick up anything you sent while this run was busy
                self.step_updates()
            except Exception as e:
                self.report_error("telegram", e)
        try:
            self.media.prune(self.store.rows("Posts"))
            self.media.sync(f"run {self.now:%Y-%m-%d %H:%M}")
        except Exception as e:
            self.report_error("media sync", e)
        self.store.flush()
        if self.report_run:
            st = self.stats
            ns, nd = st.get("new_stories", 0), st.get("new_drafts", 0)
            errs = st.get("errors", [])
            head = "✅ Run finished" if not errs else "⚠️ Run finished with problems"
            why = "".join(f"\n• {e}" for e in errs)
            self._notify_quiet(f"{head}: {ns} new {'story' if ns == 1 else 'stories'}, "
                               f"{nd} new {'draft' if nd == 1 else 'drafts'}.{why}\n"
                               f"Mode: {'🧪 dry run' if self.s.dry_run else '🔴 LIVE'}. /queue to see what's waiting.")
