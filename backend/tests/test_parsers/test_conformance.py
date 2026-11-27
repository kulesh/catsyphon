"""Parser conformance: does the Claude Code parser still read what is there?

Three questions, asked of every log in the corpus:

1. Is every path in the log accounted for in the format ledger? (drift)
2. Do facts recomputed from the raw records match the parser? (fidelity)
3. Are the ledger's claims true of the parser? (honesty, by ablation)

The corpus is every ``.jsonl`` fixture: the hand-written legacy ones plus
``fixtures/eras/``, skeletons of real sessions named by CLI version. To
cover a new CLI version, add a skeleton there:

    uv run catsyphon parse-eval <session.jsonl> --skeleton \\
        tests/test_parsers/fixtures/eras/claude-code-<version>.jsonl
"""

from pathlib import Path

import pytest

from catsyphon.parsers.conformance import Disposition, Ledger, evaluate_claude_code
from catsyphon.parsers.conformance.ablation import measure_influence
from catsyphon.parsers.conformance.paths import iter_paths, record_kind
from catsyphon.parsers.conformance.skeleton import skeletonize

FIXTURES = Path(__file__).parent / "fixtures"
CORPUS = sorted(FIXTURES.rglob("*.jsonl"))
CORPUS_IDS = [str(path.relative_to(FIXTURES)) for path in CORPUS]

TOKENS = "usage.input_tokens usage.output_tokens usage.cache_read_input_tokens"
METADATA = "agent_version working_directory git_branch"

# Invariants the parser is known to violate, per fixture ("*" for all).
# Each is a bug or a fixture defect with a reason. The xfail is strict, so
# an entry turns the suite red the day its bug is fixed and must be removed.
KNOWN_FAILURES: dict[tuple[str, str], str] = {
    **{
        ("*", name): (
            "Claude Code writes one record per content block and repeats the "
            "API message's usage on each. The parser counts every repeat, so "
            "tokens are overstated (about 2.5x on the 2.1.332 fixture)."
        )
        for name in TOKENS.split()
    },
    **{
        ("claude-code-2.1.332.jsonl", name): (
            "parse_metadata reads cwd, branch and version from the first "
            "record with a sessionId. That is now a queue-operation record, "
            "which has none of them."
        )
        for name in METADATA.split()
    },
    ("claude-code-2.1.332.jsonl", "no_unknown_record_types"): (
        "Record kinds added since 2.0.x (ai-title, attachment, cost-state, "
        "last-prompt, mode, tools-used, atis-latch) are warned about and dropped."
    ),
    **{
        (fixture, "no_unknown_record_types"): (
            "Hand-written fixture uses a 'tool-result' record kind that "
            "Claude Code never wrote."
        )
        for fixture in ("agent_conversation.jsonl", "main_conversation_for_agent.jsonl")
    },
}


def known_failure(fixture: str, invariant: str) -> str | None:
    return KNOWN_FAILURES.get((fixture, invariant)) or KNOWN_FAILURES.get(
        ("*", invariant)
    )


class TestPaths:
    def test_kind_includes_subtype(self) -> None:
        assert record_kind({"type": "system", "subtype": "api_error"}) == (
            "system/api_error"
        )
        assert record_kind({"type": "user"}) == "user"
        assert record_kind({}) == "<untyped>"

    def test_paths_fold_in_union_tags(self) -> None:
        record = {
            "type": "assistant",
            "message": {
                "type": "message",
                "content": [
                    {"type": "tool_use", "input": {"file_path": "a.py"}},
                    {"type": "text", "text": "hi"},
                ],
            },
            "attachment": {"type": "date", "date": "2026-11-27"},
        }
        paths = set(iter_paths(record))
        assert "assistant:message.content[tool_use].input.file_path" in paths
        assert "assistant:message.content[text].text" in paths
        assert "assistant:attachment<date>.date" in paths
        # A tag equal to its key is not repeated.
        assert "assistant:message.type" in paths

    def test_identifier_keys_collapse(self) -> None:
        record = {"type": "assistant", "wire": {"toolu_01AwNaBuhb2jf8c5Rf6wJVcR": 1}}
        assert "assistant:wire.{id}" in set(iter_paths(record))


