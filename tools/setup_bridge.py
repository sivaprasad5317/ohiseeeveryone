"""Connect (or disconnect) instant Telegram control. Run by .github/workflows/telegram-setup.yml.

connect:    deploys bridge/worker.js to your Cloudflare account (Workers free plan), points the
            Telegram webhook at it and saves its URL in the Sheet's Config tab.
disconnect: removes the webhook; the bot goes back to checking Telegram every 15 minutes.
"""
from __future__ import annotations

import json
import os
import secrets
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import bridge, http  # noqa: E402
from app.config import Settings  # noqa: E402
from app.sheets import open_store  # noqa: E402

WORKER = "oise-telegram-bridge"
KV_TITLE = "oise-telegram-updates"
CF = "https://api.cloudflare.com/client/v4"


TIMER_CRONS = ["*/15 1-18 * * *"]  # UTC: 06:30 to 00:15 IST


def die(msg: str) -> None:
    print(f"❌ {msg}")
    tell(f"❌ Telegram bridge setup failed: {msg}")
    sys.exit(1)


def tell(text: str) -> None:
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if tok and chat:
        http.request("POST", f"https://api.telegram.org/bot{tok}/sendMessage", data={"chat_id": chat, "text": text}, retries=1)


def cf(method: str, path: str, token: str, **kw) -> dict:
    r = http.request(method, f"{CF}{path}", headers={"Authorization": f"Bearer {token}"}, timeout=60, retries=2, **kw)
    try:
        body = r.json()
    except ValueError:
        body = {"success": False, "errors": [{"message": f"HTTP {r.status_code}"}]}
    if not body.get("success"):
        msg = "; ".join(f"{e.get('code', '')} {e.get('message', '')}" for e in body.get("errors", []))
        raise RuntimeError(f"Cloudflare {method} {path.split('/')[-1]}: {msg or r.status_code}")
    return body.get("result") or {}


def tg(method: str, token: str, **data) -> dict:
    r = http.request("POST", f"https://api.telegram.org/bot{token}/{method}", data=data, retries=2)
    body = r.json()
    if not body.get("ok"):
        raise RuntimeError(f"Telegram {method}: {body.get('description')}")
    return body.get("result")


