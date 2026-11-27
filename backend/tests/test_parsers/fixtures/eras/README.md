# Era fixtures

Skeletons of real Claude Code and Codex sessions, named by agent and the CLI version that wrote them. A skeleton keeps structure (keys, record kinds, ids, timestamps, numbers) and replaces all free text with `<str:N>`; see `catsyphon/parsers/conformance/skeleton.py`.

Each was chosen because it contains paths no other fixture has. Add one with:

```bash
uv run catsyphon parse-eval <session.jsonl> --skeleton <agent>-<version>-<sha8>.jsonl
```

| Fixture | CLI | Records | Source | Licence | Source SHA-256 (first 16) |
|---|---|---|---|---|---|
| `claude-code-2.1.332.jsonl` | 2.1.332 | 542 | This repository's own development session | MIT | n/a |
| `claude-code-2.1.332-subagent.jsonl` | 2.1.332 | 61 | A subagent of the same session | MIT | n/a |
| `claude-code-2.1.173-ac752502.jsonl` | 2.1.173 | 851 | Hugging Face dataset `AlinCiocan/fable-5-claude-code-traces` | cc-by-4.0 | `ac752502930eca96` |
| `claude-code-2.1.175-98dd4b9a.jsonl` | 2.1.175 | 550 | Hugging Face dataset `AlinCiocan/fable-5-claude-code-traces` | cc-by-4.0 | `98dd4b9a3c14329f` |
| `claude-code-2.1.252-5ff81f07.jsonl` | 2.1.252 | 509 | Hugging Face dataset `INONONO/tarkov-customs-trajectory` | mit | `5ff81f076ebd4cf7` |
| `claude-code-2.1.252-4aec0699.jsonl` | 2.1.252 | 323 | Hugging Face dataset `INONONO/fable-5.1-mario-trajectory` | mit | `4aec069909774935` |
| `claude-code-2.1.173-889c7c05.jsonl` | 2.1.173 | 47 | Hugging Face dataset `LanguaMan/claude-fable-worldcup-2026-session` | cc-by-4.0 | `889c7c054641c0d9` |
| `claude-code-2.1.170-79bf32eb.jsonl` | 2.1.170 | 324 | Hugging Face dataset `AlinCiocan/fable-5-claude-code-traces` | cc-by-4.0 | `79bf32ebf4d0258a` |
| `codex-0.137.0-alpha.4-30aa55cf.jsonl` | 0.137.0-alpha.4 | 324 | Hugging Face dataset `ravi2505/homeroom-copilot-open-traces` | mit | `30aa55cffce862c2` |
| `codex-0.137.0-alpha.4-7af399bc.jsonl` | 0.137.0-alpha.4 | 66 | Hugging Face dataset `ravi2505/homeroom-copilot-open-traces` | mit | `7af399bc639d460b` |
| `codex-0.147.0-alpha.1.2-49139871.jsonl` | 0.147.0-alpha.1.2 | 552 | Hugging Face dataset `nielsr/r3al-vit-quantization-codex-trace` | mit | `49139871dcee1de0` |
