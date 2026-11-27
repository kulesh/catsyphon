"""
Claude Code conversation log parser.

This module provides a parser for Claude Code's JSONL conversation logs.
Each log file contains a series of JSON objects, one per line, representing
the conversation timeline.
"""

import difflib
import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from catsyphon.models.parsed import (
    CodeChange,
    ConversationMetadata,
    ParsedConversation,
    ParsedMessage,
    ToolCall,
)
from catsyphon.parsers.base import ParseDataError, ParseFormatError
from catsyphon.parsers.incremental import (
    IncrementalParseResult,
    MessageChunk,
    calculate_partial_hash,
)
from catsyphon.parsers.metadata import ParserCapability, ParserMetadata
from catsyphon.parsers.plan_extraction import (
    detect_plan_mode_entry,
    extract_plan_operations,
    is_plan_file_path,
)
from catsyphon.parsers.types import ParseIssue, ParseIssueSeverity, ProbeResult
from catsyphon.parsers.utils import (
    extract_text_content,
    extract_thinking_content,
    match_tool_calls_with_results,
    parse_iso_timestamp,
)

logger = logging.getLogger(__name__)

# Claude Code version identifiers
CLAUDE_CODE_MIN_VERSION = "2.0.0"


@dataclass
class _MessageData:
    """Internal representation of a parsed message during processing."""

    uuid: str
    parent_uuid: Optional[str]
    timestamp: datetime
    msg_type: str
    role: str
    content: Any
    model: Optional[str]
    tool_use_id: Optional[str]
    is_tool_result: bool
    raw_data: dict[str, Any]


