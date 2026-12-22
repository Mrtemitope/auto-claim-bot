"""Regression tests for authentication detection and worker commands."""

from __future__ import annotations

import asyncio
import json
import unittest
from pathlib import Path
from unittest.mock import patch

from aiohttp.test_utils import make_mocked_request

from bot import commands
from bot.claimer import _login_redirect_completed
from bot.control_server import refresh_post


class _FakePage:
    def __init__(self, *, redirect_url: str | None) -> None:
        self.url = "https://atms-prod.auth.us-west-2.amazoncognito.com/login"
        self.redirect_url = redirect_url

    async def wait_for_url(self, _predicate, timeout: int) -> None:
        if self.redirect_url is None:
            from playwright.async_api import TimeoutError as PlaywrightTimeout

            raise PlaywrightTimeout("timed out")
        self.url = self.redirect_url


class AuthAndCommandTests(unittest.TestCase):
    def test_login_redirect_must_leave_auth_host(self) -> None:
        success = _FakePage(redirect_url="https://portal.atms.a2z.com/offers")
        self.assertTrue(asyncio.run(_login_redirect_completed(success)))

        still_auth = _FakePage(redirect_url=None)
        self.assertFalse(asyncio.run(_login_redirect_completed(still_auth)))

    def test_refresh_command_is_written_and_consumed_once(self) -> None:
        command_path = Path("tests/.bot_command_test.json")
        command_path.unlink(missing_ok=True)
        try:
            with patch.object(commands, "COMMAND_FILE", command_path):
                queued = commands.request_portal_refresh()
                self.assertEqual(queued["command"], "refresh_portal")
                self.assertTrue(command_path.exists())
                self.assertEqual(
                    json.loads(command_path.read_text(encoding="utf-8"))["request_id"],
                    queued["request_id"],
                )

                consumed = commands.consume_command()
                self.assertEqual(consumed, queued)
                self.assertFalse(command_path.exists())
                self.assertIsNone(commands.consume_command())
        finally:
            command_path.unlink(missing_ok=True)

    def test_refresh_api_accepts_a_command(self) -> None:
        request = make_mocked_request("POST", "/api/refresh")
        with patch("bot.control_server.request_portal_refresh", return_value={
            "command": "refresh_portal",
            "request_id": "test-request",
            "requested_at": "2026-12-22T00:00:00+00:00",
        }):
            response = asyncio.run(refresh_post(request))
        self.assertEqual(response.status, 202)
        self.assertIn('"accepted": true', response.text)


if __name__ == "__main__":
    unittest.main()
