"""Instagram watchlist via the official Business Discovery endpoint (no scraping).

Posts found here are only story leads: we never reuse their images or captions.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from . import http
from .config import IG_CHECK_EVERY_HOURS, IST, now_ist

log = logging.getLogger("ig")


def _parse_time(s: str) -> datetime | None:
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S%z").astimezone(IST)
    except (TypeError, ValueError):
        return None


def due(store) -> bool:
    last = store.cfg("last_ig_check")
    if not last:
        return True
    try:
        t = datetime.fromisoformat(last)
    except ValueError:
        return True
    return now_ist() - t >= timedelta(hours=IG_CHECK_EVERY_HOURS)


def fetch_handle(settings, handle: str) -> list[dict]:
    handle = handle.lstrip("@").strip()
    fields = f"business_discovery.username({handle}){{username,media.limit(6){{id,caption,timestamp,permalink}}}}"
    from .meta import resolve_ig_user_id

    resolve_ig_user_id(settings)
    r = http.request("GET", f"https://graph.facebook.com/{settings.graph_version}/{settings.ig_user_id}",
                     params={"fields": fields, "access_token": settings.meta_token}, timeout=30, retries=1)
    data = r.json() if r.content else {}
    if r.status_code >= 400 or "error" in data:
        msg = (data.get("error") or {}).get("message", f"HTTP {r.status_code}")
        raise RuntimeError(f"@{handle}: {msg}")
    media = ((data.get("business_discovery") or {}).get("media") or {}).get("data", [])
    out = []
    for m in media:
        cap = " ".join((m.get("caption") or "").split())
        if not cap:
            continue
        first = cap.split(". ")[0].split("\n")[0][:140]
        out.append({
            "title": first, "url": m.get("permalink", ""), "source": f"@{handle}", "source_type": "ig",
            "published": _parse_time(m.get("timestamp", "")), "summary": cap[:600], "kind": "gossip",
            "post_id": m.get("id", ""),
        })
    return out


def fetch_watchlist(settings, store, usage) -> list[dict]:
    rows = store.rows("Watchlist")
    if not rows or not due(store):
        return []
    out: list[dict] = []
    for w in rows:
        try:
            usage.check("meta")
            items = fetch_handle(settings, w["handle"])
            usage.add("meta")
            w["last_checked"] = now_ist().strftime("%Y-%m-%d %H:%M")
            if items:
                w["last_post_id"] = items[0].get("post_id", "")
            out.extend(items)
        except Exception as e:
            log.warning("watchlist %s failed: %s", w.get("handle"), e)
            if type(e).__name__ == "LimitReached":
                break
    store.touch("Watchlist")
    store.set_cfg("last_ig_check", now_ist().isoformat(timespec="minutes"))
    log.info("ig: %d leads from %d pages", len(out), len(rows))
    return out
