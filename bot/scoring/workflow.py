"""Snapshot a job read-only, and later apply approved proposals."""

from __future__ import annotations

import json
import re
from dataclasses import asdict

from loguru import logger

from .. import config
from .editor import Editor, EditorError, split_cat, to_errors
from .llm import ScoringModel
from .model import LoggedError, Proposal, Segment, Snapshot
from .recover import resolve_original, squash
from .scorer import draft
from .sheet import write_sheet
from .store import JobStore, now
from .taxonomy import canonical_type, detect_profile
from .validate import build_comment, check_proposal, one_line


def job_id_from(url: str) -> str:
    m = re.search(r"/job/(\d+)", url or "")
    return m.group(1) if m else ""


def _segment(r: dict) -> Segment:
    return Segment(seq=r["seq"], source=r["source"], current=r["current"], locked=r["locked"],
                   confirmed=r["confirmed"], repetition=r["repetition"], has_tags=r["has_tags"])


async def _inspect(ed: Editor, seg: Segment, store: JobStore) -> None:
    before = await ed.js("cat")
    await ed.focus(seg.seq)
    try:
        s = await ed.read_scoring(seg.seq)
    except EditorError as exc:
        if not (store.debug_dir / "scoring_unreadable.html").exists():
            store.debug("scoring_unreadable", await ed.js("html", "#scoring-container"))
        seg.problem = str(exc)
        return
    seg.previous, seg.errors, seg.problem = s["previous"], to_errors(s), ""
    if seg.errors and not (store.debug_dir / "scoring_card.html").exists():
        store.debug("scoring_card", await ed.js("html", "#scoring-container"))
    if not seg.locked:
        seg.context = await ed.read_context()
        seg.terms, seg.tm_matches = split_cat(await ed.read_cat(seg.seq, seg.source, before))
    seg.inspected = True


async def take_snapshot(ed: Editor, store: JobStore, only: set[int] | None = None) -> Snapshot:
    await ed.check_session()
    meta = await ed.meta()
    if not meta["total"] or not meta["has_scoring"]:
        raise EditorError("This page is not a loaded scoring job")
    langs = (meta["source_lang"].lower(), meta["target_lang"].lower())
    if (langs[0] and not langs[0].startswith("ja")) or (langs[1] and not langs[1].startswith("zh")):
        raise EditorError(f"Scoring supports ja -> zh only; this job is {langs[0]} -> {langs[1]}")
    snap = store.snapshot()
    if snap is None:
        snap = Snapshot(job_id=store.job_id, filename=meta["filename"], url=ed.page.url.split("#")[0],
                        total=meta["total"], created=now(), references=meta["references"],
                        profile=detect_profile(meta["references"]))
        if not any("llm output validation" in r.lower() for r in meta["references"]):
            snap.warnings.append("References do not list the LLM Output Validation guide; check that these rules fit this job.")
    segs = snap.by_seq()

    log = await ed.job_log()
    store.debug("scoring_job_view", await ed.js("html", "#scoring-container"))
    snap.logged_total = log["total"]
    logged = set(log["seqs"])
    # Locked rows only matter when they carry errors. If the log is unclear, inspect them all.
    inspect_locked = log["total"] is None or (log["total"] > 0 and not logged)

    def wanted(r: dict) -> bool:
        return not r["locked"] or r["flagged"] or inspect_locked or r["seq"] in logged

    def save():
        snap.segments = [segs[k] for k in sorted(segs)]
        store.save_snapshot(snap)

    order = [n for n in range(1, snap.total + 1) if only is None or n in only]
    failures = 0
    try:
        for i, seq in enumerate(order, 1):
            old = segs.get(seq)
            if old and not old.problem:
                continue
            await ed.check_session()
            r = await ed.reveal(seq)
            for other in await ed.rows():
                n = other["seq"]
                if other["loaded"] and n not in segs and not wanted(other) and (only is None or n in only):
                    segs[n] = _segment(other)
                    resolve_original(segs[n])
            if seq in segs and not segs[seq].problem:
                continue
            seg = _segment(r)
            if wanted(r):
                try:
                    await _inspect(ed, seg, store)
                except Exception as exc:
                    seg.problem = f"could not read segment: {one_line(str(exc))[:200]}"
                failures = failures + 1 if seg.problem else 0
            resolve_original(seg)
            segs[seq] = seg
            if i % 20 == 0:
                save()
                logger.info(f"Snapshot {i}/{len(order)}")
            if failures >= 5:
                raise EditorError(f"Stopped after 5 unreadable segments in a row ({seg.problem}). See {store.debug_dir}")
    finally:
        save()

    snap.segments = [segs[k] for k in sorted(segs)]
    snap.warnings = [w for w in snap.warnings if w.startswith("References")]
    found = sum(len(s.errors) for s in snap.segments)
    if only is None and log["total"] is not None and found < log["total"]:
        # The log may have hidden some rows; sweep the locked rows we skipped.
        for seg in snap.segments:
            if seg.locked and not seg.inspected:
                await _inspect(ed, seg, store)
        found = sum(len(s.errors) for s in snap.segments)
    if only is None and log["total"] is not None and found != log["total"]:
        snap.warnings.append(f"Job view totals {log['total']} errors but {found} were read.")
    if log["total"] is None:
        snap.warnings.append("Could not read the error total in the Job view.")
    bad = [str(s.seq) for s in snap.segments if s.problem]
    if bad:
        snap.warnings.append("Unreadable segments (rerun snapshot to retry): " + ", ".join(bad))
    if only is not None:
        snap.warnings.append("Partial snapshot.")
    snap.complete = only is None and len(snap.segments) == snap.total and not bad
    store.save_snapshot(snap)
    return snap


