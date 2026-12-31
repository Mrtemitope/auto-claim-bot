"""Files for one job under data/scoring/<job id>/."""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime
from pathlib import Path

from .. import config
from .model import Proposal, Snapshot, to_dict


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def read_json(path: Path, default=None):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


class JobStore:
    def __init__(self, job_id: str, root: Path | None = None):
        if not re_ok(job_id):
            raise ValueError(f"Invalid job id: {job_id!r}")
        self.job_id = job_id
        self.dir = (root or Path(config.SCORING_DIR)) / job_id
        self.snapshot_path = self.dir / "snapshot.json"
        self.draft_path = self.dir / "draft.json"
        self.sheet_path = self.dir / "review.xlsx"
        self.cache_path = self.dir / "draft_cache.json"
        self.journal_path = self.dir / "applied.jsonl"
        self.debug_dir = self.dir / "debug"

    def snapshot(self) -> Snapshot | None:
        d = read_json(self.snapshot_path)
        return Snapshot.from_dict(d) if d else None

    def save_snapshot(self, snap: Snapshot) -> None:
        write_json(self.snapshot_path, to_dict(snap))

    def draft(self) -> list[Proposal] | None:
        d = read_json(self.draft_path)
        return [Proposal.from_dict(p) for p in d["proposals"]] if d else None

    def save_draft(self, proposals: list[Proposal]) -> None:
        write_json(self.draft_path, {"created": now(), "proposals": [to_dict(p) for p in proposals]})

    def archive(self, *paths: Path) -> None:
        """Move files aside so earlier work is never overwritten."""
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        for path in paths:
            if path.exists():
                dest = self.dir / "archive" / stamp
                dest.mkdir(parents=True, exist_ok=True)
                shutil.move(str(path), dest / path.name)

    def journal(self, **entry) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        with self.journal_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": now(), **entry}, ensure_ascii=False) + "\n")

    def debug(self, name: str, html: str) -> Path:
        self.debug_dir.mkdir(parents=True, exist_ok=True)
        path = self.debug_dir / f"{name}.html"
        path.write_text(html or "", encoding="utf-8")
        return path


def re_ok(job_id: str) -> bool:
    return bool(job_id) and job_id.replace("-", "").replace("_", "").isalnum()
