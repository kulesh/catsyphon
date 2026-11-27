"""Sensor endpoints: join a workspace, ship raw logs, see who is reporting.

A sensor is the simplest kind of collector. It sends session log files as
they are; this server parses and analyses them. Sensors therefore need no
update when an agent changes its log format.
"""

from __future__ import annotations

import gzip
import io
import re
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from catsyphon.api.auth import AuthContext, get_auth_context
from catsyphon.api.routes.collectors import generate_api_key, get_collector_from_auth
from catsyphon.db.connection import get_db
from catsyphon.db.repositories.collector import CollectorRepository
from catsyphon.models.db import CollectorConfig, Conversation
from catsyphon.sensor import SENSOR_SCRIPT
from catsyphon.sensor.enrollment import workspace_for_token
from catsyphon.services.ingestion_service import IngestionService

router = APIRouter(prefix="/sensors", tags=["sensors"])

SENSOR_TYPE = "sensor"
MAX_LOG_BYTES = 512 * 1024 * 1024


class JoinRequest(BaseModel):
    token: str
    hostname: str = Field(min_length=1, max_length=120)
    username: str = Field(min_length=1, max_length=120)
    platform: Optional[str] = Field(default=None, max_length=40)
    sensor_version: Optional[str] = Field(default=None, max_length=40)


class JoinResponse(BaseModel):
    collector_id: uuid.UUID
    api_key: str
    name: str
    workspace: str


class ShipResponse(BaseModel):
    status: str
    conversation_id: Optional[uuid.UUID] = None


class SensorSummary(BaseModel):
    id: uuid.UUID
    name: str
    hostname: Optional[str]
    username: Optional[str]
    platform: Optional[str]
    is_active: bool
    joined_at: datetime
    last_seen_at: Optional[datetime]
    session_count: int
    message_count: int
    last_session_at: Optional[datetime]


@router.get("/sensor.py", response_class=PlainTextResponse, include_in_schema=False)
def sensor_script() -> str:
    """The sensor itself, so every sensor runs the collector's version."""
    return SENSOR_SCRIPT.read_text(encoding="utf-8")


@router.post("/join", response_model=JoinResponse, status_code=status.HTTP_201_CREATED)
def join(request: JoinRequest, db: Session = Depends(get_db)) -> JoinResponse:
    """Register a machine as a sensor and give it its own API key.

    Joining again from the same user and machine replaces that sensor's key
    rather than creating a second sensor.
    """
    workspace = workspace_for_token(db, request.token)
    if workspace is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Enrollment token is not valid. Ask for a new one: "
            "`./catsyphon enroll` on the collector.",
        )

    api_key, api_key_prefix, api_key_hash = generate_api_key()
    name = f"{request.username}@{request.hostname}"
    identity = {
        "hostname": request.hostname,
        "username": request.username,
        "platform": request.platform,
        "sensor_version": request.sensor_version,
    }
    repo = CollectorRepository(db)
    sensor = repo.get_by_name(name, workspace.id)
    if sensor is not None and sensor.collector_type == SENSOR_TYPE:
        sensor.api_key_hash = api_key_hash
        sensor.api_key_prefix = api_key_prefix
        sensor.is_active = True
        sensor.extra_data = {**(sensor.extra_data or {}), **identity}
    else:
        sensor = repo.create(
            name=name,
            collector_type=SENSOR_TYPE,
            workspace_id=workspace.id,
            api_key_hash=api_key_hash,
            api_key_prefix=api_key_prefix,
            is_active=True,
            extra_data=identity,
        )
    db.commit()
    return JoinResponse(
        collector_id=sensor.id, api_key=api_key, name=name, workspace=workspace.name
    )


def _decoded(body: bytes, content_encoding: Optional[str]) -> bytes:
    if content_encoding != "gzip":
        return body
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(body)) as stream:
            data = stream.read(MAX_LOG_BYTES + 1)
    except (OSError, EOFError) as error:
        raise HTTPException(status_code=400, detail=f"Body is not valid gzip: {error}")
    if len(data) > MAX_LOG_BYTES:
        raise HTTPException(status_code=413, detail="Log file is too large")
    return data


@router.post("/logs", response_model=ShipResponse)
async def ship_log(
    request: Request,
    x_log_name: str = Header(..., description="File name of the log on the sensor"),
    content_encoding: Optional[str] = Header(None),
    sensor: CollectorConfig = Depends(get_collector_from_auth),
    db: Session = Depends(get_db),
) -> ShipResponse:
    """Accept one raw session log file and ingest it.

    Sending the same file again is harmless, and sending a file that has
    grown adds only what is new, so a sensor can simply resend any log that
    changed.
    """
    data = _decoded(await request.body(), content_encoding)
    if not data:
        raise HTTPException(status_code=400, detail="Empty log file")
    # The file name is the session id for logs that do not carry one.
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(x_log_name).name)
    if not safe_name.endswith(".jsonl"):
        raise HTTPException(status_code=400, detail="Only .jsonl logs are accepted")

    with tempfile.TemporaryDirectory() as directory:
        log_path = Path(directory) / safe_name
        log_path.write_bytes(data)
        outcome = IngestionService(db).ingest_from_file(
            file_path=log_path,
            workspace_id=sensor.workspace_id,
            source_type="collector",
            enable_tagging=True,
            collector_id=sensor.id,
            developer_username=(sensor.extra_data or {}).get("username"),
        )

    if outcome.status == "error":
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=outcome.error_message or "The log could not be ingested",
        )
    repo = CollectorRepository(db)
    repo.update_heartbeat(sensor.id)
    repo.increment_uploads(sensor.id)
    db.commit()
    return ShipResponse(status=outcome.status, conversation_id=outcome.conversation_id)


@router.get("", response_model=list[SensorSummary])
def list_sensors(
    auth: AuthContext = Depends(get_auth_context), db: Session = Depends(get_db)
) -> list[SensorSummary]:
    """Every sensor in the workspace, with what each has sent.

    To see one sensor's sessions, pass its id as `collector_id` to
    `GET /conversations`.
    """
    totals = {
        row.collector_id: row
        for row in db.query(
            Conversation.collector_id,
            func.count(Conversation.id).label("sessions"),
            func.coalesce(func.sum(Conversation.message_count), 0).label("messages"),
            func.max(Conversation.start_time).label("last_session_at"),
        )
        .filter(
            Conversation.workspace_id == auth.workspace_id,
            Conversation.collector_id.isnot(None),
        )
        .group_by(Conversation.collector_id)
    }
    sensors = (
        db.query(CollectorConfig)
        .filter(
            CollectorConfig.workspace_id == auth.workspace_id,
            CollectorConfig.collector_type == SENSOR_TYPE,
        )
        .order_by(CollectorConfig.name)
    )
    summaries = []
    for sensor in sensors:
        total = totals.get(sensor.id)
        identity = sensor.extra_data or {}
        summaries.append(
            SensorSummary(
                id=sensor.id,
                name=sensor.name,
                hostname=identity.get("hostname"),
                username=identity.get("username"),
                platform=identity.get("platform"),
                is_active=sensor.is_active,
                joined_at=sensor.created_at,
                last_seen_at=sensor.last_heartbeat,
                session_count=total.sessions if total else 0,
                message_count=int(total.messages) if total else 0,
                last_session_at=total.last_session_at if total else None,
            )
        )
    return summaries
