"""
Tests for Claude Code conversation log parser.
"""

import json
from pathlib import Path

import pytest

from catsyphon.models.parsed import ParsedConversation
from catsyphon.parsers.base import ParseFormatError
from catsyphon.parsers.claude_code import ClaudeCodeParser

# Get the fixtures directory
FIXTURES_DIR = Path(__file__).parent / "fixtures"


class TestClaudeCodeParserDetection:
    """Tests for format detection (can_parse method)."""

    def test_can_parse_valid_minimal_log(self):
        """Test detection of valid minimal Claude Code log."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "minimal_conversation.jsonl"

        assert parser.can_parse(log_file) is True

    def test_can_parse_valid_full_log(self):
        """Test detection of valid full Claude Code log."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "full_conversation.jsonl"

        assert parser.can_parse(log_file) is True

    def test_cannot_parse_text_file(self):
        """Test rejection of plain text file."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "not_a_log.txt"

        assert parser.can_parse(log_file) is False

    def test_cannot_parse_nonexistent_file(self):
        """Test handling of nonexistent file."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "does_not_exist.jsonl"

        assert parser.can_parse(log_file) is False

    def test_cannot_parse_directory(self):
        """Test rejection of directory path."""
        parser = ClaudeCodeParser()

        assert parser.can_parse(FIXTURES_DIR) is False


class TestClaudeCodeParserParsing:
    """Tests for parsing functionality."""

    def test_parse_minimal_conversation(self):
        """Test parsing minimal conversation (just warmup)."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "minimal_conversation.jsonl"

        result = parser.parse(log_file)

        assert isinstance(result, ParsedConversation)
        assert result.agent_type == "claude-code"
        assert result.agent_version == "2.0.17"
        assert result.session_id == "test-session-001"
        assert result.git_branch == "main"
        assert result.working_directory == "/Users/test/project"
        assert len(result.messages) == 2
        assert result.messages[0].role == "user"
        assert result.messages[1].role == "assistant"

    def test_parse_full_conversation(self):
        """Test parsing full conversation with tool calls."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "full_conversation.jsonl"

        result = parser.parse(log_file)

        assert isinstance(result, ParsedConversation)
        assert result.agent_type == "claude-code"
        assert result.session_id == "test-session-002"
        # 6 messages: warmup (user+assistant), user request, assistant tool call,
        # tool result (user), final assistant response
        assert len(result.messages) == 6

    def test_parse_extracts_timestamps(self):
        """Test that timestamps are correctly extracted."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "minimal_conversation.jsonl"

        result = parser.parse(log_file)

        assert result.start_time is not None
        assert result.end_time is not None
        assert result.end_time >= result.start_time

    def test_parse_malformed_logs_gracefully(self):
        """Test that parser handles malformed logs gracefully."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "malformed_conversation.jsonl"

        # Should parse what it can, not fail completely
        result = parser.parse(log_file)

        assert isinstance(result, ParsedConversation)
        # Should have parsed the valid message
        assert len(result.messages) >= 1

    def test_parse_nonexistent_file_raises_error(self):
        """Test that parsing nonexistent file raises error."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "does_not_exist.jsonl"

        with pytest.raises(ParseFormatError):
            parser.parse(log_file)

    def test_parse_invalid_format_raises_error(self):
        """Test that parsing invalid format raises error."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "not_a_log.txt"

        with pytest.raises(ParseFormatError):
            parser.parse(log_file)


