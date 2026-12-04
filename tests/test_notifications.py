import json
from datetime import datetime, timezone

from cc_later import core


def _log():
    p = core.app_dir() / "notifications.jsonl"
    return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []


def test_results_summary_counts_and_needs_you():
    cfg = core.Config()
    outcomes = [
        {"repo": "omni", "section": "docs", "counts": {"DONE": 3, "FAILED": 1}, "merge_conflict": False},
        {"repo": "omni", "section": "api", "counts": {"NEEDS_HUMAN": 2}, "merge_conflict": True},
    ]
    core._notify_results(cfg, outcomes, datetime(2026, 12, 4, tzinfo=timezone.utc))
    log = _log()
    assert len(log) == 1
    text = log[0]["text"]
    assert "2 agent(s) finished in omni" in text and "3 done" in text and "1 failed" in text and "1 need you" in text


def test_notify_disabled_sends_nothing():
    cfg = core.Config(monitor=core.MonitorConfig(notify_enabled=False))
    core._send_notification(cfg, "k", "msg", {})
    assert _log() == []


def test_notify_config_from_env():
    core.app_dir().mkdir(parents=True, exist_ok=True)
    core.config_path().write_text("NOTIFY_USE_CLAUDE=false\nNOTIFY_MODEL=sonnet\nNOTIFY_COOLDOWN_MINUTES=5\n")
    cfg = core.load_config()
    assert cfg.notify.use_claude is False and cfg.notify.model == "sonnet" and cfg.notify.cooldown_minutes == 5
