"""Run portal QA and send real errors to the correction model with guidelines."""

from __future__ import annotations

import re

from loguru import logger
from playwright.async_api import Page, TimeoutError as PlaywrightTimeout

from .ai_engine import ai_engine
from .guidelines_manager import GuidelinesManager
from .segment_processor import SegmentProcessor


def _is_explicit_ignore(verdict: str) -> bool:
    """True ONLY when the model explicitly says IGNORE."""
    if not verdict or not verdict.strip():
        return False
    
    first_line = verdict.strip().splitlines()[0].strip().rstrip(".").upper()
    return first_line == "IGNORE"


_QA_ERRORS_JS = """
() => {
    const text = (el) => ((el && el.innerText) || '').replace(/\\s+/g, ' ').trim();
    
    const sourceElements = Array.from(document.querySelectorAll('.twe_source .te_txt'));
    const targetElements = Array.from(document.querySelectorAll('.twe_target .te_txt'));
    
    const errors = [];
    const qaRows = document.querySelectorAll('#qa-results-table tr.qa-row');
    
    qaRows.forEach((row, rowIndex) => {
        if (row.dataset.ignored === '1') return;
        const cls = String(row.className || '').toLowerCase();
        if (cls.includes('ignored')) return;
        
        const cells = Array.from(row.querySelectorAll('td'));
        if (cells.length < 3) return;
        
        const seqText = text(row.querySelector('.seq-no')) || text(cells[0]);
        const seq = Number.parseInt(seqText, 10);
        const type = text(cells[1]);
        const message = text(cells[2]);
        
        if (!type && !message) return;
        
        const segmentIndex = Number.isFinite(seq) ? seq - 1 : rowIndex;
        
        let sourceText = '';
        let targetText = '';
        const wanted = Number.isFinite(seq) ? seq : rowIndex + 1;
        const targets = document.querySelectorAll('.twe_target');
        for (let index = 0; index < targets.length; index += 1) {
            const target = targets[index];
            const row = target.closest('tr') || target.parentElement;
            if (!row) continue;
            let rowSeq = index + 1;
            for (const cell of row.querySelectorAll('td, th')) {
                if (cell.querySelector('.twe_target, .twe_source, .te_txt')) continue;
                const raw = text(cell);
                if (/^\\d{1,5}$/.test(raw)) {
                    rowSeq = Number(raw);
                    break;
                }
            }
            if (rowSeq !== wanted) continue;
            const source = row.querySelector('.twe_source .te_txt');
            const current = target.querySelector('.te_txt');
            sourceText = text(source);
            targetText = text(current);
            break;
        }
        if (!sourceText && segmentIndex >= 0 && segmentIndex < sourceElements.length) {
            sourceText = text(sourceElements[segmentIndex]);
        }
        if (!targetText && segmentIndex >= 0 && segmentIndex < targetElements.length) {
            targetText = text(targetElements[segmentIndex]);
        }
        
        errors.push({
            index: rowIndex,
            segment: Number.isFinite(seq) ? seq : rowIndex + 1,
            type: type,
            message: message,
            source: sourceText,
            target: targetText
        });
    });
    
    return errors.slice(0, 50);
}
"""


