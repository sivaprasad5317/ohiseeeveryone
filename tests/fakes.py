"""A fake internet for tests and the mocked dry run. No real network is touched."""
from __future__ import annotations

import base64
import io
import json
import re
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

from PIL import Image

from app.composer.placeholder import stage


class FakeResponse:
    def __init__(self, status=200, body=None, content=b"", headers=None):
        self.status_code = status
        if body is not None:
            content = json.dumps(body).encode()
        self.content = content
        self.headers = headers or {}

    @property
    def text(self):
        return self.content.decode("utf-8", "replace")

    def json(self):
        return json.loads(self.content or b"{}")

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests

            raise requests.HTTPError(f"HTTP {self.status_code}")

    def close(self):
        pass


def rss(items: list[tuple[str, str, str]], hours_ago: float = 1) -> bytes:
    """items: (title, link, outlet)."""
    when = format_datetime(datetime.now(timezone.utc) - timedelta(hours=hours_ago))
    body = "".join(
        f"<item><title>{t} - {o}</title><link>{l}</link><pubDate>{when}</pubDate>"
        f"<description>{t}. More details inside.</description><source url='https://x'>{o}</source></item>"
        for t, l, o in items)
    return f"<?xml version='1.0'?><rss version='2.0'><channel><title>t</title>{body}</channel></rss>".encode()


def good_draft(**over) -> dict:
    d = {
        "category": "BOLLYWOOD", "status": "confirmed", "template": "boxoffice", "theme": "maroon_gold",
        "kicker": "Shraddha Kapoor's new film", "title": "Nritya", "stat_value": "₹5.5–6.15 CR",
        "stat_label": "India Net", "ribbon_text": "Day 1 • Early trade estimates", "headline": None,
        "slides": ["The period drama opened to packed shows.", "Trade expects a strong weekend."],
        "instagram_caption": "Nritya is dancing at the box office! 💃\nDay 1 looks strong.\nWill it cross ₹20 CR?\n"
                             "Source: Hindustan Times\n" + " ".join(f"#tag{i}" for i in range(5)),
        "facebook_caption": "Nritya opened well on Day 1 with early estimates of ₹5.5–6.15 crore.\n"
                            "Source: Hindustan Times\n#Bollywood #BoxOffice",
        "image_prompt": "a classical dancer in a flowing red costume on a grand theatre stage with velvet drapes, "
                        "brass diyas and dhol drums, golden spotlight",
        "source_outlet": "Hindustan Times",
    }
    d.update(over)
    return d


