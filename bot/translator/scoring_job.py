"""Scoring path for Current Jobs whose names start with audit or QA."""

from __future__ import annotations

from loguru import logger
from playwright.async_api import Page

from .. import config
from .ai_engine import ModelRateLimit, ai_engine
from .job_kind import job_filename
from .qa_automation import QAAutomation
from .scoring_automation import ScoringAutomation
from .scoring_progress import clear, done_segments, mark_done, next_segment, save_next
from .segment_processor import SegmentProcessor

SCORING_BATCH_SIZE = 50
BATCH_PAUSE_MS = config.SCORING_SCROLL_PAUSE_MS
_WINDOW_MAX_GAP = config.SCORING_WINDOW_MAX_SEQ_GAP
_RATE_LIMIT_WAIT_MS = 90_000
_RETRY_WAIT_MS = 15_000


def contiguous_pending_rows(
    rows: list[dict],
    resume_at: int,
    *,
    max_gap: int = _WINDOW_MAX_GAP,
) -> list[dict]:
    """Only keep rows that form a continuous run from the resume point (no 65→375 jumps)."""
    ordered = sorted(rows, key=lambda row: int(row["seq"]))
    out: list[dict] = []
    prev: int | None = None
    floor = int(resume_at)
    for row in ordered:
        seq = int(row["seq"])
        if seq < floor:
            continue
        if prev is None:
            if seq > floor + max_gap:
                return out
            out.append(row)
            prev = seq
            continue
        if seq - prev > max_gap:
            break
        out.append(row)
        prev = seq
    return out


