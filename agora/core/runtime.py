"""Session runtime: the pieces a mature coding agent needs beyond read/write.

A shell tool alone stalls on real engineering work: a backend task needs a
server that keeps running across turns while the agent probes it, and a 3D
task needs a second process that re-opens the artefact and measures it.
Everything here is session-scoped, lives in ``ToolContext.state`` and is torn
down when the kernel finishes, so nothing leaks between runs.

Tools contributed to every session:

* ``ProcessStart`` / ``ProcessLogs`` / ``ProcessStop`` / ``ProcessList`` -
  background processes (dev servers, watchers) with their own log files.
* ``HttpRequest`` - a structured HTTP probe that returns status, headers and
  body instead of asking the model to parse curl output.
* ``SqliteQuery`` - read-only by default; writes need an explicit flag.

Helpers used by the kernel before the first turn:

* ``project_instructions`` - AGENTS.md / CLAUDE.md from the workspace upward.
* ``detect_checks`` - the commands a project itself uses to verify work.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .devtools import DevTool, ToolContext, is_destructive_command

PROCESS_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,39}$")
MAX_HTTP_BODY = 6000
MAX_SQL_ROWS = 200
INSTRUCTION_FILES = ("AGENTS.md", "CLAUDE.md", ".agora/INSTRUCTIONS.md")
MAX_INSTRUCTION_CHARS = 8000


# --------------------------------------------------------------------------
# subprocess helper (shared with domaintools)
# --------------------------------------------------------------------------

def run_argv(argv: List[str], cwd: Path, timeout: float, env: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Run argv in its own process group; kill the whole group on timeout."""
    started = time.time()
    try:
        proc = subprocess.Popen(
            argv,
            cwd=str(cwd),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
    except OSError as exc:
        return {
            "returncode": 127,
            "stdout": "",
            "stderr": "%s: %s" % (type(exc).__name__, exc),
            "seconds": 0.0,
            "timed_out": False,
            "spawn_error": True,
        }
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
        return {
            "returncode": proc.returncode,
            "stdout": stdout or "",
            "stderr": stderr or "",
            "seconds": round(time.time() - started, 2),
            "timed_out": False,
        }
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        stdout, stderr = proc.communicate()
        return {
            "returncode": 124,
            "stdout": stdout or "",
            "stderr": stderr or "",
            "seconds": round(time.time() - started, 2),
            "timed_out": True,
        }


# --------------------------------------------------------------------------
# background processes
# --------------------------------------------------------------------------

@dataclass
class ManagedProcess:
    name: str
    command: str
    cwd: str
    proc: Any
    log_path: Path
    started: float = field(default_factory=time.time)

    def alive(self) -> bool:
        return self.proc.poll() is None

    def status(self) -> str:
        return "running" if self.alive() else "exited(%s)" % self.proc.returncode


class ProcessTable:
    """Background processes owned by one kernel session, logs outside the workspace."""

    def __init__(self, root: Optional[Path] = None):
        self.root = Path(root or tempfile.mkdtemp(prefix="agora-proc-"))
        self.root.mkdir(parents=True, exist_ok=True)
        self.items: Dict[str, ManagedProcess] = {}

    def start(self, name: str, command: str, cwd: Path, env: Optional[Dict[str, str]] = None, settle: float = 0.35) -> ManagedProcess:
        old = self.items.get(name)
        if old is not None and old.alive():
            raise RuntimeError("process %r is already running (pid %d); stop it first or pick another name" % (name, old.proc.pid))
        log_path = self.root / ("%s.log" % name)
        handle = log_path.open("wb")
        merged = dict(os.environ)
        if env:
            merged.update({str(k): str(v) for k, v in env.items()})
        proc = subprocess.Popen(
            command,
            shell=True,
            cwd=str(cwd),
            stdout=handle,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
            env=merged,
        )
        handle.close()
        item = ManagedProcess(name=name, command=command, cwd=str(cwd), proc=proc, log_path=log_path)
        self.items[name] = item
        if settle:
            time.sleep(settle)
        return item

    def logs(self, name: str, tail_chars: int = 4000) -> str:
        item = self.items.get(name)
        if item is None:
            return ""
        try:
            text = item.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        return text[-tail_chars:] if len(text) > tail_chars else text

    def stop(self, name: str, timeout: float = 4.0) -> bool:
        item = self.items.get(name)
        if item is None:
            return False
        if item.alive():
            try:
                os.killpg(item.proc.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass
            try:
                item.proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(item.proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
                try:
                    item.proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    pass
        return not item.alive()

    def stop_all(self) -> None:
        for name in list(self.items):
            self.stop(name)

    def listing(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": item.name,
                "status": item.status(),
                "pid": item.proc.pid,
                "command": item.command[:160],
                "log": str(item.log_path),
            }
            for item in self.items.values()
        ]


def _table(ctx: ToolContext) -> ProcessTable:
    table = ctx.state.get("processes")
    if table is None:
        table = ProcessTable()
        ctx.state["processes"] = table
    return table


def tool_process_start(args: Dict[str, Any], ctx: ToolContext) -> str:
    if ctx.state.get("container_runner") is not None:
        return (
            "Error: ProcessStart is disabled in --sandbox mode because it would run on the host. "
            "Use Bash (it already runs inside the disposable container), or run the agent without --sandbox."
        )
    name = str(args.get("name") or "").strip()
    command = str(args.get("command") or "").strip()
    if not name:
        return "Error: name is required (e.g. 'server')"
    if not PROCESS_NAME_RE.match(name):
        return "Error: name must be letters, digits, _, . or - (max 40 chars), got %r" % name
    if not command:
        return "Error: command is required"
    if is_destructive_command(command) and not ctx.state.get("destructive_granted"):
        return "Error: this command is destructive and was not authorised. Call Talos to request the bronze seal."
    cwd = ctx.resolve(str(args.get("cwd") or "."))
    if not cwd.exists():
        return "Error: working directory does not exist: %s" % cwd
    env = args.get("env") if isinstance(args.get("env"), dict) else None
    table = _table(ctx)
    try:
        item = table.start(name, command, cwd, env=env)
    except (RuntimeError, OSError) as exc:
        return "Error: %s" % exc
    tail = table.logs(name, 1200).strip()
    lines = ["[%s] %s (pid %d)" % (item.status(), item.command[:200], item.proc.pid), "log: %s" % item.log_path]
    if tail:
        lines.append("output so far:\n%s" % tail)
    if not item.alive():
        lines.append("The process exited immediately; read the output above before continuing.")
    else:
        lines.append("It keeps running while you work. Use ProcessLogs to read output and ProcessStop to end it.")
    return "\n".join(lines)


def tool_process_logs(args: Dict[str, Any], ctx: ToolContext) -> str:
    name = str(args.get("name") or "").strip()
    table = _table(ctx)
    item = table.items.get(name)
    if item is None:
        known = ", ".join(sorted(table.items)) or "(none)"
        return "Error: no process named %r. Known processes: %s" % (name, known)
    tail_chars = max(200, min(20000, int(args.get("tail_chars") or 4000)))
    text = table.logs(name, tail_chars).strip()
    header = "[%s] %s" % (item.status(), item.name)
    return header + "\n" + (text or "(no output yet)")


def tool_process_stop(args: Dict[str, Any], ctx: ToolContext) -> str:
    name = str(args.get("name") or "").strip()
    table = _table(ctx)
    item = table.items.get(name)
    if item is None:
        known = ", ".join(sorted(table.items)) or "(none)"
        return "Error: no process named %r. Known processes: %s" % (name, known)
    stopped = table.stop(name)
    tail = table.logs(name, 600).strip()
    text = "[%s] %s" % ("stopped" if stopped else "still running", name)
    if tail:
        text += "\nlast output:\n" + tail
    return text


def tool_process_list(args: Dict[str, Any], ctx: ToolContext) -> str:
    rows = _table(ctx).listing()
    if not rows:
        return "No background processes in this session."
    return "\n".join("%-12s %-14s pid=%-6s %s" % (r["name"], r["status"], r["pid"], r["command"]) for r in rows)


# --------------------------------------------------------------------------
# HTTP probe
# --------------------------------------------------------------------------

def tool_http(args: Dict[str, Any], ctx: ToolContext) -> str:
    url = str(args.get("url") or "").strip()
    method = str(args.get("method") or "GET").upper()
    if not url:
        return "Error: url is required (e.g. http://127.0.0.1:8000/charges)"
    if "://" not in url:
        url = "http://" + url
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https"):
        return "Error: only http and https URLs are supported, got %r" % parsed.scheme
    if method not in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"):
        return "Error: unsupported method %r" % method
    headers: Dict[str, str] = {"Accept": "application/json, text/plain, */*"}
    for key, value in (args.get("headers") or {}).items():
        headers[str(key)] = str(value)
    data: Optional[bytes] = None
    if args.get("json") is not None:
        data = json.dumps(args["json"]).encode("utf-8")
        headers.setdefault("Content-Type", "application/json")
    elif args.get("data") is not None:
        data = str(args["data"]).encode("utf-8")
    timeout = max(1.0, min(120.0, float(args.get("timeout") or 15)))
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    started = time.time()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = response.status
            reason = response.reason
            raw = response.read()
            resp_headers = dict(response.headers.items())
    except urllib.error.HTTPError as exc:
        status = exc.code
        reason = exc.reason
        raw = exc.read()
        resp_headers = dict((exc.headers or {}).items())
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        detail = getattr(exc, "reason", exc)
        return (
            "Error: could not reach %s (%s). Is the server running? Start it with ProcessStart, "
            "then read its output with ProcessLogs." % (url, detail)
        )
    elapsed = time.time() - started
    text = raw.decode("utf-8", errors="replace")
    if args.get("json") is not None or "json" in str(resp_headers.get("Content-Type", "")).lower():
        try:
            text = json.dumps(json.loads(text), ensure_ascii=False, indent=1)
        except ValueError:
            pass
    if len(text) > MAX_HTTP_BODY:
        text = text[:MAX_HTTP_BODY] + "\n...[body truncated; %d chars total]" % len(text)
    lines = ["HTTP %d %s (%.2fs)" % (status, reason, elapsed)]
    for key in ("Content-Type", "Content-Length", "Location", "Retry-After"):
        if key in resp_headers:
            lines.append("%s: %s" % (key, resp_headers[key]))
    if text:
        lines.append("")
        lines.append(text)
    return "\n".join(lines)


# --------------------------------------------------------------------------
# SQLite inspection
# --------------------------------------------------------------------------

READ_ONLY_PREFIXES = ("SELECT", "PRAGMA", "EXPLAIN", "WITH", "VALUES")


def tool_sqlite(args: Dict[str, Any], ctx: ToolContext) -> str:
    db = ctx.resolve(str(args.get("db") or ""))
    sql = str(args.get("sql") or "").strip()
    if not str(args.get("db") or "").strip():
        return "Error: db is required (path to the SQLite file)"
    if not sql:
        return "Error: sql is required"
    write = bool(args.get("write"))
    if not db.exists() and not write:
        return "Error: database does not exist: %s" % db
    first = sql.lstrip("( \n\t").split(None, 1)[0].upper() if sql.strip() else ""
    if not write and first not in READ_ONLY_PREFIXES:
        return (
            "Error: %s is not a read-only statement. Set write=true only when the task needs the database "
            "mutated; inspection should stay read-only." % first
        )
    params = args.get("params") or []
    if not isinstance(params, list):
        return "Error: params must be a JSON array"
    try:
        conn = sqlite3.connect(str(db), timeout=5.0)
        try:
            if not write:
                conn.execute("PRAGMA query_only = ON")
            cur = conn.execute(sql, tuple(params))
            if cur.description is None:
                conn.commit()
                return "OK: %d row(s) affected" % cur.rowcount
            columns = [d[0] for d in cur.description]
            rows = cur.fetchmany(MAX_SQL_ROWS + 1)
            conn.commit()
        finally:
            conn.close()
    except sqlite3.Error as exc:
        return "Error: SQLite %s: %s" % (type(exc).__name__, exc)
    truncated = len(rows) > MAX_SQL_ROWS
    rows = rows[:MAX_SQL_ROWS]
    payload = [dict(zip(columns, row)) for row in rows]
    header = "%d row(s) from %s" % (len(payload), db.name)
    if truncated:
        header += " (first %d shown)" % MAX_SQL_ROWS
    return header + "\n" + json.dumps(payload, ensure_ascii=False, default=str, indent=1)


# --------------------------------------------------------------------------
# workspace conventions and detected checks
# --------------------------------------------------------------------------

def project_instructions(working_dir: Path, max_chars: int = MAX_INSTRUCTION_CHARS) -> str:
    """AGENTS.md / CLAUDE.md from the workspace and its ancestors (nearest wins)."""
    root = Path(working_dir).resolve()
    found: List[Tuple[Path, str]] = []
    seen = set()
    for folder in [root] + list(root.parents):
        for name in INSTRUCTION_FILES:
            path = folder / name
            if not path.is_file() or path.resolve() in seen:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                continue
            if text:
                seen.add(path.resolve())
                found.append((path, text))
        if len(found) >= 3:
            break
        if (folder / ".git").exists():
            break
    if not found:
        return ""
    parts = []
    budget = max_chars
    for path, text in found:
        try:
            label = str(path.relative_to(root))
        except ValueError:
            label = str(path)
        if len(text) > budget:
            text = text[:budget] + "\n...[truncated]"
        parts.append("--- %s ---\n%s" % (label, text))
        budget -= len(text)
        if budget <= 200:
            break
    return "\n\n".join(parts)


def detect_checks(working_dir: Path) -> List[str]:
    """Best guess at the project's own verification command(s), most specific first."""
    root = Path(working_dir)
    checks: List[str] = []
    py_files = list(root.glob("*.py"))
    if (root / "pyproject.toml").exists() or (root / "pytest.ini").exists() or (root / "tox.ini").exists() or (root / "setup.py").exists() or (root / "setup.cfg").exists():
        test_dir = (root / "tests").is_dir()
        root_tests = [p.name for p in py_files if p.name.startswith("test_")]
        if test_dir:
            checks.append("python3 -m unittest discover -s tests -v")
        elif root_tests:
            checks.append("python3 -m unittest discover -v")
    elif py_files and any(p.name.startswith("test_") or p.name.endswith("_test.py") for p in py_files):
        checks.append("python3 -m unittest discover -v")
    if (root / "package.json").exists():
        try:
            pkg = json.loads((root / "package.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pkg = {}
        script = str((pkg.get("scripts") or {}).get("test") or "")
        if script and "no test specified" not in script:
            checks.append("npm test")
    if (root / "Cargo.toml").exists():
        checks.append("cargo test")
    if (root / "go.mod").exists():
        checks.append("go test ./...")
    makefile = root / "Makefile"
    if makefile.is_file():
        try:
            if re.search(r"^test\s*:", makefile.read_text(encoding="utf-8", errors="replace"), re.MULTILINE):
                checks.append("make test")
        except OSError:
            pass
    if (root / "project.godot").exists() and shutil.which("godot"):
        checks.append("godot --headless --path . --quit-after 2")
    return checks[:3]


def workspace_brief(working_dir: Path) -> str:
    """Extra orientation appended to the system prompt before the first turn."""
    blocks: List[str] = []
    instructions = project_instructions(working_dir)
    if instructions:
        blocks.append("Project instructions (follow them unless the user overrides):\n" + instructions)
    checks = detect_checks(working_dir)
    if checks:
        blocks.append(
            "Project checks detected (run them after editing, and do not claim success before they pass): "
            + "; ".join("`%s`" % c for c in checks)
        )
    return "\n\n".join(blocks)


# --------------------------------------------------------------------------
# tool registry
# --------------------------------------------------------------------------

def runtime_tools() -> List[DevTool]:
    return [
        DevTool(
            name="ProcessStart",
            description=(
                "Start a long-running command in the background (dev server, watcher) with its output in a log file. "
                "It keeps running between tool calls; read output with ProcessLogs and end it with ProcessStop."
            ),
            schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Short handle, e.g. 'server' or 'worker'"},
                    "command": {"type": "string", "description": "Shell command to run in the background"},
                    "cwd": {"type": "string", "description": "Working directory (defaults to the project root)"},
                    "env": {"type": "object", "description": "Extra environment variables"},
                },
                "required": ["name", "command"],
            },
            handler=tool_process_start,
        ),
        DevTool(
            name="ProcessLogs",
            description="Read the output so far from a background process started with ProcessStart.",
            schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "tail_chars": {"type": "integer", "description": "How many trailing characters to return (default 4000)"},
                },
                "required": ["name"],
            },
            handler=tool_process_logs,
            read_only=True,
        ),
        DevTool(
            name="ProcessStop",
            description="Stop a background process started with ProcessStart (whole process group).",
            schema={"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]},
            handler=tool_process_stop,
        ),
        DevTool(
            name="ProcessList",
            description="List the background processes in this session and whether they are still running.",
            schema={"type": "object", "properties": {}},
            handler=tool_process_list,
            read_only=True,
        ),
        DevTool(
            name="HttpRequest",
            description=(
                "Make one HTTP request and return status, key headers and body. Use it to exercise a real server "
                "(start it with ProcessStart first) instead of hand-parsing curl output."
            ),
            schema={
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Full URL, e.g. http://127.0.0.1:8000/charges"},
                    "method": {"type": "string", "enum": ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]},
                    "json": {"description": "JSON body (object/array) sent with Content-Type: application/json"},
                    "data": {"type": "string", "description": "Raw body when it is not JSON"},
                    "headers": {"type": "object", "description": "Extra request headers, e.g. Authorization"},
                    "timeout": {"type": "number", "description": "Seconds, default 15"},
                },
                "required": ["url"],
            },
            handler=tool_http,
        ),
        DevTool(
            name="SqliteQuery",
            description=(
                "Run one SQL statement against a SQLite file and return rows as JSON. Read-only unless write=true; "
                "use it to check the stored state after driving the service, not to guess what it wrote."
            ),
            schema={
                "type": "object",
                "properties": {
                    "db": {"type": "string", "description": "Path to the SQLite database file"},
                    "sql": {"type": "string", "description": "SQL statement, e.g. SELECT id, amount FROM charges"},
                    "params": {"type": "array", "description": "Bind parameters for ? placeholders"},
                    "write": {"type": "boolean", "description": "Allow INSERT/UPDATE/DELETE (default false)"},
                },
                "required": ["db", "sql"],
            },
            handler=tool_sqlite,
        ),
    ]
