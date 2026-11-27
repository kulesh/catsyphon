"""Raw-versus-parsed invariants, one checker per log format.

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
    check(
        "tool_results_paired",
        len(answered),
        sum(1 for call in parsed_calls if call.result is not None),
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


def _payload(record: dict[str, Any]) -> dict[str, Any]:
    payload = record.get("payload")
    return payload if isinstance(payload, dict) else {}


def check_codex(
    records: list[dict[str, Any]],
    conversation: ParsedConversation,
    issues: list[Any],
) -> list[InvariantResult]:
    results: list[InvariantResult] = []

    def check(name: str, expected: Any, actual: Any) -> None:
        results.append(InvariantResult(name, expected == actual, expected, actual))

    meta = next((_payload(r) for r in records if r.get("type") == "session_meta"), {})
    check("agent_version", meta.get("cli_version"), conversation.agent_version)
    check("working_directory", meta.get("cwd"), conversation.working_directory)

    items = [_payload(r) for r in records if r.get("type") == "response_item"]
    events = [_payload(r) for r in records if r.get("type") == "event_msg"]

    calls = [item for item in items if str(item.get("type")).endswith("_call")]
    answered_ids = {
        item.get("call_id")
        for item in items
        if str(item.get("type")).endswith("_call_output")
    }
    parsed_calls = [call for m in conversation.messages for call in m.tool_calls]
    check("tool_calls", len(calls), len(parsed_calls))
    check(
        "tool_results_paired",
        sum(1 for call in calls if call.get("call_id") in answered_ids),
        sum(1 for call in parsed_calls if call.result is not None),
    )

    # Every message item is one message; the UI events that repeat them
    # (agent_message, user_message) must not add more.
    for role in ("user", "assistant"):
        check(
            f"{role}_messages",
            sum(
                1 for i in items if i.get("type") == "message" and i.get("role") == role
            ),
            sum(
                1 for m in conversation.messages if m.role == role and not m.tool_calls
            ),
        )

    # token_count events carry a running total. A resumed session starts
    # with the total it inherited, so what this file added is the final
    # total, less the first total, plus what the first event itself added.
    counts = [
        event["info"]
        for event in events
        if event.get("type") == "token_count"
        and isinstance(event.get("info"), dict)
        and isinstance(event["info"].get("total_token_usage"), dict)
    ]
    for raw_key, parsed_keys in (
        ("input_tokens", ("input_tokens", "cache_read_tokens")),
        ("output_tokens", ("output_tokens",)),
    ):
        expected = 0
        if counts:
            first = counts[0]
            first_added = (first.get("last_token_usage") or {}).get(raw_key) or 0
            expected = (
                (counts[-1]["total_token_usage"].get(raw_key) or 0)
                - (first["total_token_usage"].get(raw_key) or 0)
                + first_added
            )
        check(
            f"usage.{raw_key}",
            expected,
            sum(
                (m.token_usage or {}).get(key) or 0
                for m in conversation.messages
                for key in parsed_keys
            ),
        )

    turn_models = {
        _payload(r).get("model") for r in records if r.get("type") == "turn_context"
    } - {None}
    parsed_models = {m.model for m in conversation.messages if m.model}
    results.append(
        InvariantResult(
            "models", parsed_models <= turn_models, turn_models, parsed_models
        )
    )
    return results
