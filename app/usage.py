"""Daily free-tier usage counters kept in the Config tab (reset at IST midnight)."""
from __future__ import annotations

import logging

from . import config as C

log = logging.getLogger("usage")

KINDS = {
    "cf": ("cf_neurons_today", C.SAFE_CF_NEURONS, "Cloudflare AI neurons"),
    "gemini": ("gemini_calls_today", C.SAFE_GEMINI_CALLS, "Gemini calls"),
    "meta": ("meta_calls_today", C.SAFE_META_CALLS, "Meta API calls"),
}


class LimitReached(RuntimeError):
    pass


class Usage:
    def __init__(self, store, notify=None) -> None:
        self.store = store
        self.notify = notify  # callable(text) for Telegram alerts
        today = C.now_ist().strftime("%Y-%m-%d")
        if store.cfg("counters_date") != today:
            store.set_cfg("counters_date", today)
            for key, _, _ in KINDS.values():
                store.set_cfg(key, 0)
            store.set_cfg("alerts_today", "")

    def used(self, kind: str) -> int:
        return self.store.cfg_int(KINDS[kind][0])

    def left(self, kind: str) -> int:
        return KINDS[kind][1] - self.used(kind)

    def check(self, kind: str, amount: int = 1) -> None:
        key, cap, label = KINDS[kind]
        if self.used(kind) + amount > cap:
            self._alert(kind, f"⛔ Daily safe limit reached for {label} ({self.used(kind)}/{cap}). "
                              f"Pausing that step until midnight IST so we stay free.")
            raise LimitReached(label)

    def add(self, kind: str, amount: int = 1) -> None:
        key = KINDS[kind][0]
        self.store.set_cfg(key, self.used(kind) + amount)

    def _alert(self, kind: str, text: str) -> None:
        sent = set(filter(None, self.store.cfg("alerts_today").split(",")))
        if kind in sent:
            return
        sent.add(kind)
        self.store.set_cfg("alerts_today", ",".join(sorted(sent)))
        log.warning(text)
        if self.notify:
            try:
                self.notify(text)
            except Exception:  # alerts must never crash a run
                log.exception("alert failed")

    def summary(self) -> str:
        return "\n".join(f"• {label}: {self.used(k)}/{cap}" for k, (_, cap, label) in KINDS.items())
