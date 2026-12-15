"""Your own photo or video, sent in Telegram, becomes a post: photo → single image, video → Reel.

You send the photo/video with a caption (a link and/or a few words). Gemini writes the Instagram and
Facebook captions from that text; your media is posted as-is (photos are only padded to a size Instagram
accepts). Only send media you own or have permission to use.
"""
from __future__ import annotations

import io
import json
import logging
import re
import time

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


def fit_for_instagram(data: bytes, ratio_to: float | None = None) -> bytes:
    """Keep the whole photo, padding with a blurred copy if it's taller than 4:5 or wider than 1.91:1.
    ratio_to (e.g. 4/5) pads every photo to exactly that shape: carousel slides must match."""
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
    if im.width > 1440:
        im = im.resize((1440, round(im.height * 1440 / im.width)), Image.LANCZOS)
    ratio = im.width / im.height
    if ratio_to:
        w, h = (round(im.height * ratio_to), im.height) if ratio < ratio_to else (im.width, round(im.width / ratio_to))
    elif ratio < IG_MIN_RATIO:      # too tall: make a 4:5 canvas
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


MARKER = re.compile(r"(?:^|\n)[ \t]*/(direct|asis|ig|fb)(?:@\w+)?\b[ \t]*", re.I)


def parse_exact(caption: str) -> tuple[str, str | None, str | None]:
    """Your caption, split per platform. Returns (mode, instagram_text, facebook_text); a None text means
    'don't post there'. mode is '' (not an exact post), 'direct' (post now) or 'asis' (show first).

      /direct text            → same text on both, now
      /ig text                → Instagram only, now
      /fb text                → Facebook only, now
      /ig text1  /fb text2    → each its own caption, now (each on its own line)
      /asis …                 → any of the above, but shown first with buttons
    """
    caption = caption or ""
    marks = list(MARKER.finditer(caption))
    if not marks or caption[:marks[0].start()].strip():  # must start with the command
        return "", None, None
    mode = "asis" if marks[0].group(1).lower() == "asis" else "direct"
    parts: dict[str, str] = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(caption)
        key = m.group(1).lower()
        text = caption[m.end():end].strip()
        key = "both" if key in ("direct", "asis") else key
        parts[key] = (parts.get(key, "") + "\n" + text).strip() if text else parts.get(key, "")
    both = parts.get("both", "")
    has_split = "ig" in parts or "fb" in parts
    ig = parts.get("ig") or (both if not has_split or "ig" not in parts and both else None)
    fb = parts.get("fb") or (both if not has_split or "fb" not in parts and both else None)
    return mode, (ig or None), (fb or None)


def handle_upload(p, msg: dict) -> None:
    from .commands import story_from_link

    media = media_in(msg)
    if not media:
        return
    what = "photo" if media["kind"] == "photo" else "video"
    mode, ig, fb = parse_exact(msg.get("caption") or "")
    if mode:
        return handle_exact(p, media, what, mode, ig, fb)
    mode, text = exact_mode(msg.get("caption") or "")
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


def handle_exact(p, media: dict, what: str, mode: str, ig: str | None, fb: str | None) -> None:
    """Your image/video and YOUR caption(s), unchanged: no Gemini, no AI image."""
    if not ig and not fb:
        p.bot.send(f"📎 Put your caption after the command, in the same message as the {what}. Examples:\n"
                   "/direct Raaka trailer is out now! 🎬 #Raaka  (both)\n"
                   "/ig Insta caption  (Instagram only)\n/fb Facebook caption  (Facebook only)\n"
                   "/ig Insta caption\n/fb Facebook caption  (different caption on each)")
        return
    if media["size"] > MAX_DOWNLOAD:
        p.bot.send(f"⚠️ That {what} is {media['size'] / 1e6:.0f} MB. Telegram only lets bots download up to 20 MB. "
                   "Send a shorter or compressed version.")
        return
    data = p.bot.download(media["file_id"])
    if media["kind"] == "photo":
        data = fit_for_instagram(data)
    p.draft_exact(media["kind"], data, media["file_id"], post_now=mode == "direct", ig=ig, fb=fb)


