import os

from loguru import logger
from playwright.async_api import async_playwright

from . import config


async def create_browser():
    """Launch Chromium the way the ATMS portal can actually render.

    Fingerprint patches and playwright-stealth leave the portal's React
    root empty, so this browser is a normal window with the login locale set.
    """
    logger.info(" Launching browser...")
    playwright = await async_playwright().start()
    headless = os.getenv("HEADLESS", "false").lower() == "true"

    # Keep the authenticated cookies and local storage between worker restarts.
    # A single persistent context is used because Chromium profile directories
    # cannot safely be shared by multiple browser instances at the same time.
    context = await playwright.chromium.launch_persistent_context(
        config.USER_DATA_DIR,
        headless=headless,
        args=["--window-size=1400,900"],
        viewport={"width": 1400, "height": 900},
        locale="en-US",
        timezone_id="America/New_York",
    )
    page = context.pages[0] if context.pages else await context.new_page()
    logger.info(" Browser ready.")
    return playwright, None, context, page


