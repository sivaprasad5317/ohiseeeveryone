"""Instant Telegram control: bridge pull/ack, redelivery, live/dry mode, /run."""
from app import bridge
from test_flow import owner_btn, owner_msg, tg_texts


def use_bridge(pipeline):
    pipeline.store.set_cfg("bridge_url", "https://bridge.example")


def test_bridge_updates_are_pulled_handled_and_acked(pipeline, net):
    use_bridge(pipeline)
    m1, m2 = owner_msg("/limit 4"), owner_msg("/pause")
    net.bridge_queue = [m2, m1]  # out of order on purpose
    assert pipeline.step_updates() == 2
    assert pipeline.store.cfg("max_posts_per_day") == "4" and pipeline.store.cfg("paused") == "yes"
    assert sorted(net.bridge_acked) == sorted([m1["update_id"], m2["update_id"]])
    assert net.count("getUpdates") == 0  # webhook mode never polls Telegram


def test_redelivered_update_is_not_handled_twice(pipeline, net):
    use_bridge(pipeline)
    m = owner_msg("/limit 4")
    net.bridge_queue = [m]
    pipeline.step_updates()
    net.bridge_queue = [m]  # e.g. ack was lost
    assert pipeline.step_updates() == 0
    assert m["update_id"] in net.bridge_acked


def test_strangers_via_bridge_are_ignored(pipeline, net):
    use_bridge(pipeline)
    net.bridge_queue = [owner_msg("/pause", uid=999)]
    assert pipeline.step_updates() == 0
    assert pipeline.store.cfg("paused") == "no"


def test_live_needs_confirmation_and_dryrun_switches_back(pipeline, net):
    pipeline.s.dry_run = pipeline.bot.dry_run = True
    net.telegram_updates = [owner_msg("/live")]
    pipeline.step_updates()
    assert pipeline.s.dry_run and pipeline.store.cfg("mode") != "live"
    assert any("Go LIVE?" in t for t in tg_texts(net))
    net.telegram_updates = [owner_btn("lv:yes")]
    pipeline.step_updates()
    assert pipeline.store.cfg("mode") == "live" and not pipeline.s.dry_run and not pipeline.bot.dry_run
    net.telegram_updates = [owner_msg("/dryrun")]
    pipeline.step_updates()
    assert pipeline.store.cfg("mode") == "dry" and pipeline.s.dry_run


def test_github_dry_run_tick_cannot_be_overridden(pipeline, net):
    pipeline.forced_dry = True
    pipeline.s.dry_run = True
    pipeline.set_mode(True)
    assert pipeline.s.dry_run  # this run stays dry
    assert pipeline.store.cfg("mode") == "live"  # but later runs follow the new mode


def test_run_command_fetches_and_reports(pipeline, net):
    pipeline.store.set_cfg("last_fetch_at", pipeline.now.isoformat())  # would normally skip fetching
    net.telegram_updates = [owner_msg("/run")]
    pipeline.run()
    assert net.count("news.google.com") > 0
    assert any("Run finished" in t for t in tg_texts(net))


def test_fetch_skipped_when_recent(pipeline, net):
    pipeline.step_fetch()
    n = len(net.calls)
    assert pipeline.step_fetch() == [] and len(net.calls) == n


def test_mode_follows_config_then_live_variable(monkeypatch):
    from app.__main__ import is_live
    from app.sheets import MemoryBackend, Store

    st = Store(MemoryBackend())
    monkeypatch.delenv("LIVE", raising=False)
    assert not is_live(st)
    monkeypatch.setenv("LIVE", "true")
    assert is_live(st)
    st.set_cfg("mode", "dry")
    assert not is_live(st)
    st.set_cfg("mode", "live")
    monkeypatch.delenv("LIVE")
    assert is_live(st)


def test_bridge_keys_are_stable_and_distinct():
    assert bridge.pull_key("t") == bridge.pull_key("t") != bridge.pull_key("u")
    assert len(bridge.webhook_secret("t")) == 64 and bridge.webhook_secret("t") != bridge.pull_key("t")
