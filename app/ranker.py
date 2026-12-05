"""Merge new items into Stories, dedupe similar ones, and rank."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timedelta

from rapidfuzz import fuzz

from . import safety
from .config import IST, now_ist

STOP = set("a an the of in on at to for and or is are was were be with by from as its it this that his her "
           "their after amid over new latest watch video photos pics viral".split())
SIMILAR = 82  # token_set_ratio threshold for "same story"

CATEGORY_WORDS = [
    ("OTT", r"\b(netflix|prime video|jiohotstar|hotstar|zee5|sonyliv|ott|streaming|web series)\b"),
    ("MUSIC", r"\b(song|album|single|concert|tour|singer|rapper|grammy|music video|playlist)\b"),
    ("EVENT", r"\b(awards?|wedding|reception|party|red carpet|gala|met gala|festival|cannes|iifa|filmfare)\b"),
    ("SOUTH", r"\b(tollywood|kollywood|mollywood|sandalwood|telugu|tamil|malayalam|kannada)\b"),
    ("HOLLYWOOD", r"\b(hollywood|marvel|dc studios|oscars?|disney|warner|universal|pixar|emmys?)\b"),
]


def normalise_title(t: str) -> str:
    t = (t or "").lower()
    t = re.sub(r"\s[-|–]\s[^-|–]+$", "", t)  # trailing " - Outlet"
    t = re.sub(r"[^a-z0-9₹ ]+", " ", t)
    words = [w for w in t.split() if w not in STOP]
    return " ".join(words)


def guess_category(text: str) -> str:
    low = (text or "").lower()
    for cat, rx in CATEGORY_WORDS:
        if re.search(rx, low):
            return cat
    return "BOLLYWOOD"


def story_id(title: str) -> str:
    return "s" + hashlib.sha1(normalise_title(title).encode()).hexdigest()[:8]


def _parse(ts: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(ts)
        return dt if dt.tzinfo else dt.replace(tzinfo=IST)
    except (TypeError, ValueError):
        return None


def _outlets(s: dict) -> list[str]:
    return [o for o in str(s.get("outlets", "")).split(" | ") if o]


_MARKERS = re.compile(r"\b(day|week|weekend|part|season|episode|chapter|ep)\s*(\d+)\b")


def _markers(t: str) -> set[str]:
    return {f"{a}{b}" for a, b in _MARKERS.findall(t.lower())}


def find_similar(stories: list[dict], title: str) -> dict | None:
    n = normalise_title(title)
    mk = _markers(title)
    best, best_score = None, 0.0
    for s in stories:
        other = _markers(s["title"])
        if mk and other and mk != other:  # "Day 1" and "Day 2" collections are different stories
            continue
        sc = fuzz.token_set_ratio(n, normalise_title(s["title"]))
        if sc > best_score:
            best, best_score = s, sc
    return best if best_score >= SIMILAR else None


def merge_items(store, items: list[dict], now: datetime | None = None, max_age_h: int = 36,
                limit: int | None = None) -> list[dict]:
    """Add items to the Stories tab, merging duplicates. Returns new stories.

    limit: save only the best `limit` new stories (others are dropped and may come back next check)."""
    now = now or now_ist()
    stories = store.rows("Stories")
    new: list[dict] = []
    for it in items:
        pub = it.get("published") or now
        if it.get("source_type") != "me" and now - pub > timedelta(hours=max_age_h):
            continue
        match = find_similar(stories + new, it["title"])
        if match:
            outs = _outlets(match)
            if it["source"] and it["source"] not in outs:
                outs.append(it["source"])
                match["outlets"] = " | ".join(outs)
                match["n_sources"] = len(outs)
                if match.get("status") != "confirmed":
                    match["status"] = safety.story_status(outs)
                if len(it.get("summary", "")) > len(str(match.get("summary", ""))):
                    match["summary"] = it.get("summary", "")
            if it.get("source_type") == "me":
                match["source_type"] = "me"
            continue
        outs = [it["source"]] if it.get("source") else []
        status = "rumour" if it.get("kind") == "gossip" else safety.story_status(outs + [it.get("url", "")])
        s = {
            "id": story_id(it["title"]), "title": it["title"], "url": it.get("url", ""), "source": it.get("source", ""),
            "source_type": it.get("source_type", "rss"),
            "category": guess_category(it["title"] + " " + it.get("summary", "")), "status": status,
            "found_at": pub.astimezone(IST).isoformat(timespec="minutes"), "score": 0, "used": "",
            "n_sources": len(outs), "outlets": " | ".join(outs), "summary": it.get("summary", ""),
        }
        if store.story(s["id"]) or any(n["id"] == s["id"] for n in new):
            continue
        new.append(s)
    if limit is not None:
        new = sorted(new, key=lambda s: score(s, now), reverse=True)[:max(0, limit)]
    stories.extend(new)
    # forget stories older than 7 days
    keep = [s for s in stories if (_parse(s.get("found_at", "")) or now) > now - timedelta(days=7)]
    store.tables["Stories"] = keep
    store.touch("Stories")
    return new


def apply_groups(store, groups: list[list[str]]) -> int:
    """Merge stories Gemini said are the same event. groups = lists of story ids."""
    merged = 0
    for g in groups:
        rows = [store.story(i) for i in g]
        rows = [r for r in rows if r]
        if len(rows) < 2:
            continue
        keep = max(rows, key=lambda r: int(r.get("n_sources") or 0))
        outs = []
        for r in rows:
            for o in _outlets(r):
                if o not in outs:
                    outs.append(o)
        keep["outlets"] = " | ".join(outs)
        keep["n_sources"] = len(outs)
        keep["status"] = "confirmed" if any(r.get("status") == "confirmed" for r in rows) else safety.story_status(outs)
        if any(r.get("source_type") == "me" for r in rows):
            keep["source_type"] = "me"
        drop = {r["id"] for r in rows if r is not keep}
        store.tables["Stories"] = [s for s in store.rows("Stories") if s["id"] not in drop]
        merged += len(drop)
    if merged:
        store.touch("Stories")
    return merged


def score(s: dict, now: datetime | None = None) -> float:
    now = now or now_ist()
    found = _parse(s.get("found_at", "")) or now
    age_h = max(0.0, (now - found).total_seconds() / 3600)
    mine = s.get("source_type") == "me"
    if age_h > 24 and not mine:
        return 0.0
    fresh = max(0.0, 1 - age_h / 24) * 50
    sources = min(int(s.get("n_sources") or 1), 5) * 12
    return round(fresh + sources + (100 if mine else 0) + (8 if s.get("status") == "confirmed" else 0), 1)


def ranked(store, now: datetime | None = None, limit: int = 5) -> list[dict]:
    rows = [s for s in store.rows("Stories") if not s.get("used")]
    for s in rows:
        s["score"] = score(s, now)
    store.touch("Stories")
    rows = [s for s in rows if s["score"] > 0]
    return sorted(rows, key=lambda s: s["score"], reverse=True)[:limit]
