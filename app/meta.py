"""Facebook Page + Instagram publishing through the official Graph API."""
from __future__ import annotations

import logging
import os
import time

from . import http

log = logging.getLogger("meta")


class MetaError(RuntimeError):
    pass


def linked_ig_id(settings) -> str:
    """The Instagram Business account the Facebook Page is actually linked to ('' if none/unknown)."""
    try:
        r = http.request("GET", f"https://graph.facebook.com/{settings.graph_version}/{settings.page_id}",
                         params={"fields": "instagram_business_account", "access_token": settings.meta_token},
                         timeout=30, retries=1)
        body = r.json() or {}
        if "error" in body:
            err = body["error"]
            log.warning("Facebook wouldn't say which Instagram account the Page uses: %s (code %s)",
                        str(err.get("message", ""))[:200], err.get("code"))
        return str((body.get("instagram_business_account") or {}).get("id", ""))
    except Exception as e:
        log.warning("Instagram account lookup failed: %s", type(e).__name__)
        return ""


RENEW_HINT = ("Renew it: Graph API Explorer → new user token → Access Token Debugger → Extend → "
              "GET me/accounts → copy your Page's access_token → GitHub secret META_PAGE_TOKEN (SETUP.md step 6).")


def token_health(dd: dict, now: float | None = None, warn_days: int = 7) -> tuple[bool, str]:
    """(ok, text) from a debug_token 'data' block. ok=False if invalid or expiring within warn_days."""
    import datetime as _dt

    now = time.time() if now is None else now
    if not dd.get("is_valid"):
        msg = str((dd.get("error") or {}).get("message") or "not valid")
        return False, f"{msg[:160]}"
    parts, ok = [], True
    for key, what in (("expires_at", "expires"), ("data_access_expires_at", "data access expires")):
        ts = int(dd.get(key) or 0)
        if not ts:
            if key == "expires_at":
                parts.append("never expires")
            continue
        days = (ts - now) / 86400
        when = _dt.datetime.fromtimestamp(ts, _dt.timezone.utc).strftime("%d %b %Y")
        parts.append(f"{what} {when} ({days:.0f} days)")
        if days < warn_days:
            ok = False
    return ok, ", ".join(parts)


def page_token_for(settings) -> str:
    """The Page's own access token, fetched with META_PAGE_TOKEN ('' if Facebook won't give one)."""
    try:
        r = http.request("GET", f"https://graph.facebook.com/{settings.graph_version}/{settings.page_id}",
                         params={"fields": "access_token", "access_token": settings.meta_token},
                         timeout=30, retries=1)
        tok = str((r.json() or {}).get("access_token") or "")
    except Exception:
        return ""
    if tok:
        _register_secret(tok)
    return tok


def _register_secret(value: str) -> None:
    """Make sure a token we fetched at runtime is masked in logs too."""
    http.EXTRA_SECRETS.add(value)
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::add-mask::{value}", flush=True)  # hide it in the GitHub log too


def resolve_ig_user_id(settings) -> str:
    """Use the Page's linked Instagram account. If IG_USER_ID disagrees (a common setup slip), the Page wins."""
    if getattr(settings, "_ig_checked", False):  # one Meta call per run at most, and only when needed
        return settings.ig_user_id
    linked = linked_ig_id(settings)
    settings._ig_checked = bool(linked)
    if linked and linked != settings.ig_user_id:
        log.warning("IG_USER_ID secret doesn't match the Instagram account linked to the Page; using the linked one (%s)", linked)
        settings.ig_user_id = linked
    return settings.ig_user_id


