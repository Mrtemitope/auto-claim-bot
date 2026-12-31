"""Drive the ATMS Web Editor for scoring. Every action is checked by segment number."""

from __future__ import annotations

import re

from loguru import logger

from .. import config
from .model import LoggedError, Term
from .recover import squash
from .taxonomy import GUIDES, canonical_type

_DOM = (GUIDES.parent / "dom.js").read_text(encoding="utf-8")


class EditorError(Exception):
    pass


def same_text(a: str | None, b: str | None) -> bool:
    return squash(a) == squash(b)


def _subseq(small: str, big: str) -> bool:
    it = iter(big)
    return all(c in it for c in small)


def is_diff(shown: str, prev: str, cur: str) -> bool:
    """True when `shown` interleaves the previous and current text."""
    shown, prev, cur = squash(shown), squash(prev), squash(cur)
    return (max(len(prev), len(cur)) < len(shown) <= len(prev) + len(cur)
            and _subseq(prev, shown) and _subseq(cur, shown))


class Editor:
    def __init__(self, page, settle_ms: int = 700, wait_ms: int = 10000):
        self.page = page
        self.settle = settle_ms
        self.wait = wait_ms
        self._cat_hidden_ok: bool | None = None
        self._seen_warning = ""
        self.save_warnings: set[int] = set()
        self.load_ms = config.SCORING_LOAD_WAIT_MS if settle_ms >= 500 else settle_ms * 20

    async def js(self, fn: str, arg=None):
        return await self.page.evaluate(f"(arg) => {{ const d = {_DOM}; return d.{fn}(arg); }}", arg)

    async def pause(self, ms: int) -> None:
        await self.page.wait_for_timeout(ms)

    async def until(self, probe, timeout: int | None = None):
        waited, limit = 0, self.wait if timeout is None else timeout
        while True:
            got = await probe()
            if got or waited >= limit:
                return got
            await self.pause(150)
            waited += 150

    async def check_session(self) -> None:
        # The editor's "Saving segments ... failed" banner shows up even when edits are kept.
        msg = await self.js("failure")
        for group in re.findall(r"Saving segments? ([#\d,\s]+)", msg or ""):
            self.save_warnings |= {int(n) for n in re.findall(r"\d+", group)}
        if msg and msg != self._seen_warning:
            self._seen_warning = msg
            logger.warning(f"Ignoring editor warning: {msg}")

    # ---------- navigation ----------
    async def meta(self) -> dict:
        return await self.js("meta")

    async def rows(self) -> list[dict]:
        return await self.js("rows")

    async def row(self, seq: int) -> dict | None:
        return await self.js("row", seq)

    async def _loaded(self, seq: int):
        r = await self.row(seq)
        return r if r and r["loaded"] else None

    async def _active(self, seq: int):
        r = await self._loaded(seq)
        return r if r and r["active"] else None

    async def jump(self, seq: int) -> bool:
        box = self.page.locator("#go-to-segment-number-input")
        if not await box.is_visible():
            await self.js("command", "a.cmd-go-to-segment")
            await self.pause(200)
        if not await box.is_visible():
            await self.page.keyboard.press("Control+G")
            await self.pause(200)
        if not await box.is_visible():
            return False
        await box.fill(str(seq))
        await box.press("Enter")
        return True

    async def _screen_ready(self):
        v = await self.js("scroll", {"seq": 0, "move": False})
        return v if v and not v["pending"] else None

    async def _wait_screen(self, seq: int) -> dict | None:
        """Stay on this screen until its rows mount, or the wait runs out."""
        v = await self.js("scroll", {"seq": seq, "move": False})
        if not v or not v["pending"]:
            return v
        ready = await self.until(self._screen_ready, self.load_ms)
        if ready:
            return ready
        # The editor sometimes drops a fetch. A small nudge asks for the rows again.
        logger.info(f"Waiting for segments {v['first']}-{v['last']} to load")
        back = max(1, v["first"] - 1) if v["first"] > 1 else v["last"] + 1
        await self.js("scroll", {"seq": back, "move": True})
        await self.pause(self.settle)
        # Scroll back to the screen that was loading, not onward to the distant target.
        anchor = v["first"] if seq >= v["first"] else v["last"]
        await self.js("scroll", {"seq": anchor, "move": True})
        return await self.until(self._screen_ready, self.load_ms * 2) or await self.js("scroll", {"seq": seq, "move": False})

    async def _scroll_to(self, seq: int) -> dict | None:
        """Move through the grid a short step at a time, and wait for each screen to load."""
        look = lambda move=False: self.js("scroll", {"seq": seq, "move": move})

        v = await look()
        if not v:
            return None
        if abs(seq - v["first"]) > 30:
            logger.info(f"Scrolling from segment {v['first']} to {seq}...")
        stalls = 0
        for n in range(1, 4000):
            r = await self._loaded(seq)
            if r:
                return r
            v = await self._wait_screen(seq) or v
            r = await self._loaded(seq)
            if r:
                return r
            if v and v.get("pending"):
                stalls += 1
                if stalls > 4:
                    return None
                continue
            if v and v["first"] <= seq <= v["last"]:
                r = await self.until(lambda: self._loaded(seq), self.load_ms * 4)
                if r:
                    return r
                stalls += 1
                if stalls >= 3:
                    return None
                await self.js("scroll", {"seq": max(1, seq - 2), "move": True})
                await self.pause(self.settle)
                continue
            before = (v or {}).get("first")
            v = await look(True)
            if not v:
                return None
            if not v["moved"] and v["first"] == before:
                stalls += 1
                if stalls > 4:
                    return None
                await self.pause(self.load_ms)
                continue
            stalls = 0
            if n % 15 == 0:
                logger.info(f"Scrolling to segment {seq} (now at {v['first']})")
        return None

    async def reveal(self, seq: int) -> dict:
        r = await self._loaded(seq)
        if r:
            return r
        r = await self._scroll_to(seq)
        if r:
            await self.pause(self.settle)
            return await self._loaded(seq) or r
        # Go to Segment can land on the row before the editor has filled it in.
        if await self.jump(seq):
            await self.pause(max(self.settle, self.load_ms))
            r = await self.until(lambda: self._loaded(seq), self.load_ms * 4)
            if r:
                return r
            r = await self._scroll_to(seq)
            if r:
                return r
        raise EditorError(f"segment {seq} did not load")

    async def reload(self) -> None:
        accept = lambda d: d.accept()
        self.page.on("dialog", accept)
        try:
            await self.page.reload(wait_until="domcontentloaded", timeout=45000)
        finally:
            self.page.remove_listener("dialog", accept)
        if not await self.until(lambda: self.js("ready"), 45000):
            raise EditorError("the editor did not come back after reloading")
        self._seen_warning = ""

    async def focus(self, seq: int, cell: str = "twe_source") -> dict:
        await self.reveal(seq)
        for target in (cell, "twe_target"):
            loc = self.page.locator(f'tr.twe_segment[display-position="{seq}"] td.{target}')
            await loc.scroll_into_view_if_needed(timeout=self.wait)
            inner = loc.locator(".te_textarea_container")
            try:
                await (inner.first if await inner.count() else loc).click(timeout=4000)
            except Exception:
                await loc.click(timeout=self.wait, force=True)
            r = await self.until(lambda: self._active(seq), 3000)
            if r:
                return r
        raise EditorError(f"could not select segment {seq}")

    async def tab(self, name: str) -> None:
        sel = {"cat": "#cat-panel-tab", "scoring": "#scoring-panel-tab"}[name]
        loc = self.page.locator(sel)
        if not await loc.count():
            raise EditorError(f"{name} tab not found")
        pane = {"cat": "#cat-panel.active", "scoring": "#scoring-container-tab.active"}[name]
        if await self.page.locator(pane).count():
            return
        await loc.click(timeout=self.wait)
        await self.pause(150)

    async def view(self, name: str) -> None:
        await self.tab("scoring")
        btn = self.page.locator("#scoring-container button").filter(has_text=re.compile(rf"^\s*{name}\s*$", re.I)).first
        try:
            await btn.wait_for(state="visible", timeout=self.wait)
        except Exception as exc:
            raise EditorError(f"Scoring '{name}' view not found") from exc
        if await btn.is_enabled():
            await btn.click()
            await self.pause(300)

    # ---------- reading ----------
    async def job_log(self) -> dict:
        await self.view("Job")
        await self.pause(self.settle * 2)
        log = await self.js("jobView")
        seqs = set(log["seqs"])
        for _ in range(200):
            if not await self.js("scrollLog"):
                break
            await self.pause(200)
            seqs |= set((await self.js("jobView"))["seqs"])
        log["seqs"] = sorted(seqs)
        if log["total"] is None and log["empty"] and not seqs:
            log["total"] = 0
        return log

    async def read_scoring(self, seq: int) -> dict:
        """Read the Segment view once it shows this row."""
        await self.view("Segment")
        row = await self._active(seq)
        if not row:
            raise EditorError(f"segment {seq} lost focus")
        want = row["current"]
        await self.pause(self.settle)

        async def probe():
            s = await self.js("scoring")
            if not s or not s["ready"]:
                return None
            if s["current"] is None or row["has_tags"] or same_text(s["current"], want):
                return s
            if s["previous"] and not same_text(s["previous"], want) and is_diff(s["raw_current"], s["previous"], want):
                return s
            return None

        s = await self.until(probe)
        if s and row["flagged"] and not s["errors"]:
            async def loaded():
                again = await probe()
                return again if again and (again["errors"] or again["unparsed"]) else None
            s = await self.until(loaded, 3000) or s
        if not s:
            raise EditorError(f"Scoring panel did not show segment {seq}")
        # Wait for two identical reads so late-loading cards are included.
        for _ in range(5):
            await self.pause(max(100, self.settle // 2))
            again = await self.js("scoring")
            if again == s:
                break
            s = again
        if s["unparsed"]:
            raise EditorError(f"could not read the error cards on segment {seq}")
        return s

    async def read_cat(self, seq: int, source: str, before: list[dict]) -> list[dict]:
        src = squash(source)

        def belongs(recs):
            for r in recs:
                t = squash(r["source"])
                if r["type"] == "tb" and t and t not in src:
                    return False
                if r["type"] == "tm" and _score(r) >= 100 and t != src:
                    return False
            return True

        async def fresh():
            recs = await self.js("cat")
            return recs if recs and recs != before and belongs(recs) else None

        if self._cat_hidden_ok is not False:
            recs = await self.until(fresh, 2500 if self._cat_hidden_ok is None else 1500)
            if recs:
                self._cat_hidden_ok = True
                await self.pause(200)
                return await self.js("cat")
            if self._cat_hidden_ok:
                recs = await self.js("cat")
                return recs if belongs(recs) else []
        await self.tab("cat")
        recs = await self.until(fresh, 3000)
        if recs and self._cat_hidden_ok is None:
            self._cat_hidden_ok = False
            logger.info("CAT results only load on the CAT tab; switching tabs per segment")
        await self.pause(200)
        recs = await self.js("cat")
        return recs if belongs(recs) else []

    async def read_context(self) -> str:
        pairs = await self.js("context")
        return "\n".join(f"{k}: {v}" for k, v in pairs if k.lower() != "key")

    # ---------- writing ----------
    async def disable_propagation(self, seq: int) -> bool:
        r = await self.focus(seq)
        if not r["repetition"] or re.search(r"exception|disabled|inactive", r["repetition_state"], re.I):
            return True
        async def changed():
            await self.pause(500)
            await self._confirm_dialog()
            after = await self.row(seq)
            return bool(after) and after["repetition_state"] != r["repetition_state"]

        img = self.page.locator(f'tr.twe_segment[display-position="{seq}"] td.twe_repetition_icon img')
        if await img.count():
            await img.first.click(timeout=self.wait)
            if await changed():
                return True
        await self.focus(seq, "twe_target")
        return bool(await self.js("command", "a.cmd-repetition-exception")) and await changed()

    async def write_target(self, seq: int, source: str, text: str) -> None:
        r = await self.focus(seq, "twe_target")
        if r["locked"]:
            raise EditorError(f"segment {seq} is locked")
        if r["source"] != source:
            raise EditorError(f"segment {seq} source changed")
        if r["has_tags"]:
            raise EditorError(f"segment {seq} has inline tags")
        if r["current"] == text:
            return
        await self.pause(200)
        if not await self.until(lambda: self._cursor_in(seq), 3000):
            raise EditorError(f"cursor is not in the target of segment {seq}")
        await self.page.keyboard.press("Control+A")
        await self.pause(80)
        await self.page.keyboard.press("Backspace")
        await self.pause(80)
        if text:
            await self.page.keyboard.insert_text(text)

        async def written():
            now = await self.row(seq)
            return now and now["current"] == text
        if not await self.until(written, 3000):
            now = await self.row(seq)
            raise EditorError(f"segment {seq}: target did not take the text (got {now and now['current']!r})")
        await self.pause(self.settle)
        await self.check_session()

    async def _cursor_in(self, seq: int) -> bool:
        # The editor keeps its keyboard input inside .te_cursor of the focused cell.
        return await self.page.evaluate(
            """(seq) => { const a = document.activeElement; if (!a) return false;
               const row = a.closest('tr.twe_segment');
               return !!row && row.getAttribute('display-position') == String(seq) && !!a.closest('td.twe_target'); }""", seq)

    async def confirm(self, seq: int) -> None:
        r = await self.reveal(seq)
        if r["confirmed"]:
            return
        await self.focus(seq, "twe_target")

        async def done():
            now = await self.row(seq)
            return now and now["confirmed"]
        if await self._cursor_in(seq):
            await self.page.keyboard.press("Control+Enter")
        if not await self.until(done, 3000):
            await self.focus(seq, "twe_target")
            await self.js("command", "a.cmd-confirm")
            if not await self.until(done, 5000):
                raise EditorError(f"segment {seq} was not confirmed")
        await self.pause(self.settle * 2)
        await self.check_session()

    async def _confirm_dialog(self) -> None:
        for sel in ("#action-confirmation-modal #confirmation-confirm-button",
                    '[role="dialog"] button, [role="alertdialog"] button'):
            btns = self.page.locator(sel)
            for i in range(await btns.count()):
                b = btns.nth(i)
                if await b.is_visible() and (sel.startswith("#") or re.fullmatch(
                        r"\s*(yes|delete|remove|confirm|ok)\s*", await b.inner_text(), re.I)):
                    await b.click()
                    await self.pause(300)
                    return

    async def _count_is(self, n: int):
        s = await self.js("scoring")
        return s if s and len(s["errors"]) == n else None

    async def clear_errors(self, seq: int) -> None:
        s = await self.read_scoring(seq)
        n = len(s["errors"])
        while n:
            if not s["errors"][0]["deletable"]:
                raise EditorError(f"segment {seq}: no delete control found on the error card")
            await self.page.locator('[data-bot-del="0"]').click(timeout=self.wait)
            await self.pause(300)
            await self._confirm_dialog()
            s = await self.until(lambda: self._count_is(n - 1), 6000)
            if not s:
                raise EditorError(f"segment {seq}: deleting an error failed")
            n -= 1

    async def _choose(self, label: str) -> None:
        search = self.page.locator('input[placeholder*="typing" i]:visible')
        await self.pause(300)
        if await search.count():
            await search.first.fill(label)
            await self.pause(300)
        if not await self.until(lambda: self.js("markChoice", label), 5000):
            await self.page.keyboard.press("Escape")
            raise EditorError(f"menu entry '{label}' not found")
        await self.page.locator("[data-bot-choice]").click(timeout=self.wait)
        await self.pause(300)

    async def add_error(self, seq: int, err: LoggedError) -> None:
        s = await self.read_scoring(seq)
        n = len(s["errors"])
        panel = self.page.locator("#scoring-container")
        await panel.locator("button", has_text=re.compile(r"add\s*error", re.I)).first.click(timeout=self.wait)
        await self._choose(err.issue_type)
        await self._choose(err.severity)
        box = self.page.locator('[placeholder*="type a note" i]:visible, #scoring-container textarea:visible, '
                                '#scoring-container [data-testid="issues"] input:visible').first
        try:
            await box.wait_for(state="visible", timeout=3000)
        except Exception:
            await panel.get_by_text(re.compile(r"^\s*add (a )?(note|comment)\s*$", re.I)).last.click(timeout=self.wait)
            await box.wait_for(state="visible", timeout=self.wait)
        await box.fill(err.note)
        await self.pause(150)
        save = self.page.locator("button:visible").filter(has_text=re.compile(r"^\s*save\s*$", re.I))
        scoped = panel.locator("button:visible").filter(has_text=re.compile(r"^\s*save\s*$", re.I))
        await (scoped if await scoped.count() else save).first.click(timeout=self.wait)

        async def saved():
            got = await self._count_is(n + 1)
            return got if got and any(squash(err.note) in squash(e["note"]) for e in got["errors"]) else None
        if not await self.until(saved, 8000):
            raise EditorError(f"segment {seq}: the new error or its note did not appear")


def _score(r: dict) -> float:
    try:
        return round(float(r["score"]) * 100)
    except ValueError:
        return 0


def split_cat(recs: list[dict]) -> tuple[list[Term], list[dict]]:
    terms, tms = [], []
    for r in recs:
        if r["type"] == "tb":
            terms.append(Term(r["source"], r["target"], r["badge"] or r["score"], r["forbidden"],
                              r["details"], r["meta"].get("TB Name", "")))
        elif r["type"] == "tm" and _score(r) >= 100:
            tms.append({"source": r["source"], "target": r["target"], "score": _score(r),
                        "name": r["meta"].get("TM Name", ""), "created": r["meta"].get("Created", "")})
    return terms, tms


def to_errors(s: dict) -> list[LoggedError]:
    return [LoggedError(canonical_type(e["issue_type"]) or e["issue_type"], e["severity"], e["note"]) for e in s["errors"]]