class QAAutomation:
    def __init__(self, page: Page):
        self.page = page
        self.guidelines_manager = GuidelinesManager()
        self.segments = SegmentProcessor(page)

    def _flagged_term(self, message: str) -> str:
        """Pull the Japanese term out of 'missing = X (Y)' style messages."""
        match = re.search(r"missing\s*=\s*([^（(]+)", message, re.IGNORECASE)
        return match.group(1).strip() if match else ""

    def _is_false_positive(self, error: dict) -> bool:
        """True when the flagged term is not actually present in the source."""
        message = str(error.get("message") or "")
        source = str(error.get("source") or "")
        
        if "missing number" in message.lower():
            return False  # number checks go to the model
        
        term = self._flagged_term(message)
        if not term:
            return False
        
        # A 1-char kanji is too generic to trust a substring test on; let the model decide.
        if len(term) < 2:
            return False
        
        return term not in source

    async def run_qa_and_fix_errors(self, max_retries: int = 5) -> bool:
        """Click Run QA, fix errors with AI, ignore false positives."""
        logger.info("🔍 Running QA check...")

        for attempt in range(max_retries):
            logger.info(f"🔄 QA attempt {attempt + 1}/{max_retries}")
            if not await self.click_run_qa():
                logger.error("❌ Run QA control was not found or could not be clicked.")
                return False

            logger.info("⏳ Waiting for QA rows...")
            await self._wait_for_qa_rows()
            errors = await self.get_qa_errors()
            
            if not errors:
                if await self._panel_still_has_errors():
                    logger.warning("QA table parser saw no rows, but the panel still lists errors.")
                    return False
                logger.info("✅ QA passed. No errors found.")
                return True

            logger.warning(f"⚠️ Found {len(errors)} QA errors")
            for err in errors:
                logger.info(
                    f"   QA segment {err.get('segment')} [{err.get('type')}]: {err.get('message')}"
                )

            ignored_count = 0
            fixed_count = 0
            failed_count = 0

            for error in errors:
                segment_num = int(error.get("segment") or 0)
                source_text = str(error.get("source") or "")
                target_text = str(error.get("target") or "")
                error_message = str(error.get("message") or "")
                error_type = str(error.get("type") or "")

                logger.info(f"\n📋 Processing segment {segment_num}...")
                logger.info(f"   Type: {error_type} | Error: {error_message}")
                logger.info(f"   Source: {source_text[:100]}...")
                logger.info(f"   Current Target: {target_text[:100]}...")

                # 1) Deterministic false-positive filter (no API call).
                if self._is_false_positive(error):
                    logger.info(f"   🛡️ Flagged term not in source -> auto-IGNORE (false positive)")
                    if await self.ignore_error(segment_num, error_message):
                        ignored_count += 1
                    else:
                        failed_count += 1
                    continue

                # 2) Otherwise ask the model.
                logger.info(f"   🤖 Sending to Groq AI...")
                verdict = await self._ask_model(error)
                logger.info(f"   🤖 AI Response: {verdict[:200] if verdict else 'EMPTY'}...")

                if _is_explicit_ignore(verdict):
                    logger.info(f"   ✅ AI says IGNORE - clicking i for segment {segment_num}")
                    if await self.ignore_error(segment_num, error_message):
                        ignored_count += 1
                    else:
                        failed_count += 1
                    continue

                if not verdict or not verdict.strip():
                    logger.warning(
                        f"   ⚠️ AI returned empty for segment {segment_num} — leaving the QA row"
                    )
                    failed_count += 1
                    continue

                corrected_text = verdict.strip()
                if corrected_text == target_text.strip():
                    logger.info(f"   ℹ️ AI returned same text - clicking i for segment {segment_num}")
                    if await self.ignore_error(segment_num, error_message):
                        ignored_count += 1
                    else:
                        failed_count += 1
                    continue

                logger.info(f"   ✏️ AI provided correction - filling segment {segment_num}")
                logger.info(f"   New Target: {corrected_text[:100]}...")
                
                filled = await self.segments.fill_segment(
                    segment_num,
                    corrected_text,
                    source_text,
                )
                
                if filled:
                    logger.info(f"   ✅ Successfully filled correction for segment {segment_num}")
                    fixed_count += 1
                else:
                    logger.error(f"   ❌ Failed to fill correction for segment {segment_num}")
                    if await self.ignore_error(segment_num, error_message):
                        ignored_count += 1
                    else:
                        failed_count += 1

            logger.info(f"\n📊 QA Round Summary: {fixed_count} fixed, {ignored_count} ignored, {failed_count} failed")

            if ignored_count > 0:
                await self.hide_ignored_errors()
            
            if fixed_count == 0 and failed_count == 0:
                logger.info("All QA rows were ignored - considering QA passed.")
                return True
            
            await self.page.wait_for_timeout(1500)

        logger.warning(f"⚠️ QA still has errors after {max_retries} attempts")
        return False

    async def reignore_and_run_qa(self) -> bool:
        """Re-run QA and accept the job only when the panel is actually clean.

        This does not click the ignore column. A row is ignored only inside
        ``run_qa_and_fix_errors``, and only when it is a false positive.
        """
        logger.info("🔄 Running final QA check...")
        await self.hide_ignored_errors()
        for attempt in (1, 2):
            logger.info(f"Clicking Run QA for the clean-panel check ({attempt}/2)...")
            if not await self.click_run_qa():
                logger.error("❌ Run QA control was not found for the clean-panel check.")
                return False
            if await self._wait_for_no_result():
                return True
            logger.info("QA panel still lists errors. Not ignoring them in bulk.")
        return False

    async def _panel_still_has_errors(self) -> bool:
        """True when the QA panel text still shows real error rows."""
        text = " ".join((await self._qa_panel_text()).lower().split())
        if not text or "no result" in text:
            return False
        if "processing" in text or "receiving data" in text:
            return True
        return bool(re.search(r"\b(terminology|targetsourceidentical|spelling|grammar|omission)\b", text))

    async def _wait_for_no_result(self) -> bool:
        """Wait until QA finishes and the error table has no rows."""
        await self.page.wait_for_timeout(1500)
        last = ""
        for _ in range(24):
            last = " ".join((await self._qa_panel_text()).lower().split())
            if "processing" in last or "receiving data" in last:
                await self.page.wait_for_timeout(500)
                continue
            if "no result" in last:
                logger.info("✅ QA panel says No result.")
                return True
            if not await self.get_qa_errors():
                logger.info("✅ QA table has no error rows.")
                return True
            await self.page.wait_for_timeout(500)
        logger.warning(f"QA panel still has errors. Panel text: {last[:160]!r}")
        return False

    async def _qa_panel_text(self) -> str:
        try:
            text = await self.page.evaluate(
                """() => {
                    const panel = document.querySelector(
                        '#qa-results, #qa-results-table, #qa-container, #qa'
                    );
                    return panel ? (panel.innerText || '') : '';
                }"""
            )
            return text or ""
        except Exception:
            return ""

    async def _click_all_ignore_icons(self) -> int:
        """Click the cell under the QA column headed i."""
        rows = self.page.locator("#qa-results-table tr.qa-row")
        count = await rows.count()
        clicked = 0
        for index in range(count):
            if await self._click_i_column(rows.nth(index), index + 1):
                clicked += 1
        return clicked

    async def _i_column_index(self) -> int | None:
        """Return the table column whose header is the ignore i."""
        headers = self.page.locator("#qa-results-table thead th, #qa-results-table thead td")
        count = await headers.count()
        for index in range(count):
            label = " ".join((await headers.nth(index).inner_text()).split()).lower()
            if label == "i":
                return index
        return None

    async def _click_i_column(self, row, row_number: int) -> bool:
        """Click the visible i cell."""
        try:
            if not await row.is_visible():
                return False
            
            column = await self._i_column_index()
            cells = row.locator("td")
            
            if column is not None:
                cell = cells.nth(column)
            else:
                cell = cells.last
            
            if not await cell.is_visible():
                return False
            
            await cell.click(force=True, timeout=2000)
            logger.info(f"   ✅ Clicked the i column on QA row {row_number}.")
            await self.page.wait_for_timeout(300)
            return True
        except Exception as exc:
            logger.warning(f"   ⚠️ Could not click the i column on QA row {row_number}: {exc}")
            return False

    async def _wait_for_qa_rows(self) -> None:
        """Wait until QA rows appear, or the panel says it has no result."""
        for _ in range(40):
            try:
                if await self.page.locator("tr.qa-row").count():
                    return
            except Exception:
                return
            panel = " ".join((await self._qa_panel_text()).lower().split())
            if "no result" in panel:
                return
            if "processing" in panel or "receiving data" in panel:
                await self.page.wait_for_timeout(500)
                continue
            await self.page.wait_for_timeout(500)

    async def _ask_model(self, error: dict) -> str:
        """Send one QA row to Groq. The reply is IGNORE or a corrected line."""
        error_type = str(error.get("type") or "")
        guidelines = self.guidelines_manager.get_relevant_rules(error_type)
        source = str(error.get("source") or "")
        target = str(error.get("target") or "")
        message = str(error.get("message") or "")
        
        logger.info(f"   📤 Sending to Groq: type={error_type}, guidelines={len(guidelines)}")
        
        verdict = await ai_engine.fix_qa_error(source, target, message, guidelines)
        
        logger.info(f"   📥 Groq response length: {len(verdict) if verdict else 0} chars")
        
        return verdict

    async def click_run_qa(self) -> bool:
        """Open the QA panel if needed, then click Run QA."""
        try:
            # Step 1: Activate the QA panel using JavaScript
            js_click_qa = """
            () => {
                const qaTab = document.querySelector('.cmd-qa, #qa-panel');
                if (qaTab) {
                    qaTab.click();
                    return true;
                }
                return false;
            }
            """
            
            clicked = await self.page.evaluate(js_click_qa)
            if clicked:
                logger.info("🖱️ Activated QA panel via JavaScript click.")
            else:
                logger.warning("⚠️ Could not find QA tab via JS, trying Playwright force click...")
                qa_tab = self.page.locator(".cmd-qa, #qa-panel").first
                if await qa_tab.count() > 0:
                    await qa_tab.click(force=True)
            
            await self.page.wait_for_timeout(2500)

            # Step 2: Click the "Run QA" button
            run_qa_button = self.page.locator("#qa-run-button").first
            
            try:
                await run_qa_button.wait_for(state="visible", timeout=5000)
                await run_qa_button.scroll_into_view_if_needed()
                logger.info("✅ Run QA button is visible. Clicking...")
                await run_qa_button.click(force=True)
                return True
            except PlaywrightTimeout:
                logger.warning("⚠️ Run QA button did not become visible. Trying JS click fallback...")
                try:
                    js_click_run = "document.querySelector('#qa-run-button')?.click()"
                    await self.page.evaluate(js_click_run)
                    logger.info("✅ Clicked Run QA button via JavaScript fallback.")
                    return True
                except Exception:
                    return False
            
        except Exception as exc:
            logger.error(f"❌ Failed to click Run QA: {exc}")
            return False

    async def hide_ignored_errors(self) -> None:
        """Check the Hide ignored box in the QA panel."""
        try:
            hide_ignored = self.page.locator(
                "input.qa_hide_ignored, input[class*='hide_ignored'], input#qa\\.hide_ignored"
            ).first
            if await hide_ignored.count() == 0:
                hide_ignored = self.page.locator("label:has-text('Hide ignored') input").first
            if await hide_ignored.count() == 0:
                logger.warning("⚠️ Could not find 'Hide ignored' checkbox.")
                return
            if not await hide_ignored.is_checked():
                await hide_ignored.click(force=True)
                logger.info("✅ Clicked 'Hide ignored'.")
                await self.page.wait_for_timeout(300)
            else:
                logger.info("ℹ️ 'Hide ignored' is already checked.")
        except Exception as exc:
            logger.warning(f"Could not click 'Hide ignored': {exc}")

    async def get_qa_errors(self) -> list[dict]:
        """Read QA rows from the panel. Ordinary editor rows are ignored."""
        try:
            errors = await self.page.evaluate(_QA_ERRORS_JS)
            return errors or []
        except Exception as exc:
            logger.error(f"Failed to get QA errors: {exc}")
            return []

    async def ignore_error(self, segment: int, message: str) -> bool:
        """Click the i column on the QA row for this segment. Returns True if successful."""
        try:
            rows = self.page.locator("#qa-results-table tr.qa-row")
            count = await rows.count()
            
            for index in range(count):
                row = rows.nth(index)
                
                first_cell = row.locator("td").first
                seq_text = " ".join((await first_cell.inner_text()).split())
                
                info_cell = row.locator("td").nth(2)
                info_text = ""
                if await info_cell.count():
                    info_text = " ".join((await info_cell.inner_text()).split())
                
                if seq_text != str(segment):
                    continue
                
                if message and info_text != " ".join(message.split()):
                    continue
                
                logger.info(f"   🎯 Found matching row {index + 1} for segment {segment}")
                return await self._click_i_column(row, index + 1)
            
            logger.warning(f"   ⚠️ Could not find the i column for segment {segment}")
            return False
        except Exception as exc:
            logger.error(f"Failed to ignore segment {segment}: {exc}")
            return False