async def work_scoring_job(page: Page, processor, opened: dict) -> str:
    """Score every segment in the file, then run portal QA.

    The editor only mounts a window of rows. Each batch of 50 is confirmed
    before the grid is scrolled to the next window. QA starts after the last
    segment, not after the first window.
    """
    label = str(opened.get("label") or opened.get("title") or "job")
    filename = job_filename(label)
    resume_at = next_segment(filename)
    segments = SegmentProcessor(page)
    scoring = ScoringAutomation(page)

    if not await scoring.open_scoring_tab():
        logger.error("Could not open Scoring tab. Skipping job.")
        await processor.return_to_jobs()
        return "skipped"

    total_in_file = await segments.total_segments()
    skip_scoring_loop = False
    if total_in_file and resume_at > total_in_file:
        logger.info(
            f"Saved resume segment {resume_at} is past file total {total_in_file}. "
            "Skipping segment loop and running portal QA."
        )
        save_next(filename, total_in_file)
        skip_scoring_loop = True

    already_done = done_segments(filename)
    already_logged = await scoring.logged_error_segments()
    skip_forever = set(already_done) | set(already_logged)
    if skip_forever:
        logger.info(
            f"Will not touch {len(skip_forever)} segments that are already "
            "scored, entered, or saved from the last run."
        )
        while resume_at in skip_forever:
            resume_at += 1
        save_next(filename, resume_at)

    if resume_at > 1:
        logger.info(
            f"Resuming {filename} at segment {resume_at}. "
            "Earlier segments are already saved."
        )
        await _reveal_segment(segments, resume_at)

    processed: set[int] = set(skip_forever)
    scored = 0
    fixed = 0
    failed = 0
    stalls = 0
    batch_no = 0
    max_seen = 0
    load_tries: dict[int, int] = {}

    def _blocking_seq() -> int | None:
        """Only segments that never loaded block QA; confirm warnings do not."""
        unresolved = [s for s in load_tries if s not in processed]
        return min(unresolved) if unresolved else None

    def _advance_cursor(seq: int) -> None:
        nonlocal resume_at
        if _blocking_seq() is not None:
            return
        next_seq = seq + 1
        while next_seq in processed:
            next_seq += 1
        save_next(filename, next_seq)
        if next_seq > resume_at:
            resume_at = next_seq

    while not skip_scoring_loop:
        visible = await segments.visible_window()
        if not visible and not processed:
            logger.warning("No segments found on scoring job. Skipping.")
            await processor.return_to_jobs()
            return "skipped"

        if visible:
            window_max = max(int(row["seq"]) for row in visible)
            if window_max > max_seen:
                max_seen = window_max

        for row in visible:
            seq = int(row["seq"])
            if seq in processed:
                continue
            reason = _skip_reason(row, skip_forever)
            if not reason:
                continue
            logger.info(f"Segment {seq} {reason}. Leaving it unchanged.")
            processed.add(seq)
            if "locked" not in reason:
                skip_forever.add(seq)
                mark_done(filename, seq, advance=False)

        if _blocking_seq() is None:
            while resume_at in processed:
                resume_at += 1
            save_next(filename, resume_at)

        candidates = [
            row
            for row in visible
            if int(row["seq"]) >= resume_at
            and int(row["seq"]) not in processed
            and not _skip_reason(row, skip_forever)
        ]
        pending = contiguous_pending_rows(candidates, resume_at)
        if candidates and not pending:
            next_seq = min(int(row["seq"]) for row in candidates)
            if next_seq > resume_at + _WINDOW_MAX_GAP:
                logger.warning(
                    f"Next work is segment {next_seq} but resume is {resume_at}. "
                    "Waiting once for rows to mount..."
                )
                await segments.wait_for_settled_window(resume_at, max_rounds=2)
                continue
        if pending and SegmentProcessor.dom_has_seq_jump(
            pending, resume_at, _WINDOW_MAX_GAP
        ):
            logger.warning(
                f"Pending batch jumps ahead of segment {resume_at}. "
                "Waiting once, then scoring only the contiguous run."
            )
            await segments.wait_for_settled_window(resume_at, max_rounds=2)
            continue
        if not pending:
            before = {int(row["seq"]) for row in visible}
            moved = await _wait_for_next_segments(segments, resume_at)
            after_rows = await segments.visible_window()
            after = {int(row["seq"]) for row in after_rows}
            if after:
                after_max = max(after)
                if after_max > max_seen:
                    max_seen = after_max
            if after and after != before:
                stalls = 0
                logger.info("Visible window is done. Loaded the next segments.")
                continue
            stalls += 1
            if stalls >= 3:
                total = await segments.total_segments()
                at_bottom = await segments.is_at_bottom()
                last_seen = max_seen if max_seen > 0 else (max(processed) if processed else 0)
                if at_bottom and (
                    total is None
                    or last_seen >= total
                    or last_seen >= max(resume_at, total - 3)
                ):
                    logger.info(
                        f"Editor is at the bottom (last segment seen: {last_seen}"
                        f"{f', file total: {total}' if total is not None else ''}). "
                        "Continuing to QA."
                    )
                    break
                stalled_mid_file = (
                    moved
                    or not at_bottom
                    or (resume_at > 1 and last_seen < resume_at and (total is None or resume_at <= total))
                    or (total is not None and last_seen < total - 3)
                )
                if stalled_mid_file:
                    blocker = _blocking_seq()
                    keep_at = blocker if blocker is not None else resume_at
                    save_next(filename, keep_at)
                    logger.warning(
                        f"Editor grid stalled after segment {last_seen}"
                        f"{f' of {total}' if total is not None else ''}. "
                        f"Keeping resume point at segment {keep_at} and leaving job open."
                    )
                    opened["segments_found"] = len(processed)
                    await processor.return_to_jobs()
                    return "skipped"
                logger.info(
                    f"No further segments after segment {last_seen}. "
                    f"Processed {len(processed)}."
                )
                break
            logger.info("Scrolling again for the next segments...")
            continue

        stalls = 0
        batch = pending[:SCORING_BATCH_SIZE]
        batch_no += 1
        first_seq = int(batch[0]["seq"])
        last_seq = int(batch[-1]["seq"])
        logger.info(
            f"Scoring batch {batch_no}: segments {first_seq}-{last_seq} "
            f"({len(batch)} in this window, {len(processed)} done so far)"
        )

        for row in batch:
            seq = int(row["seq"])
            source = str(row.get("source") or "")
            target = str(row.get("target") or "")
            skip = await _live_skip_reason(segments, scoring, seq)
            if skip:
                logger.info(f"Segment {seq} {skip}. Leaving it unchanged.")
                load_tries.pop(seq, None)
                processed.add(seq)
                skip_forever.add(seq)
                mark_done(filename, seq, advance=False)
                _advance_cursor(seq)
                continue
            attempts = 0
            while True:
                outcome = await _score_one(segments, scoring, seq, source, target)
                if not outcome.get("retry"):
                    break
                attempts += 1
                if attempts >= 3:
                    blocker = _blocking_seq()
                    save_at = blocker if blocker is not None else seq
                    save_next(filename, save_at)
                    logger.error(
                        f"Segment {seq} still failed after 3 tries. "
                        f"Progress saved. The next run continues at segment {save_at}."
                    )
                    opened["segments_found"] = len(processed)
                    await processor.return_to_jobs()
                    return "skipped"
                wait_ms = _RATE_LIMIT_WAIT_MS if outcome.get("rate_limited") else _RETRY_WAIT_MS
                logger.warning(
                    f"Segment {seq} will be retried in {wait_ms // 1000} seconds "
                    f"(attempt {attempts + 1} of 3)."
                )
                await page.wait_for_timeout(wait_ms)
            if outcome.get("not_loaded"):
                load_tries[seq] = load_tries.get(seq, 0) + 1
                if load_tries[seq] < 3:
                    logger.warning(
                        f"Segment {seq} is not on screen yet. "
                        "Waiting 10 seconds for it to load."
                    )
                    await _wait_for_next_segments(segments, seq)
                    break
                logger.warning(
                    f"Segment {seq} still did not load after 3 waits. "
                    "Leaving it and moving on."
                )
                load_tries.pop(seq, None)
                processed.add(seq)
                failed += 1
                save_next(filename, seq)
                break
            load_tries.pop(seq, None)
            processed.add(seq)
            scored += outcome["scored"]
            fixed += outcome["fixed"]
            if outcome["failed"]:
                failed += outcome["failed"]
            mark_done(filename, seq, advance=False)
            _advance_cursor(seq)

        logger.info(
            f"Batch {batch_no} done. Processed {len(processed)}. "
            f"Scored: {scored}, fixed: {fixed}, failed: {failed}"
        )

    opened["segments_found"] = len(processed)
    opened["scoring_errors"] = scored
    opened["scoring_fixed"] = fixed
    blocker = _blocking_seq()
    if blocker is not None:
        save_next(filename, blocker)
        logger.warning(
            f"Scoring paused before QA at segment {blocker}. "
            "Leaving job open."
        )
        await processor.return_to_jobs()
        return "skipped"
    if failed > 0:
        logger.warning(
            f"{failed} segment(s) had confirm warnings, but scrolling is finished. "
            "Running portal QA anyway."
        )

    logger.info(f"Segment pass finished ({len(processed)} touched). Opening QA.")

    await segments.scroll_to_top()
    qa = QAAutomation(page)
    if not await qa.open_qa_tab():
        logger.warning("QA tab did not open; trying Run QA anyway.")
    qa_ok = await qa.run_qa_and_fix_errors()
    if qa_ok:
        qa_ok = await qa.reignore_and_run_qa()
    if not qa_ok:
        logger.warning("Scoring finished, but portal QA still has errors. Job left open.")
        await processor.return_to_jobs()
        return "skipped"

    finished = await processor.complete_current_job_and_return(str(opened.get("key") or ""))
    if not finished:
        logger.warning("Scoring finished but Complete was not clicked.")
        return "skipped"

    clear(filename)
    logger.info(
        f"Completed scoring job: {label} | segments={len(processed)} | "
        f"errors logged={scored} | targets fixed={fixed}"
    )
    return "completed"


