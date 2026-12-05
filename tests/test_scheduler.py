"""Slots, the rolling 24h limit and expiry."""
from datetime import timedelta

import pytest

from app import scheduler
from app.config import IST
from app.sheets import MemoryBackend, Store
from datetime import datetime


def at(h, m=0, day=10):
    return datetime(2026, 12, day, h, m, tzinfo=IST)


def store_with(posts=(), **cfg):
    s = Store(MemoryBackend())
    for k, v in cfg.items():
        s.set_cfg(k, v)
    s.tables["Posts"] = [dict(p) for p in posts]
    return s


def test_parse_slots():
    assert scheduler.parse_slots("17:30, 09:00") == [(9, 0), (17, 30)]
    with pytest.raises(ValueError):
        scheduler.parse_slots("25:00")
    with pytest.raises(ValueError):
        scheduler.parse_slots("")


def test_post_goes_out_only_once_a_slot_has_started():
    s = store_with([{"id": 1, "state": "approved", "approved_at": at(8).isoformat()}])
    assert scheduler.due_post(s, at(8, 50)) is None
    assert scheduler.due_post(s, at(9, 5))["id"] == 1


def test_one_post_per_slot():
    s = store_with([{"id": 1, "state": "posted", "posted_at": at(9, 2).isoformat()},
                    {"id": 2, "state": "approved", "approved_at": at(8).isoformat()}])
    assert scheduler.due_post(s, at(9, 30)) is None
    assert scheduler.due_post(s, at(11, 1))["id"] == 2


def test_rolling_24h_limit():
    posted = [{"id": i, "state": "posted", "posted_at": (at(23, 0, day=9) + timedelta(minutes=i)).isoformat()} for i in range(3)]
    s = store_with(posted + [{"id": 9, "state": "approved", "approved_at": at(8).isoformat()}], max_posts_per_day=3)
    assert not scheduler.can_post_more(s, at(9, 5))
    assert scheduler.due_post(s, at(9, 5)) is None
    assert scheduler.can_post_more(s, at(23, 10))  # 24h later the window has moved


def test_hard_cap_25_even_if_config_says_more():
    s = store_with(max_posts_per_day=99)
    assert scheduler.daily_limit(s) == 25


def test_paused_blocks_posting():
    s = store_with([{"id": 1, "state": "approved", "approved_at": at(8).isoformat()}], paused="yes")
    assert scheduler.due_post(s, at(9, 5)) is None


def test_expiry():
    s = store_with([{"id": 1, "state": "drafted", "created_at": at(1).isoformat()},
                    {"id": 2, "state": "drafted", "created_at": at(10).isoformat()},
                    {"id": 3, "state": "approved", "created_at": at(0).isoformat(), "approved_at": at(1).isoformat()},
                    {"id": 4, "state": "posted", "created_at": at(0).isoformat()}], stale_after_hours=6)
    gone = {p["id"] for p in scheduler.expire(s, at(12))}
    assert gone == {1, 3}


def test_next_slot_rolls_to_tomorrow():
    s = store_with(post_slots="09:00,12:00")
    assert scheduler.next_slot(s, at(23)).day == 11
