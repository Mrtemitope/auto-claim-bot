"""Scoring path for Current Jobs whose names start with audit or QA."""

from __future__ import annotations

from loguru import logger
from playwright.async_api import Page

from .ai_engine import ModelRateLimit, ai_engine
from .job_kind import job_filename
from .qa_automation import QAAutomation
from .scoring_automation import ScoringAutomation
from .scoring_progress import clear, next_segment, save_next
from .segment_processor import SegmentProcessor

SCORING_BATCH_SIZE = 50
BATCH_PAUSE_MS = 10_000
_RATE_LIMIT_WAIT_MS = 90_000
_RETRY_WAIT_MS = 15_000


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

    if resume_at > 1:
        logger.info(
            f"Resuming {filename} at segment {resume_at}. "
            "Earlier segments are already saved."
        )
        await _reveal_segment(segments, resume_at)

    processed: set[int] = set()
    scored = 0
    fixed = 0
    failed = 0
    stalls = 0
    batch_no = 0
    load_tries: dict[int, int] = {}

    while True:
        visible = await segments.visible_window()
        if not visible and not processed:
            logger.warning("No segments found on scoring job. Skipping.")
            await processor.return_to_jobs()
            return "skipped"

        pending = [
            row for row in visible
            if int(row["seq"]) >= resume_at and int(row["seq"]) not in processed
        ]
        if not pending:
            before = {int(row["seq"]) for row in visible}
            await _wait_for_next_segments(segments)
            after_rows = await segments.visible_window()
            after = {int(row["seq"]) for row in after_rows}
            if after and after != before:
                stalls = 0
                logger.info("Visible window is done. Loaded the next segments.")
                continue
            stalls += 1
            if stalls >= 3:
                logger.info(
                    f"No further segments after segment {max(processed) if processed else 0}. "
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
            if await segments.row_already_confirmed(seq):
                logger.info(f"Segment {seq} is already confirmed. Moving to the next one.")
                processed.add(seq)
                save_next(filename, seq + 1)
                resume_at = seq + 1
                continue
            attempts = 0
            while True:
                outcome = await _score_one(segments, scoring, seq, source, target)
                if not outcome.get("retry"):
                    break
                attempts += 1
                if attempts >= 3:
                    save_next(filename, seq)
                    logger.error(
                        f"Segment {seq} still failed after 3 tries. "
                        f"Progress saved. The next run continues at segment {seq}."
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
                    await _wait_for_next_segments(segments)
                    continue
                logger.warning(
                    f"Segment {seq} still did not load after 3 waits. "
                    "Leaving it and moving on."
                )
                processed.add(seq)
                failed += 1
                continue
            processed.add(seq)
            save_next(filename, seq + 1)
            resume_at = seq + 1
            scored += outcome["scored"]
            fixed += outcome["fixed"]
            failed += outcome["failed"]

        logger.info(
            f"Batch {batch_no} done. Processed {len(processed)}. "
            f"Scored: {scored}, fixed: {fixed}, failed: {failed}"
        )
        await _wait_for_next_segments(segments)

    opened["segments_found"] = len(processed)
    opened["scoring_errors"] = scored
    opened["scoring_fixed"] = fixed
    logger.info(f"All mounted segments are done ({len(processed)}). Running QA.")

    qa = QAAutomation(page)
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
    while stalls < 4:
        rows = await segments.visible_window()
        seqs = [int(row["seq"]) for row in rows]
        if any(seq >= target for seq in seqs):
            logger.info(f"Segment {target} is in the current window.")
            return
        window_max = max(seqs) if seqs else 0
        if window_max <= last_max:
            stalls += 1
        else:
            stalls = 0
            last_max = window_max
        await segments.scroll_next_window()
    logger.warning(f"Could not scroll to segment {target}. Scoring the rows that are visible.")


async def _wait_for_next_segments(segments) -> None:
    """Give the editor time to mount the next rows before they are read."""
    logger.info("Waiting 10 seconds for the next segments to load...")
    await segments.scroll_next_window()
    await segments.page.wait_for_timeout(BATCH_PAUSE_MS)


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

    errors = list(result.get("errors") or [])
    corrected = str(result.get("corrected_target") or "").strip()

    if errors:
        counts["scored"] = 1
        if corrected and corrected != target.strip():
            if await segments.fill_number(seq, corrected, source):
                counts["fixed"] = 1
            else:
                logger.warning(f"Segment {seq}: correction did not stick; still logging the error.")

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
