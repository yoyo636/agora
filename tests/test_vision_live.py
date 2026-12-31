"""Live vision benchmark (#7): oracle decoding/classification and runner helpers."""

from __future__ import annotations

import json
import os
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "benchmarks"))
sys.path.insert(0, str(ROOT / "benchmarks" / "vision_live"))

import oracle  # noqa: E402
import vision_live  # noqa: E402

REFERENCE = ROOT / "benchmarks" / "vision_live" / "seed" / "reference.png"


def encode_png(rows) -> bytes:
    h = len(rows)
    w = len(rows[0])
    raw = b"".join(b"\x00" + b"".join(bytes(px) for px in row) for row in rows)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def layout_rows(blocks) -> list:
    """480x360 RGB rows: white background with 60x60 squares at pixel centres."""
    rows = [[(249, 249, 249) for _ in range(480)] for _ in range(360)]
    for name, (cx, cy) in blocks.items():
        color = oracle.PROTOTYPES[name]
        for y in range(cy - 30, cy + 30):
            for x in range(cx - 30, cx + 30):
                rows[y][x] = color
    return rows


class OracleClassifyTest(unittest.TestCase):
    def test_prototypes_classify_as_themselves(self):
        for name, rgb in oracle.PROTOTYPES.items():
            self.assertEqual(oracle.classify(rgb), name)

    def test_near_variants_keep_their_class(self):
        self.assertEqual(oracle.classify((255, 40, 40)), "red")
        self.assertEqual(oracle.classify((40, 120, 255)), "blue")
        self.assertEqual(oracle.classify((240, 235, 100)), "yellow")
        self.assertEqual(oracle.classify((250, 250, 250)), "bg")

    def test_reference_decodes_to_its_block_layout(self):
        png = oracle.decode_png(REFERENCE)
        self.assertEqual((png[0], png[1]), (480, 360))
        labels = oracle.label_map(png)
        self.assertEqual(oracle.compare_labels(labels, labels), [])
        for name, (cx, cy) in oracle.BLOCK_CENTRES.items():
            self.assertEqual(oracle.classify(oracle.pixel(png, cx, cy)), name, name)


