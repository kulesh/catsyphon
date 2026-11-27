# Getting Started with CatSyphon

**For individual developers who want to analyze their AI coding assistant conversations.**

This guide gets you up and running with CatSyphon in a few minutes.

---

## What You'll Need

- **Docker** (Docker Desktop, Colima, or any other runtime)
- **Your session logs**: Claude Code keeps them in `~/.claude/projects/`, Codex in `~/.codex/sessions/`

---

## Install

```bash
git clone https://github.com/kulesh/catsyphon.git
cd catsyphon
./catsyphon up
```

`./catsyphon up` finds your Claude Code and Codex log directories, starts the database, API and web UI, and begins importing. When it prints `Ready`, open **http://localhost:3000**.

```bash
./catsyphon status    # what is running
./catsyphon logs      # backend logs
./catsyphon down      # stop; your data is kept
./catsyphon reset     # delete everything and start over
```

To collect from more than one machine, see [Team Deployment](enterprise-deployment.md). To work on CatSyphon itself, see [Contributing](../../CONTRIBUTING.md).

---

## Your First Logs

`./catsyphon up` already watches the log directories it found, so sessions appear without further setup. To add another directory, go to **Ingestion** in the sidebar and choose **Add Directory**.

### Explore Your Data


- **Dashboard** - Overview of all your sessions
- **Sessions** - Browse individual conversations
- **Analytics** - Tool usage, sentiment trends, file changes
- **Health** - AI collaboration effectiveness score

---

## Understanding the Dashboard

### Session Archive
Browse all your AI coding sessions. Each card shows:
- Session name and project
- Git branch (if available)
- Token usage
- Plan indicator (if Claude made a plan)

### Analytics
- **Tool Usage** - Which tools Claude uses most (Read, Edit, Bash, etc.)
- **Sentiment** - Track frustration vs. productivity over time
- **Files Changed** - Most frequently modified files

### Health Score
An overall effectiveness score based on:
- Session success rates
- Error patterns
- Tool efficiency
- Completion rates

---

## Optional: AI-Powered Tagging

For deeper insights, let CatSyphon tag sessions with an LLM:

1. Copy `.env.example` to `.env`
2. Set `LLM_PROVIDER`, `LLM_MODEL` and the matching API key (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY` or `GOOGLE_API_KEY`)
3. Run `./catsyphon up` again

CatSyphon will analyze sessions for:
- Intent (feature, bug fix, refactor, learning)
- Outcome (success, partial, failed)
- Sentiment score
- Key problems encountered

**Cost:** ~$0.01 per conversation (using gpt-4o-mini)

---

## Troubleshooting

### `./catsyphon up` says Docker is not running or resources are too low

Start your Docker runtime. CatSyphon asks for at least 4 CPUs and 4 GB of memory; raise the runtime's limits, or lower the check with `MIN_DOCKER_CPUS` and `MIN_DOCKER_MEMORY_GB`.

### No sessions appear

```bash
./catsyphon status          # shows which log directories were detected
ls ~/.claude/projects/      # should contain .jsonl files
./catsyphon logs            # ingestion errors show up here
```

### Something else

`./catsyphon logs` first. `./catsyphon reset` followed by `./catsyphon up` starts from an empty database.

---

## Next Steps

- **Watch multiple directories** - Add more log sources from the Ingestion page
- **Enable auto-refresh** - Dashboard updates every 15 seconds by default
- **Explore Analytics** - Find patterns in your AI collaboration

---

## Getting Help

- **Issues**: https://github.com/kulesh/catsyphon/issues
- **Documentation**: [Full Docs](../INDEX.md)

---

*Happy analyzing!*
