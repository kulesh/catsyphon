#!/usr/bin/env python3
"""Download public agent session logs from the Hugging Face Hub.

The Hub tags datasets of raw session files with ``format:agent-traces`` and
the agent that wrote them (``claude-code``, ``codex``). Sorted by last
modification, they are the freshest public sample of each log format.

The logs are other people's sessions. They are for running
``catsyphon parse-eval`` against, never for committing: write them outside
the repository, and commit only ledger entries and skeletons.

    python3 scripts/harvest_public_logs.py --agent claude-code --out /tmp/logs
    uv run catsyphon parse-eval /tmp/logs

Standard library only, so it runs before the project is installed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

HUB = "https://huggingface.co"
USER_AGENT = "session-log-harvest/1.0"


def _get(url: str, limit: int | None = None) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        data: bytes = response.read() if limit is None else response.read(limit + 1)
    return data


def _get_json(url: str) -> Any:
    return json.loads(_get(url))


def recent_datasets(agent: str, count: int) -> list[dict[str, Any]]:
    """Return the *count* most recently modified trace datasets for *agent*."""
    query = urllib.parse.urlencode(
        [
            ("filter", "format:agent-traces"),
            ("filter", agent),
            ("sort", "lastModified"),
            ("direction", "-1"),
            ("limit", str(count)),
        ]
    )
    datasets: list[dict[str, Any]] = _get_json(f"{HUB}/api/datasets?{query}")
    return datasets


def session_files(dataset: str) -> list[dict[str, Any]]:
    """Return the ``.jsonl`` files in *dataset*, smallest first."""
    quoted = urllib.parse.quote(dataset)
    tree = _get_json(f"{HUB}/api/datasets/{quoted}/tree/main?recursive=true")
    files = [
        entry
        for entry in tree
        if entry.get("type") == "file" and str(entry.get("path", "")).endswith(".jsonl")
    ]
    return sorted(files, key=lambda entry: entry.get("size", 0))


def spread(files: list[dict[str, Any]], count: int) -> list[dict[str, Any]]:
    """Pick *count* files evenly across the size range.

    Small sessions and long ones exercise different record kinds, so a
    sample of only the smallest would miss compaction and subagents.
    """
    if len(files) <= count:
        return files
    step = (len(files) - 1) / (count - 1) if count > 1 else 0
    return [files[round(index * step)] for index in range(count)]


def harvest(
    agent: str, out: Path, datasets: int, per_dataset: int, max_bytes: int
) -> list[dict[str, Any]]:
    out.mkdir(parents=True, exist_ok=True)
    manifest: list[dict[str, Any]] = []
    for dataset in recent_datasets(agent, datasets):
        name = dataset["id"]
        licenses = [t for t in dataset.get("tags", []) if t.startswith("license:")]
        try:
            candidates = [
                entry
                for entry in session_files(name)
                if 0 < entry.get("size", 0) <= max_bytes
            ]
        except (urllib.error.URLError, json.JSONDecodeError) as error:
            print(f"skip {name}: {error}", file=sys.stderr)
            continue
        for entry in spread(candidates, per_dataset):
            path = entry["path"]
            url = (
                f"{HUB}/datasets/{urllib.parse.quote(name)}"
                f"/resolve/main/{urllib.parse.quote(path)}"
            )
            try:
                body = _get(url, limit=max_bytes)
            except urllib.error.URLError as error:
                print(f"skip {name}/{path}: {error}", file=sys.stderr)
                continue
            if len(body) > max_bytes:
                continue
            digest = hashlib.sha256(body).hexdigest()
            # Remote paths are untrusted; the local name is derived, not copied.
            target = out / f"{digest[:16]}.jsonl"
            target.write_bytes(body)
            manifest.append(
                {
                    "file": target.name,
                    "dataset": name,
                    "path": path,
                    "license": licenses[0] if licenses else None,
                    "last_modified": dataset.get("lastModified"),
                    "sha256": digest,
                    "bytes": len(body),
                }
            )
            print(f"{target.name}  {len(body):>9}  {name}")
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--agent", default="claude-code", help="Hub agent tag")
    parser.add_argument("--out", type=Path, required=True, help="Download directory")
    parser.add_argument("--datasets", type=int, default=20)
    parser.add_argument("--per-dataset", type=int, default=5)
    parser.add_argument("--max-bytes", type=int, default=20_000_000)
    args = parser.parse_args()
    manifest = harvest(
        args.agent, args.out, args.datasets, args.per_dataset, args.max_bytes
    )
    print(
        f"{len(manifest)} files from {len({m['dataset'] for m in manifest})} datasets"
    )


if __name__ == "__main__":
    main()
