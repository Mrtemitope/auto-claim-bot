"""Drive the ATMS Scoring tab: Add Error → issue type → severity → note."""

from __future__ import annotations

import re

from loguru import logger
from playwright.async_api import Page, TimeoutError as PlaywrightTimeout

from .issue_type_map import ui_issue_label

_SCORING_TAB = re.compile(r"^\s*scoring\s*$", re.I)
_ADD_ERROR = re.compile(r"add\s*error", re.I)
_SAVE = re.compile(r"^\s*save\s*$", re.I)
_SEGMENT_VIEW = re.compile(r"^\s*segment\s*$", re.I)
_JOB_VIEW = re.compile(r"^\s*job\s*$", re.I)


class ScoringAutomation:
    def __init__(self, page: Page):
        self.page = page

    async def open_scoring_tab(self) -> bool:
        """Click the bottom Scoring tab so the scorecard sidebar is visible."""
        try:
            tab = self.page.get_by_role("tab", name=_SCORING_TAB)
            if await tab.count() == 0:
                tab = self.page.get_by_text(_SCORING_TAB)
            if await tab.count() == 0:
                logger.error("Scoring tab was not found.")
                return False
            await tab.first.click(timeout=5000)
            await self.page.wait_for_timeout(800)
            await self._ensure_segment_view()
            logger.info("Scoring tab is open.")
            return True
        except Exception as exc:
            logger.error(f"Failed to open Scoring tab: {exc}")
            return False

    async def _ensure_segment_view(self) -> None:
        """Prefer Segment view so Add Error applies to the focused row."""
        try:
            btn = self.page.get_by_role("button", name=_SEGMENT_VIEW)
            if await btn.count() == 0:
                btn = self.page.get_by_text(_SEGMENT_VIEW)
            if await btn.count():
                await btn.first.click(timeout=3000)
                await self.page.wait_for_timeout(300)
        except Exception:
            pass

    async def logged_error_segments(self) -> set[int]:
        """Segment numbers that already have an error in the Scoring Job view.

        Those rows must not be scored again. A restart would otherwise add
        a second copy of the same error.
        """
        nums: set[int] = set()
        try:
            await self._ensure_job_view()
            await self.page.wait_for_timeout(400)
            found = await self.page.evaluate(
                """() => {
                    const nums = new Set();
                    const nodes = Array.from(document.querySelectorAll(
                        'div, section, aside, table, ul, ol, [role="tabpanel"]'
                    ));
                    for (const node of nodes) {
                        const text = node.innerText || '';
                        if (!/error\\s*log/i.test(text) && !/logged\\s+error/i.test(text)) continue;
                        if (text.length > 20000) continue;
                        for (const match of text.matchAll(/segment\\s+(\\d{1,5})\\b/gi)) {
                            nums.add(Number(match[1]));
                        }
                    }
                    return Array.from(nums);
                }"""
            )
            for value in found or []:
                try:
                    seq = int(value)
                except (TypeError, ValueError):
                    continue
                if seq > 0:
                    nums.add(seq)
        except Exception as exc:
            logger.warning(f"Could not read already-logged scoring errors: {exc}")
        await self._ensure_segment_view()
        if nums:
            logger.info(
                f"Scoring tab already has errors on {len(nums)} segments. "
                "Those rows will be left unchanged."
            )
        return nums

    async def segment_has_errors(self) -> bool:
        """True when the focused row already has an error card in Segment view."""
        try:
            return bool(
                await self.page.evaluate(
                    """() => {
                        const headings = Array.from(document.querySelectorAll(
                            'h1, h2, h3, h4, h5, h6, div, span, p, label'
                        ));
                        for (const heading of headings) {
                            const label = (heading.innerText || '').replace(/\\s+/g, ' ').trim();
                            if (!/^errors?$/i.test(label)) continue;
                            const block = heading.parentElement
                                || heading.closest('section, aside, div')
                                || heading;
                            const text = (block.innerText || '');
                            if (/scorecard is empty|no errors/i.test(text)) return false;
                            if (/\\d+\\s*:\\s*\\S+/.test(text)
                                && /\\[(none|minor|major|critical)\\]/i.test(text)) {
                                return true;
                            }
                        }
                        return false;
                    }"""
                )
            )
        except Exception:
            return False

    async def _ensure_job_view(self) -> None:
        """Open Job view so the error log of scored segments is visible."""
        panel = self.page.locator(
            "[class*='scoring'], [id*='scoring'], [role='tabpanel']"
        )
        try:
            btn = panel.get_by_role("button", name=_JOB_VIEW)
            if await btn.count() == 0:
                btn = panel.get_by_text(_JOB_VIEW)
            if await btn.count():
                await btn.first.click(timeout=3000)
                await self.page.wait_for_timeout(300)
        except Exception:
            pass

    async def read_context_note(self) -> str:
        """Read the Context Note panel text for the focused segment."""
        try:
            text = await self.page.evaluate(
                """() => {
                    const norm = (v) => (v || '').replace(/\\s+/g, ' ').trim();
                    const nodes = Array.from(document.querySelectorAll(
                        '[class*="context"], [id*="context"], [class*="note"], aside, .panel'
                    ));
                    for (const node of nodes) {
                        const label = norm(node.innerText || '');
                        if (/context\\s*note/i.test(label) && label.length > 20) {
                            return label.slice(0, 2000);
                        }
                    }
                    const body = norm(document.body && document.body.innerText);
                    const match = body.match(/Context Note[\\s\\S]{0,1500}/i);
                    return match ? match[0].slice(0, 2000) : '';
                }"""
            )
            return str(text or "").strip()
        except Exception:
            return ""

    async def add_error(
        self,
        issue_type: str,
        severity: str,
        note: str,
    ) -> bool:
        """Log one Scoring error on the focused segment."""
        label = ui_issue_label(issue_type)
        severity_label = str(severity or "Minor").strip() or "Minor"
        note_text = " ".join(str(note or label).split())[:400]

        if not await self._click_add_error():
            return False
        if not await self._choose_menu_item(label):
            logger.error(f"Could not choose issue type: {label}")
            await self._dismiss_menu()
            return False
        if not await self._choose_menu_item(severity_label):
            logger.error(f"Could not choose severity: {severity_label}")
            await self._dismiss_menu()
            return False
        if not await self._write_note(note_text):
            logger.error("Scoring note was not saved.")
            return False
        logger.info(f"Logged scoring error: {label} [{severity_label}]")
        return True

    async def _click_add_error(self) -> bool:
        try:
            btn = self.page.get_by_role("button", name=_ADD_ERROR)
            if await btn.count() == 0:
                btn = self.page.get_by_text(_ADD_ERROR)
            if await btn.count() == 0:
                logger.error("Add Error button was not found.")
                return False
            await btn.first.click(timeout=5000)
            await self.page.wait_for_timeout(400)
            return True
        except Exception as exc:
            logger.error(f"Add Error click failed: {exc}")
            return False

    async def _dismiss_menu(self) -> None:
        """Close a stuck issue-type or severity menu."""
        try:
            await self.page.keyboard.press("Escape")
            await self.page.wait_for_timeout(200)
        except Exception:
            pass

    async def _visible(self, locator):
        """Return the first visible match, or None."""
        try:
            count = await locator.count()
        except Exception:
            return None
        for index in range(min(count, 20)):
            item = locator.nth(index)
            try:
                if await item.is_visible():
                    return item
            except Exception:
                continue
        return None

    async def _choose_menu_item(self, label: str) -> bool:
        """Click a visible menu row. Uses the 'Start typing' filter when it is open."""
        pattern = re.compile(rf"^\s*{re.escape(label)}\s*$", re.I)
        try:
            search = await self._visible(
                self.page.get_by_placeholder(re.compile(r"start typing", re.I))
            )
            if search is not None:
                await search.click(timeout=2000)
                await search.fill(label)
                await self.page.wait_for_timeout(250)

            for role in ("menuitem", "option"):
                hit = await self._visible(self.page.get_by_role(role, name=pattern))
                if hit is not None:
                    await hit.click(timeout=4000)
                    await self.page.wait_for_timeout(300)
                    return True

            hit = await self._visible(self.page.get_by_text(pattern))
            if hit is not None:
                await hit.click(timeout=4000)
                await self.page.wait_for_timeout(300)
                return True
            return False
        except PlaywrightTimeout:
            return False
        except Exception as exc:
            logger.warning(f"Menu choose failed for {label!r}: {exc}")
            return False

    async def _write_note(self, note: str) -> bool:
        """Type into the visible 'Type a note...' box and click Save.

        The editor keeps a hidden textarea. That one must not be used.
        The note field is already on the error card after severity is chosen.
        """
        try:
            box = await self._visible(
                self.page.get_by_placeholder(re.compile(r"type a note", re.I))
            )
            if box is None:
                box = await self._visible(self.page.locator("textarea:visible"))
            if box is None:
                logger.error("Visible scoring note box was not found.")
                return False

            await box.click(timeout=3000)
            await box.fill(note)
            await self.page.wait_for_timeout(150)

            save = await self._visible(self.page.get_by_role("button", name=_SAVE))
            if save is None:
                save = await self._visible(self.page.get_by_text(_SAVE))
            if save is None:
                logger.error("Save button was not visible after typing the note.")
                return False
            await save.click(timeout=4000)
            await self.page.wait_for_timeout(500)
            return True
        except Exception as exc:
            logger.warning(f"Could not save scoring note: {exc}")
            return False
