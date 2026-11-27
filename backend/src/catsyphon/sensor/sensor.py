#!/usr/bin/env python3
"""CatSyphon sensor: ship this machine's agent session logs to a collector.

A sensor does one thing: it finds session log files that changed and sends
them, whole and unparsed, to a CatSyphon collector. The collector parses and
analyses them. Keeping the sensor this small means it never needs updating
when an agent changes its log format.

    python3 sensor.py join <collector-url> --token <enrollment-token>
    python3 sensor.py ship
    python3 sensor.py status
    python3 sensor.py leave

`join` registers the machine, hooks the sensor into Claude Code and Codex so
it runs when a turn ends, and ships the logs already on disk. There is no
daemon: each run ships what changed since the last one and exits.

Standard library only. Runs on Python 3.9+.
"""

from __future__ import annotations

import argparse
import getpass
import gzip
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

VERSION = "1"
MAX_FILE_BYTES = 200 * 1024 * 1024
LOCK_STALE_SECONDS = 15 * 60
HOOK_EVENTS = ("Stop", "SessionEnd")


def home() -> Path:
    """Where the sensor keeps its config, state and lock."""
    return Path(os.environ.get("CATSYPHON_HOME", "~/.catsyphon")).expanduser()


def claude_dir() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR", "~/.claude")).expanduser()


def codex_dir() -> Path:
    return Path(os.environ.get("CODEX_HOME", "~/.codex")).expanduser()


def log_roots() -> List[Path]:
    return [claude_dir() / "projects", codex_dir() / "sessions"]


# ── Config and state ─────────────────────────────────────────────────


def read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, value: Any, private: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=2), encoding="utf-8")
    if private:
        os.chmod(temporary, 0o600)
    os.replace(temporary, path)


def load_config() -> Dict[str, str]:
    config = read_json(home() / "config.json", None)
    if not config:
        raise SystemExit("This machine has not joined a collector. Run: sensor.py join")
    return dict(config)


# ── Talking to the collector ─────────────────────────────────────────


def request(
    url: str,
    body: Optional[bytes] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = 60,
) -> Dict[str, Any]:
    req = urllib.request.Request(url, data=body, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return dict(json.loads(response.read() or b"{}"))


def explain(error: Exception) -> str:
    if isinstance(error, urllib.error.HTTPError):
        try:
            detail = json.loads(error.read()).get("detail")
        except (OSError, ValueError, AttributeError):
            detail = None
        return f"HTTP {error.code}: {detail or error.reason}"
    return str(getattr(error, "reason", error))


# ── Finding and shipping logs ────────────────────────────────────────


def session_logs() -> Iterator[Path]:
    for root in log_roots():
        if root.is_dir():
            yield from sorted(root.rglob("*.jsonl"))


def fingerprint(path: Path) -> List[int]:
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns]


def changed_logs(state: Dict[str, List[int]]) -> List[Tuple[Path, List[int]]]:
    """Logs whose size or modification time differs from the last ship."""
    changed = []
    for path in session_logs():
        try:
            current = fingerprint(path)
        except OSError:
            continue
        if current[0] and state.get(str(path)) != current:
            changed.append((path, current))
    return changed


def ship_one(config: Dict[str, str], path: Path) -> str:
    """Send one log file. Returns the collector's status for it."""
    result = request(
        config["url"].rstrip("/") + "/sensors/logs",
        body=gzip.compress(path.read_bytes()),
        headers={
            "Authorization": "Bearer " + config["api_key"],
            "X-Collector-ID": config["collector_id"],
            "X-Log-Name": path.name,
            "Content-Encoding": "gzip",
            "Content-Type": "application/x-ndjson",
        },
        timeout=300,
    )
    return str(result.get("status", "unknown"))


