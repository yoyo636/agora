"""Tests for the Agora TUI bridge and (when Textual is installed) the UI itself."""

from __future__ import annotations

import asyncio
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
from agora.ui import brand, help as help_mod
from agora.ui.bridge import AgoraBridge, BridgeConfig, primary_arg

CJK_RE = re.compile(r"[\u4e00-\u9fff]")

try:
    import textual  # noqa: F401
    from agora.ui.app import AgoraApp
    from agora.ui.modals import PickerModal, TalosModal
    from agora.ui.widgets import ToolCard, UserPrompt

    HAS_TEXTUAL = True
except ImportError:
    HAS_TEXTUAL = False


def make_bridge(script=None, **cfg_kw):
    tmp = Path(tempfile.mkdtemp(prefix="agora-ui-test-"))
    home = tmp / "home"
    proj = tmp / "proj"
    proj.mkdir(parents=True)
    (proj / "a.py").write_text("x = 1\n", encoding="utf-8")
    client = ScriptedChatClient(list(script or []))
    cfg = BridgeConfig(home=home, cwd=proj, model="test-oracle", auto_gild=False, **cfg_kw)
    bridge = AgoraBridge(config=cfg, agent=Agent(home, name="ui-test"), client=client)
    return bridge


class BridgeTest(unittest.TestCase):
    def test_help_and_glossary_contain_no_chinese(self):
        text = help_mod.help_markdown()
        self.assertIsNone(CJK_RE.search(text))
        for name in ("help.py", "bridge.py", "widgets.py", "modals.py", "app.py", "theme.py"):
            src = (Path(__file__).resolve().parent.parent / "agora" / "ui" / name).read_text(encoding="utf-8")
            # Only Chinese string literals or comments are checked broadly: no CJK at all is expected.
            self.assertIsNone(CJK_RE.search(src), "unexpected Chinese characters in UI source %s" % name)

    def test_slash_help_and_unknown_command(self):
        b = make_bridge()
        out = b.execute_slash("/help")
        self.assertEqual(out["action"], "render")
        self.assertIn("Talos", out["body"])
        self.assertIn("Touchstone", out["body"])
        unk = b.execute_slash("/frobnicate")
        self.assertEqual(unk.get("tone"), "error")
        self.assertIsNone(CJK_RE.search(unk["body"]))

    def test_slash_model_switch_and_clear_rotates_session(self):
        b = make_bridge()
        r = b.execute_slash("/model sensenova-6.9-flash")
        self.assertEqual(b.model, "sensenova-6.9-flash")
        self.assertEqual(b.kernel.config.model, "sensenova-6.9-flash")
        self.assertEqual(r["action"], "render")
        old_sid = b.kernel.session_id
        b.execute_slash("/clear")
        self.assertNotEqual(b.kernel.session_id, old_sid)

    def test_slash_diff_and_rollback_directive(self):
        b = make_bridge()
        (b.kernel.config.working_dir / "a.py").write_text("x = 42\n", encoding="utf-8")
        out = b.execute_slash("/diff")
        self.assertIn("x = 42", out["body"])
        rb = b.execute_slash("/rollback")
        self.assertEqual(rb["action"], "confirm_rollback")
        msg = b.rollback()
        self.assertEqual((b.kernel.config.working_dir / "a.py").read_text(encoding="utf-8"), "x = 1\n")
        self.assertIsInstance(msg, str)

    def test_slash_inspection_commands_render_english(self):
        b = make_bridge()
        for cmd in ("/status", "/tools", "/skills", "/capital", "/sessions"):
            out = b.execute_slash(cmd)
            self.assertIsNone(CJK_RE.search(out.get("body", "")), cmd)

    def test_talos_modal_bridge_roundtrip_grants_and_denies(self):
        b = make_bridge()
        results = []

        def ask() -> None:
            results.append(b._ui_request_destructive("rm -rf build", "clean build")["granted"])

        t1 = threading.Thread(target=ask)
        t1.start()
        ev = b.events.get(timeout=5)
        self.assertEqual(ev["type"], "permission")
        b.answer_permission(True)
        t1.join(timeout=5)
        self.assertEqual(results, [True])

        t2 = threading.Thread(target=ask)
        t2.start()
        ev2 = b.events.get(timeout=5)
        self.assertEqual(ev2["type"], "permission")
        b.answer_permission(False)
        t2.join(timeout=5)
        self.assertEqual(results, [True, False])

    def test_primary_arg_and_menu_entries(self):
        self.assertEqual(primary_arg("Read", {"file_path": "a.py"}), "a.py")
        b = make_bridge()
        entries = b.slash_menu_entries("/mod")
        self.assertTrue(any(e["command"] == "/model" for e in entries))
        for e in entries:
            self.assertIsNone(CJK_RE.search(e["display"]))

    def test_streamed_deltas_not_duplicated_by_fallback_message(self):
        b = make_bridge(script=[{"text": "Hello marble"}])
        # Simulate a streaming client that delivers deltas via callback.
        def fake_turn(prompt: str) -> None:
            b.events.put({"type": "turn_start", "prompt": prompt})
            b._on_delta("Hello ")
            b._on_delta("marble")
            b.kernel.run(prompt)  # records history; emits result via fake bridge path below
            b.events.put({"type": "turn_end", "ok": True, "reason": "model finished", "interrupted": False})

        # Instead test run_turn with a streaming-capable fake client:
        class FakeStreamClient(ScriptedChatClient):
            def complete(self, messages, tools=None, system="", max_tokens=4096, temperature=0.2, stream=True):
                self.calls.append(list(messages))
                if self.on_delta:
                    self.on_delta("Hello ")
                    self.on_delta("marble")
                from agora.core.chat import AssistantTurn

                return AssistantTurn(content="Hello marble", finish_reason="stop")

        fc = FakeStreamClient([])
        fc.on_delta = b._on_delta
        b.client = fc
        b.kernel.client = fc
        b.run_turn("say hello")
        evs = []
        while not b.events.empty():
            evs.append(b.events.get_nowait().get("type"))
        self.assertIn("delta", evs)
        self.assertNotIn("assistant_message", evs)


