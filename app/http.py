"""One place for outbound HTTP: retries with backoff, timeouts, and secret-free logging.

Tests replace `request` (or set `TRANSPORT`) so no real network is touched.
"""
from __future__ import annotations

import logging
import os
import re
import time
from typing import Any, Callable

import requests

log = logging.getLogger("http")

RETRY_STATUS = {429, 500, 502, 503, 504}
TRANSPORT: Callable[..., requests.Response] | None = None  # tests plug a fake in here
_session = requests.Session()
_session.headers["User-Agent"] = "oise-news-bot/1.0"


def _safe_url(url: str) -> str:
    """Drop query strings and anything that looks like a token from URLs before logging."""
    url = url.split("?", 1)[0]
    url = re.sub(r"/bot[^/]+/", "/bot***/", url)
    url = re.sub(r"/accounts/[0-9a-f]{32}/", "/accounts/***/", url)
    return url


def request(method: str, url: str, *, retries: int = 3, backoff: float = 2.0, timeout: float = 60,
            ok_statuses: tuple[int, ...] = (), **kw: Any) -> requests.Response:
    """Send a request, retrying network errors and 429/5xx. Returns the last response."""
    send = TRANSPORT or _session.request
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = send(method, url, timeout=timeout, **kw)
        except requests.RequestException as e:  # network trouble
            last_exc = e
            log.warning("%s %s failed (%s), attempt %d", method, _safe_url(url), type(e).__name__, attempt + 1)
        else:
            if resp.status_code not in RETRY_STATUS or resp.status_code in ok_statuses or attempt == retries:
                if resp.status_code >= 400:
                    log.warning("%s %s -> %s", method, _safe_url(url), resp.status_code)
                return resp
            log.warning("%s %s -> %s, retrying", method, _safe_url(url), resp.status_code)
            ra = resp.headers.get("Retry-After") if hasattr(resp, "headers") else None
            if ra and ra.isdigit():
                time.sleep(min(int(ra), 30))
                continue
        if attempt < retries:
            time.sleep(backoff * (2 ** attempt) if not os.environ.get("OISE_NO_SLEEP") else 0)
    assert last_exc is not None
    raise last_exc


EXTRA_SECRETS: set[str] = set()  # tokens fetched at runtime (e.g. the Facebook Page token)


class RedactFilter(logging.Filter):
    """Masks the value of every secret env var in log output."""

    NAMES = ("TELEGRAM_BOT_TOKEN", "CF_API_TOKEN", "GEMINI_API_KEY", "META_PAGE_TOKEN", "GITHUB_TOKEN",
             "CF_ACCOUNT_ID")

    def __init__(self) -> None:
        super().__init__()
        self.secrets = [v for n in self.NAMES if (v := os.environ.get(n)) and len(v) > 6]

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        for s in [*self.secrets, *EXTRA_SECRETS]:
            if s in msg:
                msg = msg.replace(s, "***")
        record.msg, record.args = msg, ()
        return True


def setup_logging(level: int = logging.INFO) -> None:
    root = logging.getLogger()
    if root.handlers:
        return
    h = logging.StreamHandler()
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%H:%M:%S"))
    h.addFilter(RedactFilter())
    root.addHandler(h)
    root.setLevel(level)
