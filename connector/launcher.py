#!/usr/bin/env python3
# pyright: strict
"""Find a Python 3.9 or later and run the connector's hook with it.

A hook runs with the PATH of the program that started it, which is not the
person's login shell: the desktop app's hooks inherited a Mac app's PATH and
Windows has no python3. This launcher tries the interpreter that ran it, then
Windows' py -3, then python3 and python, and refuses rather than fail quietly.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

MINIMUM = (3, 9)
CHECK = "import sys; print(*sys.version_info[:2])"


def _candidates() -> list[list[str]]:
    found: list[list[str]] = []
    if sys.executable:
        found.append([sys.executable])
    if os.name == "nt":
        found.append(["py", "-3"])
    found.extend([["python3"], ["python"]])
    return found


def find_python() -> list[str] | None:
    """The first candidate that reports Python 3.9 or later, as its command."""
    for command in _candidates():
        try:
            answer = subprocess.run(
                command + ["-c", CHECK], capture_output=True, text=True, timeout=5,
                check=False)
        except (OSError, subprocess.SubprocessError):
            continue
        if answer.returncode != 0:
            continue
        try:
            major, minor = (int(part) for part in answer.stdout.split())
        except ValueError:
            continue
        if (major, minor) >= MINIMUM:
            return command
    return None


def main() -> int:
    python = find_python()
    if python is None:
        print("Tribeira needs Python 3.9 or later; install it and try again.",
              file=sys.stderr)
        return 1
    connector = Path(__file__).resolve().with_name("tribeira_connector.py")
    return subprocess.call(python + [str(connector), *sys.argv[1:]])


if __name__ == "__main__":
    raise SystemExit(main())
