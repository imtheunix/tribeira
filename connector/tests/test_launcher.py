"""The hook command in hooks.json is a file a POSIX shell can actually run.

Claude Code's hooks run the command string itself. It used to be `python3`
followed by the connector path; on Windows there is no python3, and a Python
file without its executable bit cannot be started directly, so a mode-100644
launcher would leave every hook silently dead. This starts the real process the
hook would start and checks it with a real interpreter.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = "${CLAUDE_PLUGIN_ROOT}"

HERE = Path(__file__).resolve().parent
CONNECTOR = HERE.parent
LAUNCHER = CONNECTOR / "launcher.py"
HOOKS = CONNECTOR / "hooks" / "hooks.json"


class LauncherTest(unittest.TestCase):
    def test_the_launcher_is_executable_and_names_its_interpreter(self):
        mode = LAUNCHER.stat().st_mode
        self.assertTrue(mode & stat.S_IXUSR, "the launcher must be executable")
        self.assertTrue(LAUNCHER.read_text().startswith("#!"),
                        "a hook starts the file itself, so it needs a shebang")

    def test_every_hook_names_the_launcher_and_never_python3(self):
        hooks = json.loads(HOOKS.read_text())["hooks"]
        commands = [
            one["command"]
            for entries in hooks.values()
            for entry in entries
            for one in entry["hooks"]
        ]
        self.assertTrue(commands)
        for command in commands:
            self.assertTrue(command.startswith(f"{ROOT}/launcher.py"), command)
            self.assertNotIn("python3", command)

    def test_every_hook_command_is_a_real_process_a_posix_shell_can_start(self):
        """Run each command from hooks.json through /bin/sh, as Claude does.

        A mode-100644 or shebang-less launcher dies here with "Permission
        denied" or "Exec format error"; the earlier change let that reach a
        release because the test started the file by path and never read the
        command string that is actually shipped.
        """
        commands = [
            one["command"]
            for entries in json.loads(HOOKS.read_text())["hooks"].values()
            for entry in entries
            for one in entry["hooks"]
        ]
        with tempfile.TemporaryDirectory() as home:
            environment = dict(
                os.environ, HOME=home, TRIBEIRA_HOME=home,
                CLAUDE_PLUGIN_ROOT=str(CONNECTOR))
            for command in commands:
                line = command.replace(ROOT, str(CONNECTOR))
                answer = subprocess.run(
                    line, shell=True, executable="/bin/sh", input="{}",
                    capture_output=True, text=True, env=environment,
                    timeout=60, check=False)
                self.assertEqual(answer.returncode, 0, (line, answer.stderr))


if __name__ == "__main__":
    unittest.main()