class BrandTest(unittest.TestCase):
    def test_flame_field_is_diffuse_and_in_gamut(self):
        corners = {
            "tl": brand.flame_rgb(0.0, 0.0),
            "tr": brand.flame_rgb(1.0, 0.0),
            "bl": brand.flame_rgb(0.0, 1.0),
            "br": brand.flame_rgb(1.0, 1.0),
            "mid": brand.flame_rgb(0.5, 0.5),
        }
        self.assertEqual(len(set(corners.values())), len(corners))
        for rgb in corners.values():
            self.assertTrue(all(0 <= c <= 255 for c in rgb))
        self.assertGreaterEqual(corners["bl"][0], 200)
        self.assertGreater(corners["tr"][2], corners["bl"][2])
        # a horizontal sweep must change colour smoothly, not jump between a few stops
        sweep = [brand.flame_hex(x / 40, 0.5) for x in range(41)]
        self.assertGreater(len(set(sweep)), 15)

    def test_banner_cells_overlay_white_wordmark_on_middle_row(self):
        cells = brand.banner_cells()
        self.assertEqual(len(cells), brand.BANNER_ROWS)
        self.assertTrue(all(len(row) == brand.BANNER_COLS for row in cells))
        mid = len(cells) // 2
        glyphs = "".join(glyph for glyph, _, _ in cells[mid])
        self.assertEqual(glyphs.strip(), brand.WORDMARK)
        letters = [(glyph, fg, bg) for glyph, fg, bg in cells[mid] if glyph != " "]
        self.assertEqual("".join(g for g, _, _ in letters), brand.WORDMARK.replace(" ", ""))
        self.assertTrue(all(fg == brand.WHITE for _, fg, _ in letters))
        allowed = set(brand.WORDMARK.replace(" ", ""))
        others = [glyph for row in cells for glyph, fg, _ in row if fg and glyph not in allowed]
        self.assertEqual(others, [])
        start = (brand.BANNER_COLS - len(brand.WORDMARK)) // 2
        self.assertEqual(glyphs[start:start + len(brand.WORDMARK)], brand.WORDMARK)

    def test_banner_ansi_color_and_plain_fallback(self):
        plain = brand.banner_ansi(False)
        self.assertTrue(all(len(line) == brand.BANNER_COLS for line in plain))
        self.assertIn(brand.WORDMARK, "".join(plain))
        self.assertFalse(any("\x1b" in line for line in plain))
        colored = brand.banner_ansi(True)
        self.assertEqual(len(colored), brand.BANNER_ROWS)
        self.assertTrue(all("\x1b[48;2;" in line and line.endswith("\x1b[0m") for line in colored))
        self.assertTrue(any("\x1b[1;38;2;255;255;255;48;2;" in line for line in colored))
        tag = brand.tagline_ansi(True)
        self.assertIn("\x1b[3;1;38;2;242;197;114m" + brand.TAGLINE_GREEK, tag)
        self.assertIn("\x1b[38;2;232;225;210m" + brand.TAGLINE_EN, tag)
        self.assertEqual(brand.tagline_ansi(False), brand.TAGLINE)

    def test_brand_copy_is_english_and_greek_only(self):
        self.assertIsNone(CJK_RE.search(brand.TAGLINE + brand.WORDMARK + brand.SIGNATURE))

    def test_brand_svg_assets_exist(self):
        root = Path(__file__).resolve().parent.parent
        signature = (root / "assets" / "agora-signature.svg").read_text(encoding="utf-8")
        logo = (root / "assets" / "agora-logo.svg").read_text(encoding="utf-8")
        self.assertIn("<path", signature)
        self.assertIn('fill="#ffffff"', signature)
        self.assertNotIn("<rect", signature)
        self.assertIn('viewBox="0 0 1600 1000"', logo)
        self.assertIn('fill="url(#b0)"', logo)
        self.assertNotIn("<text", logo)
        self.assertGreaterEqual(logo.count("<path"), 3)

    def test_plain_banner_carries_the_flame_signature(self):
        from agora.ui.plain import PlainUI

        bridge = make_bridge([])
        out = io.StringIO()
        ui = PlainUI(bridge, color=False, out=out, err=io.StringIO())
        ui._banner()
        text = out.getvalue()
        self.assertIn(brand.WORDMARK, text)
        self.assertIn("Assembly of Logos", text)
        self.assertIn("plain terminal", text)

    @unittest.skipUnless(HAS_TEXTUAL, "Textual not installed")
    def test_hero_card_uses_flame_banner(self):
        from agora.ui.widgets import HeroCard

        hero = HeroCard("test-oracle", "/tmp", "sess_x")
        rich_text = hero.banner_text()
        plain = rich_text.plain
        self.assertIn(brand.WORDMARK, plain)
        self.assertIn("Assembly of Logos", plain)
        styles = "".join(str(span.style) for span in rich_text.spans)
        self.assertIn("on #", styles)
        self.assertIn("bold #ffffff", styles)


