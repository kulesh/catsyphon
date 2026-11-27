"""
CatSyphon CLI - Main command-line interface for CatSyphon.

Minimal CLI providing essential commands for automation and server management.
For interactive features, use the web UI.
"""

import logging
import re
from pathlib import Path
from typing import Any, Optional

import typer
from rich.console import Console

from catsyphon.logging_config import setup_logging

app = typer.Typer(
    name="catsyphon",
    help="CatSyphon - Coding agent conversation analysis tool",
    no_args_is_help=True,
)

console = Console()


@app.command()
def ingest(
    path: str = typer.Argument(..., help="Path to conversation log file or directory"),
    project: str = typer.Option(None, help="Project name"),
    developer: str = typer.Option(None, help="Developer username"),
    batch: bool = typer.Option(False, help="Process directory in batch mode"),
    dry_run: bool = typer.Option(False, help="Parse without storing to database"),
    force: bool = typer.Option(
        False,
        "--force",
        help="Force re-ingest (skip file deduplication and replace existing conversations)",
    ),
    skip_duplicates: bool = typer.Option(
        True,
        help="[DEPRECATED] Use --force instead. Skip files that have already been processed",
    ),
    enable_tagging: bool = typer.Option(
        False,
        "--enable-tagging",
        help="Enable LLM-based tagging (uses configured LLM provider)",
    ),
) -> None:
    """
    Ingest conversation logs into the database.

    Parse and tag conversation logs, then store them in the database
    for analysis.
    """
    from pathlib import Path

    from catsyphon.config import settings
    from catsyphon.parsers import get_default_registry

    # Initialize logging (fallback to console if file logging not permitted)
    try:
        setup_logging(context="cli")
    except PermissionError:
        # Basic logging to stdout
        import logging

        logging.basicConfig(level=logging.INFO)

    # Handle --force flag and deprecation warning
    if force:
        skip_duplicates = False
        update_mode = "replace"
    else:
        update_mode = "skip"

    # Show deprecation warning if --no-skip-duplicates used
    if not skip_duplicates and not force:
        console.print(
            "[yellow]⚠ Warning: --no-skip-duplicates is deprecated. "
            "Use --force instead.[/yellow]\n"
        )
        # Make deprecated flag work by setting update_mode
        update_mode = "replace"

    console.print(f"[bold blue]Ingesting logs from:[/bold blue] {path}")
    console.print(f"  Project: {project or 'N/A'}")
    console.print(f"  Developer: {developer or 'N/A'}")
    console.print(f"  Batch mode: {batch}")
    console.print(f"  Dry run: {dry_run}")
    console.print(f"  Force: {force}")
    console.print(f"  Update mode: {update_mode}")
    console.print(f"  Skip duplicates: {skip_duplicates}")
    console.print(f"  LLM tagging: {enable_tagging}")
    console.print()

    # Validate tagging configuration if enabled
    if enable_tagging:
        if not settings.llm_configured:
            console.print(
                "[bold red]Error:[/bold red] "
                f"{settings.required_llm_api_key_env()} not set in environment"
            )
            raise typer.Exit(1)
        console.print("[green]✓ LLM tagging will be queued after ingestion[/green]\n")

    # Get parser registry
    registry = get_default_registry()

    # Convert path to Path object
    log_path = Path(path)

    if not log_path.exists():
        console.print(f"[bold red]Error:[/bold red] Path not found: {path}")
        raise typer.Exit(1)

    # Collect files to process

    all_files = []
    if log_path.is_file():
        all_files = [log_path]
    elif log_path.is_dir():
        all_files = list(log_path.rglob("*.jsonl"))
        if not all_files:
            console.print("[yellow]No .jsonl files found in directory[/yellow]")
            raise typer.Exit(0)
    else:
        console.print(f"[bold red]Error:[/bold red] Invalid path: {path}")
        raise typer.Exit(1)

    # Process all files (including metadata-only files)
    files_to_process = all_files

    if not files_to_process:
        console.print("[yellow]No log files found to process[/yellow]")
        raise typer.Exit(0)

    console.print(f"Found {len(files_to_process)} conversational log(s) to process\n")

    # Process files
    successful = 0
    failed = 0
    skipped = 0

    for log_file in files_to_process:
        try:
            console.print(f"[blue]Ingesting:[/blue] {log_file.name}... ", end="")

            # Store to database (unless dry-run)
            if not dry_run:
                from catsyphon.db.connection import db_session
                from catsyphon.pipeline.ingestion import (
                    _get_or_create_default_workspace,
                )
                from catsyphon.services import IngestionService

                try:
                    with db_session() as session:
                        # Get default workspace
                        workspace_id = _get_or_create_default_workspace(session)

                        # Use unified ingestion service
                        service = IngestionService(session)
                        outcome = service.ingest_from_file(
                            file_path=log_file,
                            workspace_id=workspace_id,
                            project_name=project,
                            developer_username=developer,
                            source_type="cli",
                            enable_tagging=enable_tagging,
                        )
                        session.commit()

                        status_label = outcome.status
                        if status_label == "error":
                            color = "red"
                            console.print(
                                f"  [red]✗ Error:[/red] {outcome.error_message}"
                            )
                            failed += 1
                            continue
                        elif status_label in {"duplicate", "skipped"}:
                            color = "yellow"
                        else:
                            color = "green"

                        verb = "Stored" if status_label == "success" else status_label
                        conv_id = outcome.conversation_id
                        tagging_note = (
                            " (tagging queued)"
                            if enable_tagging and status_label == "success"
                            else ""
                        )
                        if conv_id:
                            console.print(
                                f"  [{color}]✓ {verb}[/{color}] "
                                f"conversation={conv_id}{tagging_note}"
                            )
                        else:
                            console.print(
                                f"  [{color}]✓ {verb}[/{color}]{tagging_note}"
                            )

                    if outcome.status in {"duplicate", "skipped"}:
                        skipped += 1
                    else:
                        successful += 1
                except Exception as db_error:
                    console.print(f"  [red]✗ DB Error:[/red] {str(db_error)}")
                    failed += 1
            else:
                # Dry-run parse to validate content and surface skips
                try:
                    registry.parse_with_metadata(log_file)
                    console.print("  [green]✓ Parsed[/green] (dry-run)")
                    successful += 1
                except Exception as parse_error:
                    console.print(f"  [yellow]Skipped:[/yellow] {parse_error}")
                    skipped += 1

        except Exception as e:
            console.print(f"[red]✗[/red] {str(e)}")
            failed += 1
            continue

    # Post-ingestion linking for batch mode (Phase 2: Epic 7u2)
    # Link orphaned agents to parents after all files are processed
    # This handles cases where agents were ingested before their parent conversations
    if not dry_run and log_path.is_dir() and successful > 0:
        console.print()
        console.print("[cyan]Linking orphaned agents to parents...[/cyan]")
        try:
            from catsyphon.db.connection import db_session
            from catsyphon.pipeline.ingestion import (
                _get_or_create_default_workspace,
                link_orphaned_agents,
            )

            with db_session() as session:
                workspace_id = _get_or_create_default_workspace(session)
                linked_count = link_orphaned_agents(session, workspace_id)
                session.commit()
                if linked_count > 0:
                    console.print(
                        f"[green]✓ Linked {linked_count} orphaned agents[/green]"
                    )
                else:
                    console.print("[green]✓ No orphaned agents to link[/green]")
        except Exception as link_error:
            console.print(f"[yellow]⚠ Linking failed:[/yellow] {link_error}")
            # Don't fail the command if linking fails

    # Summary
    console.print()
    console.print("[bold]Summary:[/bold]")
    console.print(f"  Successful: {successful}")
    console.print(f"  Skipped: {skipped}")
    console.print(f"  Failed: {failed}")

    if failed > 0:
        raise typer.Exit(1)


