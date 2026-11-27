"""Evaluate how faithfully a parser reads a log file."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from catsyphon.parsers.claude_code import ClaudeCodeParser
from catsyphon.parsers.codex import CodexParser

from .invariants import InvariantResult, check_claude_code, check_codex
from .ledger import Disposition, Ledger
from .paths import iter_paths, read_records


@dataclass
class ConformanceReport:
    """What one log file says about a parser's fidelity."""

    file: Path
    agent_version: str | None
    records: int
    paths: Counter[str] = field(default_factory=Counter)
    unaccounted: Counter[str] = field(default_factory=Counter)
    invariants: list[InvariantResult] = field(default_factory=list)
    error: str | None = None
    log_format: LogFormat | None = None

    @property
    def is_session_log(self) -> bool:
        return self.log_format is not None

    @property
    def coverage(self) -> float:
        """Share of distinct observed paths the ledger has classified."""
        if not self.paths:
            return 1.0
        return 1 - len(self.unaccounted) / len(self.paths)

    @property
    def failed_invariants(self) -> list[InvariantResult]:
        return [result for result in self.invariants if not result.passed]

    @property
    def conforms(self) -> bool:
        return not (self.error or self.unaccounted or self.failed_invariants)


_RELEASE = re.compile(r"^\d+\.\d+\.\d+")


def claude_code_version(records: list[dict[str, Any]]) -> str | None:
    """Return the CLI version if *records* are a Claude Code session log."""
    if not any(isinstance(r.get("sessionId"), str) for r in records):
        return None
    for record in records:
        version = record.get("version")
        if isinstance(version, str) and _RELEASE.match(version):
            return version
    return None


def codex_version(records: list[dict[str, Any]]) -> str | None:
    """Return the CLI version if *records* are a Codex rollout file."""
    for record in records:
        payload = record.get("payload")
        if record.get("type") == "session_meta" and isinstance(payload, dict):
            version = payload.get("cli_version")
            if isinstance(version, str) and _RELEASE.match(version):
                return version
            return None
    return None


@dataclass(frozen=True)
class LogFormat:
    """One agent's log format: how to recognise, parse and check it.

    ``version`` doubles as the recogniser. Public corpora mislabel logs,
    convert them between formats, and include hand-written samples. A real
    session names the CLI release that wrote it; anything that does not is
    not evidence about the format and must not reach the ledger.
    """

    name: str  # also the ledger file name
    label: str
    parser: Callable[[], Any]
    version: Callable[[list[dict[str, Any]]], str | None]
    invariants: Callable[..., list[InvariantResult]]


CLAUDE_CODE = LogFormat(
    "claude_code",
    "Claude Code",
    ClaudeCodeParser,
    claude_code_version,
    check_claude_code,
)
CODEX = LogFormat("codex", "Codex", CodexParser, codex_version, check_codex)
FORMATS = (CLAUDE_CODE, CODEX)


def detect(records: list[dict[str, Any]]) -> tuple[LogFormat, str] | None:
    """Return the format of *records* and the CLI version that wrote them."""
    for log_format in FORMATS:
        version = log_format.version(records)
        if version:
            return log_format, version
    return None


def evaluate(file_path: Path, ledger: Ledger | None = None) -> ConformanceReport:
    """Run the ledger and invariant checks for one session log.

    A file in no known format comes back with ``is_session_log`` false and
    nothing else filled in.
    """
    records = read_records(file_path)
    detected = detect(records)
    if detected is None:
        return ConformanceReport(file=file_path, agent_version=None, records=0)
    log_format, version = detected
    ledger = ledger or Ledger.load(log_format.name)
    report = ConformanceReport(
        file=file_path,
        agent_version=version,
        records=len(records),
        log_format=log_format,
    )

    for record in records:
        report.paths.update(iter_paths(record))
    for path, count in report.paths.items():
        if ledger.classify(path) is Disposition.UNACCOUNTED:
            report.unaccounted[path] = count

    parser = log_format.parser()
    try:
        conversation = parser.parse(file_path)
    except Exception as exc:  # a crash is a finding, not a harness failure
        report.error = f"{type(exc).__name__}: {exc}"
        return report
    issues: list[Any] = getattr(parser, "get_collected_issues", list)()
    report.invariants = log_format.invariants(records, conversation, issues)
    return report
