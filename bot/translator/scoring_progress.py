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


def _entry(filename: str) -> tuple[str, dict]:
    data = _read()
    if filename in data and isinstance(data[filename], dict):
        return filename, data[filename]
    for key, entry in data.items():
        if filename and key and (filename in str(key) or str(key) in filename):
            if isinstance(entry, dict):
                return str(key), entry
    return filename, {}


def next_segment(filename: str) -> int:
    """First segment that still needs scoring. 1 when this file is new."""
    _, entry = _entry(filename)
    try:
        seq = int(entry.get("next_seq") or 1)
    except (TypeError, ValueError):
        return 1
    return seq if seq > 0 else 1


def done_segments(filename: str) -> set[int]:
    """Segment numbers that were already scored, locked, or entered."""
    _, entry = _entry(filename)
    nums: set[int] = set()
    for value in entry.get("done") or []:
        try:
            nums.add(int(value))
        except (TypeError, ValueError):
            continue
    return nums


def save_next(filename: str, seq: int) -> None:
    """Record the next segment to score. Earlier numbers are left as they are."""
    if not filename or seq < 1:
        return
    data = _read()
    key, entry = _entry(filename)
    current = next_segment(filename)
    done = sorted(done_segments(filename))
    data[key or filename] = {
        "next_seq": seq if seq >= current else current,
        "done": done,
        **{k: v for k, v in entry.items() if k not in {"next_seq", "done"}},
    }
    _write(data)


def mark_done(filename: str, seq: int, *, advance: bool = True) -> None:
    """Remember that this segment must not be scored again."""
    if not filename or seq < 1:
        return
    data = _read()
    key, entry = _entry(filename)
    done = done_segments(filename)
    done.add(seq)
    current = next_segment(filename)
    data[key or filename] = {
        "next_seq": max(current, seq + 1) if advance else current,
        "done": sorted(done),
        **{k: v for k, v in entry.items() if k not in {"next_seq", "done"}},
    }
    _write(data)


def clear(filename: str) -> None:
    """Drop saved progress after the file is completed."""
    data = _read()
    key, _ = _entry(filename)
    if key in data:
        del data[key]
        _write(data)


def unfinished_filenames() -> set[str]:
    """Every file that still has a row in the progress file."""
    names: set[str] = set()
    for name, entry in _read().items():
        if isinstance(entry, dict) and not entry.get("completed"):
            names.add(name)
    return names


def job_open_priority(filename: str) -> tuple[int, int, str]:
    """Sort key for Current Jobs. Part1 is opened before part2."""
    lowered = (filename or "").lower()
    if "part1" in lowered:
        part = 0
    elif "part2" in lowered:
        part = 1
    else:
        part = 2
    return (part, next_segment(filename), filename)
