import asyncio
import re
import json
from datetime import datetime
from pathlib import Path
from loguru import logger
from playwright.async_api import Page, TimeoutError as PlaywrightTimeout
from . import config

# Import the updated core notifier functions
try:
    from .notifier import (
        notify_job_seen,
        notify_job_claimed,
        send_telegram_message,
        notify_error as core_notify_error,
    )
except ImportError:
    # Fallbacks if imports fail
    async def notify_job_seen() -> None: pass
    async def notify_job_claimed(weighted_words: int, total_words: int, price: str = "N/A") -> None: pass
    async def send_telegram_message(message: str, use_html: bool = False) -> None: pass
    async def core_notify_error(error_message: str) -> None: pass

CLAIMED_JOBS_FILE = Path(config.LOG_DIR) / "claimed_jobs.json"
WORD_COUNT_FILE = Path(config.LOG_DIR) / "word_count.json"

def load_claimed_words() -> int:
    try:
        if WORD_COUNT_FILE.exists():
            data = json.loads(WORD_COUNT_FILE.read_text(encoding="utf-8"))
            return int(data.get("total_words", 0))
    except Exception:
        pass
    return 0

def save_claimed_words(total_words: int) -> None:
    try:
        WORD_COUNT_FILE.write_text(json.dumps({"total_words": total_words}), encoding="utf-8")
    except Exception as e:
        logger.error(f"Failed to save word count: {e}")

async def ensure_job_offers_page(page: Page) -> None:
    """Weighted-word counter only appears on Job Offers, not Current Jobs or TWE."""
    url = (page.url or "").lower()
    if config.TARGET_URL and "offers" not in url:
        try:
            body = (await page.locator("body").text_content()) or ""
        except Exception:
            body = ""
        if "weighted" not in body.lower() or "job offer" not in body.lower():
            logger.info(" Opening Job Offers to refresh weighted word count...")
            await page.goto(
                config.TARGET_URL,
                timeout=config.PAGE_LOAD_TIMEOUT,
                wait_until="domcontentloaded",
            )
            await page.wait_for_timeout(1500)


async def get_actual_claimed_words_from_portal(page: Page) -> int:
    """
    Scrape the actual 'Weighted Words' count directly from the ATMS Job Offers page.
    This is more reliable than tracking manually.
    """
    try:
        await ensure_job_offers_page(page)
        await page.wait_for_timeout(800)

        page_text = await page.locator("body").text_content() or ""

        patterns = [
            r"Weighted\s*Words[:\s]*([\d,]+)",
            r"([\d,]+)\s*(?:weighted\s*)?words?\s*out\s*of\s*[\d,]+",
            r"out\s*of\s*[\d,]+\s*.*?([\d,]+)\s*weighted",
        ]
        for pattern in patterns:
            match = re.search(pattern, page_text, re.IGNORECASE | re.DOTALL)
            if match:
                return int(match.group(1).replace(",", ""))

        try:
            weighted_locator = page.locator("text=Weighted Words").first
            if await weighted_locator.is_visible():
                parent_text = await weighted_locator.locator("..").text_content()
                match = re.search(r"([\d,]+)", parent_text or "")
                if match:
                    return int(match.group(1).replace(",", ""))
        except Exception:
            pass

        logger.warning(
            f"Could not extract weighted words (url={page.url.split('?')[0]}). "
            "Using last saved count."
        )
        return load_claimed_words()

    except Exception as e:
        logger.error(f"Error scraping word count from portal: {e}")
        return load_claimed_words()

async def notify_error(message: str) -> None:
    logger.warning(f"Notifier error: {message}")
    try:
        from . import notifier
        parent_notify_error = getattr(notifier, "notify_error", None)
        if parent_notify_error is not None:
            await parent_notify_error(message)
        else:
            await core_notify_error(message)
    except ImportError:
        await core_notify_error(message)

def _url_needs_sign_in(url: str) -> bool:
    from .atms_urls import is_auth_url

    lowered = str(url or "").lower()
    if is_auth_url(url):
        return True
    return "login" in lowered or "signin" in lowered


async def _login_redirect_completed(page: Page) -> bool:
    """Wait for OAuth to leave Cognito and reject false-positive logins."""
    try:
        await page.wait_for_url(
            lambda url: not _url_needs_sign_in(url),
            timeout=config.PAGE_LOAD_TIMEOUT,
        )
    except PlaywrightTimeout:
        logger.warning(f" Login redirect timeout. Current URL: {page.url}")

    if _url_needs_sign_in(page.url):
        logger.error(" Login did not complete; browser is still on the sign-in page.")
        return False
    return True


