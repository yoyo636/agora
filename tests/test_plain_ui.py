"""Tests for the plain line-mode terminal interface and launch-mode selection."""

from __future__ import annotations

import contextlib
import io
import re
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agora.core.agent import Agent
from agora.core.chat import ScriptedChatClient
from agora.ui import help as help_mod
from agora.ui import launcher
from agora.ui.bridge import AgoraBridge, BridgeConfig
from agora.ui.plain import PlainUI, plain_markdown

CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def make_bridge(script=None, **cfg_kw):
    tmp = Path(tempfile.mkdtemp(prefix="agora-plain-test-"))
    home = tmp / "home"
    proj = tmp / "proj"
    proj.mkdir(parents=True)
    (proj / "a.py").write_text("x = 1\n", encoding="utf-8")
    client = ScriptedChatClient(list(script or []))
    cfg = BridgeConfig(home=home, cwd=proj, model="test-oracle", auto_gild=False, **cfg_kw)
    return AgoraBridge(config=cfg, agent=Agent(home, name="plain-test"), client=client)


class Feeder:
    def __init__(self, lines):
        self.lines = list(lines)
        self.prompts = []

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if not self.lines:
            raise EOFError
        return self.lines.pop(0)


class LauncherTest(unittest.TestCase):
    def test_mode_selection_matrix(self):
        self.assertEqual(launcher.choose_mode([], True, True), "tui")
        self.assertEqual(launcher.choose_mode([], True, False), "plain")
        self.assertEqual(launcher.choose_mode([], False, True), "plain")
        self.assertEqual(launcher.choose_mode(["--plain"], True, True), "plain")
        self.assertEqual(launcher.choose_mode(["--tui"], False, False), "tui")

    def test_help_documents_modes_keys_and_is_english(self):
        text = launcher.HELP_TEXT
        for needle in ("USAGE", "--plain", "--tui", "KEYBOARD", "Talos", "/help", "SLASH COMMANDS"):
            self.assertIn(needle, text)
        self.assertIsNone(CJK_RE.search(text))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = launcher.main(["--help"])
        self.assertEqual(rc, 0)
        self.assertIn("Agora terminal interface", buf.getvalue())

    def test_forced_tui_without_terminal_fails_clearly(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = launcher.main(["--tui"])
        self.assertEqual(rc, 2)
        self.assertIn("--plain", err.getvalue())

    def test_plain_and_launcher_sources_and_help_contain_no_chinese(self):
        root = Path(__file__).resolve().parent.parent
        for name in ("plain.py", "launcher.py"):
            src = (root / "agora" / "ui" / name).read_text(encoding="utf-8")
            self.assertIsNone(CJK_RE.search(src), name)
        help_text = help_mod.help_markdown()
        self.assertIn("plain mode", help_text)
        self.assertIsNone(CJK_RE.search(help_text))

    def test_plain_markdown_renders_tables_headings_and_code(self):
        md = "### Title\n\n| A | B |\n|---|---|\n| `x` | **y** |\n\n```diff\n-old\n+new\n```\n"
        out = plain_markdown(md)
        self.assertIn("── Title ──", out)
        self.assertNotIn("|---", out)
        self.assertNotIn("**", out)
        self.assertNotIn("`", out)
        self.assertIn("    -old", out)
        self.assertIn("    +new", out)


class PlainUITest(unittest.TestCase):
    def test_turn_with_tools_streams_verdict_and_slash_commands(self):
        bridge = make_bridge(
            script=[
                {"tools": [("Read", {"file_path": "a.py"})]},
                {"tools": [("Bash", {"command": "python3 -c \"print('ok')\""})]},
                {"text": "All green: x is 1.\n"},
            ]
        )
        out = io.StringIO()
        fed = Feeder(["inspect and verify", "/status", "/quit"])
        ui = PlainUI(bridge, color=False, input_fn=fed, out=out, err=io.StringIO())
        rc = ui.run()
        text = out.getvalue()
        self.assertEqual(rc, 0)
        self.assertIn("Ἀγορά", text)
        self.assertTrue(all(p.startswith("Ω › ") for p in fed.prompts))
        self.assertIn("── Status ──", text)
        self.assertIn("- Project: %s" % bridge.kernel.config.working_dir, text)
        self.assertIn("- Model: test-oracle at scripted", text)
        self.assertIn("- Steps: 2 tool steps recorded", text)
        self.assertIn("→ Read  a.py", text)
        self.assertIn("→ Bash", text)
        self.assertIn("✓ Read", text)
        self.assertIn("✓ Verified", text)
        self.assertIn("All green: x is 1.", text)
        self.assertIn("Leaving the Agora", text)
        self.assertIsNone(CJK_RE.search(text))
        self.assertGreaterEqual(len(fed.prompts), 3)

    def test_failed_bash_and_unverified_turn_report_errors(self):
        bridge = make_bridge(
            script=[
                {"tools": [("Bash", {"command": "python3 -c \"import sys; sys.exit(3)\""})]},
                {"text": "I claim this is done.\n"},
            ]
        )
        out = io.StringIO()
        ui = PlainUI(bridge, color=False, input_fn=Feeder(["run it", "/quit"]), out=out, err=io.StringIO())
        ui.run()
        text = out.getvalue()
        self.assertIn("✗ Bash", text)
        self.assertIn("✗ Unverified", text)
        self.assertIn("reason:", text)
        self.assertIn("exit 3", text)

    def test_unknown_command_renders_error_panel(self):
        bridge = make_bridge()
        out = io.StringIO()
        ui = PlainUI(bridge, color=False, input_fn=Feeder(["/frobnicate", "/quit"]), out=out, err=io.StringIO())
        ui.run()
        text = out.getvalue()
        self.assertIn("── Unknown command ──", text)
        self.assertIn("not a known command", text)

    def test_talos_prompt_once_deny_and_session_seal(self):
        for choice, expected in (("y", True), ("", False), ("n", False)):
            b = make_bridge()
            results = []

            def ask(bridge=b, results=results):
                results.append(bridge._ui_request_destructive("rm -rf build", "clean build")["granted"])

            t = threading.Thread(target=ask)
            t.start()
            ev = b.events.get(timeout=5)
            self.assertEqual(ev["type"], "permission")
            out = io.StringIO()
            ui = PlainUI(b, color=False, input_fn=Feeder([choice]), out=out, err=io.StringIO())
            ui._handle_permission(ev)
            t.join(timeout=5)
            self.assertEqual(results, [expected], choice)
            self.assertIn("Talos — bronze seal required", out.getvalue())
            self.assertIn("✓ sealed once" if expected else "✗ refused", out.getvalue())

        # Session seal auto-grants later requests without prompting again.
        b = make_bridge()
        results = []

        def ask(bridge=b, results=results):
            results.append(bridge._ui_request_destructive("git push --force", "publish")["granted"])

        out = io.StringIO()
        fed = Feeder(["a"])
        ui = PlainUI(b, color=False, input_fn=fed, out=out, err=io.StringIO())
        t1 = threading.Thread(target=ask)
        t1.start()
        ui._handle_permission(b.events.get(timeout=5))
        t1.join(timeout=5)
        self.assertEqual(results, [True])
        prompts_after_first = len(fed.prompts)

        t2 = threading.Thread(target=ask)
        t2.start()
        ui._handle_permission(b.events.get(timeout=5))
        t2.join(timeout=5)
        self.assertEqual(results, [True, True])
        self.assertEqual(len(fed.prompts), prompts_after_first)  # no second prompt
        self.assertIn("auto-permitted", out.getvalue())

    def test_model_picker_number_selection(self):
        bridge = make_bridge()
        bridge.list_models = lambda: ["model-a", "model-b"]  # type: ignore[method-assign]
        out = io.StringIO()
        ui = PlainUI(bridge, color=False, input_fn=Feeder(["2"]), out=out, err=io.StringIO())
        ui._model_picker()
        self.assertEqual(bridge.model, "model-b")
        self.assertEqual(bridge.kernel.config.model, "model-b")
        self.assertIn("Model switched", out.getvalue())

    def test_rollback_confirm_yes_restores_snapshot(self):
        bridge = make_bridge()
        (bridge.kernel.config.working_dir / "a.py").write_text("x = 99\n", encoding="utf-8")
        out = io.StringIO()
        ui = PlainUI(bridge, color=False, input_fn=Feeder(["y"]), out=out, err=io.StringIO())
        ui._confirm_rollback(bridge.kernel.session_id)
        self.assertEqual((bridge.kernel.config.working_dir / "a.py").read_text(encoding="utf-8"), "x = 1\n")
        self.assertIn("Workspace Restored", out.getvalue())

    def test_eof_leaves_cleanly(self):
        bridge = make_bridge()
        out = io.StringIO()
        ui = PlainUI(bridge, color=False, input_fn=Feeder([]), out=out, err=io.StringIO())
        self.assertEqual(ui.run(), 0)
        self.assertIn("Leaving the Agora", out.getvalue())


if __name__ == "__main__":
    unittest.main()


class ThemeCoverageTest(unittest.TestCase):
    def test_extended_tools_have_icons_and_groups(self):
        from agora.ui import theme

        for name in (
            "Read", "Write", "Edit", "MultiEdit", "Bash", "TestRun", "SyntaxCheck", "HttpBatch",
            "GitDiff", "WebFetch", "JsonQuery", "FindSymbol", "ImageStats", "ViewImage",
            "ProcessStart", "SqliteQuery", "BlenderRun", "GodotCheck", "ToolLoad",
        ):
            self.assertNotEqual(theme.tool_icon(name), "✦", name)
            self.assertIn(theme.tool_group(name), ("read", "write", "run", "meta"))
        self.assertEqual(theme.tool_icon("SomethingUnknown"), "✦")
