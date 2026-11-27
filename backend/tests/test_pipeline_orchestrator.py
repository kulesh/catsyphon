import json
import tempfile
from pathlib import Path

from catsyphon.db.repositories import ConversationRepository
from catsyphon.services.ingestion_service import IngestionService


def _write_jsonl(path: Path, lines: list[str]) -> None:
    path.write_text("\n".join(lines) + "\n")


def test_ingest_log_file_full_parse(db_session, sample_workspace):
    """Integration: full parse + ingest via ingestion service creates conversation."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        path = Path(f.name)
    _write_jsonl(
        path,
        [
            '{"sessionId":"orchestrator-1","version":"2.0.17","type":"user","message":{"role":"user","content":"Hi"},"uuid":"m1","timestamp":"2025-01-01T00:00:00Z"}',
            '{"sessionId":"orchestrator-1","version":"2.0.17","type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"Hello"}]},"uuid":"m2","timestamp":"2025-01-01T00:00:01Z"}',
        ],
    )

    service = IngestionService(db_session)
    outcome = service.ingest_from_file(
        file_path=path,
        workspace_id=sample_workspace.id,
        project_name=None,
        developer_username=None,
        source_type="cli",
    )
    db_session.commit()

    conv = ConversationRepository(db_session).get(outcome.conversation_id)
    assert conv is not None
    assert outcome.status == "success"
    assert conv.message_count == 2


def test_ingest_log_file_incremental_append(db_session, sample_workspace):
    """Integration: reingesting appended file increases message_count."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        path = Path(f.name)
    _write_jsonl(
        path,
        [
            '{"sessionId":"orchestrator-inc","version":"2.0.17","type":"user","message":{"role":"user","content":"Hi"},"uuid":"m1","timestamp":"2025-01-01T00:00:00Z"}',
        ],
    )

    service = IngestionService(db_session)
    outcome = service.ingest_from_file(
        file_path=path,
        workspace_id=sample_workspace.id,
    )
    db_session.commit()
    conv = ConversationRepository(db_session).get(outcome.conversation_id)
    assert conv is not None
    assert conv.message_count == 1

    # Append a new line and re-run with incremental enabled
    _write_jsonl(
        path,
        [
            '{"sessionId":"orchestrator-inc","version":"2.0.17","type":"user","message":{"role":"user","content":"Hi"},"uuid":"m1","timestamp":"2025-01-01T00:00:00Z"}',
            '{"sessionId":"orchestrator-inc","version":"2.0.17","type":"assistant","message":{"role":"assistant","content":[{"type":"text","text":"More"}]},"uuid":"m2","timestamp":"2025-01-01T00:00:02Z"}',
        ],
    )

    outcome2 = service.ingest_from_file(
        file_path=path,
        workspace_id=sample_workspace.id,
    )
    db_session.commit()
    conv2 = ConversationRepository(db_session).get(outcome2.conversation_id)
    assert conv2 is not None
    assert conv2.id == conv.id
    assert conv2.message_count == 2
    assert outcome2.messages_added == 1


def test_ingest_log_file_duplicate_returns_duplicate_status(
    db_session, sample_workspace
):
    """Ingesting the same file twice does not add new messages."""
    with tempfile.NamedTemporaryFile(mode="w", suffix=".jsonl", delete=False) as f:
        path = Path(f.name)
    _write_jsonl(
        path,
        [
            '{"sessionId":"orchestrator-dupe","version":"2.0.17","type":"user","message":{"role":"user","content":"Hi"},"uuid":"m1","timestamp":"2025-01-01T00:00:00Z"}',
        ],
    )

    service = IngestionService(db_session)
    first = service.ingest_from_file(
        file_path=path,
        workspace_id=sample_workspace.id,
    )
    db_session.commit()
    assert first.status == "success"
    assert first.conversation_id is not None

    second = service.ingest_from_file(
        file_path=path,
        workspace_id=sample_workspace.id,
    )
    db_session.commit()
    assert second.status == "success"
    assert second.messages_added == 0
    assert second.conversation_id == first.conversation_id


def _file_touches(db_session, conversation_id) -> dict[str, tuple[str, int, int]]:
    from catsyphon.models.db import FileTouched

    rows = db_session.query(FileTouched).filter_by(conversation_id=conversation_id)
    return {
        row.file_path: (row.change_type, row.lines_added, row.lines_deleted)
        for row in rows
    }


