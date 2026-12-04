import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cc_later import core

ROOT = Path(__file__).resolve().parent.parent
NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


def _save(five_reset, five_pct=40.0, seven_pct=20.0):
    assert core.save_rate_limits({
        "five_hour": {"used_percentage": five_pct, "resets_at": int(five_reset.timestamp())},
        "seven_day": {"used_percentage": seven_pct, "resets_at": (NOW + timedelta(days=3)).isoformat()},
    }, NOW)


def test_exact_remaining_from_official_reset():
    _save(NOW + timedelta(minutes=17))
    w = core.compute_window_state([], NOW)
    assert w is not None and w.source == "official"
    assert w.remaining_minutes == 17
    assert w.used_pct == 40.0


def test_stale_reset_falls_back_to_jsonl():
    _save(NOW - timedelta(minutes=1))
    assert core.compute_window_state([], NOW) is None


def test_weekly_budget_uses_official_pct():
    _save(NOW + timedelta(hours=1), seven_pct=81.0)
    b = core.compute_budget_state([], NOW, 10_000_000)
    assert abs(b.pct_used - 0.81) < 1e-9


def test_gate_opens_near_reset_and_skips_when_spent():
    cfg = core.Config()
    _save(NOW + timedelta(minutes=10), five_pct=50.0)
    assert core._mode_gate_open(cfg, NOW, core.compute_window_state([], NOW))
    _save(NOW + timedelta(minutes=10), five_pct=99.0)
    assert not core._mode_gate_open(cfg, NOW, core.compute_window_state([], NOW))
    _save(NOW + timedelta(hours=2), five_pct=10.0)
    assert not core._mode_gate_open(cfg, NOW, core.compute_window_state([], NOW))


def test_statusline_script_records_and_prints(tmp_path):
    reset = int((datetime.now(timezone.utc) + timedelta(minutes=90)).timestamp())
    payload = {"rate_limits": {"five_hour": {"used_percentage": 12, "resets_at": reset}}}
    env = {"CC_LATER_APP_DIR": str(tmp_path), "PATH": "/usr/bin:/bin"}
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "statusline.py")], input=json.dumps(payload),
                       capture_output=True, text=True, env=env, timeout=10)
    assert r.returncode == 0 and r.stdout.startswith("5h 12%")
    saved = json.loads((tmp_path / "rate_limits.json").read_text())
    assert saved["five_hour"]["used_percentage"] == 12.0
