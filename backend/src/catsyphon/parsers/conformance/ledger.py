"""The format ledger: every known path, and what the parser does with it.

A ledger is a TOML file with two tables mapping a path pattern to a note::

    [consumed]
    "*:cwd" = "conversation.working_directory"

    [ignored]
    "*:userType" = "constant 'external'; no analytic value"

``consumed`` means the parser's output depends on the value. ``ignored``
means someone looked at it and decided it does not matter, and wrote down
why. A path matching neither is *unaccounted*: the format moved and nobody
has decided anything yet. That is the definition of drift.

Patterns: the kind before the colon may be ``*``. In the path, ``*`` matches
within one segment and a trailing ``**`` matches any remainder. ``{a,b}``
matches either alternative; use it when two paths are redundant, so that
the parser needs one of them but not both.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

LEDGER_DIR = Path(__file__).parent / "ledgers"


class Disposition(str, Enum):
    CONSUMED = "consumed"
    IGNORED = "ignored"
    UNACCOUNTED = "unaccounted"


def _regex(pattern: str) -> str:
    out = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append(r"[^.:]*")
            i += 1
        elif pattern[i] == "{" and "}" in pattern[i:]:
            end = pattern.index("}", i)
            options = pattern[i + 1 : end].split(",")
            out.append("(?:" + "|".join(_regex(option) for option in options) + ")")
            i = end + 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return "".join(out)


def _compile(pattern: str) -> re.Pattern[str]:
    return re.compile(_regex(pattern))


@dataclass(frozen=True)
class LedgerEntry:
    pattern: str
    disposition: Disposition
    note: str

    def matches(self, path: str) -> bool:
        return _compile(self.pattern).fullmatch(path) is not None


class Ledger:
    """Classifies paths for one log format."""

    def __init__(self, name: str, entries: list[LedgerEntry]) -> None:
        self.name = name
        self.entries = entries
        self._compiled = [(_compile(e.pattern), e) for e in entries]
        self._cache: dict[str, LedgerEntry | None] = {}

    @classmethod
    def load(cls, name: str, directory: Path = LEDGER_DIR) -> Ledger:
        with (directory / f"{name}.toml").open("rb") as handle:
            data = tomllib.load(handle)
        entries = [
            LedgerEntry(pattern, disposition, str(note))
            for disposition in (Disposition.CONSUMED, Disposition.IGNORED)
            for pattern, note in data.get(disposition.value, {}).items()
        ]
        return cls(name, entries)

    def entry_for(self, path: str) -> LedgerEntry | None:
        """Return the first entry matching *path*; exact patterns win."""
        if path not in self._cache:
            exact = next((e for e in self.entries if e.pattern == path), None)
            self._cache[path] = exact or next(
                (e for regex, e in self._compiled if regex.fullmatch(path)), None
            )
        return self._cache[path]

    def classify(self, path: str) -> Disposition:
        entry = self.entry_for(path)
        return entry.disposition if entry else Disposition.UNACCOUNTED
