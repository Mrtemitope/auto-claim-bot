"""Small file-backed command queue shared by the control API and worker."""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import config


COMMAND_FILE = Path(config.LOG_DIR) / "bot_command.json"


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def request_portal_refresh() -> dict[str, str]:
    """Queue a portal refresh for the worker's next safe loop boundary."""
    payload = {
        "command": "refresh_portal",
        "request_id": uuid.uuid4().hex,
        "requested_at": _utc_now(),
    }
    COMMAND_FILE.parent.mkdir(parents=True, exist_ok=True)
    temporary = COMMAND_FILE.with_name(f".{COMMAND_FILE.name}.{payload['request_id']}.tmp")
    temporary.write_text(json.dumps(payload), encoding="utf-8")
    temporary.replace(COMMAND_FILE)
    return payload


def consume_command() -> dict | None:
    """Read and remove the next queued command, if one exists."""
    if not COMMAND_FILE.exists():
        return None
    claimed_file = COMMAND_FILE.with_suffix(".processing")
    try:
        os.replace(COMMAND_FILE, claimed_file)
    except FileNotFoundError:
        # Another consumer got the command first.
        return None
    try:
        payload = json.loads(claimed_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        try:
            claimed_file.unlink()
        except OSError:
            pass
        return None
    try:
        claimed_file.unlink()
    except OSError:
        pass
    return payload if isinstance(payload, dict) else None
