"""Custom Textual widgets for the Agora Greek-myth interface."""

from __future__ import annotations

import difflib
import json
from pathlib import Path
from typing import Any, Dict, Optional

from rich.text import Text
from textual.containers import Horizontal, Vertical
from textual.widgets import Markdown, Static

from . import brand, theme


def short_cwd(path: str, limit: int = 46) -> str:
    home = str(Path.home())
    s = "~" + path[len(home):] if path.startswith(home) else path
    if len(s) > limit:
        parts = s.rstrip("/").split("/")
        tail = "/".join(parts[-2:]) if len(parts) >= 2 else s[-(limit - 4):]
        s = "…/" + tail if len("…/" + tail) <= limit else s[: limit - 1] + "…"
    return s


class TopBar(Horizontal):
    def __init__(self, cwd: str, model: str, provider_label: str):
        super().__init__(id="topbar")
        self.cwd = cwd
        self.model = model
        self.provider_label = provider_label

    def compose(self):
        yield Static(self._left(), id="tb-left")
        yield Static(self._right(), id="tb-right")

    def _left(self) -> Text:
        t = Text()
        t.append("ἀγορά ", style=f"italic bold {theme.GOLD}")
        t.append(brand.SCRIPT_BRAND, style=f"bold {theme.BRONZE}")
        t.append("  ·  POLIS OF MINDS", style=f"{theme.DIM}")
        return t

    def _right(self) -> Text:
        t = Text(justify="right")
        t.append("Oracle: ", style=theme.MUTED)
        t.append(self.model or "unset", style=f"bold {theme.AEGEAN}")
        t.append("   ⌂ ", style=theme.BRONZE)
        t.append(short_cwd(self.cwd), style=theme.MARBLE)
        return t

    def set_model(self, model: str) -> None:
        self.model = model
        self.query_one("#tb-right", Static).update(self._right())

    def set_cwd(self, cwd: str) -> None:
        self.cwd = cwd
        self.query_one("#tb-right", Static).update(self._right())


class HeroCard(Vertical):
    def __init__(self, model: str, cwd: str, session_id: str):
        super().__init__()
        self.model = model
        self.cwd = cwd
        self.session_id = session_id

    def banner_text(self) -> Text:
        text = Text()
        text.append("\n  ")
        for row in brand.banner_cells():
            for glyph, fg, bg in row:
                style = f"bold {fg} on {bg}" if fg else f"on {bg}"
                text.append(glyph, style=style)
            text.append("\n  ")
        text.append("\n  " + " " * brand.TAGLINE_INDENT)
        text.append(brand.TAGLINE_GREEK, style=f"italic bold {theme.GOLD}")
        text.append(" · ", style=theme.BRONZE)
        text.append(brand.TAGLINE_EN, style=theme.MARBLE)
        text.append("\n")
        return text

    def compose(self):
        text = self.banner_text()
        text.append("\n  Welcome, Archon (", style=f"bold {theme.MARBLE}")
        text.append("ἄρχων", style=f"italic bold {theme.GOLD}")
        text.append(") — the floor of the Assembly is yours.\n", style=f"bold {theme.MARBLE}")
        text.append("  Type a task and press ", style=theme.DIM)
        text.append("Enter", style=f"bold {theme.BRONZE}")
        text.append(" to dispatch.  Press ", style=theme.DIM)
        text.append("/", style=f"bold {theme.BRONZE}")
        text.append(" for commands,  ", style=theme.DIM)
        text.append("/help", style=f"bold {theme.BRONZE}")
        text.append(" for Greek terms.\n", style=theme.DIM)
        yield Static(text)
        meta = Text()
        meta.append("  Oracle  ", style=theme.MUTED)
        meta.append(self.model or "?", style=theme.AEGEAN)
        meta.append("    Session  ", style=theme.MUTED)
        meta.append(self.session_id, style=theme.MARBLE)
        yield Static(meta)


class UserPrompt(Vertical):
    def __init__(self, prompt: str):
        super().__init__()
        self.prompt = prompt

    def compose(self):
        label = Text()
        label.append("ἄρχων", style=f"italic bold {theme.GOLD}")
        label.append(" · DECREE", style=f"bold {theme.BRONZE}")
        yield Static(label, classes="role-label")
        yield Static(Text(self.prompt, style=theme.MARBLE))


class ThoughtBlock(Vertical):
    def __init__(self, text: str = ""):
        super().__init__()
        self.text = text

    def compose(self):
        yield Static(self._render(), id="thought-text")

    def _render(self) -> Text:
        body = self.text.strip()
        if len(body) > 900:
            body = body[:450] + "\n… (reasoning trimmed) …\n" + body[-400:]
        t = Text()
        t.append("νῦς · Oracle reasoning\n", style=f"italic {theme.ORACLE}")
        t.append(body, style=f"italic {theme.DIM}")
        return t

    def append_text(self, chunk: str) -> None:
        self.text += chunk
        for node in self.query("#thought-text").results(Static):
            node.update(self._render())


class AssistantBlock(Vertical):
    def __init__(self, text: str = ""):
        super().__init__()
        self.buffer = text

    def compose(self):
        label = Text()
        label.append("Δελφικὴ Πυθία", style=f"italic bold {theme.AEGEAN}")
        label.append(" · DELPHIC ORACLE", style=f"bold {theme.AEGEAN}")
        yield Static(label, classes="role-label")
        yield Markdown(self.buffer, id="md-body")

    def append_delta(self, chunk: str) -> None:
        self.buffer += chunk

    def flush(self) -> None:
        md = self.query("#md-body").results(Markdown)
        md_list = list(md)
        if md_list:
            md_list[0].update(self.buffer)

    def set_final(self, text: str) -> None:
        self.buffer = text
        self.flush()


