"""Parser conformance: measure what a parser loses between log and output."""

from .ledger import Disposition, Ledger, LedgerEntry
from .report import ConformanceReport, evaluate_claude_code

__all__ = [
    "ConformanceReport",
    "Disposition",
    "Ledger",
    "LedgerEntry",
    "evaluate_claude_code",
]
