"""Extract Japanese source rows, translate them, and write the Chinese target."""

from __future__ import annotations

from loguru import logger
from playwright.async_api import Page

from .. import config
from .ai_engine import ai_engine

_FIND_ROWS_JS = """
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
            const prevSource = target.previousElementSibling.querySelector('.twe_source, .te_txt');
            if (prevSource) sourceText = norm(prevSource.innerText);
        }
        if (sourceText || targetText) {
            rows.push({
                id: seqOf(target, index),
                source: sourceText,
                target: targetText
            });
        }
    });
    return rows;
}
"""

_STATE_JS = """
(target) => {
    const row = target.closest('tr') || target.parentElement;
    if (!row) return {locked: false, scored: false, entered: false};
    const bits = (el) => [
        el.className || '',
        el.getAttribute('aria-label') || '',
        el.getAttribute('title') || '',
        el.getAttribute('alt') || '',
        el.getAttribute('data-icon') || '',
        el.getAttribute('data-original-title') || ''
    ].join(' ').toLowerCase();
    const statusCells = [];
    const cells = row.querySelectorAll('td, th');
    if (cells.length) {
        for (const cell of cells) {
            if (cell.contains(target) || cell.querySelector('.twe_target, .twe_source, .te_txt')) continue;
            statusCells.push(cell);
        }
    } else {
        let node = target.nextElementSibling;
        while (node) {
            statusCells.push(node);
            node = node.nextElementSibling;
        }
    }
    const LOCK_RE = /(^|[^a-z])(fa-lock|icon-lock|padlock|lock-icon|glyphicon-lock|locked)([^a-z]|$)/;
    const CHECK_RE = /(^|[^a-z])(fa-check|icon-ok|check-circle|status-ok|confirmed)([^a-z]|$)/;
    let locked = false;
    let entered = false;
    for (const cell of statusCells) {
        const nodes = [cell, ...Array.from(cell.querySelectorAll('i, svg, img, span, button, use'))];
        for (const el of nodes) {
            const s = bits(el);
            if (LOCK_RE.test(s)) locked = true;
            if (CHECK_RE.test(s) && !/unconfirm|times|xmark/.test(s)) entered = true;
        }
    }
    return {locked: Boolean(locked), scored: false, entered: Boolean(entered)};
}
"""

_WINDOW_JS = """
() => {
    const norm = (value) => (value || '').replace(/\\s+/g, ' ').trim();
    const stateOf = """ + _STATE_JS + """;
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
            const state = stateOf(target);
            rows.push({
                seq: seqOf(target, index),
                domIndex: index,
                source: sourceText,
                target: targetText,
                locked: state.locked,
                scored: state.scored,
                entered: state.entered
            });
        }
    });
    return rows;
}
"""

_READ_ROW_AT_SEQ_JS = """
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
            if (norm(cell.innerText) !== String(seq)) continue;
            const source = row.querySelector('.twe_source .te_txt');
            const targetTxt = target.querySelector('.te_txt');
            return {
                source: source ? norm(source.innerText) : '',
                target: targetTxt ? norm(targetTxt.innerText) : '',
            };
        }
    }
    return {source: '', target: ''};
}
"""

_FOCUSED_SEQ_JS = """
() => {
    const norm = (value) => (value || '').replace(/\\s+/g, ' ').trim();
    const seqFromRow = (row) => {
        if (!row) return null;
        const cells = row.querySelectorAll('td, th, .twe_id, .id');
        for (const cell of cells) {
            if (cell.querySelector('.twe_target, .twe_source, .te_txt')) continue;
            const raw = norm(cell.innerText);
            if (/^\\d{1,5}$/.test(raw)) return Number(raw);
        }
        return null;
    };
    const rowHints = /active|selected|current|focus|highlight/i;
    let target = document.querySelector('.twe_target:focus-within, .twe_target:focus');
    if (!target) {
        target = document.querySelector('tr.active .twe_target, tr.selected .twe_target');
    }
    if (!target) {
        for (const t of document.querySelectorAll('.twe_target')) {
            const row = t.closest('tr');
            if (row && rowHints.test(row.className || '')) {
                target = t;
                break;
            }
        }
    }
    if (target) {
        const seq = seqFromRow(target.closest('tr') || target.parentElement);
        if (seq) return seq;
    }
    const bodyText = document.body ? (document.body.innerText || '') : '';
    const status = bodyText.match(/segment\\s*(\\d+)\\s*of\\s*(\\d+)/i);
    if (status) return Number(status[1]);
    return null;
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
(stepRatio) => {
    const target = document.querySelector('.twe_target');
    if (!target) return false;
    const ratio = typeof stepRatio === 'number' && stepRatio > 0 ? stepRatio : 0.32;
    let node = target.parentElement;
    while (node && node !== document.body) {
        const style = getComputedStyle(node);
        const scrolls = style.overflowY === 'auto' || style.overflowY === 'scroll';
        if (scrolls && node.scrollHeight > node.clientHeight + 40) {
            const before = node.scrollTop;
            const step = Math.max(100, Math.floor(node.clientHeight * ratio));
            node.scrollTop = Math.min(node.scrollTop + step, node.scrollHeight);
            return node.scrollTop > before + 4;
        }
        node = node.parentElement;
    }
    return false;
}
"""

