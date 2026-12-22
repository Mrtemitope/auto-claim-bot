"""Streamlit interaction tests for the control panel."""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from streamlit.testing.v1 import AppTest


class ControlUITests(unittest.TestCase):
    def test_portal_refresh_button_calls_control_api(self) -> None:
        status = {
            "mode": "claiming",
            "claimed_words": 100,
            "word_limit": 20000,
            "bot_running": True,
            "state": "claiming",
            "updated_at": "2026-12-22T16:00:00+00:00",
            "recent_logs": [],
        }
        get_response = Mock()
        get_response.raise_for_status.return_value = None
        get_response.json.return_value = status
        post_response = Mock(status_code=202)
        post_response.json.return_value = {"accepted": True, "request_id": "test-id"}

        app_path = Path(__file__).resolve().parents[1] / "control_ui" / "app.py"
        with patch("requests.get", return_value=get_response), patch(
            "requests.post", return_value=post_response
        ) as post:
            app = AppTest.from_file(str(app_path)).run()
            self.assertFalse(app.exception)

            app.button(key="refresh_portal").click().run()

        self.assertFalse(app.exception)
        post.assert_called_once()
        self.assertTrue(post.call_args.args[0].endswith("/api/refresh"))
        self.assertTrue(any("Portal refresh queued" in element.value for element in app.success))
