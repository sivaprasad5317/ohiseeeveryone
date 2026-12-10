"""Minimal Telegram Bot API client (long-poll style via getUpdates; no webhook)."""
from __future__ import annotations

import io
import json
import logging
from pathlib import Path

from . import http

log = logging.getLogger("telegram")


class TelegramError(RuntimeError):
    pass


class Bot:
    def __init__(self, token: str, chat_id: str, dry_run: bool = False) -> None:
        self.token = token
        self.chat_id = str(chat_id)
        self.dry_run = dry_run
        self.sent: list[tuple[str, dict]] = []  # for tests / summaries

    def _call(self, method: str, data: dict | None = None, files: dict | None = None, timeout: int = 60) -> dict:
        url = f"https://api.telegram.org/bot{self.token}/{method}"
        r = http.request("POST", url, data=data, files=files, timeout=timeout)
        try:
            body = r.json()
        except ValueError:
            body = {"ok": False, "description": f"HTTP {r.status_code}"}
        if not body.get("ok"):
            raise TelegramError(f"{method}: {body.get('description')}")
        return body.get("result")

    # ---- reading
    def updates(self, offset: int) -> list[dict]:
        return self._call("getUpdates", {"offset": offset, "timeout": 0,
                                         "allowed_updates": json.dumps(["message", "callback_query"])}) or []

    def is_owner(self, update: dict) -> bool:
        msg = update.get("message") or (update.get("callback_query") or {}).get("message") or {}
        chat = (msg.get("chat") or {}).get("id")
        frm = (update.get("message") or update.get("callback_query") or {}).get("from", {}).get("id")
        return str(chat) == self.chat_id and str(frm) == self.chat_id

    # ---- writing
    def send(self, text: str, buttons: list[list[tuple[str, str]]] | None = None, html: bool = False) -> dict:
        prefix = "🧪 DRY RUN\n" if self.dry_run else ""
        data = {"chat_id": self.chat_id, "text": (prefix + text)[:4096], "disable_web_page_preview": "true"}
        if html:
            data["parse_mode"] = "HTML"
        if buttons:
            data["reply_markup"] = json.dumps({"inline_keyboard": [[{"text": t, "callback_data": c} for t, c in row]
                                                                   for row in buttons]})
        self.sent.append(("message", data))
        return self._call("sendMessage", data)

    def album(self, paths: list[Path], caption: str = "") -> list[dict]:
        """Send up to 10 images as one album, uploading the files directly."""
        files, media = {}, []
        for i, p in enumerate(paths[:10]):
            key = f"f{i}"
            files[key] = (Path(p).name, io.BytesIO(Path(p).read_bytes()), "image/jpeg")
            item = {"type": "photo", "media": f"attach://{key}"}
            if i == 0 and caption:
                item["caption"] = caption[:1024]
            media.append(item)
        self.sent.append(("album", {"n": len(media)}))
        if len(media) == 1:
            data = {"chat_id": self.chat_id, "caption": caption[:1024]}
            return [self._call("sendPhoto", data, {"photo": files["f0"]}, timeout=120)]
        return self._call("sendMediaGroup", {"chat_id": self.chat_id, "media": json.dumps(media)}, files, timeout=120)

    def download(self, file_id: str) -> bytes:
        """Download a file you sent (bots can fetch up to 20 MB)."""
        path = self._call("getFile", {"file_id": file_id})["file_path"]
        r = http.request("GET", f"https://api.telegram.org/file/bot{self.token}/{path}", timeout=120)
        if r.status_code >= 400:
            raise TelegramError(f"download failed (HTTP {r.status_code})")
        return r.content

    def video(self, file_id: str, caption: str = "") -> dict:
        """Re-send a video already on Telegram (no upload)."""
        self.sent.append(("video", {"file_id": file_id}))
        return self._call("sendVideo", {"chat_id": self.chat_id, "video": file_id, "caption": caption[:1024]})

    def answer(self, callback_id: str, text: str = "") -> None:
        try:
            self._call("answerCallbackQuery", {"callback_query_id": callback_id, "text": text[:190]})
        except TelegramError as e:  # old callbacks (>15 min, normal for our cron) can't be answered
            log.info("callback answer skipped: %s", e)

    def clear_buttons(self, message_id: int) -> None:
        try:
            self._call("editMessageReplyMarkup", {"chat_id": self.chat_id, "message_id": message_id,
                                                  "reply_markup": json.dumps({"inline_keyboard": []})})
        except TelegramError:
            pass