async def _reveal_segment(segments, target: int) -> None:
    """Scroll until the saved segment is on screen, without rescoring earlier rows."""
    stalls = 0
    last_max = 0
    while stalls < 16:
        rows = await segments.visible_window()
        seqs = SegmentProcessor.window_seq_list(rows)
        if any(seq >= target for seq in seqs):
            logger.info(f"Segment {target} is in the current window.")
            return
        window_max = max(seqs) if seqs else 0
        if window_max <= last_max:
            stalls += 1
        else:
            stalls = 0
            last_max = window_max
        await segments.scroll_next_window(gentle=True)
        await segments.page.wait_for_timeout(1500)
    logger.warning(
        f"Could not scroll to segment {target}. "
        "Rows before that number will still be skipped."
    )


def _skip_reason(row: dict, skip_forever: set[int]) -> str:
    """Why this visible row must not be scored. Empty means it still needs work."""
    seq = int(row["seq"])
    if seq in skip_forever:
        return "was already scored on a previous run"
    if row.get("locked"):
        return "is locked"
    if row.get("scored"):
        return "already has a scoring error"
    if row.get("entered"):
        return "is already entered"
    return ""


async def _live_skip_reason(segments, scoring, seq: int) -> str:
    """Re-check the focused row right before scoring it."""
    state = await segments.row_state(seq)
    if state.get("locked"):
        return "is locked"
    if state.get("scored"):
        return "already has a scoring error"
    if state.get("entered"):
        return "is already entered"
    if not await segments.focus_number(seq):
        return ""
    if await scoring.segment_has_errors():
        return "already has a scoring error"
    if await segments.is_locked(seq):
        return "is locked"
    return ""


