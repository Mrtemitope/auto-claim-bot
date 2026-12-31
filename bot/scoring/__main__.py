"""python -m bot.scoring {snapshot,draft,check,apply} <job id>"""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from loguru import logger

from .. import config
from .editor import Editor, EditorError
from .llm import ModelUnavailable
from .recover import load_originals, outdated_originals, resolve_original
from .sheet import read_sheet
from .store import JobStore
from .workflow import apply_all, job_id_from, make_draft, take_snapshot

EDITOR_URL = ("https://twe.atms.a2z.com/twe/translation/job/{}"
              "?atmsServerUrl=https://web.atms.a2z.com&newQAPanel=true&reloadQA=true&perSegmentQA=true")


class Stop(Exception):
    pass


def parse_range(text: str | None) -> set[int] | None:
    if not text:
        return None
    out: set[int] = set()
    for part in text.split(","):
        m = re.fullmatch(r"\s*(\d+)(?:-(\d+))?\s*", part)
        if not m:
            raise argparse.ArgumentTypeError(f"bad segment range '{part}' (use e.g. 1-50,853)")
        out |= set(range(int(m[1]), int(m[2] or m[1]) + 1))
    return out


@asynccontextmanager
async def open_editor(job_id: str, url: str = ""):
    from ..browser import create_browser
    from ..claimer import login
    from ..translator.job_processor import JobProcessor

    pw, _, context, page = await create_browser()
    try:
        if config.LOGIN_URL and not await login(page):
            raise Stop("Login failed")
        await page.goto(url or EDITOR_URL.format(job_id), wait_until="domcontentloaded", timeout=45000)
        proc = JobProcessor(page)
        ready, _ = await proc._ensure_editor_ready()
        if not ready or not await proc._wait_for_editor():
            raise Stop(f"Could not open job {job_id} in the editor")
        if job_id_from(page.url) != job_id:
            raise Stop("The editor opened a different job")
        yield Editor(page)
    finally:
        await context.close()
        await pw.stop()


def _need_snapshot(store: JobStore):
    snap = store.snapshot()
    if snap is None:
        raise Stop(f"No snapshot yet. Run: python -m bot.scoring snapshot {store.job_id}")
    return snap


async def cmd_snapshot(a, store: JobStore) -> int:
    old = store.snapshot()
    if old and not a.fresh and old.complete:
        raise Stop("A complete snapshot already exists. Use --fresh to replace it (the old one is archived).")
    if old and not a.fresh and store.draft_path.exists():
        raise Stop("A draft exists for this partial snapshot. Use --fresh to take a new one.")
    async with open_editor(store.job_id) as ed:
        if a.fresh:
            store.archive(store.snapshot_path, store.draft_path, store.sheet_path, store.journal_path)
        snap = await take_snapshot(ed, store, a.segments)
    print(f"Saved {len(snap.segments)} of {snap.total} segments, "
          f"{sum(len(s.errors) for s in snap.segments)} existing errors -> {store.snapshot_path}")
    for w in snap.warnings:
        print("Warning:", w)
    return 0


async def cmd_draft(a, store: JobStore) -> int:
    snap = _need_snapshot(store)
    if store.sheet_path.exists() and not a.replace:
        raise Stop(f"{store.sheet_path} exists. Use --replace to archive it and draft again.")
    if a.profile:
        snap.profile = a.profile
    for seg in snap.segments:
        if seg.origin != "originals file":
            resolve_original(seg)  # snapshots taken earlier pick up the current rules
    if a.originals:
        n = load_originals(a.originals, snap)
        print(f"Loaded {n} original targets from {a.originals}")
    store.save_snapshot(snap)
    await make_draft(store, snap, a.segments)
    props = store.draft()
    print(f"{sum(len(p.findings) for p in props)} errors proposed, "
          f"{sum(bool(p.flags) for p in props)} segments need a look -> {store.sheet_path}")
    return 0


def _review(a, store: JobStore):
    snap, drafted = _need_snapshot(store), store.draft()
    if drafted is None:
        raise Stop(f"No draft yet. Run: python -m bot.scoring draft {store.job_id}")
    old = outdated_originals(snap)
    if old:
        raise Stop(f"This draft used outdated original targets (segments {', '.join(map(str, old[:10]))}). "
                   f"Run: python -m bot.scoring draft {store.job_id} --replace")
    approved, problems, counts = read_sheet(Path(a.sheet) if a.sheet else store.sheet_path, snap, drafted, a.approve_clean)
    print(f"{counts['approved']} approved, {counts['rejected']} rejected, {counts['undecided']} undecided")
    for m in problems:
        print("Problem:", m)
    if store.journal_path.exists():
        done = {json.loads(l)["seq"] for l in store.journal_path.read_text(encoding="utf-8").splitlines()}
        stale = sorted(done - {p.seq for p in approved})
        if stale:
            print("Note: these segments were written earlier and are not approved now; they stay as written:",
                  ", ".join(map(str, stale)))
    return snap, approved, problems


async def cmd_check(a, store: JobStore) -> int:
    return 1 if _review(a, store)[2] else 0


async def cmd_apply(a, store: JobStore) -> int:
    snap, approved, problems = _review(a, store)
    if problems:
        raise Stop("Nothing was written. Fix the problems above first.")
    if a.segments:
        approved = [p for p in approved if p.seq in a.segments]
    if not approved:
        raise Stop("No approved segments to apply.")
    async with open_editor(store.job_id, snap.url) as ed:
        res = await apply_all(ed, store, snap, approved, a.limit)
    print(f"Applied {len(res['applied'])}, already applied {len(res['already applied'])}, failed {len(res['failed'])}")
    for seq, why in res["failed"].items():
        print(f"Segment {seq}: {why}")
    print("The job was not completed. Check it in the portal and click Complete yourself.")
    return 1 if res["failed"] else 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m bot.scoring", description="Review-first LLM scoring")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_, ranged=True):
        p = sub.add_parser(name, help=help_)
        p.add_argument("job", help="job id or editor URL")
        p.set_defaults(fn=fn)
        if ranged:
            p.add_argument("--segments", type=parse_range, help="limit to e.g. 1-50,853")
        return p

    add("snapshot", cmd_snapshot, "read the job without changing it").add_argument("--fresh", action="store_true")
    p = add("draft", cmd_draft, "score the snapshot and write review.xlsx")
    p.add_argument("--replace", action="store_true")
    p.add_argument("--originals", help="json, csv or xlsx with the untouched LLM targets")
    p.add_argument("--profile", choices=["FMTPE", "LMTPE"])
    for name, fn, h in (("check", cmd_check, "validate the review sheet"), ("apply", cmd_apply, "write approved rows")):
        p = add(name, fn, h, name == "apply")
        p.add_argument("--sheet")
        p.add_argument("--approve-clean", action="store_true", help="treat blank rows without warnings as approved")
        if name == "apply":
            p.add_argument("--limit", type=int, help="stop after writing this many segments")
    a = ap.parse_args(argv)
    job = job_id_from(a.job) or a.job
    if not job.isdigit():
        ap.error("job must be a numeric id or an editor URL")
    Path(config.LOG_DIR).mkdir(parents=True, exist_ok=True)
    logger.add(Path(config.LOG_DIR) / "scoring.log", rotation="10 MB", encoding="utf-8")
    try:
        return asyncio.run(a.fn(a, JobStore(job)))
    except (Stop, EditorError, ModelUnavailable, ValueError, FileNotFoundError) as exc:
        logger.error(str(exc))
        return 2


if __name__ == "__main__":
    sys.exit(main())
