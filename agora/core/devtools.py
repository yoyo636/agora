"""Built-in developer tools.

These are the agent's hands for real software work. They follow the same
contract Claude Code uses, because that contract is what language models have
been trained against: a file read returns numbered lines, an edit must match
exactly one place and says so loudly when it does not, a grep returns
``file:line`` hits, and a bash command runs in the project directory.

Two of them are Agora's own and do not exist in other agents:

* ``Forge``  - the model asks for a new tool to be minted mid-session. It is
  forged, self-tested on the touchstone and checked against the regression
  suite before it is allowed to exist.
* ``Talos``  - the bronze guardian: destructive work is refused until the
  owner stamps the bronze seal.
"""

from __future__ import annotations

import fnmatch
import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import proc as proc_mod

MAX_READ_LINES = 2000
MAX_OUTPUT = 30000

TEST_FILE_RE = re.compile(r"(^|/)(test_.*|.*_test)\.py$|(^|/)tests?/", re.IGNORECASE)


def _test_file_protected(path: Path, ctx: "ToolContext") -> bool:
    return bool(ctx.state.get("protect_tests")) and bool(TEST_FILE_RE.search(str(path)))


@dataclass
class DevTool:
    name: str
    description: str
    schema: Dict[str, Any]
    handler: Callable[[Dict[str, Any], "ToolContext"], str]
    read_only: bool = False
    destructive: bool = False

    def as_openai_schema(self) -> Dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.schema,
            },
        }


@dataclass
class ToolContext:
    working_dir: Path
    agent: Any = None
    state: Dict[str, Any] = field(default_factory=dict)
    todos: List[Dict[str, Any]] = field(default_factory=list)

    def resolve(self, path: str) -> Path:
        p = Path(path).expanduser()
        if not p.is_absolute():
            p = self.working_dir / p
        return p


def _err(message: str) -> str:
    return "Error: " + message


# --------------------------------------------------------------------------
# Read
# --------------------------------------------------------------------------

def tool_read(args: Dict[str, Any], ctx: ToolContext) -> str:
    path = ctx.resolve(args.get("file_path", ""))
    if not path.exists():
        return _err("File does not exist: %s" % path)
    if path.is_dir():
        return _err("Path is a directory, not a file: %s" % path)
    try:
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return _err("Cannot read %s: %s" % (path, exc))
    lines = raw.splitlines()
    total = len(lines)
    offset = max(1, int(args.get("offset") or 1))
    limit = int(args.get("limit") or MAX_READ_LINES)
    limit = min(limit, MAX_READ_LINES)
    end = min(total, offset - 1 + limit)
    chunk = lines[offset - 1:end]
    body = "\n".join("%d\t%s" % (offset + i, line) for i, line in enumerate(chunk))
    if end < total:
        body += "\n\n[File has %d more lines. Use offset=%d to continue.]" % (total - end, end + 1)
    return body


# --------------------------------------------------------------------------
# Write
# --------------------------------------------------------------------------

def tool_write(args: Dict[str, Any], ctx: ToolContext) -> str:
    path = ctx.resolve(args.get("file_path", ""))
    content = args.get("content")
    if content is None:
        return _err("content is required")
    if _test_file_protected(path, ctx):
        return _err(
            "Refused: this task is to make the tests pass, and %s is a test file. "
            "Tests state the expected behaviour and are the specification. "
            "Do not rewrite the test; change the code under test so its assertion holds." % path
        )
    existed = path.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return "Wrote %d lines to %s%s" % (len(content.splitlines()), path, "" if existed else " (created)")


# --------------------------------------------------------------------------
# Edit
# --------------------------------------------------------------------------