class TestToolCallExtraction:
    """Tests for tool call extraction."""

    def test_extract_tool_calls_from_full_conversation(self):
        """Test extraction of tool calls from conversation."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "full_conversation.jsonl"

        result = parser.parse(log_file)

        # Find the assistant message with tool calls
        tool_messages = [msg for msg in result.messages if msg.tool_calls]

        assert len(tool_messages) > 0

        # Check the Read tool call
        tool_call = tool_messages[0].tool_calls[0]
        assert tool_call.tool_name == "Read"
        assert tool_call.parameters["file_path"] == "README.md"
        assert tool_call.result is not None
        assert "Test Project" in tool_call.result
        assert tool_call.success is True

    def test_tool_call_has_parameters(self):
        """Test that tool calls include parameters."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "full_conversation.jsonl"

        result = parser.parse(log_file)

        tool_messages = [msg for msg in result.messages if msg.tool_calls]
        tool_call = tool_messages[0].tool_calls[0]

        assert isinstance(tool_call.parameters, dict)
        assert "file_path" in tool_call.parameters

    def test_tool_call_matched_with_result(self):
        """Test that tool calls are matched with their results."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "full_conversation.jsonl"

        result = parser.parse(log_file)

        tool_messages = [msg for msg in result.messages if msg.tool_calls]
        tool_call = tool_messages[0].tool_calls[0]

        # Result should be populated
        assert tool_call.result is not None
        assert len(tool_call.result) > 0


class TestMessageExtraction:
    """Tests for message extraction and content parsing."""

    def test_extract_user_message_content(self):
        """Test extraction of user message content."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "minimal_conversation.jsonl"

        result = parser.parse(log_file)

        user_msg = result.messages[0]
        assert user_msg.role == "user"
        assert user_msg.content == "Warmup"

    def test_extract_assistant_message_content(self):
        """Test extraction of assistant message content."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "minimal_conversation.jsonl"

        result = parser.parse(log_file)

        assistant_msg = result.messages[1]
        assert assistant_msg.role == "assistant"
        assert assistant_msg.content == "Warmup complete"

    def test_extract_model_info(self):
        """Test extraction of model information."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "minimal_conversation.jsonl"

        result = parser.parse(log_file)

        assistant_msg = result.messages[1]
        assert assistant_msg.model == "claude-sonnet-4-5-20250929"

    def test_extract_token_usage(self):
        """Test extraction of token usage statistics."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "minimal_conversation.jsonl"

        result = parser.parse(log_file)

        assistant_msg = result.messages[1]
        assert assistant_msg.token_usage is not None
        assert assistant_msg.token_usage["input_tokens"] == 10
        assert assistant_msg.token_usage["output_tokens"] == 5

    def test_messages_ordered_by_timestamp(self):
        """Test that messages are ordered chronologically."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "full_conversation.jsonl"

        result = parser.parse(log_file)

        timestamps = [msg.timestamp for msg in result.messages]
        assert timestamps == sorted(timestamps)


class TestCodeChangeDetection:
    """Tests for code change detection from tool calls."""

    def test_code_changes_empty_without_edit_write(self):
        """Test that conversations without Edit/Write have no code changes."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "full_conversation.jsonl"

        result = parser.parse(log_file)

        # This conversation only has Read tool, no edits
        assert len(result.code_changes) == 0

    def test_files_touched_includes_read_files(self):
        """Test that files_touched includes files from Read tool."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "full_conversation.jsonl"

        result = parser.parse(log_file)

        # Note: Current implementation only tracks Edit/Write changes
        # This test documents expected behavior for Read tool
        # May need to update if we want to track reads separately
        assert isinstance(result.files_touched, list)


class TestUtilityMethods:
    """Tests for internal utility methods."""

    def test_parse_all_lines_skips_invalid_json(self):
        """Test that invalid JSON lines are skipped."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "malformed_conversation.jsonl"

        messages = parser._parse_all_lines(log_file)

        # Should have parsed the 2 valid lines, skipped the invalid one
        assert len(messages) == 2

    def test_parse_all_lines_handles_empty_lines(self):
        """Test that empty lines are skipped."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "minimal_conversation.jsonl"

        messages = parser._parse_all_lines(log_file)

        # Should have exactly 2 messages
        assert len(messages) == 2


