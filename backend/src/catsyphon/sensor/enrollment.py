"""Enrollment tokens: how a new sensor proves it may join a workspace.

A token is issued on the collector by someone with a shell there, and is
given to the people setting up sensors. It names its workspace, so a sensor
needs only the collector's URL and the token. Only a hash is stored. Issuing
a new token replaces the old one; sensors that already joined keep working,
because each holds its own API key.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from catsyphon.models.db import Workspace

PREFIX = "cs_enroll_"
SETTINGS_KEY = "sensor_enrollment"


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_token(session: Session, workspace: Workspace) -> str:
    """Create the workspace's enrollment token, replacing any earlier one."""
    token = f"{PREFIX}{workspace.id.hex}_{secrets.token_urlsafe(24)}"
    workspace.settings = {
        **(workspace.settings or {}),
        SETTINGS_KEY: {
            "hash": _hash(token),
            "issued_at": datetime.now(timezone.utc).isoformat(),
        },
    }
    session.flush()
    return token


def workspace_for_token(session: Session, token: str) -> Optional[Workspace]:
    """Return the workspace *token* enrolls into, or None if it is not valid."""
    if not token.startswith(PREFIX):
        return None
    workspace_hex = token[len(PREFIX) :].split("_", 1)[0]
    try:
        workspace_id = uuid.UUID(hex=workspace_hex)
    except ValueError:
        return None
    workspace = session.get(Workspace, workspace_id)
    if workspace is None or not workspace.is_active:
        return None
    stored = (workspace.settings or {}).get(SETTINGS_KEY, {}).get("hash")
    if not stored or not hmac.compare_digest(stored, _hash(token)):
        return None
    return workspace
