"""Vision feedback loop: ViewImage tool, image content conversion and kernel attachment."""

from __future__ import annotations

import base64
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agora.core.agent import Agent  # noqa: E402
from agora.core.chat import (  # noqa: E402
    AnthropicChatClient,
    AssistantTurn,
    OpenAIChatClient,
    ScriptedChatClient,
    _to_openai_wire,
)
from agora.core.devtools import ToolContext  # noqa: E402
from agora.core.extratools import (  # noqa: E402
    _decode_png,
    tool_view_image,
)
from agora.core.kernel import Kernel, KernelConfig  # noqa: E402
from agora.core.modeltuning import resolve_profile  # noqa: E402


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def make_png(path: Path, rows) -> None:
    h = len(rows)
    w = len(rows[0])
    raw = b"".join(b"\x00" + b"".join(bytes(px) for px in row) for row in rows)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(raw)) + _chunk(b"IEND", b"")
    path.write_bytes(png)


def solid_rows(w: int, h: int, rgba=(255, 0, 0, 255)):
    return [[rgba for _ in range(w)] for _ in range(h)]


class VisionPayloadTest(unittest.TestCase):
    def test_anthropic_convert_messages_keeps_image_blocks(self):
        msgs = [
            {"role": "user", "content": "look"},
            {"role": "assistant", "content": "ok", "tool_calls": [
                {"id": "t1", "function": {"name": "ViewImage", "arguments": '{"file_path": "a.png"}'}},
            ]},
            {"role": "tool", "tool_call_id": "t1", "content": "Image attached"},
            {"role": "user", "content": [
                {"type": "text", "text": "Attached image"},
                {"type": "image", "media_type": "image/png", "data": "QUJD"},
            ]},
        ]
        out = AnthropicChatClient.convert_messages(msgs)
        self.assertEqual([m["role"] for m in out], ["user", "assistant", "user"])
        last = out[-1]["content"]
        self.assertEqual([b["type"] for b in last], ["tool_result", "text", "image"])
        self.assertEqual(last[2]["source"], {"type": "base64", "media_type": "image/png", "data": "QUJD"})

    def test_openai_wire_converts_image_block_to_data_url(self):
        msgs = [
            {"role": "user", "content": [
                {"type": "text", "text": "see"},
                {"type": "image", "media_type": "image/jpeg", "data": "QUJD"},
            ]},
        ]
        out = _to_openai_wire(msgs)
        parts = out[0]["content"]
        self.assertEqual(parts[0], {"type": "text", "text": "see"})
        self.assertEqual(parts[1]["type"], "image_url")
        self.assertEqual(parts[1]["image_url"]["url"], "data:image/jpeg;base64,QUJD")

    def test_openai_client_complete_sends_image_url_parts(self):
        client = OpenAIChatClient(base_url="http://x.test/v1", api_key="k", model="m")
        captured = {}

        def fake_blocking(payload):
            captured["payload"] = payload
            return AssistantTurn(content="ok")

        client._blocking = fake_blocking  # type: ignore[assignment]
        client.complete(
            [{"role": "user", "content": [
                {"type": "text", "text": "see"},
                {"type": "image", "media_type": "image/png", "data": "QUJD"},
            ]}],
            stream=False,
        )
        sent = captured["payload"]["messages"]
        self.assertEqual(sent[-1]["content"][1]["image_url"]["url"], "data:image/png;base64,QUJD")


