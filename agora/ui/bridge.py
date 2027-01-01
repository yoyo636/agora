"""Session bridge between Agora's kernel and the Textual UI.

Pure Python, zero Textual imports so every behaviour here can be unit-tested
with the standard library interpreter. Kernel business rules are untouched;
we only subscribe to its callbacks and wrap request_destructive on our own
agent instance so Talos asks the owner inside the terminal instead of parking
an invisible decision item.
"""

from __future__ import annotations

import difflib
import json
import queue
import subprocess
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .help import COMMANDS, GLOSSARY, help_markdown
from ..core.proc import PYTHON_CMD, run_shell


@dataclass
class BridgeConfig:
    home: Path = field(default_factory=lambda: Path("~/.agora").expanduser())
    cwd: Path = field(default_factory=Path.cwd)
    model: str = ""
    base_url: str = ""
    api_key: str = ""
    num_ctx: int = 0
    max_iterations: int = 60
    snapshot: bool = True
    auto_gild: bool = True
    resume: str = ""
    prices: Optional[Dict[str, float]] = None
    max_cost_cny: float = 0.0


def _short_home(path: str) -> str:
    home = str(Path.home())
    return "~" + path[len(home):] if path.startswith(home) else path


def _usage_line(kernel: Any) -> str:
    from ..core.usage import format_usage

    return format_usage(getattr(kernel, "usage_totals", None))


def _cost_suffix(kernel: Any) -> str:
    cost = getattr(kernel, "cost_cny", None)
    if cost is None:
        current = getattr(kernel, "_current_cost", None)
        cost = current() if callable(current) else None
    return ("  ·  est. ¥%.4f" % float(cost)) if cost is not None else ""


def primary_arg(tool: str, args: Dict[str, Any]) -> str:
    if not isinstance(args, dict):
        return str(args)[:90]
    for key in ("file_path", "path", "command", "pattern", "capability", "content"):
        if key in args and isinstance(args[key], str):
            return str(args[key]).splitlines()[0][:100]
    return json.dumps(args, ensure_ascii=False)[:100]


