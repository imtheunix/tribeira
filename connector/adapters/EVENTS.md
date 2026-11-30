# The events each adapter uses

Every adapter below maps only the events its tool documents. A word this page
does not list for a tool is not sent for that tool, and no adapter guesses an
event name, reads a prompt, a path, a command or a tool's output. The only
payload value any mapping copies is the session identifier named here, and only
as a salted hash. Pages read 2026-11-29.

## Claude Code

Page: Claude Code hooks reference, <https://docs.anthropic.com/en/docs/claude-code/hooks>
(payload fields: `session_id`, `hook_event_name`, `tool_name`, `tool_input`,
`tool_response`, `notification_type`).

| documented event | word given |
|---|---|
| `SessionStart` | `session_started` |
| `UserPromptSubmit` | `prompt_sent` |
| `PreToolUse` (tool `AskUserQuestion`) | `waiting_for_owner` |
| `PreToolUse` (tool `ExitPlanMode`) | `plan_posted` |
| `PreToolUse` (any other tool) | `tool_started` |
| `PostToolUse` | `tool_done` |
| `PostToolUseFailure` | `tool_done` (with `passed: false`, `streak`) |
| `PermissionRequest` | `waiting_for_owner` |
| `Notification` (`permission_prompt`, `elicitation_dialog`, `elicitation_url_dialog`) | `waiting_for_owner` |
| `Notification` (`idle_prompt`) | `idle` |
| `Stop`, `StopFailure` | `idle` |
| `SessionEnd` | `session_ended` |
| `PreCompact` | `compacted` |
| `SubagentStart` | `subagent_started` |
| `SubagentStop` | `subagent_finished` |

Session: `session_id`. The core also derives `allowed`, `denied`,
`commit_made`, `pr_opened`, `seconds` and `passed` from these same events, as it
did before this adapter was split out.

Cannot give: nothing in the connector's word table is without a documented
Claude Code event. It cannot give the model, a tool's kind or name, or any
session content, by design.

## Cursor

Page: Cursor agent hooks, <https://cursor.com/docs/agent/hooks> (payload fields:
`conversation_id`, `hook_event_name`, `workspace_roots`, `file_path`,
`command`).

| documented event | word given |
|---|---|
| `sessionStart` | `session_started` |
| `beforeSubmitPrompt` | `prompt_sent` |
| `afterAgentThought` | `working` |
| `afterAgentResponse` | `working` |
| `beforeShellExecution` | `tool_started` |
| `afterShellExecution` | `tool_done` |
| `beforeMCPExecution` | `tool_started` |
| `afterMCPExecution` | `tool_done` |
| `beforeReadFile` | `tool_started` |
| `afterFileEdit` | `tool_done` |
| `stop` | `idle` |
| `sessionEnd` | `session_ended` |

Session: `conversation_id`.

Cannot give: `waiting_for_owner`, `plan_posted`, `allowed`, `denied`,
`commit_made`, `pr_opened`, `subagent_started`, `subagent_finished`,
`compacted`, `idle` while a turn is still running, and the tool fields
`seconds`, `passed`, `streak` (the payload carries them, but no value but the
hashed session id is copied). Cursor documents no permission or plan event.

## OpenCode

Page: OpenCode plugins, <https://opencode.ai/docs/plugins/> (plugin event bus:
`event.type`; the plugin's own hooks `tool.execute.before`,
`tool.execute.after`, `chat.message`).

| documented event | word given |
|---|---|
| `session.created` | `session_started` |
| `session.idle` | `idle` |
| `session.deleted` | `session_ended` |
| `message.part.updated` | `working` |
| `permission.updated` | `waiting_for_owner` |
| `file.edited` | `tool_done` |
| `command.executed` | `tool_started` |
| `tool.execute.before` | `tool_started` |
| `tool.execute.after` | `tool_done` |
| `chat.message` | `prompt_sent` |

Session: the plugin sends the event's name only, as the order requires, so the
adapter uses the non-content, tool-scoped identity `opencode` for the session it
hashes. It does not read `sessionID` from the event.

Cannot give: `plan_posted`, `allowed`, `denied`, `commit_made`, `pr_opened`,
`subagent_started`, `subagent_finished`, `compacted`, and the tool fields
`seconds`, `passed`, `streak`.

## Codex CLI

Page: Codex CLI configuration, `notify`,
<https://github.com/openai/codex/blob/main/docs/config.md#notify> (the program
is passed one JSON argument; documented fields `type`, `turn-id`,
`input-messages`, `last-assistant-message`). The only documented `type` is
`agent-turn-complete`.

| documented event | word given |
|---|---|
| notify `type = agent-turn-complete` | `idle` |

Session: the notify payload documents no session id, so the adapter uses the
non-content, tool-scoped identity `codex` for the session it hashes.

Cannot give: `session_started`, `prompt_sent`, `working`, `tool_started`,
`tool_done`, `waiting_for_owner`, `plan_posted`, `allowed`, `denied`,
`commit_made`, `pr_opened`, `subagent_started`, `subagent_finished`,
`compacted`, `session_ended`, and the tool fields `seconds`, `passed`,
`streak`. Codex documents no hook that would give them; the watcher can give
`working` and `idle` for the process instead.

## Any other program

`watch --program NAME` reads no tool event at all. It reads the CPU time of
processes whose command name is `NAME` and gives only `working` (over 2 per cent
across a rolling ten-second window sampled every five seconds), `idle`
otherwise, and `session_ended` when the process is gone. It reads no command
line, argument, path or environment.
