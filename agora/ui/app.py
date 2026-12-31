"""Agora — Ancient Greek styled terminal interface (Textual).

Interaction model inspired by Claude Code / OpenCode / Codex:
  - full-screen transcript with scrollback, collapsible tool cards, live markdown
  - fixed bottom multi-line composer (Enter submits, Ctrl+J / Shift+Enter newline)
  - inline slash-command palette above the composer
  - bronze-tablet modals for Talos seals, model/session pickers and rollback
"""

from __future__ import annotations

import queue
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from rich.text import Text
from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import OptionList, Static, TextArea
from textual.widgets.option_list import Option

from . import theme
from .bridge import AgoraBridge, BridgeConfig
from .modals import ConfirmModal, PickerModal, TalosModal
from .widgets import (
    AssistantBlock,
    HeroCard,
    NoticePanel,
    StatusBar,
    ThoughtBlock,
    ToolCard,
    TopBar,
    UserPrompt,
)


def _build_css() -> str:
    css = theme.CSS_TEMPLATE
    for name in (
        "BG", "PANEL", "PANEL_ALT", "BORDER", "BRONZE", "GOLD", "BRONZE_DEEP",
        "AEGEAN", "LAUREL", "TERRA", "MARBLE", "DIM", "MUTED", "ORACLE",
    ):
        css = css.replace("__%s__" % name, getattr(theme, name))
    return css


class ComposerTextArea(TextArea):
    """Enter submits; Ctrl+J (and Shift+Enter where supported) inserts newline."""

    async def _on_key(self, event: events.Key) -> None:
        if event.key == "enter":
            self.app.action_submit_composer()  # type: ignore[attr-defined]
            event.stop()
            event.prevent_default()
        elif event.key in ("ctrl+j", "shift+enter"):
            self.insert("\n")
            event.stop()
            event.prevent_default()
        else:
            await super()._on_key(event)


