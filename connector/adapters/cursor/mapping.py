"""Cursor's documented hook events, mapped to the connector's fixed words.

Only `conversation_id` is copied, and only as a salted hash. Every other value
in a Cursor payload (the prompt, paths, commands, outputs) is read by nothing.
The events are the ones listed for Cursor in ../EVENTS.md.
"""

from __future__ import annotations

import hashlib
from typing import Any

WORDS = {
    "sessionStart": "session_started",
    "beforeSubmitPrompt": "prompt_sent",
    "afterAgentThought": "working",
    "afterAgentResponse": "working",
    "beforeShellExecution": "tool_started",
    "afterShellExecution": "tool_done",
    "beforeMCPExecution": "tool_started",
    "afterMCPExecution": "tool_done",
    "beforeReadFile": "tool_started",
    "afterFileEdit": "tool_done",
    "stop": "idle",
    "sessionEnd": "session_ended",
}


def _session(payload: dict[str, Any], salt: str) -> str:
    """Cursor's conversation id as a salted hash; a machine-wide fallback otherwise."""
    value = payload.get("conversation_id")
    session_id = value if isinstance(value, str) else "cursor"
    return hashlib.sha256((salt + session_id).encode()).hexdigest()[:32]


def from_event(payload: Any, salt: str) -> dict[str, Any] | None:
    """The report for one documented Cursor hook event, or None for any other."""
    if not isinstance(payload, dict):
        return None
    event = WORDS.get(payload.get("hook_event_name"))
    if event is None:
        return None
    return {"session": _session(payload, salt), "event": event, "ago_ms": 0}