@app.command()
def serve(
    host: str = typer.Option("0.0.0.0", help="Host to bind to"),
    port: int = typer.Option(8000, help="Port to bind to"),
    reload: bool = typer.Option(False, help="Enable auto-reload"),
) -> None:
    """
    Start the FastAPI server.

    Runs the CatSyphon API server for querying conversation data.
    """
    import uvicorn

    console.print("[bold green]Starting CatSyphon API server...[/bold green]")
    console.print(f"  Host: {host}")
    console.print(f"  Port: {port}")
    console.print(f"  Reload: {reload}")
    console.print(f"\n  API docs: http://{host}:{port}/docs")

    uvicorn.run(
        "catsyphon.api.app:app",
        host=host,
        port=port,
        reload=reload,
    )


if __name__ == "__main__":
    app()


@app.command()
def enroll(
    url: Optional[str] = typer.Option(
        None,
        help="URL sensors use to reach this collector's API, "
        "e.g. https://catsyphon.example.com/api",
    ),
    workspace: Optional[str] = typer.Option(
        None, help="Workspace name or slug; not needed when there is only one"
    ),
) -> None:
    """
    Issue an enrollment token and print the command that adds a sensor.

    Run this on the collector. Run the printed command on each machine whose
    agent sessions should be collected. Issuing a new token replaces the old
    one; sensors that have already joined are not affected.
    """
    import socket

    from catsyphon.db.connection import db_session
    from catsyphon.models.db import Workspace
    from catsyphon.sensor.enrollment import issue_token

    with db_session() as session:
        workspaces = session.query(Workspace).filter(Workspace.is_active).all()
        if workspace:
            workspaces = [w for w in workspaces if workspace in (w.slug, w.name)]
        if len(workspaces) != 1:
            names = ", ".join(w.slug for w in workspaces) or "none"
            console.print(
                f"[red]Expected one workspace, found: {names}.[/red] "
                "Pass --workspace, or start the collector once to create one."
            )
            raise typer.Exit(1)
        token = issue_token(session, workspaces[0])
        session.commit()
        workspace_name = workspaces[0].name

    api_url = (url or f"http://{socket.gethostname()}:3000/api").rstrip("/")
    console.print(f"Enrollment token for workspace [bold]{workspace_name}[/bold]:")
    print(f"\n  {token}\n")
    console.print("On each machine to collect from, run:")
    print(
        "\n  mkdir -p ~/.catsyphon && "
        f"curl -fsSL {api_url}/sensors/sensor.py -o ~/.catsyphon/sensor.py && "
        f"python3 ~/.catsyphon/sensor.py join {api_url} --token {token}\n"
    )
    if url is None:
        console.print(
            "[yellow]The URL above is a guess from this machine's hostname.[/yellow] "
            "Pass --url if sensors reach the collector some other way."
        )


