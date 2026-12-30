"""Regression tests for the QA virtual-grid bugs."""

from __future__ import annotations

import unittest
from unittest.mock import AsyncMock

from bot.translator import qa_automation


class _FakePage:
    async def wait_for_timeout(self, ms: int) -> None:
        return None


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