async def submit_login_on_page(page: Page) -> bool:
    """Complete sign-in on the current page (portal or Cognito OAuth)."""
    if not _url_needs_sign_in(page.url):
        logger.info(" Session already active on current page.")
        return True

    logger.info(" Filling login form on current page...")
    await page.screenshot(path=f"{config.LOG_DIR}/debug_before_login.png")

    try:
        quick_signin_el = None
        try:
            quick_signin_el = page.get_by_role("button", name=re.compile(r"sign in as", re.IGNORECASE)).first
            await quick_signin_el.wait_for(state="visible", timeout=3000)
            logger.info(" Found quick sign-in button (role-based)! Clicking...")
        except:
            quick_signin_el = None

        if not quick_signin_el:
            try:
                quick_signin_el = page.locator(f"button:has-text('{config.BOT_USERNAME}')").first
                await quick_signin_el.wait_for(state="visible", timeout=3000)
                logger.info(" Found quick sign-in button (username-based)! Clicking...")
            except:
                quick_signin_el = None
 
        if not quick_signin_el:
            try:
                quick_signin_el = page.locator("button.btn-primary, button[type='submit']").first
                button_text = await quick_signin_el.text_content()
                if button_text and ("sign in" in button_text.lower() or config.BOT_USERNAME.lower() in button_text.lower()):
                    await quick_signin_el.wait_for(state="visible", timeout=3000)
                    logger.info(" Found quick sign-in button (primary button)! Clicking...")
                else:
                    quick_signin_el = None
            except:
                quick_signin_el = None

        if quick_signin_el:
            await quick_signin_el.click(force=True)
            await page.wait_for_timeout(2000)
            if not await _login_redirect_completed(page):
                return False
            logger.success(" Quick sign-in successful!")
            return True
        
        logger.info(" Using full login form...")
        elements = page.locator("input, button, [role='button']")
        username_el = password_el = submit_el = None
        count = await elements.count()

        for i in range(count):
            el = elements.nth(i)
            if not await el.is_visible():
                continue
            text = " ".join([
                (await el.get_attribute("id") or "").lower(),
                (await el.get_attribute("name") or "").lower(),
                (await el.get_attribute("type") or "").lower(),
                (await el.get_attribute("placeholder") or "").lower(),
                (await el.get_attribute("aria-label") or "").lower()
            ])
            if username_el is None and ("email" in text or "user" in text or "username" in text) and (await el.get_attribute("type") or "").lower() in {"", "text", "email"}:
                username_el = el
            elif password_el is None and ("pass" in text or "pwd" in text) and (await el.get_attribute("type") or "").lower() == "password":
                password_el = el
            elif submit_el is None and ("submit" in text or "sign in" in text or "login" in text or "continue" in text):
                submit_el = el

        if not username_el or not password_el or not submit_el:
            raise RuntimeError("Could not find all login fields.")

        await username_el.fill(config.BOT_USERNAME, force=True)
        await password_el.fill(config.BOT_PASSWORD, force=True)
        await submit_el.click(force=True)

        if not await _login_redirect_completed(page):
            return False

        logger.success(" Login successful!")
        return True
    except Exception as e:
        logger.error(f" Login error: {e}")
        await page.screenshot(path=f"{config.LOG_DIR}/login_error.png")
        return False


async def login(page: Page) -> bool:
    logger.info(f" Navigating to login page: {config.LOGIN_URL}")
    await page.goto(config.LOGIN_URL, timeout=config.PAGE_LOAD_TIMEOUT, wait_until="domcontentloaded")
    await page.wait_for_timeout(3000)

    if not _url_needs_sign_in(page.url):
        logger.info(" Already logged in (session persisted)")
        return True

    return await submit_login_on_page(page)


