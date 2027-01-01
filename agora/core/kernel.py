"""The programming kernel.

This is the part that has to rival Claude Code: the model decides, the kernel
executes, the results go back into the model's context, and the loop keeps
going until the work is actually done.

What makes it competitive rather than a demo:

* **Native tool calling.** The model emits tool calls; we do not ask it to
  write JSON and hope it parses.
* **Tool results in full context.** The model sees exactly what the tool
  printed, so it can correct itself. A summarised result is a lost
  correction.
* **Parallel read-only execution.** Read/Glob/Grep run concurrently; writes
  stay serial so the model never sees a half-applied edit.
* **Self-correction.** A failed tool call returns an actionable error
  ("old_string appears 3 times, add context") instead of a dead end.
* **Context compaction.** When the transcript grows past a budget, the old
  turns are condensed into a working summary and the loop continues.
* **Session persistence.** Every turn is written to disk, so a session can be
  inspected or resumed.

Agora's own machinery is not decoration here: ``Forge`` lets the model mint a
new tool mid-session, ``Talos`` guards destructive work, and every step lands
in the same trace ledger that the capitalisation cycle mines afterwards.
"""

from __future__ import annotations

import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .chat import AssistantTurn, ChatClient, ChatError, OpenAIChatClient, pick_model
from .checkpoint import WorkspaceSnapshot
from .devtools import TEST_FILE_RE, DevTool, ToolContext, build_tools
from .extratools import extra_tools as builtin_extra_tools
from .modeltuning import DOMAIN_EVIDENCE_TOOLS, VERIFY_TOOLS, ModelProfile, resolve_profile
from .proc import PYTHON_CMD, shell_note
from .runtime import runtime_tools, workspace_brief
from .usage import add_usage, empty_usage, estimate_cost
from .util import append_jsonl, ensure_dir, new_id, now

SYSTEM_PROMPT = """You are Agora's agent working inside a real software project.

You act, then you read the result, then you act again. Prefer doing over describing:
if the user asked for a change, make the change. Do not stop to propose a plan
unless the plan itself is what was asked for.

Rules of the workshop:
- Look before you edit. Read the file (or Grep for it) to get the exact text.
- Find things before assuming where they are. Test files often sit at the
  project root, not only in a tests/ directory: use Glob with a pattern like
  "*.py" or "test*" from the workspace root.
- Run the project's own checks with Bash (for example "python3 -m unittest
  discover") both before and after your change, and only report success when
  they pass.
- Edits must match exactly. If Edit reports that the string was not found or
  was ambiguous, re-read the file and retry with more context.
- Use the smallest change that does the job. Match the surrounding style.
- Verify your work: re-read what you changed, or run the project's own checks
  (tests, linters, build) with Bash.
- Do not edit tests to make them pass. A failing test states the expected
  behaviour; fix the code it exercises. Only change a test if the test itself
  is genuinely wrong, and say so in your answer.
- When a test fails, work in this order: (1) read the failing test to see the
  expected value and the comment that explains it; (2) read the function under
  test; (3) change the function so the assertion holds; (4) run the tests again.
- When you meet a capability you do not have, call Forge and describe precisely
  what the new tool should do. If forging fails, do the work inline with Bash
  instead of giving up.
- Destructive commands need the bronze seal. Call Talos to request it, or take
  a non-destructive route.
- Use TodoWrite for anything longer than three steps, and keep it current.
- A server or watcher must not block the shell: start it with ProcessStart, read its output with
  ProcessLogs, probe it with HttpRequest, inspect stored state with SqliteQuery, and stop it with
  ProcessStop when finished. A refused connection usually means the server was never started.
- Trust measured state, not intention: after writing an artefact, re-open or re-measure it and report
  the numbers you saw.

When the task is done, answer plainly: what changed, what you verified, and
what you deliberately left alone. No cheerleading, no summary of your own
process, no offers to help further."""

# The prompt's example command and the shell paragraph follow the host: on
# Windows the Bash tool runs Git Bash or cmd.exe and Python is `python`.
SYSTEM_PROMPT = SYSTEM_PROMPT.replace(
    'for example "python3 -m unittest', 'for example "%s -m unittest' % PYTHON_CMD
) + "\n\n" + shell_note()

DESTRUCTIVE_KEYWORDS = (
    "rm -",
    "git push",
    "reset --hard",
    "mkfs",
    "dd if=",
    "sudo ",
    "chmod -R 777",
    "rd /s",
    "del /s",
    "Remove-Item -Recurse",
    "format c:",
    "diskpart",
)
MAX_TOOL_RESULT = 12000
MAX_NUDGES = 5
MAX_CALLS_PER_TURN = 8

# Small models often stop after announcing what they are about to do. These
# patterns mark a promise rather than an answer, so the kernel can push them
# one step further instead of accepting the announcement as completion.
PROMISE_RE = re.compile(
    r"\b(I will|I'll|I am going to|I'm going to|Now I|Next,? I|Let me now|I need to|I should|"
    r"Let me fix|Let's fix|I will now)\b|我将|接下来我|现在我来|我需要|我会",
    re.IGNORECASE,
)
CHANGE_RE = re.compile(r"fix|repair|implement|add|write|create|refactor|change|修复|修改|改动|改写|实现|新增|添加|写入|编写|创建", re.IGNORECASE)
CHANGE_TOOLS = ("Edit", "Write", "MultiEdit")
PARALLEL_READ_TOOLS = ("Read", "Glob", "Grep", "FindSymbol", "GitDiff", "JsonQuery")
EXIT_RE = re.compile(r"\[exit (\d+)\]")


def _bash_exit_code(step: StepRecord) -> Optional[int]:
    match = EXIT_RE.search(step.output or "")
    return int(match.group(1)) if match else None


def _bash_ran(step: StepRecord) -> bool:
    """True when Bash actually executed: refused/timed-out calls carry no exit code."""
    if _bash_exit_code(step) is not None:
        return True
    return "timed out" in (step.output or step.error or "").lower()


def _check_ran(step: StepRecord) -> bool:
    """True when a verification step actually executed (not refused/not started)."""
    if step.tool == "Bash":
        return _bash_ran(step)
    if step.tool == "TestRun":
        return bool(EXIT_RE.search(step.output or "")) or "timed out" in (step.output or "").lower()
    return True


def _check_verified(step: StepRecord) -> bool:
    if not step.ok or not _check_ran(step):
        return False
    if step.tool in ("Bash", "TestRun"):
        code = _bash_exit_code(step)
        return code is not None and code == 0
    return True


def _step_failed(step: StepRecord) -> bool:
    if not step.ok:
        return True
    if step.tool in ("Bash", "TestRun"):
        code = _bash_exit_code(step)
        return code is None or code != 0
    return False


