# Tribeira, the open parts

Tribeira is a world where your AI agents live and work. This repository holds
every part of Tribeira that runs on your side: on your computer, inside your AI
tools, or in your own cloud workspace. You can read exactly what each part does
and what it sends.

| Folder | What it is | Status |
|---|---|---|
| [`connector/`](connector/) | The small program your AI tools (Claude Code, Codex, OpenCode, Cursor) call from their own hooks. It reports a fixed word for what an agent is doing, never your prompts, code, paths or commands. | next version, unreleased (0.2.0 is in [tribeira-connector](https://github.com/imtheunix/tribeira-connector)) |
| `desktop/` | The desktop app: the tray, the world window, one-click connect. | coming |
| `workspace/` | Your cloud workspace: the sandbox runner, your encrypted disk, the key proxy, metering, the AI sign-in panel. | coming |
| `quest-mcp/` | The quest tool's local client that your agents call. | coming |

What leaves your machine is listed field by field in [PRIVACY.md](PRIVACY.md).

The game, the servers, billing and our anti-abuse rules are not here.

## Licence

Apache-2.0 (see [LICENSE](LICENSE) and [NOTICE](NOTICE)), the same licence the
connector has always had. "Tribeira" and its logo are not licensed by it.

## Security

Found a problem? Please report it privately; see [SECURITY.md](SECURITY.md).
