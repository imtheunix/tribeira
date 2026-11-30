"""On Windows the connector locks with msvcrt, because fcntl does not exist there.

If the fallback did not lock the queue, two hooks starting together would erase
each other's reports, which is what the Unix fcntl lock already prevents.
"""

from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

CONNECTOR = Path(__file__).resolve().parents[1] / "tribeira_connector.py"
SPEC = importlib.util.spec_from_file_location("tribeira_connector_windows", CONNECTOR)
assert SPEC is not None and SPEC.loader is not None
connector = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(connector)


class FakeMsvcrt:
    LK_LOCK = 1
    LK_UNLCK = 2

    def __init__(self):
        self.calls = []

    def locking(self, handle, mode, count):
        self.calls.append((mode, count))


class WindowsLockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        os.environ["TRIBEIRA_HOME"] = self.tmp.name
        self.addCleanup(os.environ.pop, "TRIBEIRA_HOME", None)

    def test_the_lock_falls_back_to_msvcrt_without_fcntl(self):
        fake = FakeMsvcrt()
        with unittest.mock.patch.object(connector, "_fcntl", None), \
                unittest.mock.patch.object(connector, "_msvcrt", fake):
            with connector._state_lock():
                self.assertEqual(fake.calls, [(fake.LK_LOCK, 1)])

        self.assertEqual(fake.calls, [(fake.LK_LOCK, 1), (fake.LK_UNLCK, 1)])
        lock = Path(self.tmp.name) / "state.lock"
        self.assertGreaterEqual(lock.stat().st_size, 1)


if __name__ == "__main__":
    unittest.main()
