"""Turn one Claude Code hook event into a fixed word for the butler.

The hook's input holds the prompt, a tool's arguments and results, the working
directory and the transcript path: none of it may leave the machine. This script
keeps only a salted, truncated hash of the session id, one word from a fixed
table, and on a tool's end its duration and whether it passed. A commit or a
pull request is recognised from the command on this machine, and the command
itself is never copied. Standard library only: it runs on a customer's system
Python, with nothing installed.

The same script pairs the machine with the customer's account. `pair` starts a
device sign-in, shows the short code the owner approves on the Account screen,
then keeps the machine token in connector.json, which no command prints.
"""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

# Unix locks a file with fcntl; Windows has no fcntl and locks one byte of it
# with msvcrt. A hook that cannot lock would rewrite the queue under another
# hook on Windows, which is where the desktop app installs the connector.
try:
    import fcntl as _fcntl
    _msvcrt = None
except ImportError:  # pragma: no cover - Windows only
    _fcntl = None
    import msvcrt as _msvcrt

# Adapters live under adapters/<tool>/ and are run by that tool's own hooks.
# They are loaded by path, not imported, so the connector stays one folder that
# copies anywhere and every file imports only the standard library.
ADAPTERS = Path(__file__).resolve().parent / "adapters"
# A word that must not wait for the batch window: the owner is asked, a plan is
# shown, or the session is done.
_FLUSH_WORDS = frozenset({"waiting_for_owner", "plan_posted", "idle", "session_ended"})
# Seconds a report may wait in the queue before the next hook sends it.
BATCH_SECONDS = 3.0
# The most a report's ago_ms may say, so the server's bound holds.
MAX_AGO_MS = 10_000
# The server accepts at most this many reports in one POST.
MAX_BATCH = 50


def adapter_module(tool: str) -> Any:
    """Load one adapter's mapping.py, or None when that tool has no adapter."""
    path = ADAPTERS / tool / "mapping.py"
    if not path.is_file():
        return None
    spec = importlib.util.spec_from_file_location(f"tribeira_adapter_{tool}", path)
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_CLAUDE = adapter_module("claude")
# The plugin's hooks and the local tests read these two names from this script.
HOOK_EVENTS: tuple[str, ...] = _CLAUDE.HOOK_EVENTS
from_hook = _CLAUDE.from_hook
_tool_key = _CLAUDE._tool_key


def session_hash(session_id: str, salt: str) -> str:
    """The first 32 hex characters of a salted SHA-256 of a session id."""
    digest = hashlib.sha256((salt + session_id).encode()).hexdigest()
    return digest[:32]


DONE = 0
REFUSED = 1
NOT_PAIRED = 2

TIMEOUT = 3.0
# SessionEnd hooks get 1.5 seconds from Claude Code, so this one may not wait.
END_TIMEOUT = 1.0
# A session's last word and counters matter for a day; older entries leave state.json.
KEEP_SECONDS = 24 * 60 * 60.0
POLL = 3.0
DEFAULT_WAIT = 300.0
LOCAL_HOSTS = ("localhost", "127.0.0.1")


def config_dir() -> Path:
    """The folder that holds connector.json: $TRIBEIRA_HOME else the XDG one."""
    home = os.environ.get("TRIBEIRA_HOME")
    return Path(home) if home else Path.home() / ".config" / "tribeira"


def config_path() -> Path:
    return config_dir() / "connector.json"


# The image's machine-wide config, written by the guest setup at boot. A
# customer's own machine has no such file and pairs into their home instead.
SYSTEM_CONFIG = Path("/etc/tribeira/connector.json")


def load() -> dict[str, Any] | None:
    """The saved config, or None when there is none or it cannot be read.

    A paired customer machine uses its own config; in a VM the connector runs
    as agent and reads the machine-wide file the guest wrote.
    """
    for path in (config_path(), SYSTEM_CONFIG):
        try:
            value = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(value, dict):
            return value
    return None


