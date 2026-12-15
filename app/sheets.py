"""State store: Google Sheet in production, memory or a JSON file for tests and local dry runs.

Each run loads every tab once, works in memory, and writes back changed tabs
(one or two API calls per tab), which keeps us far inside the Sheets quota.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from .config import CONFIG_DEFAULTS

log = logging.getLogger("sheets")

HEADERS: dict[str, list[str]] = {
    "Stories": ["id", "title", "url", "source", "source_type", "category", "status", "found_at", "score",
                "used", "n_sources", "outlets", "summary"],
    "Posts": ["id", "story_id", "format", "template", "theme", "kicker", "title", "stat_value", "stat_label",
              "ribbon_text", "headline", "slides", "ig_caption", "fb_caption", "image_urls", "state", "ig_url",
              "fb_url", "error", "updated_at", "created_at", "approved_at", "posted_at", "status", "image_prompt",
              "seed", "version", "ig_media_id", "fb_post_id", "category", "outlet", "rumour_word",
              "media_kind", "tg_file_id", "platforms"],
    "Feeds": ["url", "name", "kind", "enabled", "last_ok", "fails"],
    "Watchlist": ["handle", "added_at", "last_checked", "last_post_id"],
    "Config": ["key", "value"],
}


class Backend:
    def load(self, name: str) -> list[dict[str, Any]]:
        raise NotImplementedError

    def save(self, name: str, headers: list[str], rows: list[dict[str, Any]]) -> None:
        raise NotImplementedError


class MemoryBackend(Backend):
    def __init__(self, data: dict[str, list[dict]] | None = None) -> None:
        self.data = data or {}
        self.writes = 0

    def load(self, name):
        return [dict(r) for r in self.data.get(name, [])]

    def save(self, name, headers, rows):
        self.writes += 1
        self.data[name] = [{h: r.get(h, "") for h in headers} for r in rows]


class JsonFileBackend(MemoryBackend):
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        super().__init__(json.loads(self.path.read_text()) if self.path.exists() else {})

    def save(self, name, headers, rows):
        super().save(name, headers, rows)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=1, ensure_ascii=False))


class GoogleSheetsBackend(Backend):
    def __init__(self, sa_json: str, sheet_id: str) -> None:
        import gspread  # imported lazily so tests don't need credentials

        info = json.loads(sa_json)
        self.gc = gspread.service_account_from_dict(info)
        self.sh = self.gc.open_by_key(sheet_id)
        self._ws = {ws.title: ws for ws in self.sh.worksheets()}

    def _sheet(self, name: str):
        if name not in self._ws:
            ws = self.sh.add_worksheet(title=name, rows=200, cols=max(4, len(HEADERS[name])))
            ws.update(range_name="A1", values=[HEADERS[name]])
            self._ws[name] = ws
        return self._ws[name]

    def load(self, name):
        values = self._sheet(name).get_all_values()
        if not values:
            return []
        head = values[0]
        return [dict(zip(head, row + [""] * (len(head) - len(row)))) for row in values[1:] if any(row)]

    def save(self, name, headers, rows):
        ws = self._sheet(name)
        values = [headers] + [[_cell(r.get(h, "")) for h in headers] for r in rows]
        if ws.row_count < len(values) + 5 or ws.col_count < len(headers):
            ws.resize(rows=max(ws.row_count, len(values) + 50), cols=max(ws.col_count, len(headers)))
        ws.update(range_name="A1", values=values)
        ws.batch_clear([f"A{len(values) + 1}:ZZ{ws.row_count}"])


def _cell(v: Any) -> str:
    s = "" if v is None else str(v)
    return s[:45000]


class Store:
    """In-memory tables with explicit flushes."""

    def __init__(self, backend: Backend) -> None:
        self.backend = backend
        self.tables: dict[str, list[dict[str, Any]]] = {}
        self.dirty: set[str] = set()
        for name in HEADERS:
            self.tables[name] = backend.load(name)
        self._ensure_config()

    # ---- generic
    def rows(self, name: str) -> list[dict[str, Any]]:
        return self.tables[name]

    def touch(self, name: str) -> None:
        self.dirty.add(name)

    def flush(self, *names: str) -> None:
        for n in names or tuple(self.dirty):
            if n in self.dirty:
                self.backend.save(n, HEADERS[n], self.tables[n])
                self.dirty.discard(n)

    # ---- config
    def _ensure_config(self) -> None:
        have = {r["key"] for r in self.tables["Config"]}
        for k, v in CONFIG_DEFAULTS.items():
            if k not in have:
                self.tables["Config"].append({"key": k, "value": v})
                self.dirty.add("Config")

    def cfg(self, key: str, default: str = "") -> str:
        for r in self.tables["Config"]:
            if r["key"] == key:
                return str(r["value"])
        return CONFIG_DEFAULTS.get(key, default)

    def cfg_int(self, key: str, default: int = 0) -> int:
        try:
            return int(float(self.cfg(key, str(default)) or default))
        except ValueError:
            return default

    def set_cfg(self, key: str, value: Any) -> None:
        for r in self.tables["Config"]:
            if r["key"] == key:
                if str(r["value"]) != str(value):
                    r["value"] = str(value)
                    self.dirty.add("Config")
                return
        self.tables["Config"].append({"key": key, "value": str(value)})
        self.dirty.add("Config")

    # ---- posts
    def post(self, pid: Any) -> dict[str, Any] | None:
        for r in self.tables["Posts"]:
            if str(r["id"]) == str(pid):
                return r
        return None

    def next_post_id(self) -> int:
        ids = [int(r["id"]) for r in self.tables["Posts"] if str(r.get("id", "")).isdigit()]
        return max(ids, default=0) + 1

    def story(self, sid: Any) -> dict[str, Any] | None:
        for r in self.tables["Stories"]:
            if str(r["id"]) == str(sid):
                return r
        return None


def open_store(settings, local_path: str | None = None) -> Store:
    if local_path:
        return Store(JsonFileBackend(local_path))
    return Store(GoogleSheetsBackend(settings.google_sa_json, settings.sheet_id))