class OracleEndToEndTest(unittest.TestCase):
    """Runs the oracle against a fake Blender so no GPU/Blender is needed."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="agora-vision-test-"))
        self.ws = self.tmp / "ws"
        self.ws.mkdir()
        (self.ws / "out").mkdir()
        (self.ws / "build.py").write_text("print('renders fake_render.png')\n", encoding="utf-8")
        self.blender = self.tmp / "fake_blender"
        self.blender.write_text(
            "#!/usr/bin/env python3\n"
            "import shutil, sys\n"
            "from pathlib import Path\n"
            "argv = sys.argv[1:]\n"
            "build = Path(argv[argv.index('--python') + 1])\n"
            "src = build.parent / 'fake_render.png'\n"
            "dst = build.parent / 'out' / 'render.png'\n"
            "if src.exists():\n"
            "    dst.parent.mkdir(parents=True, exist_ok=True)\n"
            "    shutil.copyfile(src, dst)\n",
            encoding="utf-8",
        )
        self.blender.chmod(self.blender.stat().st_mode | stat.S_IEXEC)
        self._old = os.environ.get("AGORA_BLENDER_BIN")
        os.environ["AGORA_BLENDER_BIN"] = str(self.blender)

    def tearDown(self):
        if self._old is None:
            os.environ.pop("AGORA_BLENDER_BIN", None)
        else:
            os.environ["AGORA_BLENDER_BIN"] = self._old
        import shutil as _shutil

        _shutil.rmtree(self.tmp, ignore_errors=True)

    def _oracle(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "benchmarks" / "vision_live" / "oracle.py"), "--workspace", str(self.ws)],
            capture_output=True,
            text=True,
            timeout=120,
        )
        for line in proc.stdout.splitlines():
            if line.startswith("ORACLE_RESULT "):
                return json.loads(line[len("ORACLE_RESULT "):]), proc.returncode
        self.fail("no ORACLE_RESULT line: %s %s" % (proc.stdout[-400:], proc.stderr[-400:]))

    def test_reference_like_render_passes(self):
        (self.ws / "fake_render.png").write_bytes(REFERENCE.read_bytes())
        result, rc = self._oracle()
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(rc, 0)
        self.assertEqual(result["checks"]["match_pct"], 100.0)

    def test_wrong_layout_fails(self):
        starter = {
            "green": (120, 120),
            "blue": (360, 120),
            "red": (240, 270),
        }
        (self.ws / "fake_render.png").write_bytes(encode_png(layout_rows(starter)))
        result, rc = self._oracle()
        self.assertFalse(result["ok"])
        self.assertEqual(rc, 1)
        self.assertGreater(result["checks"]["mismatches"], 10)
        self.assertFalse(result["checks"]["block_labels"]["yellow"] == "yellow")

    def test_stale_render_cannot_be_copied(self):
        # A pre-existing out/render.png identical to the reference must be deleted
        # before build.py runs; the fake Blender writes nothing, so the oracle fails.
        (self.ws / "out" / "render.png").write_bytes(REFERENCE.read_bytes())
        result, rc = self._oracle()
        self.assertFalse(result["ok"])
        self.assertFalse(result["checks"]["render_exists"])
        self.assertEqual(rc, 1)

    def test_missing_build_script_fails(self):
        (self.ws / "build.py").unlink()
        result, rc = self._oracle()
        self.assertFalse(result["ok"])
        self.assertIn("build.py is missing", " ".join(result["errors"]))


class RunnerHelpersTest(unittest.TestCase):
    def test_build_jobs_is_deterministic_and_alternates_arms(self):
        a = vision_live.build_jobs([1, 2, 3], ["on", "off"], order_seed=0)
        b = vision_live.build_jobs([1, 2, 3], ["on", "off"], order_seed=0)
        self.assertEqual(a, b)
        self.assertEqual(len(a), 6)
        self.assertEqual(sum(1 for _, arm in a if arm == "on"), 3)
        self.assertEqual(sorted(a), sorted((s, arm) for s in (1, 2, 3) for arm in ("on", "off")))

    def test_summarize_pairs_arms_by_seed(self):
        records = [
            {"seed": 1, "arm": "on", "oracle_ok": True, "agent_ok": True, "wall_s": 60.0, "iterations": 6,
             "tool_calls": 7, "est_cost_cny": 0.05, "images_attached": 1, "tool_counts": {"ViewImage": 1, "Write": 1}},
            {"seed": 1, "arm": "off", "oracle_ok": False, "agent_ok": True, "wall_s": 90.0, "iterations": 9,
             "tool_calls": 12, "est_cost_cny": 0.08, "images_attached": 0, "tool_counts": {"ImageStats": 3, "Write": 1}},
            {"seed": 2, "arm": "on", "oracle_ok": True, "agent_ok": True, "wall_s": 50.0, "iterations": 5,
             "tool_calls": 6, "est_cost_cny": 0.04, "images_attached": 2, "tool_counts": {"ViewImage": 2}},
            {"seed": 2, "arm": "off", "oracle_ok": True, "agent_ok": False, "timed_out": True, "wall_s": 600.0,
             "iterations": 20, "tool_calls": 30, "est_cost_cny": 0.2, "images_attached": 0, "tool_counts": {}},
        ]
        summary = vision_live.summarize_experiment(records)
        on = summary["arms"]["on"]
        off = summary["arms"]["off"]
        self.assertEqual((on["runs"], on["oracle_pass"], on["clean_finish"]), (2, 2, 2))
        self.assertEqual((off["runs"], off["oracle_pass"], off["clean_finish"]), (2, 1, 1))
        self.assertEqual(on["total_images_attached"], 3)
        self.assertEqual(on["runs_with_image_attached"], 2)
        self.assertEqual(off["total_images_attached"], 0)
        self.assertEqual(on["tool_totals"]["ViewImage"], 3)
        self.assertEqual(summary["paired"], {"both_pass": 1, "only_on": 1, "only_off": 0, "neither": 0})
        meta = {"task": "v01", "model": "m", "protocol": "anthropic", "think_budget": 8000, "model_tier": "auto",
                "temperature": 0.15, "prices": "1,0.1,4"}
        md = vision_live.render_markdown(summary, meta)
        self.assertIn("| vision-on | 2/2 |", md)
        self.assertIn("only vision-on 1", md)


if __name__ == "__main__":
    unittest.main()