class Meta:
    def __init__(self, settings, usage) -> None:
        self.s = settings
        self.usage = usage
        self.base = f"https://graph.facebook.com/{settings.graph_version}"
        self.poll_wait = 0 if os.environ.get("OISE_NO_SLEEP") else 5
        self._page_token: str | None = None

    def page_token(self) -> str:
        """Facebook posts must be made with the Page's own token. If META_PAGE_TOKEN is a personal (user)
        token, ask Facebook for the Page's token with it. Falls back to META_PAGE_TOKEN as given."""
        if self._page_token is None:
            self._page_token = page_token_for(self.s) or self.s.meta_token
        return self._page_token

    def _req(self, method: str, path: str, _token: str | None = None, **params) -> dict:
        self.usage.check("meta")
        params["access_token"] = _token or self.s.meta_token
        if method == "GET":
            r = http.request("GET", f"{self.base}/{path}", params=params, timeout=60)
        else:
            r = http.request(method, f"{self.base}/{path}", data=params, timeout=120)
        self.usage.add("meta")
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code >= 400 or "error" in data:
            err = data.get("error") or {}
            log.warning("Meta said: %s (code %s, subcode %s)", str(err.get("message", ""))[:300],
                        err.get("code"), err.get("error_subcode"))
            raise MetaError(f"{err.get('message', f'HTTP {r.status_code}')} (code {err.get('code', '?')})")
        return data

    # ---- Instagram
    def ig_quota_left(self) -> int:
        d = self._req("GET", f"{resolve_ig_user_id(self.s)}/content_publishing_limit", fields="quota_usage,config")
        row = (d.get("data") or [{}])[0]
        total = int((row.get("config") or {}).get("quota_total") or 25)
        return total - int(row.get("quota_usage") or 0)

    def _wait_finished(self, container_id: str, tries: int = 24) -> None:
        for _ in range(tries):
            d = self._req("GET", container_id, fields="status_code,status")
            st = d.get("status_code")
            if st == "FINISHED":
                return
            if st in ("ERROR", "EXPIRED"):
                raise MetaError(f"Instagram container {st}: {str(d.get('status', ''))[:200]}")
            time.sleep(self.poll_wait)
        raise MetaError("Instagram container not ready in time")

    def ig_publish(self, urls: list[str], caption: str, on_container=None) -> tuple[str, str]:
        """Returns (media_id, permalink)."""
        uid = resolve_ig_user_id(self.s)
        if len(urls) == 1:
            cid = self._req("POST", f"{uid}/media", image_url=urls[0], caption=caption)["id"]
        else:
            children = []
            for u in urls[:10]:
                children.append(self._req("POST", f"{uid}/media", image_url=u, is_carousel_item="true")["id"])
            for c in children:
                self._wait_finished(c)
            cid = self._req("POST", f"{uid}/media", media_type="CAROUSEL", children=",".join(children),
                            caption=caption)["id"]
        if on_container:
            on_container(cid)
        self._wait_finished(cid)
        media_id = self._req("POST", f"{uid}/media_publish", creation_id=cid)["id"]
        link = self._req("GET", media_id, fields="permalink").get("permalink", "")
        return media_id, link

    def ig_publish_reel(self, video_url: str, caption: str) -> tuple[str, str]:
        """Post a video as a Reel (also shown in the feed). Instagram processes it first: up to ~10 min."""
        uid = resolve_ig_user_id(self.s)
        cid = self._req("POST", f"{uid}/media", media_type="REELS", video_url=video_url, caption=caption,
                        share_to_feed="true")["id"]
        self._wait_finished(cid, tries=120)
        media_id = self._req("POST", f"{uid}/media_publish", creation_id=cid)["id"]
        link = self._req("GET", media_id, fields="permalink").get("permalink", "")
        return media_id, link

    # ---- Facebook
    def fb_publish(self, urls: list[str], caption: str) -> tuple[str, str]:
        """Returns (post_id, url)."""
        pid = self.s.page_id
        tok = self.page_token()
        if len(urls) == 1:
            d = self._req("POST", f"{pid}/photos", _token=tok, url=urls[0], caption=caption, published="true")
            post_id = d.get("post_id") or d["id"]
        else:
            media = []
            for u in urls[:10]:
                ph = self._req("POST", f"{pid}/photos", _token=tok, url=u, published="false")
                media.append({"media_fbid": ph["id"]})
            params = {"message": caption}
            for i, m in enumerate(media):
                params[f"attached_media[{i}]"] = f'{{"media_fbid":"{m["media_fbid"]}"}}'
            post_id = self._req("POST", f"{pid}/feed", _token=tok, **params)["id"]
        return post_id, f"https://www.facebook.com/{post_id}"

    def fb_publish_video(self, video_url: str, caption: str) -> tuple[str, str]:
        """Post a video to the Page (Facebook fetches it from the URL)."""
        pid = self.s.page_id
        vid = self._req("POST", f"{pid}/videos", _token=self.page_token(), file_url=video_url, description=caption)["id"]
        return vid, f"https://www.facebook.com/{pid}/videos/{vid}"

    def fb_delete(self, post_id: str) -> None:
        self._req("DELETE", post_id, _token=self.page_token())

    def ig_delete(self, media_id: str) -> None:
        """Meta announced an IG media delete endpoint (Dec 2025). If this account/version refuses it,
        the caller falls back to sending the permalink for manual deletion."""
        self._req("DELETE", media_id)