@app.command(name="parse-eval")
def parse_eval(
    paths: list[Path] = typer.Argument(
        ..., help="Session log files, or directories to search for *.jsonl"
    ),
    skeleton: Optional[Path] = typer.Option(
        None,
        help="Write a scrubbed, structure-only copy of a single log here, "
        "for use as a test fixture",
    ),
) -> None:
    """
    Measure how faithfully the parsers read real session logs.

    Reports, per agent and CLI version, the paths the format ledger has
    never classified (drift) and the facts where parser and raw log
    disagree. The output contains field names and counts, never log
    content, so it is safe to paste into an issue. Exits 1 if anything
    does not conform.
    """
    from collections import Counter, defaultdict

    from rich.table import Table

    from catsyphon.parsers.conformance import evaluate
    from catsyphon.parsers.conformance.skeleton import skeletonize

    setup_logging(context="cli")
    logging.getLogger("catsyphon.parsers").setLevel(logging.ERROR)

    files = sorted(
        {
            file
            for path in paths
            for file in (path.rglob("*.jsonl") if path.is_dir() else [path])
        }
    )
    if not files:
        console.print("[red]No .jsonl files found[/red]")
        raise typer.Exit(1)

    if skeleton is not None:
        if len(files) != 1:
            console.print("[red]--skeleton needs exactly one log file[/red]")
            raise typer.Exit(1)
        count = skeletonize(files[0], skeleton)
        console.print(f"Wrote {count} scrubbed records to {skeleton}")

    def release(version: str) -> tuple[int, ...]:
        return tuple(int(part) for part in re.findall(r"\d+", version)[:3])

    groups: dict[tuple[str, str], list[Any]] = defaultdict(list)
    unaccounted: dict[str, Counter[str]] = defaultdict(Counter)
    failed: Counter[str] = Counter()
    errors: Counter[str] = Counter()
    skipped = 0
    for file in files:
        report = evaluate(file)
        if report.log_format is None:
            skipped += 1
            continue
        agent = report.log_format
        groups[(agent.label, report.agent_version or "unknown")].append(report)
        unaccounted[agent.name].update(report.unaccounted)
        failed.update(f"{agent.label}: {r.name}" for r in report.failed_invariants)
        if report.error:
            errors[f"{agent.label}: {report.error}"] += 1

    table = Table(title="Parser conformance")
    table.add_column("Agent")
    for column in ("CLI version", "Logs", "Conform", "Ledger coverage", "Drift paths"):
        table.add_column(column, justify="right")
    for agent_label, version in sorted(groups, key=lambda g: (g[0], release(g[1]))):
        reports = groups[(agent_label, version)]
        drift = {path for report in reports for path in report.unaccounted}
        coverage = sum(report.coverage for report in reports) / len(reports)
        table.add_row(
            agent_label,
            version,
            str(len(reports)),
            str(sum(report.conforms for report in reports)),
            f"{coverage:.1%}",
            str(len(drift)),
        )
    console.print(table)
    if skipped:
        console.print(
            f"Skipped {skipped} file(s) that name no CLI version: "
            "not session logs in a known format."
        )

    if failed:
        console.print(
            "\n[bold]Parser disagrees with the raw log[/bold] (logs affected)"
        )
        for name, count in failed.most_common():
            console.print(f"  {count:>5}  {name}")
    if errors:
        console.print("\n[bold]Parser crashed[/bold] (logs affected)")
        for error, count in errors.most_common():
            console.print(f"  {count:>5}  {error}", markup=False)
    for ledger_name, paths_seen in sorted(unaccounted.items()):
        if not paths_seen:
            continue
        console.print(
            "\n[bold]Paths not in the ledger[/bold] "
            "(add each to \\[consumed] or \\[ignored] in "
            f"parsers/conformance/ledgers/{ledger_name}.toml)"
        )
        for path, count in sorted(paths_seen.items()):
            print(f'"{path}" = ""  # seen {count}x')

    if failed or errors or any(unaccounted.values()):
        raise typer.Exit(1)
    console.print("\n[green]All logs conform.[/green]")
