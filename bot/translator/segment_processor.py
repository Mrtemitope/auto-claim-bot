"""Extract Japanese source rows, translate them, and write the Chinese target."""

from __future__ import annotations

from loguru import logger
from playwright.async_api import Page

from .ai_engine import ai_engine

_FIND_ROWS_JS = """
() => {
    const rows = [];
    const targets = document.querySelectorAll('.twe_target');
    
    targets.forEach((target, index) => {
        const targetTxt = target.querySelector('.te_txt');
        const targetText = targetTxt ? targetTxt.innerText.trim() : '';
        
        let sourceText = '';
        const parent = target.parentElement;
        if (parent) {
            const source = parent.querySelector('.twe_source');
            if (source) {
                const sourceTxt = source.querySelector('.te_txt');
                sourceText = sourceTxt ? sourceTxt.innerText.trim() : '';
            }
        }
        
        if (!sourceText && target.previousElementSibling) {
            const prevSource = target.previousElementSibling.querySelector('.twe_source, .te_txt');
            if (prevSource) {
                sourceText = prevSource.innerText.trim();
            }
        }

        if (sourceText || targetText) {
            rows.push({
                id: index + 1,
                source: sourceText,
                target: targetText
            });
        }
    });
    return rows;
}
"""

_WINDOW_JS = """
() => {
    const norm = (value) => (value || '').replace(/\\s+/g, ' ').trim();
    const seqOf = (target, index) => {
        const row = target.closest('tr') || target.parentElement;
        if (!row) return index + 1;
        const cells = row.querySelectorAll('td, th, .twe_id, .id');
        for (const cell of cells) {
            if (cell.querySelector('.twe_target, .twe_source, .te_txt')) continue;
            const raw = norm(cell.innerText);
            if (/^\\d{1,5}$/.test(raw)) return Number(raw);
        }
        return index + 1;
    };
    const rows = [];
    document.querySelectorAll('.twe_target').forEach((target, index) => {
        const targetTxt = target.querySelector('.te_txt');
        const targetText = targetTxt ? norm(targetTxt.innerText) : '';
        let sourceText = '';
        const parent = target.parentElement;
        if (parent) {
            const source = parent.querySelector('.twe_source');
            if (source) {
                const sourceTxt = source.querySelector('.te_txt');
                sourceText = sourceTxt ? norm(sourceTxt.innerText) : '';
            }
        }
        if (!sourceText && target.previousElementSibling) {
            const prev = target.previousElementSibling.querySelector('.twe_source, .te_txt');
            if (prev) sourceText = norm(prev.innerText);
        }
        if (sourceText || targetText) {
            rows.push({
                seq: seqOf(target, index),
                domIndex: index,
                source: sourceText,
                target: targetText
            });
        }
    });
    return rows;
}
"""

_INDEX_FOR_SEQ_JS = """
(seq) => {
    const norm = (value) => (value || '').replace(/\\s+/g, ' ').trim();
    const targets = document.querySelectorAll('.twe_target');
    for (let index = 0; index < targets.length; index += 1) {
        const target = targets[index];
        const row = target.closest('tr') || target.parentElement;
        if (!row) continue;
        const cells = row.querySelectorAll('td, th, .twe_id, .id');
        for (const cell of cells) {
            if (cell.querySelector('.twe_target, .twe_source, .te_txt')) continue;
            if (norm(cell.innerText) === String(seq)) return index;
        }
    }
    return -1;
}
"""

_SCROLL_WINDOW_JS = """
() => {
    const target = document.querySelector('.twe_target');
    if (!target) return false;
    let node = target.parentElement;
    while (node && node !== document.body) {
        const style = getComputedStyle(node);
        const scrolls = style.overflowY === 'auto' || style.overflowY === 'scroll';
        if (scrolls && node.scrollHeight > node.clientHeight + 40) {
            const before = node.scrollTop;
            const step = Math.max(200, Math.floor(node.clientHeight * 0.75));
            node.scrollTop = Math.min(node.scrollTop + step, node.scrollHeight);
            return node.scrollTop > before + 8;
        }
        node = node.parentElement;
    }
    const targets = document.querySelectorAll('.twe_target');
    const last = targets[targets.length - 1];
    if (last) last.scrollIntoView({block: 'end'});
    return true;
}
"""