def _write_json(path: Path, value: Any) -> None:
    """Write a file beside the config through a temporary name and a rename.

    Two hooks run at once, so a reader must never see half a file. The folder
    is the connector's own, 0700, and the file 0600: it holds a token (the
    config) or hashed session ids (the state).
    """
    folder = path.parent
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(folder, 0o700)
    # A unique temporary name: two hooks writing at once must not share one
    # partial file, or one could replace the other's half-written content.
    partial = path.with_name(f"{path.name}.{os.getpid()}.{secrets.token_hex(8)}.tmp")
    handle = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(handle, "w", encoding="utf-8") as stream:
        json.dump(value, stream)
    os.replace(partial, path)
    # The rename keeps the temporary file's mode, but a file that already
    # existed elsewhere must end 0600 too: chmod the final name.
    os.chmod(path, 0o600)


def save(config: dict[str, Any]) -> None:
    """Write the config, making its folder 0700 and the file 0600."""
    _write_json(config_path(), config)


def state_path() -> Path:
    return config_dir() / "state.json"


@contextlib.contextmanager
def _state_lock():
    """One hook at a time reads, appends to and rewrites the queue.

    Two hooks starting together would otherwise both read the same queue and
    one would erase the other's report when it saved.
    """
    folder = config_dir()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = os.open(folder / "state.lock", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if _fcntl is not None:
            _fcntl.flock(handle, _fcntl.LOCK_EX)
        else:
            _lock_byte(handle)
        yield
    finally:
        if _fcntl is not None:
            _fcntl.flock(handle, _fcntl.LOCK_UN)
        else:
            _unlock_byte(handle)
        os.close(handle)


def _lock_byte(handle: int) -> None:
    """Windows' msvcrt locks a byte range, so the lock file must hold a byte."""
    if os.fstat(handle).st_size == 0:
        os.write(handle, b"\0")
    os.lseek(handle, 0, os.SEEK_SET)
    assert _msvcrt is not None
    _msvcrt.locking(handle, _msvcrt.LK_LOCK, 1)


def _unlock_byte(handle: int) -> None:
    os.lseek(handle, 0, os.SEEK_SET)
    assert _msvcrt is not None
    _msvcrt.locking(handle, _msvcrt.LK_UNLCK, 1)


def load_state() -> dict[str, Any]:
    """The queue, session words and tool starts, or an empty state."""
    try:
        value = json.loads(state_path().read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(value, dict):
        return {}
    if "sessions" in value or "queue" in value:
        return value
    # A state file written before batching held only the last word per session.
    return {"sessions": value}


def _prune(values: dict[str, Any], now: float) -> None:
    """Drop session records older than a day and repair a partial state."""
    sessions = values.get("sessions")
    values["sessions"] = {
        key: item for key, item in (sessions if isinstance(sessions, dict) else {}).items()
        if isinstance(item, dict) and isinstance(item.get("time"), (int, float))
        and now - item["time"] <= KEEP_SECONDS
    }
    for key in ("queue",):
        if not isinstance(values.get(key), list):
            values[key] = []
    for key in ("starts",):
        if not isinstance(values.get(key), dict):
            values[key] = {}


def save_state(values: dict[str, Any], now: float) -> None:
    """Write the state, dropping session records older than a day."""
    _prune(values, now)
    _write_json(state_path(), values)


def send(method: str, path: str, body: dict[str, Any] | None,
         token: str | None, *, timeout: float = TIMEOUT) -> tuple[int, dict[str, Any]]:
    """One request to the server: (status, decoded answer).

    A path that is not a full URL is joined to the saved server. A server that
    cannot be reached answers 0; an error answer is not read, so no response
    body can reach a printed line. Every network command goes through this one
    function, so a test replaces it with the app itself.
    """
    config = load() or {}
    url = path
    if not path.startswith(("http://", "https://")):
        url = str(config.get("server", "")).rstrip("/") + path
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            raw = answer.read()
            status = answer.status
    except urllib.error.HTTPError as error:
        return error.code, {}
    except (urllib.error.URLError, OSError, ValueError):
        return 0, {}
    try:
        decoded = json.loads(raw or b"{}")
    except ValueError:
        return status, {}
    return status, decoded if isinstance(decoded, dict) else {}


def _send_state(config: dict[str, Any], body: dict[str, Any], timeout: float) -> int:
    """Send one batch of reports, and unpair on a 401 so later hooks stay silent."""
    status, _answer = send(
        "POST", "/api/local/states", body, config.get("token"), timeout=timeout)
    if status == 401:
        # The machine was revoked. Keep the config but lose the token, so
        # status says not paired and no later hook wastes a request.
        config["token"] = None
        save(config)
    return status


def _flush_queue(config: dict[str, Any], values: dict[str, Any], now: float) -> None:
    """Send queued reports in batches of at most fifty, keeping any unsent."""
    while values["queue"]:
        batch = values["queue"][:MAX_BATCH]
        for one in batch:
            moment = one.pop("moment", None)
            one.pop("time", None)
            ago = 0 if not isinstance(moment, (int, float)) else round((now - moment) * 1000)
            one["ago_ms"] = int(min(MAX_AGO_MS, max(0, ago)))
        timeout = END_TIMEOUT if any(one["event"] == "session_ended" for one in batch) else TIMEOUT
        if _send_state(config, {"reports": batch}, timeout) != 200:
            return
        values["queue"] = values["queue"][len(batch):]
        values["last_send"] = now


def _counter(entry: dict[str, Any], report: dict[str, Any]) -> None:
    """Add one report to its session's last word, time and plausibility counters."""
    entry["reports"] = int(entry.get("reports", 0)) + 1
    entry["last_event"] = report["event"]
    entry["time"] = report.get("time", entry.get("time", 0.0))
    if report["event"] != "tool_done":
        if any(key in report for key in ("seconds", "passed", "streak")):
            entry["plausibility_flags"] = int(entry.get("plausibility_flags", 0)) + 1
        return
    if report.get("passed") is False:
        entry["failed_tools"] = int(entry.get("failed_tools", 0)) + 1
        streak = int(report.get("streak", 0))
        entry["streak"] = max(int(entry.get("streak", 0)), streak)
        if streak <= 0:
            entry["plausibility_flags"] = int(entry.get("plausibility_flags", 0)) + 1
    else:
        entry["streak"] = 0
        if "seconds" not in report or report.get("streak"):
            entry["plausibility_flags"] = int(entry.get("plausibility_flags", 0)) + 1


def hook(payload: Any, now: float, adapter: str = "claude",
         event: str | None = None) -> None:
    """Queue the state for one hook payload and send it when the batch is due.

    Nothing is sent when the machine is unpaired or paused, the payload cannot
    be read, or the event maps to nothing. A failure here must leave no trace:
    Claude Code reads a hook's output into the session, so a lost report is
    better than a broken session. `adapter` names the tool whose mapping reads
    the payload; an `--event` word is merged in for a plugin that reports a
    documented event name rather than a payload field.
    """
    try:
        config = load()
        if config is None or config.get("paused") is True:
            return
        token = config.get("token")
        salt = config.get("salt")
        if not isinstance(token, str) or not isinstance(salt, str):
            return
        with _state_lock():
            values = load_state()
            _prune(values, now)
            if adapter == "claude":
                # Claude Code's hook payloads, timed and paired by the core.
                if not isinstance(payload, dict):
                    return
                session_id = payload.get("session_id")
                if not isinstance(session_id, str):
                    return
                session = session_hash(session_id, salt)
                entry = values["sessions"].get(session)
                if not isinstance(entry, dict):
                    entry = {}
                old_streak = int(entry.get("streak", 0))
                report = from_hook(payload, salt, now, values["starts"], old_streak)
                if report is None:
                    return
                name = payload.get("hook_event_name")
                tool = payload.get("tool_name")
                pending = values.get("permission")
                if name == "PermissionRequest":
                    values["permission"] = {"tool": tool, "time": now}
                elif isinstance(pending, dict) and pending.get("tool") == tool:
                    if report["event"] == "tool_started":
                        # The tool a PermissionRequest asked about then ran.
                        report["event"] = "allowed"
                        values["starts"][_tool_key(payload)] = now
                        values.pop("permission", None)
                    elif (report["event"] == "tool_done" and report.get("passed") is False
                          and _tool_key(payload) not in values["starts"]):
                        # It failed before running: the owner denied it.
                        report = {"session": session, "event": "denied", "ago_ms": 0}
                        values.pop("permission", None)
                if name == "PreToolUse" and report["event"] == "tool_started":
                    values["starts"][_tool_key(payload)] = now
                elif name in ("PostToolUse", "PostToolUseFailure"):
                    values["starts"].pop(_tool_key(payload), None)
            else:
                module = adapter_module(adapter)
                if module is None:
                    return
                body = dict(payload) if isinstance(payload, dict) else {}
                if event is not None:
                    body["event"] = event
                report = module.from_event(body, salt)
                if report is None:
                    return
                session = report.get("session")
                entry = values["sessions"].get(session)
                if not isinstance(entry, dict):
                    entry = {}
            # Send what has waited its window before adding this moment, so the
            # batch that goes is exactly what had queued, not this hook too.
            last = values.get("last_send")
            if isinstance(last, (int, float)) and now - last >= BATCH_SECONDS and values["queue"]:
                _flush_queue(config, values, now)
            elif not isinstance(last, (int, float)):
                values["last_send"] = now
            report["moment"] = now
            report["time"] = now
            values["queue"].append(report)
            entry = dict(entry)
            _counter(entry, report)
            values["sessions"][session] = entry
            if report["event"] in _FLUSH_WORDS:
                _flush_queue(config, values, now)
            save_state(values, now)
    except Exception:
        pass

def from_adapter(payload: Any, salt: str, adapter: str = "claude",
                 event: str | None = None) -> dict[str, Any] | None:
    """One report from an adapter, used by the dry run; the hook queues the same."""
    if adapter == "claude":
        return from_hook(payload, salt) if event is None else None
    module = adapter_module(adapter)
    if module is None:
        return None
    body = dict(payload) if isinstance(payload, dict) else {}
    if event is not None:
        body["event"] = event
    return module.from_event(body, salt)


# The watcher samples every five seconds and judges the CPU time used across the
# last ten seconds, so one 5-second burst does not read as a working session.
WATCH_EVERY = 5.0
WATCH_WINDOW = 10.0
WATCH_BUSY = 2.0
# Linux reports CPU time in clock ticks; ps reports it as [[dd-]hh:]mm:ss.
CPU_HZ = float(os.sysconf("SC_CLK_TCK")) if hasattr(os, "sysconf") else 100.0


def _proc_table() -> dict[int, tuple[str, float]]:
    """pid -> (command name, CPU seconds used), from /proc/<pid>/stat alone.

    Only the stat fields are read: no process command line, no shell settings,
    no working directory and no open file is opened.
    """
    table: dict[int, tuple[str, float]] = {}
    try:
        names = os.listdir("/proc")
    except OSError:
        return table
    for name in names:
        if not name.isdigit():
            continue
        try:
            text = Path("/proc", name, "stat").read_text()
        except OSError:
            continue
        opened, closed = text.find("("), text.rfind(")")
        if opened < 0 or closed <= opened:
            continue
        fields = text[closed + 2:].split()
        try:
            used = (int(fields[11]) + int(fields[12])) / CPU_HZ
        except (IndexError, ValueError):
            continue
        table[int(name)] = (text[opened + 1:closed], used)
    return table


def _cpu_seconds(value: str) -> float:
    """Seconds from ps's cputime field, written [[dd-]hh:]mm:ss."""
    days = 0.0
    if "-" in value:
        day, _, value = value.partition("-")
        days = float(day)
    parts = [float(one) for one in value.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0.0)
    return days * 86_400 + parts[0] * 3_600 + parts[1] * 60 + parts[2]


def _ps_table() -> dict[int, tuple[str, float]]:
    """The fallback table when /proc is absent: pid, command name, CPU time."""
    found = subprocess.run(
        ["ps", "-o", "pid=,comm=,time="], capture_output=True, text=True, check=False)
    table: dict[int, tuple[str, float]] = {}
    for line in found.stdout.splitlines():
        parts = line.split(None, 2)
        if len(parts) != 3 or not parts[0].isdigit():
            continue
        try:
            table[int(parts[0])] = (parts[1], _cpu_seconds(parts[2]))
        except ValueError:
            continue
    return table


def process_table() -> dict[int, tuple[str, float]]:
    """Every process's command name and CPU seconds used so far."""
    return _proc_table() if Path("/proc").is_dir() else _ps_table()


def watch(program: str, *, table: Any = None, sleep: Any = time.sleep,
          clock: Any = time.monotonic, every: float = WATCH_EVERY,
          window: float = WATCH_WINDOW, limit: int | None = None,
          send_event: Any = None) -> int:
    """Report working or idle for each process named `program`, one session each.

    CPU is each pid's own delta over a rolling ten-second window, so a process
    that was busy earlier reads idle after the window, and a new process starts
    at idle. A pid that disappears ends its session. `table`, `sleep`, `clock`,
    `limit` and `send_event` let a test drive a fake process table with no wait.
    """
    reader = table or process_table
    send = send_event or report
    sessions: dict[int, str] = {}
    history: dict[int, list[tuple[float, float]]] = {}
    busy: dict[int, bool] = {}
    ticks = 0
    while limit is None or ticks < limit:
        now = clock()
        current = reader()
        seen: set[int] = set()
        for pid, (comm, used) in current.items():
            if comm != program:
                continue
            seen.add(pid)
            session = sessions.setdefault(pid, f"{program}:{pid}")
            samples = history.setdefault(pid, [])
            samples.append((now, used))
            while len(samples) > 1 and samples[0][0] < now - window:
                samples.pop(0)
            first_time, first_used = samples[0]
            elapsed = now - first_time
            percent = (used - first_used) / elapsed * 100.0 if elapsed > 0 else 0.0
            working = percent > WATCH_BUSY
            if pid not in busy or busy[pid] != working:
                busy[pid] = working
                send(session, "working" if working else "idle")
        for pid in list(sessions):
            if pid not in seen:
                send(sessions.pop(pid), "session_ended")
                busy.pop(pid, None)
                history.pop(pid, None)
        ticks += 1
        if limit is not None and ticks >= limit:
            break
        sleep(every)
    return DONE


# What each tool's installer writes, and where the tool documents it.
HOME_PATHS = {
    "cursor": (".cursor", "hooks.json"),
    "opencode": (".config", "opencode", "plugin", "tribeira.js"),
    "codex": (".codex", "config.toml"),
}
CURSOR_EVENTS = (
    "sessionStart", "beforeSubmitPrompt", "afterAgentThought", "afterAgentResponse",
    "beforeShellExecution", "afterShellExecution", "beforeMCPExecution",
    "afterMCPExecution", "beforeReadFile", "afterFileEdit", "stop", "sessionEnd",
)


def _tool_path(tool: str, home: Path) -> Path:
    """The config file one tool documents, under `home`."""
    return home.joinpath(*HOME_PATHS[tool])


def _python() -> str:
    """The interpreter running this, so a Windows hook never needs `python3`."""
    return sys.executable or "python3"


def _js_text(value: str) -> str:
    """A path as the inside of a JavaScript string, backslashes escaped.

    Windows paths carry backslashes: written raw into OpenCode's plugin they
    became escape sequences, and json.dumps is the one escaping both that
    language and TOML accept.
    """
    return json.dumps(value)[1:-1]


def _toml_string(value: str) -> str:
    """A path as a complete TOML basic string, quotes included."""
    return json.dumps(value)


def _cursor_handlers(script: Path) -> list[dict[str, str]]:
    return [{"command": f'"{_python()}" "{script}" hook --adapter cursor'}]


def _ours(handler: Any) -> bool:
    """Whether a Cursor handler is this connector's."""
    command = handler.get("command") if isinstance(handler, dict) else None
    return isinstance(command, str) and "tribeira_connector.py" in command


def _write_text(path: Path, text: str) -> None:
    """Write a config through a temporary name and a rename."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    partial.write_text(text)
    os.replace(partial, path)


def _backup(path: Path) -> None:
    """Keep the old file beside the new one before it is replaced."""
    if path.is_file():
        shutil.copy2(path, path.with_name(path.name + ".bak"))


def install(tool: str, home: Path, dry_run: bool = False) -> int:
    """Write one tool's documented config entry, keeping a backup of the old file."""
    if tool not in HOME_PATHS:
        print(f"Unknown tool: {tool}")
        return REFUSED
    path = _tool_path(tool, home)
    script = Path(__file__).resolve()
    if tool == "cursor":
        old = json.loads(path.read_text()) if path.is_file() else {}
        hooks = old.setdefault("hooks", {})
        for event in CURSOR_EVENTS:
            kept = [one for one in hooks.get(event, []) if not _ours(one)]
            hooks[event] = kept + _cursor_handlers(script)
        text = json.dumps(old, indent=2) + "\n"
    elif tool == "opencode":
        text = ((ADAPTERS / "opencode" / "tribeira.js").read_text()
                .replace("__TRIBEIRA_CONNECTOR__", _js_text(str(script)))
                .replace("__TRIBEIRA_PYTHON__", _js_text(_python())))
    else:
        text = _codex_text(path.read_text() if path.is_file() else "", script)
    if dry_run:
        print(text, end="")
        return DONE
    _backup(path)
    _write_text(path, text)
    print(f"Installed {tool} in {path}.")
    return DONE


CODEX_NOTIFY = re.compile(r"^\s*notify\s*=")


def _codex_notification(script: Path) -> str:
    """The exact top-level assignment this installer owns."""
    notify = script.parent / "adapters/codex/notify.py"
    return f"notify = [{_toml_string(_python())}, {_toml_string(str(notify))}]"


def _codex_ours(old: str, script: Path) -> bool:
    """Whether a top-level notify assignment names this connector's program."""
    notify = _codex_notification(script)
    prefix, marker = notify.split("=", 1)
    return bool(re.fullmatch(
        re.escape(prefix) + r"\s*=\s*" + re.escape(marker.strip()) + r"\s*(?:#.*)?",
        old))


def _codex_top_level(lines: list[str]) -> slice:
    """The lines before the first table, where Codex expects its notify key."""
    end = next((index for index, line in enumerate(lines)
                if line.lstrip().startswith("[")), len(lines))
    return slice(0, end)


def _codex_text(old: str, script: Path) -> str:
    """Put notify at the top level, ahead of every existing TOML table."""
    lines = old.splitlines()
    top = _codex_top_level(lines)
    kept = [line for line in lines[top] if not CODEX_NOTIFY.match(line)]
    return "\n".join([*kept, _codex_notification(script), *lines[top.stop:]]) + "\n"


def uninstall(tool: str, home: Path) -> int:
    """Remove exactly the entry install wrote; other entries and keys stay."""
    if tool not in HOME_PATHS:
        print(f"Unknown tool: {tool}")
        return REFUSED
    path = _tool_path(tool, home)
    if not path.is_file():
        print(f"No {tool} entry to remove.")
        return DONE
    if tool == "opencode":
        path.unlink()
        print(f"Removed {tool} from {path.parent}.")
        return DONE
    if tool == "cursor":
        old = json.loads(path.read_text())
        hooks = old.get("hooks", {})
        for event in list(hooks):
            kept = [one for one in hooks[event] if not _ours(one)]
            if kept:
                hooks[event] = kept
            else:
                del hooks[event]
        text = json.dumps(old, indent=2) + "\n"
    else:
        lines = path.read_text().splitlines()
        top = _codex_top_level(lines)
        script = Path(__file__).resolve()
        kept = [line for line in lines[top] if not _codex_ours(line, script)]
        kept.extend(lines[top.stop:])
        text = "\n".join(kept) + ("\n" if kept else "")
    _backup(path)
    _write_text(path, text)
    print(f"Removed {tool} from {path}.")
    return DONE



def _report_args(argv: list[str]) -> tuple[str, str] | None:
    """The --session and --event of a report, or None if malformed."""
    session: str | None = None
    event: str | None = None
    index = 0
    while index < len(argv):
        flag = argv[index]
        if flag not in ("--session", "--event") or index + 1 >= len(argv):
            print(f"Unknown option: {flag}")
            return None
        value = argv[index + 1]
        index += 2
        if flag == "--session":
            session = value
        else:
            event = value
    if session is None or event is None:
        print("report needs --session and --event.")
        return None
    return session, event


def report(session: str, event: str) -> int:
    """Send one state report from explicit arguments, for another tool's hook."""
    config = load()
    if config is None or config.get("paused") is True:
        return NOT_PAIRED
    token = config.get("token")
    salt = config.get("salt")
    if not isinstance(token, str) or not isinstance(salt, str):
        return NOT_PAIRED
    body: dict[str, Any] = {
        "session": session_hash(session, salt), "event": event, "ago_ms": 0}
    timeout = END_TIMEOUT if event == "session_ended" else TIMEOUT
    try:
        return DONE if _send_state(config, {"reports": [body]}, timeout) == 200 else REFUSED
    except Exception:
        return REFUSED


def _read_payload() -> Any:
    """The hook object on standard input, or None when it cannot be read."""
    try:
        return json.loads(sys.stdin.read())
    except Exception:
        return None


def wait_for_token(server: str, device_code: str, label: str, wait: float,
                   sleep: Any, clock: Any) -> tuple[str | None, int]:
    """Poll /api/local/pair every 3 seconds until approved or `wait` runs out.

    Answers the token and 200 on approval, (None, 0) at the deadline, and
    (None, status) when the server refused the code. The sleep and clock are
    parameters so a test never waits.
    """
    url = server.rstrip("/") + "/api/local/pair"
    deadline = clock() + wait
    while clock() < deadline:
        status, body = send(
            "POST", url, {"device_code": device_code, "label": label}, None)
        if status != 200:
            # An expired or cancelled code, a guess refused, or no server: it
            # cannot become approved by asking again, so stop at once.
            return None, status
        if body.get("status") == "approved":
            token = body.get("token")
            return (token if isinstance(token, str) else None), status
        if body.get("status") != "pending":
            return None, status
        sleep(min(POLL, max(0.0, deadline - clock())))
    return None, 0


def _allowed_server(server: str) -> bool:
    """Pair only over https, or over http to this machine."""
    parts = urllib.parse.urlsplit(server)
    if parts.scheme == "https":
        return True
    return parts.scheme == "http" and (parts.hostname or "") in LOCAL_HOSTS


def _pair_args(argv: list[str]) -> tuple[str, str, float, bool] | None:
    """The --server, --label, --wait and --approved of a pair command."""
    server: str | None = None
    label = "my machine"
    wait = DEFAULT_WAIT
    approved = False
    index = 0
    while index < len(argv):
        flag = argv[index]
        if flag == "--approved":
            approved = True
            index += 1
            continue
        if flag not in ("--server", "--label", "--wait") or index + 1 >= len(argv):
            print(f"Unknown option: {flag}")
            return None
        value = argv[index + 1]
        index += 2
        if flag == "--server":
            server = value
        elif flag == "--label":
            label = value
        else:
            try:
                wait = float(value)
            except ValueError:
                print(f"Not a number: {value}")
                return None
    if server is None:
        print("pair needs --server URL.")
        return None
    return server, label, wait, approved


def pair(server: str, label: str, wait: float, sleep: Any, clock: Any,
         approved: bool = False) -> int:
    """Start a device sign-in (or take an approved one), wait, save the token.

    With --approved the desktop app has already started and approved the login,
    and writes its device code to standard input: never argv, where another
    process could see it.
    """
    server = server.rstrip("/")
    if not _allowed_server(server):
        print(f"Refusing {server}: use https, or http only to localhost.")
        return REFUSED
    if approved:
        device_code = sys.stdin.read().strip()
        if not device_code:
            print("pair --approved needs the device code on standard input.")
            return REFUSED
    else:
        status, body = send("POST", server + "/api/device/start", None, None)
        if status != 200:
            if status:
                print(f"The server answered {status}.")
            else:
                print(f"Could not reach {server}.")
            return REFUSED
        user_code = body.get("user_code")
        device_code = body.get("device_code")
        if not isinstance(user_code, str) or not isinstance(device_code, str):
            print("The server answered an unexpected sign-in.")
            return REFUSED
        print(f"Type this code on the Account screen, under Connect a terminal: {user_code}")
    token, last = wait_for_token(server, device_code, label, wait, sleep, clock)
    if token is None:
        if last:
            print(f"The server answered {last}.")
        else:
            print("Timed out waiting for approval.")
        return REFUSED
    config = load() or {}
    if not isinstance(config.get("salt"), str):
        config["salt"] = secrets.token_hex(16)
    config.update({"server": server, "token": token, "paused": False})
    save(config)
    print(f'Paired as "{label}".')
    return DONE


def status() -> int:
    """Print the server, whether this machine is paired and whether it is paused."""
    config = load()
    token = None if config is None else config.get("token")
    if not isinstance(token, str):
        print("Not paired.")
        return NOT_PAIRED
    server = str(config.get("server", ""))
    code, body = send("GET", "/api/local/me", None, token)
    if code == 200 and body.get("paired") is True:
        state = "paused" if config.get("paused") else "not paused"
        print(f'Paired to {server} as "{body.get("label")}"; {state}.')
        return DONE
    if code == 401:
        print("Not paired: this machine is no longer accepted.")
        return NOT_PAIRED
    if code == 200:
        print("Not paired: this machine is awaiting approval.")
        return NOT_PAIRED
    if code == 0:
        print(f"Could not reach {server}.")
        return REFUSED
    print(f"The server answered {code}.")
    return REFUSED


def set_paused(paused: bool) -> int:
    """Set the paused flag in the config; a machine without a token is not paired."""
    config = load()
    if config is None or not isinstance(config.get("token"), str):
        print("Not paired.")
        return NOT_PAIRED
    config["paused"] = paused
    save(config)
    print("Paused." if paused else "Resumed.")
    return DONE


def forget() -> int:
    """Delete the config file: the machine has to pair again."""
    path = config_path()
    if not path.exists():
        print("Nothing to forget.")
        return DONE
    path.unlink()
    print("Forgotten this machine's pairing.")
    return DONE


def _hook_args(argv: list[str]) -> tuple[Any, str, str | None, bool] | None:
    """The optional JSON payload, adapter, event name and --dry-run of a hook."""
    payload: Any = None
    adapter = "claude"
    event: str | None = None
    dry_run = False
    index = 0
    while index < len(argv):
        flag = argv[index]
        if flag == "--dry-run":
            dry_run = True
            index += 1
        elif flag in ("--adapter", "--event") and index + 1 < len(argv):
            value = argv[index + 1]
            index += 2
            if flag == "--adapter":
                adapter = value
            else:
                event = value
        elif flag.startswith("{"):
            try:
                payload = json.loads(flag)
            except ValueError:
                print("The payload is not JSON.")
                return None
            index += 1
        else:
            print(f"Unknown option: {flag}")
            return None
    return payload, adapter, event, dry_run


def _tool_args(argv: list[str]) -> tuple[str, bool] | None:
    """The --tool and optional --dry-run of install or uninstall."""
    tool: str | None = None
    dry_run = False
    index = 0
    while index < len(argv):
        flag = argv[index]
        if flag == "--dry-run":
            dry_run = True
            index += 1
        elif flag == "--tool" and index + 1 < len(argv):
            tool = argv[index + 1]
            index += 2
        else:
            print(f"Unknown option: {flag}")
            return None
    if tool is None:
        print("--tool cursor|opencode|codex is needed.")
        return None
    return tool, dry_run


def _program_args(argv: list[str]) -> str | None:
    """The --program NAME of watch."""
    if len(argv) == 2 and argv[0] == "--program":
        return argv[1]
    print("watch needs --program NAME.")
    return None


def main(argv: list[str], *, sleep: Any = time.sleep, clock: Any = time.monotonic,
         wall: Any = time.time) -> int:
    """Run one command; the clocks reach the pairing wait and the hook for tests."""
    if not argv:
        return DONE
    command, rest = argv[0], argv[1:]
    if command == "hook":
        selected = _hook_args(rest)
        if selected is None:
            return REFUSED
        extra, adapter, event, dry_run = selected
        payload = extra if extra is not None else _read_payload()
        if dry_run:
            config = load()
            salt = "dry-run"
            if config is not None and isinstance(config.get("salt"), str):
                salt = config["salt"]
            answer = from_adapter(payload, salt, adapter, event)
            if answer is not None:
                print(json.dumps({"reports": [answer]}))
        else:
            hook(payload, wall(), adapter, event)
        return DONE
    if command == "pair":
        selected = _pair_args(rest)
        if selected is None:
            return REFUSED
        server, label, wait, approved = selected
        return pair(server, label, wait, sleep, clock, approved)
    if command == "report":
        selected = _report_args(rest)
        if selected is None:
            return REFUSED
        return report(*selected)
    if command == "status":
        return status()
    if command == "pause":
        return set_paused(True)
    if command == "resume":
        return set_paused(False)
    if command == "forget":
        return forget()
    if command == "watch":
        program = _program_args(rest)
        if program is None:
            return REFUSED
        return watch(program, sleep=sleep, clock=clock)
    if command in ("install", "uninstall"):
        selected = _tool_args(rest)
        if selected is None:
            return REFUSED
        tool, dry_run = selected
        if command == "install":
            return install(tool, Path.home(), dry_run)
        return uninstall(tool, Path.home())
    print(f"Unknown command: {command}")
    return REFUSED


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