def tool_edit(args: Dict[str, Any], ctx: ToolContext) -> str:
    path = ctx.resolve(args.get("file_path", ""))
    old = args.get("old_string")
    new = args.get("new_string")
    line_start = args.get("line_start")
    if new is None or (old is None and line_start is None):
        return _err("old_string and new_string are required (or line_start and new_string)")
    if not path.exists():
        return _err("File does not exist: %s" % path)
    if _test_file_protected(path, ctx):
        return _err(
            "Refused: this task is to make the tests pass, and %s is a test file. "
            "Tests state the expected behaviour and are the specification. "
            "Do not edit the test; change the code under test so its assertion holds." % path
        )
    text = path.read_text(encoding="utf-8", errors="replace")
    if old is None and line_start is not None:
        lines = text.splitlines(keepends=True)
        start = max(1, int(line_start))
        end = int(args.get("line_end") or start)
        if start > len(lines):
            return _err("line_start %d is beyond the end of %s (%d lines)" % (start, path, len(lines)))
        end = min(end, len(lines))
        block = "".join(lines[start - 1:end])
        replacement = new
        if block.endswith("\n") and not replacement.endswith("\n"):
            replacement += "\n"
        updated = "".join(lines[: start - 1]) + replacement + "".join(lines[end:])
        path.write_text(updated, encoding="utf-8")
        new_lines = updated.splitlines()
        new_end = start + len(new.splitlines()) - 1
        ctx_from = max(1, start - 2)
        ctx_to = min(len(new_lines), new_end + 2)
        shown = "\n".join("%d\t%s" % (i, new_lines[i - 1]) for i in range(ctx_from, ctx_to + 1))
        return (
            "Edited %s (lines %d-%d replaced; file now has %d lines; line numbers below are current)\n%s"
            % (path, start, end, len(new_lines), shown)
        )
    count = text.count(old)
    if count == 0:
        lines = text.splitlines()
        if len(lines) <= 200:
            shown = "\n".join("%d\t%s" % (i + 1, line) for i, line in enumerate(lines))
            return _err(
                "old_string not found in %s. Here is the current content; copy the exact text:\n%s"
                % (path, shown)
            )
        return _err(
            "old_string not found in %s (%d lines). Read the file with offset/limit and copy the exact text."
            % (path, len(lines))
        )
    replace_all = bool(args.get("replace_all"))
    if count > 1 and not replace_all:
        return _err(
            "old_string is ambiguous: it appears %d times in %s. Provide more surrounding context "
            "to make it unique, or set replace_all=true." % (count, path)
        )
    updated = text.replace(old, new) if replace_all else text.replace(old, new, 1)
    path.write_text(updated, encoding="utf-8")
    start = updated.find(new)
    line_no = updated[:start].count("\n") + 1 if start >= 0 else 1
    snippet = new.splitlines()[:12]
    shown = "\n".join("%d\t%s" % (line_no + i, line) for i, line in enumerate(snippet))
    return "Edited %s (%d replacement%s)\n%s" % (
        path,
        count if replace_all else 1,
        "s" if (count if replace_all else 1) > 1 else "",
        shown,
    )


# --------------------------------------------------------------------------
# Glob / Grep
# --------------------------------------------------------------------------

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "dist", "build", ".mypy_cache", ".pytest_cache", ".tox"}


