import json
from datetime import UTC, datetime
from pathlib import Path

from catsyphon.parsers.codex import CodexParser


def _write_codex_log(tmp_path: Path) -> Path:
    ts = datetime.now(UTC).isoformat()
    log_file = tmp_path / "codex-log.jsonl"
    lines = [
        {
            "timestamp": ts,
            "type": "session_meta",
            "payload": {
                "id": "codex-session-123",
                "cwd": "/Users/example/project",
                "originator": "codex_cli",
                "cli_version": "0.63.0",
                "model_provider": "openai",
            },
        },
        {
            "timestamp": ts,
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": "Hello Codex"}],
            },
        },
        {
            "timestamp": ts,
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": "Hi there"}],
                "token_usage": {"input_tokens": 10, "output_tokens": 5},
            },
        },
    ]
    with log_file.open("w", encoding="utf-8") as f:
        for line in lines:
            f.write(json.dumps(line) + "\n")
    return log_file


def test_codex_parser_parses_basic_log(tmp_path):
    parser = CodexParser()
    file_path = _write_codex_log(tmp_path)

    assert parser.can_parse(file_path) is True

    parsed = parser.parse(file_path)

    assert parsed.agent_type == "codex"
    assert parsed.session_id == "codex-session-123"
    assert parsed.working_directory == "/Users/example/project"
    assert parsed.agent_version == "0.63.0"
    assert len(parsed.messages) == 2
    assert parsed.messages[0].role == "user"
    assert parsed.messages[0].content == "Hello Codex"
    assert parsed.messages[1].role == "assistant"
    assert parsed.messages[1].content == "Hi there"


