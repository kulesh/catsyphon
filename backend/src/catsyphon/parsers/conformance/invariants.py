"""Raw-versus-parsed invariants for Claude Code logs.

Each invariant recomputes one fact straight from the raw records, with the
least interpretation possible, and compares it to what the parser reported.
The reference reader below is deliberately naive: it must stay simple
enough to be obviously right, because it is the oracle.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from catsyphon.models.parsed import ParsedConversation


@dataclass(frozen=True)
class InvariantResult:
    name: str
    passed: bool
    expected: Any
    actual: Any


def _first(records: list[dict[str, Any]], key: str) -> Any:
    return next((r[key] for r in records if r.get(key)), None)


def _content_blocks(record: dict[str, Any], block_type: str) -> list[dict[str, Any]]:
    message = record.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, list):
        return []
    return [
        block
        for block in content
        if isinstance(block, dict) and block.get("type") == block_type
    ]


def _usage_by_api_message(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Token usage keyed by API message id.

    Claude Code writes one record per content block and repeats the API
    message's usage on each, so usage must be counted once per message id.
    """
    usage: dict[str, dict[str, Any]] = {}
    for index, record in enumerate(records):
        message = record.get("message")
        if record.get("type") != "assistant" or not isinstance(message, dict):
            continue
        if isinstance(message.get("usage"), dict):
            usage[message.get("id") or f"record-{index}"] = message["usage"]
    return usage


def check_claude_code(
    records: list[dict[str, Any]],
    conversation: ParsedConversation,
    issues: list[Any],
) -> list[InvariantResult]:
    results: list[InvariantResult] = []

    def check(name: str, expected: Any, actual: Any) -> None:
        results.append(InvariantResult(name, expected == actual, expected, actual))

    check("agent_version", _first(records, "version"), conversation.agent_version)
    check("working_directory", _first(records, "cwd"), conversation.working_directory)
    check("git_branch", _first(records, "gitBranch"), conversation.git_branch)

    tool_use_ids = {
        block.get("id")
        for record in records
        if record.get("type") == "assistant"
        for block in _content_blocks(record, "tool_use")
    }
    answered = {
        block.get("tool_use_id")
        for record in records
        for block in _content_blocks(record, "tool_result")
    } & tool_use_ids
    parsed_calls = [call for m in conversation.messages for call in m.tool_calls]
    check("tool_calls", len(tool_use_ids), len(parsed_calls))
    # The parser reports a pending call as an empty result, so pairing can
    # only be bounded from below: no answered call may lose its result.
    paired = sum(1 for call in parsed_calls if call.result is not None)
    results.append(
        InvariantResult(
            "tool_results_paired", paired >= len(answered), len(answered), paired
        )
    )

    usage = _usage_by_api_message(records).values()
    for raw_key, parsed_key in (
        ("input_tokens", "input_tokens"),
        ("output_tokens", "output_tokens"),
        ("cache_read_input_tokens", "cache_read_tokens"),
    ):
        check(
            f"usage.{raw_key}",
            sum(u.get(raw_key) or 0 for u in usage),
            sum(
                (m.token_usage or {}).get(parsed_key) or 0
                for m in conversation.messages
            ),
        )

    models = {
        record["message"]["model"]
        for record in records
        if record.get("type") == "assistant"
        and isinstance(record.get("message"), dict)
        and record["message"].get("model")
    }
    check("models", models, {m.model for m in conversation.messages if m.model})

    unknown = sorted(
        {
            issue.message
            for issue in issues
            if "unknown" in str(getattr(issue, "message", "")).lower()
        }
    )
    check("no_unknown_record_types", [], unknown)

    return results