_AT_BOTTOM_JS = """
() => {
    const target = document.querySelector('.twe_target');
    if (!target) return false;
    let node = target.parentElement;
    while (node && node !== document.body) {
        const style = getComputedStyle(node);
        const scrolls = style.overflowY === 'auto' || style.overflowY === 'scroll';
        if (scrolls && node.scrollHeight > node.clientHeight + 40) {
            return node.scrollTop + node.clientHeight >= node.scrollHeight - 8;
        }
        node = node.parentElement;
    }
    const doc = document.documentElement || document.body;
    if (doc && doc.scrollHeight > window.innerHeight + 40) {
        return (window.scrollY || 0) + window.innerHeight >= doc.scrollHeight - 8;
    }
    return true;
}
"""

_TOTAL_SEGMENTS_JS = """
() => {
    const read = (text) => {
        const ratio = /\\bSegments\\s*:\\s*([\\d,]+)\\s*\\/\\s*([\\d,]+)/i.exec(text || '');
        if (ratio) {
            const left = Number(ratio[1].replace(/,/g, ''));
            const right = Number(ratio[2].replace(/,/g, ''));
            return Math.max(left, right);
        }
        const single = /\\bSegments\\s*:\\s*([\\d,]+)/i.exec(text || '');
        return single ? Number(single[1].replace(/,/g, '')) : null;
    };
    const candidates = document.querySelectorAll(
        'footer, [class*="status"], [id*="status"], [class*="footer"], [id*="footer"]'
    );
    for (const node of candidates) {
        const total = read(node.innerText);
        if (total) return total;
    }
    return read((document.body && document.body.innerText) || '');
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
            await self.scroll_to_top()
            await self.page.wait_for_timeout(500)
            segments = await self._collect_segments_across_scroll()
            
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

    async def scroll_to_top(self) -> bool:
        """Scroll the segment grid back to the first rows (before Run QA)."""
        js = """
        () => {
            const walk = (node) => {
                if (!node || node === document.body) return null;
                const style = window.getComputedStyle(node);
                const scrolls = style.overflowY === 'auto' || style.overflowY === 'scroll';
                if (scrolls && node.scrollHeight > node.clientHeight + 40) {
                    const before = node.scrollTop;
                    node.scrollTop = 0;
                    return node.scrollTop < before - 8 || before === 0;
                }
                for (const child of node.children || []) {
                    const found = walk(child);
                    if (found !== null) return found;
                }
                return null;
            };
            const moved = walk(document.body);
            window.scrollTo(0, 0);
            return moved !== false;
        }
        """
        try:
            await self.page.evaluate(js)
            await self.page.wait_for_timeout(500)
            return True
        except Exception as exc:
            logger.warning(f"Could not scroll editor to top: {exc}")
            return False

    async def scroll_next_window(self, *, gentle: bool = True) -> bool:
        """Scroll the editor so the next block of segments can mount."""
        ratio = 0.32 if gentle else 0.55
        try:
            moved = await self.page.evaluate(_SCROLL_WINDOW_JS, ratio)
        except Exception as exc:
            logger.warning(f"Editor scroll failed: {exc}")
            return False
        pause = 900 if gentle else 500
        await self.page.wait_for_timeout(pause)
        if not gentle:
            await self.page.keyboard.press("PageDown")
            await self.page.wait_for_timeout(500)
        return bool(moved)

    @staticmethod
    def window_seq_list(rows: list[dict]) -> list[int]:
        seqs = []
        for row in rows or []:
            try:
                seqs.append(int(row["seq"]))
            except (KeyError, TypeError, ValueError):
                continue
        return sorted(set(seqs))

    @staticmethod
    def window_has_seq_gap(seqs: list[int], max_gap: int) -> bool:
        """True when sorted ids skip too many numbers (do not use on whole-file windows)."""
        if len(seqs) < 2:
            return False
        for prev, nxt in zip(seqs, seqs[1:]):
            if nxt - prev > max_gap:
                return True
        return False

    @staticmethod
    def dom_has_seq_jump(rows: list[dict], resume_at: int, max_gap: int) -> bool:
        """True when DOM order jumps too far ahead of the segment we need next."""
        floor = int(resume_at)
        prev: int | None = None
        for row in rows or []:
            try:
                seq = int(row["seq"])
            except (KeyError, TypeError, ValueError):
                continue
            if seq < floor:
                continue
            if prev is None:
                if seq > floor + max_gap:
                    return True
            elif seq - prev > max_gap:
                return True
            prev = seq
        return False

    async def wait_for_settled_window(
        self,
        after_seq: int,
        *,
        max_gap: int | None = None,
        pause_ms: int | None = None,
        max_rounds: int | None = None,
    ) -> list[dict]:
        """Pause (and at most a few gentle scrolls) until rows at ``resume_at`` look sane."""
        gap = max_gap if max_gap is not None else config.SCORING_WINDOW_MAX_SEQ_GAP
        pause = pause_ms if pause_ms is not None else config.SCORING_SCROLL_PAUSE_MS
        rounds = max_rounds if max_rounds is not None else config.SCORING_SCROLL_MAX_ROUNDS
        need = max(1, int(after_seq))
        best_rows: list[dict] = []

        for round_no in range(max(1, rounds)):
            if round_no > 0:
                moved = await self.scroll_next_window(gentle=True)
                if not moved:
                    break
            logger.info(
                f"Waiting for segment {need} to load ({pause // 1000}s, "
                f"pass {round_no + 1}/{rounds})..."
            )
            await self.page.wait_for_timeout(pause)
            rows = await self.visible_window()
            if rows:
                best_rows = rows
            ahead = [int(r["seq"]) for r in rows if int(r.get("seq") or 0) >= need]
            if not ahead:
                logger.debug(f"No row at or after segment {need} in the DOM yet.")
                continue
            if not self.dom_has_seq_jump(rows, need, gap):
                lo, hi = min(ahead), max(ahead)
                logger.info(
                    f"Rows at/after segment {need} look ready ({lo}–{hi} in view)."
                )
                return rows
            first = min(ahead)
            logger.warning(
                f"DOM still jumps past segment {need} (next seen: {first}). "
                f"One more gentle scroll ({round_no + 1}/{rounds})."
            )

        if best_rows:
            logger.info(
                f"Continuing after segment {need} with {len(best_rows)} row(s) in the DOM."
            )
            return best_rows
        return []

    async def is_at_bottom(self) -> bool:
        """True when the segment grid scroll container has reached the bottom."""
        try:
            return bool(await self.page.evaluate(_AT_BOTTOM_JS))
        except Exception:
            return False

    async def total_segments(self) -> int | None:
        """Return the total segment count shown in the editor status bar, if present."""
        try:
            total = await self.page.evaluate(_TOTAL_SEGMENTS_JS)
        except Exception:
            return None
        if isinstance(total, (int, float)) and total > 0:
            return int(total)
        return None

    async def focused_seq_number(self) -> int | None:
        """Segment number for the editor row ATMS focused after a QA click."""
        try:
            seq = await self.page.evaluate(_FOCUSED_SEQ_JS)
        except Exception:
            return None
        if isinstance(seq, (int, float)) and int(seq) > 0:
            return int(seq)
        return None

    async def read_row_texts(self, seq: int) -> dict[str, str]:
        """Source and target for a segment number, if that row is in the DOM."""
        try:
            row = await self.page.evaluate(_READ_ROW_AT_SEQ_JS, int(seq))
        except Exception:
            return {"source": "", "target": ""}
        if not isinstance(row, dict):
            return {"source": "", "target": ""}
        return {
            "source": str(row.get("source") or ""),
            "target": str(row.get("target") or ""),
        }

    async def scroll_to_segment(self, seq: int, *, wait_ms: int | None = None) -> bool:
        """Scroll the virtualized grid until segment ``seq`` is mounted and readable."""
        target = int(seq)
        pause = wait_ms if wait_ms is not None else config.QA_SEGMENT_LOAD_MS
        logger.info(f"Scrolling the editor to segment {target}...")
        for attempt in range(28):
            if await self._dom_index_for_seq(target) is not None:
                await self.focus_number(target)
                await self.page.wait_for_timeout(pause)
                row = await self.read_row_texts(target)
                if (row.get("source") or "").strip() or (row.get("target") or "").strip():
                    logger.info(f"Segment {target} is loaded in the editor.")
                    return True
            rows = await self.visible_window()
            seqs = self.window_seq_list(rows)
            if not seqs:
                await self.scroll_next_window(gentle=True)
                await self.page.wait_for_timeout(1200)
                continue
            min_seq, max_seq = seqs[0], seqs[-1]
            if min_seq > target:
                logger.info(
                    f"Editor window starts at {min_seq}; scrolling up toward segment {target}."
                )
                await self.scroll_to_top()
                await self.page.wait_for_timeout(1500)
                continue
            if max_seq < target or await self._dom_index_for_seq(target) is None:
                await self.scroll_next_window(gentle=True)
                await self.page.wait_for_timeout(1200)
                continue
            await self.page.wait_for_timeout(pause)
        logger.warning(f"Could not mount segment {target} in the editor after scrolling.")
        return False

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
        state = await self.row_state(seq)
        return bool(state.get("entered"))

    async def row_state(self, seq: int) -> dict:
        """Locked, already scored, or already entered for this row number."""
        try:
            state = await self.page.evaluate(
                """(seq) => {
                    const norm = (value) => (value || '').replace(/\\s+/g, ' ').trim();
                    const stateOf = """ + _STATE_JS + """;
                    const targets = document.querySelectorAll('.twe_target');
                    for (const target of targets) {
                        const row = target.closest('tr') || target.parentElement;
                        if (!row) continue;
                        const cells = row.querySelectorAll('td, th, .twe_id, .id');
                        for (const cell of cells) {
                            if (cell.querySelector('.twe_target, .twe_source, .te_txt')) continue;
                            if (norm(cell.innerText) !== String(seq)) continue;
                            return stateOf(target);
                        }
                    }
                    return {locked: false, scored: false, entered: false};
                }""",
                seq,
            )
        except Exception:
            return {"locked": False, "scored": False, "entered": False}
        return state if isinstance(state, dict) else {"locked": False, "scored": False, "entered": False}

    async def is_locked(self, seq: int) -> bool:
        """True when the target cannot be edited."""
        return bool((await self.row_state(seq)).get("locked"))

    async def correct_if_editable(self, seq: int, translated_text: str, source_text: str = "") -> str:
        """Write a correction only when the cell can change.

        Returns ``filled``, ``locked``, or ``failed``. Locked cells are not
        confirmed and are not treated as a successful edit.
        """
        if await self.is_locked(seq):
            return "locked"
        index = await self._dom_index_for_seq(seq)
        if index is None:
            return "failed"
        before = await self._target_text(index + 1)
        ok = await self.fill_segment(index + 1, translated_text, source_text)
        after = await self._target_text(index + 1)
        if before.strip() and _same_text(before, after) and not _same_text(after, translated_text):
            return "locked"
        return "filled" if ok else "failed"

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

    async def _collect_segments_across_scroll(self) -> list[dict]:
        """Merge segment rows while scrolling; virtualized grids only mount a window at once."""
        by_id: dict[int, dict] = {}
        stagnant = 0
        for _ in range(80):
            chunk = await self.page.evaluate(_FIND_ROWS_JS)
            before = len(by_id)
            for row in chunk or []:
                try:
                    seg_id = int(row.get("id") or 0)
                except (TypeError, ValueError):
                    continue
                if seg_id <= 0:
                    continue
                by_id[seg_id] = {
                    "id": seg_id,
                    "source": str(row.get("source") or ""),
                    "target": str(row.get("target") or ""),
                }
            if len(by_id) == before:
                stagnant += 1
            else:
                stagnant = 0
            if stagnant >= 3:
                break
            if not await self.scroll_next_window(gentle=True):
                stagnant += 1
                if stagnant >= 3:
                    break
            await self.page.wait_for_timeout(400)
        await self.scroll_to_top()
        await self.page.wait_for_timeout(300)
        return [by_id[k] for k in sorted(by_id)]

    async def fill_all_segments(self, translated_segments: list[dict]) -> int:
        """Paste each translation into its target cell and confirm the row."""
        logger.info(f"Filling {len(translated_segments)} segments...")
        await self.scroll_to_top()
        await self.page.wait_for_timeout(500)
        filled = 0
        for segment in translated_segments:
            seq = int(segment["id"])
            if not await self.scroll_to_segment(seq):
                logger.warning(f"Could not scroll to segment {seq}.")
                ok = False
            else:
                ok = await self.fill_number(
                    seq,
                    segment["target"],
                    segment.get("source", ""),
                )
            if ok:
                filled += 1
            else:
                logger.warning(f"Could not fill segment {seq}.")
            
            if seq % 10 == 0:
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
            await self.page.wait_for_timeout(250)
            cell = target.locator(".te_textarea_container, textarea, .te_txt").first
            try:
                await cell.click(timeout=5000)
            except Exception:
                await target.click(timeout=5000)
            await self.page.wait_for_timeout(150)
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