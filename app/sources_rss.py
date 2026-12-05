"""RSS feeds: Google News searches plus major entertainment sites. The list lives in the Feeds tab."""
from __future__ import annotations

import calendar
import logging
import re
from datetime import datetime, timezone
from urllib.parse import quote_plus

import feedparser

from . import http
from .config import IST, now_ist

log = logging.getLogger("rss")


def gnews(q: str) -> str:
    return f"https://news.google.com/rss/search?q={quote_plus(q)}&hl=en-IN&gl=IN&ceid=IN:en"


# kind: "news" (established outlets) or "gossip" (can't confirm a story on its own)
DEFAULT_FEEDS: list[tuple[str, str, str]] = [
    (gnews("bollywood when:1d"), "Google News: Bollywood", "news"),
    (gnews("hollywood celebrity when:1d"), "Google News: Hollywood", "news"),
    (gnews("tollywood OR kollywood OR mollywood OR sandalwood when:1d"), "Google News: South cinema", "news"),
    (gnews('"box office collection" when:1d'), "Google News: Box office", "news"),
    (gnews("OTT release this week when:1d"), "Google News: OTT", "news"),
    ("https://www.hindustantimes.com/feeds/rss/entertainment/bollywood/rssfeed.xml", "Hindustan Times Bollywood", "news"),
    ("https://indianexpress.com/section/entertainment/bollywood/feed/", "Indian Express Bollywood", "news"),
    ("https://www.thehindu.com/entertainment/movies/feeder/default.rss", "The Hindu Movies", "news"),
    ("https://timesofindia.indiatimes.com/rssfeeds/1081479906.cms", "Times of India Entertainment", "news"),
    ("https://variety.com/feed/", "Variety", "news"),
    ("https://deadline.com/feed/", "Deadline", "news"),
    ("https://www.hollywoodreporter.com/feed/", "The Hollywood Reporter", "news"),
    ("https://www.koimoi.com/feed/", "Koimoi", "news"),
    ("https://www.pinkvilla.com/rss.xml", "Pinkvilla", "news"),
]


def ensure_default_feeds(store) -> None:
    if store.rows("Feeds"):
        return
    for url, name, kind in DEFAULT_FEEDS:
        store.rows("Feeds").append({"url": url, "name": name, "kind": kind, "enabled": "yes", "last_ok": "", "fails": 0})
    store.touch("Feeds")


def _when(entry) -> datetime | None:
    for key in ("published_parsed", "updated_parsed"):
        t = entry.get(key)
        if t:
            return datetime.fromtimestamp(calendar.timegm(t), tz=timezone.utc).astimezone(IST)
    return None


def _clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", text).strip()


def parse_feed(content: bytes, feed_name: str, kind: str) -> list[dict]:
    parsed = feedparser.parse(content)
    items = []
    for e in parsed.entries[:40]:
        title = _clean(e.get("title", ""))
        if not title:
            continue
        outlet = ""
        src = e.get("source")
        if src and src.get("title"):  # Google News gives the real outlet here
            outlet = src.get("title")
            title = re.sub(rf"\s+-\s+{re.escape(outlet)}\s*$", "", title)
        elif feed_name.startswith("Google News") and " - " in title:
            title, outlet = title.rsplit(" - ", 1)
        else:
            outlet = feed_name
        items.append({
            "title": title.strip(), "url": e.get("link", ""), "source": outlet.strip(), "source_type": "rss",
            "published": _when(e), "summary": _clean(e.get("summary", ""))[:600], "kind": kind,
        })
    return items


def fetch_all(store) -> list[dict]:
    ensure_default_feeds(store)
    out: list[dict] = []
    for f in store.rows("Feeds"):
        if str(f.get("enabled", "yes")).lower() not in ("yes", "true", "1"):
            continue
        try:
            r = http.request("GET", f["url"], timeout=25, retries=1)
            r.raise_for_status()
            items = parse_feed(r.content, f.get("name") or f["url"], f.get("kind") or "news")
            if not items:
                raise ValueError("no items")
            f["last_ok"] = now_ist().strftime("%Y-%m-%d %H:%M")
            f["fails"] = 0
            out.extend(items)
        except Exception as e:  # one bad feed never stops the run
            f["fails"] = int(f.get("fails") or 0) + 1
            log.warning("feed failed (%s): %s", f.get("name"), type(e).__name__)
        store.touch("Feeds")
    log.info("rss: %d items", len(out))
    return out
