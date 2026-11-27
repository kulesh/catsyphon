"""Check the ledger against the parser by removing what an entry covers.

The ledger's claims are only worth something if they are true. Ablation
makes them testable: delete from a log every value an entry accounts for,
parse again, and see whether the output moved. A ``consumed`` entry must
move it. An ``ignored`` entry must not.

Ablation is per entry, not per path, because formats are redundant: the
working directory is on every record, so removing it from one record kind
proves nothing.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import tempfile
from datetime import datetime, tzinfo
from pathlib import Path
from typing import Any
from unittest.mock import patch

from .ledger import Ledger, LedgerEntry
from .paths import iter_slots, read_records
from .report import LogFormat

# raw_data holds the record verbatim, so it changes under every ablation and
# says nothing about whether the parser read the value.
_VOLATILE = frozenset({"raw_data"})


class _FrozenClock(datetime):
    """The parser stamps the wall clock on records that carry no timestamp.

    Two parses must be comparable, so the clock stands still during ablation.
    """

    @classmethod
    def now(cls, tz: tzinfo | None = None) -> datetime:  # type: ignore[override]
        return datetime(2000, 1, 1, tzinfo=tz)


def _stable(value: Any) -> Any:
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        value = dataclasses.asdict(value)
    if isinstance(value, dict):
        return {k: _stable(v) for k, v in value.items() if k not in _VOLATILE}
    if isinstance(value, (list, tuple)):
        return [_stable(item) for item in value]
    return value


def parse_signature(
    records: list[dict[str, Any]], name: str, log_format: LogFormat
) -> str:
    """Parse *records* and return a comparable digest of the output."""
    parser = log_format.parser()
    clock = f"{type(parser).__module__}.datetime"
    with tempfile.TemporaryDirectory() as directory:
        # The file name is the session id fallback, so keep it stable.
        path = Path(directory) / name
        with path.open("w", encoding="utf-8") as handle:
            for record in records:
                handle.write(json.dumps(record) + "\n")
        try:
            with patch(clock, _FrozenClock):
                conversation = parser.parse(path)
        except Exception as exc:
            return f"error:{type(exc).__name__}"
    return json.dumps(_stable(conversation), sort_keys=True, default=str)


def without(
    records: list[dict[str, Any]], ledger: Ledger, entry: LedgerEntry
) -> tuple[list[dict[str, Any]], int]:
    """Copy *records* minus every value *entry* accounts for.

    Returns the ablated records and the number of values removed.
    """
    ablated = copy.deepcopy(records)
    removed = 0
    for record in ablated:
        slots = [s for s in iter_slots(record) if ledger.entry_for(s[0]) is entry]
        removed += len(slots)
        # Delete list indices from the end so earlier indices stay valid.
        for _, container, key in reversed(slots):
            if isinstance(container, dict):
                container.pop(key, None)
            elif isinstance(key, int) and key < len(container):
                del container[key]
    return ablated, removed


@dataclasses.dataclass
class Influence:
    """Whether the corpus exercises an entry, and whether the parser reacts."""

    entry: LedgerEntry
    exercised_by: list[str] = dataclasses.field(default_factory=list)
    influential_in: list[str] = dataclasses.field(default_factory=list)


def measure_influence(
    files: list[Path], ledger: Ledger, log_format: LogFormat
) -> list[Influence]:
    """Ablate every ledger entry against every file in the corpus."""
    influences = {entry.pattern: Influence(entry) for entry in ledger.entries}
    for file_path in files:
        records = read_records(file_path)
        baseline = parse_signature(records, file_path.name, log_format)
        for entry in ledger.entries:
            ablated, removed = without(records, ledger, entry)
            if not removed:
                continue
            influence = influences[entry.pattern]
            influence.exercised_by.append(file_path.name)
            if parse_signature(ablated, file_path.name, log_format) != baseline:
                influence.influential_in.append(file_path.name)
    return list(influences.values())
