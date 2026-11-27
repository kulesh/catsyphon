# CatSyphon 2027: Relevance Assessment and Roadmap

**Date**: 2026-11-27
**Status**: Proposed
**Relation to prior strategy**: Re-sequences the [Preceptor Platform Roadmap](preceptor-platform-roadmap.md). Its Phase 1-3 content survives as Phase 3 here; its dependency on the ADR-008 skill runtime does not.

---

## 1. Verdict

The problem is more relevant than when the last commit landed (2026-03-29). The product as positioned is not.

"Analyze your AI coding conversations" was a product in January 2026. By November it is three commodities:

| What CatSyphon shows today | Who gives it away now |
|---|---|
| Usage, tokens, cost, tool counts, activity timelines | Vendor analytics dashboards; Claude Code and Codex OTel export into Grafana, Dynatrace, CloudWatch Coding Agent Insights (July 2026) |
| Session browsing and search | A dozen local-first single-binary tools covering 6+ agents (claudex, Omnilogue, agent-sessions, sessionlog, transcripto) |
| Per-step traces | Arize coding-harness-tracing and other OTel GenAI tooling |

CatSyphon covers two agents and needs Postgres, Docker, and a React app to do it. It loses the individual-developer comparison on weight and breadth, and loses the usage-dashboard comparison to tools the vendor ships.

What nobody gives away is judgment about the work:

1. **Did the delegated work turn out well?** Session to commit to PR to CI, review, and revert. Vendors report counts of commits and PRs. Engineering-intelligence vendors (Waydev, Exceeds, Sonar) sell "cost per merged PR" from metadata, without the transcript. Nothing open source joins the transcript to the outcome.
2. **What did the human contribute?** Steering, correcting, verifying, or rubber-stamping. OTel does not carry this; prompts are redacted by default and there is no semantic layer.
3. **Are people growing or coasting?** The preceptor thesis from February. Still unoccupied.

All three need the full transcript, across vendors, held by the team rather than the vendor. That is exactly the asset CatSyphon's ingestion pipeline produces.

**New positioning**: CatSyphon is the review layer for delegated engineering work. It answers "was the work good, and where did human judgment matter", not "how much did we use".

---

## 2. Evidence from the repo (checked 2026-11-27)

| Check | Result | Meaning |
|---|---|---|
| Commit history | 83 commits, Dec 2025 to Mar 2026, none since | Eight months of agent format and product drift unabsorbed |
| Parse a Claude Code 2.1.332 session with the current parser | Messages and tool calls parse. `agent_version`, `git_branch`, `working_directory` all come back `None` | `parse_metadata` (`parsers/claude_code.py:318`) breaks on the first line carrying `sessionId`. That line is now a `queue-operation` record with no cwd, branch, or version. Project attribution is derived from cwd, so every current session lands unattributed |
| Unknown record types in the same log | `ai-title`, `attachment`, `tools-used`, `last-prompt`, `queue-operation`, `atis-latch` | Logged and dropped. `ai-title` is a free session title |
| Fields present but ignored | `entrypoint`, `clientPlatform`, `permissionMode`, `turnOrigin`, `madeBy`, `effort`, `thinkingDurationMs`, `requestedModel`, extended `usage` | These are the delegation and autonomy signals the new positioning needs. `thinkingDurationMs` closes `catsyphon-1zn` with no heuristics |
| Backend tests (`pytest -m "not slow and not benchmark"`) | 1097 passed, 6 failed, 46 errors | Tests drifted from code (`FileWatcher.__init__` signature, LLM client mocks). No CI exists to have caught it |
| `llm/pricing.py` | Newest entries are Claude 4.6, GPT-4.1-mini, Gemini 1.5 | Unknown model returns `None`, so cost views are blank for current models |
| Beads backlog (tracker since removed) | 105 open, 2 in progress | Roughly half is scale and enterprise plumbing for load that does not exist |
| Watch daemon | `watch.py` + `daemon_manager.py` = 2,458 lines; a steady stream of OOM, duplicate-detection, and recovery fixes | The highest-maintenance component watches a laptop directory, which is the wrong place to look (see 3.1) |

The ingestion core (chunked parsing, dedup, change detection, collector protocol, analysis provenance) is sound and worth keeping. The drift is at the edges.

---

## 3. What changed in the world

### 3.1 Work left the laptop

The session used to write this document ran in an ephemeral cloud container, started from a phone (`entrypoint: remote_mobile`), and its transcript is destroyed when the container is reclaimed. A daemon watching `~/.claude/projects` on a Mac never sees it. Same for scheduled runs, CI agents, and background subagents. File watching is now a minority capture path.

### 3.2 The unit of work is a run, not a conversation