class ClaudeCodeParser:
    """
    Parser for Claude Code JSONL conversation logs.

    Claude Code logs are stored in JSONL (JSON Lines) format with one JSON
    object per line. Each object represents a message, tool call, or other
    event in the conversation timeline.

    Format detection:
    - Files must have .jsonl extension
    - Each line must be valid JSON
    - Objects must contain 'sessionId' and 'version' fields
    - Version must be compatible with Claude Code format

    Supported formats:
    - Modern format (v2.0+): Separate files for agents with 'agentId' field
      * Main conversations: {session_id}.jsonl
      * Agent conversations: agent-{agent_id}.jsonl
      * Messages contain 'agentId' field to identify agent conversations
      * Parent linking supported via agentId as unique session identifier

    Known limitations:
    - Legacy format (pre-v2.0): Single file with mixed agent/main messages
      * Files named: {session_id}.jsonl (no separate agent files)
      * No 'agentId' field in messages
      * Uses 'isSidechain' flag per-message instead of per-file
      * Agent conversations cannot be separated from main thread
      * Parent-child relationships not supported for these files
      * These files are parsed as main conversations with agent messages mixed in
    """

    # Lines parse_metadata may read. Session fields sit on the first
    # conversational record, which follows at most a few bookkeeping ones.
    _METADATA_SCAN_LINES = 25

    # How far past a chunk the records of one API message can reach. Blocks
    # of a message are interleaved with tool results; the widest spread seen
    # in real logs is 14 records.
    _API_MESSAGE_LOOKAHEAD_LINES = 64

    # How far past a chunk to look for the results of its tool calls.
    _TOOL_RESULT_LOOKAHEAD_LINES = 5000

    # Record kinds that carry no conversation and produce no message. Each
    # is accounted for, with the reason, in conformance/ledgers/claude_code.toml.
    _BOOKKEEPING_RECORD_TYPES = frozenset(
        {
            "ai-title",
            "attachment",  # context injected by the harness
            "atis-latch",
            "cost-state",
            "custom-title",
            "file-history-delta",
            "last-prompt",
            "mode",
            "permission-mode",
            "tools-used",
        }
    )

    def __init__(self) -> None:
        """Initialize Claude Code parser."""
        self._metadata = ParserMetadata(
            name="claude-code",
            version="1.0.0",
            supported_formats=[".jsonl"],
            capabilities={
                ParserCapability.INCREMENTAL,
                ParserCapability.BATCH,
                ParserCapability.STREAMING,
            },
            priority=50,
            description="Parser for Claude Code conversation logs (JSONL format)",
        )
        # Collect parse issues for upstream reporting
        self._collected_issues: list[ParseIssue] = []
        self._missing_timestamp_warned = False

    def _clear_issues(self) -> None:
        """Clear collected issues before a new parse."""
        self._collected_issues = []
        self._missing_timestamp_warned = False

    def _add_warning(
        self,
        message: str,
        line_number: Optional[int] = None,
        field: Optional[str] = None,
        context: Optional[str] = None,
    ) -> None:
        """Add a warning and log it."""
        logger.warning(message)
        self._collected_issues.append(
            ParseIssue(
                severity=ParseIssueSeverity.WARNING,
                message=message,
                line_number=line_number,
                field=field,
                context=context,
            )
        )

    def _add_error(
        self,
        message: str,
        line_number: Optional[int] = None,
        field: Optional[str] = None,
        context: Optional[str] = None,
    ) -> None:
        """Add an error and log it."""
        logger.error(message)
        self._collected_issues.append(
            ParseIssue(
                severity=ParseIssueSeverity.ERROR,
                message=message,
                line_number=line_number,
                field=field,
                context=context,
            )
        )

    def get_collected_issues(self) -> list[ParseIssue]:
        """Get issues collected during the last parse."""
        return self._collected_issues.copy()

    @property
    def metadata(self) -> ParserMetadata:
        """Get parser metadata."""
        return self._metadata

    def can_parse(self, file_path: Path) -> bool:
        return self.probe(file_path).can_parse

    def probe(self, file_path: Path) -> ProbeResult:
        """
        Fast probe to determine whether this parser can handle the file.
        """
        reasons: list[str] = []

        if file_path.suffix.lower() != ".jsonl":
            return ProbeResult(can_parse=False, confidence=0.0, reasons=["not .jsonl"])

        if not file_path.exists() or not file_path.is_file():
            return ProbeResult(
                can_parse=False, confidence=0.0, reasons=["file missing or unreadable"]
            )

        confidence = 0.3
        saw_json = False

        # Scan content to detect format
        # Each JSONL message is independent - sessionId could appear anywhere
        try:
            with file_path.open("r", encoding="utf-8", errors="ignore") as f:
                for idx, line in enumerate(f):
                    if idx > 1000:  # still capped to keep probe reasonably light
                        break
                    if not line.strip():
                        continue

                    try:
                        data = json.loads(line)
                        saw_json = True
                        if "sessionId" in data and "version" in data:
                            reasons.append("sessionId+version found")
                            return ProbeResult(
                                can_parse=True, confidence=0.9, reasons=reasons
                            )
                        if "sessionId" in data:
                            reasons.append("sessionId found")
                            confidence = max(confidence, 0.7)
                        if data.get("version"):
                            reasons.append("version found")
                            confidence = max(confidence, 0.6)
                        if data.get("type") in ("summary", "file-history-snapshot"):
                            reasons.append("metadata entry found")
                            confidence = max(confidence, 0.6)
                        # Conversational records typically have message.role/content
                        message = data.get("message") or {}
                        if message.get("role") in {"user", "assistant"}:
                            reasons.append("message role found")
                            confidence = max(confidence, 0.5)
                        if "type" in data and data.get("type") in {"user", "assistant"}:
                            reasons.append("conversation type entry")
                            confidence = max(confidence, 0.5)
                    except json.JSONDecodeError:
                        continue
        except (OSError, UnicodeDecodeError) as e:
            logger.debug(f"Cannot read file {file_path}: {e}")
            return ProbeResult(can_parse=False, confidence=0.0, reasons=[str(e)])

        # Fallback: if we saw JSONL content but no markers, still attempt parse with low confidence.
        if not reasons and saw_json:
            reasons.append("jsonl content fallback (no markers)")
            confidence = max(confidence, 0.2)

        return ProbeResult(
            can_parse=bool(reasons), confidence=confidence, reasons=reasons
        )

    # ------------------------------------------------------------------
    # ADR-009: Chunked parsing (ChunkedParser protocol)
    # ------------------------------------------------------------------

    def _parse_lines_limited(
        self,
        file_path: Path,
        start_offset: int,
        start_line: int,
        limit: int,
    ) -> tuple[list[dict[str, Any]], int, int, bool]:
        """Read up to *limit* valid JSONL lines from *start_offset*.

        Uses ``readline()`` in a loop so partial trailing lines at EOF
        are naturally deferred to the next call.

        Returns:
            ``(parsed_dicts, new_offset, new_line, is_eof)``
        """
        parsed: list[dict[str, Any]] = []
        line_num = start_line
        file_size = file_path.stat().st_size

        try:
            with file_path.open("r", encoding="utf-8") as f:
                f.seek(start_offset)
                while len(parsed) < limit:
                    line = f.readline()
                    if not line:
                        # True EOF
                        return parsed, f.tell(), line_num, True

                    line_num += 1
                    stripped = line.strip()
                    if not stripped:
                        continue

                    try:
                        data = json.loads(stripped)
                        parsed.append(data)
                    except json.JSONDecodeError as e:
                        # At EOF a partial write may produce invalid JSON —
                        # defer to next pass rather than skip permanently.
                        if f.tell() >= file_size:
                            logger.debug(
                                "Deferring partial trailing line at %s:%s",
                                file_path,
                                line_num,
                            )
                            # Rewind before this partial line
                            rewind_offset = f.tell() - len(line.encode("utf-8"))
                            return parsed, rewind_offset, line_num - 1, False
                        self._add_warning(
                            f"Skipping invalid JSON: {e}",
                            line_number=line_num,
                            context=stripped[:100] if stripped else None,
                        )
                        continue

                # Reached the limit — not EOF
                return parsed, f.tell(), line_num, False

        except (OSError, UnicodeDecodeError) as e:
            raise ParseFormatError(f"Cannot read file {file_path}: {e}") from e

    def parse_metadata(self, file_path: Path) -> ConversationMetadata:
        """Extract session-level metadata from the first few lines.

        Reads a bounded number of JSONL lines. Never materializes the file.

        Each field comes from the first record that carries it. No single
        record is guaranteed to carry them all: a session can open with
        bookkeeping records (``queue-operation``, ``ai-title``) that have a
        ``sessionId`` and nothing else.
        """
        raw_lines, _, _, _ = self._parse_lines_limited(
            file_path, 0, 0, self._METADATA_SCAN_LINES
        )

        def first(key: str) -> Any:
            return next((msg[key] for msg in raw_lines if msg.get(key)), None)

        session_id = first("sessionId")
        agent_version = first("version")
        git_branch = first("gitBranch")
        cwd = first("cwd")
        agent_id = first("agentId")
        slug = first("slug")
        is_sidechain = bool(first("isSidechain"))
        start_time = None

        # Fallback: extract session_id from filename
        if not session_id:
            filename_stem = file_path.stem
            if len(filename_stem) == 36 and filename_stem.count("-") == 4:
                session_id = filename_stem
            else:
                raise ParseDataError(
                    f"Missing sessionId in file content and filename doesn't "
                    f"match UUID pattern: {file_path.name}"
                )

        # Try to extract a timestamp from early messages
        for msg in raw_lines:
            ts_str = msg.get("timestamp")
            if ts_str:
                try:
                    start_time = parse_iso_timestamp(ts_str)
                    break
                except ValueError:
                    continue

        if start_time is None:
            start_time = datetime.now()

        # Determine conversation_type and session_id resolution
        if is_sidechain:
            conversation_type = "agent"
            if agent_id:
                # Modern format: agentId is the unique session identifier
                parent_session_id: Optional[str] = session_id
                resolved_session_id = agent_id
            else:
                # Legacy format: isSidechain=true but no agentId
                parent_session_id = None
                resolved_session_id = session_id
        else:
            conversation_type = "main"
            parent_session_id = None
            resolved_session_id = session_id

        return ConversationMetadata(
            session_id=resolved_session_id,
            agent_type="claude-code",
            start_time=start_time,
            agent_version=agent_version,
            working_directory=cwd,
            git_branch=git_branch,
            conversation_type=conversation_type,
            parent_session_id=parent_session_id,
            slug=slug,
        )

    def parse_messages(
        self,
        file_path: Path,
        offset: int = 0,
        limit: int = 500,
    ) -> MessageChunk:
        """Parse up to *limit* messages starting from byte *offset*.

        Separates conversational from non-conversational records, matches
        tool calls with results, and extracts summaries and compaction
        events encountered in this chunk.
        """
        raw_lines, new_offset, new_line, is_eof = self._parse_lines_limited(
            file_path, offset, 0, limit
        )
        if not is_eof:
            raw_lines, new_offset, new_line, is_eof = self._finish_open_api_message(
                file_path, raw_lines, new_offset, new_line
            )

        file_size = file_path.stat().st_size

        if not raw_lines:
            partial_hash = calculate_partial_hash(file_path, new_offset)
            return MessageChunk(
                messages=[],
                next_offset=new_offset,
                next_line=new_line,
                is_last=is_eof,
                partial_hash=partial_hash,
                file_size=file_size,
            )

        # Separate conversational from non-conversational
        conversational_types = {"user", "assistant"}

        conversation_messages = [
            msg
            for msg in raw_lines
            if msg.get("type") in conversational_types
            and msg.get("message", {}).get("role") in ("user", "assistant")
        ]

        non_conversational_messages = [
            msg for msg in raw_lines if msg.get("type") not in conversational_types
        ]

        # Match tool calls with results (within this chunk)
        tool_result_map = match_tool_calls_with_results(conversation_messages)
        tool_result_map.update(
            self._peek_tool_results(
                file_path,
                new_offset,
                self._unanswered_tool_use_ids(conversation_messages, tool_result_map),
            )
        )
        usage_owners = self._usage_owners(conversation_messages)

        # Convert conversational messages
        parsed_messages: list[ParsedMessage] = []
        for msg_data in conversation_messages:
            try:
                parsed_msg = self._convert_to_parsed_message(
                    msg_data, tool_result_map, usage_owners
                )
                if parsed_msg:
                    parsed_messages.append(parsed_msg)
            except Exception as e:
                self._add_warning(
                    f"Failed to parse message {msg_data.get('uuid')}: {e}",
                    field="message",
                )
                continue

        # Convert non-conversational messages
        for msg_data in non_conversational_messages:
            try:
                parsed_msg = self._convert_non_conversational_to_parsed_message(
                    msg_data
                )
                if parsed_msg:
                    parsed_messages.append(parsed_msg)
            except Exception as e:
                self._add_warning(
                    f"Failed to parse non-conversational message {msg_data.get('uuid')}: {e}",
                    field="message",
                )
                continue

        parsed_messages.sort(key=lambda m: m.timestamp)

        # Extract summaries and compaction events from this chunk
        summaries, compaction_events = self._extract_metadata_records(raw_lines)

        partial_hash = calculate_partial_hash(file_path, new_offset)
        return MessageChunk(
            messages=parsed_messages,
            next_offset=new_offset,
            next_line=new_line,
            is_last=is_eof,
            partial_hash=partial_hash,
            file_size=file_size,
            summaries=summaries,
            compaction_events=compaction_events,
        )

    # ------------------------------------------------------------------
    # Convenience wrapper (tests, scripts, backward compatibility)
    # ------------------------------------------------------------------

    def parse(self, file_path: Path) -> ParsedConversation:
        """Parse a Claude Code log file into structured format.

        Implemented as a convenience wrapper around ``parse_metadata()``
        and ``parse_messages()``. Materializes all messages in memory —
        production ingestion should use the chunked methods directly.
        """
        self._clear_issues()

        if not self.can_parse(file_path):
            raise ParseFormatError(f"File is not a valid Claude Code log: {file_path}")

        logger.info(f"Parsing Claude Code log: {file_path}")

        meta = self.parse_metadata(file_path)
        all_messages: list[ParsedMessage] = []
        all_summaries: list[dict[str, Any]] = []
        all_compaction: list[dict[str, Any]] = []
        offset = 0

        while True:
            chunk = self.parse_messages(file_path, offset)
            all_messages.extend(chunk.messages)
            all_summaries.extend(chunk.summaries)
            all_compaction.extend(chunk.compaction_events)
            offset = chunk.next_offset
            if chunk.is_last:
                break

        if not all_messages:
            # Metadata-only file — no conversation messages
            is_metadata_only = True
        else:
            is_metadata_only = False

        # Conversation timing
        if is_metadata_only:
            start_time = datetime.now()
            end_time = start_time
        else:
            timestamps = [msg.timestamp for msg in all_messages if msg.timestamp]
            start_time = min(timestamps) if timestamps else datetime.now()
            end_time = max(timestamps) if timestamps else start_time

        # Full-conversation post-processing (requires all messages)
        all_tool_calls = []
        for msg in all_messages:
            all_tool_calls.extend(msg.tool_calls)
        code_changes = self._detect_code_changes(all_tool_calls)

        plans = extract_plan_operations(all_messages)
        if plans:
            logger.info(f"Extracted {len(plans)} plan(s) from conversation")

        # Resolve conversation type for metadata-only files
        conversation_type = meta.conversation_type
        if is_metadata_only and conversation_type != "agent":
            conversation_type = "metadata"

        # Context semantics for agent conversations
        context_semantics = {}
        agent_metadata_dict: dict[str, Any] = {}
        if conversation_type == "agent":
            context_semantics = {
                "shares_parent_context": False,
                "can_use_parent_tools": True,
                "isolated_context": True,
                "max_context_window": None,
            }
            agent_metadata_dict = {
                "agent_id": meta.session_id,
                "agent_type": "subagent",
                "parent_session_id": meta.parent_session_id,
            }

        return ParsedConversation(
            agent_type="claude-code",
            agent_version=meta.agent_version,
            session_id=meta.session_id,
            git_branch=meta.git_branch,
            working_directory=meta.working_directory,
            start_time=start_time,
            end_time=end_time,
            messages=all_messages,
            files_touched=[change.file_path for change in code_changes],
            code_changes=code_changes,
            conversation_type=conversation_type,
            parent_session_id=meta.parent_session_id,
            context_semantics=context_semantics,
            agent_metadata=agent_metadata_dict,
            plans=plans,
            slug=meta.slug,
            summaries=all_summaries,
            compaction_events=all_compaction,
        )

    # ------------------------------------------------------------------
    # Deprecated: IncrementalParser protocol (ADR-003)
    # Use parse_metadata() + parse_messages() instead (ADR-009).
    # ------------------------------------------------------------------

    def supports_incremental(self, file_path: Path) -> bool:
        """Check if incremental parsing is supported for this file.

        .. deprecated:: ADR-009
            Use ``parse_messages(offset=N)`` instead.

        Args:
            file_path: Path to the log file

        Returns:
            True (Claude Code JSONL format always supports incremental parsing)

        Note:
            Claude Code uses JSONL format which naturally supports incremental
            parsing by appending new lines. This method always returns True for
            valid Claude Code files.
        """
        # Claude Code JSONL format always supports incremental parsing
        # We only check if this is a valid Claude Code file
        return self.can_parse(file_path)

    def parse_incremental(
        self,
        file_path: Path,
        last_offset: int,
        last_line: int,
    ) -> IncrementalParseResult:
        """Parse only new content appended since last_offset.

        .. deprecated:: ADR-009
            Use ``parse_messages(offset=last_offset)`` instead.

        This method implements incremental parsing for Claude Code logs,
        reading only NEW lines appended to the file since the last parse.
        This provides ~12x performance improvement over full reparse.

        Args:
            file_path: Path to the log file
            last_offset: Byte offset where parsing last stopped
            last_line: Line number where parsing last stopped

        Returns:
            IncrementalParseResult with only new messages and updated state

        Raises:
            ParseFormatError: If file cannot be read or offset is invalid
            ValueError: If offset exceeds file size
        """
        if not file_path.exists():
            raise ParseFormatError(f"File does not exist: {file_path}")

        file_size = file_path.stat().st_size

        if last_offset < 0:
            raise ValueError(f"Offset must be non-negative, got {last_offset}")

        if last_offset > file_size:
            raise ValueError(
                f"Offset {last_offset} exceeds file size {file_size} for {file_path}"
            )

        logger.info(
            f"Incremental parse: {file_path} from offset {last_offset} "
            f"(line {last_line})"
        )

        # Parse only new lines from last_offset
        raw_messages = self._parse_lines_from_offset(file_path, last_offset, last_line)

        if not raw_messages:
            logger.debug(f"No new messages found in {file_path}")
            # Return empty result with current state
            partial_hash = calculate_partial_hash(file_path, file_size)
            return IncrementalParseResult(
                new_messages=[],
                last_processed_offset=file_size,
                last_processed_line=last_line,
                file_size_bytes=file_size,
                partial_hash=partial_hash,
                last_message_timestamp=None,
            )

        # Separate conversational from non-conversational messages
        conversational_types = {"user", "assistant"}

        conversation_messages = [
            msg
            for msg in raw_messages
            if msg.get("type") in conversational_types
            and msg.get("message", {}).get("role") in ("user", "assistant")
        ]

        non_conversational_messages = [
            msg for msg in raw_messages if msg.get("type") not in conversational_types
        ]

        # Match tool calls with results (only for conversational messages)
        tool_result_map = match_tool_calls_with_results(conversation_messages)
        usage_owners = self._usage_owners(conversation_messages)

        # Convert conversational messages
        parsed_messages = []
        for msg_data in conversation_messages:
            try:
                parsed_msg = self._convert_to_parsed_message(
                    msg_data, tool_result_map, usage_owners
                )
                if parsed_msg:
                    parsed_messages.append(parsed_msg)
            except Exception as e:
                self._add_warning(
                    f"Failed to parse message {msg_data.get('uuid')}: {e}",
                    field="message",
                )
                continue

        # Convert non-conversational messages
        for msg_data in non_conversational_messages:
            try:
                parsed_msg = self._convert_non_conversational_to_parsed_message(
                    msg_data
                )
                if parsed_msg:
                    parsed_messages.append(parsed_msg)
            except Exception as e:
                self._add_warning(
                    f"Failed to parse non-conversational message {msg_data.get('uuid')}: {e}",
                    field="message",
                )
                continue

        # Sort ALL by timestamp
        parsed_messages.sort(key=lambda m: m.timestamp)

        # Get last message timestamp for validation
        last_message_timestamp = None
        if parsed_messages:
            last_message_timestamp = parsed_messages[-1].timestamp

        # Calculate new state
        new_offset = file_size
        new_line = last_line + len(raw_messages)
        partial_hash = calculate_partial_hash(file_path, new_offset)

        logger.info(
            f"Incremental parse complete: {len(parsed_messages)} new messages, "
            f"new offset {new_offset} (line {new_line})"
        )

        return IncrementalParseResult(
            new_messages=parsed_messages,
            last_processed_offset=new_offset,
            last_processed_line=new_line,
            file_size_bytes=file_size,
            partial_hash=partial_hash,
            last_message_timestamp=last_message_timestamp,
        )

    def _parse_lines_from_offset(
        self, file_path: Path, start_offset: int, start_line: int
    ) -> list[dict[str, Any]]:
        """
        Parse lines from a specific byte offset in the file.

        Args:
            file_path: Path to the JSONL file
            start_offset: Byte offset to start reading from
            start_line: Line number to start from (for logging only)

        Returns:
            List of parsed JSON objects from new lines only

        Note:
            Skips invalid lines and logs warnings rather than failing.
        """
        messages = []
        line_num = start_line

        try:
            with file_path.open("r", encoding="utf-8") as f:
                # Seek to the last processed offset
                f.seek(start_offset)

                # Read only new lines from this point
                for line in f:
                    line_num += 1
                    line = line.strip()

                    if not line:
                        continue

                    try:
                        data = json.loads(line)
                        messages.append(data)
                    except json.JSONDecodeError as e:
                        self._add_warning(
                            f"Skipping invalid JSON: {e}",
                            line_number=line_num,
                            context=line[:100] if line else None,
                        )
                        continue

        except (OSError, UnicodeDecodeError) as e:
            raise ParseFormatError(f"Cannot read file {file_path}: {e}") from e

        return messages

    def _parse_all_lines(self, file_path: Path) -> list[dict[str, Any]]:
        """
        Parse all lines from a JSONL file.

        Args:
            file_path: Path to the JSONL file

        Returns:
            List of parsed JSON objects

        Note:
            Skips invalid lines and logs warnings rather than failing.
        """
        messages = []
        line_num = 0

        try:
            with file_path.open("r", encoding="utf-8") as f:
                for line in f:
                    line_num += 1
                    line = line.strip()

                    if not line:
                        continue

                    try:
                        data = json.loads(line)
                        messages.append(data)
                    except json.JSONDecodeError as e:
                        self._add_warning(
                            f"Skipping invalid JSON: {e}",
                            line_number=line_num,
                            context=line[:100] if line else None,
                        )
                        continue

        except (OSError, UnicodeDecodeError) as e:
            raise ParseFormatError(f"Cannot read file {file_path}: {e}") from e

        return messages

    def _build_message_thread(
        self, raw_messages: list[dict[str, Any]]
    ) -> list[ParsedMessage]:
        """
        Build conversation thread from raw messages.

        This method:
        1. Processes ALL message types (conversational and non-conversational)
        2. Reconstructs the message thread using parentUuid
        3. Matches tool calls with their results
        4. Converts to ParsedMessage objects

        Args:
            raw_messages: List of raw message dictionaries

        Returns:
            List of ParsedMessage objects in chronological order
        """
        # Separate conversational from non-conversational messages
        conversational_types = {"user", "assistant"}

        conversation_messages = [
            msg
            for msg in raw_messages
            if msg.get("type") in conversational_types
            and msg.get("message", {}).get("role") in ("user", "assistant")
        ]

        non_conversational_messages = [
            msg for msg in raw_messages if msg.get("type") not in conversational_types
        ]

        # Match tool calls with results (only for conversational messages)
        tool_result_map = match_tool_calls_with_results(conversation_messages)
        usage_owners = self._usage_owners(conversation_messages)

        # Convert conversational messages
        parsed_messages = []

        for msg_data in conversation_messages:
            try:
                parsed_msg = self._convert_to_parsed_message(
                    msg_data, tool_result_map, usage_owners
                )
                if parsed_msg:
                    parsed_messages.append(parsed_msg)
            except Exception as e:
                self._add_warning(
                    f"Failed to parse message {msg_data.get('uuid')}: {e}",
                    field="message",
                )
                continue

        # Convert non-conversational messages
        for msg_data in non_conversational_messages:
            try:
                parsed_msg = self._convert_non_conversational_to_parsed_message(
                    msg_data
                )
                if parsed_msg:
                    parsed_messages.append(parsed_msg)
            except Exception as e:
                self._add_warning(
                    f"Failed to parse non-conversational message {msg_data.get('uuid')}: {e}",
                    field="message",
                )
                continue

        if not parsed_messages:
            self._add_warning("No messages found in log")

        # Sort ALL by timestamp
        parsed_messages.sort(key=lambda m: m.timestamp)

        return parsed_messages

    def _convert_to_parsed_message(
        self,
        msg_data: dict[str, Any],
        tool_result_map: dict[str, dict[str, Any]],
        usage_owners: Optional[set[int]] = None,
    ) -> Optional[ParsedMessage]:
        """
        Convert a raw message to ParsedMessage.

        Args:
            msg_data: Raw message dictionary
            tool_result_map: Mapping of tool_use_id to result data

        Returns:
            ParsedMessage object, or None if conversion fails
        """
        message = msg_data.get("message", {})
        role = message.get("role")
        content = message.get("content", "")

        # Extract timestamp
        timestamp_str = msg_data.get("timestamp")
        if not timestamp_str:
            self._add_warning(
                f"Message {msg_data.get('uuid')} missing timestamp",
                field="timestamp",
            )
            return None

        try:
            timestamp = parse_iso_timestamp(timestamp_str)
        except ValueError as e:
            self._add_warning(
                f"Invalid timestamp in message {msg_data.get('uuid')}: {e}",
                field="timestamp",
            )
            return None

        # Extract text content
        text_content = extract_text_content(content)

        # Extract thinking content (assistant messages only)
        thinking_content = None
        thinking_metadata = None
        if role == "assistant":
            thinking_content = extract_thinking_content(content)
            # Thinking settings and cost for this turn. Older logs carry a
            # thinkingMetadata object; newer ones put effort and the measured
            # duration on the record itself.
            raw_thinking_meta = msg_data.get("thinkingMetadata")
            collected: dict[str, Any] = {}
            if raw_thinking_meta:
                collected["level"] = raw_thinking_meta.get("level")
                collected["disabled"] = raw_thinking_meta.get("disabled", False)
            if msg_data.get("effort"):
                collected["effort"] = msg_data["effort"]
            if msg_data.get("thinkingDurationMs") is not None:
                collected["duration_ms"] = msg_data["thinkingDurationMs"]
            thinking_metadata = collected or None

        # Extract model info and stop_reason (assistant messages only)
        model = message.get("model")
        stop_reason = message.get("stop_reason")  # end_turn, max_tokens, tool_use

        # Extract tool calls (assistant messages only)
        tool_calls = []
        if role == "assistant" and isinstance(content, list):
            for item in content:
                if isinstance(item, dict) and item.get("type") == "tool_use":
                    tool_call = self._extract_tool_call(item, tool_result_map)
                    if tool_call:
                        tool_calls.append(tool_call)

        # Extract code changes from this message's tool calls
        code_changes = self._detect_code_changes(tool_calls)

        # Extract token usage (assistant messages only)
        # Usage is repeated on every record of an API message; only the
        # record that owns it reports it (see _usage_owners).
        usage = message.get("usage", {})
        token_usage = None
        if usage and (usage_owners is None or id(msg_data) in usage_owners):
            token_usage = {
                "input_tokens": usage.get("input_tokens", 0),
                "output_tokens": usage.get("output_tokens", 0),
                "cache_creation_tokens": usage.get("cache_creation_input_tokens", 0),
                "cache_read_tokens": usage.get("cache_read_input_tokens", 0),
            }

        # Phase 0: Type system alignment with aiobscura
        # Map role to author_role
        author_role = self._map_role_to_author_role(role)

        # Derive message_type from role and tool_calls
        message_type = self._derive_message_type(role, tool_calls)

        # Dual timestamps: emitted_at is when message was produced, observed_at is now
        emitted_at = timestamp
        observed_at = datetime.now()

        return ParsedMessage(
            role=role,
            content=text_content,
            timestamp=timestamp,
            model=model,
            tool_calls=tool_calls,
            token_usage=token_usage,
            thinking_content=thinking_content,
            code_changes=code_changes,
            stop_reason=stop_reason,
            thinking_metadata=thinking_metadata,
            author_role=author_role,
            message_type=message_type,
            emitted_at=emitted_at,
            observed_at=observed_at,
            raw_data=msg_data,
        )

    def _convert_non_conversational_to_parsed_message(
        self, msg_data: dict[str, Any]
    ) -> Optional[ParsedMessage]:
        """
        Convert non-conversational messages to ParsedMessage.

        Handles: summary, file-history-snapshot, system (all subtypes),
        queue-operation, error, overloaded_error.

        Args:
            msg_data: Raw message dictionary

        Returns:
            ParsedMessage object, or None if conversion fails
        """
        msg_type = msg_data.get("type")
        subtype = msg_data.get("subtype")

        if msg_type in self._BOOKKEEPING_RECORD_TYPES:
            return None

        # Extract timestamp with fallbacks
        timestamp_str = msg_data.get("timestamp") or self._fallback_timestamp(msg_data)
        timestamp: datetime
        if not timestamp_str:
            timestamp = datetime.now(timezone.utc)
            if not self._missing_timestamp_warned:
                self._add_warning(
                    "Non-conversational messages missing timestamp; using observed time",
                    field="timestamp",
                )
                self._missing_timestamp_warned = True
        else:
            try:
                timestamp = parse_iso_timestamp(timestamp_str)
            except ValueError as e:
                self._add_warning(
                    f"Invalid timestamp in message {msg_data.get('uuid')}: {e}",
                    field="timestamp",
                )
                return None

        # Determine author_role and message_type based on raw type
        author_role = "system"  # Default for all non-conversational
        message_type = "context"  # Default
        content = ""

        if msg_type == "summary":
            message_type = "summary"
            content = msg_data.get("summary", "")

        elif msg_type == "file-history-snapshot":
            message_type = "context"
            # Store snapshot data as JSON string
            snapshot = msg_data.get("snapshot", {})
            content = json.dumps(snapshot, indent=2)

        elif msg_type == "system":
            if subtype == "compact_boundary":
                message_type = "context"
                meta = msg_data.get("compactMetadata", {})
                content = (
                    f"Compaction: trigger={meta.get('trigger')}, "
                    f"pre_tokens={meta.get('preTokens')}"
                )
            elif subtype == "api_error":
                message_type = "error"
                content = msg_data.get("content", "API Error")
            elif subtype in ("local_command", "stop_hook_summary", "informational"):
                message_type = "context"
                content = msg_data.get("content", "")
            else:
                # Generic system message
                message_type = "context"
                content = msg_data.get("content", "")

        elif msg_type == "queue-operation":
            message_type = "context"
            operation = msg_data.get("operation", "unknown")
            msg_content = msg_data.get("content", "")
            content = f"Queue: {operation}"
            if msg_content:
                content = f"{content} - {msg_content}"

        elif msg_type in ("error", "overloaded_error"):
            message_type = "error"
            content = msg_data.get("content", msg_data.get("message", "Unknown error"))
            if msg_type == "overloaded_error":
                content = f"[OVERLOADED] {content}"

        else:
            # Unknown type - log warning and skip
            self._add_warning(
                f"Unknown non-conversational message type: {msg_type}",
                field="type",
            )
            return None

        # Dual timestamps
        emitted_at = timestamp
        observed_at = datetime.now()

        return ParsedMessage(
            content=content,
            timestamp=timestamp,
            role=None,  # Non-conversational messages have no role
            tool_calls=[],
            code_changes=[],
            entities={},
            author_role=author_role,
            message_type=message_type,
            emitted_at=emitted_at,
            observed_at=observed_at,
            raw_data=msg_data,
        )

    def _fallback_timestamp(self, msg_data: dict[str, Any]) -> Optional[str]:
        """Infer timestamps for non-conversational records when missing."""
        msg_type = msg_data.get("type")
        if msg_type == "file-history-snapshot":
            snapshot = msg_data.get("snapshot", {})
            if isinstance(snapshot, dict):
                snapshot_ts = snapshot.get("timestamp")
                if snapshot_ts:
                    return str(snapshot_ts)
                backups = snapshot.get("trackedFileBackups", {})
                if isinstance(backups, dict):
                    backup_times = [
                        str(entry["backupTime"])
                        for entry in backups.values()
                        if isinstance(entry, dict) and entry.get("backupTime")
                    ]
                    if backup_times:
                        return max(backup_times)
        return None

    def _map_role_to_author_role(self, role: str) -> str:
        """
        Map OpenAI-style role to aiobscura AuthorRole.

        Mapping:
        - user → human (human user input)
        - assistant → assistant (LLM response)
        - system → system (system prompts/context)

        Args:
            role: The message role (user, assistant, system)

        Returns:
            AuthorRole value as string
        """
        role_mapping = {
            "user": "human",
            "assistant": "assistant",
            "system": "system",
        }
        return role_mapping.get(role, "assistant")

    def _derive_message_type(self, role: str, tool_calls: list[ToolCall]) -> str:
        """
        Derive MessageType from role and tool_calls presence.

        Logic:
        - user role → prompt
        - system role → context
        - assistant with tool_calls → tool_call
        - assistant without tool_calls → response

        Args:
            role: The message role
            tool_calls: List of tool calls in the message

        Returns:
            MessageType value as string
        """
        if role == "user":
            return "prompt"
        elif role == "system":
            return "context"
        elif role == "assistant":
            if tool_calls:
                return "tool_call"
            return "response"
        return "response"

    def _finish_open_api_message(
        self,
        file_path: Path,
        raw_lines: list[dict[str, Any]],
        offset: int,
        line: int,
    ) -> tuple[list[dict[str, Any]], int, int, bool]:
        """Extend a chunk so it does not end inside an API message.

        Logs written before ``apiBlockIndex`` existed give no way to tell,
        from one record, whether it is the first block of its API message.
        Usage ownership there depends on having seen the earlier blocks, so
        a message split across two chunks would be counted twice. Reading
        on to the message's last record keeps each message in one chunk.

        Returns ``(raw_lines, offset, line, is_eof)`` like
        ``_parse_lines_limited``.
        """
        window = self._API_MESSAGE_LOOKAHEAD_LINES
        open_ids = {
            record["message"].get("id")
            for record in raw_lines[-window:]
            if record.get("type") == "assistant"
            and "apiBlockIndex" not in record
            and isinstance(record.get("message"), dict)
        } - {None}
        if not open_ids:
            return raw_lines, offset, line, False

        ahead, _, _, _ = self._parse_lines_limited(file_path, offset, line, window)
        continuing = [
            index
            for index, record in enumerate(ahead)
            if record.get("type") == "assistant"
            and isinstance(record.get("message"), dict)
            and record["message"].get("id") in open_ids
        ]
        if not continuing:
            return raw_lines, offset, line, False

        extra, new_offset, new_line, is_eof = self._parse_lines_limited(
            file_path, offset, line, continuing[-1] + 1
        )
        return raw_lines + extra, new_offset, new_line, is_eof

    @staticmethod
    def _usage_owners(records: list[dict[str, Any]]) -> set[int]:
        """Pick the one record per API message that reports its token usage.

        Claude Code writes one record per content block and repeats the API
        message's ``usage`` on each, so summing every record overstates
        tokens by the number of blocks. The owner is the record for the
        first block: ``apiBlockIndex == 0`` where the log has that field,
        which holds no matter how a file is split into chunks or appended
        to. Older logs have no index, so there the first record seen with a
        given message id owns it; ``_finish_open_api_message`` keeps such a
        message within one chunk.

        Returns the ``id()`` of each owning record.
        """
        owners: set[int] = set()
        seen_message_ids: set[str] = set()
        for record in records:
            message = record.get("message")
            if not isinstance(message, dict) or not message.get("usage"):
                continue
            message_id = message.get("id")
            block_index = record.get("apiBlockIndex")
            if block_index is not None:
                is_first_block = block_index == 0
            else:
                is_first_block = not message_id or message_id not in seen_message_ids
            if message_id:
                seen_message_ids.add(message_id)
            if is_first_block:
                owners.add(id(record))
        return owners

    @staticmethod
    def _unanswered_tool_use_ids(
        records: list[dict[str, Any]], tool_result_map: dict[str, dict[str, Any]]
    ) -> set[str]:
        """Return ids of tool calls in *records* that have no result yet."""
        unanswered: set[str] = set()
        for record in records:
            content = (record.get("message") or {}).get("content")
            if not isinstance(content, list):
                continue
            for item in content:
                if isinstance(item, dict) and item.get("type") == "tool_use":
                    tool_use_id = item.get("id")
                    if tool_use_id and tool_use_id not in tool_result_map:
                        unanswered.add(tool_use_id)
        return unanswered

    def _peek_tool_results(
        self, file_path: Path, offset: int, tool_use_ids: set[str]
    ) -> dict[str, dict[str, Any]]:
        """Find results for *tool_use_ids* that lie beyond this chunk.

        A chunk boundary can fall between a tool call and its result. The
        result is then read ahead, without moving the cursor, so the call is
        complete in the chunk that owns it. The record holding the result is
        still parsed as a message by the next chunk.

        The scan stops when every id is answered or after
        ``_TOOL_RESULT_LOOKAHEAD_LINES`` lines. Only lines that mention a
        tool result are decoded, so the cost is a string search per line.
        """
        found: dict[str, dict[str, Any]] = {}
        if not tool_use_ids:
            return found
        try:
            with file_path.open("r", encoding="utf-8") as f:
                f.seek(offset)
                for _ in range(self._TOOL_RESULT_LOOKAHEAD_LINES):
                    line = f.readline()
                    if not line:
                        break
                    if '"tool_result"' not in line:
                        continue
                    try:
                        record = json.loads(line)
                    except json.JSONDecodeError:
                        continue  # partial trailing line; a later pass has it
                    if not isinstance(record, dict):
                        continue
                    for tool_use_id, result in match_tool_calls_with_results(
                        [record]
                    ).items():
                        if tool_use_id in tool_use_ids:
                            found[tool_use_id] = result
                    if len(found) == len(tool_use_ids):
                        break
        except (OSError, UnicodeDecodeError):
            return found
        return found

    def _extract_tool_call(
        self, tool_use_item: dict[str, Any], tool_result_map: dict[str, dict[str, Any]]
    ) -> Optional[ToolCall]:
        """
        Extract a tool call with its result.

        Args:
            tool_use_item: Tool use content item from assistant message
            tool_result_map: Mapping of tool_use_id to result data

        Returns:
            ToolCall object, or None if extraction fails
        """
        tool_use_id = tool_use_item.get("id")
        tool_name = tool_use_item.get("name")
        tool_input = tool_use_item.get("input", {})

        if not tool_use_id or not tool_name:
            self._add_warning(
                "Tool call missing id or name",
                field="tool_use",
            )
            return None

        # Look up result
        # A call with no result yet (still running, or interrupted) has
        # result None, which is distinct from a result that is empty.
        result_item = tool_result_map.get(tool_use_id)
        if result_item is None:
            result_content = None
            is_error = False
        else:
            result_content = result_item.get("content", "")
            is_error = result_item.get("is_error", False)

        return ToolCall(
            tool_name=tool_name,
            parameters=tool_input,
            result=result_content,
            success=not is_error,
            timestamp=None,  # Timestamp is on the message level
        )

    def _detect_code_changes(self, tool_calls: list[ToolCall]) -> list[CodeChange]:
        """
        Detect code changes from tool calls.

        Looks for Edit and Write tool calls and extracts file change information.

        Args:
            tool_calls: List of all tool calls from the conversation

        Returns:
            List of CodeChange objects
        """
        code_changes = []

        def _diff_counts(old_text: str, new_text: str) -> tuple[int, int]:
            """Return (added, deleted) line counts using ndiff."""
            added = deleted = 0
            for line in difflib.ndiff(old_text.splitlines(), new_text.splitlines()):
                if line.startswith("+ "):
                    added += 1
                elif line.startswith("- "):
                    deleted += 1
            return added, deleted

        for tool_call in tool_calls:
            tool_name = tool_call.tool_name

            # Edit tool
            if tool_name == "Edit":
                file_path = tool_call.parameters.get("file_path")
                old_string = tool_call.parameters.get("old_string", "")
                new_string = tool_call.parameters.get("new_string", "")

                if file_path:
                    added, deleted = _diff_counts(old_string or "", new_string or "")
                    code_changes.append(
                        CodeChange(
                            file_path=file_path,
                            change_type="edit",
                            old_content=old_string,
                            new_content=new_string,
                            lines_added=added,
                            lines_deleted=deleted,
                        )
                    )

            # Write tool
            elif tool_name == "Write":
                file_path = tool_call.parameters.get("file_path")
                content = tool_call.parameters.get("content", "")

                if file_path:
                    added = len(content.splitlines()) if content else 0
                    code_changes.append(
                        CodeChange(
                            file_path=file_path,
                            change_type="create",
                            old_content=None,
                            new_content=content,
                            lines_added=added,
                            lines_deleted=0,
                        )
                    )

        return code_changes

    def _extract_metadata_records(
        self, raw_messages: list[dict[str, Any]]
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """
        Extract summary and compaction metadata records from raw messages.

        Args:
            raw_messages: List of raw message dictionaries

        Returns:
            Tuple of (summaries, compaction_events)
            - summaries: List of {summary, summary_type, last_user_message_id, num_exchanges, timestamp} dicts
            - compaction_events: List of {timestamp, trigger, pre_tokens} dicts
        """
        summaries = []
        compaction_events = []

        for msg in raw_messages:
            msg_type = msg.get("type")

            # Capture summaries
            if msg_type == "summary":
                summaries.append(
                    {
                        "summary": msg.get("summary", ""),
                        "summary_type": "auto",  # Claude Code summaries are auto-generated
                        "last_user_message_id": msg.get("leafUuid", ""),
                        "num_exchanges": 0,  # Not available in raw data
                        "timestamp": msg.get("timestamp"),
                    }
                )
                continue

            # Capture compaction boundaries
            if msg_type == "system" and msg.get("subtype") == "compact_boundary":
                metadata = msg.get("compactMetadata", {})
                compaction_events.append(
                    {
                        "timestamp": msg.get("timestamp"),
                        "trigger": metadata.get("trigger"),
                        "pre_tokens": metadata.get("preTokens"),
                    }
                )
                continue

        return summaries, compaction_events

    # Backward-compatible delegates to plan_extraction module
    def _is_plan_file_path(self, file_path: str) -> bool:
        """Delegate to plan_extraction.is_plan_file_path."""
        return is_plan_file_path(file_path)

    def _detect_plan_mode_entry(self, content: str) -> Optional[str]:
        """Delegate to plan_extraction.detect_plan_mode_entry."""
        return detect_plan_mode_entry(content)
