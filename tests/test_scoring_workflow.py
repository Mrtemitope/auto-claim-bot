"""Checks for the review-first scoring workflow."""

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from openpyxl import load_workbook

from bot.scoring.editor import Editor, EditorError
from bot.scoring.model import Finding, LoggedError, Proposal, Segment, Snapshot, Term
from bot.scoring.recover import load_originals, outdated_originals, resolve_original
from bot.scoring.scorer import check_name_consistency, confirmed_corrections, load_feedback, locked_examples, draft, to_proposal
from bot.scoring.sheet import read_sheet, write_sheet
from bot.scoring.store import JobStore
from bot.scoring.taxonomy import citations, detect_profile
from bot.scoring.validate import build_comment, check_proposal, check_repeats, review_flags
from bot.scoring.workflow import _left_by_bot, apply_all, apply_one, take_snapshot

WHY = "The target says dog instead of cat, which misleads the reader."


def seg(n=1, **kw):
    base = dict(seq=n, source="猫がいます", current="有狗", original="有狗", inspected=True)
    return Segment(**{**base, **kw})


def finding(**kw):
    return Finding(**{**dict(issue_type="Mistranslation", severity="Major", span="猫", why=WHY, fix="猫", wrong="狗"), **kw})


def prop(n=1, **kw):
    return Proposal(n, [finding(**kw)], "有猫")


def snap(*segs):
    return Snapshot("123", total=len(segs), created="t0", complete=True, segments=list(segs))


class StoreCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = JobStore("123", Path(tmp.name))


class Rules(unittest.TestCase):
    def test_comment_format(self):
        self.assertEqual(build_comment(finding()), f'Span: "猫" | Why: {WHY} | Fix: 猫')
        c = build_comment(finding(repeat_of=4, hallucination=True, rule="ZH-4.3"))
        self.assertTrue(c.startswith('Repeated error - Span: "猫" | Why: As in segment 4: Hallucination.'))
        self.assertIn("(zh-CN Appendix 4.3 Punctuation)", c)

    def test_hard_rules(self):
        self.assertEqual(check_proposal(prop(), seg()), [])
        self.assertTrue(check_proposal(prop(), seg(locked=True)))
        self.assertTrue(check_proposal(prop(severity="None"), seg()))
        self.assertTrue(check_proposal(prop(span="犬"), seg()))
        self.assertTrue(check_proposal(Proposal(1, [finding(fix="狗")], "有狗"), seg()))
        self.assertTrue(check_proposal(Proposal(1, [], "有猫"), seg()))
        self.assertTrue(check_proposal(Proposal(1, [finding(fix="ねこ")], "有ねこ"), seg()))
        self.assertTrue(check_proposal(prop(issue_type="Inconsistent with termbase", severity="Minor"), seg()))
        tb = seg(terms=[Term("猫", "猫", "TB*")])
        self.assertEqual(check_proposal(prop(issue_type="Inconsistent with termbase", severity="Minor"), tb), [])
        self.assertTrue(check_proposal(prop(issue_type="Unidiomatic style"), seg(), "LMTPE"))

    def test_repeats_must_match(self):
        self.assertEqual(check_repeats([prop(1), prop(2, repeat_of=1)]), [])
        self.assertTrue(check_repeats([prop(1), prop(2, repeat_of=1, severity="Minor")]))

    def test_resume_only_from_bot_states(self):
        e = {"issue_type": "Grammar", "severity": "Minor", "note": "n"}
        start = {"target": "a", "errors": [], "want_target": "b", "want_errors": [e]}
        self.assertTrue(_left_by_bot(start, "b", [LoggedError(**e)]))
        self.assertFalse(_left_by_bot(start, "edited", []))

    def test_guides(self):
        self.assertIn("LV-3", citations())
        self.assertEqual(detect_profile(["Strings Core Style Guide"]), "FMTPE")

    def test_recover_original(self):
        tm = {"source": "猫がいます", "target": "有猫", "score": 101, "name": "LLM Output TM - x"}
        err = [LoggedError("Mistranslation", "Major")]
        s = seg(current="有猫", previous="有狗", tm_matches=[tm], errors=err)  # the TM took the edit
        resolve_original(s)
        self.assertEqual((s.original, s.origin, s.origin_warning), ("有狗", "scoring panel (Previous)", ""))
        s.previous = "有 猫"
        resolve_original(s)
        self.assertEqual(s.original, "有 猫")
        s.previous = "有猫 "
        resolve_original(s)
        self.assertEqual(s.original, "有猫")
        s.previous = None
        resolve_original(s)
        self.assertTrue(s.origin_warning)
        stale = seg(current="有猫", previous="有狗", original="有猫", origin="unchanged (matches LLM Output TM)")
        self.assertEqual(outdated_originals(snap(stale, s)), [1])