One human instruction fans out into a main loop, subagents, and workflows. Human turns are few and agent turns are many. Sentiment over human messages, turn counts, and "conversation health" lose signal as the human says less. The meaningful questions attach to the run and its result.

### 3.3 The skill runtime already exists

ADR-008 proposes building skill entities, a runtime kernel, a policy engine, and a certification workflow so analytics can be configured without code. Coding agents with skills and MCP are that runtime, maintained by someone else. Building a second one is a Rube Goldberg machine.

### 3.4 Formats churn weekly and are undocumented

Six new record types and a dozen new fields in eight months. A parser without a drift canary silently degrades, as section 2 shows.

### 3.5 OTel GenAI is still unstable

Every `gen_ai.*` attribute is still marked Development; the conventions moved to their own repo in June 2026 with no tagged release. OTel is a good cheap lane for metrics and events. It is not a replacement for transcripts, and not something to build a data model on yet.

---

## 4. Principles

1. **Transcripts in, judgments out.** Every feature either captures a transcript or produces a judgment about work. Counts are someone else's job.
2. **Outcomes are the ground truth.** Any quality score that is not validated against merged, reverted, or reworked code is decoration.
3. **The agent is the UI.** Expose data through MCP and let agents answer questions. Keep the web UI for the two things agents do badly: reading a long transcript and working a review queue.
4. **Delete before adding.** Each phase removes something.
5. **Dogfood gate.** Each phase ends with a question Kulesh must be able to answer from his own data. If the answer is not useful, stop.

---

## 5. Roadmap

```
Phase 0        Phase 1         Phase 2          Phase 3            Phase 4
True again ──► Capture ──────► Outcomes ──────► Oversight ───────► Closed loop
Dec 2026       Q1 2027         Q2 2027          Q3 2027            Q4 2027
```

### Phase 0: Make it true again (December 2026, 2-3 weeks)

Nothing else is credible until current sessions ingest correctly and the suite is green.

- [x] Parser eval that stays current: format ledger, raw-vs-parsed invariants, ablation ([guide](../guides/parser-conformance.md))
- [x] Fix `parse_metadata`: take cwd, branch, version from the first record that has them, not the first record with a `sessionId`
- [x] New record types (`ai-title`, `attachment`, `cost-state`, `tools-used`, `last-prompt`, `mode`, `atis-latch`) recognised and classified in the ledger, never "unknown"
- [x] Capture `effort` and `thinkingDurationMs` into message thinking metadata
- [x] Token usage counted once per API message instead of once per content block (was about 2.5x overstated). Stored counts change only on re-ingest
- [x] Tool results that fall in the next chunk are paired with their call; an unanswered call has no result instead of an empty one
- [x] Project cost view reads cache tokens under the key the parser writes
- [x] Public-log harvest from the Hugging Face Hub as an eval corpus; twelve real sessions (nine Claude Code, three Codex) committed as scrubbed fixtures
- [ ] Session title from `ai-title`: needs a conversation title field carried through `MessageChunk` and ingestion
- [ ] Promote the delegation signals (`entrypoint`, `clientPlatform`, `permissionMode`, `turnOrigin`, `madeBy`, `requestedModel`) out of `raw_data` into queryable fields; lands with the run model in Phase 1
- [x] Codex parser rebuilt against public rollout files: it extracted no tool calls or token usage and doubled every assistant message. It now yields tool calls with results and success, code changes, token usage, model and git branch, with its own ledger and invariants
- [x] File touches come from the parser's code changes for any agent, with change type and line counts. Codex sessions had none, and Claude Code sessions had lost their line counts. Codex compactions are recorded
- [x] Repair the 52 failing or erroring tests (backend suite green)
- [x] GitHub Actions: backend ruff, black, pytest; frontend tsc, eslint, vitest (all green locally; frontend had 35 stale test failures and 2 lint errors)
- [ ] mypy --strict gates only `parsers/` and `cli.py`. The rest of `src/` has about 350 errors; extend the gate package by package
- [x] Format canary: weekly workflow that harvests the newest public sessions and runs `catsyphon parse-eval` on them, opening a `parser-drift` issue when they do not conform
- [ ] Re-ingest existing data so stored token counts, tool calls and file changes reflect the parser fixes
- [ ] Pricing: prefer the vendor-computed cost in the log's `cost-state` record; fall back to a maintained data file; surface "unpriced model" in the UI instead of a blank
- [x] Beads removed; open backlog frozen in the snapshot, superseded by this roadmap
- [x] Setup docs match the code: README, getting started and team deployment rewritten around `./catsyphon up`. The old guides referenced an installer, endpoints, commands and files that do not exist

**Removes**: about half the open backlog.
**Gate**: this document's own authoring session ingests with correct project, branch, version, and title.

### Phase 1: Capture where work happens (Q1 2027)

