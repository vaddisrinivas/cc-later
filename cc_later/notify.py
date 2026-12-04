"""Desktop notifications, optionally worded by `claude -p`.

Stdlib only, so it also runs as a standalone script (the detached worker).

Flow: caller -> send() -> detached worker process -> (claude -p writes the line,
or template fallback) -> osascript / notify-send. Hooks never block on it.

- Dedupe: one notification per `key` per `cooldown_minutes`.
- Claude wording: `claude -p --model <model>` with no tools, no settings/plugins
  (so no hooks recurse), no session saved. On any failure (not logged in, no
  credit, timeout) it falls back to the template and backs off for 1h.
- Uses the Claude subscription login by default: ANTHROPIC_API_KEY is removed
  from the child env unless use_api_key=True.
- Every notification is appended to <state_dir>/notifications.jsonl.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

NESTED_ENV = "CC_NOTIFY_NESTED"
BACKOFF_SECONDS = 3600
MAX_CHARS = 140


def _now() -> float:
    return time.time()


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(path: Path, data: dict) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, path)
    except OSError:
        pass


def _clean(text: str) -> str:
    line = " ".join(text.replace("\r", " ").split())
    line = line.strip().strip('"').strip("'").strip("`")
    return line[: MAX_CHARS - 1] + "…" if len(line) > MAX_CHARS else line


def compose_with_claude(app: str, facts: dict, fallback: str, *, model: str = "haiku",
                        timeout: int = 45, use_api_key: bool = False) -> str | None:
    """Ask `claude -p` for one notification line. Returns None on any failure."""
    exe = shutil.which("claude")
    if not exe:
        return None
    prompt = (
        f"You write macOS notification text for {app}, a Claude Code plugin.\n"
        f"Write ONE line, max 110 characters, plain text, no quotes, no emoji, no markdown.\n"
        f"Lead with what the user should do or know now. Use the numbers given; invent nothing.\n"
        f"Default wording (improve on it): {fallback}\n"
        f"Facts (JSON): {json.dumps(facts, default=str)}"
    )
    env = {**os.environ, NESTED_ENV: "1"}
    if not use_api_key:
        env.pop("ANTHROPIC_API_KEY", None)
        env.pop("ANTHROPIC_AUTH_TOKEN", None)
    cmd = [exe, "-p", "--model", model, "--tools", "", "--setting-sources", "",
           "--no-session-persistence", prompt]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env,
                           cwd=str(Path.home()), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    out = _clean(r.stdout or "")
    low = out.lower()
    if r.returncode != 0 or not out or "not logged in" in low or "credit balance" in low or "error" in low[:20]:
        return None
    return out


def deliver(title: str, message: str, *, subtitle: str = "", sound: str = "") -> bool:
    """Show a desktop notification. Returns True if a backend accepted it."""
    if sys.platform == "darwin" and shutil.which("osascript"):
        def q(s: str) -> str:
            return s.replace("\\", "\\\\").replace('"', '\\"')
        script = f'display notification "{q(message)}" with title "{q(title)}"'
        if subtitle:
            script += f' subtitle "{q(subtitle)}"'
        if sound:
            script += f' sound name "{q(sound)}"'
        try:
            return subprocess.run(["osascript", "-e", script], capture_output=True, timeout=10).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False
    if shutil.which("notify-send"):
        try:
            return subprocess.run(["notify-send", title, message], capture_output=True, timeout=10).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False
    return False


def run(job: dict) -> dict:
    """Do the work synchronously (used by the detached worker and by tests)."""
    state_dir = Path(job["state_dir"]).expanduser()
    state_path = state_dir / "notify_state.json"
    state = _read_json(state_path)
    now = _now()
    key = job.get("key") or job["title"]
    last = state.get("sent", {}).get(key, 0)
    if now - last < job.get("cooldown_minutes", 30) * 60:
        return {"sent": False, "reason": "cooldown"}

    text, source = job["fallback"], "template"
    if job.get("use_claude") and now >= state.get("claude_backoff_until", 0):
        worded = compose_with_claude(job["app"], job.get("facts", {}), job["fallback"],
                                     model=job.get("model", "haiku"),
                                     timeout=job.get("claude_timeout", 45),
                                     use_api_key=job.get("use_api_key", False))
        if worded:
            text, source = worded, "claude"
        else:
            state["claude_backoff_until"] = now + BACKOFF_SECONDS

    ok = deliver(job["title"], text, subtitle=job.get("subtitle", ""), sound=job.get("sound", ""))
    state.setdefault("sent", {})[key] = now
    _write_json(state_path, state)
    try:
        with (state_dir / "notifications.jsonl").open("a") as f:
            f.write(json.dumps({"ts": datetime.now(timezone.utc).isoformat(), "key": key,
                                "title": job["title"], "text": text, "source": source,
                                "delivered": ok, "facts": job.get("facts", {})}, default=str) + "\n")
    except OSError:
        pass
    return {"sent": ok, "text": text, "source": source}


def send(app: str, title: str, fallback: str, *, state_dir: Path | str, key: str = "",
         facts: dict | None = None, cooldown_minutes: int = 30, use_claude: bool = True,
         model: str = "haiku", use_api_key: bool = False, subtitle: str = "", sound: str = "",
         wait: bool = False) -> dict | None:
    """Queue a notification. Returns immediately unless wait=True."""
    if os.environ.get(NESTED_ENV):
        return None  # never notify from inside our own claude -p call
    job = {"app": app, "title": title, "fallback": _clean(fallback), "state_dir": str(state_dir),
           "key": key or title, "facts": facts or {}, "cooldown_minutes": cooldown_minutes,
           "use_claude": use_claude, "model": model, "use_api_key": use_api_key,
           "subtitle": subtitle, "sound": sound}
    if wait:
        return run(job)
    try:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), json.dumps(job, default=str)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True, close_fds=True)
    except OSError:
        return run(job)
    return None


if __name__ == "__main__":
    if len(sys.argv) > 1:
        try:
            run(json.loads(sys.argv[1]))
        except Exception:
            pass
