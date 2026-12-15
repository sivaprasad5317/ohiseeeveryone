"""Environment settings, free-tier safety limits and Config-sheet defaults."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

IST = ZoneInfo("Asia/Kolkata")

# ---- hard limits that no setting can raise
HARD_CAP_POSTS_PER_DAY = 25
MAX_WAITING_DRAFTS = 3
IG_CHECK_EVERY_HOURS = 2

# ---- safe usage ceilings, well under the free quotas (counted per IST day)
SAFE_CF_NEURONS = 7000          # free: 10,000 / day
SAFE_GEMINI_CALLS = 150         # free tier daily request quota is higher; we stay far below
SAFE_META_CALLS = 600           # Graph API app rate limits are far higher for one Page
NEURONS_PER_IMAGE = {           # estimated neurons per 1024×1280 background
    "@cf/black-forest-labs/flux-2-klein-4b": 160,   # 6 output tiles × 26.05
    "@cf/black-forest-labs/flux-1-schnell": 100,    # 4 tiles × 4.8 + 8 steps × 9.6
    "@cf/black-forest-labs/flux-2-klein-9b": 1420,
}

CONFIG_DEFAULTS: dict[str, str] = {
    "telegram_update_offset": "0",
    "max_posts_per_day": "7",
    "post_slots": "09:00,11:00,13:00,15:00,17:30,19:30,21:30",
    "default_format": "carousel",
    "default_theme": "maroon_gold",
    "paused": "no",
    "stale_after_hours": "12",
    "counters_date": "",
    "cf_neurons_today": "0",
    "gemini_calls_today": "0",
    "meta_calls_today": "0",
    "alerts_today": "",
    "last_ig_check": "",
    "auto": "no",              # yes = check the news at auto_times and ask you to approve; no = only on /run
    "auto_times": "09:00,13:00,16:00,21:00",  # IST times for the automatic news check (with /auto on)
    "auto_done": "",           # last automatic check handled, e.g. "2026-12-07 13:00"
    "auto_pending": "",        # draft from the last automatic check, waiting for your approval
    "auto_try": "",            # retries of the current automatic check (if drafting fails)
    "last_token_check": "",    # daily Meta token health check (warns a week before expiry)
    "albums": "",              # photos of an album still arriving (posted together as one carousel)
    "gemini_good_model": "",   # backup Gemini model that worked today, when the main one is overloaded
    "stories_per_fetch": "1",  # how many new stories to save from each news check
}


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or default).strip()


@dataclass
class Settings:
    telegram_token: str = field(default_factory=lambda: _env("TELEGRAM_BOT_TOKEN"))
    telegram_chat_id: str = field(default_factory=lambda: _env("TELEGRAM_CHAT_ID"))
    cf_account_id: str = field(default_factory=lambda: _env("CF_ACCOUNT_ID"))
    cf_api_token: str = field(default_factory=lambda: _env("CF_API_TOKEN"))
    cf_image_model: str = field(default_factory=lambda: _env("CF_IMAGE_MODEL", "@cf/black-forest-labs/flux-2-klein-4b"))
    gemini_api_key: str = field(default_factory=lambda: _env("GEMINI_API_KEY"))
    gemini_model: str = field(default_factory=lambda: _env("GEMINI_MODEL"))
    google_sa_json: str = field(default_factory=lambda: _env("GOOGLE_SERVICE_ACCOUNT_JSON"))
    sheet_id: str = field(default_factory=lambda: _env("SHEET_ID"))
    meta_token: str = field(default_factory=lambda: _env("META_PAGE_TOKEN"))
    page_id: str = field(default_factory=lambda: _env("PAGE_ID"))
    ig_user_id: str = field(default_factory=lambda: _env("IG_USER_ID"))
    graph_version: str = field(default_factory=lambda: _env("GRAPH_API_VERSION", "v26.0"))
    github_repo: str = field(default_factory=lambda: _env("GITHUB_REPOSITORY"))
    media_branch: str = field(default_factory=lambda: _env("MEDIA_BRANCH", "media"))
    dry_run: bool = False

    def missing(self) -> list[str]:
        need = {
            "TELEGRAM_BOT_TOKEN": self.telegram_token, "TELEGRAM_CHAT_ID": self.telegram_chat_id,
            "CF_ACCOUNT_ID": self.cf_account_id, "CF_API_TOKEN": self.cf_api_token,
            "GEMINI_API_KEY": self.gemini_api_key, "GOOGLE_SERVICE_ACCOUNT_JSON": self.google_sa_json,
            "SHEET_ID": self.sheet_id, "META_PAGE_TOKEN": self.meta_token, "PAGE_ID": self.page_id,
        }  # IG_USER_ID is optional: it is read from the Page's linked Instagram account
        return [k for k, v in need.items() if not v]


def now_ist() -> datetime:
    return datetime.now(IST)
