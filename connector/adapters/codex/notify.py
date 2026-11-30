"""Codex CLI's notify program: one documented JSON argument, then the core queue.

Codex documents `notify = ["python3", "/path/to/notify.py"]` in config.toml and
passes the program one JSON argument for a turn's end. Only that argument's
documented `type` is kept; its messages and turn id are dropped before the
mapping sees anything. The core's `hook` does the usual queue and batch.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import time
from pathlib import Path

CORE = Path(__file__).resolve().parents[2] / "tribeira_connector.py"


def main(argv: list[str]) -> int:
    """Map Codex's one JSON argument; a missing or unknown event is silence."""
    if not argv:
        return 0
    try:
        payload = json.loads(argv[0])
    except ValueError:
        return 0
    if not isinstance(payload, dict):
        return 0
    spec = importlib.util.spec_from_file_location("tribeira_connector", CORE)
    if spec is None or spec.loader is None:
        return 0
    core = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(core)
    core.hook({"type": payload.get("type")}, time.time(), adapter="codex")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
