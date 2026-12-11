"""Your own photo or video, sent in Telegram, becomes a post: photo → single image, video → Reel.

You send the photo/video with a caption (a link and/or a few words). Gemini writes the Instagram and
Facebook captions from that text; your media is posted as-is (photos are only padded to a size Instagram
accepts). Only send media you own or have permission to use.
"""
from __future__ import annotations

import io
import logging
import re

from PIL import Image, ImageFilter, ImageOps

from .config import now_ist

log = logging.getLogger("own_media")

MAX_DOWNLOAD = 20 * 1024 * 1024  # Telegram bots can only download files up to 20 MB
IG_MIN_RATIO, IG_MAX_RATIO = 4 / 5, 1.91  # width / height Instagram accepts for feed photos


def media_in(msg: dict) -> dict | None:
    """{'kind': 'photo'|'video', 'file_id', 'size', 'mime'} for a message carrying a photo/video, else None."""
    if msg.get("photo"):
        ph = msg["photo"][-1]  # largest size
        return {"kind": "photo", "file_id": ph["file_id"], "size": int(ph.get("file_size") or 0), "mime": "image/jpeg"}
    if msg.get("video"):
        v = msg["video"]
        return {"kind": "video", "file_id": v["file_id"], "size": int(v.get("file_size") or 0),
                "mime": v.get("mime_type") or "video/mp4", "duration": int(v.get("duration") or 0)}
    doc = msg.get("document") or {}
    mime = doc.get("mime_type") or ""
    if mime.startswith(("image/", "video/")):
        return {"kind": "photo" if mime.startswith("image/") else "video", "file_id": doc["file_id"],
                "size": int(doc.get("file_size") or 0), "mime": mime}
    return None


def fit_for_instagram(data: bytes) -> bytes:
    """Keep the whole photo, padding with a blurred copy if it's taller than 4:5 or wider than 1.91:1."""
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    if im.width > 1440:
        im = im.resize((1440, round(im.height * 1440 / im.width)), Image.LANCZOS)
    ratio = im.width / im.height
    if ratio < IG_MIN_RATIO:      # too tall: make a 4:5 canvas
        w, h = round(im.height * IG_MIN_RATIO), im.height
    elif ratio > IG_MAX_RATIO:    # too wide
        w, h = im.width, round(im.width / IG_MAX_RATIO)
    else:
        w, h = im.size
    if (w, h) != im.size:
        bg = ImageOps.fit(im, (w, h)).filter(ImageFilter.GaussianBlur(40))
        bg = Image.blend(bg, Image.new("RGB", (w, h), (0, 0, 0)), 0.35)
        bg.paste(im, ((w - im.width) // 2, (h - im.height) // 2))
        im = bg
    out = io.BytesIO()
    im.save(out, "JPEG", quality=92)
    return out.getvalue()


def story_item(text: str, story_from_link) -> dict:
    """Turn your caption into a story for Gemini: a link is read like a pasted link, words are the topic."""
    url = re.search(r"https?://\S+", text)
    words = re.sub(r"https?://\S+", "", text).strip()
    if url:
        item = story_from_link(url.group(0))
        if words:
            item["summary"] = f"{words}\n{item.get('summary', '')}".strip()
            if not item.get("title") or item["title"] == url.group(0):
                item["title"] = words[:200]
        return item
    return {"title": words[:200], "url": "", "source": "", "source_type": "me", "published": now_ist(),
            "summary": words, "kind": "gossip"}


EXACT = re.compile(r"^/(direct|asis)(?:@\w+)?\b[ \t]*\n?", re.I)


def exact_mode(caption: str) -> tuple[str, str]:
    """'/direct …' → ('direct', caption) posts now as is; '/asis …' → ('asis', caption) drafts it as is.
    Anything else → ('', caption): captions are written for you (the normal way)."""
    m = EXACT.match(caption or "")
    if not m:
        return "", (caption or "").strip()
    return m.group(1).lower(), caption[m.end():].strip()


def handle_upload(p, msg: dict) -> None:
    from .commands import story_from_link

    media = media_in(msg)
    if not media:
        return
    what = "photo" if media["kind"] == "photo" else "video"
    mode, text = exact_mode(msg.get("caption") or "")
    if mode:
        return handle_exact(p, media, what, mode, text)
    if not text and msg.get("media_group_id"):
        return  # extra photos of an album: only the captioned one is used
    if not text:
        p.bot.send(f"📎 Got your {what}, but I need to know what it's about. Send it again with a caption: "
                   "a news link and/or a few words (e.g. 'Raaka trailer launch in Mumbai today').")
        return
    if media["size"] > MAX_DOWNLOAD:
        p.bot.send(f"⚠️ That {what} is {media['size'] / 1e6:.0f} MB. Telegram only lets bots download up to 20 MB. "
                   "Send a shorter or compressed version.")
        return
    p.bot.send(f"⏳ Writing captions for your {what}…")
    data = p.bot.download(media["file_id"])
    if media["kind"] == "photo":
        data = fit_for_instagram(data)
    p.draft_own(story_item(text, story_from_link), media["kind"], data, media["file_id"])


def handle_exact(p, media: dict, what: str, mode: str, caption: str) -> None:
    """Your image/video and YOUR caption, unchanged: no Gemini, no AI image."""
    if not caption:
        p.bot.send(f"📎 Put your caption after /{mode}, in the same message as the {what}. Example:\n"
                   f"/{mode} Raaka trailer is out now! 🎬 #Raaka #Bollywood")
        return
    if media["size"] > MAX_DOWNLOAD:
        p.bot.send(f"⚠️ That {what} is {media['size'] / 1e6:.0f} MB. Telegram only lets bots download up to 20 MB. "
                   "Send a shorter or compressed version.")
        return
    data = p.bot.download(media["file_id"])
    if media["kind"] == "photo":
        data = fit_for_instagram(data)
    p.draft_exact(media["kind"], data, media["file_id"], caption, post_now=mode == "direct")