- [x] **Sensors.** One collector, many sensors: `./catsyphon enroll` prints a one-line command; each machine it is run on registers itself, hooks into Claude Code and Codex, and ships raw logs when a turn ends. No daemon. The collector parses, so sensors need no update when a format moves. Sessions are credited to the sensor's user ([guide](../guides/enterprise-deployment.md))
- [ ] **Authenticate the read API.** Today anyone who can reach the collector can read every session. This blocks any rollout beyond a private network and comes before everything else in this phase
- [ ] Close the open registration endpoint (`POST /collectors`) or put it behind the enrollment token
- [ ] A Sensors page in the web UI (the list is API only), and per-sensor filters on the dashboard
- [ ] Verify the sensor's hooks in an ephemeral cloud session and on Windows; so far it is proven on Linux against a local collector
- [ ] **Redaction at ingestion** (`catsyphon-7yq` in the [backlog snapshot](../archive/beads-backlog-2026-11.md), promoted). Central collection of transcripts from every machine is not acceptable without secret and PII scrubbing before storage
- [ ] **Run model.** Group a parent session with its subagents and workflow children into one run. Classify each run as interactive, delegated, or scheduled from `entrypoint`, `turnOrigin`, and `permissionMode`. Extends the existing hierarchy and orphan-policy work
- [ ] **OTel as the thin lane.** Accept Claude Code OTLP alongside Codex. Store, join to runs by session id, build no dashboards on it
- [ ] **Read-only MCP server.** Five tools: search runs, get run, get transcript slice, list projects, stats. This is the first agent-facing surface and replaces the semantic-search epic
- [ ] Watch daemon moves to maintenance mode: bug fixes only, documented as the fallback path

**Removes**: the watch daemon as the primary path; the planned Redis, pub/sub, WebSocket, and coordinator work around it.
**Gate**: for one full week, 100% of Kulesh's sessions across laptop and cloud appear as runs, and "what did my agents do yesterday" is answerable from inside an agent session via MCP.

### Phase 2: Outcome linkage (Q2 2027)

The spine of the product. This is gap G-CS-5 from the February analysis, promoted from P2 to first.

- [ ] **Run to commit.** Deterministic join on the session URL trailer that Claude Code writes into commit messages; fallback join on repo, branch, time window, and files touched
- [ ] **Commit to PR to outcome.** GitHub ingestion for PR state, CI result on first push, review comment count, review rounds, time to merge, and follow-up fix or revert within 14 days
- [ ] **Outcome record per run**: merged clean, merged after rework, abandoned, reverted, no code produced
- [ ] **Three metrics, sliced by project, agent, model, autonomy class**: cost per merged PR, first-pass CI rate, rework rate
- [ ] **Config impact with teeth** (`catsyphon-a15`, `a16`). With outcome labels, "did this CLAUDE.md or skill change reduce rework" becomes a before/after measurement instead of a correlation with sentiment
- [ ] Run detail page shows the outcome chain next to the transcript

**Removes**: health score, sentiment trends, and pairing scores from the default UI. They stay queryable; they stop being the headline.
**Gate**: for the last 90 days of Kulesh's own repos, at least 80% of code-producing runs are linked to an outcome, and the rework-rate ranking by project matches his intuition or surprises him for a reason he can verify.

### Phase 3: Oversight and preceptor (Q3 2027)

The February roadmap's Phases 1-3, built on outcomes instead of on the skill runtime.

- [ ] **Steering events.** Classify human turns as redirect, correction, challenge, design decision, or acceptance. Classify agent claims as verified (tests run, output shown) or asserted
- [ ] **Rubber-stamp rate.** Share of runs accepted with no steering and no verification, weighted by outcome
- [ ] **Misconception detection** against the anti-pattern taxonomy (masked concurrency bug, security bypass, brittle test, and so on). Implemented as plain analysis jobs with versioned rubric prompts and the existing analysis-provenance tables
- [ ] **Judge evaluation set.** 100 or more hand-labeled sessions; every rubric change reports precision and recall. Target stays above 70% precision before anything is shown to a preceptor
- [ ] **Preceptor assignment model and review queue.** "Sessions to review this week", prioritized by bad outcome, detected misconception, and mentee domain gaps
- [ ] **Privacy controls needed for this specific use**: preceptor sees assigned mentees only; mentee can mark a session private

**Removes**: ADR-008 implementation plan and product spec move to `docs/archive/`; ADR-008 marked Superseded.
**Gate**: one real preceptor with two or more mentees uses the review queue for four weeks and reports that it changed what they talked about in 1:1s. If no such pilot can be recruited inside Kulesh's company, the preceptor track is the wrong bet and Phase 4 proceeds on the outcome data alone.

### Phase 4: Close the loop (Q4 2027)