# ---------------------------------------------------------------- albums (several photos in one message)
ALBUM_WAIT_S = 45  # Telegram sends an album as separate messages; wait until they have all arrived
MAX_ALBUM = 10     # Instagram carousels take up to 10


def _albums(p) -> dict:
    try:
        return json.loads(p.store.cfg("albums") or "{}")
    except ValueError:
        return {}


def album_add(p, msg: dict) -> None:
    media = media_in(msg)
    albums = _albums(p)
    a = albums.setdefault(str(msg["media_group_id"]), {"items": [], "caption": "", "last": 0})
    if media["file_id"] not in [i["file_id"] for i in a["items"]]:
        a["items"].append({**media, "message_id": msg.get("message_id", 0)})
    if (msg.get("caption") or "").strip():
        a["caption"] = msg["caption"]
    a["last"] = max(a["last"], int(msg.get("date") or 0))
    p.store.set_cfg("albums", json.dumps(albums))


def album_wait_left(p, now: float | None = None) -> float | None:
    """Seconds until the youngest waiting album is complete; None if no album is waiting."""
    albums = _albums(p)
    if not albums:
        return None
    now = time.time() if now is None else now
    return max(0.0, max(ALBUM_WAIT_S - (now - a["last"]) for a in albums.values()))


def finish_albums(p, now: float | None = None) -> None:
    albums = _albums(p)
    if not albums:
        return
    now = time.time() if now is None else now
    for gid, a in list(albums.items()):
        if now - a["last"] < ALBUM_WAIT_S:
            continue  # more photos may still be on their way: the next run picks it up
        del albums[gid]
        p.store.set_cfg("albums", json.dumps(albums))  # saved first: a failure never loops
        post_album(p, a)
    p.store.set_cfg("albums", json.dumps(albums))


def post_album(p, a: dict) -> None:
    items = sorted(a["items"], key=lambda i: i.get("message_id", 0))
    photos = [i for i in items if i["kind"] == "photo"]
    if len(photos) < len(items):
        p.bot.send("ℹ️ Albums are posted as a photo carousel, so the video(s) in it were left out. "
                   "Send a video on its own to post it as a Reel.")
    if not photos:
        return
    if len(photos) > MAX_ALBUM:
        p.bot.send(f"ℹ️ Instagram carousels take up to {MAX_ALBUM} photos, so I used the first {MAX_ALBUM}.")
        photos = photos[:MAX_ALBUM]
    mode, ig, fb = parse_exact(a.get("caption") or "")
    text = "" if mode and not (ig or fb) else (ig or fb or "")
    if not mode:
        _, text = exact_mode(a.get("caption") or "")
    if not text:
        p.bot.send(f"📎 Got {len(photos)} photos but no caption. Send them again as one album with a caption on "
                   "one of them: /direct <caption> to post as is, or a link / a few words to get captions written.")
        return
    big = [i for i in photos if i["size"] > MAX_DOWNLOAD]
    if big:
        p.bot.send(f"⚠️ {len(big)} photo(s) are over 20 MB (Telegram's limit for bots). Send smaller versions.")
        return
    if not mode:
        p.bot.send(f"⏳ Writing captions for your {len(photos)} photos…")
    ratio = 4 / 5 if len(photos) > 1 else None
    data = [fit_for_instagram(p.bot.download(i["file_id"]), ratio) for i in photos]
    ids = ",".join(i["file_id"] for i in photos)
    if len(data) == 1:
        data = data[0]
    if mode:
        p.draft_exact("photo", data, ids, post_now=mode == "direct", ig=ig, fb=fb)
    else:
        from .commands import story_from_link

        p.draft_own(story_item(text, story_from_link), "photo", data, ids)
