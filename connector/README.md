# tribeira connector

The tribeira connector is a Claude Code plugin. While you work in Claude Code it
tells your tribeira account one thing: what state the session is in. That is how
the butler shows a machine's agent as working, waiting for you, idle or ended. It
sends a state report, never the session.

The plugin holds three skills — `pair`, `status` and `pause` — so you can do all
of this from inside Claude Code, and one script, `tribeira_connector.py`, which
the plugin's hooks run on every session event.

## The fields sent

Every report is a `POST /api/local/states` whose JSON body carries one word for
a moment in the session:

| field | meaning |
|---|---|
| `session` | the first 32 hex characters of a salted SHA-256 of the session id |
| `event` | one fixed word from the table below |
| `ago_ms` | how long the moment waited to be sent, 0 to 10000 |
| `seconds` | on `tool_done`: seconds since its own start, timed on this machine |
| `passed` | on `tool_done`: false after a failure or a non-zero exit code |
| `streak` | on a failed `tool_done`: failed tools in a row, 1 to 1000 |

The events are `session_started`, `prompt_sent`, `tool_started`, `tool_done`,
`commit_made`, `pr_opened`, `subagent_started`, `subagent_finished`, `compacted`,
`allowed`, `denied`, `waiting_for_owner`, `plan_posted`, `idle` and
`session_ended`. A commit or a pull request is recognised from the command on this
machine; the command itself is never copied. An allowed or denied word follows a
permission request and says whether its tool then ran.

## What never leaves the machine

Prompts, code, paths, repository names, commands, tool inputs and tool outputs
never leave the machine. The hook's `prompt`, `cwd`, `transcript_path`,
`tool_input`, `tool_response`, `last_assistant_message`, `background_tasks`,
`message` and `error` are read only to be discarded; only the fields above are
sent. A report never names a tool or a kind of work.

The machine token written by `pair` stays in `connector.json` on this machine.
No command prints it, and no skill asks for it.

## How often a report is sent

A hook queues its report in `state.json` beside `connector.json`, and the queue
goes in one request once 3 seconds have passed since the last send. `waiting_for_owner`,
`plan_posted`, `idle` and `session_ended` flush the queue at once, and a request
carries at most 50 reports. A session's last word, its counters and its tools'
start times are kept there; entries older than a day are dropped, and the file is
written under a temporary name and renamed while a lock keeps two hooks apart.

A request waits 3 seconds, or 1 second for `session_ended` because Claude Code
gives SessionEnd hooks 1.5 seconds. A 401 means the machine was revoked: the
token is dropped, so later hooks send nothing. A 429 or any other failure leaves
the queue to be sent by the next hook.

## Check what would be sent

Before pairing, see exactly what a hook would report. `--dry-run` reads one hook
object from standard input and prints the batch body with every field; nothing is
sent:

```bash
echo '{"hook_event_name": "PreToolUse", "tool_name": "Read", "session_id": "abc"}' \
  | python3 connector/tribeira_connector.py hook --dry-run
```

It uses the salt from `connector.json` when the machine is paired, and the word
`dry-run` before that. Without `--dry-run` the hook prints nothing and always
exits 0: Claude Code reads a hook's output into the session, so a failure is
silent.

## Try it from Claude Code

From this checkout's root, load the plugin for one session:

```bash
claude --plugin-dir connector
```

Then ask Claude to pair this machine, show its status, or pause it; it runs the
plugin's skill and shows you the command's output.

## Install it once on your own machine

The plugin stays at the root of the published repository. From Claude Code,
add the marketplace and install the one plugin once:

```text
/plugin marketplace add imtheunix/tribeira-connector
/plugin install tribeira@tribeira
```

To remove it, use `/plugin uninstall tribeira` and then forget the pairing if
you want that gone too (see below).

## Other tools

Each tool has an adapter under `adapters/<harness>/`, one folder per tool, run by
that tool's own hook or notify program, never by the AI. `adapters/EVENTS.md`
names the documented events each one uses and every word it cannot give. Install
with:

```bash
python3 connector/tribeira_connector.py install --tool cursor
python3 connector/tribeira_connector.py install --tool opencode
python3 connector/tribeira_connector.py install --tool codex
```