- [ ] **Skills over MCP.** Weekly digest, project retro, and mentee report become markdown skills that call CatSyphon's MCP tools. Customizing analytics means editing a markdown file
- [ ] **Proposed fixes as PRs.** When a failure pattern recurs across runs in a repo, open a PR against that repo's CLAUDE.md or skills with the evidence attached. The existing advisor detectors are the seed
- [ ] **Measure the fix.** Each accepted proposal becomes a config-impact experiment from Phase 2
- [ ] **Scheduled delivery.** Digests arrive where people work instead of on a dashboard page

**Gate**: at least three proposed instruction changes merged with a measured drop in rework rate on the affected repo.

---

## 6. Stop list

`catsyphon-*` ids here and elsewhere in this document refer to the frozen [backlog snapshot](../archive/beads-backlog-2026-11.md).

| Stop | Issues | Why |
|---|---|---|
| Skill runtime, policy engine, certification | ADR-008 follow-through | Agents with skills and MCP are the runtime |
| Redis, pub/sub, SSE, WebSockets, read replicas, daemon coordinator, horizontal scaling | `catsyphon-6al.*`, `9qg.*`, `ke3` | No load that needs it; polling per ADR-006 is fine |
| pgvector, embeddings, RAG explorer, chat UI | `catsyphon-c45.*`, `34q` | The agent with MCP tools is the conversational explorer; Postgres full-text search covers retrieval |
| More usage and cost dashboards | `catsyphon-a11` to `a14`, most of Epic 8 | Commodity. Freeze what exists |
| SSO, SCIM, full RBAC, audit log | `catsyphon-43g`, `8sn`, `6m8` | Defer until a second organization asks. Basic authentication of the read API is not deferred: see Phase 1 |
| New first-party parsers | Cursor, Copilot (already tombstoned) | Two agents done deeply beats six done shallowly. Others arrive through the plugin SDK or the collector protocol |
| Plugin security sandbox | `catsyphon-4rd` | No third-party plugins exist to sandbox |

---

## 7. Risks

| Risk | Mitigation |
|---|---|
| Vendors ship outcome analytics themselves. Vendor OTel already emits commit and PR counts | Stay cross-vendor and transcript-linked. A vendor will not tell you its agent produced more rework than a competitor's |
| Log formats are private internals and can change or disappear | Canary from Phase 0; hook collector depends only on the hook contract and transcript path, which are documented surfaces |
| LLM judges produce plausible but wrong labels | Evaluation set and precision bar in Phase 3; outcomes, not judges, are the ground truth |
| Central transcript collection reads as surveillance | Redaction before storage, private-session flag, preceptor scoping, and aggregate-only views for leadership, all before any team rollout |
| Solo maintainer | Every phase deletes scope; every phase has a stop gate |

---

## 8. Sources

Landscape claims in sections 1 and 3, retrieved 2026-11-27:

- [Claude Code: monitoring usage (OTel)](https://code.claude.com/docs/en/monitoring-usage)
- [Claude Code analytics dashboard](https://docs.anthropic.com/en/docs/claude-code/analytics)
- [AWS: analyzing Claude Code usage with CloudWatch and OpenTelemetry](https://aws.amazon.com/blogs/mt/analyzing-claude-code-usage-with-cloudwatch-and-opentelemetry/)
- [Grafana: Claude Code dashboard](https://grafana.com/grafana/dashboards/25052-claude-code/)
- [Dynatrace: Claude Code agent monitoring](https://www.dynatrace.com/hub/detail/claude-code-agent-monitoring)
- [Arize: open source coding agent tracing](https://arize.com/blog/open-source-coding-agent-tracing/)
- [claudex](https://github.com/utensils/claudex), [Omnilogue](https://github.com/jhlee0409/claude-code-history-viewer), [agent-sessions](https://github.com/alimoradi296/agent-sessions), [sessionlog](https://github.com/npow/sessionlog), [transcripto](https://github.com/Morkeeth/transcripto)
- [Dash0: OpenTelemetry GenAI semantic conventions explained](https://www.dash0.com/knowledge/opentelemetry-genai-semantic-conventions-explained)
- [OTel GenAI conventions are not stable yet (July 2026)](https://dev.to/azena-ai/opentelemetrys-genai-semantic-conventions-are-not-stable-yet-heres-what-actually-shipped-in-2026-3mke)
- [Sonar: AI coding ROI](https://www.sonarsource.com/resources/library/ai-coding-roi/)
- [Waydev: measuring the ROI of AI coding tools](https://waydev.co/features/how-to-measure-the-roi-of-ai-coding-tools/)
- [arXiv 2611.13396: what an engineer's token spend measures](https://arxiv.org/pdf/2611.13396)
- [arXiv 2608.25241: committed AI configuration and quality cost](https://arxiv.org/pdf/2608.25241)
