"""Work out the untouched LLM output for a segment."""

from __future__ import annotations

import re
from datetime import datetime

from .model import Segment


def squash(text: str | None) -> str:
    return re.sub(r"\s+", "", text or "")


def _created(m: dict) -> datetime:
    try:
        return datetime.strptime(m.get("created", ""), "%d.%m.%Y %H:%M")
    except ValueError:
        return datetime.max


def llm_tm_candidates(seg: Segment) -> list[str]:
    """Exact matches from the 'LLM Output' translation memory, best first."""
    hits = [m for m in seg.tm_matches
            if "llm output" in m.get("name", "").lower()
            and m.get("score", 0) >= 100 and squash(m.get("source")) == squash(seg.source)]
    if not hits:
        return []
    top = max(m["score"] for m in hits)
    hits = sorted((m for m in hits if m["score"] == top), key=_created)
    out: list[str] = []
    for m in hits:
        if all(squash(m["target"]) != squash(o) for o in out):
            out.append(m["target"])
    return out


def resolve_original(seg: Segment) -> None:
    seg.origin_warning = ""
    if seg.locked:
        seg.original, seg.origin = seg.current, "locked"
        return
    cur = squash(seg.current)
    prev = seg.previous if seg.previous and seg.previous.strip() else None
    tms = llm_tm_candidates(seg)

    # "Previous" in the Scoring panel can hold an earlier edit, so the LLM Output TM wins.
    if prev is not None and squash(prev) != cur:
        same = [t for t in tms if squash(t) == squash(prev)]
        if same:
            seg.original, seg.origin = same[0], "scoring panel (Previous)"
            return
        if not tms:
            seg.original, seg.origin = prev, "scoring panel (Previous)"
            seg.origin_warning = ("original comes only from Previous, which may be an earlier edit; "
                                  "confirm it or supply the original with --originals")
            return
    if tms:
        if any(squash(t) == cur for t in tms):
            seg.original, seg.origin = seg.current, "unchanged (matches LLM Output TM)"
            if len(tms) > 1:
                seg.origin_warning = "several LLM Output TM matches exist: " + " || ".join(tms)
        else:
            seg.original, seg.origin = tms[0], "LLM Output TM"
            if len(tms) > 1:
                seg.origin_warning = "several LLM Output TM matches exist: " + " || ".join(tms)
            elif not seg.errors:
                seg.origin_warning = "target differs from the LLM Output TM but has no logged error"
        return
    seg.original = seg.current
    if seg.errors:
        seg.origin = "unverified"
        seg.origin_warning = ("original target could not be confirmed; if the earlier edit is still in "
                              "the target, supply the original with --originals")
    else:
        seg.origin = "current target"


def load_originals(path, snap) -> int:
    """Override originals from JSON {segment: text} or an xlsx/csv with Segment and Target columns."""
    import csv
    import json
    from pathlib import Path

    path = Path(path)
    rows: list[tuple] = []
    if path.suffix.lower() == ".json":
        rows = [(k, None, v, "") for k, v in json.loads(path.read_text(encoding="utf-8-sig")).items()]
    else:
        if path.suffix.lower() == ".csv":
            with path.open(encoding="utf-8-sig", newline="") as fh:
                table = list(csv.reader(fh))
        else:
            from openpyxl import load_workbook
            table = [list(r) for r in load_workbook(path, read_only=True, data_only=True).worksheets[0].iter_rows(values_only=True)]
        head = [re.sub(r"[^a-z]", "", str(h or "").lower()) for h in table[0]]

        def col(*names):
            return next((head.index(n) for n in names if n in head), None)
        c_seq, c_src, c_job = col("segment", "seg", "seq"), col("source"), col("jobname", "job")
        c_tgt = col("originaltarget", "original", "target")
        if c_seq is None or c_tgt is None:
            raise ValueError("The originals file needs 'Segment' and 'Original target' (or 'Target') columns")
        for r in table[1:]:
            get = lambda c: r[c] if c is not None and c < len(r) else None
            rows.append((get(c_seq), get(c_src), get(c_tgt), str(get(c_job) or "")))

    by_seq, count = snap.by_seq(), 0
    for seq, src, tgt, job in rows:
        try:
            seg = by_seq.get(int(str(seq).strip()))
        except ValueError:
            continue
        if not seg or seg.locked or tgt in (None, ""):
            continue
        ids = re.findall(r"\b\d{6,}\b", job)
        if ids and snap.job_id not in ids and not (snap.filename and snap.filename in job):
            continue
        if src and squash(str(src)) != squash(seg.source):
            continue
        if seg.origin != "originals file" or seg.original != str(tgt):
            count += 1
        seg.original, seg.origin, seg.origin_warning = str(tgt), "originals file", ""
    return count