async def extract_job_details_before_claim(page: Page) -> dict:
    """Extract job details from the currently visible job offer card."""
    try:
        weighted_words, price, raw_words = "N/A", "N/A", "N/A"
        await page.wait_for_timeout(500)
        
        # Strategy 1: Look for the job offer card structure
        try:
            # Find the claim button's parent card
            claim_btn = page.locator(config.CLAIM_BUTTON_SELECTOR).first
            if await claim_btn.is_visible():
                # Navigate up to the card container
                card = claim_btn.locator("..").locator("..").locator("..")
                
                # Extract all text from the card
                card_text = await card.text_content()
                
                # Look for weighted words pattern (e.g., "95 / 30" or "Wordcount: 95 / 30")
                word_match = re.search(r'(\d+)\s*/\s*(\d+)', card_text or "")
                if word_match:
                    raw_words = word_match.group(1)
                    weighted_words = word_match.group(2)
                
                # Look for price (e.g., "€2.10" or "$2.10")
                price_match = re.search(r'[€$]\s*([\d,]+\.\d*)', card_text or "")
                if price_match:
                    price = price_match.group(1).replace(',', '')
        except Exception as e:
            logger.debug(f"Card extraction failed: {e}")
        
        # Fallback: Try to find by label text
        if weighted_words == "N/A":
            try:
                wordcount_locator = page.locator("text=Wordcount, text=Weighted Words").first
                if await wordcount_locator.is_visible():
                    parent_text = await wordcount_locator.locator("..").text_content()
                    match = re.search(r'(\d+)\s*/\s*(\d+)', parent_text or "")
                    if match:
                        raw_words = match.group(1)
                        weighted_words = match.group(2)
            except:
                pass
        
        # Final fallback: scrape entire page for patterns
        if weighted_words == "N/A":
            try:
                body_text = await page.locator("body").text_content() or ""
                # Look for patterns like "95 / 30" near "Wordcount" or "Weighted"
                word_match = re.search(r'(?:wordcount|weighted).*?(\d+)\s*/\s*(\d+)', body_text, re.IGNORECASE)
                if word_match:
                    raw_words = word_match.group(1)
                    weighted_words = word_match.group(2)
                
                # Look for price
                price_match = re.search(r'[€$]\s*([\d,]+\.\d*)', body_text)
                if price_match:
                    price = price_match.group(1).replace(',', '')
            except:
                pass

        logger.info(f"Extracted: Raw={raw_words}, Weighted={weighted_words}, Price={price}")
        
        return {
            "weighted_words": weighted_words,
            "raw_words": raw_words,
            "price_usd": price,
            "claimed_at": datetime.now().strftime("%Y-%m-%d %H:%M")
        }
    except Exception as e:
        logger.warning(f"Error extracting job details: {e}")
        return {
            "weighted_words": "N/A",
            "raw_words": "N/A",
            "price_usd": "N/A",
            "claimed_at": datetime.now().strftime("%Y-%m-%d %H:%M")
        }

async def check_and_claim(page: Page) -> tuple[bool, int]:
    """Returns (success: bool, weighted_words_claimed: int)"""
    try:
        claim_button = page.locator(config.CLAIM_BUTTON_SELECTOR).first
        try:
            await claim_button.wait_for(state="visible", timeout=2000)
        except PlaywrightTimeout:
            return False, 0

        if not await claim_button.is_enabled():
            return False, 0

        logger.info(" Claim button detected!")
        job_details = await extract_job_details_before_claim(page)
        
        await notify_job_seen()
        await claim_button.click()
        logger.info(" Claim button clicked. Verifying success...")

        try:
            await claim_button.wait_for(state="hidden", timeout=config.WAIT_AFTER_CLAIM * 1000)
            logger.info(" Claim button disappeared, success confirmed!")
        except PlaywrightTimeout:
            if not await claim_button.is_enabled():
                logger.info(" Claim button disabled, success confirmed!")
            else:
                logger.error(" Claim click occurred, but button is still enabled. Success not confirmed.")
                await page.screenshot(path=f"{config.LOG_DIR}/claim_not_confirmed.png")
                return False, 0

        # Parse weighted words to int for tracking
        weighted_words_str = job_details.get("weighted_words", "0")
        try:
            claimed_words = int(float(weighted_words_str))
        except ValueError:
            claimed_words = 0
            
        await page.wait_for_timeout(max(2000, config.WAIT_AFTER_CLAIM * 500))
        prior = load_claimed_words()
        actual_total = prior
        for _ in range(5):
            actual_total = await get_actual_claimed_words_from_portal(page)
            if actual_total > prior or prior == 0:
                break
            await page.wait_for_timeout(1500)
        save_claimed_words(actual_total)
        
        await notify_job_claimed(
            weighted_words=claimed_words,
            total_words=actual_total,
            price=job_details.get("price_usd", "N/A")
        )
            
        return True, claimed_words

    except PlaywrightTimeout:
        return False, 0
    except Exception as e:
        logger.exception(f" Claim attempt failed: {e}")
        await notify_error(f"Claim attempt failed: {e}")
        return False, 0

async def claim_loop(page: Page):
    # Kept for backwards compatibility, but unified_24_7_loop in main.py is now the primary driver
    logger.info(" Starting legacy claim loop...")
    await page.goto(config.TARGET_URL, timeout=60000, wait_until="domcontentloaded")
    check_count = 0
    while True:
        check_count += 1
        if check_count % 60 == 0:
            await page.reload(wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(3000)
            check_count = 0
            
        claimed, _ = await check_and_claim(page)
        await asyncio.sleep(config.CHECK_INTERVAL if claimed else config.CHECK_INTERVAL)