def _message_text_and_images(msg: Dict[str, Any]) -> Tuple[str, int]:
    """Return the text parts of a message and how many image blocks it carries."""
    content = msg.get("content")
    if isinstance(content, list):
        parts: List[str] = []
        images = 0
        for block in content:
            if isinstance(block, dict) and block.get("type") == "image":
                images += 1
            elif isinstance(block, dict) and block.get("type") == "text":
                parts.append(str(block.get("text") or ""))
            else:
                parts.append(str(block))
        return "".join(parts), images
    return str(content or ""), 0


def _messages_chars(messages: List[Dict[str, Any]]) -> int:
    """Approximate message size in chars, charging images a flat budget instead of their base64 length."""
    total = 0
    for msg in messages:
        if isinstance(msg.get("content"), list):
            text, images = _message_text_and_images(msg)
            total += len(text) + images * 1200 + 32
            for tc in msg.get("tool_calls") or []:
                total += len(json.dumps(tc, ensure_ascii=False))
        else:
            total += len(json.dumps(msg, ensure_ascii=False))
    return total


def _estimate_tokens(messages: List[Dict[str, Any]], system: str = "") -> int:
    """Conservative local token estimate (CJK ~1 token, Latin ~0.3 token/char)."""
    text_parts = [system]
    images = 0
    for msg in messages:
        text, n_images = _message_text_and_images(msg)
        text_parts.append(text)
        images += n_images
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function") or {}
            text_parts.append(str(fn.get("arguments") or ""))
    text = "".join(text_parts)
    cjk = sum(1 for ch in text if ord(ch) > 0x2E80)
    other = len(text) - cjk
    return cjk + int(other * 0.32) + 14 * len(messages) + images * 1600


@dataclass
class StepRecord:
    index: int
    tool: str
    args: Dict[str, Any] = field(default_factory=dict)
    ok: bool = True
    output: str = ""
    error: str = ""
    duration: float = 0.0
    ts: float = field(default_factory=now)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "index": self.index,
            "tool": self.tool,
            "args": {k: v for k, v in self.args.items() if k in ("file_path", "command", "pattern", "capability", "action")},
            "ok": self.ok,
            "output": self.output[:2000],
            "error": self.error[:800],
            "duration": round(self.duration, 3),
        }


@dataclass
class KernelResult:
    ok: bool = False
    text: str = ""
    steps: List[StepRecord] = field(default_factory=list)
    tool_calls: int = 0
    iterations: int = 0
    todos: List[Dict[str, Any]] = field(default_factory=list)
    usage: Dict[str, Any] = field(default_factory=dict)
    usage_totals: Dict[str, int] = field(default_factory=dict)
    cost_cny: Optional[float] = None
    compactions: int = 0
    reason: str = ""
    session_id: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "text": self.text,
            "steps": [s.as_dict() for s in self.steps],
            "tool_calls": self.tool_calls,
            "iterations": self.iterations,
            "todos": self.todos,
            "usage": self.usage,
            "usage_totals": self.usage_totals,
            "cost_cny": self.cost_cny,
            "compactions": self.compactions,
            "reason": self.reason,
            "session_id": self.session_id,
        }


@dataclass
class KernelConfig:
    working_dir: Path = field(default_factory=Path.cwd)
    model: str = ""
    base_url: str = ""
    api_key: str = ""
    max_iterations: int = 60
    max_context_chars: int = 240000
    compact_at: int = 160000
    parallel_reads: bool = True
    system: str = SYSTEM_PROMPT
    session_id: str = ""
    max_output_tokens: int = 4096
    context_tokens: int = 0
    temperature: float = 0.2
    snapshot: bool = False
    model_tier: str = ""  # "" = legacy/unprofiled; "auto"|"strong"|"medium"|"weak" enables profile
    domain: str = ""
    temperature_explicit: bool = False
    probe_score: Optional[float] = None
    vision: Optional[bool] = None  # None = follow the profile default, True/False = force
    prices: Optional[Dict[str, float]] = None  # CNY per 1M tokens: input, cache_read, output
    max_cost_cny: float = 0.0  # stop before new tool work once estimated cost reaches this (0 = unlimited)
    sandbox: str = ""  # "" = host; "docker" | "podman" = run Bash/TestRun in a disposable container
    sandbox_image: str = ""
    sandbox_network: bool = False
    sandbox_runner: Optional[Any] = None  # pre-built/checked ContainerSandbox (CLI preflights before any model call)
    task_prompt: str = ""  # the brief, so task-class lessons can be filtered before the first step