def desired(p: Proposal) -> list[LoggedError]:
    return [LoggedError(f.issue_type, f.severity, build_comment(f)) for f in p.findings]


def matches(live: list[LoggedError], want: list[LoggedError]) -> bool:
    if len(live) != len(want):
        return False
    left = list(live)
    for w in want:
        for e in left:
            if (canonical_type(e.issue_type) or e.issue_type) == (canonical_type(w.issue_type) or w.issue_type) \
                    and e.severity == w.severity and squash(w.note) in squash(e.note):
                left.remove(e)
                break
        else:
            return False
    return True


async def apply_one(ed: Editor, store: JobStore, seg: Segment, p: Proposal) -> str:
    want = desired(p)
    row = await ed.focus(seg.seq)
    if row["source"] != seg.source or row["locked"] != seg.locked:
        raise EditorError("source or lock state changed since the snapshot")
    live = to_errors(await ed.read_scoring(seg.seq))
    if row["current"] == p.revised and matches(live, want):
        if not seg.locked:
            await ed.confirm(seg.seq)
        return "already applied"
    last = _last_event(store, seg.seq)
    if last and last["event"] == "start":
        if not _left_by_bot(last, row["current"], live):
            raise EditorError("segment changed after an interrupted write; left alone")
    elif last:
        prior = [LoggedError(**e) for e in last["errors"]]
        if row["current"] != last["target"] or not matches(live, prior):
            if not _not_saved(store, seg, row["current"], live, prior):
                raise EditorError(f"segment was changed in the portal after it was applied; left alone "
                                  f"(target now {row['current']!r}, {len(live)} errors)")
            logger.warning(f"Segment {seg.seq}: the earlier write was not kept by the server; writing it again")
    elif row["current"] != seg.current or _key(live) != _key(seg.errors):
        raise EditorError("segment was changed in the portal after the snapshot; left alone")

    if not seg.locked and row["repetition"] and not await ed.disable_propagation(seg.seq):
        raise EditorError("could not turn off auto-propagation; do it by hand and rerun")
    store.journal(seq=seg.seq, event="start", target=row["current"], errors=[asdict(e) for e in live],
                  want_target=p.revised, want_errors=[asdict(e) for e in want])
    await ed.focus(seg.seq)
    await ed.clear_errors(seg.seq)
    if not seg.locked:
        await ed.write_target(seg.seq, seg.source, p.revised)
        await ed.confirm(seg.seq)
        await ed.focus(seg.seq)
        for e in want:
            await ed.add_error(seg.seq, e)
        await ed.confirm(seg.seq)
    await ed.focus(seg.seq)
    final = await ed.row(seg.seq)
    live = to_errors(await ed.read_scoring(seg.seq))
    if final["current"] != p.revised or not matches(live, want):
        store.debug(f"verify_{seg.seq}", await ed.js("html", "#scoring-container"))
        raise EditorError(f"read-back mismatch: {final['current']!r} {[asdict(e) for e in live]}")
    await ed.check_session()
    store.journal(seq=seg.seq, event="done", target=p.revised, errors=[asdict(e) for e in want])
    return "applied"


def _not_saved(store: JobStore, seg: Segment, target: str, live: list[LoggedError], prior: list[LoggedError]) -> bool:
    """True when the server dropped the last write and the segment is back where it started."""
    start = _last_event(store, seg.seq, "start")
    if not start or target != start["target"]:
        return False
    old = [LoggedError(**e) for e in start["errors"]]
    return _key(live) == _key(old) or matches(live, prior)


def _key(errors: list[LoggedError]):
    return sorted((e.issue_type, e.severity, squash(e.note)) for e in errors)