class Lock:
    """One ship at a time. Hooks fire close together and would overlap."""

    def __init__(self) -> None:
        self.path = home() / "ship.lock"
        self.held = False

    def __enter__(self) -> "Lock":
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            if time.time() - self.path.stat().st_mtime > LOCK_STALE_SECONDS:
                self.path.unlink()
        except OSError:
            pass
        try:
            os.close(os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            self.held = True
        except FileExistsError:
            self.held = False
        return self

    def __exit__(self, *exc: object) -> None:
        if self.held:
            try:
                self.path.unlink()
            except OSError:
                pass


def ship(verbose: bool = True) -> int:
    """Ship every log that changed since the last ship. Returns failures."""
    config = load_config()
    state_path = home() / "state.json"
    failures = 0
    with Lock() as lock:
        if not lock.held:
            if verbose:
                print("Another ship is running.")
            return 0
        state: Dict[str, List[int]] = read_json(state_path, {})
        pending = changed_logs(state)
        for index, (path, current) in enumerate(pending, start=1):
            if current[0] > MAX_FILE_BYTES:
                if verbose:
                    print(f"skipped (over {MAX_FILE_BYTES >> 20} MB): {path}")
                continue
            try:
                status = ship_one(config, path)
            except (OSError, ValueError) as error:
                failures += 1
                if verbose:
                    print(f"failed: {path.name}: {explain(error)}")
                if isinstance(error, urllib.error.HTTPError) and error.code in (
                    401,
                    403,
                ):
                    break  # credentials are wrong; the rest would fail too
                continue
            state[str(path)] = current
            if index % 25 == 0:
                write_json(state_path, state)
            if verbose:
                print(f"{status}: {path.name}")
        write_json(state_path, state)
        if verbose:
            print(
                f"Shipped {len(pending) - failures} of {len(pending)} changed log(s)."
            )
    return failures


def ship_in_background() -> None:
    """Start a ship and return at once, so a hook never delays the agent."""
    subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), "ship", "--quiet"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


# ── Hooks ────────────────────────────────────────────────────────────


def hook_command() -> str:
    return f'"{sys.executable}" "{Path(__file__).resolve()}" ship --detach'


def is_ours(command: Any) -> bool:
    return isinstance(command, str) and "sensor.py" in command and "ship" in command


def install_claude_hooks() -> Optional[str]:
    """Run the sensor when a Claude Code turn or session ends."""
    if not claude_dir().is_dir():
        return None
    settings_path = claude_dir() / "settings.json"
    settings = read_json(settings_path, {})
    if not isinstance(settings, dict):
        return f"left alone, not a JSON object: {settings_path}"
    hooks = settings.setdefault("hooks", {})
    added = False
    for event in HOOK_EVENTS:
        entries = hooks.setdefault(event, [])
        already = any(
            is_ours(hook.get("command"))
            for entry in entries
            if isinstance(entry, dict)
            for hook in entry.get("hooks", [])
            if isinstance(hook, dict)
        )
        if not already:
            entries.append({"hooks": [{"type": "command", "command": hook_command()}]})
            added = True
    if added:
        if settings_path.exists():
            shutil.copy2(settings_path, settings_path.with_name("settings.json.bak"))
        write_json(settings_path, settings)
    return f"Claude Code hooks ({', '.join(HOOK_EVENTS)}): {settings_path}"


def remove_claude_hooks() -> None:
    settings_path = claude_dir() / "settings.json"
    settings = read_json(settings_path, None)
    if not isinstance(settings, dict) or not isinstance(settings.get("hooks"), dict):
        return
    for event in HOOK_EVENTS:
        kept = []
        for entry in settings["hooks"].get(event, []):
            if isinstance(entry, dict):
                entry["hooks"] = [
                    hook
                    for hook in entry.get("hooks", [])
                    if not (isinstance(hook, dict) and is_ours(hook.get("command")))
                ]
                if not entry["hooks"]:
                    continue
            kept.append(entry)
        if kept:
            settings["hooks"][event] = kept
        else:
            settings["hooks"].pop(event, None)
    write_json(settings_path, settings)


def codex_notify_line() -> str:
    arguments = [sys.executable, str(Path(__file__).resolve()), "ship", "--detach"]
    return "notify = " + json.dumps(arguments)