class FakeModel:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    async def ask(self, system, user):
        self.calls.append(system)
        if "\"links\"" in system:
            return {"links": []}
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


GOOD = {"errors": [{"issue_type": "mistranslation", "severity": "major", "span": "猫", "wrong": "狗",
                    "why": WHY, "fix": "猫"}], "revised_target": "有猫"}
BAD = {"errors": [{**GOOD["errors"][0], "severity": "None"}], "revised_target": "有猫"}


class Drafting(StoreCase):
    def test_retry_second_pass_and_repeats(self):
        first, second = FakeModel([BAD, GOOD]), FakeModel([GOOD])
        out = asyncio.run(draft(self.store, snap(seg(1), seg(2), seg(3, locked=True)), first, second))
        self.assertEqual([p.seq for p in out], [1, 2])
        self.assertEqual(len(first.calls), 3)
        self.assertEqual(len(second.calls), 2)
        self.assertEqual(out[1].findings[0].repeat_of, 1)

    def test_invalid_output_is_flagged(self):
        out = asyncio.run(draft(self.store, snap(seg()), FakeModel([BAD])))
        self.assertEqual(out[0].findings, [])
        self.assertTrue(out[0].flags[0].startswith("NOT SCORED"))

    def test_client_cleared_segment_keeps_original(self):
        s = seg(9, source="マルキョウ", current="丸京", original="マルキョウ")
        model = FakeModel([GOOD])
        with patch("bot.scoring.scorer.load_feedback", return_value={"9": {"note": "restore", "expect": "none"}}):
            out = asyncio.run(draft(self.store, snap(s), model))
        self.assertEqual((out[0].findings, out[0].revised, model.calls), ([], "マルキョウ", []))
        self.assertEqual(out[0].client_note, "restore")

    def test_name_and_termbase_checks(self):
        s = seg(source="守屋よしの×松永あかりです", original="是守屋よしの×松永あかり")
        f = finding(span="守屋よしの×松永あかり", wrong="守屋よしの×松永あかり", fix="守屋佳乃×松永明里", severity="Minor")
        p = Proposal(1, [f], "是" + f.fix)
        self.assertIn("without an Untranslated", review_flags(p, s)[0])
        f.issue_type = "Untranslated"
        self.assertIn("several elements", review_flags(p, s)[0])
        a = prop(1, issue_type="Untranslated", span="よしの", fix="佳乃")
        b = prop(2, issue_type="Untranslated", span="よしの", fix="吉野")
        check_name_consistency([a, b])
        self.assertEqual(a.flags, [])
        self.assertIn("segment 1", b.flags[0])
        tb = {"errors": [{**GOOD["errors"][0], "issue_type": "Inconsistent with termbase"}], "revised_target": "有猫"}
        self.assertEqual(to_proposal(1, seg(), tb).findings[0].rule, "LV-6.1")
        tb = {"errors": [{**GOOD["errors"][0], "why": "Wrong per CORE-4.2 here."}], "revised_target": "有猫"}
        f = to_proposal(1, seg(), tb).findings[0]
        self.assertEqual(f.rule, "CORE-4.2")
        self.assertNotIn("CORE-4.2", f.why)
        ref = seg(4, source="## クーポンコード：A", current="## 促销优惠码：A", locked=True)
        self.assertEqual(len(locked_examples(seg(source="クーポンコード：B"), [ref, seg(5, locked=True)])), 1)

    def test_prepared_client_answers(self):
        fb = {k: v for k, v in load_feedback("201382093").items() if "prepared" in v}
        self.assertEqual(len(fb), 7)
        segs = [seg(int(k), source=v["prepared"]["errors"][0]["span"], original=v["prepared"]["original"])
                for k, v in fb.items()]
        later = seg(1116, source="マイナンバーカード", original="My Number卡")
        self.assertEqual(confirmed_corrections(later, fb)[0]["fix"], "个人号码卡")
        answer = {"errors": [{"issue_type": "Untranslated", "severity": "Minor", "span": "マイナンバーカード",
                              "wrong": "My Number卡", "why": WHY, "fix": "个人编号卡"}], "revised_target": "个人编号卡"}
        model = FakeModel([answer])
        with patch("bot.scoring.scorer.load_feedback", return_value=fb):
            out = asyncio.run(draft(self.store, snap(*segs, later), model))
        self.assertEqual(len(model.calls), 2)
        self.assertEqual(check_repeats(out), [])
        by = {p.seq: p for p in out}
        for p in out:
            self.assertEqual(p.flags, [], p.seq)
        self.assertEqual((by[1116].revised, by[1116].findings[0].repeat_of), ("个人号码卡", 1111))
        self.assertIn("hallucination", build_comment(by[853].findings[0]))

    def test_client_expectation_is_retried(self):
        model = FakeModel([{"errors": []}, GOOD])
        with patch("bot.scoring.scorer.load_feedback", return_value={"1": {"note": "x", "expect": "error"}}):
            out = asyncio.run(draft(self.store, snap(seg()), model))
        self.assertEqual(len(out[0].findings), 1)

    def test_disagreement_is_flagged(self):
        out = asyncio.run(draft(self.store, snap(seg()), FakeModel([GOOD]), FakeModel([{"errors": []}])))
        self.assertIn("disagreed", out[0].flags[0])