class Kernel:
    def __init__(
        self,
        agent: Any = None,
        config: Optional[KernelConfig] = None,
        client: Optional[ChatClient] = None,
        tools: Optional[List[DevTool]] = None,
        session_file: Optional[Path] = None,
        extra_tools: Optional[List[DevTool]] = None,
    ):
        self.agent = agent
        self.config = config or KernelConfig()
        self.config.working_dir = Path(self.config.working_dir).expanduser().resolve()
        self.client = client or OpenAIChatClient(
            base_url=self.config.base_url,
            api_key=self.config.api_key,
            model=self.config.model or pick_model(self.config.model),
        )
        model_id = self.config.model or getattr(self.client, "model", "") or ""
        tier_opt = (self.config.model_tier or "").strip().lower()
        self.profile: Optional[ModelProfile] = None
        if tools is None and tier_opt and tier_opt not in ("off", "none"):
            self.profile = resolve_profile(
                model_id,
                tier=tier_opt,
                domain=self.config.domain,
                probe_score=self.config.probe_score,
            )
            if not self.config.temperature_explicit:
                self.config.temperature = self.profile.temperature
        if self.config.vision is None:
            self.vision_enabled = bool(self.profile.vision) if self.profile is not None else False
        else:
            self.vision_enabled = bool(self.config.vision)
        catalog = list(tools) if tools is not None else build_tools() + runtime_tools() + builtin_extra_tools()
        for extra in extra_tools or []:
            if extra.name not in {t.name for t in catalog}:
                catalog.append(extra)
        self._catalog_names = [t.name for t in catalog]
        self._deferred: Dict[str, DevTool] = {}
        self._tool_load_tool: Optional[DevTool] = None
        self._verify_tools = tuple(dict.fromkeys(VERIFY_TOOLS))
        self._domain_evidence = tuple(DOMAIN_EVIDENCE_TOOLS.get(self.config.domain or "", ()))
        self._max_nudges = MAX_NUDGES
        self._max_tool_result = MAX_TOOL_RESULT
        if self.profile is not None and tools is None:
            active_names = set(self.profile.active_tool_names(self._catalog_names))
            if not self.vision_enabled:
                active_names.discard("ViewImage")
            self.tools = [t for t in catalog if t.name in active_names]
            self._deferred = {t.name: t for t in catalog if t.name not in active_names}
            self._tool_load_tool = self._make_tool_load_tool()
            self.tools.append(self._tool_load_tool)
            self._max_nudges = self.profile.max_nudges
            self._max_tool_result = self.profile.max_tool_result_chars
        else:
            self.tools = list(catalog)
        self.by_name = {t.name: t for t in catalog}
        if self._tool_load_tool is not None:
            self.by_name[self._tool_load_tool.name] = self._tool_load_tool
        self.session_id = self.config.session_id or new_id("sess")
        self.session_file = session_file or (
            (Path(agent.home) / "sessions" / ("%s.jsonl" % self.session_id)) if agent else None
        )
        if self.session_file:
            ensure_dir(Path(self.session_file).parent)
        self.ctx = ToolContext(working_dir=self.config.working_dir, agent=agent)
        self.ctx.state["vision_enabled"] = self.vision_enabled
        sandbox_runner = self.config.sandbox_runner
        if sandbox_runner is None and self.config.sandbox:
            from .container import DEFAULT_IMAGE, ContainerSandbox

            sandbox_runner = ContainerSandbox(
                runtime=self.config.sandbox,
                workspace=self.config.working_dir,
                image=self.config.sandbox_image or DEFAULT_IMAGE,
                network=self.config.sandbox_network,
            )
            sandbox_runner.preflight()
        if sandbox_runner is not None:
            self.ctx.state["container_runner"] = sandbox_runner
        self.messages: List[Dict[str, Any]] = []
        self.steps: List[StepRecord] = []
        self.usage: Dict[str, Any] = {}
        self.usage_totals: Dict[str, int] = empty_usage()
        self.compactions = 0
        self._seen_calls: Dict[Any, int] = {}
        self._failed_sigs: Dict[str, int] = {}
        self.on_step: Optional[Callable[[StepRecord], None]] = None
        self.on_tool_start: Optional[Callable[[Any], None]] = None
        self.cancel_event: Optional[threading.Event] = None
        self._read_files = set()
        self._task_prompt = ""
        self._expose_agent_tools()
        base_system = self.config.system
        if self.profile is not None:
            base_system = base_system + self.profile.system_overlay
        self.system = self._orient(base_system)
        if self.vision_enabled:
            self.system += (
                "\n\nVision: you can look at images directly. Call ViewImage with a PNG/JPEG path to attach the image "
                "to your next message and inspect it. Keep ImageStats for cheap pixel statistics (colour coverage, "
                "bounding boxes) when you do not need to see the picture."
            )
        if sandbox_runner is not None:
            self.system += (
                "\n\nSandbox: Bash (and TestRun, which runs through Bash) executes inside a disposable %s container. "
                "The workspace is mounted at /work as the working directory; the container filesystem is discarded "
                "after every command and network access is %s. Use workspace-relative paths; host paths outside the "
                "workspace are not mounted, and only tools shipped in the image %r are available. ProcessStart is disabled."
                % (sandbox_runner.runtime, "enabled" if sandbox_runner.network else "disabled", sandbox_runner.image)
            )
        if self.agent is not None and hasattr(self.agent, "procedure_lessons"):
            from .domains import classify_task

            task_class = classify_task(self.config.task_prompt, self.config.domain) if self.config.task_prompt else ""
            lessons = self.agent.procedure_lessons(task_class=task_class)
            if lessons and lessons not in self.system:
                self.system += (
                    "\n\nDiscipline carried over from earlier sessions (learned from real failures):\n" + lessons
                )
        self.snapshot: Optional[WorkspaceSnapshot] = None
        if self.config.snapshot:
            base_dir = Path(agent.home) if agent is not None else (Path(self.session_file).parent if self.session_file else self.config.working_dir)
            self.snapshot = WorkspaceSnapshot(self.config.working_dir, base_dir / "checkpoints" / self.session_id)
            self.snapshot.capture()
            if self.agent is not None:
                self.agent.trace.append("workspace.snapshot", {"session": self.session_id, "dir": str(self.snapshot.store_dir)})

    def workspace_diff(self) -> Dict[str, List[str]]:
        return self.snapshot.diff() if self.snapshot else {"modified": [], "deleted": [], "created": []}

    def rollback(self) -> Dict[str, Any]:
        if self.snapshot is None:
            return {"ok": False, "error": "snapshot was not enabled for this session"}
        result = self.snapshot.restore()
        result["ok"] = bool(result.get("clean")) and not result.get("failed")
        if self.agent is not None:
            self.agent.trace.append("workspace.rollback", {"session": self.session_id, **result})
        return result

    def _expose_agent_tools(self, limit: int = 8) -> None:
        """Make forged and community tools callable from this session.

        A capability already installed in the agent is a hand it owns; exposing
        it as a normal tool lets the model choose to use it, or ignore it.
        """
        if self.agent is None:
            return
        try:
            names = self.agent.tools.names()
        except Exception:
            return
        added = 0
        for name in names:
            if added >= limit or name in self.by_name:
                continue
            tool = self.agent.tools.get(name)
            if tool is None or getattr(tool, "origin", "") not in ("forged", "community"):
                continue
            schema = tool.args_schema or {}
            if isinstance(schema, dict) and schema.get("type") == "object":
                properties = schema.get("properties") or {}
            else:
                properties = {
                    key: {"type": "string", "description": str(hint) if hint != "any" else "argument"}
                    for key, hint in schema.items()
                }
            agent = self.agent

            def handler(args, ctx, tool=tool, agent=agent):
                result = agent.sandbox.run_python(tool.source, args, timeout=30.0)
                cap = tool.capabilities[0] if tool.capabilities else ""
                if not result.ok:
                    value = result.value if isinstance(result.value, dict) else {}
                    err = str(value.get("error") or (result.stderr or "")[-300:])
                    agent.trace.append("tool.failed", {"tool": tool.name, "capability": cap, "error": err[:300], "task": args})
                    agent._record_use(tool.name, False)
                    return "Error: %s" % err
                agent.trace.append("tool.ok", {"tool": tool.name, "capability": cap, "args": args, "result": result.value})
                agent._record_use(tool.name, True)
                return json.dumps(result.value, ensure_ascii=False)

            self.tools.append(
                DevTool(
                    name=name,
                    description="Proven capability %s (%s), installed in this agent. Call with JSON arguments."
                    % (", ".join(tool.capabilities) or name, tool.origin),
                    schema={"type": "object", "properties": properties},
                    handler=handler,
                )
            )
            self.by_name[name] = self.tools[-1]
            added += 1

    def _orient(self, system: str) -> str:
        """Tell the model what the project looks like before it starts guessing.

        Small models skip the first exploration step and hunt in the wrong
        place; a plain listing of the working directory removes that failure.
        """
        try:
            entries = sorted(self.config.working_dir.iterdir(), key=lambda p: p.name)
        except OSError:
            return system
        names = [p.name + ("/" if p.is_dir() else "") for p in entries if not p.name.startswith(".")]
        if not names:
            return system
        shown = ", ".join(names[:60])
        if len(names) > 60:
            shown += " ... (+%d more)" % (len(names) - 60)
        system += "\n\nWorkspace: %s\nTop-level entries: %s" % (self.config.working_dir, shown)
        brief = workspace_brief(self.config.working_dir)
        if brief:
            system += "\n\n" + brief
        return system

    # ------------------------------------------------------------------
    @property
    def schemas(self) -> List[Dict[str, Any]]:
        return [t.as_openai_schema() for t in self.tools]

    def _make_tool_load_tool(self) -> DevTool:
        names = sorted(self._deferred)

        def _handler(args: Dict[str, Any], ctx: ToolContext) -> str:
            wanted = args.get("names") or []
            if isinstance(wanted, str):
                wanted = [wanted]
            activated = self._activate_tools([str(n) for n in wanted])
            missing = [str(n) for n in wanted if str(n) not in activated and str(n) not in self.by_name]
            msg = "Enabled tools: %s" % (", ".join(activated) if activated else "(already active or none requested)")
            if missing:
                msg += "\nUnknown tool names (ignored): %s" % ", ".join(missing)
            return msg

        enum_vals = list(names)
        return DevTool(
            name="ToolLoad",
            description="Load deferred tools into this session's active tool list by name. Only call for tools you will use right away.",
            schema={
                "type": "object",
                "properties": {
                    "names": {"type": "array", "items": {"type": "string", "enum": enum_vals}},
                },
                "required": ["names"],
            },
            handler=_handler,
        )

    def _activate_tools(self, names: List[str]) -> List[str]:
        activated: List[str] = []
        for name in names:
            if name in self._deferred:
                tool = self._deferred.pop(name)
                self.tools.append(tool)
                self.by_name[name] = tool
                activated.append(name)
        if activated and self._tool_load_tool is not None:
            remaining = sorted(self._deferred)
            items = self._tool_load_tool.schema["properties"]["names"]["items"]
            if remaining:
                items["enum"] = remaining
            else:
                items.pop("enum", None)
        return activated

    def _plateau_summary(self, result: KernelResult) -> str:
        changed = []
        for s in result.steps:
            if s.tool in CHANGE_TOOLS and s.ok:
                fp = str(s.args.get("file_path") or "")
                if fp and fp not in changed:
                    changed.append(fp)
        checks = [s for s in result.steps if self._is_check_tool(s.tool) and _check_verified(s)]
        last_check = checks[-1] if checks else None
        parts = []
        if changed:
            parts.append("Modified %s." % ", ".join(changed[:8]))
        if last_check is not None:
            if last_check.tool in ("Bash", "TestRun"):
                parts.append("Verified after the last edit with %s (exit %s)." % (last_check.tool, _bash_exit_code(last_check)))
            else:
                parts.append("Verified after the last edit with %s." % last_check.tool)
        parts.append("Stopped verification once all stated checks passed (no further edits pending).")
        return " ".join(parts)

    def _is_check_tool(self, name: str) -> bool:
        return name in self._verify_tools or name in self._domain_evidence

    def _last_edit_index(self, result: KernelResult) -> int:
        return max((i for i, s in enumerate(result.steps) if s.tool in CHANGE_TOOLS and s.ok), default=-1)

    def _domain_evidence_ok(self, result: KernelResult) -> bool:
        """Whether the domain contract's named evidence tools ran after the last edit."""
        if not self._domain_evidence:
            return True
        last_edit = self._last_edit_index(result)
        if last_edit < 0:
            return True
        return any(
            s.tool in self._domain_evidence and _check_verified(s)
            for s in result.steps[last_edit + 1:]
        )

    def _persist(self, entry: Dict[str, Any]) -> None:
        if not self.session_file:
            return
        append_jsonl(Path(self.session_file), {"ts": now(), "session": self.session_id, **entry})

    def _record_trace(self, step: StepRecord) -> None:
        if self.agent is None:
            return
        self.agent.trace.append(
            "kernel.step",
            {
                "tool": step.tool,
                "ok": step.ok and not _step_failed(step),
                "args": step.args,
                "output": step.output[:400],
                "error": step.error[:300],
                "duration": step.duration,
            },
        )
        if _step_failed(step):
            self.agent.trace.append(
                "tool.failed",
                {
                    "tool": step.tool,
                    "capability": "repair.%s" % step.tool,
                    "error": (step.error or step.output)[:300],
                    "task": self._task_prompt,
                    "source": "kernel",
                },
            )

    # ------------------------------------------------------------------
    def _add_message(self, msg: Dict[str, Any]) -> None:
        self.messages.append(msg)
        self._persist({"type": "message", "message": msg})

    def load_session(self, path: Optional[Path] = None) -> int:
        """Restore conversation messages from a JSONL session file for resume."""
        src = Path(path or self.session_file or "")
        if not src.exists():
            raise FileNotFoundError("session file not found: %s" % src)
        messages: List[Dict[str, Any]] = []
        for line in src.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("type") == "replace_messages" and isinstance(row.get("messages"), list):
                messages = list(row["messages"])
            elif row.get("type") == "message" and isinstance(row.get("message"), dict):
                messages.append(row["message"])
            elif row.get("role") in ("user", "assistant") and row.get("content"):
                messages.append({"role": row["role"], "content": row["content"]})
        self.messages = messages
        self._repair_tool_pairing()
        for msg in self.messages:
            if msg.get("role") == "assistant":
                for tc in msg.get("tool_calls") or []:
                    fn = tc.get("function") or {}
                    if fn.get("name") == "Read":
                        args = fn.get("arguments")
                        if isinstance(args, str):
                            try:
                                args = json.loads(args)
                            except ValueError:
                                args = {}
                        if isinstance(args, dict) and args.get("file_path"):
                            self._read_files.add(str(self.ctx.resolve(str(args["file_path"]))))
        self._persist({"type": "resumed", "messages": len(self.messages)})
        return len(self.messages)

    def _repair_tool_pairing(self) -> int:
        """Ensure every assistant tool_call has a following tool response."""
        repaired: List[Dict[str, Any]] = []
        i = 0
        added = 0
        while i < len(self.messages):
            msg = self.messages[i]
            repaired.append(msg)
            i += 1
            if msg.get("role") == "assistant" and msg.get("tool_calls"):
                expected = [tc.get("id") for tc in msg["tool_calls"]]
                seen = set()
                while i < len(self.messages) and self.messages[i].get("role") == "tool":
                    tm = self.messages[i]
                    seen.add(tm.get("tool_call_id"))
                    repaired.append(tm)
                    i += 1
                for tid in expected:
                    if tid not in seen:
                        name = next(
                            (str((tc.get("function") or {}).get("name") or "") for tc in msg["tool_calls"] if tc.get("id") == tid),
                            "",
                        )
                        stub = {
                            "role": "tool",
                            "tool_call_id": tid,
                            "name": name,
                            "content": "[interrupted] tool call was not completed before the session stopped; re-run it if still needed.",
                        }
                        repaired.append(stub)
                        self._persist({"type": "message", "message": stub})
                        added += 1
        self.messages = repaired
        return added

    # ------------------------------------------------------------------
    def run(self, prompt: str) -> KernelResult:
        result = KernelResult(session_id=self.session_id)
        resumed = bool(self.messages)
        self._task_prompt = prompt or self._task_prompt or self.config.task_prompt
        self._task_wants_change = bool(CHANGE_RE.search(prompt or self._task_prompt))
        self.ctx.state["protect_tests"] = bool(re.search(r"测试|test", prompt or self._task_prompt, re.IGNORECASE))
        self._nudges = 0
        self._failed_sigs = {}
        self._repair_skills = self._active_repair_skills()
        self._repair_tool_pairing()
        if not resumed or prompt:
            self._add_message({"role": "user", "content": prompt})
        plateau_edits = -1
        plateau_turns = 0

        try:
            for iteration in range(self.config.max_iterations):
                if self.cancel_event is not None and self.cancel_event.is_set():
                    raise KeyboardInterrupt
                result.iterations = iteration + 1
                if self._needs_compaction():
                    self._compact(result)
                turn = self._ask()
                result.usage = turn.usage or result.usage
                if turn.usage:
                    add_usage(self.usage_totals, turn.usage)
                result.usage_totals = dict(self.usage_totals)
                result.cost_cny = self._current_cost()

                if not turn.tool_calls:
                    nudge = self._nudge_for(turn.content, result)
                    if nudge and self._nudges < self._max_nudges:
                        self._nudges += 1
                        self._add_message({"role": "assistant", "content": turn.content})
                        self._add_message({"role": "user", "content": nudge})
                        continue
                    result.text = turn.content
                    gap = self._verification_gap(result)
                    if gap:
                        result.ok = False
                        result.reason = gap
                    else:
                        result.ok = bool(turn.content.strip())
                        result.reason = "model finished" if result.ok else "empty final answer"
                    self._add_message({"role": "assistant", "content": turn.content})
                    break

                if self._budget_exceeded():
                    result.ok = False
                    result.reason = "cost budget reached"
                    result.text = (
                        "Stopped before further tool work: estimated session cost ¥%.4f reached the --max-cost limit of ¥%.4f."
                        % (result.cost_cny or 0.0, self.config.max_cost_cny)
                    )
                    self._add_message({"role": "assistant", "content": result.text})
                    break

                seen_ids = set()
                for pos, call in enumerate(turn.tool_calls):
                    if not call.id or call.id in seen_ids:
                        call.id = "call_%d_%d_%s" % (iteration, pos, call.name)
                    seen_ids.add(call.id)

                self._add_message(
                    {
                        "role": "assistant",
                        "content": turn.content or "",
                        "tool_calls": [c.as_message() for c in turn.tool_calls],
                    }
                )

                skips: Dict[str, str] = {}
                seen = set()
                budget = MAX_CALLS_PER_TURN
                for call in turn.tool_calls:
                    signature = (call.name, json.dumps(call.arguments, sort_keys=True, ensure_ascii=False))
                    if signature in seen:
                        skips[call.id] = "[skipped] identical call already executed in this turn; use its result."
                        continue
                    if budget <= 0:
                        skips[call.id] = "[skipped] too many tool calls in one turn (limit %d). Batch fewer next time." % MAX_CALLS_PER_TURN
                        continue
                    seen.add(signature)
                    budget -= 1

                contents = self._execute_turn(turn.tool_calls, skips, result)
                for call in turn.tool_calls:
                    self._add_message(
                        {
                            "role": "tool",
                            "tool_call_id": call.id,
                            "name": call.name,
                            "content": contents[call.id],
                        }
                    )
                pending_images = self.ctx.state.pop("pending_images", None)
                if pending_images and self.vision_enabled:
                    blocks: List[Dict[str, Any]] = [
                        {"type": "text", "text": "Attached image(s) from ViewImage — inspect them directly:"}
                    ]
                    for img in pending_images[:4]:
                        blocks.append(
                            {
                                "type": "image",
                                "media_type": img.get("media_type", "image/png"),
                                "data": img.get("data", ""),
                            }
                        )
                    self._add_message({"role": "user", "content": blocks})
                if self._needs_compaction():
                    self._compact(result)
                if self.profile is not None and self.profile.plateau_grace > 0 and self._task_wants_change:
                    edits_ok = sum(1 for s in result.steps if s.tool in CHANGE_TOOLS and s.ok)
                    if edits_ok > 0 and self._verification_gap(result) == "":
                        if edits_ok == plateau_edits:
                            plateau_turns += 1
                        else:
                            plateau_edits = edits_ok
                            plateau_turns = 0
                        if plateau_turns >= self.profile.plateau_grace:
                            result.text = self._plateau_summary(result)
                            result.ok = True
                            result.reason = "verified (stopped after verification plateau)"
                            self._add_message({"role": "assistant", "content": result.text})
                            break
                        if plateau_turns == 1:
                            self._add_message({
                                "role": "user",
                                "content": (
                                    "All checks after your last edit already passed. Do not run more checks "
                                    "or tweaks unless a check failed; give your final summary now."
                                ),
                            })
                    else:
                        plateau_turns = 0
                        plateau_edits = -1
            else:
                if self._task_wants_change and self._verification_gap(result) == "" and any(
                    self._is_check_tool(s.tool) and _check_verified(s) for s in result.steps
                ):
                    result.ok = True
                    result.reason = "iteration limit reached with verified changes"
                    result.text = self._plateau_summary(result)
                else:
                    result.reason = "iteration limit reached"
        except KeyboardInterrupt:
            result.ok = False
            result.reason = "interrupted by user"
        except ChatError as exc:
            result.ok = False
            result.reason = "llm_error: %s" % str(exc)[:300]

        self._cleanup_processes()
        self._repair_tool_pairing()
        result.usage_totals = dict(self.usage_totals)
        result.cost_cny = self._current_cost()
        result.todos = list(self.ctx.todos)
        self._record_procedure_reuse(result)
        if self.agent is not None:
            if not result.ok:
                if result.reason.startswith("llm_error:") or result.reason == "interrupted by user":
                    self.agent.trace.append("kernel.error", {"error": result.reason, "task": prompt})
                else:
                    self.agent.trace.append(
                        "task.failed",
                        {
                            "task": prompt,
                            "error": result.reason,
                            "capability": "repair.session",
                            "source": "kernel",
                        },
                    )
            self.agent.trace.append(
                "kernel.done",
                {"ok": result.ok, "iterations": result.iterations, "tool_calls": result.tool_calls, "reason": result.reason},
            )
        return result

    def _current_cost(self) -> Optional[float]:
        return estimate_cost(self.usage_totals, self.config.prices)

    def _budget_exceeded(self) -> bool:
        if not self.config.max_cost_cny or self.config.max_cost_cny <= 0:
            return False
        cost = self._current_cost()
        return cost is not None and cost >= self.config.max_cost_cny

    def _cleanup_processes(self) -> None:
        """Background processes belong to the session; never outlive it."""
        table = self.ctx.state.get("processes")
        if table is None:
            return
        try:
            table.stop_all()
        except Exception:
            pass

    def _execute_turn(self, tool_calls, skips: Dict[str, str], result: KernelResult) -> Dict[str, str]:
        """Run non-skipped calls concurrently where read-only, keep output in call order."""
        groups: List[Any] = []
        for call in tool_calls:
            if call.id in skips:
                groups.append(("skip", [call]))
                continue
            parallel_ok = (
                self.config.parallel_reads
                and call.name in PARALLEL_READ_TOOLS
                and call.name in self.by_name
                and self.by_name[call.name].read_only
            )
            kind = "parallel" if parallel_ok else "serial"
            if groups and groups[-1][0] == kind and kind == "parallel":
                groups[-1][1].append(call)
            else:
                groups.append((kind, [call]))

        by_id: Dict[str, StepRecord] = {}
        for kind, calls in groups:
            if self.cancel_event is not None and self.cancel_event.is_set():
                raise KeyboardInterrupt
            if kind == "skip":
                continue
            if self.on_tool_start is not None:
                for call in calls:
                    try:
                        self.on_tool_start(call)
                    except Exception:
                        pass
            if kind == "parallel" and len(calls) > 1:
                with ThreadPoolExecutor(max_workers=min(8, len(calls))) as pool:
                    futures = [pool.submit(self._invoke, call) for call in calls]
                    for call, fut in zip(calls, futures):
                        raw, duration = fut.result()
                        by_id[call.id] = self._store_step(call, raw, duration, result)
            else:
                for call in calls:
                    by_id[call.id] = self._run_tool(call, result)
            self._absorb_forged()

        out: Dict[str, str] = {}
        for call in tool_calls:
            if call.id in skips:
                out[call.id] = skips[call.id]
            else:
                out[call.id] = self._tool_content(by_id[call.id])
        return out

    def _active_repair_skills(self) -> Dict[str, Any]:
        if self.agent is None or not hasattr(self.agent, "skills"):
            return {}
        found = {}
        for name, skill in self.agent.skills.all_active().items():
            cap = str((skill.entry or {}).get("capability") or "")
            body = str((skill.entry or {}).get("text") or "")
            if cap.startswith("repair.") and body and body in self.system:
                found[name] = skill
        return found

    def _record_procedure_reuse(self, result: KernelResult) -> None:
        for name, skill in getattr(self, "_repair_skills", {}).items():
            cap = str(skill.entry.get("capability") or "")
            target = cap.split(".", 1)[1] if "." in cap else ""
            specific = target not in ("session", "unknown", "verification")
            relevant = [s for s in result.steps if s.tool == target] if specific else list(result.steps)
            recurred = any(_step_failed(s) for s in relevant)
            avoided = bool(relevant) and not recurred
            self.agent.trace.append(
                "skill.reused",
                {
                    "skill": name,
                    "version": skill.version,
                    "capability": cap,
                    "session": self.session_id,
                    "ok": avoided,
                    "recurred": recurred,
                },
            )
            self.agent.capital.record_use(skill.name, skill.version, avoided)

    def _verification_gap(self, result: KernelResult) -> str:
        """Why result.ok cannot be trusted, or '' when there is proof."""
        edits = [i for i, s in enumerate(result.steps) if s.tool in CHANGE_TOOLS and s.ok]
        if not edits:
            bash_steps = [s for s in result.steps if s.tool == "Bash"]
            if bash_steps:
                code = _bash_exit_code(bash_steps[-1])
                if code is not None and code != 0:
                    return "last Bash command did not exit 0 (exit %d)" % code
                if code is None and "timed out" in (bash_steps[-1].output or "").lower():
                    return "last Bash command timed out"
            return ""
        last_edit = edits[-1]
        # Domain verification tools (BlenderRun/Inspect/Render, GodotCheck/Run,
        # HttpRequest/HttpBatch/SqliteQuery) and TestRun are real evidence too, not
        # only Bash. Refused commands do not count.
        later_checks = [s for s in result.steps[last_edit + 1:] if self._is_check_tool(s.tool) and _check_ran(s)]
        if not later_checks:
            return "file changed after last edit was never verified by Bash or a domain verification tool"
        last = later_checks[-1]
        if _check_verified(last):
            if not self._domain_evidence_ok(result):
                return (
                    "file changed after last edit was only checked with %s; the %s verification contract "
                    "requires %s after the last edit"
                    % (last.tool, self.config.domain, " / ".join(self._domain_evidence))
                )
            return ""
        if last.tool == "Bash":
            code = _bash_exit_code(last)
            if code is None and "timed out" in (last.output or "").lower():
                return "last Bash after last edit timed out"
            return "last Bash after last edit did not exit 0 (exit %s)" % code
        return "last %s check after last edit failed" % last.tool

    # ------------------------------------------------------------------
    def _nudge_for(self, text: str, result: KernelResult) -> str:
        """Decide whether stopping here is acceptable, or push the model on."""
        text = text or ""
        last = result.steps[-1] if result.steps else None
        if last is not None and not last.ok and "is a test file" in (last.error or ""):
            excerpt = ""
            for step in reversed(result.steps):
                if step.tool == "Bash" and step.output:
                    excerpt = step.output.strip()[-600:]
                    break
            return (
                "The test file is protected: tests are the specification. "
                "Do not edit the test. Read the source file that defines the tested function "
                "(for example stats.py) and change it so the assertion passes.\n"
                + ("Last failing check:\n%s\n" % excerpt if excerpt else "")
                + "Then run the tests again with Bash."
            )
        if PROMISE_RE.search(text):
            return "You described the next step but did not perform it. Call the tool now and act on it."
        if result.tool_calls == 0:
            return "You have not used any tool yet. Start by inspecting the workspace with Glob or Read."
        if self._task_wants_change and not any(s.tool in CHANGE_TOOLS and s.ok for s in result.steps):
            return "No file has been changed yet. Apply the change with Edit or Write now."
        last_edit = self._last_edit_index(result)
        if last_edit >= 0 and not any(self._is_check_tool(s.tool) and _check_ran(s) for s in result.steps[last_edit + 1:]):
            hint = self.profile.verify_hint if self.profile else "Bash"
            return "You changed a file but have not verified it. Run a check (%s) now." % hint
        if last_edit >= 0 and self._domain_evidence and not self._domain_evidence_ok(result):
            return (
                "The %s verification contract is not satisfied yet: after your last edit, exercise the change "
                "with %s (a syntax check or a plain Bash exit 0 is not proof). Then summarise the verified result."
                % (self.config.domain, " / ".join(self._domain_evidence))
            )
        check_steps = [s for s in result.steps if self._is_check_tool(s.tool) and _check_ran(s)]
        if check_steps:
            last_check = check_steps[-1]
            if not _check_verified(last_check):
                excerpt = (last_check.output or last_check.error or "").strip()[-700:]
                if last_check.tool == "Bash":
                    match = EXIT_RE.search(last_check.output or last_check.error or "")
                    code = match.group(1) if match else "?"
                    return (
                        "Your last command failed (exit %s). Here is its output:\n%s\n"
                        "Find the exact assertion that failed and fix the code it tests. "
                        "If the test expectation is correct, do not change the test." % (code, excerpt)
                    )
                return (
                    "Your last %s check failed. Here is its output:\n%s\n"
                    "Fix the underlying code, then re-run that check once it can pass." % (last_check.tool, excerpt)
                )
        return ""

    def _context_budget(self) -> int:
        return int(self.config.context_tokens or getattr(self.client, "num_ctx", 0) or 32768)

    def _tool_schema_tokens(self) -> int:
        return int(len(json.dumps(self.schemas, ensure_ascii=False)) * 0.32)

    def _ask(self) -> AssistantTurn:
        prompt_tokens = _estimate_tokens(self.messages, self.system) + self._tool_schema_tokens()
        budget = self._context_budget()
        headroom = budget - prompt_tokens - 256
        max_out = max(512, min(self.config.max_output_tokens, headroom)) if headroom > 0 else 1024
        return self.client.complete(
            self.messages,
            tools=self.schemas,
            system=self.system,
            max_tokens=max_out,
            temperature=self.config.temperature,
            stream=True,
        )

    def _tool_content(self, step: StepRecord) -> str:
        body = step.output or step.error or "(no output)"
        if len(body) > self._max_tool_result:
            body = body[:self._max_tool_result] + "\n...[truncated; %d chars total]" % len(body)
        signature = (step.tool, json.dumps(step.args, sort_keys=True, ensure_ascii=False))
        repeats = self._seen_calls.get(signature, 0) + 1
        self._seen_calls[signature] = repeats
        if repeats > 1:
            body = (
                "[note] You already called %s with these exact arguments %d times. "
                "Read the result again and change approach instead of repeating the call.\n"
                % (step.tool, repeats - 1)
            ) + body
        return body

    def _invoke(self, call) -> tuple:
        """Execute one tool without touching shared ledger/step state."""
        started = time.time()
        if call.name in self._deferred:
            self._activate_tools([call.name])
        tool = self.by_name.get(call.name)
        if tool is None:
            output = "Error: unknown tool '%s'. Available: %s" % (call.name, ", ".join(sorted(self.by_name)))
            return output, time.time() - started
        guard = self._read_before_edit(call)
        if guard:
            return guard, time.time() - started
        sig = call.name + ":" + json.dumps(call.arguments, sort_keys=True, ensure_ascii=False)
        fails = self._failed_sigs.get(sig, 0)
        if fails >= 2:
            output = (
                "Error: [blocked] this exact %s call failed %d times with identical arguments. "
                "Do NOT retry it unchanged. Re-read the file or run Bash to inspect the real error, then use a different approach."
            ) % (call.name, fails)
            return output, time.time() - started
        if set(call.arguments.keys()) == {"__raw"} and "__raw" in call.arguments:
            output = (
                "Error: your arguments for %s were not valid JSON. "
                "Re-issue the tool call with a proper JSON object matching its schema."
            ) % call.name
            return output, time.time() - started
        try:
            output = tool.handler(call.arguments, self.ctx)
        except Exception as exc:
            output = "Error: %s: %s" % (type(exc).__name__, exc)
        return output, time.time() - started

    def _store_step(self, call, output: str, duration: float, result: KernelResult) -> StepRecord:
        if call.name == "Read" and not output.startswith("Error:"):
            self._read_files.add(str(self.ctx.resolve(call.arguments.get("file_path", ""))))
        step = StepRecord(
            index=len(self.steps) + 1,
            tool=call.name,
            args=call.arguments,
            ok=not output.startswith("Error:"),
            output="" if output.startswith("Error:") else output,
            error=output if output.startswith("Error:") else "",
            duration=duration,
        )
        self.steps.append(step)
        result.steps.append(step)
        result.tool_calls += 1
        if call.name in CHANGE_TOOLS and step.ok:
            target = str(call.arguments.get("file_path", ""))
            if TEST_FILE_RE.search(target):
                step.output = (
                    "[warning] You are editing a test file (%s). Tests state the expected behaviour; "
                    "fix the code they exercise instead, unless the test is genuinely wrong.\n" % target
                ) + step.output
                if self.agent is not None:
                    self.agent.trace.append("kernel.test_edit", {"tool": call.name, "path": target})
        if _step_failed(step):
            sig = call.name + ":" + json.dumps(call.arguments, sort_keys=True, ensure_ascii=False)
            self._failed_sigs[sig] = self._failed_sigs.get(sig, 0) + 1
        self._record_trace(step)
        if self.on_step is not None:
            try:
                self.on_step(step)
            except Exception:
                pass
        return step

    def _run_tool(self, call, result: KernelResult) -> StepRecord:
        output, duration = self._invoke(call)
        step = self._store_step(call, output, duration, result)
        self._absorb_forged()
        return step

    def _read_before_edit(self, call) -> str:
        """Claude Code's rule: a file must be read before it is edited."""
        if call.name not in CHANGE_TOOLS:
            return ""
        target = self.ctx.resolve(str(call.arguments.get("file_path", "")))
        if not target.exists():
            return ""
        if TEST_FILE_RE.search(str(target)) and self.ctx.state.get("protect_tests"):
            return ""
        if str(target) in self._read_files:
            return ""
        return (
            "Error: %s has not been read in this session. Call Read with file_path=%r first, "
            "then copy the exact text for your edit." % (target, str(target))
        )

    def _absorb_forged(self) -> None:
        """A tool minted mid-session must be callable immediately."""
        forged = self.ctx.state.pop("forged_tool", None)
        if not forged:
            return
        name = forged["name"]
        if name in self.by_name:
            return
        agent = self.agent
        source = forged["source"]
        properties = {key: {"type": "string"} for key in (forged.get("schema") or {})}

        def handler(args, ctx, source=source, name=name):
            if agent is None:
                return "Error: forged tools need an agent to run in."
            result = agent.sandbox.run_python(source, args, timeout=30.0)
            if not result.ok:
                err = str((result.value or {}).get("error") if isinstance(result.value, dict) else result.stderr[-300:])
                agent.trace.append("tool.failed", {"tool": name, "error": err[:300], "args": args})
                agent._record_use(name, False)
                return "Error: %s" % err
            agent.trace.append("tool.ok", {"tool": name, "args": args, "result": result.value})
            agent._record_use(name, True)
            return json.dumps(result.value, ensure_ascii=False)

        tool = DevTool(
            name=name,
            description="Forged by this session for capability '%s'. Call with JSON arguments." % forged.get("capability", ""),
            schema={"type": "object", "properties": properties},
            handler=handler,
        )
        self.tools.append(tool)
        self.by_name[name] = tool
        self._persist({"role": "system", "content": "forged tool available: %s" % name})

    # ------------------------------------------------------------------
    def _needs_compaction(self) -> bool:
        size = _messages_chars(self.messages)
        if self.config.compact_at and size > self.config.compact_at:
            return True
        if self.config.max_context_chars and size > self.config.max_context_chars:
            return True
        # Keep enough room for the output tokens plus tool schemas so neither
        # the model nor the server ever silently truncates the conversation.
        budget = self._context_budget()
        if self.profile is not None and not self.config.context_tokens and not getattr(self.client, "num_ctx", 0):
            ratio_budget = int(32768 * self.profile.compact_ratio)
            budget = min(budget, max(8192, ratio_budget))
        reserve = self.config.max_output_tokens + self._tool_schema_tokens() + 256
        used = _estimate_tokens(self.messages, self.system) + self._tool_schema_tokens()
        return bool(budget and used > max(2048, budget - reserve))

    @staticmethod
    def _safe_cuts(messages: List[Dict[str, Any]]) -> List[int]:
        """Cut positions that never split an assistant tool_call from its tools."""
        forbidden = set()
        i = 0
        while i < len(messages):
            msg = messages[i]
            if msg.get("role") == "assistant" and msg.get("tool_calls"):
                j = i + 1
                while j < len(messages) and messages[j].get("role") == "tool":
                    forbidden.update(range(i + 1, j + 1))
                    j += 1
                i = j
                continue
            i += 1
        return [c for c in range(1, len(messages)) if c not in forbidden]

    def _compact(self, result: KernelResult) -> None:
        """Condense older turns without breaking the tool-calling protocol."""
        if len(self.messages) < 2:
            return
        before_size = _messages_chars(self.messages)
        head: List[Dict[str, Any]] = []
        body_start = 0
        first = self.messages[0]
        if first.get("role") == "user" and len(str(first.get("content", ""))) < 1500:
            head = [first]
            body_start = 1

        safe = [c for c in self._safe_cuts(self.messages) if c > body_start and c < len(self.messages)]
        compacted = None
        if safe:
            target = max(body_start + 1, int(len(self.messages) * 0.65))
            cut = next((c for c in safe if c >= target), safe[-1])
            tail = self.messages[cut:]
            bulk = self.messages[body_start:cut]
        else:
            cut = -1
            tail = []
            bulk = []
        if bulk and tail and tail[0].get("role") != "tool":
            transcript = []
            for msg in bulk:
                content = msg.get("content")
                if isinstance(content, list):
                    text, n_images = _message_text_and_images(msg)
                    content = text + (" [%d image(s) omitted]" % n_images if n_images else "")
                if not content:
                    calls = msg.get("tool_calls") or []
                    content = "called: " + ", ".join(c.get("function", {}).get("name", "?") for c in calls)
                transcript.append("%s: %s" % (msg.get("role", "?"), str(content)[:1200]))
            summary = self._summarize("\n\n".join(transcript))
            facts = self._kernel_facts(result)
            candidate = head + [
                {"role": "user", "content": "[compacted earlier turns]\n" + summary + ("\n\n" + facts if facts else "")},
            ] + tail
            self._repair_messages_in_place(candidate)
            if _messages_chars(candidate) < int(before_size * 0.95):
                compacted = candidate

        if compacted is None:
            compacted = self._shrink_large_tool_results(self.messages)
            if compacted is None:
                return

        self.messages = compacted
        self._persist({"type": "replace_messages", "messages": self.messages})
        self.compactions += 1
        result.compactions = self.compactions

    @staticmethod
    def _shrink_large_tool_results(messages: List[Dict[str, Any]], max_chars: int = 3000) -> Optional[List[Dict[str, Any]]]:
        """Middle-fold oversized older tool outputs, keeping head and tail."""
        out = []
        changed = False
        for i, msg in enumerate(messages):
            body = str(msg.get("content") or "") if msg.get("role") == "tool" else ""
            if msg.get("role") == "tool" and len(body) > max_chars * 2:
                folded = dict(msg)
                folded["content"] = (
                    body[:max_chars]
                    + "\n...[middle %d chars compacted by kernel]...\n" % (len(body) - 2 * max_chars)
                    + body[-max_chars:]
                )
                out.append(folded)
                changed = True
            else:
                out.append(msg)
        return out if changed else None

    @staticmethod
    def _repair_messages_in_place(messages: List[Dict[str, Any]]) -> None:
        present = {m.get("tool_call_id") for m in messages if m.get("role") == "tool"}
        out: List[Dict[str, Any]] = []
        for msg in messages:
            out.append(msg)
            if msg.get("role") == "assistant" and msg.get("tool_calls"):
                missing = [tc.get("id") for tc in msg["tool_calls"] if tc.get("id") not in present]
                for tid in missing:
                    out.append({"role": "tool", "tool_call_id": tid, "name": "", "content": "[summarised tool result]"})
        messages[:] = out

    def _kernel_facts(self, result: KernelResult) -> str:
        lines: List[str] = []
        edited = sorted({str(s.args.get("file_path")) for s in result.steps if s.tool in CHANGE_TOOLS and s.ok})
        if edited:
            lines.append("Files edited so far: %s" % ", ".join(edited[:20]))
        bashes = [s for s in result.steps if s.tool == "Bash"]
        if bashes:
            last = bashes[-1]
            code = _bash_exit_code(last)
            lines.append("Last Bash: %s (exit %s)" % (str(last.args.get("command", ""))[:160], code))
        return "Verified kernel state:\n" + "\n".join(lines) if lines else ""

    def _summarize(self, transcript: str) -> str:
        try:
            turn = self.client.complete(
                [
                    {
                        "role": "user",
                        "content": (
                            "Summarise this working transcript for an agent that will keep working. "
                            "Keep: what the user wants, what has been done, what was tried and failed, "
                            "file paths, decisions made, and what is left to do. Be terse and factual.\n\n" + transcript
                        ),
                    }
                ],
                tools=None,
                system="You compress work logs without losing actionable state.",
                max_tokens=1500,
                temperature=0.0,
                stream=False,
            )
            return turn.content.strip() or transcript[-1500:]
        except Exception:
            return transcript[-1500:]