class ViewImageToolTest(unittest.TestCase):
    def setUp(self):
        self.wd = Path(tempfile.mkdtemp(prefix="agora-vision-"))
        self.ctx = ToolContext(working_dir=self.wd)

    def test_disabled_without_vision(self):
        make_png(self.wd / "a.png", solid_rows(2, 2))
        out = tool_view_image({"file_path": "a.png"}, self.ctx)
        self.assertTrue(out.startswith("Error:"), out)
        self.assertIn("disabled", out)
        self.assertNotIn("pending_images", self.ctx.state)

    def test_attaches_image_and_downscales_large_png(self):
        self.ctx.state["vision_enabled"] = True
        make_png(self.wd / "big.png", solid_rows(4, 4))
        out = tool_view_image({"file_path": "big.png", "max_dimension": 2}, self.ctx)
        self.assertIn("Image attached", out)
        self.assertIn("downscaled", out)
        pending = self.ctx.state["pending_images"]
        self.assertEqual(len(pending), 1)
        self.assertEqual((pending[0]["width"], pending[0]["height"]), (2, 2))
        self.assertEqual(pending[0]["media_type"], "image/png")
        # the attached payload must itself be a valid 2x2 PNG
        (self.wd / "small.png").write_bytes(base64.b64decode(pending[0]["data"]))
        w, h, ch, _buf = _decode_png(self.wd / "small.png")
        self.assertEqual((w, h, ch), (2, 2, 4))

    def test_rejects_oversized_bytes_and_unknown_format(self):
        self.ctx.state["vision_enabled"] = True
        make_png(self.wd / "a.png", solid_rows(2, 2))
        out = tool_view_image({"file_path": "a.png", "max_bytes": 10}, self.ctx)
        self.assertTrue(out.startswith("Error:"), out)
        (self.wd / "x.txt").write_text("not an image", encoding="utf-8")
        out2 = tool_view_image({"file_path": "x.txt"}, self.ctx)
        self.assertTrue(out2.startswith("Error:"), out2)


class VisionKernelTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="agora-home-"))
        self.wd = Path(tempfile.mkdtemp(prefix="agora-wd-"))
        self.agent = Agent(self.home, name="vision-test")
        make_png(self.wd / "render.png", solid_rows(3, 3))

    def _kernel(self, script, tier="medium", **kw):
        cfg = KernelConfig(working_dir=self.wd, model="sensenova-6.9-flash", model_tier=tier, domain="blender", **kw)
        return Kernel(agent=self.agent, config=cfg, client=ScriptedChatClient(script))

    def test_medium_profile_exposes_view_image_and_attaches(self):
        k = self._kernel([
            {"tools": [("ViewImage", {"file_path": "render.png"})]},
            {"text": "I looked at the render."},
        ])
        self.assertTrue(k.vision_enabled)
        self.assertIn("ViewImage", [t.name for t in k.tools])
        res = k.run("inspect the render")
        self.assertTrue(res.ok, res.reason)
        self.assertIn("Image attached", k.steps[0].output)
        image_msgs = [m for m in k.messages if isinstance(m.get("content"), list)]
        self.assertEqual(len(image_msgs), 1)
        blocks = image_msgs[0]["content"]
        img_blocks = [b for b in blocks if isinstance(b, dict) and b.get("type") == "image"]
        self.assertEqual(len(img_blocks), 1)
        self.assertEqual(img_blocks[0]["media_type"], "image/png")
        self.assertTrue(base64.b64decode(img_blocks[0]["data"]).startswith(b"\x89PNG"))

    def test_weak_profile_has_vision_off_and_view_image_errors(self):
        k = self._kernel([
            {"tools": [("ViewImage", {"file_path": "render.png"})]},
            {"text": "done"},
        ], tier="weak")
        self.assertFalse(k.vision_enabled)
        self.assertNotIn("ViewImage", [t.name for t in k.tools])
        res = k.run("inspect the render")
        self.assertTrue(res.ok, res.reason)
        self.assertIn("disabled", k.steps[0].error)
        self.assertFalse(any(isinstance(m.get("content"), list) for m in k.messages))

    def test_explicit_vision_off_disables_view_image(self):
        k = self._kernel([{"text": "no image"}], tier="medium", vision=False)
        self.assertFalse(k.vision_enabled)
        self.assertNotIn("ViewImage", [t.name for t in k.tools])
        k2 = self._kernel([{"text": "no image"}], tier="weak", vision=True)
        self.assertTrue(k2.vision_enabled)
        # weak profile keeps ViewImage out of the default schema budget, but direct calls auto-load it
        self.assertIn("ViewImage", k2.by_name)
        self.assertNotIn("ViewImage", [t.name for t in k2.tools])

    def test_profile_vision_flag(self):
        self.assertTrue(resolve_profile("claude-opus-5-5", tier="auto").vision)
        self.assertTrue(resolve_profile("sensenova-6.9-flash", tier="auto").vision)
        self.assertFalse(resolve_profile("qwen2.5:3b", tier="auto").vision)


if __name__ == "__main__":
    unittest.main()
