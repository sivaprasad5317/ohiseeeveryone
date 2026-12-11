"""Card images live on the `media` branch of this public repo under images/YYYY/MM/<id>/.

The branch is rebuilt as ONE commit on every sync and old folders are pruned, so
the repo doesn't grow without limit. Meta gets immutable commit-pinned URLs:
https://raw.githubusercontent.com/<owner>/<repo>/<commit>/images/YYYY/MM/<id>/<file>.jpg
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image

from . import http
from .composer import save_jpeg
from .config import IST, now_ist

log = logging.getLogger("storage")
ROOT = Path(__file__).resolve().parents[1]
KEEP_POSTED_DAYS = 7
KEEP_UNUSED_DAYS = 2


def _git(*args: str, env: dict | None = None, check: bool = True, cwd: Path | None = None) -> subprocess.CompletedProcess:
    e = dict(os.environ, **(env or {}))
    r = subprocess.run(["git", *args], cwd=cwd or ROOT, env=e, capture_output=True, text=True)
    if check and r.returncode != 0:
        raise RuntimeError(f"git {args[0]} failed: {r.stderr.strip()[:300]}")
    return r


class Media:
    def __init__(self, settings, root: Path | None = None) -> None:
        self.s = settings
        self.root = root or ROOT
        self.dir = self.root / ".media"
        self.sha = ""
        self.changed = False
        self.opened = False
        self.push_enabled = os.environ.get("GITHUB_ACTIONS") == "true" or os.environ.get("OISE_PUSH_MEDIA") == "1"

    # ---- load the branch into .media/
    def ensure(self) -> None:
        if not self.opened:
            self.open()

    def open(self) -> None:
        self.opened = True
        self.dir.mkdir(exist_ok=True)
        if not self.push_enabled:
            return
        r = _git("fetch", "--depth", "1", "origin", f"+refs/heads/{self.s.media_branch}:refs/remotes/origin/media",
                 check=False)
        if r.returncode != 0:
            log.info("no media branch yet; it will be created")
            return
        env = self._env()
        _git("read-tree", "refs/remotes/origin/media", env=env, cwd=self.dir)
        _git("checkout-index", "-a", "-f", env=env, cwd=self.dir)
        self.sha = _git("rev-parse", "refs/remotes/origin/media").stdout.strip()

    def _env(self) -> dict:
        return {"GIT_INDEX_FILE": str(self.root / ".git" / "media-index"), "GIT_WORK_TREE": str(self.dir),
                "GIT_AUTHOR_NAME": "oise-bot", "GIT_AUTHOR_EMAIL": "oise-bot@users.noreply.github.com",
                "GIT_COMMITTER_NAME": "oise-bot", "GIT_COMMITTER_EMAIL": "oise-bot@users.noreply.github.com"}

    # ---- files
    def folder(self, post: dict) -> str:
        created = _parse(post.get("created_at")) or now_ist()
        return f"images/{created:%Y/%m}/{post['id']}"

    def save(self, post: dict, images: list[Image.Image], bg: Image.Image | None) -> list[str]:
        """Write rendered cards (and the background for re-renders). Returns repo-relative paths."""
        self.ensure()
        folder = self.folder(post)
        v = int(post.get("version") or 1)
        d = self.dir / folder
        d.mkdir(parents=True, exist_ok=True)
        for old in d.glob("v*_*.jpg"):  # previous renders are no longer needed
            old.unlink()
        paths = []
        for i, im in enumerate(images, 1):
            rel = f"{folder}/v{v}_{i}.jpg"
            save_jpeg(im, self.dir / rel, quality=88)
            paths.append(rel)
        if bg is not None:
            bg.convert("RGB").save(d / "bg.jpg", quality=92)
        self.changed = True
        return paths

    def save_own(self, post: dict, data: bytes | list[bytes], ext: str) -> list[str]:
        """Store your own photo(s)/video for posting. Returns repo-relative paths."""
        self.ensure()
        folder = self.folder(post)
        d = self.dir / folder
        d.mkdir(parents=True, exist_ok=True)
        items = data if isinstance(data, list) else [data]
        names = [f"own.{ext}"] if len(items) == 1 else [f"own_{i}.{ext}" for i in range(1, len(items) + 1)]
        for name, blob in zip(names, items):
            (d / name).write_bytes(blob)
        self.changed = True
        return [f"{folder}/{n}" for n in names]

    def load_bg(self, post: dict) -> Image.Image | None:
        self.ensure()
        p = self.dir / self.folder(post) / "bg.jpg"
        return Image.open(p).convert("RGB") if p.exists() else None

    def files(self, post: dict) -> list[Path]:
        self.ensure()
        return [self.dir / p for p in json.loads(post.get("image_urls") or "[]")]

    # ---- prune + push
    def prune(self, posts: list[dict]) -> None:
        if not self.opened:  # nothing was drawn or posted this run: leave the branch alone
            return
        now = now_ist()
        keep = set()
        for p in posts:
            st = p.get("state")
            ts = _parse(p.get("posted_at") or p.get("updated_at")) or now
            if st in ("drafted", "approved", "posting") or \
                    (st == "posted" and now - ts < timedelta(days=KEEP_POSTED_DAYS)) or \
                    (now - ts < timedelta(days=KEEP_UNUSED_DAYS)):
                keep.add(self.folder(p))
        base = self.dir / "images"
        if not base.exists():
            return
        for d in base.glob("*/*/*"):
            rel = d.relative_to(self.dir).as_posix()
            if d.is_dir() and rel not in keep:
                shutil.rmtree(d)
                self.changed = True

    def sync(self, message: str = "media update") -> str:
        """Rebuild the media branch as a single commit and force-push it. Returns the commit sha."""
        if not self.changed:
            return self.sha
        if not self.push_enabled:
            log.info("media push skipped (local run)")
            self.changed = False
            return self.sha or "local"
        env = self._env()
        _git("read-tree", "--empty", env=env, cwd=self.dir)
        _git("add", "-A", ".", env=env, cwd=self.dir)
        tree = _git("write-tree", env=env, cwd=self.dir).stdout.strip()
        sha = _git("commit-tree", tree, "-m", message, env=env, cwd=self.dir).stdout.strip()
        _git("push", "-f", "origin", f"{sha}:refs/heads/{self.s.media_branch}")
        self.sha, self.changed = sha, False
        log.info("media branch -> %s", sha[:8])
        return sha

    # ---- URLs for Meta
    def urls(self, post: dict) -> list[str]:
        self.ensure()
        if not self.s.github_repo or not self.sha:
            raise RuntimeError("media branch not available (GITHUB_REPOSITORY / push missing)")
        return [f"https://raw.githubusercontent.com/{self.s.github_repo}/{self.sha}/{p}"
                for p in json.loads(post.get("image_urls") or "[]")]

    @staticmethod
    def check_urls(urls: list[str]) -> list[str]:
        """Return the URLs that do NOT answer 200."""
        bad = []
        for u in urls:
            r = http.request("GET", u, timeout=30, retries=3, backoff=3, stream=True)
            if r.status_code != 200:
                bad.append(u)
            r.close()
        return bad


def _parse(ts) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(ts))
        return dt if dt.tzinfo else dt.replace(tzinfo=IST)
    except (TypeError, ValueError):
        return None
