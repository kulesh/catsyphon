# CatSyphon

Analyze your AI coding assistant conversations. Track what works, find patterns, improve your workflow.

![Mission Control](docs/screenshots/mission-control.png)

---

## Quick Start

```bash
git clone https://github.com/kulesh/catsyphon.git && cd catsyphon
./catsyphon up
```

Open **http://localhost:3000**. CatSyphon finds your Claude Code (`~/.claude/projects/`) and Codex (`~/.codex/sessions/`) logs and starts importing them.

> **Needs**: Docker. Nothing else.

### Collect from several machines

One machine holds the data; the others send their logs to it.

```bash
./catsyphon enroll        # on the collector: prints a one-line command
# run that command on each machine to collect from
```

Each machine then ships its sessions when an agent turn ends, with no daemon to run. The collector parses and analyses everything, per machine and in total. See [Team Deployment](docs/guides/enterprise-deployment.md), including what is and is not secured yet.

> **Optional**: set `LLM_PROVIDER`, `LLM_MODEL` and the matching API key in `.env` for AI-powered tagging.

---

## What You Get

### Browse All Your Projects
See sessions, activity, and navigate to detailed analytics.

![Projects](docs/screenshots/projects.png)

### Session Archive
Search and filter through all your AI-assisted coding sessions. See session names, git branches, token usage, and plan indicators at a glance.

![Session Archive](docs/screenshots/session-archive.png)

### Automatic Ingestion
Point at your log directories and watch them auto-import. Supports live sessions.

![Ingestion](docs/screenshots/ingestion.png)

### Plan Mode Tracking
See Claude's planning process - view plans, track iterations, and compare changes between versions with diff view.

![Plan View](docs/screenshots/plan-view.png)

![Plan Diff](docs/screenshots/plan-diff.png)

### AI Collaboration Health
Get an effectiveness score based on success rates, session patterns, and outcomes.

![Health Score](docs/screenshots/health-score.png)

### Detailed Recommendations
See what's working, what's not, and actionable recommendations.

![Health Report](docs/screenshots/health-report.png)

### Sentiment & Tool Analytics
Track sentiment over time, see which tools are used most, identify top problems.

![Analytics](docs/screenshots/analytics.png)

### AI-Powered Insights
Collaboration quality, agent effectiveness, and scope clarity scores with weekly trends.

![AI Insights](docs/screenshots/ai-insights.png)

### Workflow Patterns
Discover your workflow patterns, learning opportunities, and anti-patterns.

![Patterns](docs/screenshots/patterns.png)

### File Modification Tracking
See which files changed most, lines added/deleted across all sessions.

![Files](docs/screenshots/files.png)

---

## Supported Agents

| Agent | Status |
|-------|--------|
| Claude Code | Built-in |
| OpenAI Codex | Built-in |
| Others | [Plugin SDK](docs/guides/plugin-sdk.md) |

---

## Tech Stack

**Backend**: Python 3.11, FastAPI, PostgreSQL, SQLAlchemy, provider-agnostic LLM adapters (OpenAI/Anthropic/Google)
**Frontend**: React 19, TypeScript, Vite, Tailwind, shadcn/ui

---

## Development

```bash
# Quick start - runs full stack (Colima, PostgreSQL, API, Frontend)
./scripts/dev.sh start

# Or start components separately
./scripts/dev.sh backend         # Backend only
./scripts/dev.sh frontend        # Frontend only

# Other commands
./scripts/dev.sh status          # Check all services
./scripts/dev.sh stop            # Stop everything
./scripts/dev.sh logs            # Stream logs
```

```bash
# Backend tests and quality
cd backend
uv run pytest                    # Tests
uv run mypy src/                 # Type check
uv run black src/ tests/         # Format

# Frontend tests and quality
cd frontend
pnpm test                        # Tests
pnpm tsc --noEmit               # Type check
```

---

## Choose Your Path

| I want to... | Start here |
|-------------|------------|
| **Analyze my own logs locally** | [Getting Started](docs/guides/getting-started.md) |
| **Collect from my team's machines** | [Team Deployment](docs/guides/enterprise-deployment.md) |
| **Use aiobscura as the sensor (local TUI plus forwarding)** | [aiobscura Edge Sensors](docs/collectors/edge-sensors-macos.md) |
| **Build a parser plugin** | [Parser SDK](docs/guides/plugin-sdk.md) |
| **Build a collector client** | [Collector SDK](docs/collectors/sdk.md) |
| **Contribute to CatSyphon** | [Contributing](CONTRIBUTING.md) |

---

## Documentation

See the [Documentation Index](docs/INDEX.md) for the full navigation hub.

### For Users
- [Getting Started](docs/guides/getting-started.md) - Quick start for individual users
- [Team Deployment](docs/guides/enterprise-deployment.md) - One collector, many sensors

### For Developers
- [Parser SDK](docs/guides/plugin-sdk.md) - Add support for other AI assistants
- [Collector SDK](docs/collectors/sdk.md) - Build HTTP clients for CatSyphon
- [Collector Protocol](docs/collectors/protocol.md) - Event streaming API specification
- [aiobscura Edge Sensors](docs/collectors/edge-sensors-macos.md) - aiobscura as the sensor
- [OTEL Ingestion](docs/reference/otel-ingestion.md) - Ingest Codex OTLP events
- [API Reference](docs/reference/api-reference.md) - REST API documentation

### Reference
- [Architecture](docs/architecture/ARCHITECTURE.md) - System design and diagrams
- [Contributing](CONTRIBUTING.md) - Development workflow

---

## License

MIT
