"""Plain line-mode terminal interface for Agora (standard library only).

This is the fallback front-end when the optional Textual package is not
installed or stdout/stdin is not a TTY. It shares AgoraBridge with the
full-screen TUI: the same slash commands, streaming deltas, tool status
lines, Talos seal prompt and error panels, all driven by keyboard input.
"""

from __future__ import annotations

import argparse
import os
import queue
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, TextIO

from . import brand
from .bridge import AgoraBridge, BridgeConfig

RESET = "\x1b[0m"
STYLES = {
    "gold": "38;5;179",
    "bronze": "38;5;179",
    "teal": "38;5;73",
    "green": "38;5;107",
    "red": "38;5;167",
    "dim": "2",
    "marble": "38;5;252",
}
TONE_COLOR = {"error": "red", "gold": "gold", "warn": "gold"}

_INLINE_RE = re.compile(r"\*\*|`")
_TABLE_SEP_RE = re.compile(r"^\|[\s:|-]+\|$")
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")


def strip_inline(text: str) -> str:
    return _INLINE_RE.sub("", text)


def plain_markdown(text: str) -> str:
    """Render the markdown used by panels as readable plain terminal text."""
    out: List[str] = []
    in_code = False
    for raw in str(text or "").splitlines():
        line = raw.rstrip()
        if line.strip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            out.append("    " + line)
            continue
        if _TABLE_SEP_RE.match(line.strip()) and "-" in line:
            continue
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            cells = [strip_inline(c.strip()) for c in stripped.strip("|").split("|")]
            out.append("  " + "  ".join(cells))
            continue
        m = _HEADING_RE.match(stripped)
        if m:
            title = strip_inline(m.group(2)).strip()
            out.append(("── %s ──" % title) if len(m.group(1)) <= 3 else title)
            continue
        out.append(strip_inline(line))
    return "\n".join(out)