def _left_by_bot(start: dict, target: str, live: list[LoggedError]) -> bool:
    """True only for states an interrupted apply_one can leave behind."""
    old = [LoggedError(**e) for e in start["errors"]]
    new = [LoggedError(**e) for e in start.get("want_errors", [])]
    n = len(live)
    if target == start["target"] and n <= len(old) and _key(live) == _key(old[len(old) - n:]):
        return True
    if "want_target" not in start:
        return False
    if target == "" and not live:
        return True
    if target != start["want_target"] or n > len(new):
        return False
    if n and not live[-1].note.strip():
        new[n - 1].note = ""  # stopped before the note was saved
    return matches(live, new[:n])


async def _check_first(ed: Editor, p: Proposal) -> None:
    """A repeat may only point at an error that is in the portal."""
    for f in p.findings:
        if f.repeat_of:
            await ed.focus(f.repeat_of)
            live = to_errors(await ed.read_scoring(f.repeat_of))
            if (f.issue_type, f.severity) not in {(e.issue_type, e.severity) for e in live}:
                raise EditorError(f"segment {f.repeat_of} has no matching error for this repeat")


def _last_event(store: JobStore, seq: int, event: str | None = None) -> dict | None:
    last = None
    if store.journal_path.exists():
        for line in store.journal_path.read_text(encoding="utf-8").splitlines():
            e = json.loads(line)
            if e["seq"] == seq and (event is None or e["event"] == event):
                last = e
    return last


async def apply_all(ed: Editor, store: JobStore, snap: Snapshot, proposals: list[Proposal], limit: int | None = None) -> dict:
    if job_id_from(ed.page.url) != snap.job_id:
        raise EditorError("The open editor is a different job")
    by_seq = snap.by_seq()
    for p in proposals:
        problems = check_proposal(p, by_seq[p.seq], snap.profile)
        if problems:
            raise EditorError(f"segment {p.seq}: {problems[0]}")
    result = {"applied": [], "already applied": [], "failed": {}}
    streak = 0
    for p in sorted(proposals, key=lambda p: p.seq):
        if limit is not None and len(result["applied"]) >= limit:
            break
        seg = by_seq[p.seq]
        try:
            await ed.check_session()
            await _check_first(ed, p)
            outcome = await apply_one(ed, store, seg, p)
            result[outcome].append(p.seq)
            logger.info(f"Segment {p.seq}: {outcome}")
            streak = 0
        except Exception as exc:
            result["failed"][p.seq] = str(exc)
            logger.error(f"Segment {p.seq} failed: {exc}")
            store.debug(f"failed_{p.seq}", await ed.js("html", "#scoring-container"))
            streak += 1
            if streak >= 3:
                logger.error("Stopping after 3 failures in a row")
                break
    await _verify_saved(ed, store, by_seq, {p.seq: p for p in proposals}, result)
    return result


async def _verify_saved(ed: Editor, store: JobStore, by_seq, props, result, retry: bool = True) -> None:
    """Reload and recheck segments the editor warned about, since the grid can show unsaved text."""
    if not result["applied"]:
        return
    await ed.pause(ed.settle * 4)
    await ed.check_session()
    suspect = sorted(ed.save_warnings & set(result["applied"]))
    if not suspect:
        return
    ed.save_warnings = set()
    logger.info("Reloading the editor to confirm segments " + ", ".join(map(str, suspect)) + " were saved")
    try:
        await ed.reload()
    except Exception as exc:
        logger.warning(f"Could not recheck saved segments: {exc}")
        return
    again = []
    for seq in suspect:
        try:
            if retry:
                if await apply_one(ed, store, by_seq[seq], props[seq]) == "applied":
                    again.append(seq)
            else:
                row = await ed.focus(seq)
                if row["current"] != props[seq].revised or not matches(to_errors(await ed.read_scoring(seq)), desired(props[seq])):
                    raise EditorError("the server did not keep this change; edit it by hand in the portal")
        except Exception as exc:
            result["applied"].remove(seq)
            result["failed"][seq] = str(exc)
            logger.error(f"Segment {seq} failed: {exc}")
    if again:
        ed.save_warnings |= set(again)
        await _verify_saved(ed, store, by_seq, props, result, retry=False)


async def make_draft(store: JobStore, snap, only=None) -> None:
    model = ScoringModel()
    checker = ScoringModel(config.SCORING_CHECK_MODEL) if config.SCORING_CHECK_MODEL else model
    try:
        proposals = await draft(store, snap, model, checker, only)
    finally:
        await model.close()
        if checker is not model:
            await checker.close()
    store.archive(store.draft_path, store.sheet_path)
    store.save_draft(proposals)
    write_sheet(store.sheet_path, snap, proposals)