An install backs up the old config beside it (`hooks.json.bak`, `config.toml.bak`)
before writing; `--dry-run` prints the entry and writes nothing. Remove exactly
that entry with `uninstall --tool cursor|opencode|codex`. One account can mix
tools, and a local model counts through the tool that runs it.

### Cursor

Install writes `~/.cursor/hooks.json`, one handler per documented Cursor event.
Gives: session started and ended, prompt sent, working, tool started and done,
idle. Lacks: waiting for you, a posted plan, allowed, denied, a commit or pull
request, subagents and compaction; Cursor documents no event for them.

### OpenCode

Install writes the plugin to `~/.config/opencode/plugin/tribeira.js`; the plugin
sends only the documented event's name. Gives: session started and ended,
prompt sent, working, tool started and done, waiting for you, idle. Lacks: a
posted plan, allowed, denied, a commit or pull request, subagents, compaction,
and per-tool timing or pass/fail; the plugin sends no session id, so the adapter
hashes a tool-scoped name.

### Codex CLI

Install writes one `notify` line in `~/.codex/config.toml` naming
`adapters/codex/notify.py`, which takes Codex's documented JSON argument. Gives:
idle at a turn's end. Lacks: session started and ended, prompt sent, working,
tool started and done, waiting for you, a posted plan, allowed, denied, a commit
or pull request, subagents and compaction; Codex's only documented notify event
is a turn's end.

### Any other program

`watch --program NAME` reports a named process without any hook at all:

```bash
python3 connector/tribeira_connector.py watch --program cursor-agent
```

It checks every 5 seconds whether a process with that command name used more
than 2 per cent CPU across a rolling 10-second window. Gives only `working`,
`idle` and `session_ended` (the process is gone), one session per process. It
reads no command line, argument, path or environment. It lacks every other
word.

## Pair a machine

The config lives at `connector.json` in `$TRIBEIRA_HOME`, else in
`~/.config/tribeira`. It holds the server, the machine token, the salt used for
session hashes and the paused flag; the folder is mode 0700 and the file 0600.

```bash
python3 connector/tribeira_connector.py pair --server https://tribeira.example
```

`pair` refuses a server that is not https, unless its host is `localhost` or
`127.0.0.1`. It prints a short code: type that on the Account screen, under
"Connect a terminal", and approve it. The connector asks every 3 seconds for up
to `--wait` seconds (default 300); once approved it saves the token. `--label`
names the machine and defaults to `my machine`; the computer's own name is never
sent.

## Commands

| command | what it does |
|---|---|
| `pair --server URL [--label NAME] [--wait SECONDS]` | start the sign-in, show the code, save the token once approved |
| `hook [--dry-run]` | report one Claude Code hook event; `--dry-run` prints it instead |
| `hook --adapter cursor|opencode|codex [--event NAME]` | report one other tool's documented event |
| `watch --program NAME` | report working, idle or session_ended for a named process |
| `install --tool cursor|opencode|codex [--dry-run]` | write that tool's config entry, backing up the old file |
| `uninstall --tool cursor|opencode|codex` | remove exactly the entry install wrote |
| `report --session ID --event EVENT` | send one state report for another tool's hook |
| `status` | print the server, whether this machine is paired (from `/api/local/me`) and whether it is paused |
| `pause` | stop reporting while paused |
| `resume` | report again |
| `forget` | delete the config file, so the machine must pair again |

The exit code is 0 when the command is done, 1 when a server or the wait was
refused or timed out, and 2 when the machine is not paired. Messages are one
plain line; a server error prints its status number, never its body, and the
token is never printed.

## Pause, forget and uninstall

To stop reporting for a while, ask Claude to pause this machine (or run
`pause`). The machine stays paired; `resume` undoes it and reports start again.

To make this machine pair again, run `forget`. It deletes `connector.json`, so
the next hook sends nothing until you pair once more.

To uninstall, remove the plugin from Claude Code (the marketplace entry, or the
folder you passed to `--plugin-dir`). Then run `forget` first if you want the
pairing gone, and delete `~/.config/tribeira` (or `$TRIBEIRA_HOME`) to remove
`state.json` as well.

## Your states earn nothing in the game

The states are presence only: they tell the butler what an agent is doing. They
do not earn points, coins, resources or any other progress in the game.
