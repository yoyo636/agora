"""Tests for the extra coding tools and compact-output guarantees."""

from __future__ import annotations

import http.server
import json
import shutil
import struct
import sys
import tempfile
import threading
import unittest
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agora.core.devtools import ToolContext  # noqa: E402
from agora.core.extratools import (  # noqa: E402
    extra_tools,
    tool_find_symbol,
    tool_git_diff,
    tool_http_batch,
    tool_image_stats,
    tool_json_query,
    tool_multi_edit,
    tool_syntax_check,
    tool_test_run,
    tool_web_fetch,
)


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def make_test_png(path: Path, rows) -> None:
    h = len(rows)
    w = len(rows[0])
    raw = b"".join(b"\x00" + b"".join(bytes(px) for px in row) for row in rows)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", zlib.compress(raw)) + _png_chunk(b"IEND", b"")
    path.write_bytes(png)


class ExtraToolsTest(unittest.TestCase):
    def setUp(self):
        self.wd = Path(tempfile.mkdtemp(prefix="agora-extra-"))
        self.ctx = ToolContext(working_dir=self.wd)

    def test_registry_has_compact_descriptions(self):
        tools = extra_tools()
        self.assertGreaterEqual(len(tools), 9)
        for t in tools:
            self.assertLess(len(t.description), 260, t.name)
            self.assertIsInstance(t.handler({}, self.ctx), str)

    def test_multi_edit_atomic_and_unique(self):
        f = self.wd / "a.py"
        f.write_text("x = 1\ny = 2\n", encoding="utf-8")
        out = tool_multi_edit({"file_path": "a.py", "edits": [{"old_string": "x = 1", "new_string": "x = 10"}, {"old_string": "y = 2", "new_string": "y = 20"}]}, self.ctx)
        self.assertIn("Applied 2 edit", out)
        self.assertEqual(f.read_text(), "x = 10\ny = 20\n")
        # second edit fails -> nothing from this call is written
        out = tool_multi_edit({"file_path": "a.py", "edits": [{"old_string": "x = 10", "new_string": "x = 99"}, {"old_string": "missing", "new_string": "z"}]}, self.ctx)
        self.assertTrue(out.startswith("Error:"))
        self.assertEqual(f.read_text(), "x = 10\ny = 20\n")

    def test_multi_edit_respects_protected_tests(self):
        f = self.wd / "test_a.py"
        f.write_text("assert True\n", encoding="utf-8")
        self.ctx.state["protect_tests"] = True
        out = tool_multi_edit({"file_path": "test_a.py", "edits": [{"old_string": "True", "new_string": "False"}]}, self.ctx)
        self.assertIn("Refused", out)
        self.assertIn("True", f.read_text())

    def test_test_run_pass_and_fail_summary(self):
        (self.wd / "test_ok.py").write_text("import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(1, 1)\n", encoding="utf-8")
        out = tool_test_run({}, self.ctx)
        self.assertIn("PASS [exit 0]", out)
        self.assertIn("[exit 0]", out)
        (self.wd / "test_ok.py").write_text("import unittest\nclass T(unittest.TestCase):\n    def test_b(self):\n        self.assertEqual(1, 2)\n", encoding="utf-8")
        out = tool_test_run({}, self.ctx)
        self.assertIn("FAIL [exit", out)
        self.assertIn("test_b", out)
        self.assertIn("[exit 1]", out)

    def test_test_run_ignores_stale_same_size_same_mtime_pyc(self):
        import os
        import py_compile
        import sys as _sys
        p = self.wd / "test_cache.py"
        src_pass = "import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(1, 1)\n"
        src_fail = "import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(1, 2)\n"
        self.assertEqual(len(src_pass), len(src_fail))
        p.write_text(src_pass, encoding="utf-8")
        py_compile.compile(str(p), doraise=True)
        st = p.stat()
        os.utime(str(p), (int(st.st_mtime), int(st.st_mtime)))
        p.write_text(src_fail, encoding="utf-8")
        os.utime(str(p), (int(st.st_mtime), int(st.st_mtime)))
        # Plain unittest would execute the cached passing bytecode here; TestRun must not.
        out = tool_test_run({}, self.ctx)
        self.assertIn("FAIL [exit 1]", out)
        self.assertIn("AssertionError: 1 != 2", out)

    def test_syntax_check(self):
        (self.wd / "good.py").write_text("def f():\n    return 1\n", encoding="utf-8")
        (self.wd / "bad.py").write_text("def f(:\n", encoding="utf-8")
        self.assertIn("[exit 0]", tool_syntax_check({"paths": ["good.py"]}, self.ctx))
        bad = tool_syntax_check({"paths": ["bad.py"]}, self.ctx)
        self.assertIn("[exit 1]", bad)
        self.assertIn("bad.py:1:", bad)

    def test_http_batch_histogram_and_relative_urls(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                code = 404 if self.path == "/missing" else 200
                body = b'{"ok": false}' if code != 200 else b'{"ok": true}'
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(length)
                self.send_response(201)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        srv.request_queue_size = 128
        thread = threading.Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        base = "http://127.0.0.1:%d" % srv.server_address[1]
        try:
            reqs = [{"url": "/ok"}] * 4 + [{"url": "/missing"}] * 2 + [{"url": "/created", "method": "POST", "json": {"x": 1}}] * 3
            out = json.loads(tool_http_batch({"requests": reqs, "base_url": base}, self.ctx))
            self.assertEqual(out["total"], 9)
            self.assertEqual(out["statuses"], {"200": 4, "404": 2, "201": 3})
        finally:
            srv.shutdown()
            srv.server_close()

    def test_git_diff_in_repo(self):
        if not shutil.which("git"):
            self.skipTest("git not installed")
        import subprocess

        subprocess.run(["git", "init", "-q"], cwd=str(self.wd), check=True)
        (self.wd / "tracked.txt").write_text("hi\n", encoding="utf-8")
        out = tool_git_diff({"mode": "status"}, self.ctx)
        self.assertIn("tracked.txt", out)

    def test_json_query_and_find_symbol(self):
        (self.wd / "data.json").write_text(json.dumps({"items": [{"name": "alpha"}, {"name": "beta"}, {"name": "gamma"}]}), encoding="utf-8")
        out = tool_json_query({"file_path": "data.json", "path": "items", "limit": 2}, self.ctx)
        self.assertIn("showing 2 of 3", out)
        self.assertIn("alpha", out)
        one = json.loads(tool_json_query({"file_path": "data.json", "path": "items.1.name"}, self.ctx).splitlines()[1])
        self.assertEqual(one, "beta")
        pkg = self.wd / "pkg"
        pkg.mkdir()
        (pkg / "mod.py").write_text("def alpha_fn():\n    pass\n\nclass BetaClass:\n    pass\n", encoding="utf-8")
        hits = tool_find_symbol({"name": "BetaClass"}, self.ctx)
        self.assertIn("pkg/mod.py:4", hits)
        self.assertNotIn("alpha_fn", hits)

    def test_web_fetch_strips_scripts(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                body = b"<html><head><script>evil()</script></head><body><p>Hello Agora Docs</p></body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        srv.request_queue_size = 128
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            out = tool_web_fetch({"url": "http://127.0.0.1:%d/doc" % srv.server_address[1]}, self.ctx)
        finally:
            srv.shutdown()
            srv.server_close()
        self.assertIn("Hello Agora Docs", out)
        self.assertNotIn("evil()", out)

    def test_image_stats_png_decode_and_coverage(self):
        blue = (0, 0, 255, 255)
        white = (240, 240, 240, 255)
        rows = [
            [blue, blue, white, white],
            [blue, blue, white, white],
            [white, white, white, white],
            [white, white, white, white],
        ]
        png = self.wd / "img.png"
        make_test_png(png, rows)
        out = json.loads(tool_image_stats({"path": "img.png", "target_rgb": [0, 0, 1], "tolerance": 0.1}, self.ctx))
        self.assertEqual(out["size"], [4, 4])
        self.assertEqual(out["coverage_pct"], 25.0)
        self.assertEqual(out["match_bbox"], [0, 0, 1, 1])


if __name__ == "__main__":
    unittest.main()
