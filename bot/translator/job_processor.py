"""Open and complete ATMS jobs one at a time."""

from __future__ import annotations

import re
from typing import Any

from loguru import logger
from playwright.async_api import Page, TimeoutError as PlaywrightTimeout

from .. import config
from ..atms_urls import is_auth_url, is_editor_url
from ..claimer import submit_login_on_page
from .editor_kind import detect_editor_kind
from .job_kind import is_scoring_job, job_filename, weighted_words_from_job_card

JOBS_URL = "https://portal.atms.a2z.com/jobs"
_OPEN_NAME = re.compile(r"^\s*open\s*$", re.I)
_OPEN_ALL_NAME = re.compile(r"^\s*open\s+all\s*$", re.I)
_COMPLETE_NAME = re.compile(r"^\s*(complete|submit)\s*$", re.I)
_NEXT_NAME = re.compile(r"^\s*next(\s+page)?\s*$", re.I)


def _job_id_from_url(url: str) -> str:
    """Return the numeric TWE job id in a translation URL."""
    match = re.search(r"/job/(\d+)", url or "")
    return match.group(1) if match else ""

_ROW_KEY_JS = """el => {
    const norm = (value) => (value || '').replace(/\\s+/g, ' ').trim();
    const isOpen = (node) => /^\\s*open\\s*$/i.test(norm(node.innerText || node.getAttribute('aria-label') || ''));
    let best = norm(el.innerText || el.getAttribute('aria-label') || '');
    let node = el.parentElement;
    while (node && node !== document.body) {
        let opens = 0;
        for (const button of node.querySelectorAll('button, a, [role="button"]')) {
            if (isOpen(button)) opens += 1;
        }
        if (opens > 1) break;
        const text = norm(node.innerText);
        if (text.length > best.length) best = text;
        node = node.parentElement;
    }
    return best.slice(0, 220);
}"""

_ROW_TEXT_JS = """el => {
    const norm = (value) => (value || '').replace(/\\s+/g, ' ').trim();
    const isOpen = (node) => /^\\s*open\\s*$/i.test(norm(node.innerText || node.getAttribute('aria-label') || ''));
    let best = norm(el.innerText || el.getAttribute('aria-label') || '');
    let node = el.parentElement;
    while (node && node !== document.body) {
        let opens = 0;
        for (const button of node.querySelectorAll('button, a, [role="button"]')) {
            if (isOpen(button)) opens += 1;
        }
        if (opens > 1) break;
        const text = norm(node.innerText);
        if (text.length > best.length) best = text;
        node = node.parentElement;
    }
    return best;
}"""