def connect() -> None:
    s = Settings()
    cf_token = os.environ.get("CF_WORKERS_TOKEN") or s.cf_api_token
    gh_token = os.environ.get("GH_DISPATCH_TOKEN", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    branch = os.environ.get("GITHUB_REF_NAME", "main")
    missing = [n for n, v in (("CF_ACCOUNT_ID", s.cf_account_id), ("CF_WORKERS_TOKEN", cf_token),
                              ("GH_DISPATCH_TOKEN", gh_token), ("TELEGRAM_BOT_TOKEN", s.telegram_token),
                              ("TELEGRAM_CHAT_ID", s.telegram_chat_id), ("GITHUB_REPOSITORY", repo)) if not v]
    if missing:
        die("missing secrets: " + ", ".join(missing))
    acct = s.cf_account_id

    # 1. GitHub token can see the repo
    r = http.request("GET", f"https://api.github.com/repos/{repo}", retries=1,
                     headers={"Authorization": f"Bearer {gh_token}", "Accept": "application/vnd.github+json"})
    if r.status_code != 200:
        die(f"GH_DISPATCH_TOKEN can't access {repo} (HTTP {r.status_code}). See SETUP.md step 9.")
    print("✅ GitHub token can see the repo")

    # 2. KV namespace for queued updates
    try:
        spaces = cf("GET", f"/accounts/{acct}/storage/kv/namespaces?per_page=100", cf_token)
        kv = next((n["id"] for n in spaces if n.get("title") == KV_TITLE), None)
        if not kv:
            kv = cf("POST", f"/accounts/{acct}/storage/kv/namespaces", cf_token, json={"title": KV_TITLE})["id"]
        print("✅ KV namespace ready")

        # 3. Upload the Worker (multipart: metadata + module)
        meta = {
            "main_module": "worker.js",
            "compatibility_date": "2025-09-01",
            "bindings": [
                {"type": "kv_namespace", "name": "UPDATES", "namespace_id": kv},
                {"type": "secret_text", "name": "TELEGRAM_BOT_TOKEN", "text": s.telegram_token},
                {"type": "secret_text", "name": "GH_TOKEN", "text": gh_token},
                {"type": "plain_text", "name": "GH_REPO", "text": repo},
                {"type": "plain_text", "name": "GH_BRANCH", "text": branch},
                {"type": "plain_text", "name": "OWNER_CHAT_ID", "text": s.telegram_chat_id},
            ],
        }
        code = (ROOT / "bridge" / "worker.js").read_text()
        cf("PUT", f"/accounts/{acct}/workers/scripts/{WORKER}", cf_token, files={
            "metadata": (None, json.dumps(meta), "application/json"),
            "worker.js": ("worker.js", code, "application/javascript+module"),
        })
        print("✅ Worker uploaded")
        # 3b. Reliable timer: every 15 min from 06:30 to 00:15 IST (GitHub's own schedule often runs hours late)
        try:
            cf("PUT", f"/accounts/{acct}/workers/scripts/{WORKER}/schedules", cf_token,
               json=[{"cron": c} for c in TIMER_CRONS])
            print("✅ 15-minute timer set on Cloudflare")
        except RuntimeError as e:
            print(f"⚠️ Couldn't set the Cloudflare timer ({e}); the GitHub schedule is used instead")

        # 4. workers.dev address
        try:
            sub = cf("GET", f"/accounts/{acct}/workers/subdomain", cf_token).get("subdomain")
        except RuntimeError:
            sub = None
        if not sub:
            sub = cf("PUT", f"/accounts/{acct}/workers/subdomain", cf_token,
                     json={"subdomain": f"oise-{secrets.token_hex(3)}"})["subdomain"]
        cf("POST", f"/accounts/{acct}/workers/scripts/{WORKER}/subdomain", cf_token, json={"enabled": True})
    except RuntimeError as e:
        die(f"{e}. Is CF_WORKERS_TOKEN from the 'Edit Cloudflare Workers' template?")
    url = f"https://{WORKER}.{sub}.workers.dev"
    print(f"✅ Worker address: {url}")

    # 5. Wait until it answers (new workers.dev names can take a minute)
    for _ in range(18):
        try:
            if http.request("GET", url, retries=0, timeout=15).status_code == 200:
                break
        except Exception:
            pass
        time.sleep(10)
    else:
        die(f"the Worker at {url} didn't answer within 3 minutes. Run this setup again in a few minutes.")
    print("✅ Worker answers")

    # 6. Confirm updates already handled by polling, then switch Telegram to the webhook
    store = open_store(s)
    offset = store.cfg_int("telegram_update_offset", 0)
    try:
        tg("getUpdates", s.telegram_token, offset=offset, timeout=0)
    except RuntimeError:
        pass
    last = None
    for _ in range(5):
        try:
            tg("setWebhook", s.telegram_token, url=f"{url}/telegram", secret_token=bridge.webhook_secret(s.telegram_token),
               allowed_updates=json.dumps(["message", "callback_query"]), drop_pending_updates="false")
            break
        except RuntimeError as e:
            last = e
            time.sleep(20)
    else:
        die(f"Telegram wouldn't accept the webhook: {last}")
    print("✅ Telegram webhook set")

    # 7. Remember the bridge in the Sheet
    store.set_cfg("bridge_url", url)
    store.flush()
    print("✅ Saved in the Sheet (Config → bridge_url)")
    tell("🔗 Instant Telegram control is ON.\nEvery message or button tap now starts the bot straight away "
         "(replies in about a minute). Try /status or /help.")


def disconnect() -> None:
    s = Settings()
    tg("deleteWebhook", s.telegram_token, drop_pending_updates="false")
    store = open_store(s)
    store.set_cfg("bridge_url", "")
    store.flush()
    print("✅ Webhook removed; back to checking every 15 minutes")
    tell("🔌 Instant Telegram control is OFF. The bot checks Telegram every 15 minutes again.")


if __name__ == "__main__":
    http.setup_logging()
    {"connect": connect, "disconnect": disconnect}[sys.argv[1] if len(sys.argv) > 1 else "connect"]()
