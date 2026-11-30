"""Every adapter maps only its documented events, from the documented fixtures.

Each fixture is written from connector/adapters/EVENTS.md and carries sentinel
values where a prompt, path, command or output would sit: none of those values
may reach a report. An event a tool does not document gives nothing.
"""

from __future__ import annotations

import importlib.util
import json
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONNECTOR = HERE.parent / "tribeira_connector.py"
FIXTURES = HERE / "fixtures"
TOOLS = ("claude", "cursor", "opencode", "codex")
SALTS = "test-salt"
FALLBACK = {"claude": None, "cursor": None, "opencode": "opencode", "codex": "codex"}


def load_core():
    spec = importlib.util.spec_from_file_location("tribeira_connector", CONNECTOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fixture(tool: str) -> list[dict]:
    return json.loads((FIXTURES / tool / "events.json").read_text())


class AdapterTest(unittest.TestCase):
    def setUp(self):
        self.core = load_core()

    def test_each_adapter_gives_its_documented_words_and_no_payload_value(self):
        for tool in TOOLS:
            mapping = self.core.adapter_module(tool)
            self.assertIsNotNone(mapping, tool)
            for sample in fixture(tool):
                report = mapping.from_event(sample["payload"], SALTS)
                self.assertIsNotNone(report, (tool, sample))
                self.assertEqual(report["event"], sample["word"], (tool, sample))
                self.assertNotIn("SENTINEL", json.dumps(report), (tool, sample))
                self.assertEqual(report["ago_ms"], 0)
                expected = FALLBACK[tool] or sample["payload"].get(
                    "session_id") or sample["payload"].get("conversation_id")
                self.assertEqual(report["session"], self.core.session_hash(expected, SALTS))

    def test_each_adapter_gives_nothing_for_an_unknown_event(self):
        for tool in TOOLS:
            mapping = self.core.adapter_module(tool)
            for event in ("no.such.event", "", None):
                payload = {} if event is None else {"event": event, "hook_event_name": event,
                                                    "type": event, "session_id": "SENTINEL"}
                self.assertIsNone(mapping.from_event(payload, SALTS), (tool, event))
            self.assertIsNone(mapping.from_event(None, SALTS), tool)

    def test_the_moved_claude_mapping_is_still_reachable_the_old_way(self):
        sample = fixture("claude")[0]["payload"]
        old = self.core.from_hook(sample, SALTS)
        new = self.core.adapter_module("claude").from_event(sample, SALTS)
        self.assertEqual(old, new)
        self.assertIn("SessionStart", self.core.HOOK_EVENTS)

    def test_the_events_page_names_each_tool_its_events_and_what_it_cannot_give(self):
        page = (HERE.parent / "adapters" / "EVENTS.md").read_text()
        for heading in ("## Claude Code", "## Cursor", "## OpenCode", "## Codex CLI"):
            self.assertIn(heading, page)
        self.assertIn("2026-11-29", page)
        self.assertGreaterEqual(page.count("Cannot give"), 4)

    def test_cursor_hooks_file_installer_and_mapping_name_the_same_events(self):
        hooks = json.loads((HERE.parent / "adapters" / "cursor" / "hooks.json").read_text())
        mapping = self.core.adapter_module("cursor")
        self.assertEqual(set(hooks["hooks"]), set(mapping.WORDS))
        self.assertEqual(set(hooks["hooks"]), set(self.core.CURSOR_EVENTS))
        for handlers in hooks["hooks"].values():
            self.assertTrue(any("--adapter cursor" in one["command"] for one in handlers))

    def test_the_events_page_names_every_mapped_event(self):
        page = (HERE.parent / "adapters" / "EVENTS.md").read_text()
        for tool in TOOLS:
            for sample in fixture(tool):
                payload = sample["payload"]
                name = payload.get("hook_event_name") or payload.get("event") or payload.get("type")
                self.assertIn(name, page, (tool, name))
                self.assertIn(sample["word"], page, (tool, sample["word"]))

    def test_the_readme_has_a_section_per_tool_with_install_and_what_it_gives_and_lacks(self):
        readme = (HERE.parent / "README.md").read_text()
        for name in ("Claude Code", "Cursor", "OpenCode", "Codex CLI", "watch"):
            self.assertIn(name, readme)
        for tool in ("cursor", "opencode", "codex"):
            self.assertIn(f"install --tool {tool}", readme)
        self.assertIn("gives", readme.lower())
        self.assertIn("lacks", readme.lower())


if __name__ == "__main__":
    unittest.main()