class TestHierarchicalConversations:
    """Tests for hierarchical conversation detection and parsing (agents/sub-contexts)."""

    def test_parse_agent_conversation_with_agent_id(self):
        """Test parsing agent conversation with modern format (agentId field)."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "agent_conversation.jsonl"

        result = parser.parse(log_file)

        assert isinstance(result, ParsedConversation)
        assert result.agent_type == "claude-code"
        # Agent conversation should use agentId as session_id
        assert result.session_id == "test-agent-001"
        assert result.conversation_type == "agent"
        # The record carrying a tool result is a user message in its own right
        assert len(result.messages) == 6

    def test_parse_agent_extracts_parent_session_id(self):
        """Test that agent conversations extract parent_session_id from sessionId field."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "agent_conversation.jsonl"

        result = parser.parse(log_file)

        # Parent session ID should be extracted from the sessionId field
        assert result.parent_session_id == "parent-session-id-123"

    def test_parse_agent_sets_agent_metadata(self):
        """Test that agent conversations populate agent_metadata."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "agent_conversation.jsonl"

        result = parser.parse(log_file)

        # Agent metadata should include agentId
        assert "agent_id" in result.agent_metadata
        assert result.agent_metadata["agent_id"] == "test-agent-001"
        assert "parent_session_id" in result.agent_metadata
        assert result.agent_metadata["parent_session_id"] == "parent-session-id-123"

    def test_parse_agent_sets_context_semantics(self):
        """Test that agent conversations populate context_semantics."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "agent_conversation.jsonl"

        result = parser.parse(log_file)

        # Context semantics should describe isolated context with tool access
        assert "shares_parent_context" in result.context_semantics
        assert result.context_semantics["shares_parent_context"] is False
        assert "can_use_parent_tools" in result.context_semantics
        assert result.context_semantics["can_use_parent_tools"] is True
        assert "isolated_context" in result.context_semantics
        assert result.context_semantics["isolated_context"] is True

    def test_parse_legacy_format_with_is_sidechain_flag(self):
        """Test parsing legacy format (isSidechain=true but no agentId field)."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "legacy_agent_conversation.jsonl"

        result = parser.parse(log_file)

        assert isinstance(result, ParsedConversation)
        # Legacy format is still detected as agent (isSidechain=true)
        assert result.conversation_type == "agent"
        # Session ID should be the sessionId from messages (no agentId available)
        assert result.session_id == "legacy-session-789"
        # Should still parse all messages
        assert len(result.messages) == 4

    def test_parse_legacy_format_no_parent_linking(self):
        """Test that legacy format doesn't attempt parent linking."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "legacy_agent_conversation.jsonl"

        result = parser.parse(log_file)

        # No parent_session_id should be set for legacy format (no agentId present)
        assert result.parent_session_id is None
        # Agent metadata is still populated but parent_session_id is None
        assert result.agent_metadata.get("parent_session_id") is None
        # Context semantics should still be populated (isSidechain=true)
        assert result.context_semantics != {}

    def test_parse_main_conversation_type_default(self):
        """Test that main conversations have conversation_type='main'."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "main_conversation_for_agent.jsonl"

        result = parser.parse(log_file)

        assert result.conversation_type == "main"
        assert result.session_id == "parent-session-id-123"
        # Main conversations should not have parent_session_id
        assert result.parent_session_id is None

    def test_parse_main_conversation_no_agent_metadata(self):
        """Test that main conversations don't populate agent_metadata."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "main_conversation_for_agent.jsonl"

        result = parser.parse(log_file)

        # Main conversations should have empty agent_metadata
        assert result.agent_metadata == {}

    def test_agent_conversation_has_tool_calls(self):
        """Test that agent conversation tool calls are properly extracted."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "agent_conversation.jsonl"

        result = parser.parse(log_file)

        # Find messages with tool calls
        tool_messages = [msg for msg in result.messages if msg.tool_calls]

        assert len(tool_messages) > 0
        # Check the Grep tool call
        tool_call = tool_messages[0].tool_calls[0]
        assert tool_call.tool_name == "Grep"
        assert tool_call.parameters["pattern"] == "authenticate"
        # Tool result should be populated from tool-result message
        assert tool_call.result is not None

    def test_main_conversation_spawns_agent(self):
        """Test that main conversation with Task tool is properly parsed."""
        parser = ClaudeCodeParser()
        log_file = FIXTURES_DIR / "main_conversation_for_agent.jsonl"

        result = parser.parse(log_file)

        # Find Task tool call
        tool_messages = [msg for msg in result.messages if msg.tool_calls]
        assert len(tool_messages) > 0

        task_tools = [
            tc
            for msg in tool_messages
            for tc in msg.tool_calls
            if tc.tool_name == "Task"
        ]
        assert len(task_tools) == 1
        assert task_tools[0].parameters["subagent_type"] == "Explore"


class TestEdgeCases:
    """Tests for edge cases and error conditions."""

    def test_parse_empty_file_raises_error(self, tmp_path):
        """Test parsing empty file raises appropriate error."""
        empty_file = tmp_path / "empty.jsonl"
        empty_file.write_text("")

        parser = ClaudeCodeParser()

        with pytest.raises(ParseFormatError):
            parser.parse(empty_file)

    def test_convert_to_parsed_message_handles_missing_timestamp(self):
        """Test that missing timestamp is handled gracefully."""
        parser = ClaudeCodeParser()

        msg_data = {
            "message": {"role": "user", "content": "Test"},
            "uuid": "test-uuid",
            # Missing timestamp
        }

        result = parser._convert_to_parsed_message(msg_data, {})

        # Should return None for missing timestamp
        assert result is None

    def test_extract_tool_call_handles_missing_fields(self):
        """Test tool call extraction with missing fields."""
        parser = ClaudeCodeParser()

        # Missing tool_use_id
        tool_use_item = {"name": "Read"}

        result = parser._extract_tool_call(tool_use_item, {})

        assert result is None

    def test_detect_code_changes_with_write_tool(self):
        """Test code change detection for Write tool."""
        from catsyphon.models.parsed import ToolCall

        parser = ClaudeCodeParser()

        tool_calls = [
            ToolCall(
                tool_name="Write",
                parameters={"file_path": "test.py", "content": "print('hello')"},
                result="File written",
                success=True,
            )
        ]

        changes = parser._detect_code_changes(tool_calls)

        assert len(changes) == 1
        assert changes[0].file_path == "test.py"
        assert changes[0].change_type == "create"

    def test_detect_code_changes_with_edit_tool(self):
        """Test code change detection for Edit tool."""
        from catsyphon.models.parsed import ToolCall

        parser = ClaudeCodeParser()

        tool_calls = [
            ToolCall(
                tool_name="Edit",
                parameters={
                    "file_path": "test.py",
                    "old_string": "old",
                    "new_string": "new",
                },
                result="File edited",
                success=True,
            )
        ]

        changes = parser._detect_code_changes(tool_calls)

        assert len(changes) == 1
        assert changes[0].file_path == "test.py"
        assert changes[0].change_type == "edit"


class TestMetadataExtraction:
    """Tests for summary and compaction event extraction."""

    def test_extract_summary_records(self):
        """Test extraction of summary records from raw messages."""
        parser = ClaudeCodeParser()

        raw_messages = [
            {"type": "user", "message": {"role": "user", "content": "test"}},
            {
                "type": "summary",
                "summary": "Implementing feature X",
                "leafUuid": "abc-123",
            },
            {
                "type": "summary",
                "summary": "Debugging auth issue",
                "leafUuid": "def-456",
            },
        ]

        summaries, compaction_events = parser._extract_metadata_records(raw_messages)

        assert len(summaries) == 2
        assert summaries[0]["summary"] == "Implementing feature X"
        assert summaries[0]["last_user_message_id"] == "abc-123"
        assert summaries[0]["summary_type"] == "auto"
        assert summaries[1]["summary"] == "Debugging auth issue"
        assert summaries[1]["last_user_message_id"] == "def-456"
        assert len(compaction_events) == 0

    def test_extract_compaction_boundary_records(self):
        """Test extraction of compact_boundary system records."""
        parser = ClaudeCodeParser()

        raw_messages = [
            {"type": "user", "message": {"role": "user", "content": "test"}},
            {
                "type": "system",
                "subtype": "compact_boundary",
                "timestamp": "2025-12-11T13:58:09.892Z",
                "compactMetadata": {
                    "trigger": "auto",
                    "preTokens": 155188,
                },
            },
            {
                "type": "system",
                "subtype": "other",  # Different subtype, should be ignored
                "content": "some other system message",
            },
        ]

        summaries, compaction_events = parser._extract_metadata_records(raw_messages)

        assert len(summaries) == 0
        assert len(compaction_events) == 1
        assert compaction_events[0]["timestamp"] == "2025-12-11T13:58:09.892Z"
        assert compaction_events[0]["trigger"] == "auto"
        assert compaction_events[0]["pre_tokens"] == 155188

    def test_extract_mixed_metadata_records(self):
        """Test extraction of both summary and compaction records."""
        parser = ClaudeCodeParser()

        raw_messages = [
            {
                "type": "summary",
                "summary": "Session checkpoint",
                "leafUuid": "sum-1",
            },
            {
                "type": "system",
                "subtype": "compact_boundary",
                "timestamp": "2025-12-11T10:00:00.000Z",
                "compactMetadata": {"trigger": "manual", "preTokens": 100000},
            },
            {
                "type": "summary",
                "summary": "Another checkpoint",
                "leafUuid": "sum-2",
            },
            {
                "type": "system",
                "subtype": "compact_boundary",
                "timestamp": "2025-12-11T14:00:00.000Z",
                "compactMetadata": {"trigger": "auto", "preTokens": 150000},
            },
        ]

        summaries, compaction_events = parser._extract_metadata_records(raw_messages)

        assert len(summaries) == 2
        assert len(compaction_events) == 2
        assert summaries[0]["summary"] == "Session checkpoint"
        assert summaries[1]["summary"] == "Another checkpoint"
        assert compaction_events[0]["trigger"] == "manual"
        assert compaction_events[1]["trigger"] == "auto"

    def test_extract_metadata_empty_input(self):
        """Test extraction with empty input."""
        parser = ClaudeCodeParser()

        summaries, compaction_events = parser._extract_metadata_records([])

        assert summaries == []
        assert compaction_events == []

    def test_parse_populates_summaries_and_compaction_events(self, tmp_path):
        """Test that parse() method populates summaries and compaction_events."""
        import json

        # Create a test file with summary and compaction records
        log_file = tmp_path / "test_metadata.jsonl"
        messages = [
            {
                "type": "user",
                "message": {"role": "user", "content": "Hello"},
                "sessionId": "test-session-123",
                "version": "2.0.59",
                "uuid": "msg-1",
                "timestamp": "2025-12-11T10:00:00.000Z",
            },
            {
                "type": "summary",
                "summary": "Testing metadata extraction",
                "leafUuid": "leaf-1",
            },
            {
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "content": "Hi there!",
                    "model": "claude-opus-4-5-20251101",
                },
                "sessionId": "test-session-123",
                "version": "2.0.59",
                "uuid": "msg-2",
                "timestamp": "2025-12-11T10:01:00.000Z",
            },
            {
                "type": "system",
                "subtype": "compact_boundary",
                "timestamp": "2025-12-11T10:02:00.000Z",
                "compactMetadata": {"trigger": "auto", "preTokens": 50000},
            },
        ]

        with log_file.open("w") as f:
            for msg in messages:
                f.write(json.dumps(msg) + "\n")

        parser = ClaudeCodeParser()
        result = parser.parse(log_file)

        assert len(result.summaries) == 1
        assert result.summaries[0]["summary"] == "Testing metadata extraction"
        assert result.summaries[0]["last_user_message_id"] == "leaf-1"
        assert result.summaries[0]["summary_type"] == "auto"

        assert len(result.compaction_events) == 1
        assert result.compaction_events[0]["trigger"] == "auto"
        assert result.compaction_events[0]["pre_tokens"] == 50000


class TestCurrentLogShape:
    """Shapes introduced after 2.0.x, as seen in Claude Code 2.1.332."""

    ENVELOPE = {
        "sessionId": "7c1f2c1e-0d6f-4b6e-9a53-2f4a4a9d1e10",
        "version": "2.1.332",
        "cwd": "/repo",
        "gitBranch": "feature/x",
        "isSidechain": False,
    }

    def _write(self, tmp_path: Path, records: list[dict]) -> Path:
        log = tmp_path / "7c1f2c1e-0d6f-4b6e-9a53-2f4a4a9d1e10.jsonl"
        log.write_text("\n".join(json.dumps(record) for record in records) + "\n")
        return log

    def _user(self) -> dict:
        return {
            **self.ENVELOPE,
            "type": "user",
            "uuid": "u-1",
            "timestamp": "2026-11-27T18:22:37.244Z",
            "message": {"role": "user", "content": "hello"},
        }

    def test_metadata_survives_a_leading_bookkeeping_record(
        self, tmp_path: Path
    ) -> None:
        """A session can open with a record that has a sessionId and nothing else."""
        log = self._write(
            tmp_path,
            [
                {
                    "type": "queue-operation",
                    "operation": "enqueue",
                    "timestamp": "2026-11-27T18:22:37.116Z",
                    "sessionId": self.ENVELOPE["sessionId"],
                    "content": "hello",
                },
                self._user(),
            ],
        )

        meta = ClaudeCodeParser().parse_metadata(log)

        assert meta.agent_version == "2.1.332"
        assert meta.working_directory == "/repo"
        assert meta.git_branch == "feature/x"

    def test_bookkeeping_records_yield_no_message_and_no_warning(
        self, tmp_path: Path
    ) -> None:
        session = {"sessionId": self.ENVELOPE["sessionId"]}
        log = self._write(
            tmp_path,
            [
                self._user(),
                {"type": "ai-title", "aiTitle": "Say hello", **session},
                {"type": "last-prompt", "lastPrompt": "hello", **session},
                {"type": "tools-used", "tools": ["Bash"], **session},
                {"type": "mode", "mode": "default", **session},
                {"type": "cost-state", "totalCostUSD": 0.01, **session},
                {
                    **self.ENVELOPE,
                    "type": "attachment",
                    "uuid": "a-1",
                    "timestamp": "2026-11-27T18:22:37.242Z",
                    "attachment": {"type": "date", "date": "2026-11-27"},
                },
            ],
        )
        parser = ClaudeCodeParser()

        conversation = parser.parse(log)

        assert [message.content for message in conversation.messages] == ["hello"]
        assert parser.get_collected_issues() == []

    def test_effort_and_thinking_duration_are_kept(self, tmp_path: Path) -> None:
        log = self._write(
            tmp_path,
            [
                self._user(),
                {
                    **self.ENVELOPE,
                    "type": "assistant",
                    "uuid": "a-1",
                    "timestamp": "2026-11-27T18:22:38.572Z",
                    "effort": "medium",
                    "thinkingDurationMs": 678,
                    "message": {
                        "role": "assistant",
                        "model": "claude-fable-5-2",
                        "content": [{"type": "text", "text": "hi"}],
                    },
                },
            ],
        )

        conversation = ClaudeCodeParser().parse(log)

        assert conversation.messages[1].thinking_metadata == {
            "effort": "medium",
            "duration_ms": 678,
        }

    def _assistant(self, uuid: str, block: dict, **extra: object) -> dict:
        return {
            **self.ENVELOPE,
            "type": "assistant",
            "uuid": uuid,
            "timestamp": "2026-11-27T18:22:38.572Z",
            "message": {
                "id": "msg_01",
                "role": "assistant",
                "model": "claude-fable-5-2",
                "content": [block],
                "usage": {"input_tokens": 10, "output_tokens": 300},
            },
            **extra,
        }

    def _tool_result(self, tool_use_id: str) -> dict:
        return {
            **self.ENVELOPE,
            "type": "user",
            "uuid": f"result-{tool_use_id}",
            "timestamp": "2026-11-27T18:22:40.000Z",
            "message": {
                "role": "user",
                "content": [
                    {"type": "tool_result", "tool_use_id": tool_use_id, "content": "ok"}
                ],
            },
        }

    @pytest.mark.parametrize("indexed", [True, False], ids=["2.1.x", "2.0.x"])
    def test_usage_is_counted_once_per_api_message(
        self, tmp_path: Path, indexed: bool
    ) -> None:
        """One API message is written as one record per content block, and
        each record repeats the message's usage."""
        blocks = [
            {"type": "thinking", "thinking": "hm"},
            {"type": "text", "text": "hi"},
            {"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {}},
        ]
        log = self._write(
            tmp_path,
            [self._user()]
            + [
                self._assistant(
                    f"a-{index}", block, **({"apiBlockIndex": index} if indexed else {})
                )
                for index, block in enumerate(blocks)
            ],
        )

        conversation = ClaudeCodeParser().parse(log)

        reported = [m.token_usage for m in conversation.messages if m.token_usage]
        assert len(reported) == 1
        assert reported[0]["output_tokens"] == 300

    def test_later_block_does_not_report_usage_when_parsed_alone(
        self, tmp_path: Path
    ) -> None:
        """A chunk or an append can begin in the middle of an API message."""
        log = self._write(
            tmp_path,
            [self._assistant("a-1", {"type": "text", "text": "hi"}, apiBlockIndex=1)],
        )

        chunk = ClaudeCodeParser().parse_messages(log)

        assert chunk.messages[0].token_usage is None

    def test_tool_result_beyond_the_chunk_is_still_paired(self, tmp_path: Path) -> None:
        call = {"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {}}
        log = self._write(
            tmp_path,
            [self._user(), self._assistant("a-0", call), self._tool_result("toolu_1")],
        )
        parser = ClaudeCodeParser()

        first = parser.parse_messages(log, offset=0, limit=2)

        assert not first.is_last
        assert first.messages[1].tool_calls[0].result == "ok"
        # The cursor did not move past the record that held the result.
        second = parser.parse_messages(log, offset=first.next_offset, limit=2)
        assert len(second.messages) == 1

    def test_unanswered_tool_call_has_no_result(self, tmp_path: Path) -> None:
        call = {"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {}}
        log = self._write(tmp_path, [self._user(), self._assistant("a-0", call)])

        conversation = ClaudeCodeParser().parse(log)

        assert conversation.messages[1].tool_calls[0].result is None

    def test_api_message_split_by_a_chunk_boundary_is_counted_once(
        self, tmp_path: Path
    ) -> None:
        """Without apiBlockIndex, ownership needs the whole message in one chunk."""
        call = {"type": "tool_use", "id": "toolu_1", "name": "Bash", "input": {}}
        log = self._write(
            tmp_path,
            [
                self._user(),
                self._assistant("a-0", {"type": "text", "text": "hi"}),
                self._assistant("a-1", call),
                self._tool_result("toolu_1"),
            ],
        )
        parser = ClaudeCodeParser()

        chunks = []
        offset = 0
        while True:
            chunk = parser.parse_messages(log, offset=offset, limit=2)
            chunks.append(chunk)
            offset = chunk.next_offset
            if chunk.is_last:
                break

        messages = [message for chunk in chunks for message in chunk.messages]
        assert len(messages) == 4
        assert sum(1 for message in messages if message.token_usage) == 1
