"""Reduce a real log to its structure so it can be committed as a fixture.

Real sessions contain source code, prompts, and secrets. A skeleton keeps
everything a parser's control flow depends on (field names, record kinds, ids,
timestamps, numbers, enumerated values, linking ids) and replaces free text with a
placeholder of the form ``<str:LENGTH>``. Object keys that are data rather than
field names (file paths, URLs) become ``<key:N>``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

# Keys whose string values are structural: enumerations, identifiers, and
# the few scalars the parsers key their behavior on. Working directory,
# branch and session slug are not here: they name people and projects.
STRUCTURAL_KEYS = frozenset(
    {
        "type", "subtype", "role", "name", "model", "version", "stop_reason",
        "operation", "level", "userType", "entrypoint", "clientPlatform",
        "permissionMode", "promptSource", "turnOrigin", "madeBy", "effort",
        "perTurnEffort", "requestedModel", "advisorModel", "thinkingDisplay",
        "promptCacheRequested", "service_tier", "speed", "inference_geo",
        "renderedRole", "trigger", "status", "agentType", "hookEvent",
        "hookName", "cli_version", "originator", "model_provider",
    }
)  # fmt: skip

# Keys whose values are identifiers that link records to each other. Other
# id-shaped strings (organization ids, commit shas) are scrubbed.
LINKING_KEYS = frozenset(
    {
        "uuid", "parentUuid", "sessionId", "agentId", "id", "tool_use_id",
        "leafUuid", "requestId", "promptId", "turnPromptId", "toolUseID",
        "turnAttributionKey", "sourceToolAssistantUUID", "messageId", "call_id",
    }
)  # fmt: skip

_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
_IDENTIFIER = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_.-]{0,63}|<key:\d+>)$")
_PLACEHOLDER = re.compile(r"^<str:\d+>$")


def _scrub(value: Any, key: str | None) -> Any:
    if isinstance(value, dict):
        scrubbed: dict[str, Any] = {}
        for k, v in value.items():
            # A key that is not an identifier is data: a file path, a URL.
            safe = k if _IDENTIFIER.match(k) else f"<key:{len(scrubbed)}>"
            scrubbed[safe] = _scrub(v, k if safe == k else None)
        return scrubbed
    if isinstance(value, list):
        return [_scrub(item, key) for item in value]
    if isinstance(value, str):
        if key in STRUCTURAL_KEYS or key in LINKING_KEYS or _TIMESTAMP.match(value):
            return value
        if _PLACEHOLDER.match(value):
            return value  # already a skeleton; scrubbing is idempotent
        return f"<str:{len(value)}>"
    return value


def skeletonize(source: Path, destination: Path) -> int:
    """Write the skeleton of *source* to *destination*; return record count."""
    count = 0
    with (
        source.open("r", encoding="utf-8", errors="replace") as reader,
        destination.open("w", encoding="utf-8") as writer,
    ):
        for line in reader:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            writer.write(json.dumps(_scrub(record, None), separators=(",", ":")))
            writer.write("\n")
            count += 1
    return count
