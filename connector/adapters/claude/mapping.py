"""Claude Code's documented hook events, mapped to the connector's fixed words.

This is the mapping that used to live in tribeira_connector.py, unchanged: the
plugin's hooks still call that script, which loads this module and re-exports
`from_hook` and `HOOK_EVENTS`. Nothing of a payload but the session id is
copied, and the id only as a salted hash. Standard library only.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

# The hook events that say something about the session. Any other event is
# silence, not a report. Claude Code documents these names (hooks reference);
# PermissionDenied is not one, so a denial is inferred from the PermissionRequest
# and the tool's failure instead.
HOOK_EVENTS: tuple[str, ...] = (
    "SessionStart",
    "UserPromptSubmit",
    "PreToolUse",
    "PostToolUse",
    "PostToolUseFailure",
    "PermissionRequest",
    "Notification",
    "Stop",
    "StopFailure",
    "SessionEnd",
    "PreCompact",
    "SubagentStart",
    "SubagentStop",
)

_NOTIFICATIONS = {
    "permission_prompt": "waiting_for_owner",
    "elicitation_dialog": "waiting_for_owner",
    "elicitation_url_dialog": "waiting_for_owner",
    "idle_prompt": "idle",
}


def session_hash(session_id: str, salt: str) -> str:
    """The first 32 hex characters of a salted SHA-256 of a session id."""
    digest = hashlib.sha256((salt + session_id).encode()).hexdigest()
    return digest[:32]


def _word(payload: dict[str, Any]) -> str | None:
    """The fixed word for a hook event, or None when the event says nothing."""
    name = payload.get("hook_event_name")
    if name == "SessionStart":
        return "session_started"
    if name == "UserPromptSubmit":
        return "prompt_sent"
    if name == "PreToolUse":
        tool = payload.get("tool_name")
        if tool == "AskUserQuestion":
            return "waiting_for_owner"
        if tool == "ExitPlanMode":
            return "plan_posted"
        return "tool_started"
    if name in ("PostToolUse", "PostToolUseFailure"):
        return "tool_done"
    if name == "PermissionRequest":
        return "waiting_for_owner"
    if name == "Notification":
        notification = payload.get("notification_type")
        return _NOTIFICATIONS.get(notification) if isinstance(notification, str) else None
    if name in ("Stop", "StopFailure"):
        return "idle"
    if name == "SessionEnd":
        return "session_ended"
    if name == "PreCompact":
        return "compacted"
    if name == "SubagentStart":
        return "subagent_started"
    if name == "SubagentStop":
        return "subagent_finished"
    return None


def _passed(payload: dict[str, Any]) -> bool:
    """Whether a tool event passed: a failure hook or a non-zero exit code fails.

    Nothing else of the response is read or copied.
    """
    if payload.get("hook_event_name") == "PostToolUseFailure":
        return False
    response = payload.get("tool_response")
    if isinstance(response, dict):
        for key in ("exitCode", "exit_code"):
            code = response.get(key)
            if isinstance(code, int) and not isinstance(code, bool) and code != 0:
                return False
    return True


def _command(payload: dict[str, Any]) -> str:
    """The shell command of a Bash tool event, read here and never copied."""
    if payload.get("tool_name") != "Bash":
        return ""
    arguments = payload.get("tool_input")
    if not isinstance(arguments, dict):
        return ""
    command = arguments.get("command")
    return command if isinstance(command, str) else ""


_COMMIT = re.compile(r"\bgit\b[^\n;&|]*\bcommit\b")
_PR = re.compile(r"\b(?:gh\s+pr\s+create|glab\s+mr\s+create)\b")


def _made(command: str) -> str | None:
    """commit_made or pr_opened for a successful command, matched on this machine."""
    if _COMMIT.search(command):
        return "commit_made"
    if _PR.search(command):
        return "pr_opened"
    return None


def _tool_key(payload: dict[str, Any]) -> str:
    """The key that pairs a tool's end with its start: its own id, else its name."""
    tool_id = payload.get("tool_use_id")
    if isinstance(tool_id, str):
        return tool_id
    name = payload.get("tool_name")
    return name if isinstance(name, str) else ""


def from_hook(payload: Any, salt: str, now: float | None = None,
              starts: dict[str, Any] | None = None,
              streak: int | None = None) -> dict[str, Any] | None:
    """The report for one hook payload, or None when it reports nothing.

    No value from the prompt, paths, command or response is copied: only the
    fixed word, the session's salted hash and the fields the word carries.
    """
    if not isinstance(payload, dict):
        return None
    event = _word(payload)
    if event is None:
        return None
    session_id = payload.get("session_id")
    session = session_hash(session_id, salt) if isinstance(session_id, str) else None
    report: dict[str, Any] = {"session": session, "event": event, "ago_ms": 0}
    if payload.get("hook_event_name") in ("PostToolUse", "PostToolUseFailure"):
        passed = _passed(payload)
        made = _made(_command(payload)) if passed else None
        if made is not None:
            report["event"] = made
            return report
        start = (starts or {}).get(_tool_key(payload))
        seconds = 0
        if isinstance(start, (int, float)) and now is not None:
            seconds = int(min(86_400, max(0, round(now - start))))
        report["seconds"] = seconds
        report["passed"] = passed
        if not passed:
            report["streak"] = (streak or 0) + 1
    return report


def from_event(payload: Any, salt: str) -> dict[str, Any] | None:
    """The adapter shape: one Claude Code hook payload is its `from_hook`."""
    return from_hook(payload, salt)
