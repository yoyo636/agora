"""Launcher for the Agora terminal interface (stdlib only).

Selects between two terminal front-ends that share the same kernel bridge and
slash commands:

  * full-screen Textual TUI  (``agora ui`` / ``agora ui --tui``)
  * plain line-mode terminal (``agora ui --plain``; automatic fallback when
    Textual is not installed or stdin/stdout is not a TTY)

Both are keyboard-only in a terminal; neither needs a browser or a GUI.
"""

from __future__ import annotations

import importlib.util
import sys
from typing import List, Optional


HELP_TEXT = """Agora terminal interface — launch modes

USAGE
  agora ui [options]                full-screen TUI (auto-falls back to plain mode)
  agora ui --plain [options]        line-mode terminal REPL (standard library only)
  agora ui --tui [options]          force full-screen TUI (requires Textual + TTY)
  python3 -m agora.cli ui [options] same as `agora ui`

OPTIONS
  --cwd PATH         project directory (default: current directory)
  --home DIR         agent home for sessions, skills, snapshots (default: ~/.agora)
  --model ID         oracle model (default: AGORA_LLM_MODEL or qwen2.5:3b)
  --base-url URL     OpenAI-compatible endpoint (default: AGORA_LLM_BASE_URL or local ollama)
  --api-key KEY      API key (or AGORA_LLM_API_KEY; prefer the environment variable)
  --num-ctx N        context window for local Ollama (native default: 16384)
  --resume SESSION   resume a saved session on start
  --no-snapshot      disable the workspace snapshot for this session
  --prices A,B,C     CNY per 1M tokens (input,cache_read,output) to show session cost
  --max-cost CNY     stop before new tool work once estimated cost reaches this
  --no-color         (plain mode) disable ANSI colour
  -h, --help         show this help and exit

KEYBOARD — full-screen TUI
  Enter               send the prompt or run a slash command
  Ctrl+J / Shift+Enter  insert a newline in the composer
  /                   open the inline command menu (Up/Down to choose, Tab to complete)
  Esc                 interrupt the running turn, or close the menu / modal
  Ctrl+C              interrupt a running turn; at idle it leaves
  Ctrl+Q              leave the Agora
  Talos seal modal    Y seal once · A seal for the rest of this session · N/Esc refuse
  Tool card           click a card header to expand or collapse its full output

KEYBOARD — plain mode
  Enter               send the prompt or run a slash command
  /                   type /help to list commands, or / followed by a prefix to see hints
  Ctrl+C              interrupt the running turn (or clear the current line at the prompt)
  Ctrl+D or /quit     leave the Agora (session is saved and can be resumed)
  Talos seal prompt   y = seal once · a = seal for the rest of this session · N/Enter = refuse
  Model/session menu  type the number shown, or a model id / session id; Enter cancels

SLASH COMMANDS
  /help              full command reference and myth glossary
  /model [name]      switch model (no argument opens a picker)
  /models            list models exposed by the current endpoint
  /resume [id]       restore a past session (no argument opens a picker)
  /sessions          list recent sessions
  /diff              unified diff against this session's snapshot
  /rollback [id]     restore the snapshot after a [y/N] confirmation
  /clear             start a fresh session
  /status /tools /skills /capital    inspect the assembly and its capital
  /gild              run the gilding cycle now
  /touchstone [cmd]  run the project's tests (default: python3 -m unittest discover -v)
  /cancel            interrupt the running turn
  /quit              leave the Agora

EXAMPLES
  agora ui --cwd ~/repo --model sensenova-6.9-flash
  agora ui --plain --cwd ./proj --model glm-5.3
  python3 -m agora.cli ui --cwd . --resume sess_abcd1234
"""


def has_textual() -> bool:
    return importlib.util.find_spec("textual") is not None


def choose_mode(argv: List[str], textual_available: bool, is_tty: bool) -> str:
    """Return 'tui' or 'plain' for the requested terminal front-end."""
    if "--tui" in argv:
        return "tui"
    if "--plain" in argv:
        return "plain"
    if not textual_available or not is_tty:
        return "plain"
    return "tui"


def main(argv: Optional[List[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "-h" in args or "--help" in args:
        print(HELP_TEXT)
        return 0

    available = has_textual()
    is_tty = bool(getattr(sys.stdin, "isatty", lambda: False)()) and bool(
        getattr(sys.stdout, "isatty", lambda: False)()
    )
    mode = choose_mode(args, available, is_tty)
    cleaned = [a for a in args if a not in ("--plain", "--tui")]

    if mode == "tui":
        if not available:
            print(
                "Full-screen TUI needs the optional 'textual' package.\n"
                "Install it: pip install \"agora-agent[tui]\"  (or: pip install -r requirements-tui.txt)\n"
                "Or run line mode instead: agora ui --plain",
                file=sys.stderr,
            )
            return 2
        if not is_tty:
            print(
                "Full-screen TUI needs an interactive terminal (stdin/stdout is not a TTY).\n"
                "Use line mode: agora ui --plain",
                file=sys.stderr,
            )
            return 2
        from .app import main as tui_main

        return tui_main(cleaned)

    if "--plain" not in args and "--tui" not in args:
        if not available:
            print(
                "note: Textual is not installed — using plain terminal mode. "
                "Install the full-screen TUI with: python3 -m pip install -r requirements-tui.txt",
                file=sys.stderr,
            )
        elif not is_tty:
            print("note: stdin/stdout is not a TTY — using plain terminal mode.", file=sys.stderr)

    from .plain import main as plain_main

    return plain_main(cleaned)
