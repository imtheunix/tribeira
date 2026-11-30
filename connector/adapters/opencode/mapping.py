"""OpenCode's documented plugin events, mapped to the connector's fixed words.

The plugin sends the event's name only. No OpenCode identifier is read, so the
session is the non-content, tool-scoped name `opencode`; the hashing salt still
keeps it apart from another machine. The events are the ones listed for
OpenCode in ../EVENTS.md.
"""

from __future__ import annotations

import hashlib
from typing import Any

WORDS = {
    "session.created": "session_started",
    "session.idle": "idle",
    "session.deleted": "session_ended",
    "message.part.updated": "working",
    "permission.updated": "waiting_for_owner",
    "file.edited": "tool_done",
    "command.executed": "tool_started",
    "tool.execute.before": "tool_started",
    "tool.execute.after": "tool_done",
    "chat.message": "prompt_sent",
}


def from_event(payload: Any, salt: str) -> dict[str, Any] | None:
    """The report for one documented OpenCode event name, or None for any other."""
    if not isinstance(payload, dict):
        return None
    event = WORDS.get(payload.get("event"))
    if event is None:
        return None
    return {"session": hashlib.sha256((salt + "opencode").encode()).hexdigest()[:32],
            "event": event, "ago_ms": 0}
