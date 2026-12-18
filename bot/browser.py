import os

from loguru import logger
from playwright.async_api import async_playwright


async def create_browser():
    """Launch Chromium the way the ATMS portal can actually render.

    Fingerprint patches and playwright-stealth leave the portal's React
    root empty, so this browser is a normal window with the login locale set.
    """
    logger.info(" Launching browser...")
    playwright = await async_playwright().start()
    headless = os.getenv("HEADLESS", "false").lower() == "true"

    browser = await playwright.chromium.launch(
        headless=headless,
        args=["--window-size=1400,900"],
    )
    context = await browser.new_context(
        viewport={"width": 1400, "height": 900},
        locale="en-US",
        timezone_id="America/New_York",
    )
    page = await context.new_page()
    logger.info(" Browser ready.")
    return playwright, browser, context, page


async def get_page(context):
    pass