async def _wait_for_next_segments(segments, resume_at: int) -> bool:
    """Scroll gently and wait until the next segment window is mounted."""
    after = max(1, int(resume_at) - 1)
    rows = await segments.wait_for_settled_window(after)
    return bool(rows)


async def _score_one(segments, scoring, seq: int, source: str, target: str) -> dict:
    """Score one row, confirm it, and return counters for this segment."""
    counts = {"scored": 0, "fixed": 0, "failed": 0}
    if not await segments.focus_number(seq):
        logger.warning(f"Could not focus segment {seq}.")
        counts["not_loaded"] = 1
        return counts

    context_note = await scoring.read_context_note()
    try:
        result = ai_engine.score_segment(source, target, context_note)
    except ModelRateLimit as exc:
        logger.error(f"Scoring rate limit on segment {seq}: {exc}")
        counts["rate_limited"] = 1
        counts["retry"] = 1
        return counts
    except Exception as exc:
        logger.error(f"Scoring failed on segment {seq}: {exc}")
        counts["retry"] = 1
        return counts

    if await scoring.segment_has_errors() or (await segments.row_state(seq)).get("scored"):
        logger.info(f"Segment {seq} already has a scoring error. Leaving it unchanged.")
        return counts
    if await segments.is_locked(seq):
        logger.info(f"Segment {seq} is locked. Leaving it unchanged.")
        return counts

    errors = list(result.get("errors") or [])
    corrected = str(result.get("corrected_target") or "").strip()

    if errors:
        counts["scored"] = 1
        if corrected and corrected != target.strip():
            write = await segments.correct_if_editable(seq, corrected, source)
            if write == "locked":
                logger.info(
                    f"Segment {seq} is locked. Leaving the target and scorecard unchanged."
                )
                return counts
            if write == "filled":
                counts["fixed"] = 1
            else:
                logger.warning(
                    f"Segment {seq}: correction did not stick. Not logging an error."
                )
                return counts

        await scoring.open_scoring_tab()
        await segments.focus_number(seq)
        primary = errors[0]
        if not await scoring.add_error(
            primary.get("issue_type", "Mistranslation"),
            primary.get("severity", "Minor"),
            primary.get("note", ""),
        ):
            counts["failed"] = 1
        if len(errors) > 1:
            second = errors[1]
            await scoring.add_error(
                second.get("issue_type", "Mistranslation"),
                second.get("severity", "Minor"),
                second.get("note", ""),
            )

    confirmed = await segments.confirm_number(seq)
    if confirmed:
        logger.info(f"Segment {seq} confirmed.")
    else:
        logger.warning(f"Segment {seq} was not marked confirmed. Continuing to the next segment.")
        counts["failed"] = 1
    return counts
