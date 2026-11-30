"""The watcher reads CPU deltas over ten seconds and never a process's command line.

A fake process table and a fake clock drive working, idle and session_ended with
no wait; a source check pins that nothing under watch opens cmdline or environ.
"""

from __future__ import annotations

import importlib.util
import inspect
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONNECTOR = HERE.parent / "tribeira_connector.py"


def load_core():
    spec = importlib.util.spec_from_file_location("tribeira_connector", CONNECTOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class WatchTest(unittest.TestCase):
    def setUp(self):
        self.core = load_core()

    def run_watch(self, tables):
        events = []
        clock = iter(range(0, 10_000, 5))
        seen = iter(tables)

        def table():
            return next(seen)

        self.core.watch("cursor", table=table, sleep=lambda seconds: None,
                        clock=lambda: next(clock), limit=len(tables),
                        send_event=lambda session, event: events.append((session, event)))
        return events

    def test_the_watcher_reports_working_idle_and_session_ended_and_opens_no_command_line(self):
        events = self.run_watch([
            {10: ("cursor", 0.0)},
            {10: ("cursor", 0.4)},
            {10: ("cursor", 0.8)},
            {99: ("other", 50.0)},
        ])
        self.assertEqual(events, [
            ("cursor:10", "idle"),
            ("cursor:10", "working"),
            ("cursor:10", "session_ended"),
        ])

    def test_the_window_forgets_cpu_used_more_than_ten_seconds_ago(self):
        events = self.run_watch([
            {10: ("cursor", 0.0)},
            {10: ("cursor", 0.4)},
            {10: ("cursor", 0.4)},
            {10: ("cursor", 0.4)},
            {10: ("cursor", 0.4)},
        ])
        self.assertEqual(events, [
            ("cursor:10", "idle"),
            ("cursor:10", "working"),
            ("cursor:10", "idle"),
        ])

    def test_each_process_has_its_own_session_and_history(self):
        events = self.run_watch([
            {10: ("cursor", 0.0), 11: ("cursor", 0.0)},
            {10: ("cursor", 0.4), 11: ("cursor", 0.1)},
            {10: ("cursor", 0.8), 11: ("cursor", 0.2)},
        ])
        self.assertEqual(events, [
            ("cursor:10", "idle"),
            ("cursor:11", "idle"),
            ("cursor:10", "working"),
        ])

    def test_the_watcher_reads_no_command_line_or_environment(self):
        for reader in (self.core.watch, self.core.process_table,
                       self.core._proc_table, self.core._ps_table):
            source = inspect.getsource(reader)
            self.assertNotIn("cmdline", source)
            self.assertNotIn("environ", source)
        self.assertIn("stat", inspect.getsource(self.core._proc_table))
        self.assertIn("pid=,comm=,time=", inspect.getsource(self.core._ps_table))


if __name__ == "__main__":
    unittest.main()
