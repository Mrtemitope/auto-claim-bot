"""Small JSON snapshot for the web dashboard."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from . import config

_STATUS_PATH = Path(config.LOG_DIR) / "bot_status.json"
_LOG_TAIL_PATH = Path(config.LOG_DIR) / "bot.log"


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def read_status() -> dict:
    if _STATUS_PATH.exists():
        try:
            data = json.loads(_STATUS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    return {
        "mode": "claiming",
        "claimed_words": 0,
        "word_limit": 20000,
        "page_url": "",
        "bot_running": False,
        "state": "stopped",
        "last_error": "",
        "last_command": None,
        "command_status": "",
        "updated_at": _utc_now(),
        "recent_logs": [],
    }


def write_status(**fields) -> None:
    payload = {**read_status(), **fields, "updated_at": _utc_now()}
    _STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
    _STATUS_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def tail_logs(max_lines: int = 40) -> list[str]:
    if not _LOG_TAIL_PATH.exists():
        return []
    try:
        lines = _LOG_TAIL_PATH.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    return lines[-max_lines:]