class Sheet(StoreCase):
    def edit(self, **cells):
        wb = load_workbook(self.store.sheet_path)
        ws = wb["Review"]
        head = [c.value for c in ws[1]]
        for k, v in cells.items():
            ws.cell(2, head.index(k) + 1).value = v
        wb.save(self.store.sheet_path)

    def test_round_trip(self):
        s, d = snap(seg()), [prop()]
        write_sheet(self.store.sheet_path, s, d)
        self.assertEqual(read_sheet(self.store.sheet_path, s, d)[0], [])
        self.assertEqual(len(read_sheet(self.store.sheet_path, s, d, True)[0]), 1)
        self.edit(Decision="approve")
        ok, problems, _ = read_sheet(self.store.sheet_path, s, d)
        self.assertEqual((ok, problems), (d, []))
        self.edit(Severity="None")
        ok, problems, _ = read_sheet(self.store.sheet_path, s, d)
        self.assertEqual(ok, [])
        self.assertTrue(problems)

    def test_repeat_needs_accepted_first_error(self):
        s, d = snap(seg(1), seg(2)), [prop(1), prop(2, repeat_of=1)]
        d[0].flags = ["look"]
        write_sheet(self.store.sheet_path, s, d)
        self.assertTrue(read_sheet(self.store.sheet_path, s, d, True)[1])
        self.edit(Decision="approve")
        self.assertEqual(read_sheet(self.store.sheet_path, s, d, True)[1], [])

    def test_originals_file(self):
        s = snap(seg())
        f = Path(self.store.dir.parent) / "o.csv"
        f.write_text("Segment #,Source,Target\n1,猫がいます,有鸟\n", encoding="utf-8")
        self.assertEqual(load_originals(f, s), 1)
        self.assertEqual(s.segments[0].original, "有鸟")


def row(n, **kw):
    return {"n": n, "src": f"猫{n}", "orig": f"狗{n}", "tgt": f"狗{n}", "ok": True, "errs": [], **kw}


OLD = {"t": "Addition", "s": "Critical", "note": "old note"}
ROWS = [row(1, locked=True), row(2, locked=True, errs=[OLD]), row(3, tgt="坏3", errs=[OLD], tb=["猫", "猫"], note="be brief"),
        row(4, rep="repetition"), row(5), row(6)]


