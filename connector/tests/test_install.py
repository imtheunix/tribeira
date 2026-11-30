"""Install and uninstall write one tool's documented entry, and only that.

Each run uses a temporary home: the old file must be backed up, the entry must
name the real connector path, and uninstall must leave every other key and entry
alone. The Codex notify program is also driven with its documented JSON argument.
"""

from __future__ import annotations

import importlib.util
import json
import re
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
CONNECTOR = HERE.parent / "tribeira_connector.py"


def load_core():
    spec = importlib.util.spec_from_file_location("tribeira_connector", CONNECTOR)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.core = load_core()

    def test_install_backs_up_and_writes_the_entry_then_uninstall_removes_exactly_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            cursor = home / ".cursor" / "hooks.json"
            cursor.parent.mkdir(parents=True)
            cursor.write_text(json.dumps({"version": 1, "hooks": {
                "stop": [{"command": "someone-else"}]}}))
            self.core.install("cursor", home)
            old = json.loads(cursor.with_name("hooks.json.bak").read_text())
            self.assertEqual(old["hooks"]["stop"], [{"command": "someone-else"}])
            new = json.loads(cursor.read_text())
            commands = [one["command"] for one in new["hooks"]["stop"]]
            self.assertIn("someone-else", commands)
            self.assertTrue(any("--adapter cursor" in one for one in commands))
            self.core.uninstall("cursor", home)
            left = json.loads(cursor.read_text())
            self.assertEqual(left["hooks"]["stop"], [{"command": "someone-else"}])
            self.assertNotIn("sessionStart", left["hooks"])

    def test_opencode_install_writes_the_plugin_with_the_real_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.core.install("opencode", home)
            plugin = home / ".config" / "opencode" / "plugin" / "tribeira.js"
            text = plugin.read_text()
            self.assertIn(str(CONNECTOR.resolve()), text)
            self.assertNotIn("__TRIBEIRA_CONNECTOR__", text)
            self.assertIn('"--adapter", "opencode", "--event"', text)
            self.core.uninstall("opencode", home)
            self.assertFalse(plugin.exists())

    def test_codex_install_writes_one_notify_line_and_keeps_the_rest(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = home / ".codex" / "config.toml"
            config.parent.mkdir(parents=True)
            config.write_text('model = "example"\n')
            self.core.install("codex", home)
            text = config.read_text()
            self.assertIn('model = "example"', text)
            self.assertEqual(text.count("notify ="), 1)
            self.assertIn("adapters/codex/notify.py", text)
            self.assertTrue(config.with_name("config.toml.bak").is_file())
            self.core.uninstall("codex", home)
            text = config.read_text()
            self.assertNotIn("notify", text)
            self.assertIn('model = "example"', text)

    def test_codex_notify_stays_top_level_before_existing_tables_and_keeps_prefixes(self):
        """A trailing table must not turn Codex's notify into a provider setting."""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = home / ".codex" / "config.toml"
            config.parent.mkdir(parents=True)
            config.write_text(
                'model = "example"\n'
                'notify_timeout = 30\n\n'
                '[model_providers.example]\n'
                'name = "Example"\n'
                'notify = "provider-setting"\n'
                'notify_timeout = 45\n')
            self.core.install("codex", home)
            text = config.read_text()
            top, tables = text.split("[model_providers.example]", 1)
            self.assertEqual(top.count("notify ="), 1)
            self.assertEqual(top.count("notify_timeout = 30"), 1)
            self.assertNotIn("notify =", tables.splitlines()[0])
            self.assertIn('notify = "provider-setting"', tables)
            self.assertIn("notify_timeout = 45", tables)
            self.assertIn('name = "Example"', tables)
            self.core.uninstall("codex", home)
            self.assertEqual(config.read_text(),
                             'model = "example"\n'
                             'notify_timeout = 30\n\n'
                             '[model_providers.example]\n'
                             'name = "Example"\n'
                             'notify = "provider-setting"\n'
                             'notify_timeout = 45\n')

    def test_codex_uninstall_preserves_someone_elses_notify_program(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = home / ".codex" / "config.toml"
            config.parent.mkdir(parents=True)
            original = 'notify = ["python3", "someone-else.py"]\nnotify_timeout = 30\n'
            config.write_text(original)
            self.core.uninstall("codex", home)
            self.assertEqual(config.read_text(), original)

    def test_codex_reinstall_replaces_only_its_own_top_level_assignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            config = home / ".codex" / "config.toml"
            config.parent.mkdir(parents=True)
            config.write_text(
                'notify = ["python3", "someone-else.py"]\n'
                'notify_timeout = 30\n'
                '[features]\n'
                'notify = true\n')
            self.core.install("codex", home)
            text = config.read_text()
            self.assertNotIn("someone-else.py", text)
            self.assertEqual(text.split("[features]", 1)[0].count("notify ="), 1)
            self.assertIn("notify_timeout = 30", text)
            self.assertIn("notify = true", text)

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.core.install("cursor", home, dry_run=True)
            self.assertFalse((home / ".cursor" / "hooks.json").exists())
            self.core.install("opencode", home, dry_run=True)
            self.assertFalse((home / ".config" / "opencode" / "plugin").exists())

    def test_the_codex_notify_program_takes_the_documented_json_argument(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            seen = tmp_path / "seen.json"
            fake = tmp_path / "fake_core.py"
            fake.write_text(
                "import json\n"
                "from pathlib import Path\n"
                f"def hook(payload, now, adapter='claude', event=None):\n"
                f"    Path({str(seen)!r}).write_text(json.dumps("
                "{'payload': payload, 'adapter': adapter}))\n")
            spec = importlib.util.spec_from_file_location(
                "codex_notify", HERE.parent / "adapters" / "codex" / "notify.py")
            notify = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(notify)
            notify.CORE = fake
            payload = {"type": "agent-turn-complete", "turn-id": "TURN-SENTINEL",
                       "input-messages": ["PROMPT-SENTINEL"],
                       "last-assistant-message": "OUTPUT-SENTINEL"}
            self.assertEqual(notify.main([json.dumps(payload)]), 0)
            recorded = json.loads(seen.read_text())
            self.assertEqual(recorded["adapter"], "codex")
            self.assertEqual(recorded["payload"], {"type": "agent-turn-complete"})
            self.assertEqual(notify.main(["not json"]), 0)
            self.assertEqual(notify.main([]), 0)


if __name__ == "__main__":
    unittest.main()


class InterpreterTest(unittest.TestCase):
    """Windows has no python3, so every installed command names the real one."""

    def setUp(self):
        self.core = load_core()

    def test_cursor_codex_and_opencode_name_the_running_interpreter(self):
        import sys
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.core.install("cursor", home)
            cursor = (home / ".cursor" / "hooks.json").read_text()
            self.assertIn(sys.executable, cursor)
            self.assertNotIn('"python3"', cursor)

            self.core.install("codex", home)
            codex = (home / ".codex" / "config.toml").read_text()
            self.assertIn(f'notify = ["{sys.executable}"', codex)
            self.assertNotIn('"python3"', codex)

            self.core.install("opencode", home)
            opencode = (
                home / ".config" / "opencode" / "plugin" / "tribeira.js").read_text()
            self.assertIn(f'"{sys.executable}"', opencode)
            self.assertNotIn('"python3"', opencode)

    def test_the_shared_cursor_template_uses_the_launcher_not_python3(self):
        template = (HERE.parent / "adapters" / "cursor" / "hooks.json").read_text()
        self.assertIn("__TRIBEIRA_LAUNCHER__", template)
        self.assertNotIn('"python3"', template)

    def test_a_windows_interpreter_is_escaped_in_opencode_javascript(self):
        r"""A raw C:\Python path made OpenCode's plugin an invalid JS string."""
        windows = r"C:\Python\python.exe"
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(self.core, "_python", return_value=windows):
            home = Path(tmp)
            self.core.install("opencode", home)
            plugin = (home / ".config" / "opencode" / "plugin" / "tribeira.js")
            text = plugin.read_text()
            literals = re.findall(r'"((?:[^"\\]|\\.)*)"', text)
            self.assertIn(windows, [json.loads(f'"{one}"') for one in literals])
            self.assertNotIn(r'\nconst CONNECTOR = "C:\Python', text)

    def test_a_windows_interpreter_is_escaped_in_codex_toml(self):
        r"""A raw C:\Python path made Codex's notify an invalid TOML escape."""
        windows = r"C:\Python\python.exe"
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(self.core, "_python", return_value=windows):
            home = Path(tmp)
            self.core.install("codex", home)
            text = (home / ".codex" / "config.toml").read_text()
            self.assertEqual(tomllib.loads(text)["notify"][0], windows)
