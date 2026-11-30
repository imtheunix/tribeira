"""Codex CLI's documented notify event, mapped to the connector's fixed word.

Codex invokes a notify program with one JSON argument whose documented `type`
is `agent-turn-complete`; that is a turn's end, so the word is `idle`. The
payload documents no session id, so the session is the non-content, tool-scoped
name `codex`. No other value is read. See ../EVENTS.md.
"""

from __future__ import annotations

import hashlib
from typing import Any

WORDS = {"agent-turn-complete": "idle"}


def from_event(payload: Any, salt: str) -> dict[str, Any] | None:
    """The report for a documented Codex notify event, or None for any other."""
    if not isinstance(payload, dict):
        return None
    event = WORDS.get(payload.get("type"))
    if event is None:
        return None
    return {"session": hashlib.sha256((salt + "codex").encode()).hexdigest()[:32],
            "event": event, "ago_ms": 0}