class TestRolloutRecords:
    """How rollout records become messages, tool calls and usage.

    Shapes follow real rollout files from Codex CLI 0.107 to 0.153.
    """

    META = {
        "timestamp": "2026-08-13T15:20:00.000Z",
        "type": "session_meta",
        "payload": {
            "id": "0198a4c2-7b1e-7c40-9d2e-3f5a6b7c8d9e",
            "cwd": "/work/project",
            "originator": "codex_cli_rs",
            "cli_version": "0.147.0",
            "git": {"branch": "main"},
        },
    }

    def _write(self, tmp_path: Path, records: list[dict]) -> Path:
        log = tmp_path / "rollout-2026-08-13T15-20-00-0198a4c2.jsonl"
        stamped = [
            {"timestamp": f"2026-08-13T15:20:{index + 1:02d}.000Z", **record}
            for index, record in enumerate(records)
        ]
        log.write_text(
            "\n".join(json.dumps(record) for record in [self.META, *stamped]) + "\n"
        )
        return log

    @staticmethod
    def _item(**payload: object) -> dict:
        return {"type": "response_item", "payload": payload}

    @staticmethod
    def _event(**payload: object) -> dict:
        return {"type": "event_msg", "payload": payload}

    def _assistant(self, text: str) -> dict:
        return self._item(
            type="message",
            role="assistant",
            content=[{"type": "output_text", "text": text}],
        )

    def _token_count(self, total_input: int, cached: int, output: int) -> dict:
        usage = {
            "input_tokens": total_input,
            "cached_input_tokens": cached,
            "output_tokens": output,
        }
        return self._event(
            type="token_count",
            info={"total_token_usage": usage, "last_token_usage": usage},
        )

    def _parse_in_chunks(self, log: Path, limit: int) -> list:
        parser = CodexParser()
        messages, offset = [], 0
        while True:
            chunk = parser.parse_messages(log, offset=offset, limit=limit)
            messages.extend(chunk.messages)
            offset = chunk.next_offset
            if chunk.is_last:
                return messages

    def test_ui_events_do_not_repeat_the_message(self, tmp_path: Path) -> None:
        log = self._write(
            tmp_path,
            [
                self._event(type="agent_message", message="Done."),
                self._assistant("Done."),
            ],
        )

        conversation = CodexParser().parse(log)

        assert [m.content for m in conversation.messages] == ["Done."]

    def test_function_call_is_paired_with_its_output(self, tmp_path: Path) -> None:
        log = self._write(
            tmp_path,
            [
                self._item(
                    type="function_call",
                    name="exec_command",
                    arguments='{"cmd": "ls"}',
                    call_id="call_1",
                ),
                self._event(type="exec_command_end", call_id="call_1", exit_code=2),
                self._item(
                    type="function_call_output", call_id="call_1", output="no such dir"
                ),
            ],
        )

        (call,) = [c for m in CodexParser().parse(log).messages for c in m.tool_calls]

        assert call.tool_name == "exec_command"
        assert call.parameters == {"cmd": "ls"}
        assert call.result == "no such dir"
        assert call.success is False

    def test_unanswered_call_has_no_result(self, tmp_path: Path) -> None:
        log = self._write(
            tmp_path,
            [self._item(type="custom_tool_call", name="apply_patch", input="*** x")],
        )

        (call,) = [c for m in CodexParser().parse(log).messages for c in m.tool_calls]

        assert call.parameters == {"input": "*** x"}
        assert call.result is None

    def test_applied_patch_becomes_code_changes(self, tmp_path: Path) -> None:
        diff = "--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,3 @@\n keep\n-old\n+new\n+more\n"
        log = self._write(
            tmp_path,
            [
                self._item(
                    type="custom_tool_call",
                    name="apply_patch",
                    input="*** Begin Patch",
                    call_id="call_1",
                ),
                self._event(
                    type="patch_apply_end",
                    call_id="call_1",
                    success=True,
                    changes={
                        "/work/project/app.py": {
                            "type": "update",
                            "unified_diff": diff,
                        },
                        "/work/project/new.py": {"type": "add", "content": "a\nb\n"},
                    },
                ),
                self._item(
                    type="custom_tool_call_output", call_id="call_1", output="Success"
                ),
            ],
        )

        conversation = CodexParser().parse(log)

        changes = {c.file_path: c for c in conversation.code_changes}
        edit = changes["/work/project/app.py"]
        assert (edit.change_type, edit.lines_added, edit.lines_deleted) == (
            "edit",
            2,
            1,
        )
        assert changes["/work/project/new.py"].change_type == "create"
        assert changes["/work/project/new.py"].lines_added == 2
        assert conversation.files_touched == list(changes)

    def test_usage_is_the_difference_between_running_totals(
        self, tmp_path: Path
    ) -> None:
        """Totals are cumulative and re-sent unchanged; cached tokens are
        reported inside input tokens."""
        log = self._write(
            tmp_path,
            [
                self._assistant("one"),
                self._token_count(1000, 600, 50),
                self._token_count(1000, 600, 50),  # re-sent, nothing new
                self._assistant("two"),
                self._token_count(2500, 1600, 80),
            ],
        )

        first, second = CodexParser().parse(log).messages

        assert first.token_usage["input_tokens"] == 400
        assert first.token_usage["cache_read_tokens"] == 600
        assert first.token_usage["output_tokens"] == 50
        assert second.token_usage["input_tokens"] == 500
        assert second.token_usage["cache_read_tokens"] == 1000
        assert second.token_usage["output_tokens"] == 30

    def test_chunking_does_not_change_usage_results_or_model(
        self, tmp_path: Path
    ) -> None:
        records = [{"type": "turn_context", "payload": {"model": "gpt-5.5"}}]
        for step in range(1, 7):
            records += [
                self._item(
                    type="function_call",
                    name="exec_command",
                    arguments="{}",
                    call_id=f"call_{step}",
                ),
                self._token_count(1000 * step, 0, 10 * step),
                self._item(
                    type="function_call_output", call_id=f"call_{step}", output="ok"
                ),
            ]
        log = self._write(tmp_path, records)

        whole = self._parse_in_chunks(log, limit=500)
        pieces = self._parse_in_chunks(log, limit=2)

        def summary(messages: list) -> tuple:
            calls = [c for m in messages for c in m.tool_calls]
            return (
                sum((m.token_usage or {}).get("input_tokens", 0) for m in messages),
                sum((m.token_usage or {}).get("output_tokens", 0) for m in messages),
                [c.result for c in calls],
                {m.model for m in messages if m.role == "assistant"},
            )

        assert summary(pieces) == summary(whole) == (6000, 60, ["ok"] * 6, {"gpt-5.5"})

    def test_git_branch_comes_from_session_meta(self, tmp_path: Path) -> None:
        log = self._write(tmp_path, [self._assistant("hi")])

        assert CodexParser().parse_metadata(log).git_branch == "main"

    def test_compaction_is_recorded(self, tmp_path: Path) -> None:
        log = self._write(
            tmp_path,
            [
                self._assistant("before"),
                {
                    "type": "compacted",
                    "payload": {"message": "", "replacement_history": []},
                },
                self._assistant("after"),
            ],
        )

        conversation = CodexParser().parse(log)

        assert len(conversation.compaction_events) == 1
        assert conversation.compaction_events[0]["timestamp"].startswith("2026-08-13")
