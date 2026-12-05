"""Client for the Telegram → GitHub bridge Worker (bridge/worker.js).

When the bridge is connected (Config `bridge_url`), Telegram delivers updates to the
Worker instead of getUpdates, and each run pulls them from the Worker.
"""
from __future__ import annotations

import hashlib

from . import http


def pull_key(bot_token: str) -> str:
    return hashlib.sha256(f"{bot_token}:bridge".encode()).hexdigest()


def webhook_secret(bot_token: str) -> str:
    return hashlib.sha256(f"{bot_token}:webhook".encode()).hexdigest()[:64]


class BridgeError(RuntimeError):
    pass


def pull(url: str, bot_token: str) -> list[dict]:
    r = http.request("GET", url.rstrip("/") + "/pull", headers={"x-bridge-key": pull_key(bot_token)}, timeout=30)
    if r.status_code != 200:
        raise BridgeError(f"bridge pull failed (HTTP {r.status_code})")
    return r.json().get("updates", [])


def ack(url: str, bot_token: str, ids: list[int]) -> None:
    if not ids:
        return
    r = http.request("POST", url.rstrip("/") + "/ack", headers={"x-bridge-key": pull_key(bot_token)},
                     json={"ids": ids}, timeout=30)
    if r.status_code != 200:
        raise BridgeError(f"bridge ack failed (HTTP {r.status_code})")
