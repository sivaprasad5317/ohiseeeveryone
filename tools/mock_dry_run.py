"""Full dry run against a fake internet (no keys needed): two runs of the bot, with an approval in between.

    python tools/mock_dry_run.py
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
os.environ["OISE_NO_SLEEP"] = "1"

from app import http  # noqa: E402
from app.config import IST, Settings  # noqa: E402
from app.main import Pipeline  # noqa: E402
from app.sheets import JsonFileBackend, Store  # noqa: E402
from app.storage import Media  # noqa: E402
from app.telegram_bot import Bot  # noqa: E402
from fakes import FakeNet  # noqa: E402

OUT = ROOT / "samples" / "dry_run"


def show(net: FakeNet, since: int) -> None:
    for m, u, kw in net.calls[since:]:
        if "api.telegram.org" not in u:
            continue
        name = u.rsplit("/", 1)[-1]
        data = kw.get("data") or {}
        if name == "sendMessage":
            btns = json.loads(data.get("reply_markup", "{}")).get("inline_keyboard", [])
            print("\n📩 BOT:", data["text"][:700].replace("\n", "\n   "))
            if btns:
                print("   [" + "] [".join(b["text"] for row in btns for b in row) + "]")
        elif name in ("sendMediaGroup", "sendPhoto"):
            print(f"\n🖼  BOT sent an album of {len(kw.get('files') or {})} image(s)")


def make(net, settings, path, when):
    store = Store(JsonFileBackend(path))
    media = Media(settings, root=OUT)
    media.open()
    media.sha = "0000000mock"
    p = Pipeline(settings, store, Bot(settings.telegram_token, settings.telegram_chat_id, dry_run=True), media)
    p.now = when
    return p


def main() -> None:
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    net = FakeNet()
    http.TRANSPORT = net
    s = Settings(telegram_token="1:x", telegram_chat_id="42", cf_account_id="a" * 32, cf_api_token="t",
                 gemini_api_key="k", gemini_model="", meta_token="m", page_id="p", ig_user_id="i",
                 github_repo="owner/ohiseeeveryone", dry_run=True)
    state = OUT / "state.json"

    print("━━━━━━━━ RUN 1 · 08:45 IST: you send /run ━━━━━━━━")
    p = make(net, s, state, datetime(2026, 12, 6, 8, 45, tzinfo=IST))
    net.telegram_updates = [{"update_id": 1, "message": {"chat": {"id": 42}, "from": {"id": 42}, "text": "/run"}}]
    p.run()
    show(net, 0)
    post = p.store.rows("Posts")[0]

    print("\n━━━━━━━━ You tap ✅ Approve on Telegram ━━━━━━━━")
    mark = len(net.calls)
    net.telegram_updates = [{"update_id": 10, "callback_query": {"id": "c", "data": f"ap:{post['id']}",
                                                                  "from": {"id": 42},
                                                                  "message": {"message_id": 1, "chat": {"id": 42}}}}]
    print("\n━━━━━━━━ RUN 2 · 09:00 IST: slot opens ━━━━━━━━")
    p = make(net, s, state, datetime(2026, 12, 6, 9, 0, tzinfo=IST))
    p.run()
    show(net, mark)

    meta_calls = net.count("graph.facebook.com")
    print(f"\n✔ Meta API calls in dry run: {meta_calls} (must be 0)")
    print(f"✔ Sheet state saved to {state.relative_to(ROOT)}")
    imgs = sorted((OUT / ".media").glob("images/**/*.jpg"))
    print(f"✔ {len(imgs)} images rendered under {OUT.relative_to(ROOT)}/.media/images/")
    assert meta_calls == 0


if __name__ == "__main__":
    main()
