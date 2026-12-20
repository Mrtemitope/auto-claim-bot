"""Regression tests for the scoring and QA virtual-grid bugs."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from bot.translator import qa_automation, scoring_job, scoring_progress


class _FakePage:
    async def wait_for_timeout(self, ms: int) -> None:
        return None


class _FakeProcessor:
    def __init__(self) -> None:
        self.returned = 0
        self.completed = 0

    async def return_to_jobs(self) -> None:
        self.returned += 1

    async def complete_current_job_and_return(self, key: str = "") -> bool:
        self.completed += 1
        return True


class _FakeScoring:
    def __init__(self, logged: set[int] | None = None) -> None:
        self._logged = logged or set()

    async def open_scoring_tab(self) -> bool:
        return True

    async def logged_error_segments(self) -> set[int]:
        return set(self._logged)

    async def read_context_note(self) -> str:
        return ""

    async def segment_has_errors(self) -> bool:
        return False

    async def add_error(self, issue_type: str, severity: str, note: str) -> bool:
        return True


class _FakeSegments:
    def __init__(
        self,
        windows: list[list[dict]],
        *,
        confirm_results: dict[int, bool] | None = None,
        focus_results: dict[int, list[bool]] | None = None,
        scroll_moved: list[bool] | None = None,
        at_bottom: bool = True,
        total: int | None = None,
    ) -> None:
        self.page = _FakePage()
        self._windows = list(windows)
        self._win_idx = 0
        self.confirm_results = confirm_results or {}
        self.focus_results = {k: list(v) for k, v in (focus_results or {}).items()}
        self._scroll_moved = list(scroll_moved) if scroll_moved is not None else [False] * 20
        self.scroll_calls = 0
        self.at_bottom_val = at_bottom
        self.total_val = total
        self.focused: list[int] = []

    async def visible_window(self) -> list[dict]:
        return list(self._windows[min(self._win_idx, len(self._windows) - 1)])

    async def scroll_next_window(self) -> bool:
        self.scroll_calls += 1
        if self._win_idx + 1 < len(self._windows):
            self._win_idx += 1
        return self._scroll_moved.pop(0) if self._scroll_moved else False

    async def is_at_bottom(self) -> bool:
        return self.at_bottom_val

    async def total_segments(self) -> int | None:
        return self.total_val

    async def row_state(self, seq: int) -> dict:
        return {}

    async def is_locked(self, seq: int) -> bool:
        return False

    async def focus_number(self, seq: int) -> bool:
        self.focused.append(seq)
        if seq in self.focus_results and self.focus_results[seq]:
            return self.focus_results[seq].pop(0)
        return True

    async def confirm_number(self, seq: int) -> bool:
        return self.confirm_results.get(seq, True)


class TestScoringJobFixes(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._progress_path = Path(self._tmp.name) / "scoring_progress.json"
        self._p_patch = patch.object(scoring_progress, "_PATH", self._progress_path)
        self._p_patch.start()

    def tearDown(self) -> None:
        self._p_patch.stop()
        self._tmp.cleanup()

    async def _run_job(self, segments: _FakeSegments, filename: str = "audit_test.xlf"):
        processor = _FakeProcessor()
        qa_mock = MagicMock()
        qa_mock.run_qa_and_fix_errors = AsyncMock(return_value=True)
        qa_mock.reignore_and_run_qa = AsyncMock(return_value=True)

        with (
            patch.object(scoring_job, "SegmentProcessor", return_value=segments),
            patch.object(scoring_job, "ScoringAutomation", return_value=_FakeScoring()),
            patch.object(scoring_job, "QAAutomation", return_value=qa_mock),
            patch.object(
                scoring_job.ai_engine,
                "score_segment",
                return_value={"errors": [], "corrected_target": ""},
            ),
        ):
            outcome = await scoring_job.work_scoring_job(
                segments.page,
                processor,
                {"label": filename, "key": filename},
            )
        return outcome, processor, qa_mock

    async def test_unconfirmed_segment_pins_cursor_and_skips_qa_complete(self) -> None:
        rows = [
            {"seq": 1, "source": "s1", "target": "t1"},
            {"seq": 2, "source": "s2", "target": "t2"},
            {"seq": 3, "source": "s3", "target": "t3"},
        ]
        segs = _FakeSegments([rows], confirm_results={2: False}, total=3)
        outcome, processor, qa_mock = await self._run_job(segs)

        self.assertEqual(outcome, "skipped")
        self.assertEqual(scoring_progress.next_segment("audit_test.xlf"), 2)
        self.assertEqual(scoring_progress.done_segments("audit_test.xlf"), {1, 3})
        qa_mock.run_qa_and_fix_errors.assert_not_awaited()
        self.assertEqual(processor.completed, 0)
        self.assertEqual(processor.returned, 1)

    async def test_stall_before_total_segments_does_not_complete_or_clear(self) -> None:
        rows = [{"seq": 1, "source": "s1", "target": "t1"}]
        segs = _FakeSegments([rows], at_bottom=True, total=50)
        outcome, processor, qa_mock = await self._run_job(segs)

        self.assertEqual(outcome, "skipped")
        self.assertEqual(scoring_progress.next_segment("audit_test.xlf"), 2)
        qa_mock.run_qa_and_fix_errors.assert_not_awaited()
        self.assertEqual(processor.completed, 0)

    async def test_stall_not_at_bottom_does_not_complete_or_clear(self) -> None:
        rows = [{"seq": 1, "source": "s1", "target": "t1"}]
        segs = _FakeSegments([rows], at_bottom=False, total=None)
        outcome, processor, qa_mock = await self._run_job(segs)

        self.assertEqual(outcome, "skipped")
        self.assertEqual(scoring_progress.next_segment("audit_test.xlf"), 2)
        qa_mock.run_qa_and_fix_errors.assert_not_awaited()
        self.assertEqual(processor.completed, 0)

    async def test_true_end_of_file_completes_and_clears(self) -> None:
        rows = [
            {"seq": 1, "source": "s1", "target": "t1"},
            {"seq": 2, "source": "s2", "target": "t2"},
        ]
        segs = _FakeSegments([rows], at_bottom=True, total=2)
        outcome, processor, qa_mock = await self._run_job(segs)

        self.assertEqual(outcome, "completed")
        self.assertEqual(scoring_progress.next_segment("audit_test.xlf"), 1)
        qa_mock.run_qa_and_fix_errors.assert_awaited_once()
        self.assertEqual(processor.completed, 1)

    async def test_not_loaded_breaks_batch_and_retries_before_later_rows(self) -> None:
        rows = [
            {"seq": 1, "source": "s1", "target": "t1"},
            {"seq": 2, "source": "s2", "target": "t2"},
        ]
        # focus_number is called once in _live_skip_reason and once in _score_one
        segs = _FakeSegments(
            [rows],
            focus_results={1: [False, False, True, True], 2: [True, True]},
            total=2,
        )
        outcome, processor, _ = await self._run_job(segs)

        self.assertEqual(outcome, "completed")
        self.assertEqual(processor.completed, 1)
        # Segment 1 must be focused (and resolved) before segment 2 is touched
        self.assertLess(segs.focused.index(1), segs.focused.index(2))
        self.assertEqual(segs.focused[:4], [1, 1, 1, 1])

    async def test_window_over_batch_size_does_not_scroll_until_pending_done(self) -> None:
        rows = [{"seq": i, "source": f"s{i}", "target": f"t{i}"} for i in range(1, 61)]
        segs = _FakeSegments([rows], total=60)
        scroll_at_51: list[int] = []
        orig_focus = segs.focus_number

        async def _track_focus(seq: int) -> bool:
            if seq == 51 and not scroll_at_51:
                scroll_at_51.append(segs.scroll_calls)
            return await orig_focus(seq)

        segs.focus_number = _track_focus  # type: ignore[method-assign]
        outcome, _, _ = await self._run_job(segs)

        self.assertEqual(outcome, "completed")
        self.assertEqual(scroll_at_51, [0])

    async def test_resume_does_not_skip_gap_in_done_segments(self) -> None:
        scoring_progress.mark_done("audit_test.xlf", 1)
        scoring_progress.mark_done("audit_test.xlf", 3, advance=False)
        self.assertEqual(scoring_progress.next_segment("audit_test.xlf"), 2)

        rows = [
            {"seq": 1, "source": "s1", "target": "t1"},
            {"seq": 2, "source": "s2", "target": "t2"},
            {"seq": 3, "source": "s3", "target": "t3"},
        ]
        segs = _FakeSegments([rows], total=3)
        outcome, _, _ = await self._run_job(segs)

        self.assertEqual(outcome, "completed")
        self.assertIn(2, segs.focused)
        self.assertNotIn(1, segs.focused)
        self.assertNotIn(3, segs.focused)


class TestQAAutomationFixes(unittest.IsolatedAsyncioTestCase):
    async def test_qa_uses_fill_number_and_does_not_ignore_failed_fill(self) -> None:
        page = _FakePage()
        qa = qa_automation.QAAutomation(page)
        qa.click_run_qa = AsyncMock(return_value=True)
        qa._wait_for_qa_rows = AsyncMock()
        qa.hide_ignored_errors = AsyncMock()
        qa.ignore_error = AsyncMock(return_value=True)
        qa._ask_model = AsyncMock(return_value="fixed target")
        qa.get_qa_errors = AsyncMock(
            return_value=[
                {
                    "index": 0,
                    "segment": 47,
                    "type": "Terminology",
                    "message": "missing = foo",
                    "source": "foo bar",
                    "target": "old target",
                }
            ]
        )
        qa.segments.fill_number = AsyncMock(return_value=False)
        qa.segments.fill_segment = AsyncMock(return_value=True)

        passed = await qa.run_qa_and_fix_errors(max_retries=1)

        self.assertFalse(passed)
        qa.segments.fill_number.assert_awaited_once_with(47, "fixed target", "foo bar")
        qa.segments.fill_segment.assert_not_awaited()
        qa.ignore_error.assert_not_awaited()

    async def test_qa_does_not_auto_ignore_unmounted_segment(self) -> None:
        page = _FakePage()
        qa = qa_automation.QAAutomation(page)
        qa.click_run_qa = AsyncMock(return_value=True)
        qa._wait_for_qa_rows = AsyncMock()
        qa.hide_ignored_errors = AsyncMock()
        qa.ignore_error = AsyncMock(return_value=True)
        qa._ask_model = AsyncMock(return_value="IGNORE")
        qa.get_qa_errors = AsyncMock(
            return_value=[
                {
                    "index": 0,
                    "segment": 99,
                    "type": "Terminology",
                    "message": "missing = foo",
                    "source": "",
                    "target": "",
                }
            ]
        )

        self.assertFalse(qa._is_false_positive({"message": "missing = foo", "source": ""}))
        passed = await qa.run_qa_and_fix_errors(max_retries=1)

        self.assertFalse(passed)
        qa.ignore_error.assert_not_awaited()
        qa._ask_model.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
