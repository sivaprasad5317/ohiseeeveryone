import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
os.environ["OISE_NO_SLEEP"] = "1"
os.environ.pop("GITHUB_ACTIONS", None)
os.environ.pop("OISE_PUSH_MEDIA", None)

from app import http  # noqa: E402
from fakes import FakeNet  # noqa: E402


@pytest.fixture
def net(monkeypatch):
    fake = FakeNet()
    monkeypatch.setattr(http, "TRANSPORT", fake)
    return fake


@pytest.fixture
def settings():
    from app.config import Settings

    return Settings(
        telegram_token="123:TEST", telegram_chat_id="42", cf_account_id="a" * 32, cf_api_token="cf",
        gemini_api_key="g", gemini_model="", google_sa_json="{}", sheet_id="s", meta_token="m",
        page_id="page", ig_user_id="ig1", graph_version="v26.0", github_repo="owner/repo")


@pytest.fixture
def pipeline(net, settings, tmp_path):
    from app.main import Pipeline
    from app.sheets import MemoryBackend, Store
    from app.storage import Media
    from app.telegram_bot import Bot

    store = Store(MemoryBackend())
    media = Media(settings, root=tmp_path)
    media.open()
    media.sha = "abc123"
    return Pipeline(settings, store, Bot(settings.telegram_token, settings.telegram_chat_id), media)