class AgoraBridge:
    def __init__(
        self,
        config: Optional[BridgeConfig] = None,
        agent: Any = None,
        client: Any = None,
    ):
        from ..core.agent import Agent
        from ..core.kernel import Kernel, KernelConfig, SYSTEM_PROMPT

        self.cfg = config or BridgeConfig()
        self.events: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self.agent = agent or Agent(Path(self.cfg.home).expanduser(), name="agora")

        model = self.cfg.model or ""
        if client is None:
            from ..core.chat import OpenAIChatClient, pick_model

            if not model:
                # Prefer AGORA_LLM_MODEL, else local default when pointing at ollama.
                import os

                model = os.environ.get("AGORA_LLM_MODEL") or (
                    "qwen2.5:3b" if (not self.cfg.base_url or "11434" in self.cfg.base_url) else pick_model()
                )
            client = OpenAIChatClient(
                model=model,
                base_url=self.cfg.base_url,
                api_key=self.cfg.api_key,
                num_ctx=self.cfg.num_ctx,
            )
        self.client = client
        self.model = model or getattr(client, "model", "")

        # Forge follows the active chat endpoint and credentials.
        from ..core.models import APICoder, OpenAIClient

        forge_base = getattr(client, "base_url", "") or self.cfg.base_url
        forge_key = getattr(client, "api_key", "") or self.cfg.api_key
        if forge_base and hasattr(client, "base_url"):
            self.agent.toolsmith.coder = APICoder(client=OpenAIClient(base_url=forge_base, api_key=forge_key, model=self.model))

        self._kernel_cls = Kernel
        self._kernel_config_cls = KernelConfig
        self._system_prompt = SYSTEM_PROMPT
        self._make_kernel(initial=True)

        self._perm_lock = threading.Lock()
        self._pending_perm: Optional[Dict[str, Any]] = None
        self._stream_lock = threading.Lock()
        self._stream_chunks: List[str] = []
        self._stream_dirty = False
        self._in_turn = False
        self._turn_started = 0.0
        self._turn_tool_count = 0
        self._orig_request_destructive = self.agent.request_destructive
        self.agent.request_destructive = self._ui_request_destructive  # type: ignore[method-assign]

        if hasattr(self.client, "on_delta"):
            self.client.on_delta = self._on_delta
            self.client.on_reasoning = self._on_reasoning
            self.client.on_retry = self._on_retry

        if self.cfg.resume:
            try:
                self.resume_session(self.cfg.resume)
            except Exception as exc:
                self.events.put({"type": "notice", "title": "Resume failed", "body": str(exc), "tone": "error"})

    # ------------------------------------------------------------------
    # Construction & hooks
    # ------------------------------------------------------------------
    def _make_kernel(self, initial: bool = False) -> None:
        cwd = Path(self.cfg.cwd).expanduser().resolve()
        self.cfg.cwd = cwd
        system = self._system_prompt
        if self.agent is not None and hasattr(self.agent, "kernel_system_prompt"):
            system = self.agent.kernel_system_prompt(system)
        config = self._kernel_config_cls(
            working_dir=cwd,
            model=self.model,
            max_iterations=self.cfg.max_iterations,
            parallel_reads=True,
            system=system,
            snapshot=self.cfg.snapshot,
            prices=self.cfg.prices,
            max_cost_cny=self.cfg.max_cost_cny,
        )
        old = getattr(self, "kernel", None)
        self.kernel = self._kernel_cls(agent=self.agent, config=config, client=self.client)
        self.kernel.on_step = self._on_step
        self.kernel.on_tool_start = self._on_tool_start
        self.kernel.cancel_event = threading.Event()

    def _on_delta(self, text: str) -> None:
        if not text:
            return
        with self._stream_lock:
            self._stream_chunks.append(text)
            self._stream_dirty = True
        self.events.put({"type": "delta", "text": text})

    def _on_reasoning(self, text: str) -> None:
        if text:
            self.events.put({"type": "reasoning", "text": text})

    def _on_retry(self, attempt: int, total: int, err: Any) -> None:
        self.events.put({"type": "retry", "attempt": attempt, "total": total, "error": str(err)[:160]})

    def _on_tool_start(self, call: Any) -> None:
        self._flush_stream_buffer()
        self._turn_tool_count += 1
        self.events.put(
            {
                "type": "tool_start",
                "name": call.name,
                "args": dict(call.arguments or {}),
                "preview": primary_arg(call.name, call.arguments or {}),
            }
        )

    def _on_step(self, step: Any) -> None:
        ok = bool(step.ok) and not step.error.startswith("Error:")
        if ok and step.tool == "Bash":
            from ..core.kernel import _bash_exit_code

            ok = _bash_exit_code(step) == 0
        out = step.output or step.error or ""
        self.events.put(
            {
                "type": "tool_end",
                "name": step.tool,
                "ok": ok,
                "output": out,
                "args": dict(step.args or {}),
                "duration": step.duration,
            }
        )

    def _flush_stream_buffer(self) -> str:
        """Drain buffered delta chunks.

        Chunks are already delivered live via ``delta`` events; this only
        returns the joined text so ``run_turn`` knows whether a fallback
        ``assistant_message`` event is needed (non-streaming clients).
        """
        with self._stream_lock:
            text = "".join(self._stream_chunks)
            self._stream_chunks = []
            self._stream_dirty = False
        return text

    # -- Talos bronze seal ------------------------------------------------
    def _ui_request_destructive(self, action: str, reason: str = "") -> Dict[str, Any]:
        with self._perm_lock:
            box: Dict[str, Any] = {"granted": False}
            done = threading.Event()
            self._pending_perm = {"box": box, "event": done}
            self.events.put({"type": "permission", "action": action, "reason": reason, "box": box, "event": done})

        deadline = time.time() + 600.0
        while not done.wait(timeout=0.5):
            if time.time() > deadline or (self.kernel.cancel_event and self.kernel.cancel_event.is_set()):
                box["granted"] = False
                break
        with self._perm_lock:
            self._pending_perm = None
        granted = bool(box.get("granted"))
        item_id = "ui-talos-%x" % int(time.time())
        return {"granted": granted, "item": {"id": item_id, "title": action}}

    def answer_permission(self, granted: bool) -> None:
        with self._perm_lock:
            pending = self._pending_perm
            if pending is None:
                return
            pending["box"]["granted"] = bool(granted)
            pending["event"].set()

    # ------------------------------------------------------------------
    # Turn execution (called on a worker thread)
    # ------------------------------------------------------------------
    @property
    def busy(self) -> bool:
        return self._in_turn

    def run_turn(self, prompt: str) -> None:
        self._in_turn = True
        self._turn_started = time.time()
        self._turn_tool_count = 0
        if self.kernel.cancel_event is not None:
            self.kernel.cancel_event.clear()
        with self._stream_lock:
            self._stream_chunks = []
        self.events.put({"type": "turn_start", "prompt": prompt})
        result = None
        error_text = ""
        try:
            result = self.kernel.run(prompt)
        except Exception as exc:  # keep UI alive on unexpected backend errors
            error_text = "%s: %s" % (type(exc).__name__, exc)
        text = self._flush_stream_buffer()
        if result is not None and not text and result.text:
            self.events.put({"type": "assistant_message", "text": result.text})
        elapsed = time.time() - self._turn_started
        self._in_turn = False

        if error_text:
            self.events.put({"type": "turn_end", "ok": False, "reason": error_text, "interrupted": False, "error": error_text})
            return

        assert result is not None
        diff = self.kernel.workspace_diff() if hasattr(self.kernel, "workspace_diff") else {}
        interrupted = result.reason == "interrupted by user"
        self.events.put(
            {
                "type": "turn_end",
                "ok": result.ok,
                "reason": result.reason,
                "interrupted": interrupted,
                "iterations": result.iterations,
                "tool_calls": result.tool_calls,
                "compactions": result.compactions,
                "session_id": result.session_id,
                "elapsed": round(elapsed, 1),
                "changes": {k: len(v) for k, v in (diff or {}).items()},
                "usage": dict(result.usage_totals or {}),
                "cost_cny": result.cost_cny,
            }
        )

        if self.cfg.auto_gild and not interrupted and result.reason != "interrupted by user" and self.agent is not None:
            try:
                lessons = self.agent.mine_lessons()
                report = self.agent.cycle().as_dict()
                action = report.get("action")
                if lessons or action not in (None, "noop"):
                    lines = []
                    for l in lessons[:5]:
                        title = getattr(l, "title", "") or str(l)
                        occ = getattr(l, "occurrences", 1)
                        lines.append("- Discipline **%s** (seen x%d)" % (title, occ))
                    if action and action != "noop":
                        lines.append("- Gilding action: `%s` — %s" % (action, str(report.get("detail", ""))[:220]))
                    self.events.put({"type": "notice", "title": "Chrysos · Gilding", "body": "\n".join(lines), "tone": "gold"})
            except Exception as exc:
                self.events.put({"type": "notice", "title": "Gilding skipped", "body": str(exc)[:200], "tone": "dim"})

    def request_cancel(self) -> None:
        if self.kernel.cancel_event is not None:
            self.kernel.cancel_event.set()
        self.answer_permission(False)

    def close(self) -> None:
        self.request_cancel()

    # ------------------------------------------------------------------
    # Slash commands and inspection
    # ------------------------------------------------------------------
    def slash_menu_entries(self, prefix: str = "") -> List[Dict[str, str]]:
        entries = []
        for sig, summary, _detail in COMMANDS:
            cmd = sig.split()[0]
            key = sig.replace(" or ", "/")
            hay = (cmd + " " + key + " " + summary).lower()
            if prefix.lower().lstrip("/") in hay or key.lower().startswith(prefix.lower()):
                # Keep menu labels concise (command name only + summary).
                label = cmd if "or" not in sig else "/quit"
                entries.append({"command": label, "display": "%-12s %s" % (label, summary)})
        seen = set()
        out = []
        for e in entries:
            if e["command"] not in seen:
                seen.add(e["command"])
                out.append(e)
        return out

    def needs_arguments(self, command: str) -> bool:
        return command in ("/model", "/resume", "/touchstone")

    def list_models(self) -> List[str]:
        models: List[str] = []
        if hasattr(self.client, "base_url"):
            import urllib.request

            url = self.client.base_url.rstrip("/") + "/models"
            headers = {"Authorization": "Bearer %s" % getattr(self.client, "api_key", "")}
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=10) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                models = [m.get("id", "") for m in data.get("data") or [] if m.get("id")]
            except Exception as exc:
                raise RuntimeError("Could not list models from %s: %s" % (url, exc)) from exc
        return models or [self.model]

    def set_model(self, name: str) -> None:
        self.model = name.strip()
        if hasattr(self.client, "model"):
            self.client.model = self.model
        self.kernel.config.model = self.model
        if getattr(self.agent, "toolsmith", None) is not None and self.agent.toolsmith.coder is not None:
            coder_client = getattr(self.agent.toolsmith.coder, "client", None)
            if coder_client is not None and hasattr(coder_client, "model"):
                coder_client.model = self.model

    def list_sessions(self, limit: int = 15) -> List[Dict[str, Any]]:
        sdir = Path(self.agent.home) / "sessions"
        rows: List[Dict[str, Any]] = []
        if not sdir.exists():
            return rows
        files = sorted(sdir.glob("sess_*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
        for f in files[:limit]:
            first_prompt = ""
            try:
                for line in f.read_text(encoding="utf-8", errors="replace").splitlines()[:40]:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    msg = row.get("message") if isinstance(row.get("message"), dict) else row
                    if isinstance(msg, dict) and msg.get("role") == "user" and msg.get("content"):
                        first_prompt = str(msg["content"]).splitlines()[0][:90]
                        break
            except Exception:
                pass
            rows.append(
                {
                    "id": f.stem,
                    "mtime": time.strftime("%m-%d %H:%M", time.localtime(f.stat().st_mtime)),
                    "preview": first_prompt or "(no prompt text)",
                    "current": f.stem == self.kernel.session_id,
                }
            )
        return rows

    def resume_session(self, session_ref: str) -> str:
        raw = session_ref.strip()
        sdir = Path(self.agent.home) / "sessions"
        if raw.endswith(".jsonl") or "/" in raw:
            path = Path(raw).expanduser().resolve()
            sid = path.stem
        else:
            sid = raw
            path = sdir / ("%s.jsonl" % sid)
        if not path.exists():
            raise FileNotFoundError("Session file not found: %s" % path)

        from ..core.checkpoint import WorkspaceSnapshot

        self.kernel.session_id = sid
        self.kernel.session_file = path
        self.kernel.config.session_id = sid
        count = self.kernel.load_session(path)
        store = Path(self.agent.home) / "checkpoints" / sid
        if (store / "manifest.json").exists():
            self.kernel.snapshot = WorkspaceSnapshot(self.kernel.config.working_dir, store)
        self.events.put({"type": "session_loaded", "session_id": sid, "messages": self.kernel.messages})
        return "Resumed session `%s` (%d messages restored, dangling tool calls sealed)." % (sid, count)

    def workspace_diff_text(self) -> str:
        from ..core.checkpoint import WorkspaceSnapshot

        snap = self.kernel.snapshot
        if snap is None:
            store = Path(self.agent.home) / "checkpoints" / self.kernel.session_id
            if (store / "manifest.json").exists():
                snap = WorkspaceSnapshot(self.kernel.config.working_dir, store)
            else:
                return "No workspace snapshot is attached to this session."
        diff = snap.diff()
        lines = [
            "**Snapshot changes** — `%s`" % _short_home(str(self.kernel.config.working_dir)),
            "",
            "- Modified: **%d**  |  Created: **%d**  |  Deleted: **%d**" % (
                len(diff["modified"]), len(diff["created"]), len(diff["deleted"])
            ),
            "",
        ]
        for label, key, mark in (("Modified", "modified", "M"), ("Created", "created", "+"), ("Deleted", "deleted", "-")):
            for rel in diff[key]:
                lines.append("- `%s` %s" % (mark, rel))

        chunks = 0
        for rel in diff["modified"]:
            old_path = Path(snap.files_dir) / rel
            new_path = Path(snap.root) / rel
            try:
                old_lines = old_path.read_text(encoding="utf-8", errors="replace").splitlines(True)
                new_lines = new_path.read_text(encoding="utf-8", errors="replace").splitlines(True)
            except OSError:
                continue
            ud = list(difflib.unified_diff(old_lines, new_lines, fromfile="a/" + rel, tofile="b/" + rel, n=2))
            if ud:
                lines += ["", "```diff", "".join(ud[:80]).rstrip(), "```"]
                chunks += 1
        if not diff["modified"] and not diff["created"] and not diff["deleted"]:
            lines.append("Workspace matches the snapshot — nothing has changed.")
        elif chunks == 0:
            lines.append("")
            lines.append("*(New/deleted files listed above; binary or non-text files have no inline diff.)*")
        return "\n".join(lines)

    def rollback(self, session_id: str = "") -> str:
        from ..core.checkpoint import WorkspaceSnapshot

        sid = session_id.strip() or self.kernel.session_id
        store = Path(self.agent.home) / "checkpoints" / sid
        if not (store / "manifest.json").exists():
            raise FileNotFoundError("No snapshot found for session %s" % sid)
        snap = WorkspaceSnapshot(self.kernel.config.working_dir, store)
        before = snap.diff()
        result = snap.restore()
        if self.agent is not None:
            self.agent.trace.append("workspace.rollback", {"session": sid, "source": "tui", **result})
        if sid == self.kernel.session_id and self.kernel.snapshot is not None:
            # Snapshot files on disk were restored in place; manifest is unchanged.
            pass
        return (
            "Rolled back session `%s`.\n\n"
            "- Restored (modified + deleted): **%d** files\n"
            "- Removed session-created files: **%d** files\n"
            "- Failed: %s\n\n%s"
        ) % (
            sid,
            len(result.get("restored", [])),
            len(result.get("removed_created", [])),
            result.get("failed") or "none",
            "**Workspace clean.**" if result.get("clean") else "Workspace differs from snapshot; run `/diff` to inspect.",
        )

    def clear_session(self) -> str:
        self._make_kernel(initial=True)
        self.events.put({"type": "session_cleared", "session_id": self.kernel.session_id})
        return "New assembly opened. Session `%s`." % self.kernel.session_id

    def status_markdown(self) -> str:
        diff = self.kernel.workspace_diff() if hasattr(self.kernel, "workspace_diff") else {}
        try:
            active_skills = len(self.agent.skills.all_active()) if self.agent else 0
        except Exception:
            active_skills = 0
        try:
            assets = self.agent.capital.assets() if self.agent else {}
            cap_total = self.agent.capital.capital() if self.agent else 0.0
        except Exception:
            assets, cap_total = {}, 0.0
        msg_chars = sum(len(str(m.get("content") or "")) for m in self.kernel.messages)
        return (
            "### ϟ Assembly Status\n\n"
            "- **Session**: `%s`\n"
            "- **Model**: `%s` at `%s`\n"
            "- **Project**: `%s`\n"
            "- **Context**: %d messages, ~%.1f KB raw text, %d compactions\n"
            "- **Steps**: %d tool steps recorded in this kernel session\n"
            "- **Usage**: %s%s\n"
            "- **Workspace delta**: %d modified / %d created / %d deleted (snapshot %s)\n"
            "- **Capital**: %d active skills, %d capital assets (total value %.2f)\n"
        ) % (
            self.kernel.session_id,
            self.model,
            getattr(self.client, "base_url", "scripted"),
            str(self.kernel.config.working_dir),
            len(self.kernel.messages),
            msg_chars / 1024.0,
            self.kernel.compactions,
            len(self.kernel.steps),
            _usage_line(self.kernel),
            _cost_suffix(self.kernel),
            len(diff.get("modified", [])),
            len(diff.get("created", [])),
            len(diff.get("deleted", [])),
            "on" if self.kernel.snapshot is not None else "off",
            active_skills,
            len(assets),
            cap_total,
        )

    def tools_markdown(self) -> str:
        lines = ["### Exposed Instruments (%d)" % len(self.kernel.tools), "", "| Tool | Role |", "|---|---|"]
        for t in self.kernel.tools:
            tag = "forged/community" if t.name.startswith("cap_") or t.name not in (
                "Read", "Glob", "Grep", "Edit", "Write", "Bash", "TodoWrite", "Forge", "Talos"
            ) else "built-in"
            desc = (t.description or "").replace("|", "/").split("\n")[0][:90]
            lines.append("| `%s` | %s — %s |" % (t.name, tag, desc))
        return "\n".join(lines)

    def skills_markdown(self) -> str:
        lines = ["### Active Disciplines"]
        active = self.agent.skills.all_active() if self.agent else {}
        if not active:
            lines.append("\nNo active skills yet. Failures that repeat become disciplines through gilding.")
            return "\n".join(lines)
        for name, sv in list(active.items())[:40]:
            entry = getattr(sv, "entry", {}) or {}
            kind = entry.get("kind", "procedure")
            cap = entry.get("capability", "")
            text = str(entry.get("text", "")).strip().splitlines()
            preview = text[0][:120] if text else ""
            lines.append("- **%s** `%s` (%s): %s" % (name, kind, cap or "general", preview))
        return "\n".join(lines)

    def capital_markdown(self) -> str:
        assets = self.agent.capital.assets() if self.agent else {}
        lines = ["### The Capital Book (*βιβλίο κεφαλαίου*)", "", "Total capital value: **%.2f** across **%d** assets." % (
            self.agent.capital.capital() if self.agent else 0.0, len(assets)
        )]
        if not assets:
            lines += ["", "Nothing capitalised yet. Forge tools, use them, and let gilding turn proven patterns into assets."]
        for name, asset in list(assets.items())[:30]:
            d = asset.as_dict() if hasattr(asset, "as_dict") else {}
            uses = d.get("uses", d.get("reuse_count", "?"))
            lines.append("- **%s** (%s v%s): reuse count %s, success rate %.2f, value %.2f" % (
                name, d.get("kind", "?"), d.get("version", "?"), uses, asset.success_rate(), asset.value()
            ))
        return "\n".join(lines)

    def gild_now(self) -> str:
        if self.agent is None:
            return "No agent ledger attached to this session."
        lessons = self.agent.mine_lessons()
        report = self.agent.cycle().as_dict()
        lines = ["Mined **%d** lesson(s) from friction." % len(lessons)]
        for l in lessons[:8]:
            lines.append("- %s (x%d)" % (getattr(l, "title", str(l)), getattr(l, "occurrences", 1)))
        lines.append("")
        lines.append("Gilding cycle action: **`%s`**" % report.get("action", "noop"))
        detail = str(report.get("detail", "")).strip()
        if detail and detail != "{}":
            lines.append("```json\n" + detail[:1500] + "\n```")
        return "\n".join(lines)

    def run_touchstone(self, command: str = "") -> str:
        cmd = command.strip() or "%s -m unittest discover -v" % PYTHON_CMD
        t0 = time.time()
        try:
            proc = run_shell(cmd, cwd=str(self.kernel.config.working_dir), timeout=180)
            out = ((proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")).strip()
        except subprocess.TimeoutExpired:
            return "Touchstone timed out after 180s for `%s`." % cmd
        ok = proc.returncode == 0
        body = "\n".join(out.splitlines()[-40:]) if out else "(no output)"
        return "%s `%s` — exit %d in %.1fs\n\n```\n%s\n```" % (
            "**Touchstone passed.**" if ok else "**Touchstone failed.**",
            cmd, proc.returncode, time.time() - t0, body[:6000]
        )

    def execute_slash(self, raw: str) -> Dict[str, Any]:
        """Handle a slash command synchronously (fast local reads).

        Returns a directive dict consumed by the UI:
          - action="render": display markdown (or plain) panel with title/body
          - action="model_picker" / "session_picker" / "confirm_rollback" / "run_async" / "quit"
        """
        parts = raw.strip().split(maxsplit=1)
        cmd = parts[0].lower()
        arg = parts[1].strip() if len(parts) > 1 else ""
        if cmd == "/exit":
            cmd = "/quit"
        if cmd in ("/help", "/h"):
            return {"action": "render", "title": "Help & Myth Glossary", "body": help_markdown(), "markdown": True}
        if cmd == "/models":
            try:
                models = self.list_models()
                lines = ["### Available Models (`%d`)" % len(models), ""]
                for m in models:
                    lines.append(("- **%s** — active" if m == self.model else "- %s") % ("`%s`" % m if m == self.model else "`%s`" % m))
                return {"action": "render", "title": "Models", "body": "\n".join(lines), "markdown": True}
            except Exception as exc:
                return {"action": "render", "title": "Models error", "body": str(exc), "markdown": False, "tone": "error"}
        if cmd == "/model":
            if arg:
                self.set_model(arg)
                return {"action": "render", "title": "Model switched", "body": "Now consulting **`%s`** (Forge follows this model)." % self.model, "markdown": True}
            return {"action": "model_picker"}
        if cmd == "/sessions":
            rows = self.list_sessions()
            if not rows:
                return {"action": "render", "title": "Sessions", "body": "No saved sessions yet under this agent home.", "markdown": False}
            lines = ["### Recent Sessions", "", "| Session | Modified | Opening prompt |", "|---|---|---|"]
            for r in rows:
                mark = " *(current)*" if r["current"] else ""
                lines.append("| `%s`%s | %s | %s |" % (r["id"], mark, r["mtime"], r["preview"].replace("|", "/")))
            lines.append("\nResume with `/resume <session_id>` or `/resume` for a picker.")
            return {"action": "render", "title": "Sessions", "body": "\n".join(lines), "markdown": True}
        if cmd == "/resume":
            if arg:
                try:
                    msg = self.resume_session(arg)
                    return {"action": "render", "title": "Resumed", "body": msg, "markdown": True, "refresh_history": True}
                except Exception as exc:
                    return {"action": "render", "title": "Resume failed", "body": str(exc), "markdown": False, "tone": "error"}
            return {"action": "session_picker"}
        if cmd == "/diff":
            return {"action": "render", "title": "Workspace Diff", "body": self.workspace_diff_text(), "markdown": True}
        if cmd == "/rollback":
            return {"action": "confirm_rollback", "session_id": arg or self.kernel.session_id}
        if cmd == "/clear":
            msg = self.clear_session()
            return {"action": "render", "title": "New session", "body": msg, "markdown": True, "cleared": True}
        if cmd == "/status":
            return {"action": "render", "title": "Status", "body": self.status_markdown(), "markdown": True}
        if cmd == "/tools":
            return {"action": "render", "title": "Tools", "body": self.tools_markdown(), "markdown": True}
        if cmd == "/skills":
            return {"action": "render", "title": "Disciplines", "body": self.skills_markdown(), "markdown": True}
        if cmd == "/capital":
            return {"action": "render", "title": "Capital Book", "body": self.capital_markdown(), "markdown": True}
        if cmd in ("/gild", "/chrysos"):
            return {"action": "run_async", "job": "gild", "label": "Gilding at the Chrysos furnace", "arg": arg}
        if cmd == "/touchstone":
            return {"action": "run_async", "job": "touchstone", "label": "Testing at the Touchstone", "arg": arg}
        if cmd == "/cancel":
            self.request_cancel()
            return {"action": "render", "title": "Interrupted", "body": "Cancel signal sent to the running assembly.", "markdown": False}
        if cmd == "/quit":
            return {"action": "quit"}
        return {
            "action": "render",
            "title": "Unknown command",
            "body": "`%s` is not a known command. Type `/help` for the command list and myth glossary, or `/` to browse." % cmd,
            "markdown": False,
            "tone": "error",
        }

    def run_job(self, job: str, arg: str = "") -> str:
        if job == "gild":
            return self.gild_now()
        if job == "touchstone":
            return self.run_touchstone(arg)
        return "Unknown job %s" % job
