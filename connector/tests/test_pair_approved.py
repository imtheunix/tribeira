"""pair --approved takes the desktop app's code on stdin and never starts one.

The app starts and approves the login itself, so this path must not call
/api/device/start, and the device code must never come from argv where another
process could read it.
"""

from __future__ import annotations

import importlib.util
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

CONNECTOR = Path(__file__).resolve().parents[1] / "tribeira_connector.py"
SPEC = importlib.util.spec_from_file_location("tribeira_connector_approved", CONNECTOR)
assert SPEC is not None and SPEC.loader is not None
connector = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(connector)


class PairApprovedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        os.environ["TRIBEIRA_HOME"] = self.tmp.name
        self.addCleanup(os.environ.pop, "TRIBEIRA_HOME", None)

    def test_the_code_comes_from_stdin_and_no_sign_in_is_started(self):
        calls = []

        def send(method, url, body, token):
            calls.append((method, url, body, token))
            return 200, {"status": "approved", "token": "loc_token"}

        with mock.patch.object(connector, "send", send), \
                mock.patch("sys.stdin", io.StringIO("dev_from_the_app\n")):
            result = connector.main(
                ["pair", "--approved", "--server", "https://example.test",
                 "--label", "Tribeira app on Linux"])

        self.assertEqual(result, 0)
        self.assertNotIn("/api/device/start", [call[1] for call in calls])
        self.assertEqual(calls[0][1], "https://example.test/api/local/pair")
        self.assertEqual(calls[0][2], {
            "device_code": "dev_from_the_app", "label": "Tribeira app on Linux"})
        saved = connector.load()
        self.assertEqual(saved["token"], "loc_token")

    def test_an_empty_stdin_refuses_before_calling_the_server(self):
        calls = []
        with mock.patch.object(
                connector, "send", lambda *args: calls.append(args)), \
                mock.patch("sys.stdin", io.StringIO("")):
            result = connector.main(
                ["pair", "--approved", "--server", "https://example.test"])
        self.assertEqual(result, connector.REFUSED)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
