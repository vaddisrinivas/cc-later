import pytest


@pytest.fixture(autouse=True)
def _isolate_app_dir(tmp_path, monkeypatch):
    """Keep tests away from the real ~/.cc-later (state, rate_limits.json)."""
    monkeypatch.setenv("CC_LATER_APP_DIR", str(tmp_path / "cc-later-app"))
