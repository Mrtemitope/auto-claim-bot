"""Remember the next scoring segment for each file, across restarts."""

from __future__ import annotations

import json
from pathlib import Path

from .. import config

_PATH = Path(config.LOG_DIR) / "scoring_progress.json"


def _read() -> dict:
    if not _PATH.exists():
        return {}
    try:
        data = json.loads(_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(data: dict) -> None:
    _PATH.parent.mkdir(parents=True, exist_ok=True)
    _PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


def next_segment(filename: str) -> int:
    """First segment that still needs scoring. 1 when this file is new."""
    entry = _read().get(filename) or {}
    try:
        seq = int(entry.get("next_seq") or 1)
    except (TypeError, ValueError):
        return 1
    return seq if seq > 0 else 1


def save_next(filename: str, seq: int) -> None:
    """Record the next segment to score. Earlier numbers are left as they are."""
    if not filename or seq < 1:
        return
    data = _read()
    current = next_segment(filename)
    if seq < current:
        return
    data[filename] = {"next_seq": seq}
    _write(data)


def clear(filename: str) -> None:
    """Drop saved progress after the file is completed."""
    data = _read()
    if filename in data:
        del data[filename]
        _write(data)


def unfinished_filenames() -> set[str]:
    """Files that already have a segment to resume from."""
    names = set()
    for name, entry in _read().items():
        try:
            seq = int((entry or {}).get("next_seq") or 1)
        except (TypeError, ValueError):
            continue
        if seq > 1:
            names.add(name)
    return names
