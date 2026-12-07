"""CLI: python -m app run | check | fetch | draft | render --sample | post --id N  [--dry-run] [--local FILE]"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys

from . import http
from .config import Settings

log = logging.getLogger("cli")


def build(args):
    from .main import Pipeline
    from .sheets import open_store
    from .storage import Media
    from .telegram_bot import Bot

    s = Settings(dry_run=args.dry_run)  # the Instagram id is checked later, only if something gets posted
    store = open_store(s, args.local)
    forced = args.dry_run
    s.dry_run = forced or not is_live(store)
    bot = Bot(s.telegram_token, s.telegram_chat_id, dry_run=s.dry_run)
    media = Media(s)  # the media branch is only downloaded when a card is drawn or posted
    p = Pipeline(s, store, bot, media)
    p.forced_dry = forced
    return p


def is_live(store) -> bool:
    """Live if you sent /live (Config mode=live). With no choice made yet, the LIVE repo variable decides."""
    mode = store.cfg("mode")
    if mode in ("live", "dry"):
        return mode == "live"
    return os.environ.get("LIVE", "").lower() == "true"


def cmd_check(args, notify: bool = True) -> int:
    """Test every key and connection. Posts nothing, spends no image or text quota."""
    ok, _ = run_checks(notify=notify)
    return 0 if ok else 1


def run_checks(notify: bool = True) -> tuple[bool, list[str]]:
    s = Settings()
    ok = True
    out: list[str] = []

    def line(good: bool, what: str, detail: str = "") -> None:
        nonlocal ok
        ok &= good
        text = f"{'✅' if good else '❌'} {what}{': ' + detail if detail else ''}"
        out.append(text)
        print(text)

    miss = s.missing()
    line(not miss, "secrets present", ", ".join(miss) if miss else "all required")
    try:
        r = http.request("GET", f"https://api.telegram.org/bot{s.telegram_token}/getMe", retries=1)
        line(r.json().get("ok", False), "Telegram bot", "@" + r.json().get("result", {}).get("username", "?"))
    except Exception as e:
        line(False, "Telegram bot", type(e).__name__)
    try:
        r = http.request("GET", "https://api.cloudflare.com/client/v4/user/tokens/verify",
                         headers={"Authorization": f"Bearer {s.cf_api_token}"}, retries=1)
        r2 = http.request("GET", f"https://api.cloudflare.com/client/v4/accounts/{s.cf_account_id}/ai/models/search",
                          headers={"Authorization": f"Bearer {s.cf_api_token}"}, params={"search": "flux"}, retries=1)
        names = [m.get("name") for m in (r2.json().get("result") or [])] if r2.status_code == 200 else []
        line(r.status_code == 200 and r2.status_code == 200, "Cloudflare token + account",
             f"{s.cf_image_model} {'available' if s.cf_image_model in names else 'NOT in model list'}" if names else f"HTTP {r.status_code}/{r2.status_code}")
    except Exception as e:
        line(False, "Cloudflare", type(e).__name__)
    try:
        from .gemini import Gemini
        from .sheets import MemoryBackend, Store
        from .usage import Usage

        g = Gemini(s, Usage(Store(MemoryBackend())))
        line(True, "Gemini key", f"model {g.model()}")
    except Exception as e:
        line(False, "Gemini", str(e)[:200])
    try:
        from .sheets import open_store

        st = open_store(s)
        st.flush()
        line(True, "Google Sheet", "tabs ready: " + ", ".join(st.tables))
    except Exception as e:
        line(False, "Google Sheet", f"{type(e).__name__}: {str(e)[:200]}")
    try:
        base = f"https://graph.facebook.com/{s.graph_version}"
        r = http.request("GET", f"{base}/{s.page_id}", params={"fields": "name,instagram_business_account",
                                                               "access_token": s.meta_token}, retries=1)
        d = r.json()
        ig = (d.get("instagram_business_account") or {}).get("id", "")
        line(r.status_code == 200, "Facebook Page", d.get("name") or (d.get("error") or {}).get("message", "")[:150])
        from .meta import page_token_for
        ptok = page_token_for(s)
        line(bool(ptok), "Facebook posting token",
             "using the Page's own token" if ptok else
             "couldn't get the Page's token: make META_PAGE_TOKEN the Page token from me/accounts (SETUP.md step 6)")
        if not ig:
            line(False, "Instagram linked", "the Page has no Instagram Business account linked (SETUP.md step 6a)")
        elif ig == s.ig_user_id:
            line(True, "Instagram linked", "IG_USER_ID matches")
        else:
            line(True, "Instagram linked", f"using the Page's account {ig}. Your IG_USER_ID secret "
                 f"({s.ig_user_id or 'empty'}) is different; set it to {ig} or delete it")
            s.ig_user_id = ig
        r = http.request("GET", f"{base}/{s.ig_user_id}/content_publishing_limit",
                         params={"fields": "quota_usage,config", "access_token": s.meta_token}, retries=1)
        line(r.status_code == 200, "Instagram publishing permission",
             "ok" if r.status_code == 200 else (r.json().get("error") or {}).get("message", "")[:150])
        r = http.request("GET", f"{base}/debug_token", params={"input_token": s.meta_token, "access_token": s.meta_token}, retries=1)
        dd = r.json().get("data", {})
        exp = dd.get("expires_at")
        line(bool(dd.get("is_valid")), "Meta token", "never expires" if exp == 0 else f"expires_at={exp}")
        scopes = set(dd.get("scopes") or [])
        need = {"pages_manage_posts", "pages_read_engagement", "instagram_basic", "instagram_content_publish",
                "instagram_manage_insights"}
        line(need <= scopes or not scopes, "Meta permissions", "missing: " + ", ".join(sorted(need - scopes)) if need - scopes and scopes else "ok")
    except Exception as e:
        line(False, "Meta", type(e).__name__)
    print("\nAll good! ✨" if ok else "\nSome checks failed. See README → Troubleshooting.")
    if notify and s.telegram_token and s.telegram_chat_id:
        try:
            from .telegram_bot import Bot

            Bot(s.telegram_token, s.telegram_chat_id).send(("✅ Setup check passed. " if ok else "❌ Setup check found problems. ")
                                                            + "See the GitHub Actions log for details.")
        except Exception:
            pass
    return ok, out


def main(argv=None) -> int:
    http.setup_logging()
    ap = argparse.ArgumentParser(prog="python -m app")
    ap.add_argument("command", choices=["run", "check", "fetch", "draft", "render", "post"])
    ap.add_argument("--dry-run", action="store_true", help="never post to Instagram/Facebook")
    ap.add_argument("--local", help="use a local JSON file instead of the Google Sheet")
    ap.add_argument("--sample", action="store_true", help="render: design samples")
    ap.add_argument("--bg", help="render: background image")
    ap.add_argument("--id", help="post: post id")
    ap.add_argument("--story", help="draft: story id")
    ap.add_argument("--topic", help="draft: free text topic")
    args = ap.parse_args(argv)

    if args.command == "check":
        return cmd_check(args)
    if args.command == "render":
        sys.argv = ["render_samples"] + (["--bg", args.bg] if args.bg else [])
        from tools import render_samples  # noqa: WPS433

        render_samples.main()
        return 0

    p = build(args)
    if args.command == "run":
        p.run()
    elif args.command == "fetch":
        p.step_fetch(force=True)
        from .ranker import ranked

        for s in ranked(p.store, p.now, limit=10):
            print(f"{s['score']:>6}  {s['status']:<9} {s['title'][:90]}  [{s.get('outlets')}]")
        p.store.flush()
    elif args.command == "draft":
        from . import commands

        if args.topic:
            commands.c_topic(p, args.topic.split(), args.topic)
        elif args.story:
            st = p.store.story(args.story)
            if st:
                p.draft_story(st, announce_block=True)
        else:
            p.step_fetch(force=True)
            p.step_draft()
        p.store.flush()
        p.media.sync("draft")
    elif args.command == "post":
        post = p.store.post(args.id)
        if not post:
            print("no such post")
            return 1
        p.publish(post, force=True)
        p.store.flush()
    print(json.dumps({"sent_to_telegram": len(p.bot.sent)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