@unittest.skipUnless(HAS_TEXTUAL, "textual is only installed in the project .venv")
class TextualHeadlessTest(unittest.TestCase):
    def test_mount_slash_menu_turn_and_tool_cards(self):
        bridge = make_bridge(script=[
            {"tools": [("Read", {"file_path": "a.py"})]},
            {"tools": [("Bash", {"command": "python3 -c \"print('ok')\""})]},
            {"text": "Result uses `x` cleanly.\n"},
        ])

        async def scenario():
            app = AgoraApp(bridge=bridge)
            async with app.run_test(size=(120, 36)) as pilot:
                await pilot.pause(0.3)
                await pilot.click("#composer")
                await pilot.press("/", "h")
                self.assertTrue(app.query_one("#slash-menu").display)
                app.composer.load_text("/help")
                app.action_submit_composer()
                await pilot.pause(0.4)

                app.composer.load_text("inspect and verify")
                app.action_submit_composer()
                for _ in range(80):
                    await pilot.pause(0.05)
                    if bridge.agent.trace.events("kernel.done") and not bridge.busy:
                        await pilot.pause(0.3)
                        break
                cards = list(app.query(ToolCard))
                self.assertEqual(len(cards), 2)
                self.assertTrue(all(c.ok for c in cards))
                prompts = list(app.query(UserPrompt))
                self.assertGreaterEqual(len(prompts), 1)
                # Status bar and keybar are visible on screen
                self.assertTrue(app.query_one("#statusbar").display)
                self.assertTrue(app.query_one("#keybar").display)

        asyncio.run(scenario())

    def test_talos_modal_keys_and_picker_raw_id_return(self):
        async def scenario():
            bridge = make_bridge()
            app = AgoraApp(bridge=bridge)
            async with app.run_test(size=(110, 32)) as pilot:
                await pilot.pause(0.2)
                got = []
                app.push_screen(TalosModal("rm -rf ./x", "test"), lambda v: got.append(v))
                await pilot.pause(0.2)
                await pilot.press("a")
                await pilot.pause(0.2)
                self.assertEqual(got, ["session"])

                got.clear()
                items = [("sess_abcdef012345.raw", "Label A", "desc"), ("other-id", "Label B", "desc")]
                app.push_screen(PickerModal("Pick", "sub", items), lambda v: got.append(v))
                await pilot.pause(0.2)
                await pilot.press("enter")
                await pilot.pause(0.2)
                # Picker dismisses via highlighted option click/enter; ensure mapping works via select
                if not got:
                    from textual.widgets import OptionList

                    ol = app.query_one("#modal-list", OptionList)
                    ol.action_select()
                    await pilot.pause(0.2)
                self.assertTrue(got)
                self.assertEqual(got[0], "sess_abcdef012345.raw")
                await pilot.press("ctrl+q")

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
