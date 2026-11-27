"""Evaluate how faithfully a parser reads a log file."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from catsyphon.parsers.claude_code import ClaudeCodeParser

from .invariants import InvariantResult, check_claude_code
from .ledger import Disposition, Ledger
from .paths import iter_paths, read_records


@dataclass
class ConformanceReport:
    """What one log file says about the parser's fidelity."""

    file: Path
    agent_version: str | None
    records: int
    paths: Counter[str] = field(default_factory=Counter)
    unaccounted: Counter[str] = field(default_factory=Counter)
    invariants: list[InvariantResult] = field(default_factory=list)
    error: str | None = None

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


def evaluate_claude_code(
    file_path: Path, ledger: Ledger | None = None
) -> ConformanceReport:
    """Run the ledger and invariant checks for one Claude Code log."""
    ledger = ledger or Ledger.load("claude_code")
    records = read_records(file_path)
    version: Any = next((r["version"] for r in records if r.get("version")), None)
    report = ConformanceReport(
        file=file_path, agent_version=version, records=len(records)
    )

    for record in records:
        report.paths.update(iter_paths(record))
    for path, count in report.paths.items():
        if ledger.classify(path) is Disposition.UNACCOUNTED:
            report.unaccounted[path] = count

    parser = ClaudeCodeParser()
    try:
        conversation = parser.parse(file_path)
    except Exception as exc:  # a crash is a finding, not a harness failure
        report.error = f"{type(exc).__name__}: {exc}"
        return report
    report.invariants = check_claude_code(
        records, conversation, parser.get_collected_issues()
    )
    return report
