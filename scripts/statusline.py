#!/usr/bin/env python3
"""cc-later status line: records Claude Code's official rate limits, prints a short line.

Claude Code pipes a JSON object to the status line command on every refresh. Its
`rate_limits.five_hour.resets_at` is the exact moment the 5h window resets, which
cc-later uses to dispatch LATER.md tasks right before the window expires.

Stdlib only (runs on every refresh; must be fast and dependency-free).
Wire it up in ~/.claude/settings.json:
  "statusLine": {"type": "command", "command": "python3 /path/to/cc-later/scripts/statusline.py"}
Chain an existing status line with CC_LATER_STATUSLINE_CHAIN="<command>".
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path


def _reset_dt(raw):
    if isinstance(raw, (int, float)) and raw > 0:
        return datetime.fromtimestamp(raw / 1000 if raw > 1e11 else raw, tz=timezone.utc)
    if isinstance(raw, str) and raw:
        if raw.strip().isdigit():
            return _reset_dt(int(raw.strip()))
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def record(rate_limits: dict, app_dir: Path, now: datetime) -> dict:
    out: dict = {"captured_at": now.isoformat()}
    for key in ("five_hour", "seven_day"):
        win = rate_limits.get(key)
        if not isinstance(win, dict):
            continue
        reset = _reset_dt(win.get("resets_at"))
        pct = win.get("used_percentage")
        out[key] = {
            "used_percentage": float(pct) if isinstance(pct, (int, float)) else None,
            "resets_at": reset.isoformat() if reset else None,
        }
    if len(out) > 1:
        app_dir.mkdir(parents=True, exist_ok=True)
        tmp = app_dir / "rate_limits.tmp"
        tmp.write_text(json.dumps(out))
        os.replace(tmp, app_dir / "rate_limits.json")
    return out


def render(out: dict, now: datetime) -> str:
    parts = []
    five = out.get("five_hour") or {}
    if five.get("used_percentage") is not None:
        s = f"5h {five['used_percentage']:.0f}%"
        reset = _reset_dt(five.get("resets_at"))
        if reset and reset > now:
            mins = int((reset - now).total_seconds() // 60)
            s += f" ({mins // 60}h{mins % 60:02d}m left)"
        parts.append(s)
    seven = out.get("seven_day") or {}
    if seven.get("used_percentage") is not None:
        parts.append(f"7d {seven['used_percentage']:.0f}%")
    return " · ".join(parts)


def main() -> int:
    raw = sys.stdin.read()
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError:
        data = {}
    now = datetime.now(timezone.utc)
    app_dir = Path(os.environ.get("CC_LATER_APP_DIR", "~/.cc-later")).expanduser()
    line = ""
    rl = data.get("rate_limits") if isinstance(data, dict) else None
    if isinstance(rl, dict):
        try:
            line = render(record(rl, app_dir, now), now)
        except OSError:
            pass
    chain = os.environ.get("CC_LATER_STATUSLINE_CHAIN")
    if chain:
        try:
            prev = subprocess.run(chain, shell=True, input=raw, capture_output=True, text=True, timeout=2).stdout.strip()
            line = f"{prev} · {line}" if prev and line else (prev or line)
        except (subprocess.SubprocessError, OSError):
            pass
    if not line and isinstance(data, dict):
        line = (data.get("model") or {}).get("display_name", "") if isinstance(data.get("model"), dict) else ""
    print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
