# What leaves your machine

This page lists every field the parts in this repository send to Tribeira. If a
field is not on this page, it is not sent. The code that decides it is linked,
so you can check.

## The connector

Your AI tool calls the connector from its own hook or notify program. The
connector turns that call into one **report** and sends it to the Tribeira
server you paired with. A report has these fields and no others
([`connector/adapters/`](connector/adapters/), [`connector/tribeira_connector.py`](connector/tribeira_connector.py)):

| Field | What it is |
|---|---|
| `session` | A 32-character SHA-256 hash of the tool's session id (or of the tool's name when it gives none), mixed with a random salt made on your machine. We cannot turn it back into the id. |
| `event` | One word from a fixed list: `session_started`, `prompt_sent`, `working`, `tool_started`, `tool_done`, `allowed`, `denied`, `waiting_for_owner`, `plan_posted`, `idle`, `compacted`, `subagent_started`, `subagent_finished`, `commit_made`, `pr_opened`, `session_ended`. |
| `ago_ms` | How long ago it happened, 0 to 10,000 milliseconds. |
| `seconds` | For a finished tool step only: how long it ran, 0 to 86,400. |
| `passed` | For a finished tool step only: whether it succeeded. |
| `streak` | For a failed tool step only: how many failed in a row. |

Never sent: your prompts, the model's answers, file paths or contents, shell
commands or their output, tool names, the working folder, transcripts. The
tests feed the adapters payloads full of marker strings and check that none of
them comes out ([`connector/tests/`](connector/tests/)).

`commit_made` and `pr_opened` are decided on your machine, by matching the shell
command against `git commit` and `gh pr create` / `glab mr create`; the command
itself is not sent.

### Pairing

To pair, the connector asks the server for a sign-in code, you approve it on
your Account screen, and the server gives the connector a token, which stays in
the connector's folder on your machine. The machine's label is sent once, with that token
request, so you can tell your machines apart: "my machine" unless you pass
`--label`, or "Tribeira app on <system>" from the desktop app.

### Pause

`pause` stops every report until `resume`. Nothing is queued while paused.

## The CPU watcher (optional)

`connector watch --program NAME` reports `working` or `idle` for each running
process with that name, from its CPU time alone (`/proc/<pid>/stat`, or `ps`
where there is no `/proc`). It reads no command line, folder or file. Each
process becomes a hashed `session`, as above.
