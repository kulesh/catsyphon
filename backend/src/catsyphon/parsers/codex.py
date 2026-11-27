"""
OpenAI Codex conversation log parser.

Codex stores JSONL session logs under ~/.codex/sessions/YYYY/MM/DD/*.jsonl.
Each line contains a JSON object with a `type` and `payload`.
Key record types:
- session_meta: session id, cwd, cli_version, model_provider, originator, git
- turn_context: the model and settings for the turn that follows
- response_item: messages, reasoning, tool calls and their outputs
- event_msg: token counts, and how each command, patch and MCP call ended
"""

import json
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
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
from catsyphon.parsers.types import ProbeResult
from catsyphon.parsers.utils import parse_iso_timestamp

logger = logging.getLogger(__name__)


@dataclass
class _CodexRecord:
    timestamp: datetime
    type: str
    payload: dict[str, Any]


@dataclass
class _CallOutcome:
    """What is known about how one tool call ended."""

    answered: bool = False
    result: Optional[str] = None
    success: bool = True
    code_changes: list[CodeChange] = field(default_factory=list)


class CodexParser:
    """Parser for OpenAI Codex JSONL session logs."""

    # How far past a chunk to look for the results of its tool calls.
    _OUTCOME_LOOKAHEAD_LINES = 5000

    # How far before a chunk to look for the model and token total in force.
    _STATE_LOOKBEHIND_BYTES = 2_000_000

    def __init__(self) -> None:
        self._metadata = ParserMetadata(
            name="codex",
            version="1.0.0",
            supported_formats=[".jsonl"],
            capabilities={
                ParserCapability.BATCH,
                ParserCapability.INCREMENTAL,
                ParserCapability.STREAMING,
            },
            priority=60,  # Slightly above Claude to favor explicit Codex logs
            description="Parser for OpenAI Codex session logs",
        )

    @property
    def metadata(self) -> ParserMetadata:
        return self._metadata

    def _iter_sample_lines(self, file_path: Path, max_lines: int = 80) -> list[str]:
        """Read up to N lines to keep can_parse lightweight."""
        lines: list[str] = []
        with file_path.open("r", encoding="utf-8", errors="ignore") as f:
            for idx, line in enumerate(f):
                if idx >= max_lines:
                    break
                if line.strip():
                    lines.append(line)
        return lines

    def can_parse(self, file_path: Path) -> bool:
        return self.probe(file_path).can_parse

    def probe(self, file_path: Path) -> ProbeResult:
        if file_path.suffix.lower() != ".jsonl":
            return ProbeResult(can_parse=False, confidence=0.0, reasons=["not .jsonl"])
        if not file_path.is_file():
            return ProbeResult(
                can_parse=False, confidence=0.0, reasons=["file missing or unreadable"]
            )

        reasons: list[str] = []
        confidence = 0.25

        for line in self._iter_sample_lines(file_path):
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue

            rec_type = data.get("type")
            payload = data.get("payload") or {}
            if rec_type == "session_meta":
                origin = payload.get("originator", "") or payload.get("source", "")
                if "codex" in origin:
                    reasons.append("originator=codex")
                    return ProbeResult(can_parse=True, confidence=0.9, reasons=reasons)
                if payload.get("model_provider") in {"openai", "openai-codex"}:
                    reasons.append("model_provider=openai")
                    confidence = max(confidence, 0.8)
            if rec_type in {"response_item", "event_msg"} and payload.get("type"):
                # Heuristic: Codex message scaffolding
                if "content" in payload or "message" in payload:
                    reasons.append("response_item scaffold found")
                    confidence = max(confidence, 0.6)

        return ProbeResult(
            can_parse=bool(reasons), confidence=confidence, reasons=reasons
        )

    # ------------------------------------------------------------------
    # Deprecated: IncrementalParser protocol (ADR-003)
    # Use parse_metadata() + parse_messages() instead (ADR-009).
    # ------------------------------------------------------------------

    def supports_incremental(self, file_path: Path) -> bool:
        """.. deprecated:: ADR-009
        Use ``parse_messages(offset=N)`` instead.
        """
        return self.can_parse(file_path)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _record_from_line(
        self, line: str, file_path: Optional[Path] = None
    ) -> Optional[_CodexRecord]:
        """Parse a single JSONL line into a _CodexRecord."""
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            if file_path:
                logger.debug("Skipping invalid JSON line in %s", file_path)
            return None

        ts = data.get("timestamp")
        try:
            ts_dt = parse_iso_timestamp(ts) if ts else datetime.now(UTC)
        except ValueError:
            ts_dt = datetime.now(UTC)

        return _CodexRecord(
            timestamp=ts_dt,
            type=data.get("type", ""),
            payload=data.get("payload") or {},
        )

    def _load_records(self, file_path: Path) -> list[_CodexRecord]:
        records: list[_CodexRecord] = []
        with file_path.open("r", encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                rec = self._record_from_line(line, file_path=file_path)
                if rec:
                    records.append(rec)
        return records

    # ------------------------------------------------------------------
    # Record interpretation
    #
    # A rollout file tells each story twice: ``response_item`` records are
    # the items exchanged with the model, and ``event_msg`` records are the
    # UI's running commentary on the same items. Messages and reasoning are
    # read from ``response_item`` only. ``event_msg`` supplies what the items
    # lack: token counts, and how each tool call ended.
    # ------------------------------------------------------------------

    @staticmethod
    def _is_tool_call(payload: dict[str, Any]) -> bool:
        return str(payload.get("type", "")).endswith("_call")

    @staticmethod
    def _tool_name(payload: dict[str, Any]) -> str:
        name = payload.get("name")
        if isinstance(name, str) and name:
            return name
        # Built-in tools carry no name: web_search_call, local_shell_call.
        return str(payload["type"]).removesuffix("_call")

    @staticmethod
    def _tool_parameters(payload: dict[str, Any]) -> dict[str, Any]:
        if "arguments" in payload:  # function_call: a JSON-encoded string
            raw = payload["arguments"]
            try:
                decoded = json.loads(raw) if isinstance(raw, str) else raw
            except json.JSONDecodeError:
                decoded = None
            return decoded if isinstance(decoded, dict) else {"arguments": raw}
        if "input" in payload:  # custom_tool_call: free-form text, e.g. a patch
            return {"input": payload["input"]}
        action = payload.get("action")
        if isinstance(action, dict):  # web_search_call, local_shell_call
            return dict(action)
        return {}

    @staticmethod
    def _output_text(output: Any) -> Optional[str]:
        if output is None or isinstance(output, str):
            return output
        if isinstance(output, list):
            return "\n".join(
                str(item.get("text", "")) if isinstance(item, dict) else str(item)
                for item in output
            )
        return json.dumps(output)

    @staticmethod
    def _code_changes(changes: Any) -> list[CodeChange]:
        """Turn a ``patch_apply_end`` change set into code changes."""
        kinds = {"add": "create", "update": "edit", "delete": "delete"}
        code_changes: list[CodeChange] = []
        if not isinstance(changes, dict):
            return code_changes
        for path, change in changes.items():
            if not isinstance(change, dict):
                continue
            kind = str(change.get("type", "update"))
            added = deleted = 0
            diff = change.get("unified_diff")
            if isinstance(diff, str):
                for line in diff.splitlines():
                    if line.startswith("+") and not line.startswith("+++"):
                        added += 1
                    elif line.startswith("-") and not line.startswith("---"):
                        deleted += 1
            elif isinstance(change.get("content"), str):
                lines = len(change["content"].splitlines())
                added, deleted = (0, lines) if kind == "delete" else (lines, 0)
            code_changes.append(
                CodeChange(
                    file_path=str(path),
                    change_type=kinds.get(kind, "edit"),
                    lines_added=added,
                    lines_deleted=deleted,
                )
            )
        return code_changes

    @classmethod
    def _collect_outcomes(
        cls, records: list[_CodexRecord], outcomes: dict[str, _CallOutcome]
    ) -> None:
        """Record, per call id, the output and how the call ended."""
        for rec in records:
            payload = rec.payload
            call_id = payload.get("call_id")
            if not isinstance(call_id, str):
                continue
            p_type = str(payload.get("type", ""))
            outcome = outcomes.setdefault(call_id, _CallOutcome())
            if rec.type == "response_item" and p_type.endswith("_call_output"):
                outcome.answered = True
                outcome.result = cls._output_text(payload.get("output"))
            elif rec.type == "event_msg" and p_type == "exec_command_end":
                exit_code = payload.get("exit_code")
                if exit_code is not None:
                    outcome.success = exit_code == 0
            elif rec.type == "event_msg" and p_type == "patch_apply_end":
                if payload.get("success") is not None:
                    outcome.success = bool(payload["success"])
                outcome.code_changes = cls._code_changes(payload.get("changes"))
            elif rec.type == "event_msg" and p_type == "mcp_tool_call_end":
                result = payload.get("result")
                if isinstance(result, dict):
                    ok = result.get("Ok")
                    outcome.success = isinstance(ok, dict) and not ok.get("isError")

    @staticmethod
    def _usage_delta(
        total: dict[str, Any], previous: Optional[dict[str, Any]], last: Any
    ) -> Optional[dict[str, int]]:
        """Usage added since the previous ``token_count`` event.

        The events report a running total and are re-sent when nothing has
        changed, so the difference between consecutive totals is the only
        figure that adds up. When the previous total is unknown, the
        event's own ``last_token_usage`` stands in for the difference.

        OpenAI counts cached tokens inside ``input_tokens``; they are split
        out here so that input, cache read and output are disjoint, as they
        are for Claude Code.
        """
        keys = (
            "input_tokens",
            "cached_input_tokens",
            "cache_write_input_tokens",
            "output_tokens",
            "reasoning_output_tokens",
        )
        if previous is None:
            source = last if isinstance(last, dict) else {}
            delta = {k: int(source.get(k) or 0) for k in keys}
        else:
            delta = {
                k: int(total.get(k) or 0) - int(previous.get(k) or 0) for k in keys
            }
            if any(value < 0 for value in delta.values()):
                # The total restarted (a resumed session): count from zero.
                delta = {k: int(total.get(k) or 0) for k in keys}
        if not any(delta.values()):
            return None
        return {
            "input_tokens": delta["input_tokens"] - delta["cached_input_tokens"],
            "output_tokens": delta["output_tokens"],
            "cache_read_tokens": delta["cached_input_tokens"],
            "cache_creation_tokens": delta["cache_write_input_tokens"],
            "reasoning_output_tokens": delta["reasoning_output_tokens"],
        }

    def _build_messages(
        self,
        records: list[_CodexRecord],
        outcomes: Optional[dict[str, _CallOutcome]] = None,
        model: Optional[str] = None,
        usage_total: Optional[dict[str, Any]] = None,
    ) -> list[ParsedMessage]:
        """Turn records into messages.

        ``outcomes`` may already hold results found beyond these records.
        ``model`` and ``usage_total`` are the model in force and the running
        token total just before the first record, when the records do not
        start at the beginning of the file.
        """
        outcomes = {} if outcomes is None else outcomes
        self._collect_outcomes(records, outcomes)

        messages: list[ParsedMessage] = []
        last_assistant: Optional[ParsedMessage] = None
        unassigned_usage: Optional[dict[str, int]] = None
        unassigned_at: Optional[datetime] = None

        def credit(message: ParsedMessage, usage: dict[str, int]) -> None:
            if message.token_usage is None:
                message.token_usage = dict(usage)
            else:
                for key, value in usage.items():
                    message.token_usage[key] = message.token_usage.get(key, 0) + value

        def add_assistant(message: ParsedMessage) -> None:
            nonlocal last_assistant, unassigned_usage
            if unassigned_usage:
                credit(message, unassigned_usage)
                unassigned_usage = None
            messages.append(message)
            last_assistant = message

        for rec in records:
            payload = rec.payload
            p_type = payload.get("type")

            if rec.type == "turn_context":
                model = payload.get("model") or model

            elif rec.type == "event_msg" and p_type == "token_count":
                info = payload.get("info")
                total = (
                    info.get("total_token_usage") if isinstance(info, dict) else None
                )
                if not isinstance(info, dict) or not isinstance(total, dict):
                    continue
                usage = self._usage_delta(
                    total, usage_total, info.get("last_token_usage")
                )
                usage_total = total
                if usage is None:
                    continue
                if last_assistant is not None:
                    credit(last_assistant, usage)
                elif unassigned_usage is None:
                    unassigned_usage, unassigned_at = usage, rec.timestamp
                else:
                    for key, value in usage.items():
                        unassigned_usage[key] += value

            elif rec.type != "response_item":
                continue

            elif p_type == "message":
                role = payload.get("role")
                if role not in {"user", "assistant"}:
                    continue
                text_parts = []
                thinking_parts = []
                for item in payload.get("content") or []:
                    if isinstance(item, dict):
                        if item.get("type") in {"input_text", "output_text"}:
                            text_parts.append(item.get("text", ""))
                        elif item.get("type") == "reasoning":
                            thinking_parts.append(item.get("text", ""))
                    elif isinstance(item, str):
                        text_parts.append(item)
                message = ParsedMessage(
                    role=role,
                    content="\n".join([p for p in text_parts if p]),
                    timestamp=rec.timestamp,
                    tool_calls=[],
                    code_changes=[],
                    entities={},
                    model=(
                        (payload.get("model") or model) if role == "assistant" else None
                    ),
                    thinking_content=(
                        "\n".join(thinking_parts) if thinking_parts else None
                    ),
                )
                if role == "assistant":
                    add_assistant(message)
                else:
                    messages.append(message)

            elif p_type == "reasoning":
                # Reasoning summaries belong to the assistant message before them.
                reasoning_texts = [
                    item.get("text", "")
                    for item in payload.get("summary") or []
                    if isinstance(item, dict) and item.get("type") == "summary_text"
                ]
                if messages and reasoning_texts:
                    last = messages[-1]
                    existing = last.thinking_content or ""
                    joiner = "\n\n" if existing else ""
                    last.thinking_content = f"{existing}{joiner}" + "\n".join(
                        reasoning_texts
                    )

            elif self._is_tool_call(payload):
                outcome = outcomes.get(str(payload.get("call_id")), _CallOutcome())
                add_assistant(
                    ParsedMessage(
                        role="assistant",
                        content="",
                        timestamp=rec.timestamp,
                        tool_calls=[
                            ToolCall(
                                tool_name=self._tool_name(payload),
                                parameters=self._tool_parameters(payload),
                                result=outcome.result,
                                success=outcome.success,
                                timestamp=rec.timestamp,
                            )
                        ],
                        code_changes=list(outcome.code_changes),
                        entities={},
                        model=model,
                    )
                )

        if unassigned_usage and unassigned_at:
            # Usage with no assistant record in reach; keep the count anyway.
            messages.append(
                ParsedMessage(
                    role="system",
                    content="Token usage",
                    timestamp=unassigned_at,
                    token_usage=unassigned_usage,
                )
            )
        return messages

    def _unanswered_call_ids(self, records: list[_CodexRecord]) -> set[str]:
        outcomes: dict[str, _CallOutcome] = {}
        self._collect_outcomes(records, outcomes)
        return {
            str(rec.payload["call_id"])
            for rec in records
            if rec.type == "response_item"
            and self._is_tool_call(rec.payload)
            and isinstance(rec.payload.get("call_id"), str)
            and not outcomes.get(rec.payload["call_id"], _CallOutcome()).answered
        }

    def _peek_outcomes(
        self, file_path: Path, offset: int, call_ids: set[str]
    ) -> dict[str, _CallOutcome]:
        """Find, beyond a chunk, how the chunk's unanswered calls ended.

        The cursor does not move. The scan stops once every call has its
        output or after ``_OUTCOME_LOOKAHEAD_LINES`` lines.
        """
        outcomes: dict[str, _CallOutcome] = {}
        if not call_ids:
            return outcomes
        with file_path.open("r", encoding="utf-8") as f:
            f.seek(offset)
            for _ in range(self._OUTCOME_LOOKAHEAD_LINES):
                line = f.readline()
                if not line:
                    break
                if '_output"' not in line and '_end"' not in line:
                    continue
                rec = self._record_from_line(line)
                if rec is None or rec.payload.get("call_id") not in call_ids:
                    continue
                self._collect_outcomes([rec], outcomes)
                if all(
                    outcomes.get(call_id, _CallOutcome()).answered
                    for call_id in call_ids
                ):
                    break
        return outcomes

    def _state_before(
        self, file_path: Path, offset: int
    ) -> tuple[Optional[str], Optional[dict[str, Any]]]:
        """Return the model and running token total in force at *offset*.

        Both are set by records that may lie before the chunk being parsed.
        They are recovered from a bounded window of the file ending at
        *offset*, so a chunk can be parsed without state from the last one.
        """
        if offset <= 0:
            return None, None
        window = min(offset, self._STATE_LOOKBEHIND_BYTES)
        with file_path.open("rb") as f:
            f.seek(offset - window)
            lines = f.read(window).decode("utf-8", errors="ignore").splitlines()
        if window < offset:
            lines = lines[1:]  # the first line is cut off

        model: Optional[str] = None
        total: Optional[dict[str, Any]] = None
        for line in reversed(lines):
            if model is None and '"turn_context"' in line:
                rec = self._record_from_line(line)
                if rec and rec.type == "turn_context":
                    model = rec.payload.get("model")
            elif total is None and '"token_count"' in line:
                rec = self._record_from_line(line)
                info = rec.payload.get("info") if rec else None
                if isinstance(info, dict) and isinstance(
                    info.get("total_token_usage"), dict
                ):
                    total = info["total_token_usage"]
            if model is not None and total is not None:
                break
        return model, total

    # ------------------------------------------------------------------
    # ADR-009: Chunked parsing (ChunkedParser protocol)
    # ------------------------------------------------------------------

    def _parse_lines_limited(
        self,
        file_path: Path,
        start_offset: int,
        start_line: int,
        limit: int,
    ) -> tuple[list[_CodexRecord], int, int, bool]:
        """Read up to *limit* valid JSONL records from *start_offset*.

        Defers partial trailing lines at EOF (same as ``parse_incremental``).

        Returns:
            ``(records, new_offset, new_line, is_eof)``
        """
        records: list[_CodexRecord] = []
        line_num = start_line
        file_size = file_path.stat().st_size
        last_good_offset = start_offset
        last_good_line = start_line

        with file_path.open("r", encoding="utf-8") as f:
            f.seek(start_offset)
            while len(records) < limit:
                line = f.readline()
                if not line:
                    return records, last_good_offset, last_good_line, True

                line_num += 1
                if not line.strip():
                    last_good_offset = f.tell()
                    last_good_line = line_num
                    continue

                rec = self._record_from_line(line)
                if rec is None:
                    # At EOF, partial line — defer to next pass
                    if f.tell() >= file_size:
                        logger.debug(
                            "Deferring partial trailing line at %s:%s",
                            file_path,
                            line_num,
                        )
                        return records, last_good_offset, last_good_line, False
                    # Otherwise skip malformed line but advance offset
                    last_good_offset = f.tell()
                    last_good_line = line_num
                    continue

                records.append(rec)
                last_good_offset = f.tell()
                last_good_line = line_num

        # Reached limit — not EOF
        return records, last_good_offset, last_good_line, False

    def parse_metadata(self, file_path: Path) -> ConversationMetadata:
        """Extract session-level metadata from the first few Codex log lines.

        Reads until ``session_meta`` is found (typically line 1).
        """
        records, _, _, _ = self._parse_lines_limited(file_path, 0, 0, 20)

        session_meta = next(
            (r for r in records if r.type == "session_meta" and r.payload), None
        )
        if not session_meta:
            raise ParseDataError("Codex log missing session_meta")

        payload = session_meta.payload
        session_id = payload.get("id") or payload.get("session_id")
        if not session_id:
            raise ParseDataError("Codex session_meta missing id")

        git = payload.get("git")
        return ConversationMetadata(
            session_id=session_id,
            agent_type="codex",
            start_time=records[0].timestamp if records else datetime.now(UTC),
            agent_version=payload.get("cli_version"),
            working_directory=payload.get("cwd"),
            git_branch=git.get("branch") if isinstance(git, dict) else None,
            conversation_type="main",
            parent_session_id=None,
            metadata={
                "source": payload.get("source") or payload.get("originator"),
                "model_provider": payload.get("model_provider"),
            },
        )

    def parse_messages(
        self,
        file_path: Path,
        offset: int = 0,
        limit: int = 500,
    ) -> MessageChunk:
        """Parse up to *limit* Codex messages starting from byte *offset*."""
        records, new_offset, new_line, is_eof = self._parse_lines_limited(
            file_path, offset, 0, limit
        )

        file_size = file_path.stat().st_size

        if not records:
            partial_hash = calculate_partial_hash(file_path, new_offset)
            return MessageChunk(
                messages=[],
                next_offset=new_offset,
                next_line=new_line,
                is_last=is_eof,
                partial_hash=partial_hash,
                file_size=file_size,
            )

        outcomes = (
            {}
            if is_eof
            else self._peek_outcomes(
                file_path, new_offset, self._unanswered_call_ids(records)
            )
        )
        model, usage_total = self._state_before(file_path, offset)
        messages = self._build_messages(records, outcomes, model, usage_total)
        messages.sort(key=lambda m: m.timestamp)

        partial_hash = calculate_partial_hash(file_path, new_offset)
        return MessageChunk(
            messages=messages,
            next_offset=new_offset,
            next_line=new_line,
            is_last=is_eof,
            partial_hash=partial_hash,
            file_size=file_size,
            compaction_events=[
                # Codex records that history was replaced, not why or how
                # large the context was.
                {
                    "timestamp": rec.timestamp.isoformat(),
                    "trigger": None,
                    "pre_tokens": None,
                }
                for rec in records
                if rec.type == "compacted"
            ],
        )

    # ------------------------------------------------------------------
    # Convenience wrapper (tests, scripts, backward compatibility)
    # ------------------------------------------------------------------

    def parse(self, file_path: Path) -> ParsedConversation:
        """Parse a Codex log via chunked methods for backward compatibility."""
        if not self.can_parse(file_path):
            raise ParseFormatError(f"Not a Codex log: {file_path}")

        meta = self.parse_metadata(file_path)
        all_messages: list[ParsedMessage] = []
        compaction_events: list[dict[str, Any]] = []
        offset = 0

        while True:
            chunk = self.parse_messages(file_path, offset)
            all_messages.extend(chunk.messages)
            compaction_events.extend(chunk.compaction_events)
            offset = chunk.next_offset
            if chunk.is_last:
                break

        if not all_messages and not meta.session_id:
            raise ParseDataError("Codex log is empty")

        start_time = meta.start_time
        end_time = all_messages[-1].timestamp if all_messages else start_time
        code_changes = [c for m in all_messages for c in m.code_changes]

        return ParsedConversation(
            agent_type="codex",
            agent_version=meta.agent_version,
            start_time=start_time,
            end_time=end_time,
            messages=all_messages,
            metadata=meta.metadata,
            session_id=meta.session_id,
            git_branch=meta.git_branch,
            working_directory=meta.working_directory,
            files_touched=list(dict.fromkeys(c.file_path for c in code_changes)),
            code_changes=code_changes,
            conversation_type="main",
            parent_session_id=None,
            context_semantics={},
            agent_metadata={},
            compaction_events=compaction_events,
        )

    # ------------------------------------------------------------------
    # Deprecated: parse_incremental (ADR-003)
    # ------------------------------------------------------------------

    def parse_incremental(
        self,
        file_path: Path,
        last_offset: int,
        last_line: int,
    ) -> IncrementalParseResult:
        """
        Parse only new Codex log lines appended since last_offset.

        Handles partial trailing lines by deferring them until the next pass.
        """
        if not file_path.exists():
            raise ParseFormatError(f"File does not exist: {file_path}")

        file_size = file_path.stat().st_size
        if last_offset < 0 or last_offset > file_size:
            raise ValueError(
                f"Offset {last_offset} out of bounds for {file_path} (size={file_size})"
            )

        logger.info(
            "Incremental parse (codex): %s from offset %s (line %s)",
            file_path,
            last_offset,
            last_line,
        )

        new_records: list[_CodexRecord] = []
        line_num = last_line
        last_good_offset = last_offset
        last_good_line = last_line

        with file_path.open("r", encoding="utf-8") as f:
            f.seek(last_offset)
            while True:
                line = f.readline()
                if not line:
                    break

                line_num += 1
                if not line.strip():
                    last_good_offset = f.tell()
                    last_good_line = line_num
                    continue

                rec = self._record_from_line(line)
                if rec is None:
                    # If we're at EOF, treat this as a partial line and retry next pass.
                    if f.tell() >= file_size:
                        logger.debug(
                            "Deferring partial/invalid trailing line at %s:%s",
                            file_path,
                            line_num,
                        )
                        break
                    # Otherwise skip malformed line but advance offset so we don't loop.
                    last_good_offset = f.tell()
                    last_good_line = line_num
                    continue

                new_records.append(rec)
                last_good_offset = f.tell()
                last_good_line = line_num

        model, usage_total = self._state_before(file_path, last_offset)
        parsed_messages = self._build_messages(new_records, None, model, usage_total)
        parsed_messages.sort(key=lambda m: m.timestamp)
        last_message_timestamp = (
            parsed_messages[-1].timestamp if parsed_messages else None
        )

        partial_hash = calculate_partial_hash(file_path, last_good_offset)

        return IncrementalParseResult(
            new_messages=parsed_messages,
            last_processed_offset=last_good_offset,
            last_processed_line=last_good_line,
            file_size_bytes=file_size,
            partial_hash=partial_hash,
            last_message_timestamp=last_message_timestamp,
        )
