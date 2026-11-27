# Beads Backlog Snapshot

**Date**: 2026-11-27

Final export of open issues from the `bd` (beads) tracker, removed from the repo on this date. Kept so issue ids cited in older docs and commit messages still resolve. This list is frozen and is not the plan of record: see the [2027 roadmap](../strategy/2027-relevance-roadmap.md), whose stop list retires roughly half of these. The full history, including closed issues and descriptions, is in git at `.beads/issues.jsonl` before this commit.

107 issues: 105 open, 2 in progress.

| ID | P | Type | Status | Title |
|---|---|---|---|---|
| `catsyphon-21x` | 1 | epic | open | Epic 8: Agent Effectiveness Analytics Dashboard |
| `catsyphon-28k` | 1 | bug | open | Optimize conversations list query for large workspaces |
| `catsyphon-2ct` | 1 | epic | open | EPIC: Ingestion UX overhaul |
| `catsyphon-3sl` | 1 | task | open | Task 8.4: Code Productivity API |
| `catsyphon-4rd` | 1 | task | open | Plugin Security Sandbox |
| `catsyphon-5z6` | 1 | task | open | AuthN/AuthZ middleware with JWT + API keys |
| `catsyphon-6al.1` | 1 | task | open | Async Watch Daemon Migration |
| `catsyphon-6al.2` | 1 | task | open | Database Connection Pool Tuning |
| `catsyphon-6iy` | 1 | epic | open | Epic: AI Advisor & Automation Recommendations |
| `catsyphon-6yk` | 1 | task | open | Design plan: simplify ingestion + parser architecture |
| `catsyphon-7mg` | 1 | epic | open | EPIC: Project Pages Gap Analysis & Enhancement |
| `catsyphon-7mg.3` | 1 | task | open | Add 'Why' explanations to pairing scores |
| `catsyphon-7sh` | 1 | bug | open | Failed log ingestions don't show on Failed Sessions page - investigate if failures are tracked in DB with error reasons |
| `catsyphon-8f7` | 1 | task | open | Task 8.7: Enhanced Dashboard Page |
| `catsyphon-8sn` | 1 | task | open | RBAC roles, workspace membership, and permission checks |
| `catsyphon-8xl` | 1 | epic | open | Epic: Scale-ready ingestion & processing |
| `catsyphon-9qg.1` | 1 | task | open | Redis Pub/Sub Infrastructure |
| `catsyphon-9qg.2` | 1 | task | open | SSE Ingestion Event Stream |
| `catsyphon-9qg.3` | 1 | task | open | WebSocket Daemon Monitoring |
| `catsyphon-9qg.4` | 1 | task | open | Frontend WebSocket Client |
| `catsyphon-a01` | 1 | feature | open | Ingest Claude token usage analytics from stats-cache.json |
| `catsyphon-a02` | 1 | feature | open | Ingest Claude project memory files |
| `catsyphon-a03` | 1 | feature | open | Ingest global conversation history index |
| `catsyphon-a11` | 1 | feature | open | Cost & ROI dashboard: backend API for token economics |
| `catsyphon-a12` | 1 | feature | open | Cost & ROI dashboard: frontend visualization |
| `catsyphon-a13` | 1 | feature | open | Cross-project activity timeline: backend API |
| `catsyphon-a14` | 1 | feature | open | Cross-project activity timeline: frontend visualization |
| `catsyphon-a8e` | 1 | epic | open | Epic: Enterprise readiness (auth, governance, audit) |
| `catsyphon-c45` | 1 | feature | open | EPIC: Semantic Search & Conversational Data Explorer |
| `catsyphon-c8m` | 1 | task | open | Refine LLM tagging prompts with rubrics |
| `catsyphon-e0m` | 1 | task | open | Task 8.3: Tool Usage Analytics API |
| `catsyphon-k4p` | 1 | epic | open | Epic: Developer/team workflow acceleration |
| `catsyphon-nuk` | 1 | task | open | Task 8.8: Project-Scoped Analytics Tab |
| `catsyphon-pwz` | 1 | task | open | Task 8.11: Backend Tests |
| `catsyphon-xxl` | 1 | task | open | Task 8.9: Analytics Components Library |
| `catsyphon-y33` | 1 | task | open | Task 8.10: Time Range Selector Enhancement |
| `catsyphon-ytk` | 1 | task | open | Task 8.6: Shared Query Infrastructure |
| `catsyphon-1ce` | 2 | feature | open | Parser/format awareness on ingest UI (badges, warnings) |
| `catsyphon-1d9` | 2 | feature | open | Extract code_changes from Codex parser |
| `catsyphon-278` | 2 | task | open | Refactor watch daemon to use upload API instead of direct ingestion |
| `catsyphon-34q` | 2 | task | open | Add pgvector for conversation similarity |
| `catsyphon-5dp` | 2 | task | open | Implement weighted pattern aggregation |
| `catsyphon-6al.3` | 2 | task | open | Parallel Batch Processing |
| `catsyphon-6al.4` | 2 | task | open | Redis Caching Layer |
| `catsyphon-6al.5` | 2 | task | open | Database Read Replicas Support |
| `catsyphon-6al.6` | 2 | task | open | Shared Daemon Coordinator |
| `catsyphon-6m8` | 2 | task | open | Audit log for access, ingestion, and admin actions |
| `catsyphon-6pr` | 2 | feature | open | Add automatic recovery for crashed watch daemons |
| `catsyphon-6xa` | 2 | task | open | Track automation recommendation effectiveness |
| `catsyphon-7g5` | 2 | feature | open | Implement multi-epoch segmentation algorithm for conversation restarts |
| `catsyphon-7mg.4` | 2 | task | open | Add success rate trend visualization |
| `catsyphon-7mg.5` | 2 | task | open | Surface tool effectiveness metrics |
| `catsyphon-7mg.6` | 2 | task | open | Add Workspace Overview dashboard |
| `catsyphon-7mg.7` | 2 | task | open | Add error context with recovery examples |
| `catsyphon-7yq` | 2 | task | open | Configurable PII/secret redaction at ingestion |
| `catsyphon-9qg.5` | 2 | task | open | Upload Progress Streaming |
| `catsyphon-9qg.6` | 2 | task | open | Frontend Upload Progress UI |
| `catsyphon-9qg.7` | 2 | task | open | Live Activity Dashboard Widget |
| `catsyphon-a04` | 2 | feature | open | Ingest Codex SQLite structured metadata |
| `catsyphon-a05` | 2 | feature | open | Ingest Claude standalone plan files |
| `catsyphon-a06` | 2 | feature | open | Capture tool configuration context (settings, plugins, rules) |
| `catsyphon-a07` | 2 | feature | open | Ingest file modification history with diffs |
| `catsyphon-a08` | 2 | feature | open | Ingest agent metadata files from subagents directory |
| `catsyphon-a15` | 2 | feature | open | Config impact analysis: detect and correlate setting changes |
| `catsyphon-a16` | 2 | feature | open | Memory depth analysis: correlate project memory with session quality |
| `catsyphon-a17` | 2 | feature | open | Agent delegation pattern analysis |
| `catsyphon-arx` | 2 | task | open | Integration Tests |
| `catsyphon-c45.1` | 2 | task | open | Setup pgvector extension and embeddings schema |
| `catsyphon-c45.2` | 2 | task | open | Implement embedding generation pipeline |
| `catsyphon-c45.3` | 2 | task | open | Build vector similarity search API |
| `catsyphon-c45.4` | 2 | task | open | Add semantic search UI to frontend |
| `catsyphon-c45.5` | 2 | task | open | Design conversational explorer architecture |
| `catsyphon-c45.6` | 2 | task | open | Implement query understanding and intent detection |
| `catsyphon-c45.7` | 2 | task | open | Build RAG response generation service |
| `catsyphon-cu9` | 2 | feature | open | Post-session recap + markdown export |
| `catsyphon-edv` | 2 | task | open | Double check parsing using whattodoinyourdowntime project log files |
| `catsyphon-gf5` | 2 | task | open | Design conversation canonicalization strategy for LLM analysis |
| `catsyphon-gf5.3` | 2 | task | open | Phase 3: Refactor tagging to use canonical form |
| `catsyphon-hpo` | 2 | feature | in_progress | Add Codex OTEL (OTLP) event ingestion support |
| `catsyphon-idg` | 2 | feature | open | Add cross-project enterprise analytics |
| `catsyphon-ke3` | 2 | task | open | Shared cache for tagging/canonicalization (Redis/S3) |
| `catsyphon-m3v` | 2 | task | open | Data retention policies + delete/export tooling |
| `catsyphon-nh0` | 2 | feature | open | Workflow pattern library (shareable prompt/tool sequences) |
| `catsyphon-q54` | 2 | feature | open | Watch/Live/History tab improvements (lists, search, errors) |
| `catsyphon-s8h` | 2 | task | in_progress | Performance Benchmarks |
| `catsyphon-skm` | 2 | task | open | Write frontend tests for Ingestion page |
| `catsyphon-zs9` | 2 | feature | open | Epic 8: Frontend UI for Insights Visualization |
| `catsyphon-1zn` | 3 | task | open | Persist thinking-time metrics |
| `catsyphon-43g` | 3 | task | open | SSO (SAML/OIDC) + SCIM provisioning |
| `catsyphon-5ce` | 3 | task | open | Architecture Documentation |
| `catsyphon-6al.7` | 3 | task | open | Horizontal Scaling Documentation |
| `catsyphon-7mg.8` | 3 | task | open | Add scope drift detection |
| `catsyphon-981` | 3 | task | open | Add unified tagging settings panel |
| `catsyphon-a09` | 3 | feature | open | Capture shell environment snapshots per session |
| `catsyphon-a10` | 3 | feature | open | Capture installed plugins and skills inventory |
| `catsyphon-c45.8` | 3 | task | open | Create chat-style explorer UI |
| `catsyphon-c45.9` | 3 | task | open | Add project-level explorer integration |
| `catsyphon-duq` | 3 | task | open | Remove deprecated metrics from LLM prompts |
| `catsyphon-gf5.4` | 3 | task | open | Phase 4: API endpoints for canonical representation |
| `catsyphon-gf5.5` | 3 | task | open | Phase 5: Epic 8 analytics integration |
| `catsyphon-jcy` | 3 | feature | open | IDE/CLI hooks for session labeling + quick tags |
| `catsyphon-0xh` | 4 | task | open | Add startup validation tests (currently 75% coverage) |
| `catsyphon-1iz` | 4 | epic | open | Epic: Test backlog (deferred until design changes) |
| `catsyphon-7qg` | 4 | task | open | Add CLI command tests (currently 59% coverage) |
| `catsyphon-hq9` | 4 | task | open | Task 8.12: Frontend Tests & Documentation |
| `catsyphon-p8s` | 4 | task | open | Add integration tests for watch daemon (0% coverage, 236 lines) |
| `catsyphon-t0a` | 4 | task | open | Add conversation repository complex query tests (currently 76%) |
