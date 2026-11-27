# Parser Conformance

Agent log formats are undocumented and change weekly. A parser that worked in March does not crash in November; it quietly returns less. Conformance is how we notice.

It answers one question: **what does the parser lose between a raw log and its output?**

## Three checks

```
raw log ──► paths ──► ledger ──────────► 1. Drift:    is every path classified?
   │
   ├──► naive reader ─┐
   │                  ├─ compare ──────► 2. Fidelity: do the facts match?
   └──► parser ───────┘
   │
   └──► remove what an entry covers,
        parse again, compare ──────────► 3. Honesty:  is the ledger true?
```

| Check | Catches | Needs labels? |
|---|---|---|
| **Drift** | A record kind or field that did not exist when the parser was written | No |
| **Fidelity** | A value the parser reads wrongly: lost metadata, miscounted tokens, unpaired tool results | No |
| **Honesty** | A ledger entry that says `consumed` for something the parser never reads, or `ignored` for something it depends on | No |

None of them needs hand-written expected output, so they run on any log, including ones nobody has looked at.

## Vocabulary

- **Path**: one place a value can live in the format, without the value. `assistant:message.content[tool_use].input.file_path`. The part before the colon is the record kind. Tagged unions fold their tag into the path.
- **Ledger**: `parsers/conformance/ledgers/<format>.toml`, one per log format (`claude_code`, `codex`). Every known path is `consumed` (the parse depends on it) or `ignored` (with the reason).
- **Unaccounted**: a path in a log that the ledger does not classify. This is drift.
- **Invariant**: a fact recomputed from raw records by a deliberately naive reader (`conformance/invariants.py`) and compared with the parse.
- **Ablation**: deleting everything a ledger entry covers and parsing again. Consumed entries must change the output; ignored entries must not.
- **Skeleton**: a real log with free text replaced by `<str:N>`, keeping keys, kinds, ids, timestamps and numbers. Safe to commit as a fixture.

## Where it runs

| Loop | Corpus | Command | Status |
|---|---|---|---|
| Every test run | `tests/test_parsers/fixtures/**/*.jsonl` | `pytest tests/test_parsers/test_conformance.py` | Working |
| On your own logs | Whatever is on disk | `uv run catsyphon parse-eval ~/.claude/projects ~/.codex/sessions` | Working |
| On public logs | Recent sessions people publish on the Hugging Face Hub, newest first | `python3 scripts/harvest_public_logs.py --agent claude-code --out <dir>` (or `--agent codex`) then `parse-eval <dir>` | Working |
| Scheduled canary | The public harvest above, both agents | `.github/workflows/parser-canary.yml`, weekly; opens or updates a `parser-drift` issue on failure | Working |
| Every ingestion | Production traffic | Count unaccounted paths per CLI version in ingestion metrics | Not built |

`parse-eval` prints field names and counts, never content, so its output can be pasted into an issue.

## Public logs

The Hub tags datasets of raw session files with `format:agent-traces` and the agent that wrote them. People upload new ones daily, so the most recently modified datasets are a sample of what current and recent CLIs write, across many machines and workflows. The first harvest (2026-11-27) found 26 unclassified paths, two record kinds the parser did not know, and a token miscount at chunk boundaries that no local log had shown.

Rules for using them:

- Download to a directory outside the repository. The logs are other people's sessions and are never committed.
- Commit only ledger entries and skeletons. Take a skeleton only from a dataset with an explicit licence, and only if it adds paths no existing fixture has. Record it in `tests/test_parsers/fixtures/eras/README.md`.
- Public corpora mislabel logs, convert them between formats, and include hand-written samples. `parse-eval` detects the format from the content and skips any file that does not name the CLI release that wrote it, so those cannot put invented shapes in the ledger.

## When the format moves

1. `uv run catsyphon parse-eval <logs>` lists unaccounted paths as TOML lines.
2. Decide each one. If the parser should read it, change the parser and add it under `[consumed]`. If not, add it under `[ignored]` and say why. "Kept in raw_data, promote later" is a legitimate reason; silence is not.
3. If a log has paths no fixture has, add its skeleton to `tests/test_parsers/fixtures/eras/` and list it in the README there:
   ```bash
   uv run catsyphon parse-eval <session.jsonl> \
     --skeleton tests/test_parsers/fixtures/eras/claude-code-<version>-<sha8>.jsonl
   ```
   Scrubbing replaces every string except those under a fixed list of structural and linking keys in `skeleton.py`, and replaces object keys that are data (file paths) with `<key:N>`. Unknown fields are scrubbed by default. Still, search the skeleton for paths, emails and URLs before committing it.
4. Run the tests. Ablation will tell you if a claim in step 2 was wrong.

## Rules for the ledger

- Wildcards hide drift. Use `**` only for subtrees that are opaque as a whole (tool inputs, injected context). List the fields of any record the parser interprets one by one.
- A known parser bug goes in `KNOWN_FAILURES` in the test file with its reason. The xfail is strict, so fixing the bug forces the entry's removal.

## Limits

- Invariants cover the facts listed in `invariants.py`. A field can be consumed, influential, and still subtly wrong if no invariant recomputes it.
- Claude Code: the committed corpus is nine real sessions from seven CLI versions (2.1.170 to 2.1.332) plus the hand-written legacy fixtures. Nothing older than 2.1.170 is real.
- Claude Code logs written before `apiBlockIndex` (2.1.25x and earlier) cannot be counted exactly if they are ingested while a response is still being written: a block appended after the ingest may report usage a second time.
- Codex: the ledger and invariants were validated against 31 public sessions from eleven CLI versions (0.61 to 0.153), but only three of those, from two versions, come from datasets with a licence and are committed as fixtures. The rest are re-checked only when someone re-runs the harvest.
- Codex: the parser now produces tool calls, results, code changes and token usage, but ingestion still derives file touches from Claude Code tool names, so Codex file touches do not reach the database yet. Compaction records are not parsed.
