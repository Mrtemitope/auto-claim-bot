import asyncio
import re
import threading
import sys
from pathlib import Path

from loguru import logger
from playwright.async_api import Page

from .browser import create_browser
from .commands import consume_command
from .claimer import (
    login, 
    check_and_claim, 
    notify_error, 
    load_claimed_words, 
    save_claimed_words,
    get_actual_claimed_words_from_portal
)
from .atms_urls import is_auth_url
from .translator.editor_kind import detect_editor_kind
from .translator.job_kind import is_scoring_job
from .translator.job_processor import JobProcessor
from .translator.notifier import notify_job_completed, notify_session_summary
from .translator.qa_automation import QAAutomation
from .translator.segment_processor import SegmentProcessor
from .notifier import (
    send_telegram_message,
    notify_startup, 
    notify_word_limit_reached, 
    notify_claiming_resumed
)
from . import config
from .control_server import start_control_server
from .mode_manager import get_mode, set_mode
from .runtime_status import read_status, write_status

WORD_LIMIT = 20000  # The threshold to switch from claiming to processing
HEARTBEAT_INTERVAL = 5
AUTH_RETRY_DELAY = 60


def _configure_file_logging() -> None:
    log_path = Path(config.LOG_DIR) / "bot.log"
    logger.add(
        log_path,
        rotation="10 MB",
        retention="7 days",
        encoding="utf-8",
        level="INFO",
    )


def _write_claimed_words(total: int, page_url: str = "") -> int:
    save_claimed_words(total)
    write_status(
        mode=get_mode(),
        claimed_words=total,
        word_limit=WORD_LIMIT,
        page_url=page_url,
        bot_running=True,
    )
    logger.info(f"📊 Claim pool: {total} / {WORD_LIMIT}")
    return total


async def _publish_claimed_words(page: Page) -> int:
    """Read remaining claimed words from Job Offers and push them to the dashboard."""
    total = await get_actual_claimed_words_from_portal(page)
    return _write_claimed_words(total, page.url)


async def _publish_remaining_from_current_jobs(
    processor: JobProcessor,
    *,
    completed_weighted: int | None = None,
) -> int:
    """Update the claim pool from Current Jobs. Does not open Job Offers."""
    remaining = await processor.remaining_weighted_words()
    if remaining is None and completed_weighted:
        remaining = max(0, load_claimed_words() - int(completed_weighted))
        logger.info(
            f"Claim pool fallback: subtracted {completed_weighted} weighted words."
        )
    if remaining is None:
        remaining = load_claimed_words()
        logger.warning("Could not read remaining weighted words from Current Jobs.")
    return _write_claimed_words(remaining, processor.page.url)


