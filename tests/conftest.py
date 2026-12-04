import pytest


@pytest.fixture(autouse=True)
def _isolate_app_dir(tmp_path, monkeypatch):
    """Keep tests away from the real ~/.cc-later (state, rate_limits.json)."""
    monkeypatch.setenv("CC_LATER_APP_DIR", str(tmp_path / "cc-later-app"))


@pytest.fixture(autouse=True)
def _no_real_notifications(monkeypatch):
    """Never pop desktop notifications or call `claude -p` from tests."""
    from cc_later import notify
    monkeypatch.setattr(notify, "deliver", lambda *a, **k: True)
    monkeypatch.setattr(notify, "compose_with_claude", lambda *a, **k: None)
    monkeypatch.setattr(notify, "send", lambda *a, **k: notify.run({
        "app": a[0], "title": a[1], "fallback": a[2], "state_dir": str(k["state_dir"]),
        "key": k.get("key", a[1]), "facts": k.get("facts", {}), "cooldown_minutes": k.get("cooldown_minutes", 30),
        "use_claude": k.get("use_claude", True)}))