def png_b64(w=1024, h=1280) -> str:
    buf = io.BytesIO()
    stage("maroon_gold", w // 4, h // 4).resize((w, h)).save(buf, "JPEG", quality=80)
    return base64.b64encode(buf.getvalue()).decode()


class FakeNet:
    """Routes requests by URL. Records every call in self.calls."""

    def __init__(self):
        self.calls: list[tuple[str, str, dict]] = []
        self.gemini_queue: list[dict | str] = []
        self.telegram_updates: list[dict] = []
        self.meta_fail: set[str] = set()   # e.g. {"ig"} to make IG publish fail
        self.rss_items = [
            ("Nritya box office day 1: Shraddha Kapoor film earns Rs 5.5-6.15 crore", "https://ht.example/1",
             "Hindustan Times"),
            ("Nritya Box Office Day 1: Shraddha Kapoor's film collects Rs 5.5-6.15 crore", "https://toi.example/2",
             "Times of India"),
            ("Raaka trailer to drop this Friday, makers confirm", "https://variety.example/3", "Variety"),
        ]
        self._img = None
        self._ids = 1000
        self.bridge_queue: list[dict] = []   # updates waiting in the bridge Worker
        self.bridge_acked: list[int] = []
        self.gemini_busy: set[str] = set()
        self.tg_file = b""
        self.token_debug = {"is_valid": True, "expires_at": 0, "scopes": []}                    # bytes Telegram returns for a file download   # model names that answer 503 "high demand"

    def _id(self):
        self._ids += 1
        return str(self._ids)

    def __call__(self, method, url, **kw):
        self.calls.append((method, url, kw))
        # ---- Telegram bridge Worker
        if url.startswith("https://bridge.example"):
            if url.endswith("/pull"):
                return FakeResponse(200, {"updates": list(self.bridge_queue)})
            if url.endswith("/ack"):
                ids = (kw.get("json") or {}).get("ids", [])
                self.bridge_acked += ids
                self.bridge_queue = [u for u in self.bridge_queue if u["update_id"] not in ids]
                return FakeResponse(200, {"ok": True})
        # ---- RSS + pages
        if "news.google.com" in url or url.endswith((".xml", "/feed/", ".cms", ".rss")):
            return FakeResponse(200, content=rss(self.rss_items))
        if "raw.githubusercontent.com" in url:
            return FakeResponse(200, content=b"jpeg")
        # ---- Gemini
        if "generativelanguage.googleapis.com" in url:
            if url.endswith("/models"):
                return FakeResponse(200, {"models": [
                    {"name": "models/gemini-flash-latest", "supportedGenerationMethods": ["generateContent"]},
                    {"name": "models/gemini-3.5-flash", "supportedGenerationMethods": ["generateContent"]}]})
            if any(f"/models/{m}:" in url for m in self.gemini_busy):
                return FakeResponse(503, {"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}})
            body = kw.get("json") or {}
            sys_text = json.dumps(body.get("systemInstruction", {}))
            if "Group news headlines" in sys_text:
                out = {"groups": []}
            elif "AI illustration model" in sys_text:
                out = {"image_prompt": "a red carpet at night with spotlights and golden confetti, elegant silhouettes"}
            else:
                out = self.gemini_queue.pop(0) if self.gemini_queue else good_draft()
            text = out if isinstance(out, str) else json.dumps(out)
            return FakeResponse(200, {"candidates": [{"content": {"parts": [{"text": text}]}}]})
        # ---- Cloudflare
        if "api.cloudflare.com" in url:
            if self._img is None:
                self._img = png_b64()
            return FakeResponse(200, {"result": {"image": self._img}, "success": True})
        # ---- Telegram
        if "api.telegram.org/file/bot" in url:
            return FakeResponse(200, content=self.tg_file)
        if "api.telegram.org" in url:
            m = url.rsplit("/", 1)[-1]
            if m == "getFile":
                return FakeResponse(200, {"ok": True, "result": {"file_path": "media/file_1"}})
            if m == "getUpdates":
                ups, self.telegram_updates = self.telegram_updates, []
                return FakeResponse(200, {"ok": True, "result": ups})
            if m == "sendMediaGroup":
                n = len(json.loads((kw.get("data") or {}).get("media", "[]")))
                return FakeResponse(200, {"ok": True, "result": [{"message_id": i} for i in range(n)]})
            return FakeResponse(200, {"ok": True, "result": {"message_id": 1}})
        # ---- Meta
        if "graph.facebook.com" in url:
            path = re.sub(r"^https://graph.facebook.com/v[\d.]+/", "", url)
            data = kw.get("data") or kw.get("params") or {}
            if path.startswith("debug_token"):
                return FakeResponse(200, {"data": self.token_debug})
            if data.get("fields") == "access_token":
                return FakeResponse(200, {"access_token": "PAGE-TOKEN", "id": "page"})
            if path.endswith("/photos") and data.get("published") == "false" and data.get("access_token") != "PAGE-TOKEN":
                return FakeResponse(400, {"error": {"message": "(#200) Unpublished posts must be posted to a page "
                                                               "as the page itself.", "code": 200}})
            if path.endswith("content_publishing_limit"):
                return FakeResponse(200, {"data": [{"quota_usage": 2, "config": {"quota_total": 25}}]})
            if path.endswith("/media") and method == "POST":
                return FakeResponse(200, {"id": "c" + self._id()})
            if path.endswith("/media_publish"):
                if "ig" in self.meta_fail:
                    return FakeResponse(400, {"error": {"message": "IG says no", "code": 9004}})
                return FakeResponse(200, {"id": "m" + self._id()})
            if path.startswith("c") and method == "GET":
                return FakeResponse(200, {"status_code": "FINISHED"})
            if path.startswith("m") and method == "GET":
                return FakeResponse(200, {"permalink": f"https://www.instagram.com/p/{path}/"})
            if path.endswith("/photos"):
                if "fb" in self.meta_fail:
                    return FakeResponse(400, {"error": {"message": "FB says no", "code": 200}})
                return FakeResponse(200, {"id": "p" + self._id(), "post_id": "page_" + self._id()})
            if path.endswith("/videos") and method == "POST":
                if "fb" in self.meta_fail:
                    return FakeResponse(400, {"error": {"message": "FB says no", "code": 200}})
                return FakeResponse(200, {"id": "v" + self._id()})
            if path.endswith("/feed"):
                if "fb" in self.meta_fail:
                    return FakeResponse(400, {"error": {"message": "FB says no", "code": 200}})
                return FakeResponse(200, {"id": "page_" + self._id()})
            if "business_discovery" in str(data.get("fields", "")):
                return FakeResponse(200, {"business_discovery": {"username": "x", "media": {"data": [
                    {"id": "9", "caption": "Big buzz: two stars spotted together at a Mumbai studio. More soon!",
                     "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000"),
                     "permalink": "https://www.instagram.com/p/abc/"}]}}})
            if method == "DELETE":
                return FakeResponse(200, {"success": True})
            return FakeResponse(200, {"id": "x"})
        return FakeResponse(404, content=b"not found")

    def count(self, pattern: str) -> int:
        return sum(1 for _, u, _ in self.calls if re.search(pattern, u))