def test_codex_patch_is_recorded_as_file_changes(
    db_session, sample_workspace, tmp_path
):
    """File touches come from the parser's code changes, whatever the agent."""
    diff = "--- a/app.py\n+++ b/app.py\n@@ -1,2 +1,3 @@\n keep\n-old\n+new\n+more\n"
    records = [
        {
            "type": "session_meta",
            "payload": {
                "id": "0198a4c2-7b1e-7c40-9d2e-3f5a6b7c8d9e",
                "cwd": "/work/project",
                "originator": "codex_cli_rs",
                "cli_version": "0.147.0",
            },
        },
        {
            "type": "response_item",
            "payload": {
                "type": "custom_tool_call",
                "name": "apply_patch",
                "input": "*** Begin Patch",
                "call_id": "call_1",
            },
        },
        {
            "type": "event_msg",
            "payload": {
                "type": "patch_apply_end",
                "call_id": "call_1",
                "success": True,
                "changes": {
                    "/work/project/app.py": {"type": "update", "unified_diff": diff},
                    "/work/project/new.py": {"type": "add", "content": "a\nb\n"},
                },
            },
        },
        {
            "type": "response_item",
            "payload": {
                "type": "custom_tool_call_output",
                "call_id": "call_1",
                "output": "Success",
            },
        },
    ]
    log_file = tmp_path / "rollout-2026-08-13T15-20-00-0198a4c2.jsonl"
    log_file.write_text(
        "\n".join(
            json.dumps({"timestamp": f"2026-08-13T15:20:0{index}.000Z", **record})
            for index, record in enumerate(records)
        )
        + "\n"
    )

    outcome = IngestionService(db_session).ingest_from_file(
        file_path=log_file, workspace_id=sample_workspace.id, project_name="Test"
    )
    db_session.commit()

    assert _file_touches(db_session, outcome.conversation_id) == {
        "/work/project/app.py": ("edit", 2, 1),
        "/work/project/new.py": ("create", 2, 0),
    }


def test_claude_code_edit_keeps_its_line_counts(db_session, sample_workspace, tmp_path):
    """An Edit is one change with its size, not also a bare 'write'."""
    envelope = {
        "sessionId": "7c1f2c1e-0d6f-4b6e-9a53-2f4a4a9d1e10",
        "version": "2.1.332",
        "cwd": "/repo",
        "gitBranch": "main",
        "isSidechain": False,
    }
    records = [
        {
            **envelope,
            "type": "user",
            "uuid": "u-1",
            "timestamp": "2026-11-27T18:22:37.000Z",
            "message": {"role": "user", "content": "rename it"},
        },
        {
            **envelope,
            "type": "assistant",
            "uuid": "a-1",
            "timestamp": "2026-11-27T18:22:38.000Z",
            "apiBlockIndex": 0,
            "message": {
                "id": "msg_01",
                "role": "assistant",
                "model": "claude-fable-5-2",
                "content": [
                    {
                        "type": "tool_use",
                        "id": "toolu_1",
                        "name": "Edit",
                        "input": {
                            "file_path": "/repo/app.py",
                            "old_string": "a\nb",
                            "new_string": "a\nc\nd",
                        },
                    },
                    {
                        "type": "tool_use",
                        "id": "toolu_2",
                        "name": "Read",
                        "input": {"file_path": "/repo/README.md"},
                    },
                ],
            },
        },
    ]
    log_file = tmp_path / "7c1f2c1e-0d6f-4b6e-9a53-2f4a4a9d1e10.jsonl"
    log_file.write_text("\n".join(json.dumps(record) for record in records) + "\n")

    outcome = IngestionService(db_session).ingest_from_file(
        file_path=log_file, workspace_id=sample_workspace.id, project_name="Test"
    )
    db_session.commit()

    touches = _file_touches(db_session, outcome.conversation_id)
    assert touches["/repo/README.md"] == ("read", 0, 0)
    change_type, lines_added, lines_deleted = touches["/repo/app.py"]
    assert change_type == "edit"
    assert (lines_added, lines_deleted) != (0, 0)
    assert len(touches) == 2