class Browser(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from playwright.async_api import async_playwright
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = JobStore("123", Path(tmp.name))
        self.pw = await async_playwright().start()
        try:
            self.browser = await self.pw.chromium.launch(executable_path=os.getenv("TEST_CHROME") or None)
        except Exception as exc:
            await self.pw.stop()
            self.skipTest(f"no browser: {exc}")
        await self.open(ROWS)

    async def open(self, rows, **mode):
        page = await self.browser.new_page()
        html = (Path(__file__).parent / "mock_editor.html").read_text(encoding="utf-8")
        html = html.replace("<script>", f"<script>window.SEGMENTS={json.dumps(rows)};window.MODE={json.dumps(mode)};</script><script>")
        await page.route("**/*", lambda r: r.fulfill(content_type="text/html", body=html) if "/job/" in r.request.url else r.abort())
        await page.goto("https://editor.test/job/123")
        self.page, self.ed = page, Editor(page, settle_ms=10, wait_ms=3000)

    async def asyncTearDown(self):
        await self.browser.close()
        await self.pw.stop()

    async def test_snapshot_apply_verify(self):
        s = await take_snapshot(self.ed, self.store)
        self.assertTrue(s.complete, s.warnings)
        self.assertEqual(s.warnings, [])
        self.assertEqual(await self.page.evaluate("writes"), 0)
        by = s.by_seq()
        self.assertFalse(by[1].inspected)
        self.assertEqual(by[2].errors, [LoggedError("Addition", "Critical", "old note")])
        self.assertEqual((by[3].original, by[3].current, by[3].context), ("狗3", "坏3", "Note: be brief"))
        self.assertEqual(by[3].terms[0].priority, "TB*")

        await self.page.evaluate("""document.getElementById('notification-center').innerHTML =
            '<div class="alert alert-error"><span class="message">Something failed.</span></div>'""")
        props = [Proposal(2, [], "狗2"), prop(3, wrong="狗"), prop(4, repeat_of=3)]
        props[1].revised, props[2].revised = "猫3", "猫4"
        res = await apply_all(self.ed, self.store, s, props)
        self.assertEqual(res["applied"], [2, 3, 4], res)
        live = await self.page.evaluate("SEGMENTS")
        self.assertEqual(live[1]["errs"], [])
        self.assertEqual(live[2]["tgt"], "猫3")
        self.assertTrue(live[3]["errs"][0]["note"].startswith("Repeated error"))
        self.assertEqual(live[3]["rep"], "repetition_exception")
        self.assertEqual((await apply_all(self.ed, self.store, s, props))["already applied"], [2, 3, 4])

        await self.page.evaluate("SEGMENTS[4].tgt='手动'")
        with self.assertRaises(EditorError):
            await apply_one(self.ed, self.store, by[5], prop(5))


    async def test_scrolls_to_distant_segments(self):
        await self.open([row(n) for n in range(1, 201)], scroll=True)
        self.assertEqual((await self.ed.focus(150))["current"], "狗150")
        self.assertIsNone(await self.page.evaluate("window.jumped || null"))

    async def test_waits_for_rows_that_load_slowly(self):
        await self.open([row(n) for n in range(1, 201)], scroll=True, slow=True)
        self.ed.load_ms = 800
        self.assertEqual((await self.ed.focus(150))["current"], "狗150")
        self.assertIsNone(await self.page.evaluate("window.jumped || null"))

    async def test_scrolls_past_empty_edge_rows(self):
        await self.open([row(n) for n in range(1, 201)], scroll=True, edges=True)
        self.assertEqual((await self.ed.reveal(140))["current"], "狗140")
        self.assertIsNone(await self.page.evaluate("window.jumped || null"))

    async def test_dropped_save_is_written_again(self):
        await self.open([row(1, tgt="坏1"), row(2)], persist=True, drop=True)
        s = snap(seg(1, source="猫1", current="坏1", original="狗1"))
        res = await apply_all(self.ed, self.store, s, [Proposal(1, [], "狗1")])
        self.assertEqual(res["applied"], [1], res)
        self.assertEqual((await self.page.evaluate("SEGMENTS"))[0]["tgt"], "狗1")
        # A later run also rewrites a change the server lost.
        await self.page.evaluate("SEGMENTS[0].tgt='坏1'; go(1)")
        self.assertEqual(await apply_one(self.ed, self.store, s.segments[0], Proposal(1, [], "狗1")), "applied")


class MainLoop(unittest.IsolatedAsyncioTestCase):
    async def test_scoring_job_never_reaches_mtpe(self):
        from bot import main
        page, proc = MagicMock(url="https://x/job/9"), MagicMock(return_to_jobs=AsyncMock())
        with patch.object(main, "detect_editor_kind", AsyncMock(return_value="mtpe")), \
                patch.object(main, "_work_mtpe_job", AsyncMock()) as mtpe:
            out = await main._work_open_job(page, proc, {"label": "audit_x.xlf", "kind": "mtpe"})
        self.assertEqual(out, "skipped")
        mtpe.assert_not_awaited()