def tool_glob(args: Dict[str, Any], ctx: ToolContext) -> str:
    pattern = args.get("pattern", "*")
    root = ctx.resolve(args.get("path") or ".")
    if not root.exists():
        return _err("Path does not exist: %s" % root)
    matches: List[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for name in filenames:
            full = Path(dirpath) / name
            rel = str(full.relative_to(ctx.working_dir)) if str(full).startswith(str(ctx.working_dir)) else str(full)
            if fnmatch.fnmatch(name, pattern) or fnmatch.fnmatch(rel, pattern):
                matches.append(rel)
    matches.sort()
    if not matches:
        hint = ", ".join(sorted(p.name for p in root.iterdir())[:40])
        return "No files matched %s under %s. Entries there: %s. Use pattern '*' to list files, or check the path." % (
            pattern, root, hint or "(empty)"
        )
    return "\n".join(matches[:500])


def tool_grep(args: Dict[str, Any], ctx: ToolContext) -> str:
    pattern = args.get("pattern", "")
    if not pattern:
        return _err("pattern is required")
    root = ctx.resolve(args.get("path") or ".")
    glob = args.get("glob")
    ignore_case = bool(args.get("ignore_case"))
    mode = args.get("output_mode") or "files_with_matches"
    try:
        rx = re.compile(pattern, re.IGNORECASE if ignore_case else 0)
    except re.error as exc:
        return _err("Invalid regex: %s" % exc)
    hits: List[str] = []
    files_hit: List[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for name in sorted(filenames):
            if glob and not fnmatch.fnmatch(name, glob):
                continue
            full = Path(dirpath) / name
            try:
                if full.stat().st_size > 4 * 1024 * 1024:
                    continue
                content = full.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if "\x00" in content[:4096]:
                continue
            matched = False
            for number, line in enumerate(content.splitlines(), start=1):
                if rx.search(line):
                    matched = True
                    if mode == "content":
                        rel = str(full.relative_to(ctx.working_dir)) if str(full).startswith(str(ctx.working_dir)) else str(full)
                        hits.append("%s:%d:%s" % (rel, number, line.strip()[:300]))
                        if len(hits) >= 400:
                            break
            if matched:
                rel = str(full.relative_to(ctx.working_dir)) if str(full).startswith(str(ctx.working_dir)) else str(full)
                files_hit.append(rel)
        if len(hits) >= 400:
            break
    if mode == "files_with_matches":
        return "\n".join(files_hit[:300]) if files_hit else "No matches for %s" % pattern
    return "\n".join(hits[:400]) if hits else "No matches for %s" % pattern


# --------------------------------------------------------------------------
# Bash
# --------------------------------------------------------------------------

DESTRUCTIVE_PATTERNS = [
    r"\brm\s+(-[a-zA-Z]*\s+)*-[a-zA-Z]*r[a-zA-Z]*\b",
    r"\bgit\s+push\b",
    r"\bgit\s+reset\s+--hard\b",
    r"\bgit\s+clean\s+-[a-zA-Z]*f",
    r"\bmkfs\b",
    r"\bdd\s+if=",
    r":\(\)\s*\{.*\|.*&.*\}\s*;?\s*:",
    r"\bcurl\b[^|]*\|\s*(ba)?sh\b",
    r"\bwget\b[^|]*\|\s*(ba)?sh\b",
    r"\bsudo\b",
    r"\bchmod\s+-R\s+777\b",
    r">\s*/dev/sd[a-z]",
    # Windows equivalents (cmd.exe / PowerShell)
    r"\brd\s+/s",
    r"\bdel\s+/[sq]",
    r"Remove-Item\s+[^;|&]*(?:-Recurse\b|-Force\b|-r\b)",
    r"\bformat\s+[a-zA-Z]:",
    r"\bdiskpart\b",
    r"\bbcdedit\b",
]


def is_destructive_command(command: str) -> bool:
    for pattern in DESTRUCTIVE_PATTERNS:
        if re.search(pattern, command):
            return True
    return False


def destructive_allowed(ctx: "ToolContext") -> bool:
    """True when the bronze seal is already stamped for destructive work."""
    if ctx.state.get("destructive_granted"):
        return True
    agent = ctx.agent
    if agent is None:
        return False
    try:
        for grant in agent.grants.grants():
            if grant.destructive_ok and (grant.expiry is None or grant.expiry > 0):
                return True
    except Exception:
        return False
    return False


def tool_bash(args: Dict[str, Any], ctx: ToolContext) -> str:
    command = args.get("command", "")
    if not command.strip():
        return _err("command is required")
    timeout = int(args.get("timeout") or 120000) / 1000.0
    timeout = min(timeout, 600)
    if is_destructive_command(command) and not destructive_allowed(ctx):
        return (
            _err("This command is destructive and was not authorised. "
                 "Call Talos with the command to request the bronze seal, or ask the owner.")
        )
    runner = ctx.state.get("container_runner")
    if runner is not None:
        try:
            boxed = runner.run(command, cwd=str(ctx.working_dir), timeout=timeout)
        except OSError as exc:
            return _err("sandbox runtime failed to start: %s" % exc)
        if boxed.timed_out:
            return "Command timed out after %ds" % timeout
        return_code, stdout, stderr = boxed.returncode, boxed.stdout, boxed.stderr
    else:
        try:
            proc = proc_mod.run_shell(
                command,
                cwd=str(ctx.working_dir),
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            return "Command timed out after %ds" % timeout
        return_code, stdout, stderr = proc.returncode, proc.stdout, proc.stderr
    out = (stdout or "")[:MAX_OUTPUT]
    err = (stderr or "")[:8000]
    parts = []
    if out:
        parts.append(out.rstrip())
    if err:
        parts.append("[stderr]\n" + err.rstrip())
    parts.append("[exit %d]" % return_code)
    return "\n".join(parts)


# --------------------------------------------------------------------------
# TodoWrite
# --------------------------------------------------------------------------

def tool_todo(args: Dict[str, Any], ctx: ToolContext) -> str:
    todos = args.get("todos") or []
    cleaned = []
    for item in todos:
        if not isinstance(item, dict):
            continue
        cleaned.append(
            {
                "content": str(item.get("content", ""))[:200],
                "status": item.get("status", "pending"),
                "activeForm": str(item.get("activeForm", ""))[:200],
            }
        )
    ctx.todos[:] = cleaned
    ctx.state["todos"] = cleaned
    done = sum(1 for t in cleaned if t["status"] == "completed")
    return "Plan updated: %d/%d done." % (done, len(cleaned))


# --------------------------------------------------------------------------
# Forge - mint a new tool mid-session
# --------------------------------------------------------------------------

def tool_forge(args: Dict[str, Any], ctx: ToolContext) -> str:
    agent = ctx.agent
    if agent is None:
        return _err("Forge is unavailable without an agent")
    capability = args.get("capability", "").strip()
    description = args.get("description", "").strip()
    if not capability:
        return _err("capability is required, e.g. 'acme.parse_invoice'")
    if not description:
        return _err("description is required")
    if capability in agent.tools.capabilities():
        return "Capability already exists: %s" % capability
    tool = agent._forge(capability, description, smoke_args=args.get("args") or {})
    if tool is None:
        return _err(
            "Could not forge %s. The generated code failed the touchstone (self-test). "
            "Try a simpler description, or call Bash to do the work inline." % capability
        )
    ctx.state["forged_tool"] = {
        "name": tool.name,
        "version": tool.version,
        "capability": tool.capabilities[0] if tool.capabilities else "",
        "schema": tool.args_schema or {},
        "source": tool.source,
        "origin": tool.origin,
    }
    return (
        "Forged and verified: %s (v%d).\n"
        "Call it like: %s\n"
        "It is now available for the rest of this session and has been registered as a skill."
        % (tool.name, tool.version, tool.name)
    )


# --------------------------------------------------------------------------
# Talos - ask for the bronze seal
# --------------------------------------------------------------------------

def tool_talos(args: Dict[str, Any], ctx: ToolContext) -> str:
    agent = ctx.agent
    action = args.get("action", "").strip()
    reason = args.get("reason", "").strip()
    if not action:
        return _err("action is required")
    if agent is None:
        return _err("Talos is unavailable without an agent")
    if destructive_allowed(ctx):
        ctx.state["destructive_granted"] = True
        return "Talos stepped aside. The bronze seal is already stamped for: %s" % action
    request = agent.request_destructive(action, reason)
    if request.get("granted"):
        ctx.state["destructive_granted"] = True
        return "Talos stepped aside. The bronze seal is stamped for: %s" % action
    return (
        "Talos refuses. The destructive action '%s' was presented to the owner%s. "
        "Wait for the seal, or take a non-destructive route."
        % (action, (" (%s)" % reason if reason else ""))
    )


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------

def build_tools() -> List[DevTool]:
    return [
        DevTool(
            name="Read",
            description="Read a file from the filesystem. Returns numbered lines. Use offset/limit for big files.",
            schema={
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Absolute or project-relative path"},
                    "offset": {"type": "integer", "description": "1-based first line to read"},
                    "limit": {"type": "integer", "description": "How many lines to read"},
                },
                "required": ["file_path"],
            },
            handler=tool_read,
            read_only=True,
        ),
        DevTool(
            name="Write",
            description="Write a file, creating it if needed and overwriting otherwise.",
            schema={
                "type": "object",
                "properties": {
                    "file_path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["file_path", "content"],
            },
            handler=tool_write,
        ),
        DevTool(
            name="Edit",
            description=(
                "Replace text in a file. Give old_string (exact text, must be unique) or "
                "line_start/line_end (1-based line numbers) to replace whole lines with new_string."
            ),
            schema={
                "type": "object",
                "properties": {
                    "file_path": {"type": "string"},
                    "old_string": {"type": "string", "description": "Exact text to replace (optional if line_start is given)"},
                    "new_string": {"type": "string", "description": "Replacement text"},
                    "line_start": {"type": "integer", "description": "First line to replace, 1-based"},
                    "line_end": {"type": "integer", "description": "Last line to replace, inclusive (defaults to line_start)"},
                    "replace_all": {"type": "boolean"},
                },
                "required": ["file_path", "new_string"],
            },
            handler=tool_edit,
        ),
        DevTool(
            name="Glob",
            description="Find files by name pattern, sorted by path.",
            schema={
                "type": "object",
                "properties": {
                    "pattern": {"type": "string", "description": "e.g. **/*.py or *.ts"},
                    "path": {"type": "string", "description": "Directory to search, defaults to project root"},
                },
                "required": ["pattern"],
            },
            handler=tool_glob,
            read_only=True,
        ),
        DevTool(
            name="Grep",
            description="Search file contents with a regular expression. Returns file:line:match.",
            schema={
                "type": "object",
                "properties": {
                    "pattern": {"type": "string"},
                    "path": {"type": "string"},
                    "glob": {"type": "string"},
                    "ignore_case": {"type": "boolean"},
                    "output_mode": {"type": "string", "enum": ["content", "files_with_matches"]},
                },
                "required": ["pattern"],
            },
            handler=tool_grep,
            read_only=True,
        ),
        DevTool(
            name="Bash",
            description="Run a shell command in the project directory and return its output.",
            schema={
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                    "description": {"type": "string", "description": "Short description of what the command does"},
                    "timeout": {"type": "integer", "description": "Timeout in milliseconds"},
                },
                "required": ["command"],
            },
            handler=tool_bash,
            destructive=True,
        ),
        DevTool(
            name="TodoWrite",
            description="Record or update the task plan as a list of todos.",
            schema={
                "type": "object",
                "properties": {
                    "todos": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "content": {"type": "string"},
                                "status": {"type": "string", "enum": ["pending", "in_progress", "completed"]},
                                "activeForm": {"type": "string"},
                            },
                            "required": ["content", "status"],
                        },
                    }
                },
                "required": ["todos"],
            },
            handler=tool_todo,
            read_only=True,
        ),
        DevTool(
            name="Forge",
            description="Mint a brand new tool for a capability you do not have. It is self-tested before use.",
            schema={
                "type": "object",
                "properties": {
                    "capability": {"type": "string", "description": "Dotted capability name, e.g. acme.parse_invoice"},
                    "description": {"type": "string", "description": "What the new tool must do"},
                    "args": {"type": "object", "description": "Example arguments for the self-test"},
                },
                "required": ["capability", "description"],
            },
            handler=tool_forge,
        ),
        DevTool(
            name="Talos",
            description="Ask the bronze guardian for permission to perform a destructive action.",
            schema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "The destructive action requested"},
                    "reason": {"type": "string"},
                },
                "required": ["action"],
            },
            handler=tool_talos,
        ),
    ]
