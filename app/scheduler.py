"""Posting slots, the rolling 24h limit, and draft expiry."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from . import config as C
from .config import IST


def parse_slots(text: str) -> list[tuple[int, int]]:
    """'09:00,17:30' -> [(9,0),(17,30)]; raises ValueError on bad input."""
    out = []
    for part in (text or "").split(","):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d{1,2}):(\d{2})", part)
        if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
            raise ValueError(f"bad slot '{part}', use HH:MM")
        out.append((int(m.group(1)), int(m.group(2))))
    if not out:
        raise ValueError("no slots given")
    return sorted(set(out))


def _ts(v) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(v))
        return dt if dt.tzinfo else dt.replace(tzinfo=IST)
    except (TypeError, ValueError):
        return None


def daily_limit(store) -> int:
    return max(1, min(store.cfg_int("max_posts_per_day", 7), C.HARD_CAP_POSTS_PER_DAY))


def posted_last_24h(posts: list[dict], now: datetime) -> int:
    return sum(1 for p in posts if p.get("state") == "posted" and (t := _ts(p.get("posted_at"))) and now - t < timedelta(hours=24))


def can_post_more(store, now: datetime) -> bool:
    n = posted_last_24h(store.rows("Posts"), now)
    return n < daily_limit(store) and n < C.HARD_CAP_POSTS_PER_DAY


def slot_times(store, day: datetime) -> list[datetime]:
    try:
        slots = parse_slots(store.cfg("post_slots"))
    except ValueError:
        slots = parse_slots(C.CONFIG_DEFAULTS["post_slots"])
    d = day.astimezone(IST)
    return [d.replace(hour=h, minute=m, second=0, microsecond=0) for h, m in slots]


def current_slot(store, now: datetime) -> datetime | None:
    """The latest slot that has started (today) and hasn't been used yet, if any."""
    started = [t for t in slot_times(store, now) if t <= now]
    if not started:
        return None
    slot = started[-1]
    if now - slot > timedelta(hours=3):  # don't post very late for a slot (e.g. bot was down)
        return None
    for p in store.rows("Posts"):
        t = _ts(p.get("posted_at"))
        if p.get("state") == "posted" and t and t >= slot:
            return None
    return slot


def next_slot(store, now: datetime) -> datetime:
    """When the next approved post will go out (for messages to the user)."""
    cur = current_slot(store, now)
    if cur is not None:
        return now
    for day in (now, now + timedelta(days=1)):
        for t in slot_times(store, day):
            if t > now:
                return t
    return now + timedelta(days=1)


def slot_label(store, now: datetime) -> str:
    """'now (21:30 slot)' or 'Tue 09:00 IST', for messages."""
    cur = current_slot(store, now)
    if cur is not None:
        return f"now ({cur:%H:%M} slot)"
    return f"{next_slot(store, now):%a %H:%M} IST"


def slot_soon(store, now: datetime, within_min: int = 90) -> bool:
    """True if a posting slot is open now or starts within `within_min` minutes."""
    return next_slot(store, now) - now <= timedelta(minutes=within_min)


def ready_posts(store) -> int:
    """Drafts waiting for you plus approved posts waiting for a slot."""
    return sum(1 for p in store.rows("Posts") if p.get("state") in ("drafted", "approved"))


def due_post(store, now: datetime) -> dict | None:
    """The approved post that should go out right now, or None."""
    if store.cfg("paused") == "yes" or not can_post_more(store, now) or current_slot(store, now) is None:
        return None
    approved = [p for p in store.rows("Posts") if p.get("state") == "approved"]
    approved.sort(key=lambda p: str(p.get("approved_at") or p.get("created_at")))
    return approved[0] if approved else None


def expire(store, now: datetime) -> list[dict]:
    """Drafts and unposted approvals older than stale_after_hours become 'expired'."""
    hours = max(1, store.cfg_int("stale_after_hours", 12))
    out = []
    for p in store.rows("Posts"):
        st = p.get("state")
        ref = _ts(p.get("created_at")) if st == "drafted" else _ts(p.get("approved_at") or p.get("created_at"))
        if st in ("drafted", "approved") and ref and now - ref > timedelta(hours=hours):
            p["state"] = "expired"
            p["updated_at"] = now.isoformat(timespec="minutes")
            out.append(p)
    if out:
        store.touch("Posts")
    return out


def waiting_drafts(store) -> int:
    return sum(1 for p in store.rows("Posts") if p.get("state") == "drafted")