def install_codex_notify() -> Optional[str]:
    """Run the sensor when a Codex turn completes.

    Codex has one `notify` program. If one is already configured it is left
    alone, and the sensor then ships Codex logs only when something else
    triggers it (a Claude Code hook, or a scheduled `sensor.py ship`).
    """
    if not codex_dir().is_dir():
        return None
    config_path = codex_dir() / "config.toml"
    text = config_path.read_text(encoding="utf-8") if config_path.exists() else ""
    top_level = text.split("\n[", 1)[0]
    for line in top_level.splitlines():
        if line.strip().startswith("notify"):
            if "sensor.py" in line:
                return f"Codex notify: {config_path}"
            return (
                f"Codex notify is already set in {config_path}; left alone. "
                "Codex logs ship whenever the sensor next runs."
            )
    if config_path.exists():
        shutil.copy2(config_path, config_path.with_name("config.toml.bak"))
    config_path.write_text(codex_notify_line() + "\n" + text, encoding="utf-8")
    return f"Codex notify: {config_path}"


def remove_codex_notify() -> None:
    config_path = codex_dir() / "config.toml"
    if not config_path.exists():
        return
    lines = config_path.read_text(encoding="utf-8").splitlines(keepends=True)
    kept = [
        line
        for line in lines
        if not (line.strip().startswith("notify") and "sensor.py" in line)
    ]
    if kept != lines:
        config_path.write_text("".join(kept), encoding="utf-8")


# ── Commands ─────────────────────────────────────────────────────────


def join(url: str, token: str, backfill: bool = True) -> int:
    url = url.rstrip("/")
    try:
        granted = request(
            url + "/sensors/join",
            body=json.dumps(
                {
                    "token": token,
                    "hostname": socket.gethostname(),
                    "username": getpass.getuser(),
                    "platform": platform.system().lower(),
                    "sensor_version": VERSION,
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
        )
    except (OSError, ValueError) as error:
        print(f"Could not join {url}: {explain(error)}")
        return 1
    write_json(
        home() / "config.json",
        {
            "url": url,
            "collector_id": granted["collector_id"],
            "api_key": granted["api_key"],
        },
        private=True,
    )
    print(
        f"Joined {granted.get('workspace', 'the collector')} as {granted.get('name')}."
    )
    for note in (install_claude_hooks(), install_codex_notify()):
        if note:
            print(note)
    if not backfill:
        return 0
    print("Shipping existing logs...")
    return 1 if ship() else 0


def status() -> int:
    config = load_config()
    state = read_json(home() / "state.json", {})
    print(f"Collector: {config['url']}")
    print(f"Sensor id: {config['collector_id']}")
    print(
        f"Logs shipped: {len(state)}; changed and waiting: {len(changed_logs(state))}"
    )
    try:
        request(config["url"].rstrip("/") + "/health", timeout=10)
        print("Collector reachable: yes")
        return 0
    except (OSError, ValueError) as error:
        print(f"Collector reachable: no ({explain(error)})")
        return 1


def leave() -> int:
    remove_claude_hooks()
    remove_codex_notify()
    for name in ("config.json", "state.json", "ship.lock"):
        try:
            (home() / name).unlink()
        except OSError:
            pass
    print(
        "Hooks removed and credentials deleted. Logs already shipped stay on the collector."
    )
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    join_parser = commands.add_parser("join", help="register with a collector")
    join_parser.add_argument("url", help="collector API URL, e.g. https://host/api")
    join_parser.add_argument("--token", required=True, help="enrollment token")
    join_parser.add_argument(
        "--no-backfill", action="store_true", help="do not ship logs already on disk"
    )
    ship_parser = commands.add_parser("ship", help="ship logs that changed")
    ship_parser.add_argument("--quiet", action="store_true")
    ship_parser.add_argument(
        "--detach", action="store_true", help="ship in the background (for hooks)"
    )
    commands.add_parser("status", help="show what is configured and waiting")
    commands.add_parser("leave", help="remove hooks and credentials")
    # Codex appends a JSON argument describing the event; it is not needed.
    args, _ = parser.parse_known_args(argv)

    if args.command == "join":
        return join(args.url, args.token, backfill=not args.no_backfill)
    if args.command == "ship":
        if args.detach:
            # Called by an agent hook: never fail, never print, never wait.
            try:
                ship_in_background()
            except OSError:
                pass
            return 0
        return 1 if ship(verbose=not args.quiet) else 0
    if args.command == "status":
        return status()
    return leave()


if __name__ == "__main__":
    sys.exit(main())