_CONFIRMED_JS = """
(seq) => {
    const norm = (value) => (value || '').replace(/\\s+/g, ' ').trim();
    const targets = document.querySelectorAll('.twe_target');
    for (const target of targets) {
        const row = target.closest('tr') || target.parentElement;
        if (!row) continue;
        let matched = false;
        for (const cell of row.querySelectorAll('td, th, .twe_id, .id')) {
            if (cell.querySelector('.twe_target, .twe_source, .te_txt')) continue;
            if (norm(cell.innerText) === String(seq)) matched = true;
        }
        if (!matched) continue;
        const blob = [
            row.className,
            target.className,
            row.innerHTML
        ].join(' ').toLowerCase();
        const cleaned = blob.replace(/unconfirm\\w*/g, '');
        return /confirmed|status-confirm|icon-ok|fa-check|twe_confirmed|status-ok/.test(cleaned);
    }
    return false;
}
"""

def _same_text(left: str, right: str) -> bool:
    """True when two cell readings are the same aside from surrounding space."""
    return " ".join(left.split()) == " ".join(right.split())


def _text_applied(translated_text: str, current: str) -> bool:
    """True when the cell now contains the translation."""
    return not translated_text or translated_text.strip() in current.strip()


class SegmentProcessor:
    def __init__(self, page: Page):
        self.page = page

    async def extract_segments(self) -> list[dict]:
        """Collect source and target text from the editor using exact DOM structure."""
        logger.info("Extracting segments from Web Editor...")
        try:
            await self.page.wait_for_timeout(1000)
            
            segments = await self.page.evaluate(_FIND_ROWS_JS)
            
            if not segments:
                logger.warning("No segments found. The editor might still be loading or selectors need adjustment.")
                return []
                
            logger.info(f"Extracted {len(segments)} segments.")
            if segments:
                logger.debug(f"First Segment Source: {segments[0]['source'][:50]}...")
                logger.debug(f"First Segment Target: {segments[0]['target'][:50]}...")
                
            return segments
            
        except Exception as exc:
            logger.error(f"JavaScript extraction failed: {exc}")
            return []

    async def visible_window(self) -> list[dict]:
        """Rows currently mounted in the editor, with their real segment numbers.

        The grid only keeps a window in the DOM. ``seq`` is the number in the
        row, not the position inside that window.
        """
        try:
            rows = await self.page.evaluate(_WINDOW_JS)
        except Exception as exc:
            logger.error(f"Could not read the visible segment window: {exc}")
            return []
        return rows or []

    async def scroll_next_window(self) -> bool:
        """Scroll the editor so the next block of segments can mount."""
        try:
            moved = await self.page.evaluate(_SCROLL_WINDOW_JS)
        except Exception as exc:
            logger.warning(f"Editor scroll failed: {exc}")
            return False
        await self.page.keyboard.press("PageDown")
        await self.page.wait_for_timeout(700)
        return bool(moved)

    async def focus_number(self, seq: int) -> bool:
        """Focus the target whose row number is ``seq``."""
        index = await self._dom_index_for_seq(seq)
        if index is None:
            return False
        return await self._focus_target(index + 1)

    async def confirm_number(self, seq: int) -> bool:
        """Confirm the row numbered ``seq`` and check that it stuck."""
        index = await self._dom_index_for_seq(seq)
        if index is None:
            return False
        await self._confirm_focused_segment(index + 1)
        await self.page.wait_for_timeout(250)
        if await self._row_looks_confirmed(seq):
            return True
        await self._confirm_focused_segment(index + 1)
        await self.page.wait_for_timeout(250)
        return await self._row_looks_confirmed(seq)

    async def fill_number(self, seq: int, translated_text: str, source_text: str = "") -> bool:
        """Write a target using the row number, not the position in the window."""
        index = await self._dom_index_for_seq(seq)
        if index is None:
            return False
        return await self.fill_segment(index + 1, translated_text, source_text)

    async def _dom_index_for_seq(self, seq: int) -> int | None:
        try:
            index = await self.page.evaluate(_INDEX_FOR_SEQ_JS, seq)
        except Exception:
            return None
        if isinstance(index, int) and index >= 0:
            return index
        return None

    async def row_already_confirmed(self, seq: int) -> bool:
        """True when the editor already shows this row as confirmed."""
        return await self._row_looks_confirmed(seq)

    async def _row_looks_confirmed(self, seq: int) -> bool:
        try:
            return bool(await self.page.evaluate(_CONFIRMED_JS, seq))
        except Exception:
            return False

    async def translate_all_segments(self, segments: list[dict]) -> list[dict]:
        """Translate every source segment with DeepL."""
        logger.info(f"Translating {len(segments)} segments with DeepL...")
        translated: list[dict] = []
        for segment in segments:
            translated_text = await ai_engine.translate_segment(segment["source"])
            translated.append({
                "id": segment["id"],
                "source": segment["source"],
                "target": translated_text,
            })
            if len(translated) % 10 == 0:
                logger.info(f"Translated {len(translated)}/{len(segments)} segments...")
        logger.info("All segments translated.")
        return translated

    async def fill_all_segments(self, translated_segments: list[dict]) -> int:
        """Paste each translation into its target cell and confirm the row."""
        logger.info(f"Filling {len(translated_segments)} segments...")
        filled = 0
        for segment in translated_segments:
            ok = await self.fill_segment(
                segment["id"],
                segment["target"],
                segment.get("source", ""),
            )
            if ok:
                filled += 1
            else:
                logger.warning(f"Could not fill segment {segment['id']}.")
            
            if segment["id"] % 10 == 0:
                logger.info(f"Filled {filled}/{len(translated_segments)} segments...")
                
        logger.info(f"Filled {filled}/{len(translated_segments)} segments.")
        return filled

    async def confirm_open_segments(self) -> None:
        """Mark every segment confirmed so the jobs list will accept Complete."""
        count = await self.page.locator(".twe_target").count()
        logger.info(f"Confirming {count} segments before complete...")
        confirmed = 0
        for segment_id in range(1, count + 1):
            if not await self._focus_target(segment_id):
                logger.warning(f"Could not focus segment {segment_id} to confirm it.")
                continue
            how = await self._confirm_focused_segment(segment_id)
            if how != "none":
                confirmed += 1
        logger.info(f"Segment confirm pass finished. Status control used on {confirmed}/{count}.")
        await self.page.wait_for_timeout(1500)

    async def fill_segment(self, segment_id: int, translated_text: str, source_text: str = "") -> bool:
        """Write the target. A locked segment that already has content counts as success."""
        try:
            before = await self._target_text(segment_id)

            # Already exactly what we want -> confirm and done.
            if _same_text(before, translated_text):
                await self._confirm_focused_segment(segment_id)
                logger.info(f"Segment {segment_id} already correct. Confirmed.")
                return True

            current = await self._write_target(segment_id, translated_text)
            if current is None:
                logger.warning(f"Target cell not found for segment {segment_id}.")
                return False

            if _text_applied(translated_text, current):
                await self._confirm_focused_segment(segment_id)
                logger.info(f"Segment {segment_id} filled and confirmed.")
                return True

            # Retry once.
            logger.warning(f"Segment {segment_id} paste did not stick. Retrying once.")
            current = await self._write_target(segment_id, translated_text)
            if current is not None and _text_applied(translated_text, current):
                await self._confirm_focused_segment(segment_id)
                logger.info(f"Segment {segment_id} filled on retry.")
                return True

            # DID NOT STICK. Decide if this is a locked/uneditable segment.
            after = await self._target_text(segment_id)
            if before.strip() and _same_text(before, after):
                # Text never changed -> the cell is locked. The existing content wins.
                logger.info(
                    f"Segment {segment_id} is locked (text unchanged). "
                    f"Keeping existing target and treating as success."
                )
                await self._confirm_focused_segment(segment_id)
                return True

            # Empty target that refused our text -> genuinely failed.
            logger.error(f"Segment {segment_id} did not keep the pasted text. "
                         f"Expected: '{translated_text[:30]}...', Got: '{after[:30]}...'")
            return False

        except Exception as exc:
            logger.error(f"Failed to fill segment {segment_id}: {exc}")
            return False

    async def _write_target(self, segment_id: int, translated_text: str) -> str | None:
        """Focus one target, replace its text, and return the text now in that cell."""
        if not await self._focus_target(segment_id):
            return None
        await self.page.keyboard.press("Control+A")
        await self.page.wait_for_timeout(50)
        await self.page.keyboard.press("Backspace")
        await self.page.wait_for_timeout(50)
        await self.page.keyboard.insert_text(translated_text)
        await self.page.wait_for_timeout(150)
        return await self._target_text(segment_id)

    async def focus_segment(self, segment_id: int) -> bool:
        """Scroll the target into view and click it after the row has settled."""
        return await self._focus_target(segment_id)

    async def confirm_segment(self, segment_id: int = 0) -> str:
        """Confirm one focused segment (status cell + Ctrl+Enter)."""
        return await self._confirm_focused_segment(segment_id)

    async def _focus_target(self, segment_id: int) -> bool:
        """Scroll the target into view and click it after the row has settled."""
        target = self.page.locator(".twe_target").nth(segment_id - 1)
        try:
            if await target.count() == 0:
                return False
            await target.scroll_into_view_if_needed()
            await self.page.wait_for_timeout(200)
            cell = target.locator(".te_textarea_container, textarea, .te_txt").first
            await cell.click(timeout=3000)
            await self.page.wait_for_timeout(100)
            return True
        except Exception:
            return False

    async def _confirm_focused_segment(self, segment_id: int = 0) -> str:
        """Confirm the open segment from its status cell and with Ctrl+Enter."""
        how = "none"
        if segment_id:
            try:
                how = await self.page.evaluate(
                    """(segmentId) => {
                        const target = document.querySelectorAll('.twe_target')[segmentId - 1];
                        if (!target) return 'missing';
                        const row = target.closest('tr') || target.parentElement;
                        const labelOf = (el) => [
                            el.className, el.id,
                            el.getAttribute('title'),
                            el.getAttribute('aria-label'),
                            el.getAttribute('data-original-title')
                        ].join(' ').toLowerCase();
                        const nodes = row ? Array.from(row.querySelectorAll('button, a, i, span, td, div')) : [];
                        const hit = nodes.find((el) => {
                            if (el === target || target.contains(el) || el.contains(target)) return false;
                            return /confirm|status|state|check/.test(labelOf(el));
                        });
                        if (hit) {
                            hit.click();
                            return 'status';
                        }
                        const sibling = target.nextElementSibling;
                        if (sibling) {
                            const inner = sibling.querySelector('i, button, a, span, img') || sibling;
                            inner.click();
                            return 'next-cell';
                        }
                        return 'none';
                    }""",
                    segment_id,
                )
            except Exception:
                how = "none"
        await self.page.keyboard.press("Control+Enter")
        try:
            await self.page.evaluate(
                """() => {
                    const target = document.activeElement || document.body;
                    const event = new KeyboardEvent('keydown', {
                        key: 'Enter', code: 'Enter', keyCode: 13, which: 13,
                        ctrlKey: true, bubbles: true, cancelable: true
                    });
                    target.dispatchEvent(event);
                    document.dispatchEvent(event);
                }"""
            )
        except Exception:
            pass
        await self.page.wait_for_timeout(200)
        return how or "none"

    async def _target_text(self, segment_id: int) -> str:
        """Read the current text from the target segment to verify it stuck."""
        try:
            text = await self.page.evaluate(
                """({ segmentId }) => {
                    const targets = document.querySelectorAll('.twe_target');
                    if (segmentId > 0 && segmentId <= targets.length) {
                        const target = targets[segmentId - 1];
                        const txtEl = target.querySelector('.te_txt');
                        return txtEl ? txtEl.innerText.trim() : '';
                    }
                    return '';
                }""",
                {"segmentId": segment_id},
            )
        except Exception:
            return ""
        return text or ""