class JobProcessor:
    def __init__(self, page: Page):
        self.page = page

    async def navigate_to_jobs(self) -> bool:
        """Open the Current Jobs page and wait until its list has rendered."""
        logger.info("Navigating to Current Jobs page...")
        try:
            await self._open_jobs_page()
            if not await self._wait_for_jobs_shell():
                logger.warning("Jobs page was blank. Reloading once.")
                await self.page.reload(wait_until="domcontentloaded", timeout=45000)
                if not await self._wait_for_jobs_shell():
                    await self._save_jobs_screenshot("jobs_page_blank.png")
                    logger.error(f"Jobs page did not render. URL: {self.page.url.split('?')[0]}")
                    return False
            await self._wait_for_jobs_list()
            logger.info("Arrived at Jobs page.")
            return True
        except Exception as exc:
            logger.error(f"Failed to navigate to jobs: {exc}")
            await self._save_jobs_screenshot("jobs_nav_failed.png")
            return False

    async def open_next_job(self, attempted: set[str]) -> dict[str, Any] | None:
        """Open the next job that this pass has not already tried."""
        individual = self._controls(_OPEN_NAME)
        btn_count = await individual.count()
        
        # Keep track of the original jobs page so we can always return to it
        original_page = self.page
        visible_count = 0
        tried_new = False
        
        open_order: list[tuple[int, str]] = []
        for index in range(btn_count):
            button = individual.nth(index)
            if not await button.is_visible():
                continue
            row_name = job_filename(await self._row_key(button))
            open_order.append((index, row_name))
        open_order.sort(key=lambda item: item[0])

        for index, _row_name in open_order:
            button = individual.nth(index)
            if not await button.is_visible():
                continue
            visible_count += 1
            
            key = await self._row_key(button)
            if key in attempted:
                continue
            href = await self._job_href(button)
            job_id = _job_id_from_url(href)
            if job_id and job_id in attempted:
                continue
            if not config.SCORING_AUTO_DRAFT and is_scoring_job(key):
                attempted.add(key)
                logger.info(f"Skipping scoring job (handled by python -m bot.scoring): {key}")
                continue

            card_weighted = weighted_words_from_job_card(await self._row_text(button))
            tried_new = True
            attempted.add(key)
            if job_id:
                attempted.add(job_id)
            logger.info(f"Opening individual job: {key}")
            
            click_success = False
            opened_new_tab = False
            work_page = await self._editor_work_page(original_page)

            if href and "twe" in href.lower():
                logger.info(f"Opening job in same browser tab: {href.split('?')[0]}...")
                try:
                    await work_page.goto(href, wait_until="domcontentloaded", timeout=45000)
                    self.page = work_page
                    click_success = True
                except Exception as exc:
                    logger.warning(f"TWE navigation failed: {exc}")

            if not click_success:
                try:
                    await button.evaluate(
                        """el => {
                            const a = el.closest('a') || el;
                            a.removeAttribute('target');
                            a.removeAttribute('rel');
                        }"""
                    )
                    async with original_page.expect_navigation(
                        timeout=20000, wait_until="domcontentloaded"
                    ):
                        await button.click(force=True, timeout=5000)
                    self.page = original_page
                    work_page = original_page
                    click_success = True
                except PlaywrightTimeout:
                    logger.warning("Same-tab Open navigation timed out.")

            if not click_success:
                try:
                    async with original_page.expect_popup(timeout=6000) as popup_info:
                        await button.click(force=True, timeout=5000)
                    new_page = await popup_info.value
                    logger.info("Popup opened; reusing one editor tab.")
                    self.page = new_page
                    work_page = new_page
                    opened_new_tab = True
                    await self.page.bring_to_front()
                    click_success = True
                    await self._prune_extra_editor_tabs(original_page, keep=self.page)
                except PlaywrightTimeout:
                    logger.warning("Open click did not navigate.")

            if not click_success:
                continue

            ready, auth_bail = await self._ensure_editor_ready()
            if auth_bail:
                if opened_new_tab and not self.page.is_closed():
                    await self.page.close()
                self.page = original_page
                return {"error": "auth_required"}

            if not ready:
                logger.warning(f"Web Editor did not become ready for {key}.")
                if opened_new_tab and not self.page.is_closed():
                    await self.page.close()
                self.page = original_page
                await self._goto_jobs()
                continue

            if await self._wait_for_editor():
                title = await self.page.title()
                kind = "scoring" if is_scoring_job(key) or is_scoring_job(title) else await detect_editor_kind(self.page)
                if kind == "unknown":
                    kind = "mtpe"
                logger.info(f"Web Editor successfully loaded: {title} | kind={kind}")
                return {
                    "key": key,
                    "label": key,
                    "mode": "job",
                    "title": title,
                    "kind": kind,
                    "weighted_words": card_weighted,
                }
            else:
                logger.warning(f"Web Editor elements did not load for {key}.")
                attempted.discard(key)
                if job_id:
                    attempted.discard(job_id)

                if opened_new_tab and self.page != original_page and not self.page.is_closed():
                    await self.page.close()
                self.page = original_page
                await self._prune_extra_editor_tabs(original_page)
                await self._goto_jobs()
                continue

        if visible_count > 0 and not tried_new:
            logger.info("Every visible individual Open was already tried.")
            return None

        if btn_count > 0:
            logger.info(f"{btn_count} individual Open buttons were present but failed; trying Open All.")

        # Fallback: Try Open All
        bulk = self._controls(_OPEN_ALL_NAME)
        if await bulk.count() == 0:
            logger.info("No Open buttons found on the page.")
            return None

        button = bulk.first
        key = await self._row_key(button)
        if key in attempted:
            return None

        card_weighted = weighted_words_from_job_card(await self._row_text(button))
        attempted.add(key)
        logger.info("No individual Open buttons succeeded; clicking Open All.")
        
        try:
            async with self.page.expect_popup(timeout=8000) as popup_info:
                await button.evaluate("el => { el.removeAttribute('target'); el.removeAttribute('rel'); el.click(); }")
            new_page = await popup_info.value
            self.page = new_page
            await self.page.bring_to_front()
        except PlaywrightTimeout:
            logger.warning("Open All did not open a new tab. Trying direct click...")
            try:
                await button.click(force=True, timeout=5000)
            except Exception as exc:
                logger.warning(f"Open All click failed: {exc}")
                current = self.page.url.lower()
                if "twe.atms.a2z.com" not in current and "translation" not in current:
                    return None
                
        ready, auth_bail = await self._ensure_editor_ready()
        if auth_bail:
            self.page = original_page
            return {"error": "auth_required"}

        if ready and await self._wait_for_editor():
            title = await self.page.title()
            kind = "scoring" if is_scoring_job(key) or is_scoring_job(title) else await detect_editor_kind(self.page)
            if kind == "unknown":
                kind = "mtpe"
            logger.info(f"Web Editor successfully loaded via Open All: {title} | kind={kind}")
            return {
                "key": key,
                "label": key,
                "mode": "all",
                "title": title,
                "kind": kind,
                "weighted_words": card_weighted,
            }
        
        logger.warning("Web Editor did not load after Open All.")
        self.page = original_page
        return None

    async def return_to_jobs(self) -> None:
        """Leave the editor without completing the job."""
        jobs = self._jobs_list_page()
        await self._goto_jobs()
        self.page = jobs
        await self._prune_extra_editor_tabs(jobs)
        logger.info("Returned to Jobs list without completing.")

    async def complete_current_job_and_return(self, job_key: str = "") -> bool:
        """Complete the open job, then load the jobs list again."""
        logger.info("Completing the current job...")
        job_id = _job_id_from_url(self.page.url)
        editor_clicked = await self._click_first(_COMPLETE_NAME)
        if editor_clicked:
            logger.info("Clicked Complete/Submit in the editor.")
            await self.page.wait_for_timeout(1000)
            
        await self._goto_jobs()
        jobs = self._jobs_list_page()
        self.page = jobs
        await self._prune_extra_editor_tabs(jobs)

        if editor_clicked or not job_key:
            return editor_clicked
            
        row_clicked = await self._click_complete_on_row(job_key, job_id)
        if not row_clicked:
            logger.warning("Could not find Complete for this job.")
            return False
        logger.info("Clicked Complete on the matching jobs-list row.")
        await self.page.wait_for_timeout(2000)
        if await self._complete_was_rejected(job_id):
            logger.warning("Portal kept the job: confirm all segments before Complete.")
            return False
        return True

    async def _complete_was_rejected(self, job_id: str) -> bool:
        """True when this job card still says segments must be confirmed."""
        if not job_id:
            return False
        try:
            return bool(await self.page.evaluate(
                """(jobId) => {
                    const marker = '/job/' + jobId;
                    const norm = (value) => (value || '').replace(/\\s+/g, ' ').trim();
                    const isOpen = (node) => /^\\s*open\\s*$/i.test(norm(node.innerText || node.getAttribute('aria-label') || ''));
                    for (const link of document.querySelectorAll('a[href]')) {
                        if (!(link.href || '').includes(marker)) continue;
                        let node = link;
                        while (node && node !== document.body) {
                            const controls = Array.from(node.querySelectorAll('button, a, [role="button"]'));
                            let opens = 0;
                            for (const button of controls) {
                                if (isOpen(button)) opens += 1;
                            }
                            if (opens > 1) break;
                            if (/please confirm all segments/i.test(node.innerText || '')) return true;
                            node = node.parentElement;
                        }
                    }
                    return false;
                }""",
                job_id,
            ))
        except Exception:
            return False

    async def _open_jobs_page(self) -> None:
        try:
            await self.page.goto(JOBS_URL, wait_until="domcontentloaded", timeout=45000)
        except PlaywrightTimeout:
            logger.warning(f"Jobs navigation timed out at {self.page.url.split('?')[0]}")

    async def _wait_for_jobs_shell(self) -> bool:
        """True once the portal shell, not the empty HTML document, is visible."""
        try:
            await self.page.get_by_text(re.compile(r"current jobs", re.I)).first.wait_for(
                state="visible", timeout=20000
            )
            return True
        except PlaywrightTimeout:
            return False

    async def _wait_for_jobs_list(self) -> None:
        """Wait out the loading spinner before looking for Open buttons."""
        spinner = self.page.locator("[role='progressbar'], [class*='spinner'], [class*='Spinner']")
        for _ in range(30):
            if await self._has_open_control():
                return
            spinning = False
            try:
                spinning = await spinner.count() > 0 and await spinner.first.is_visible()
            except Exception:
                spinning = False
            if not spinning:
                return
            await self.page.wait_for_timeout(500)
        logger.warning("Current jobs list was still loading.")

    def _controls(self, name: re.Pattern[str]):
        """The element whose own visible label is exactly ``name``."""
        return self.page.get_by_text(name)

    async def _has_open_control(self) -> bool:
        for name in (_OPEN_NAME, _OPEN_ALL_NAME):
            if await self._controls(name).count():
                return True
        return False

    async def _save_jobs_screenshot(self, name: str) -> None:
        try:
            await self.page.screenshot(path=f"{config.LOG_DIR}/{name}")
        except Exception:
            logger.warning("Failed to save jobs screenshot.")

    async def _goto_jobs(self) -> None:
        try:
            await self._open_jobs_page()
            if not await self._wait_for_jobs_shell():
                await self.page.reload(wait_until="domcontentloaded", timeout=45000)
                await self._wait_for_jobs_shell()
            await self._wait_for_jobs_list()
        except Exception as exc:
            logger.error(f"Failed to return to jobs list: {exc}")

    async def remaining_weighted_words(self) -> int | None:
        """Sum Weighted words still listed on Current Jobs. Stays on that page."""
        try:
            await self._goto_jobs()
            total = 0
            parsed = 0
            missing = 0
            seen: set[str] = set()
            while True:
                page_total, page_parsed, page_missing = await self._sum_visible_weighted(seen)
                total += page_total
                parsed += page_parsed
                missing += page_missing
                if not await self.go_to_next_page():
                    break
            await self._goto_jobs()
            if missing:
                logger.warning(
                    f"Current Jobs had {missing} card(s) without a Weighted wordcount."
                )
                return None
            if parsed == 0 and await self._has_open_control():
                return None
            return total
        except Exception as exc:
            logger.warning(f"Could not sum remaining Current Jobs words: {exc}")
            try:
                await self._goto_jobs()
            except Exception:
                pass
            return None

    async def _sum_visible_weighted(self, seen: set[str]) -> tuple[int, int, int]:
        individual = self._controls(_OPEN_NAME)
        btn_count = await individual.count()
        total = 0
        parsed = 0
        missing = 0
        for index in range(btn_count):
            button = individual.nth(index)
            if not await button.is_visible():
                continue
            card_text = await self._row_text(button)
            marker = job_filename(card_text) or card_text[:120]
            if marker in seen:
                continue
            seen.add(marker)
            weighted = weighted_words_from_job_card(card_text)
            if weighted is None:
                missing += 1
                continue
            total += weighted
            parsed += 1
        return total, parsed, missing

    async def go_to_next_page(self) -> bool:
        """Click a Next control on the jobs list, if one is enabled."""
        locator = self.page.get_by_role("button", name=_NEXT_NAME)
        if await locator.count() == 0:
            locator = self.page.get_by_role("link", name=_NEXT_NAME)
        if await locator.count() == 0:
            return False
        button = locator.first
        try:
            if not await button.is_enabled():
                return False
            await button.click()
            await self.page.wait_for_timeout(1500)
            logger.info("Opened the next jobs page.")
            return True
        except Exception as exc:
            logger.warning(f"Could not open the next jobs page: {exc}")
            return False

    async def _ensure_editor_ready(self) -> tuple[bool, bool]:
        """Wait for TWE; complete Cognito OAuth if needed. Returns (ready, auth_bail)."""
        logger.info("Waiting for Web Editor URL...")
        try:
            if not is_editor_url(self.page.url):
                await self.page.wait_for_url(is_editor_url, timeout=20000)
        except PlaywrightTimeout:
            pass

        if is_auth_url(self.page.url):
            logger.warning("TWE OAuth sign-in required. Completing auth on current page...")
            if not await submit_login_on_page(self.page):
                return False, True
            try:
                await self.page.wait_for_url(is_editor_url, timeout=config.PAGE_LOAD_TIMEOUT)
            except PlaywrightTimeout:
                logger.warning(f"Editor URL not reached after auth. Current: {self.page.url.split('?')[0]}")
                return False, is_auth_url(self.page.url)

        if is_editor_url(self.page.url):
            logger.info("URL is the Web Editor.")
            await self.page.wait_for_timeout(3000)
            return True, False

        logger.warning(f"URL is not the editor: {self.page.url.split('?')[0]}")
        return False, False

    async def _wait_for_editor(self) -> bool:
        """SMART WAIT: Uses exact signals discovered from live DOM inspection."""
        try:
            current_url = self.page.url
            logger.info(f"Current URL: {current_url}")

            if is_auth_url(current_url):
                logger.warning("Still on auth page; editor cannot load.")
                return False

            if not is_editor_url(current_url):
                try:
                    await self.page.wait_for_url(is_editor_url, timeout=15000)
                    logger.info("Navigated to Web Editor URL.")
                except PlaywrightTimeout:
                    logger.warning("URL still hasn't changed to TWE.")
                    return False
            
            # 2. Wait for the main loader to disappear
            try:
                await self.page.locator("#loader-container").wait_for(state="hidden", timeout=5000)
            except PlaywrightTimeout:
                pass
            
            # 3. Wait for ANY sign of the editor
            editor_signals = [
                ".te_txt",           
                ".twe_target",       
                "[contenteditable='true']",  
                ".te_text_container", 
                "table.twe_translation_table" 
            ]
            
            for selector in editor_signals:
                try:
                    await self.page.locator(selector).first.wait_for(
                        state="visible", timeout=8000
                    )
                    logger.info(f"Found editor signal: {selector}")
                    break
                except PlaywrightTimeout:
                    continue
            else:
                try:
                    await self.page.get_by_role("button", name=re.compile(r"run\s*qa", re.I)).first.wait_for(
                        state="visible", timeout=5000
                    )
                    logger.info("Found editor signal: Run QA panel.")
                except PlaywrightTimeout:
                    try:
                        await self.page.get_by_text(re.compile(r"add\s*error", re.I)).first.wait_for(
                            state="visible", timeout=5000
                        )
                        logger.info("Found editor signal: Scoring Add Error panel.")
                    except PlaywrightTimeout:
                        logger.warning("No editor signals found.")
                        return False
            
            logger.info("Web Editor elements detected and ready.")
            await self.page.wait_for_timeout(2000) # Brief pause for React hydration
            return True
            
        except PlaywrightTimeout:
            logger.warning(f"Web Editor did not load. Current URL: {self.page.url}")
            try:
                screenshot_path = f"{config.LOG_DIR}/editor_timeout_debug.png"
                await self.page.screenshot(path=screenshot_path, full_page=True)
                logger.info(f"Saved debug screenshot to: {screenshot_path}")
            except Exception as e:
                logger.warning(f"Could not save debug screenshot: {e}")
            return False

    def _jobs_list_page(self) -> Page:
        for candidate in self.page.context.pages:
            url = (candidate.url or "").lower()
            if "portal.atms" in url and "twe.atms" not in url:
                return candidate
        return self.page

    async def _editor_work_page(self, jobs_page: Page) -> Page:
        """Reuse a single TWE tab when possible instead of opening many popups."""
        for candidate in jobs_page.context.pages:
            if "twe.atms" in (candidate.url or "").lower():
                return candidate
        return jobs_page

    async def _prune_extra_editor_tabs(self, jobs_page: Page, *, keep: Page | None = None) -> None:
        survivor = keep
        for candidate in list(jobs_page.context.pages):
            if candidate == jobs_page:
                continue
            if "twe.atms" not in (candidate.url or "").lower():
                continue
            if survivor is None:
                survivor = candidate
                continue
            if candidate == survivor:
                continue
            try:
                await candidate.close()
            except Exception:
                pass

    async def _row_key(self, button) -> str:
        try:
            key = await button.evaluate(_ROW_KEY_JS)
        except Exception:
            key = ""
        return key or "unknown-job"

    async def _row_text(self, button) -> str:
        try:
            text = await button.evaluate(_ROW_TEXT_JS)
        except Exception:
            text = ""
        return text or await self._row_key(button)

    async def _click_first(self, name: re.Pattern[str]) -> bool:
        locator = self._controls(name)
        if await locator.count() == 0:
            return False
        try:
            await locator.first.click(force=True)
            return True
        except Exception as exc:
            logger.warning(f"Button click failed: {exc}")
            return False

    async def _job_href(self, button) -> str:
        href = await button.get_attribute("href")
        if href and href.strip() and not href.startswith("javascript:"):
            return href
        parent_href = await button.evaluate(
            "el => { const a = el.closest('a'); return a ? a.href : ''; }"
        )
        return parent_href or ""

    async def _click_complete_on_row(self, job_key: str, job_id: str = "") -> bool:
        try:
            return bool(await self.page.evaluate(
                """([jobKey, jobId]) => {
                    const norm = (value) => (value || '').replace(/\\s+/g, ' ').trim();
                    const isComplete = (el) => /^\\s*complete\\s*$/i.test(norm(el.innerText || ''));
                    const isOpen = (node) => /^\\s*open\\s*$/i.test(norm(node.innerText || node.getAttribute('aria-label') || ''));
                    const buttons = Array.from(document.querySelectorAll('button, a, [role="button"]'));
                    if (jobId) {
                        const marker = '/job/' + jobId;
                        for (const link of document.querySelectorAll('a[href]')) {
                            if (!(link.href || '').includes(marker)) continue;
                            let node = link;
                            while (node && node !== document.body) {
                                const controls = Array.from(node.querySelectorAll('button, a, [role="button"]'));
                                let opens = 0;
                                for (const button of controls) {
                                    if (isOpen(button)) opens += 1;
                                }
                                if (opens > 1) break;
                                for (const el of controls) {
                                    if (isComplete(el)) {
                                        el.click();
                                        return true;
                                    }
                                }
                                node = node.parentElement;
                            }
                        }
                    }
                    const keyOf = (el) => {
                        let best = norm(el.innerText || el.getAttribute('aria-label') || '');
                        let node = el.parentElement;
                        while (node && node !== document.body) {
                            let opens = 0;
                            for (const button of node.querySelectorAll('button, a, [role="button"]')) {
                                if (isOpen(button)) opens += 1;
                            }
                            if (opens > 1) break;
                            const text = norm(node.innerText);
                            if (text.length > best.length) best = text;
                            node = node.parentElement;
                        }
                        return best.slice(0, 220);
                    };
                    const wanted = norm(jobKey).slice(0, 220);
                    for (const el of buttons) {
                        if (!isComplete(el)) continue;
                        if (keyOf(el) === wanted) {
                            el.click();
                            return true;
                        }
                    }
                    return false;
                }""",
                [job_key, job_id],
            ))
        except Exception as exc:
            logger.warning(f"Row Complete click failed: {exc}")
            return False