async def _return_to_claiming_loop(page: Page) -> None:
    """After Current Jobs is empty, resume the Job Offers claiming loop."""
    set_mode("claiming")
    await notify_claiming_resumed()
    logger.info("🔄 Queue cleared. Auto-switching to CLAIMING...")
    try:
        await page.goto(config.TARGET_URL, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(2000)
        refreshed = await _publish_claimed_words(page)
        logger.info(f"📊 Claimed words after processing: {refreshed}")
    except Exception as exc:
        logger.warning(f"Could not open Job Offers after processing: {exc}")


async def _status_heartbeat(page: Page, status_state: dict[str, str]) -> None:
    """Keep the dashboard heartbeat fresh during long-running jobs."""
    while True:
        await asyncio.sleep(HEARTBEAT_INTERVAL)
        try:
            page_url = page.url if not page.is_closed() else ""
        except Exception:
            page_url = ""
        write_status(
            bot_running=True,
            state=status_state.get("state", "running"),
            page_url=page_url,
            last_error=status_state.get("last_error", ""),
        )


async def _reauthenticate_if_needed(page: Page, status_state: dict[str, str]) -> bool:
    """Re-authenticate once when the portal sends the worker to Cognito."""
    if not is_auth_url(page.url):
        return True

    status_state["state"] = "auth_required"
    status_state["last_error"] = "Portal session requires sign-in."
    write_status(
        bot_running=False,
        state="auth_required",
        page_url=page.url,
        last_error=status_state["last_error"],
    )
    logger.warning("Portal session is on the sign-in page. Re-authenticating...")

    if await login(page):
        status_state["state"] = "running"
        status_state["last_error"] = ""
        write_status(
            bot_running=True,
            state="running",
            page_url=page.url,
            last_error="",
        )
        logger.info("Portal session restored.")
        return True

    logger.error("Portal sign-in did not complete. Pausing the worker for retry.")
    return False


async def _run_pending_command(page: Page, status_state: dict[str, str]) -> bool:
    """Execute one queued control command at a safe loop boundary."""
    command = consume_command()
    if not command:
        return True

    command_name = str(command.get("command") or "")
    request_id = str(command.get("request_id") or "unknown")
    if command_name != "refresh_portal":
        logger.warning(f"Ignoring unknown worker command: {command_name}")
        write_status(
            last_command=request_id,
            command_status="rejected",
            last_error=f"Unknown command: {command_name}",
        )
        return True

    logger.info(f"Refreshing portal for dashboard request {request_id}...")
    status_state["state"] = "refreshing"
    write_status(
        bot_running=True,
        state="refreshing",
        page_url=page.url,
        last_command=request_id,
        command_status="running",
        last_error="",
    )
    try:
        await page.reload(
            wait_until="domcontentloaded",
            timeout=config.PAGE_LOAD_TIMEOUT,
        )
        await page.wait_for_timeout(1500)
        if not await _reauthenticate_if_needed(page, status_state):
            write_status(
                bot_running=False,
                state="auth_required",
                page_url=page.url,
                last_command=request_id,
                command_status="failed",
                last_error="Portal refresh reached the sign-in page.",
            )
            return False
        status_state["state"] = "running"
        write_status(
            bot_running=True,
            state="running",
            page_url=page.url,
            last_command=request_id,
            command_status="completed",
            last_error="",
        )
        logger.info(f"Portal refresh completed for dashboard request {request_id}.")
        return True
    except Exception as exc:
        status_state["state"] = "error"
        status_state["last_error"] = str(exc)
        write_status(
            bot_running=True,
            state="error",
            page_url=page.url,
            last_command=request_id,
            command_status="failed",
            last_error=str(exc),
        )
        logger.error(f"Portal refresh failed: {exc}")
        return True


def mode_switcher_thread():
    """Listen for keyboard input to switch modes"""
    print("\n" + "="*50)
    print("🎮 CONTROLS:")
    print("  Press 'M' + Enter to switch modes")
    print("  Press 'Q' + Enter to quit")
    print("="*50 + "\n")
    
    while True:
        try:
            user_input = input().strip().lower()
            if user_input == 'm':
                new_mode = "processing" if get_mode() == "claiming" else "claiming"
                set_mode(new_mode)
                logger.info(f"🔄 MODE SWITCHED TO: {new_mode.upper()}")
            elif user_input == 'q':
                logger.info("👋 Quitting bot...")
                sys.exit(0)
        except Exception:
            pass

async def process_all_available_jobs(page: Page) -> dict[str, int]:
    """Work EVERY available job until the queue is empty, then return totals."""
    processor = JobProcessor(page)
    attempted: set[str] = set()
    completed = 0
    skipped = 0
    pages_scanned = 0
    jobs_processed = 0

    # Loop until no more jobs can be opened on any page
    auth_retries = 0
    while True:
        opened = await processor.open_next_job(attempted)
        if opened and opened.get("error") == "auth_required":
            auth_retries += 1
            if auth_retries > 2:
                logger.error("TWE auth failed after retries; leaving jobs queued.")
                await notify_error("TWE OAuth login failed while opening jobs. Check cloud credentials.")
                break
            logger.warning("Re-authenticating portal session before opening jobs again...")
            from .claimer import login

            if await login(page):
                attempted.clear()
                if await processor.navigate_to_jobs():
                    continue
            break

        if not opened:
            # No more jobs on this page, try next page
            if await processor.go_to_next_page():
                pages_scanned += 1
                continue
            # No more pages or no jobs at all
            break

        outcome = await _work_open_job(processor.page, processor, opened)
        if outcome == "completed":
            completed += 1
            weighted = opened.get("weighted_words")
            await _publish_remaining_from_current_jobs(
                processor,
                completed_weighted=int(weighted) if weighted is not None else None,
            )
        else:
            skipped += 1
        
        jobs_processed += 1

    await notify_session_summary(completed, skipped)
    return {"completed": completed, "skipped": skipped, "processed": jobs_processed}

async def _work_open_job(page: Page, processor: JobProcessor, opened: dict) -> str:
    """Run one open job. Scoring jobs branch; MTPE stays on the DeepL path."""
    label = str(opened.get("label") or opened.get("title") or "job")
    kind = str(opened.get("kind") or ("scoring" if is_scoring_job(label) else "mtpe"))
    # A scoring filename always wins: the MTPE path must never touch a scoring job.
    if kind != "scoring" and (is_scoring_job(label) or await detect_editor_kind(page) == "scoring"):
        kind = "scoring"
    logger.info(f"Processing job: {label} | kind={kind}")

    if kind == "scoring":
        await _prepare_scoring_job(page, label)
        await processor.return_to_jobs()
        return "skipped"

    return await _work_mtpe_job(page, processor, opened, label)


_scoring_seen: set[str] = set()


async def _prepare_scoring_job(page: Page, label: str) -> None:
    """Optionally draft a review sheet. Scoring jobs are never edited or completed here."""
    match = re.search(r"/job/(\d+)", page.url or "")
    job_id = match.group(1) if match else ""
    if (job_id or label) in _scoring_seen:
        return
    _scoring_seen.add(job_id or label)
    if not (config.SCORING_AUTO_DRAFT and job_id):
        logger.info(f"Leaving scoring job {label} for review: python -m bot.scoring snapshot {job_id}")
        return
    try:
        from .scoring.editor import Editor
        from .scoring.store import JobStore
        from .scoring.workflow import make_draft, take_snapshot

        store = JobStore(job_id)
        if store.sheet_path.exists():
            return
        snap = store.snapshot()
        if not (snap and snap.complete):
            snap = await take_snapshot(Editor(page), store)
        await make_draft(store, snap)
        await send_telegram_message(f"Scoring draft ready for review: {label}\n{store.sheet_path}", use_html=False)
    except Exception as exc:
        logger.error(f"Scoring draft failed: {label}: {exc}")
        await notify_error(f"Scoring draft failed: {label}: {exc}")


async def _work_mtpe_job(
    page: Page,
    processor: JobProcessor,
    opened: dict,
    label: str,
) -> str:
    """Ordinary MTPE: DeepL fill, portal QA, confirm, Complete."""
    segments_found = 0
    qa_passed = False

    try:
        segment_processor = SegmentProcessor(page)
        segments = await segment_processor.extract_segments()
        segments_found = len(segments)
        logger.info(f"Extracted {segments_found} segments.")
        if not segments:
            logger.warning("No segments found. Leaving this job uncompleted.")
            await processor.return_to_jobs()
            await notify_job_completed(label, 0, False, "skipped")
            return "skipped"

        translated = await segment_processor.translate_all_segments(segments)
        filled = await segment_processor.fill_all_segments(translated)
        if filled != len(translated):
            logger.warning("Not every segment was filled. Leaving this job uncompleted.")
            await processor.return_to_jobs()
            await notify_job_completed(label, segments_found, False, "skipped")
            return "skipped"

        qa_passed = await QAAutomation(page).run_qa_and_fix_errors()
        if not qa_passed:
            logger.warning("QA did not pass. Leaving this job uncompleted.")
            await processor.return_to_jobs()
            await notify_job_completed(label, segments_found, False, "skipped")
            return "skipped"

        await segment_processor.confirm_open_segments()
        qa = QAAutomation(page)
        logger.info("Running final QA after confirm...")
        qa_passed = await qa.run_qa_and_fix_errors()
        if not qa_passed:
            logger.warning("Final QA still has errors. Leaving this job uncompleted.")
            await processor.return_to_jobs()
            await notify_job_completed(label, segments_found, False, "skipped")
            return "skipped"

        qa_passed = await qa.reignore_and_run_qa()
        if not qa_passed:
            logger.warning("Last QA after ignore still has errors. Leaving this job uncompleted.")
            await processor.return_to_jobs()
            await notify_job_completed(label, segments_found, False, "skipped")
            return "skipped"

        finished = await processor.complete_current_job_and_return(str(opened.get("key") or ""))
        if not finished:
            logger.warning("QA passed, but Complete was not clicked. Leaving this job uncompleted.")
            await notify_job_completed(label, segments_found, True, "skipped")
            return "skipped"

        await notify_job_completed(label, segments_found, True, "completed")
        logger.info(f"✅ Completed job: {label}")
        return "completed"

    except Exception as exc:
        logger.error(f"Job failed: {label}: {exc}")
        await notify_error(f"Job failed: {label}: {exc}")
        await processor.return_to_jobs()
        await notify_job_completed(label, segments_found, qa_passed, "skipped")
        return "skipped"

async def unified_24_7_loop(page: Page) -> bool:
    """Alternate between claiming and processing jobs until interrupted."""
    logger.info("🚀 Starting 24/7 Unified Claim & Process Loop...")
    check_count = 0
    status_state = {"state": "running", "last_error": ""}
    heartbeat = asyncio.create_task(_status_heartbeat(page, status_state))
    write_status(
        bot_running=True,
        state="running",
        word_limit=WORD_LIMIT,
        page_url=page.url,
        last_error="",
    )

    try:
        while True:
            try:
                if not await _run_pending_command(page, status_state):
                    return False
                if not await _reauthenticate_if_needed(page, status_state):
                    write_status(
                        bot_running=False,
                        state="auth_required",
                        page_url=page.url,
                        last_error="Portal sign-in failed.",
                    )
                    return False

                status_state["state"] = "running"
                status_state["last_error"] = ""
                mode = get_mode()
                status_state["state"] = mode
                logger.info(f"🔧 Current bot mode: {mode.upper()}")

                should_process_mode = mode == "processing"
                if mode == "claiming" and "offers" not in page.url.lower():
                    logger.info("🔄 Navigating to Job Offers page to claim...")
                    await page.goto(config.TARGET_URL, wait_until="domcontentloaded", timeout=30000)
                    await page.wait_for_timeout(2000)
                    if not await _reauthenticate_if_needed(page, status_state):
                        return False

                if should_process_mode or "twe.atms" in page.url.lower():
                    total_claimed_words = load_claimed_words()
                else:
                    total_claimed_words = await get_actual_claimed_words_from_portal(page)
                    if not await _reauthenticate_if_needed(page, status_state):
                        return False
                    save_claimed_words(total_claimed_words)

                logger.info(f"📊 Current claimed words: {total_claimed_words} / {WORD_LIMIT}")
                write_status(
                    mode=mode,
                    state=status_state["state"],
                    claimed_words=total_claimed_words,
                    word_limit=WORD_LIMIT,
                    page_url=page.url,
                    bot_running=True,
                    last_error="",
                )

                should_claim = mode == "claiming" and total_claimed_words < WORD_LIMIT
                should_process = should_process_mode or total_claimed_words >= WORD_LIMIT

                if should_claim:
                    # --- CLAIMING PHASE ---

                    status_state["state"] = "claiming"
                    check_count += 1
                    if check_count % 60 == 0:
                        logger.info("🔄 Periodic hard reload of Offers page...")
                        try:
                            await page.reload(wait_until="domcontentloaded", timeout=30000)
                            await page.wait_for_timeout(3000)
                        except Exception as e:
                            logger.warning(f"Periodic reload failed: {e}")
                        check_count = 0

                    claimed, weighted_words = await check_and_claim(page)
                    if claimed:
                        new_total = await get_actual_claimed_words_from_portal(page)
                        save_claimed_words(new_total)
                        logger.info(f"✅ Claimed {weighted_words} words. Total: {new_total}/{WORD_LIMIT}")
                        if new_total >= WORD_LIMIT:
                            set_mode("processing")
                            logger.info("🎯 Word limit reached after claim — switching to PROCESSING.")
                        await asyncio.sleep(config.CHECK_INTERVAL)
                    else:
                        await asyncio.sleep(config.CHECK_INTERVAL)

                elif should_process:
                    # --- PROCESSING PHASE ---
                    status_state["state"] = "processing"
                    if total_claimed_words >= WORD_LIMIT:
                        logger.info(f"🎯 Word limit ({WORD_LIMIT}) reached!")
                        await notify_word_limit_reached(total_claimed_words)
                    else:
                        logger.info("🔧 Manual mode switch to PROCESSING")

                    processor = JobProcessor(page)
                    if not await processor.navigate_to_jobs():
                        if not await _reauthenticate_if_needed(page, status_state):
                            return False
                        logger.error("Failed to navigate to Current Jobs. Reloading...")
                        await page.reload(wait_until="domcontentloaded", timeout=config.PAGE_LOAD_TIMEOUT)
                        continue

                    await _publish_remaining_from_current_jobs(processor)
                    summary = await process_all_available_jobs(page)
                    logger.info(
                        f"📊 Processing complete. Completed: {summary['completed']}, "
                        f"Skipped: {summary['skipped']}"
                    )

                    await _return_to_claiming_loop(page)
                    check_count = 0
                    await asyncio.sleep(config.CHECK_INTERVAL)

            except Exception as e:
                if "closed" in str(e).lower():
                    logger.warning("🚨 Browser closed unexpectedly. Restarting...")
                    status_state["state"] = "error"
                    status_state["last_error"] = "Browser closed unexpectedly."
                    write_status(
                        bot_running=False,
                        state="error",
                        page_url="",
                        last_error=status_state["last_error"],
                    )
                    return False

                logger.error(f"❌ Loop error: {e}")
                status_state["state"] = "error"
                status_state["last_error"] = str(e)
                write_status(
                    bot_running=True,
                    state="error",
                    page_url=page.url,
                    last_error=str(e),
                )
                await notify_error(f"Loop error: {e}")
                await asyncio.sleep(10)
    finally:
        heartbeat.cancel()
        try:
            await heartbeat
        except asyncio.CancelledError:
            pass

async def main():
    _configure_file_logging()
    logger.info("Starting Auto-Claim & Work Bot (24/7 Unified Mode)...")
    await notify_startup()
    stop = False

    # Start mode switcher thread
    mode_thread = threading.Thread(target=mode_switcher_thread, daemon=True)
    mode_thread.start()

    control_runner = await start_control_server()
    write_status(
        bot_running=False,
        state="starting",
        last_error="",
        command_status="",
    )

    while not stop:
        playwright = None
        browser = None
        context = None
        restart_delay = 10
        
        try:
            logger.info("Initializing browser and logging in...")
            write_status(bot_running=True, state="logging_in", last_error="")
            playwright, browser, context, page = await create_browser()

            if not await login(page):
                logger.error("Login failed - bot cannot continue")
                await notify_error("Login failed - retrying soon")
                write_status(
                    bot_running=False,
                    state="auth_required",
                    page_url=page.url,
                    last_error="Login failed or still requires sign-in.",
                )
                restart_delay = AUTH_RETRY_DELAY
                continue

            # Start the unified 24/7 loop
            loop_success = await unified_24_7_loop(page)
            if not loop_success:
                logger.warning("Unified loop exited. Restarting...")
                restart_delay = (
                    AUTH_RETRY_DELAY
                    if read_status().get("state") == "auth_required"
                    else 10
                )

        except KeyboardInterrupt:
            logger.info("Bot stopped by user (CTRL+C)")
            stop = True
            restart_delay = 0
        except Exception as exc:
            logger.error(f"Fatal error: {exc}")
            await notify_error(f"Fatal error: {exc}")
            write_status(
                bot_running=False,
                state="error",
                last_error=str(exc),
            )
            restart_delay = 30
        finally:
            try:
                if context is not None: await context.close()
                if browser is not None: await browser.close()
                if playwright is not None: await playwright.stop()
            except Exception:
                pass

            current_status = read_status()
            write_status(
                bot_running=False,
                state="stopped" if stop else current_status.get("state", "stopped"),
                last_error=current_status.get("last_error", ""),
            )
            
            if restart_delay and not stop:
                logger.info(f"Waiting {restart_delay} seconds before restarting...")
                await asyncio.sleep(restart_delay)

if __name__ == "__main__":
    asyncio.run(main())
