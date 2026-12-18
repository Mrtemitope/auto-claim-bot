from html import escape
from loguru import logger
from ..notifier import send_telegram_message


async def notify_job_completed(
    job_label: str,
    segment_count: int,
    qa_passed: bool,
    status: str,
) -> None:
    """Send one job's result to Telegram."""
    qa_line = "passed" if qa_passed else "not passed"
    status_emoji = "✅" if status == "completed" else "⚠️"
    
    message = (
        f"{status_emoji} <b>Job {status.capitalize()}</b>\n"
        f"<b>Job:</b> {escape(job_label)}\n"
        f"<b>Segments:</b> {segment_count}\n"
        f"<b>QA:</b> {qa_line}"
    )
    
    logger.info(f"Job log: {job_label} | segments={segment_count} | QA {qa_line} | {status}")
    await send_telegram_message(message, use_html=True)


async def notify_session_summary(completed: int, skipped: int) -> None:
    """Send the totals for one processing pass over the jobs list."""
    message = (
        "<b>Processing Session Finished</b>\n"
        f"<b>Completed:</b> {completed}\n"
        f"<b>Skipped:</b> {skipped}\n\n"
        "Returning to claiming phase..."
    )
    await send_telegram_message(message, use_html=True)