class PlainUI:
    def __init__(
        self,
        bridge: AgoraBridge,
        color: Optional[bool] = None,
        input_fn: Optional[Callable[[str], str]] = None,
        out: Optional[TextIO] = None,
        err: Optional[TextIO] = None,
    ):
        self.bridge = bridge
        self.out = out or sys.stdout
        self.err = err or sys.stderr
        if color is None:
            color = bool(getattr(self.out, "isatty", lambda: False)()) and not os.environ.get("NO_COLOR")
        self.color = bool(color)
        self.input_fn = input_fn or input
        self._at_line_start = True
        self._reasoning_open = False
        self._talos_session = False
        self._eof = False
        self._pending_tools: Dict[str, List[str]] = {}
        self._last_session = ""

    # ------------------------------------------------------------------
    # Output helpers
    # ------------------------------------------------------------------
    def _style(self, text: str, color: Optional[str] = None, bold: bool = False) -> str:
        if not self.color or (not color and not bold):
            return text
        codes = []
        if bold:
            codes.append("1")
        if color and color in STYLES:
            codes.append(STYLES[color])
        if not codes:
            return text
        return "\x1b[%sm%s%s" % (";".join(codes), text, RESET)

    def _line_break(self) -> None:
        if not self._at_line_start:
            self.out.write("\n")
            self.out.flush()
            self._at_line_start = True

    def _emit(self, text: str, color: Optional[str] = None, bold: bool = False) -> None:
        self._line_break()
        self.out.write(self._style(text, color, bold) + "\n")
        self.out.flush()
        self._at_line_start = True

    def _close_reasoning(self) -> None:
        if self._reasoning_open:
            self._reasoning_open = False
            self._line_break()

    def _prompt(self) -> str:
        return self._style("Ω › ", "gold", bold=True) if self.color else "Ω › "

    def _banner(self) -> None:
        b = self.bridge
        cwd = str(b.kernel.config.working_dir)
        home = str(Path.home())
        if cwd.startswith(home):
            cwd = "~" + cwd[len(home):]
        endpoint = getattr(b.client, "base_url", "") or "scripted"
        snapshot = "on" if b.kernel.snapshot is not None else "off"
        for line in brand.banner_ansi(self.color):
            self._emit("  " + line)
        self._emit("  " + " " * brand.TAGLINE_INDENT + brand.tagline_ansi(self.color) + self._style("  ·  plain terminal", "dim"))
        self._emit("  model    : %s" % b.model, "marble")
        self._emit("  endpoint : %s" % endpoint, "marble")
        self._emit("  project  : %s   snapshot: %s" % (cwd, snapshot), "marble")
        self._emit("  session  : %s" % b.kernel.session_id, "marble")
        self._emit("  Type a task and press Enter.  /help commands & glossary  ·  /quit leave  ·  Ctrl+C interrupts", "dim")

    def _print_panel(self, title: str, body: str, tone: str = "dim", markdown: bool = True) -> None:
        self._close_reasoning()
        self._line_break()
        color = TONE_COLOR.get(tone or "dim", "bronze")
        self._emit("── %s ──" % (title or "Notice"), color, bold=True)
        rendered = plain_markdown(body) if markdown else str(body or "")
        if rendered.strip():
            self.out.write(rendered.rstrip() + "\n")
            self.out.flush()
        self._at_line_start = True

    def _write_delta(self, text: str) -> None:
        if not text:
            return
        self._close_reasoning()
        self.out.write(text)
        self.out.flush()
        self._at_line_start = text.endswith("\n")

    def _write_reasoning(self, text: str) -> None:
        if not text:
            return
        if not self._reasoning_open:
            self._line_break()
            self.out.write(self._style("  [reasoning] ", "dim"))
            self._reasoning_open = True
            self._at_line_start = False
        self.out.write(self._style(text, "dim"))
        self.out.flush()
        self._at_line_start = text.endswith("\n")

    # ------------------------------------------------------------------
    # Event handling
    # ------------------------------------------------------------------
    def _consume_event(self, ev: Dict[str, Any]) -> Optional[str]:
        et = ev.get("type")
        if et == "delta":
            self._write_delta(ev.get("text", ""))
        elif et == "assistant_message":
            self._close_reasoning()
            text = str(ev.get("text") or "")
            if text:
                self._line_break()
                self.out.write(text if text.endswith("\n") else text + "\n")
                self.out.flush()
                self._at_line_start = True
        elif et == "reasoning":
            self._write_reasoning(ev.get("text", ""))
        elif et == "turn_start":
            self._pending_tools.clear()
            self._emit("  consulting the oracle…  (Ctrl+C interrupts)", "dim")
        elif et == "tool_start":
            self._close_reasoning()
            name = ev.get("name", "Tool")
            preview = ev.get("preview", "")
            self._pending_tools.setdefault(name, []).append(preview)
            self._emit("  → %s  %s" % (name, preview), "teal")
        elif et == "tool_end":
            self._close_reasoning()
            name = ev.get("name", "Tool")
            previews = self._pending_tools.get(name) or []
            preview = previews.pop(0) if previews else ""
            ok = bool(ev.get("ok"))
            mark = "✓" if ok else "✗"
            color = "green" if ok else "red"
            summary = (ev.get("output") or "").strip()
            if not ok and not summary:
                summary = "(error)"
            summary = " ".join(summary.split())[:150]
            duration = float(ev.get("duration") or 0.0)
            self._line_break()
            prefix = "  %s %s" % (self._style(mark, color, bold=True), name)
            if preview:
                prefix += "  " + preview
            self.out.write("%s  %.2fs  %s\n" % (prefix, duration, self._style(summary, "dim" if ok else "red")))
            self.out.flush()
            self._at_line_start = True
        elif et == "retry":
            self._close_reasoning()
            self._emit(
                "  ! Oracle storm — retry %s/%s: %s"
                % (ev.get("attempt"), ev.get("total"), str(ev.get("error") or "")[:160]),
                "gold",
            )
        elif et == "permission":
            self._close_reasoning()
            self._handle_permission(ev)
        elif et == "turn_end":
            self._close_reasoning()
            self._print_verdict(ev)
        elif et == "notice":
            self._print_panel(ev.get("title", ""), ev.get("body", ""), ev.get("tone", "dim"), True)
        elif et == "session_loaded":
            self._print_session_history(ev.get("messages") or [])
        elif et == "session_cleared":
            self._print_panel(
                "New session",
                "Session `%s`. Fresh transcript; model, project and snapshots are unchanged." % ev.get("session_id", ""),
                "dim",
                True,
            )
        return et

    def _handle_permission(self, ev: Dict[str, Any]) -> None:
        action = ev.get("action", "")
        reason = ev.get("reason", "")
        if self._talos_session:
            self.bridge.answer_permission(True)
            self._emit("  Talos seal (session): auto-permitted %s" % str(action)[:160], "gold")
            return
        self._line_break()
        self._emit("── Talos — bronze seal required ──", "gold", bold=True)
        self._emit("  action : %s" % action, "marble")
        if reason:
            self._emit("  reason : %s" % reason, "dim")
        try:
            choice = self.input_fn(
                "  Seal? [y] once  [a] rest of session  [N] refuse › "
            ).strip().lower()
        except EOFError:
            self._line_break()
            self._eof = True
            choice = ""
        except KeyboardInterrupt:
            self._line_break()
            choice = ""
        if choice in ("y", "yes"):
            self.bridge.answer_permission(True)
            self._emit("  ✓ sealed once", "green")
        elif choice in ("a", "all", "session"):
            self._talos_session = True
            self.bridge.answer_permission(True)
            self._emit("  ✓ sealed for the rest of this session", "green")
        else:
            self.bridge.answer_permission(False)
            self._emit("  ✗ refused — Talos denies this command", "red")

    def _print_verdict(self, ev: Dict[str, Any]) -> None:
        ok = bool(ev.get("ok"))
        interrupted = bool(ev.get("interrupted"))
        if ok:
            mark, word, color = "✓", "Verified", "green"
        elif interrupted:
            mark, word, color = "◌", "Interrupted", "gold"
        else:
            mark, word, color = "✗", "Unverified", "red"
        stats = "%.1fs · %s turns · %s calls" % (
            float(ev.get("elapsed") or 0.0),
            ev.get("iterations", "?"),
            ev.get("tool_calls", "?"),
        )
        changes = ev.get("changes") or {}
        if isinstance(changes, dict) and any(changes.values()):
            stats += "  ·  " + "  ".join("%s:%s" % (str(k).capitalize(), v) for k, v in changes.items() if v)
        cost = ev.get("cost_cny")
        if cost is not None:
            stats += "  ·  ¥%.4f" % float(cost)
        self._line_break()
        self.out.write(
            "  %s %s  %s\n"
            % (self._style(mark, color, bold=True), self._style(word, color, bold=True), self._style(stats, "dim"))
        )
        self.out.flush()
        self._at_line_start = True
        reason = str(ev.get("reason") or "")
        if reason and not ok and not interrupted:
            self._emit("  reason: %s" % reason, "red")
        sid = str(ev.get("session_id") or "")
        if sid:
            self._last_session = sid
            self._emit("  session %s  ·  /diff to inspect  ·  /rollback to restore" % sid, "dim")

    def _print_session_history(self, messages: List[Dict[str, Any]]) -> None:
        self._print_panel(
            "Session Resumed",
            "Restored **%d** messages from the archived scroll." % len(messages),
            "gold",
            True,
        )
        for m in messages[-60:]:
            role = m.get("role")
            if role == "user":
                text = " ".join(str(m.get("content") or "").split())[:180]
                self._emit("  [archived] ἄρχων : %s" % text, "dim")
            elif role == "assistant":
                text = " ".join(str(m.get("content") or "").split())[:180]
                if text:
                    self._emit("  [archived] oracle: %s" % text, "dim")
            elif role == "tool":
                text = " ".join(str(m.get("content") or "").split())[:120]
                self._emit("  [archived] %s: %s" % (m.get("name", "tool"), text), "dim")

    # ------------------------------------------------------------------
    # Turn execution and event pump
    # ------------------------------------------------------------------
    def _pump(self, stop: Callable[[str], bool]) -> None:
        while True:
            try:
                ev = self.bridge.events.get(timeout=0.05)
            except queue.Empty:
                continue
            except KeyboardInterrupt:
                self.bridge.request_cancel()
                self._line_break()
                self._emit("  ! Hermes' caduceus raised — cancelling the running turn…", "gold")
                continue
            et = self._consume_event(ev)
            if et and stop(et):
                return

    def _drain_pending(self) -> None:
        while True:
            try:
                ev = self.bridge.events.get_nowait()
            except queue.Empty:
                break
            except KeyboardInterrupt:
                break
            self._consume_event(ev)

    def _run_turn(self, prompt: str) -> None:
        self._pending_tools.clear()
        worker = threading.Thread(target=self.bridge.run_turn, args=(prompt,), daemon=True)
        worker.start()
        self._pump(lambda et: et == "turn_end")
        worker.join(timeout=5.0)
        self._drain_pending()
        self._line_break()

    # ------------------------------------------------------------------
    # Slash directives
    # ------------------------------------------------------------------
    def _handle_directive(self, d: Dict[str, Any]) -> bool:
        action = d.get("action")
        if action == "quit":
            self.bridge.close()
            return True
        if action == "render":
            if not d.get("cleared") and not d.get("refresh_history"):
                self._print_panel(
                    d.get("title", ""),
                    d.get("body", ""),
                    d.get("tone", "dim"),
                    bool(d.get("markdown", True)),
                )
        elif action == "model_picker":
            self._model_picker()
        elif action == "session_picker":
            self._session_picker()
        elif action == "confirm_rollback":
            self._confirm_rollback(str(d.get("session_id") or ""))
        elif action == "run_async":
            self._run_job(str(d.get("job") or ""), str(d.get("arg") or ""), str(d.get("label") or "Working"))
        self._drain_pending()
        return False

    def _ask_choice(self, prompt: str) -> str:
        try:
            return self.input_fn(prompt).strip()
        except EOFError:
            self._line_break()
            self._eof = True
            return ""
        except KeyboardInterrupt:
            self._line_break()
            return ""

    def _model_picker(self) -> None:
        self._emit("  querying the endpoint catalogue…", "dim")
        try:
            models = self.bridge.list_models()
        except Exception as exc:
            self._print_panel("Models error", str(exc), "error", False)
            return
        for i, m in enumerate(models, 1):
            suffix = "   * active" if m == self.bridge.model else ""
            self._emit("  %2d) %s%s" % (i, m, suffix), "marble" if m == self.bridge.model else None)
        choice = self._ask_choice("  Choose number or model id (Enter cancels) › ")
        if not choice:
            self._emit("  cancelled", "dim")
            return
        name = choice
        if choice.isdigit():
            idx = int(choice)
            if 1 <= idx <= len(models):
                name = models[idx - 1]
        try:
            self.bridge.set_model(name)
            self._print_panel("Model switched", "Now consulting **`%s`** (Forge follows this model)." % self.bridge.model, "gold", True)
        except Exception as exc:
            self._print_panel("Switch failed", str(exc), "error", False)

    def _session_picker(self) -> None:
        rows = self.bridge.list_sessions(limit=30)
        if not rows:
            self._print_panel("Sessions", "No saved sessions yet under this agent home.", "dim", False)
            return
        self._emit("── Archived Scrolls — resume a session ──", "bronze", bold=True)
        for i, r in enumerate(rows, 1):
            mark = "  * current" if r.get("current") else ""
            self._emit("  %2d) %-22s %s  %s%s" % (i, r["id"], r["mtime"], r["preview"][:64], mark))
        choice = self._ask_choice("  Choose number or session id (Enter cancels) › ")
        if not choice:
            self._emit("  cancelled", "dim")
            return
        sid = choice
        if choice.isdigit():
            idx = int(choice)
            if 1 <= idx <= len(rows):
                sid = rows[idx - 1]["id"]
        try:
            self.bridge.resume_session(sid)
        except Exception as exc:
            self._print_panel("Resume failed", str(exc), "error", False)

    def _confirm_rollback(self, session_id: str) -> None:
        sid = session_id or self.bridge.kernel.session_id
        self._emit("── Restore the Agora Snapshot? ──", "gold", bold=True)
        self._emit(
            "  Undo file edits/deletions and remove files created by session %s." % sid,
            "marble",
        )
        choice = self._ask_choice("  Restore snapshot? [y/N] › ").lower()
        if choice not in ("y", "yes"):
            self._emit("  cancelled", "dim")
            return
        try:
            msg = self.bridge.rollback(sid)
        except Exception as exc:
            self._print_panel("Rollback failed", str(exc), "error", False)
            return
        self._print_panel("Workspace Restored", msg, "gold", True)

    def _run_job(self, job: str, arg: str, label: str) -> None:
        self._emit("  · %s… (Ctrl+C interrupts)" % label, "dim")
        try:
            out = self.bridge.run_job(job, arg)
        except KeyboardInterrupt:
            self._line_break()
            self._emit("  ◌ Interrupted", "gold")
            return
        except Exception as exc:
            self._print_panel(label + " failed", str(exc), "error", False)
            return
        self._print_panel(label, out, "gold", True)

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------
    def _leave_notice(self) -> None:
        sid = self._last_session or self.bridge.kernel.session_id
        self._line_break()
        self._emit("  Leaving the Agora. Session %s saved." % sid, "dim")
        self._emit("  Resume with: agora ui --resume %s" % sid, "dim")

    def run(self) -> int:
        self._banner()
        while True:
            if self._eof:
                self._leave_notice()
                self.bridge.close()
                return 0
            try:
                line = self.input_fn(self._prompt())
            except EOFError:
                self._leave_notice()
                self.bridge.close()
                return 0
            except KeyboardInterrupt:
                self._line_break()
                self._emit("  (interrupted — press Ctrl+D or type /quit to leave)", "dim")
                continue
            raw = line.strip()
            if not raw:
                continue
            if raw.startswith("/"):
                directive = self.bridge.execute_slash(raw)
                if self._handle_directive(directive):
                    self._leave_notice()
                    return 0
                continue
            self._run_turn(raw)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="agora ui --plain", description="Plain line-mode terminal interface for Agora")
    parser.add_argument("--cwd", default=".", help="project directory")
    parser.add_argument("--home", default="", help="agent home directory")
    parser.add_argument("--model", default="", help="model id (defaults to AGORA_LLM_MODEL)")
    parser.add_argument("--base-url", default="", help="OpenAI-compatible base URL (or AGORA_LLM_BASE_URL)")
    parser.add_argument("--api-key", default="", help="API key (or AGORA_LLM_API_KEY)")
    parser.add_argument("--num-ctx", type=int, default=0, help="context tokens (local Ollama)")
    parser.add_argument("--resume", default="", help="session id to resume on start")
    parser.add_argument("--no-snapshot", action="store_true", help="disable workspace snapshots")
    parser.add_argument("--no-color", action="store_true", help="disable ANSI colour")
    parser.add_argument("--prices", default="", help="token prices in CNY per 1M tokens as input,cache_read,output")
    parser.add_argument("--max-cost", type=float, default=0.0, help="stop before new tool work once estimated cost reaches this CNY amount")
    args = parser.parse_args(argv)

    from ..core.usage import parse_prices

    try:
        prices = parse_prices(args.prices or "")
    except ValueError as exc:
        print("price error: %s" % exc, file=sys.stderr)
        return 2
    if args.max_cost > 0 and not prices:
        print("--max-cost needs --prices input,cache_read,output", file=sys.stderr)
        return 2

    model = args.model or os.environ.get("AGORA_LLM_MODEL", "")
    cfg = BridgeConfig(
        home=Path(args.home).expanduser() if args.home else Path.home() / ".agora",
        cwd=Path(args.cwd).expanduser().resolve(),
        model=model,
        base_url=args.base_url,
        api_key=args.api_key,
        num_ctx=args.num_ctx,
        snapshot=not args.no_snapshot,
        resume=args.resume,
        prices=prices,
        max_cost_cny=args.max_cost,
    )
    try:
        bridge = AgoraBridge(config=cfg)
    except Exception as exc:
        print("Could not start Agora: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 1
    ui = PlainUI(bridge, color=False if args.no_color else None)
    try:
        return ui.run()
    finally:
        bridge.close()


if __name__ == "__main__":
    raise SystemExit(main())