class AgoraApp(App):
    TITLE = "ΑΓΟΡΑ · 𝓐𝓰𝓸𝓻𝓪"
    SUB_TITLE = "Assembly of Logos"
    CSS = _build_css()

    BINDINGS = [
        Binding("ctrl+q", "quit_app", "Quit", priority=True),
        Binding("escape", "escape_action", "Interrupt / Menu", priority=False),
        Binding("ctrl+c", "ctrl_c", "Interrupt", priority=True),
    ]

    def __init__(self, bridge: Optional[AgoraBridge] = None, config: Optional[BridgeConfig] = None):
        super().__init__()
        self.bridge = bridge or AgoraBridge(config=config)
        self._stream_block: Optional[AssistantBlock] = None
        self._thought_block: Optional[ThoughtBlock] = None
        self._pending_cards: Dict[str, List[ToolCard]] = {}
        self._turn_start = 0.0
        self._turn_tools = 0
        self._phase_idx = 0
        self._slash_entries: List[Dict[str, str]] = []
        self._talos_session = False
        self._seen_cancel_notice = False

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------
    def compose(self) -> ComposeResult:
        b = self.bridge
        cwd = str(b.kernel.config.working_dir)
        self.topbar = TopBar(cwd, b.model, getattr(b.client, "base_url", "") or "")
        yield self.topbar
        with VerticalScroll(id="transcript"):
            yield HeroCard(b.model, cwd, b.kernel.session_id)
        with Vertical(id="dock"):
            yield OptionList(id="slash-menu")
            with Horizontal(id="input-row"):
                yield Static(Text("Ω", style=f"bold {theme.GOLD}"), id="prompt-sigil")
                yield ComposerTextArea(
                    id="composer",
                    placeholder="Speak to the Oracle, Archon…   (/ for commands, /help for myth terms)",
                )
            yield StatusBar("", id="statusbar")
            yield Static(
                Text.from_markup(
                    f"[{theme.BRONZE}]Enter[/] decree   [{theme.BRONZE}]Ctrl+J[/] newline   "
                    f"[{theme.BRONZE}]/[/] commands   [{theme.BRONZE}]Esc[/] interrupt   "
                    f"[{theme.BRONZE}]Ctrl+Q[/] leave   [{theme.MUTED}]Click a tool card to expand"
                ),
                id="keybar",
            )

    def on_mount(self) -> None:
        self.transcript = self.query_one("#transcript", VerticalScroll)
        self.composer = self.query_one("#composer", ComposerTextArea)
        self.status = self.query_one("#statusbar", StatusBar)
        self.set_interval(0.04, self._drain_events)
        self.set_interval(0.25, self._tick_status)
        self.composer.focus()
        self._refresh_status()

    # ------------------------------------------------------------------
    # Transcript helpers
    # ------------------------------------------------------------------
    def _mount(self, widget: Any) -> None:
        self.transcript.mount(widget)
        self.transcript.scroll_end(animate=False)

    def _close_assistant(self) -> None:
        self._stream_block = None
        self._thought_block = None

    def _append_delta(self, text: str) -> None:
        self._thought_block = None
        if self._stream_block is None:
            if not text.strip():
                return
            self._stream_block = AssistantBlock()
            self._mount(self._stream_block)
        self._stream_block.append_delta(text)

    def _append_reasoning(self, text: str) -> None:
        if self._stream_block is not None or not text:
            return
        if self._thought_block is None:
            self._thought_block = ThoughtBlock()
            self._mount(self._thought_block)
        self._thought_block.append_text(text)

    def _rebuild_from_messages(self, messages: List[Dict[str, Any]]) -> None:
        self.transcript.remove_children()
        self._close_assistant()
        cwd = str(self.bridge.kernel.config.working_dir)
        self.transcript.mount(HeroCard(self.bridge.model, cwd, self.bridge.kernel.session_id))
        for m in messages:
            role = m.get("role")
            if role == "user":
                content = str(m.get("content") or "")
                self.transcript.mount(UserPrompt(content))
            elif role == "assistant":
                content = str(m.get("content") or "").strip()
                if content:
                    self.transcript.mount(AssistantBlock(text=content))
            elif role == "tool":
                card = ToolCard(m.get("name", "Tool"), {}, "restored from scroll")
                card.complete(True, str(m.get("content") or "")[:1200], 0.0)
                self.transcript.mount(card)
        self.transcript.scroll_end(animate=False)

    # ------------------------------------------------------------------
    # Composer & slash palette
    # ------------------------------------------------------------------
    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        if event.text_area.id == "composer":
            self._update_slash_menu()

    def _composer_prefix(self) -> str:
        cursor_line, cursor_col = self.composer.cursor_location
        if cursor_line != 0:
            return ""
        first = self.composer.text.split("\n")[0]
        return first[:cursor_col]

    def _update_slash_menu(self) -> None:
        menu = self.query_one("#slash-menu", OptionList)
        prefix = self._composer_prefix()
        if not prefix.startswith("/") or " " in prefix.strip():
            menu.display = False
            return
        self._slash_entries = self.bridge.slash_menu_entries(prefix)
        if not self._slash_entries:
            menu.display = False
            return
        menu.clear_options()
        for e in self._slash_entries:
            menu.add_option(Option(Text(e["display"], style=theme.MARBLE)))
        menu.highlighted = 0
        menu.display = True

    def on_key(self, event: events.Key) -> None:
        menu = self.query_one("#slash-menu", OptionList)
        if menu.display:
            if event.key == "down":
                menu.action_cursor_down()
                event.stop()
                event.prevent_default()
            elif event.key == "up":
                menu.action_cursor_up()
                event.stop()
                event.prevent_default()
            elif event.key == "tab":
                self._complete_slash_selection()
                event.stop()
                event.prevent_default()

    def _complete_slash_selection(self) -> None:
        menu = self.query_one("#slash-menu", OptionList)
        idx = menu.highlighted if menu.highlighted is not None else 0
        if not self._slash_entries or idx >= len(self._slash_entries):
            return
        cmd = self._slash_entries[idx]["command"]
        self.composer.load_text(cmd + " ")
        self.composer.move_cursor((0, len(cmd) + 1))
        self._update_slash_menu()
        self.composer.focus()

    def action_submit_composer(self) -> None:
        raw = self.composer.text.strip()
        if not raw:
            return
        self.composer.load_text("")
        self._update_slash_menu()
        self.composer.focus()
        self._dispatch_input(raw)

    def _dispatch_input(self, raw: str) -> None:
        if raw.startswith("/"):
            directive = self.bridge.execute_slash(raw)
            self._handle_directive(directive)
            return
        if self.bridge.busy:
            self.notify("The Oracle is still speaking — press Esc to interrupt first.", severity="warning")
            return
        self._turn_tools = 0
        self._seen_cancel_notice = False
        self._close_assistant()
        self._mount(UserPrompt(raw))
        self._refresh_status()
        threading.Thread(target=self.bridge.run_turn, args=(raw,), daemon=True).start()

    # ------------------------------------------------------------------
    # Slash directives
    # ------------------------------------------------------------------
    def _handle_directive(self, d: Dict[str, Any]) -> None:
        action = d.get("action")
        if action == "render":
            self._close_assistant()
            if not d.get("cleared") and not d.get("refresh_history"):
                self._mount(
                    NoticePanel(
                        d.get("title", ""),
                        d.get("body", ""),
                        tone=d.get("tone", "dim"),
                        markdown=bool(d.get("markdown", True)),
                    )
                )
            self.topbar.set_model(self.bridge.model)
            self._refresh_status()
        elif action == "model_picker":
            self._open_model_picker()
        elif action == "session_picker":
            self._open_session_picker()
        elif action == "confirm_rollback":
            sid = d.get("session_id", "")

            def _cb(ok: Any) -> None:
                if ok:
                    try:
                        msg = self.bridge.rollback(sid)
                    except Exception as exc:
                        msg = f"Rollback failed: {exc}"
                    self._mount(NoticePanel("Workspace Restored", msg, tone="gold", markdown=False))
                    self._refresh_status()

            self.push_screen(
                ConfirmModal("Restore the Agora Snapshot?", f"Undo file edits/deletions and remove files created by session `{sid}`."),
                _cb,
            )
        elif action == "run_async":
            job = d.get("job", "")
            label = d.get("label", "Working")
            arg = d.get("arg", "")
            self._mount(NoticePanel(label, "The assembly is at work; results will appear here.", markdown=False))

            def _job() -> None:
                try:
                    out = self.bridge.run_job(job, arg)
                    self.bridge.events.put({"type": "notice", "title": label, "body": out, "tone": "gold"})
                except Exception as exc:
                    self.bridge.events.put({"type": "notice", "title": label + " failed", "body": str(exc), "tone": "error"})
                self.bridge.events.put({"type": "refresh_topbar"})

            threading.Thread(target=_job, daemon=True).start()
        elif action == "quit":
            self.action_quit_app()

    def _open_model_picker(self) -> None:
        self._mount(NoticePanel("Opening Oracle Roll", "Querying the endpoint catalogue…", markdown=False))

        def _fetch() -> None:
            try:
                models = self.bridge.list_models()
                items = [(m, m, "active" if m == self.bridge.model else "") for m in models]
            except Exception as exc:
                items = [(self.bridge.model, self.bridge.model, str(exc)[:50])]
            self.bridge.events.put({"type": "_show_model_picker", "items": items})

        threading.Thread(target=_fetch, daemon=True).start()

    def _show_model_picker_now(self, items: List[tuple]) -> None:
        def _cb(chosen: Any) -> None:
            if chosen:
                try:
                    self.bridge.set_model(str(chosen))
                    self.topbar.set_model(self.bridge.model)
                    self._mount(NoticePanel("Model switched", f"Now consulting `{self.bridge.model}`.", markdown=True))
                except Exception as exc:
                    self._mount(NoticePanel("Switch failed", str(exc), tone="error", markdown=False))

        self.push_screen(PickerModal("Delphic Oracles — choose a model", f"Current: {self.bridge.model}", items), _cb)

    def _open_session_picker(self) -> None:
        rows = self.bridge.list_sessions(limit=30)
        items = [(r["id"], r["id"], r["preview"][:60]) for r in rows]

        def _cb(chosen: Any) -> None:
            if chosen:
                try:
                    self.bridge.resume_session(str(chosen))
                except Exception as exc:
                    self._mount(NoticePanel("Resume failed", str(exc), tone="error", markdown=False))

        self.push_screen(PickerModal("Archived Scrolls — resume a session", "Choose a past session to restore its context", items), _cb)

    # ------------------------------------------------------------------
    # Event pump from bridge
    # ------------------------------------------------------------------
    def _drain_events(self) -> None:
        deltas: List[str] = []
        evs: List[Dict[str, Any]] = []
        while True:
            try:
                evs.append(self.bridge.events.get_nowait())
            except queue.Empty:
                break
        for ev in evs:
            et = ev.get("type")
            if et == "delta":
                deltas.append(ev.get("text", ""))
                continue
            self._flush_delta_batch(deltas)
            deltas.clear()
            self._handle_bridge_event(et, ev)
        self._flush_delta_batch(deltas)
        if evs:
            self.transcript.scroll_end(animate=False)
            self._refresh_status()

    def _flush_delta_batch(self, deltas: List[str]) -> None:
        if deltas:
            self._append_delta("".join(deltas))
            if self._stream_block is not None:
                self._stream_block.flush()

    def _handle_bridge_event(self, et: Optional[str], ev: Dict[str, Any]) -> None:
        if et == "reasoning":
            self._append_reasoning(ev.get("text", ""))
        elif et == "turn_start":
            self._turn_start = time.time()
            self._turn_tools = 0
            self._close_assistant()
        elif et == "assistant_message":
            text = ev.get("text", "")
            if self._stream_block is None:
                self._stream_block = AssistantBlock()
                self._mount(self._stream_block)
            self._stream_block.set_final(text)
        elif et == "tool_start":
            self._close_assistant()
            name = ev.get("name", "Tool")
            card = ToolCard(name, ev.get("args") or {}, ev.get("preview") or "")
            self._pending_cards.setdefault(name, []).append(card)
            self._turn_tools += 1
            self._mount(card)
        elif et == "tool_end":
            name = ev.get("name", "Tool")
            queue_for_name = self._pending_cards.get(name) or []
            card = queue_for_name.pop(0) if queue_for_name else None
            if card is None:
                card = ToolCard(name, ev.get("args") or {})
                self._mount(card)
            card.complete(bool(ev.get("ok")), ev.get("output") or "", float(ev.get("duration") or 0.0))
        elif et == "retry":
            self._mount(
                NoticePanel(
                    f"Oracle storm — retry {ev.get('attempt')}/{ev.get('total')}",
                    f"The messenger met a rough sea (`{ev.get('error')}`). Retrying with patient backoff…",
                    tone="gold",
                    markdown=True,
                )
            )
        elif et == "permission":
            self._handle_permission(ev)
        elif et == "turn_end":
            self._close_assistant()
            ok = bool(ev.get("ok"))
            changes = ev.get("changes") or {}
            ch_str = "  ".join(f"{k}:{v}" for k, v in changes.items() if v) if isinstance(changes, dict) else ""
            summary = Text()
            summary.append("✓ Verified" if ok else ("◌ Interrupted" if ev.get("interrupted") else "✗ Unverified"), style=f"bold {theme.LAUREL if ok else theme.TERRA}")
            summary.append(f"   {ev.get('elapsed', 0)}s  ·  {ev.get('iterations', '?')} turns  ·  {ev.get('tool_calls', '?')} calls", style=theme.DIM)
            if ch_str:
                summary.append(f"   ·  {ch_str}", style=theme.BRONZE)
            cost = ev.get("cost_cny")
            if cost is not None:
                summary.append(f"   ·  ¥{float(cost):.4f}", style=theme.GOLD)
            reason = ev.get("reason", "")
            if reason and not ok and not ev.get("interrupted"):
                summary.append(f"\n{reason}", style=theme.TERRA)
            self._mount(Static(summary))
            if ev.get("interrupted"):
                self._seen_cancel_notice = True
        elif et == "notice":
            self._mount(NoticePanel(ev.get("title", ""), ev.get("body", ""), tone=ev.get("tone", "dim")))
        elif et == "refresh_topbar":
            self.topbar.set_model(self.bridge.model)
        elif et == "session_loaded":
            self._rebuild_from_messages(ev.get("messages") or [])
            self.topbar.set_model(self.bridge.model)
        elif et == "session_cleared":
            self.transcript.remove_children()
            self._close_assistant()
            cwd = str(self.bridge.kernel.config.working_dir)
            self.transcript.mount(HeroCard(self.bridge.model, cwd, self.bridge.kernel.session_id))
        elif et == "_show_model_picker":
            self._show_model_picker_now(ev.get("items") or [])

    def _handle_permission(self, ev: Dict[str, Any]) -> None:
        box = ev.get("box") or {}
        done = ev.get("event")
        if self._talos_session:
            box["granted"] = True
            if done is not None:
                done.set()
            self._mount(NoticePanel("Talos Seal (Session)", f"Auto-permitted: {ev.get('action', '')[:200]}", tone="gold", markdown=False))
            return

        def _cb(choice: Any) -> None:
            if box.get("ui_answered"):
                return
            box["ui_answered"] = True
            if choice == "session":
                self._talos_session = True
                self.bridge.answer_permission(True)
            elif choice is True:
                self.bridge.answer_permission(True)
            else:
                self.bridge.answer_permission(False)

        self.push_screen(TalosModal(ev.get("action", ""), ev.get("reason", "")), _cb)

    # ------------------------------------------------------------------
    # Status ticker & actions
    # ------------------------------------------------------------------
    def _tick_status(self) -> None:
        self._refresh_status()

    def _refresh_status(self) -> None:
        busy = self.bridge.busy
        elapsed = time.time() - self._turn_start if busy and self._turn_start else 0.0
        if busy:
            self._phase_idx = int(elapsed // 4) % len(theme.PHASE_VERBS)
        verb = theme.PHASE_VERBS[self._phase_idx % len(theme.PHASE_VERBS)]
        spinner = theme.SPINNER[int(time.time() * 8) % len(theme.SPINNER)]
        compactions = getattr(self.bridge.kernel, "compactions", 0)
        self.status.render_state(busy, spinner, verb, elapsed, self._turn_tools, 0, 0, compactions)

    def action_escape_action(self) -> None:
        menu = self.query_one("#slash-menu", OptionList)
        if menu.display:
            menu.display = False
            return
        if self.bridge.busy:
            self.bridge.request_cancel()
            if not self._seen_cancel_notice:
                self._seen_cancel_notice = True
                self._mount(NoticePanel("Hermes' Caduceus Raised", "Interrupt signal sent to the running assembly…", tone="gold", markdown=False))

    def action_ctrl_c(self) -> None:
        if self.bridge.busy:
            self.bridge.request_cancel()
        else:
            self.action_quit_app()

    def action_quit_app(self) -> None:
        self.bridge.close()
        self.exit()

    async def on_unmount(self) -> None:
        self.bridge.close()


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    import os

    parser = argparse.ArgumentParser(prog="agora ui", description="Ancient Greek terminal interface for Agora")
    parser.add_argument("--cwd", default=".", help="project directory")
    parser.add_argument("--home", default="", help="agent home directory")
    parser.add_argument("--model", default="", help="model id (defaults to AGORA_LLM_MODEL or provider default)")
    parser.add_argument("--base-url", default="", help="OpenAI-compatible base URL (or AGORA_LLM_BASE_URL)")
    parser.add_argument("--api-key", default="", help="API key (or AGORA_LLM_API_KEY)")
    parser.add_argument("--num-ctx", type=int, default=0, help="context tokens (local Ollama)")
    parser.add_argument("--resume", default="", help="session id to resume on start")
    parser.add_argument("--no-snapshot", action="store_true", help="disable workspace snapshots")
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
    app = AgoraApp(config=cfg)
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
