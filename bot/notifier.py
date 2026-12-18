import asyncio
import httpx
from loguru import logger
from . import config

async def send_telegram_message(message: str, use_html: bool = True):
    if not config.TELEGRAM_BOT_TOKEN or not config.TELEGRAM_CHAT_ID:
        logger.warning(" Telegram not configured - skipping notification")
        return

    url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": config.TELEGRAM_CHAT_ID,
        "text": message,
    }
    if use_html:
        payload["parse_mode"] = "HTML"

    for attempt in (1, 2):
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.post(url, json=payload)

            if response.status_code == 200:
                logger.info(" Telegram message sent successfully")
                return
            
            logger.error(f" Telegram API error: {response.status_code} - {response.text[:300]}")
            return
        except Exception as exc:
            logger.error(f" Failed to send Telegram message ({attempt}/2): {type(exc).__name__}: {exc!r}")
            if attempt == 1:
                await asyncio.sleep(1)


async def notify_startup():
    await send_telegram_message("<b>Bot started and running 24/7 Unified Mode!</b>", use_html=True)


async def notify_error(error_message: str):
    await send_telegram_message(f"<b>Bot Error:</b>\n<code>{error_message}</code>", use_html=True)


async def notify_job_seen():
    await send_telegram_message("<b>I see a job!</b>\nClaiming now...", use_html=True)


async def notify_job_claimed(weighted_words: int, total_words: int, price: str = "N/A"):
    """Notifies when a job is claimed, including progress toward the 20k word limit."""
    price_str = f"€{float(price.replace(',', '')):.2f}" if price != "N/A" else "N/A"
    message = (
        "<b>Job Claimed Successfully!</b>\n\n"
        f"<b>Weighted Words:</b> {weighted_words}\n"
        f"<b>Price:</b> {price_str}\n"
        f"<b>Total Claimed:</b> {total_words} / 20,000 words"
    )
    await send_telegram_message(message, use_html=True)


async def notify_word_limit_reached(total_words: int):
    """Notifies when the bot switches from claiming to processing."""
    message = (
        " <b>Word Limit Reached!</b>\n\n"
        f"Total claimed: <b>{total_words}</b> words.\n"
        "Switching to <b>Processing Workflow</b> to clear the queue..."
    )
    await send_telegram_message(message, use_html=True)


async def notify_claiming_resumed():
    """Notifies when the queue is cleared and the bot goes back to hunting."""
    message = (
        " <b>Queue Cleared!</b>\n\n"
        "All available jobs processed. Word count reset to 0.\n"
        "Resuming <b>Claiming Workflow</b>..."
        "..."
    )
    await send_telegram_message(message, use_html=True)