class ToolCard(Vertical):
    def __init__(self, name: str, args: Dict[str, Any], preview: str = ""):
        super().__init__()
        self.tool_name = name
        self.args = args or {}
        self.preview = preview or self._default_preview()
        self.done = False
        self.ok = False
        self.output = ""
        self.duration = 0.0

    def _default_preview(self) -> str:
        for key in ("file_path", "path", "command", "pattern", "capability", "content"):
            val = self.args.get(key)
            if isinstance(val, str) and val:
                return val.splitlines()[0][:110]
        try:
            return json.dumps(self.args, ensure_ascii=False)[:110]
        except Exception:
            return str(self.args)[:110]

    def compose(self):
        yield Static(self._header_text(), id="tc-head")
        body = Static(self._body_renderable(), id="tc-body")
        yield body

    def _header_text(self) -> Text:
        t = Text()
        icon = theme.tool_icon(self.tool_name)
        accent = {"read": theme.AEGEAN, "write": theme.GOLD, "run": theme.BRONZE, "meta": theme.ORACLE}.get(
            theme.tool_group(self.tool_name), theme.BRONZE
        )
        t.append(f" {icon} ", style=f"bold {accent}")
        t.append(self.tool_name, style=f"bold {theme.MARBLE}")
        t.append("  ")
        preview = self.preview if len(self.preview) <= 96 else self.preview[:93] + "..."
        t.append(preview, style=theme.DIM)
        t.append("   ")
        if not self.done:
            t.append("… working", style=theme.BRONZE)
        elif self.ok:
            t.append(f"✓ {self.duration:.1f}s", style=theme.LAUREL)
        else:
            t.append(f"✗ failed {self.duration:.1f}s", style=theme.TERRA)
        t.append("  ▸", style=theme.MUTED)
        return t

    def _body_renderable(self):
        if not self.done:
            keys = ", ".join(str(k) for k in list(self.args.keys())[:8])
            return Text(f"Casting the mould with keys: {keys or '(none)'}", style=theme.MUTED)

        # Edit / Write: render an Attic-style diff when old/new strings exist
        old_s = self.args.get("old_string")
        new_s = self.args.get("new_string")
        if self.tool_name == "Edit" and isinstance(old_s, str) and isinstance(new_s, str):
            t = Text()
            diff = difflib.unified_diff(
                old_s.splitlines(), new_s.splitlines(), fromfile="before", tofile="after", lineterm="", n=1
            )
            for line in list(diff)[:80]:
                if line.startswith("+") and not line.startswith("+++"):
                    t.append(line + "\n", style=f"black on {theme.LAUREL}" if False else theme.LAUREL)
                elif line.startswith("-") and not line.startswith("---"):
                    t.append(line + "\n", style=theme.TERRA)
                else:
                    t.append(line + "\n", style=theme.MUTED)
            if self.output:
                t.append("\n" + self.output[:600], style=theme.DIM)
            return t

        text = self.output.rstrip() or "(empty output)"
        lines = text.splitlines()
        limit = 70 if self.has_class("expanded") else 10
        shown = "\n".join(lines[:limit])
        if len(lines) > limit:
            shown += f"\n… {len(lines) - limit} more lines — click card to {'collapse' if self.has_class('expanded') else 'expand'} …"
        t = Text()
        err_style = theme.TERRA if not self.ok else theme.DIM
        t.append(shown, style=err_style)
        return t

    def on_click(self) -> None:
        self.toggle_class("expanded")
        for node in self.query("#tc-body").results(Static):
            node.update(self._body_renderable())

    def complete(self, ok: bool, output: str, duration: float) -> None:
        self.done = True
        self.ok = ok
        self.output = output
        self.duration = duration
        self.remove_class("ok")
        self.remove_class("err")
        self.add_class("ok" if ok else "err")
        for node in self.query("#tc-head").results(Static):
            node.update(self._header_text())
        for node in self.query("#tc-body").results(Static):
            node.update(self._body_renderable())


class NoticePanel(Vertical):
    def __init__(self, title: str, body: str, tone: str = "dim", markdown: bool = True):
        super().__init__(classes=f"tone-{tone}" if tone in ("gold", "error") else "")
        self.title = title
        self.body = body
        self.markdown = markdown

    def compose(self):
        label = Text()
        label.append("✦ ", style=theme.GOLD if self.title else theme.BRONZE)
        label.append(self.title, style=f"bold {theme.GOLD if self.markdown else theme.MARBLE}")
        yield Static(label, classes="role-label")
        if self.markdown:
            yield Markdown(self.body or "")
        else:
            yield Static(Text(self.body or "", style=theme.MARBLE if self.tone != "error" else theme.TERRA))


class StatusBar(Static):
    def render_state(
        self,
        busy: bool,
        spinner: str,
        verb: str,
        elapsed: float,
        tools: int,
        tokens_in: int,
        tokens_out: int,
        compactions: int,
    ) -> None:
        t = Text()
        if busy:
            t.append(f" {spinner} {verb}", style=f"bold {theme.GOLD}")
            t.append(f"  ·  {elapsed:.0f}s  ·  {tools} tools", style=theme.BRONZE)
            t.append("  ·  Esc to interrupt", style=theme.MUTED)
        else:
            t.append(" ◆ ", style=theme.LAUREL)
            t.append("Assembly in session", style=f"bold {theme.LAUREL}")
            t.append(f"   tools {tools}", style=theme.DIM)
            if tokens_in or tokens_out:
                t.append(f"   tokens ↑{tokens_in} ↓{tokens_out}", style=theme.DIM)
            if compactions:
                t.append(f"   compactions {compactions}", style=theme.BRONZE)
            t.append("   ready", style=theme.MUTED)
        self.update(t)