class TestLedger:
    def test_unknown_path_is_unaccounted(self) -> None:
        ledger = Ledger.load("claude_code")
        assert ledger.classify("user:cwd") is Disposition.CONSUMED
        assert ledger.classify("user:userType") is Disposition.IGNORED
        assert ledger.classify("user:fieldFromTheFuture") is Disposition.UNACCOUNTED
        assert ledger.classify("record-from-the-future:x") is Disposition.UNACCOUNTED

    def test_single_star_stays_within_a_segment(self) -> None:
        ledger = Ledger.load("claude_code")
        assert ledger.classify("user:turnPosition.turnIndex") is Disposition.IGNORED
        assert ledger.classify("user:turnPosition.a.b") is Disposition.UNACCOUNTED


class TestSkeleton:
    def test_free_text_is_scrubbed_and_structure_kept(self, tmp_path: Path) -> None:
        source = tmp_path / "in.jsonl"
        source.write_text(
            '{"type":"user","sessionId":"s-1","timestamp":"2026-01-01T00:00:00Z",'
            '"cwd":"/repo","message":{"role":"user","content":"my secret plan"},'
            '"organizationUuid":"0b1c2d3e-0000-4000-8000-000000000000"}\n'
        )
        destination = tmp_path / "out.jsonl"

        assert skeletonize(source, destination) == 1

        text = destination.read_text()
        assert "secret" not in text
        assert "0b1c2d3e" not in text
        assert '"content":"<str:14>"' in text
        assert '"sessionId":"s-1"' in text
        assert '"timestamp":"2026-01-01T00:00:00Z"' in text


@pytest.mark.parametrize("log", CORPUS, ids=CORPUS_IDS)
class TestCorpus:
    def test_every_path_is_accounted_for(self, log: Path) -> None:
        report = evaluate_claude_code(log)
        assert not report.unaccounted, (
            f"{len(report.unaccounted)} paths in {log.name} are not in the ledger. "
            "Classify each as consumed or ignored in "
            "parsers/conformance/ledgers/claude_code.toml:\n"
            + "\n".join(sorted(report.unaccounted))
        )

    def test_parser_agrees_with_the_raw_log(
        self, log: Path, request: pytest.FixtureRequest
    ) -> None:
        report = evaluate_claude_code(log)
        assert report.error is None

        failures = {result.name: result for result in report.failed_invariants}
        reasons = [known_failure(log.name, name) for name in failures]
        if failures and all(reasons):
            request.applymarker(
                pytest.mark.xfail(reason=" ".join(sorted(set(reasons))), strict=True)
            )
        assert not failures, "\n".join(
            f"{name}: raw log says {result.expected!r}, parser says {result.actual!r}"
            for name, result in failures.items()
        )


class TestLedgerIsHonest:
    @pytest.fixture(scope="class")
    def influences(self) -> dict[str, tuple[Disposition, list[str], list[str]]]:
        ledger = Ledger.load("claude_code")
        return {
            i.entry.pattern: (i.entry.disposition, i.exercised_by, i.influential_in)
            for i in measure_influence(CORPUS, ledger)
        }

    def test_consumed_entries_change_the_output_when_removed(
        self, influences: dict[str, tuple[Disposition, list[str], list[str]]]
    ) -> None:
        inert = [
            pattern
            for pattern, (disposition, exercised, influential) in influences.items()
            if disposition is Disposition.CONSUMED and exercised and not influential
        ]
        assert not inert, (
            "The ledger says these are consumed, but removing them from every "
            f"fixture changes nothing in the parse: {inert}"
        )

    def test_ignored_entries_change_nothing_when_removed(
        self, influences: dict[str, tuple[Disposition, list[str], list[str]]]
    ) -> None:
        live = {
            pattern: influential
            for pattern, (disposition, _, influential) in influences.items()
            if disposition is Disposition.IGNORED and influential
        }
        assert not live, (
            "The ledger says these are ignored, but the parse depends on them: "
            f"{live}"
        )
