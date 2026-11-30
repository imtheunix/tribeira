// OpenCode's plugin: report the documented event's name to the connector and
// nothing else. It never reads a prompt, a message, a path or a tool's output,
// and it sends no OpenCode identifier: the adapter hashes a tool-scoped name.
// Install rewrites __TRIBEIRA_CONNECTOR__ and __TRIBEIRA_PYTHON__ to the
// checkout's absolute path and the interpreter that runs it.
import { spawn } from "node:child_process"

const CONNECTOR = "__TRIBEIRA_CONNECTOR__"

function report(event) {
  const child = spawn(
    "__TRIBEIRA_PYTHON__",
    [CONNECTOR, "hook", "--adapter", "opencode", "--event", event],
    { stdio: "ignore", detached: true },
  )
  child.unref()
}

export const Tribeira = async () => ({
  event: async ({ event }) => {
    report(event.type)
  },
  "tool.execute.before": async () => {
    report("tool.execute.before")
  },
  "tool.execute.after": async () => {
    report("tool.execute.after")
  },
  "chat.message": async () => {
    report("chat.message")
  },
})
