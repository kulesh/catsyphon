"""Enumerate the structural paths present in raw log records.

A *path* names one place a value can live in a log format, independent of
the value itself::

    assistant:message.content[tool_use].input.file_path
    system/compact_boundary:compactMetadata.preTokens
    response_item/function_call:payload.arguments
    attachment:attachment<edited_text_file>.filename

The part before the colon is the *record kind* (the record's ``type``, plus
``/subtype`` when present). Nested objects that carry a string ``type`` are
discriminated unions, so their tag is folded into the path: ``[tag]`` for
list elements, ``<tag>`` for object-valued fields.

Paths are the vocabulary of the format ledger: drift is a path that appears
in a log and that the ledger has never classified.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

MAX_DEPTH = 12

# A key that is not an identifier (a file path, a URL) is data as well.
_FIELD_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,63}$")

# Objects keyed by an identifier (tool-use ids, uuids) are maps, not
# structures. Their keys are data, so they collapse to one segment.
_ID_KEY = re.compile(
    r"^(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    r"|[a-z]+_[A-Za-z0-9]{16,})$"
)

# One step of a walk: the path, the container holding the value, and the
# key (or list index) under which it is held.
Slot = tuple[str, Any, Any]


def record_kind(record: dict[str, Any]) -> str:
    """Return the discriminator for a top-level record.

    Claude Code refines ``type`` with ``subtype``; Codex puts the refinement
    in ``payload.type``.
    """
    kind = record.get("type")
    if not isinstance(kind, str):
        return "<untyped>"
    detail = record.get("subtype")
    if not isinstance(detail, str):
        payload = record.get("payload")
        detail = payload.get("type") if isinstance(payload, dict) else None
    return f"{kind}/{detail}" if isinstance(detail, str) else kind


def _tag(value: Any) -> str | None:
    if isinstance(value, dict):
        tag = value.get("type")
        if isinstance(tag, str):
            return tag
    return None


def _walk(value: Any, path: str, depth: int) -> Iterator[Slot]:
    if not isinstance(value, dict) or depth >= MAX_DEPTH:
        return
    for key, child in value.items():
        if _ID_KEY.match(key):
            segment = "{id}"
        elif not _FIELD_NAME.match(key):
            segment = "{key}"
        else:
            segment = key
        child_path = f"{path}.{segment}" if path else segment
        if isinstance(child, dict):
            tag = _tag(child)
            # A tag equal to its own key (message.type == "message") adds
            # nothing and would split one path into two spellings.
            in_kind = depth == 0 and key == "payload"  # already in the kind
            tagged = (
                f"{child_path}<{tag}>"
                if tag and tag != key and not in_kind
                else child_path
            )
            if not child:
                yield tagged, value, key
            yield from _walk(child, tagged, depth + 1)
        elif isinstance(child, list):
            if not any(isinstance(item, dict) for item in child):
                yield f"{child_path}[]", value, key
                continue
            for index, item in enumerate(child):
                if isinstance(item, dict):
                    item_path = f"{child_path}[{_tag(item) or ''}]"
                    yield from _walk(item, item_path, depth + 1)
                else:
                    yield f"{child_path}[]", child, index
        else:
            yield child_path, value, key


def iter_slots(record: dict[str, Any]) -> Iterator[Slot]:
    """Yield ``(path, container, key)`` for every leaf in *record*."""
    kind = record_kind(record)
    for path, container, key in _walk(record, "", 0):
        yield f"{kind}:{path}", container, key


def iter_paths(record: dict[str, Any]) -> Iterator[str]:
    """Yield the path of every leaf in *record*."""
    for path, _, _ in iter_slots(record):
        yield path


def read_records(file_path: Path) -> list[dict[str, Any]]:
    """Read a JSONL log without interpreting it. Invalid lines are skipped."""
    records: list[dict[str, Any]] = []
    with file_path.open("r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict):
                records.append(data)
    return records
