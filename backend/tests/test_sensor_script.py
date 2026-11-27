"""The sensor script, run against a fake home directory and a fake collector."""

import json
from pathlib import Path

import pytest

from catsyphon.sensor import sensor


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A home directory with Claude Code and Codex installed and one log each."""
    monkeypatch.setenv("CATSYPHON_HOME", str(tmp_path / ".catsyphon"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / ".claude"))
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / ".codex"))
    claude_log = tmp_path / ".claude" / "projects" / "-repo" / "session.jsonl"
    codex_log = tmp_path / ".codex" / "sessions" / "2026" / "rollout-1.jsonl"
    for log in (claude_log, codex_log):
        log.parent.mkdir(parents=True)
        log.write_text('{"type":"user"}\n')
    return tmp_path


@pytest.fixture
def shipped(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Stand in for the collector; record the names of logs it was sent."""
    names: list[str] = []

    def fake_request(url, body=None, headers=None, timeout=60):
        if url.endswith("/sensors/join"):
            return {
                "collector_id": "c-1",
                "api_key": "cs_live_x",
                "name": "ada@mbp",
                "workspace": "Engineering",
            }
        names.append(headers["X-Log-Name"])
        return {"status": "success"}

    monkeypatch.setattr(sensor, "request", fake_request)
    return names


def test_join_stores_credentials_privately_and_ships_what_is_on_disk(
    machine: Path, shipped: list[str]
) -> None:
    assert sensor.join("https://collector/api/", "cs_enroll_t") == 0

    config_path = machine / ".catsyphon" / "config.json"
    assert json.loads(config_path.read_text())["url"] == "https://collector/api"
    assert config_path.stat().st_mode & 0o077 == 0
    assert sorted(shipped) == ["rollout-1.jsonl", "session.jsonl"]


def test_ship_sends_only_logs_that_changed(machine: Path, shipped: list[str]) -> None:
    sensor.join("https://collector/api", "cs_enroll_t")
    shipped.clear()

    sensor.ship(verbose=False)
    assert shipped == []

    log = machine / ".claude" / "projects" / "-repo" / "session.jsonl"
    log.write_text('{"type":"user"}\n{"type":"assistant"}\n')
    sensor.ship(verbose=False)
    assert shipped == ["session.jsonl"]


def test_a_failed_ship_is_retried_next_time(
    machine: Path, shipped: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    sensor.join("https://collector/api", "cs_enroll_t", backfill=False)

    def down(*args, **kwargs):
        raise OSError("collector unreachable")

    working = sensor.request
    monkeypatch.setattr(sensor, "request", down)
    assert sensor.ship(verbose=False) == 2

    monkeypatch.setattr(sensor, "request", working)
    assert sensor.ship(verbose=False) == 0
    assert sorted(shipped) == ["rollout-1.jsonl", "session.jsonl"]


def test_join_hooks_into_claude_code_without_disturbing_settings(
    machine: Path, shipped: list[str]
) -> None:
    settings_path = machine / ".claude" / "settings.json"
    settings_path.write_text(
        json.dumps(
            {
                "permissions": {"allow": ["Bash(ls:*)"]},
                "hooks": {"Stop": [{"hooks": [{"type": "command", "command": "x"}]}]},
            }
        )
    )

    sensor.join("https://collector/api", "cs_enroll_t", backfill=False)
    sensor.join("https://collector/api", "cs_enroll_t", backfill=False)  # again

    settings = json.loads(settings_path.read_text())
    assert settings["permissions"] == {"allow": ["Bash(ls:*)"]}
    stop_commands = [
        h["command"] for e in settings["hooks"]["Stop"] for h in e["hooks"]
    ]
    assert stop_commands[0] == "x"
    assert len([c for c in stop_commands if "sensor.py" in c]) == 1
    assert len(settings["hooks"]["SessionEnd"]) == 1
    assert (machine / ".claude" / "settings.json.bak").exists()


def test_codex_notify_is_added_above_tables_and_an_existing_one_is_kept(
    machine: Path, shipped: list[str]
) -> None:
    config_path = machine / ".codex" / "config.toml"
    config_path.write_text('model = "gpt-5.5"\n\n[features]\nx = true\n')

    sensor.join("https://collector/api", "cs_enroll_t", backfill=False)

    import tomllib

    config = tomllib.loads(config_path.read_text())
    assert config["notify"][-2:] == ["ship", "--detach"]
    assert config["features"] == {"x": True}

    config_path.write_text('notify = ["my-notifier"]\n')
    sensor.install_codex_notify()
    assert tomllib.loads(config_path.read_text())["notify"] == ["my-notifier"]


def test_leave_removes_hooks_and_credentials(machine: Path, shipped: list[str]) -> None:
    (machine / ".codex" / "config.toml").write_text('model = "gpt-5.5"\n')
    sensor.join("https://collector/api", "cs_enroll_t", backfill=False)

    sensor.leave()

    assert not (machine / ".catsyphon" / "config.json").exists()
    settings = json.loads((machine / ".claude" / "settings.json").read_text())
    assert settings["hooks"] == {}
    assert "notify" not in (machine / ".codex" / "config.toml").read_text()


def test_hook_invocation_never_fails_or_prints(
    machine: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Called by an agent hook, even on a machine that never joined."""
    started = []
    monkeypatch.setattr(sensor, "ship_in_background", lambda: started.append(True))

    # Codex appends a JSON argument describing the event.
    assert sensor.main(["ship", "--detach", '{"type":"agent-turn-complete"}']) == 0

    assert started == [True]
    assert capsys.readouterr().out == ""
