"""Stall guard for the Anthropic compatibility shim.

An upstream that sends response headers and then goes silent must not hang the
proxy (or the Claude Code arm behind it) until the whole session times out: the
handler fails the request after the stall timeout, logs it, and closes.
"""

from __future__ import annotations

import http.client
import json
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))

import anthropic_compat_shim as shim  # noqa: E402


class _StallUpstream(threading.Thread):
    """Accepts one request, sends partial headers then stalls."""

    def __init__(self):
        super().__init__(daemon=True)
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(5)
        self.port = self.sock.getsockname()[1]
        self.release = threading.Event()

    def run(self):
        while not self.release.is_set():
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            conn.recv(65536)
            conn.sendall(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
                b"Content-Length: 64\r\n\r\ndata: {\"partial\":"
            )
            while not self.release.is_set():
                time.sleep(0.05)
            conn.close()


class ShimStallTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.log = Path(self.tmp.name) / "shim.jsonl"
        self.upstream = _StallUpstream()
        self.upstream.start()
        handler = shim.make_handler(
            "http://127.0.0.1:%d" % self.upstream.port, 8000, str(self.log), stall_timeout=1.0
        )
        self.server = shim.ThreadingServer(("127.0.0.1", 0), handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.upstream.release.set()
        self.upstream.sock.close()
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def test_silent_upstream_is_cut_after_stall_timeout(self):
        body = json.dumps({"model": "m", "max_tokens": 8, "messages": [{"role": "user", "content": "hi"}]})
        t0 = time.monotonic()
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("POST", "/v1/messages", body=body, headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        try:
            resp.read()
        except Exception:
            pass
        elapsed = time.monotonic() - t0
        conn.close()
        self.assertLess(elapsed, 6.0)

        entries = [json.loads(line) for line in self.log.read_text().splitlines() if line.strip()]
        starts = [e for e in entries if e.get("phase") == "start"]
        ends = [e for e in entries if e.get("phase") != "start"]
        self.assertEqual(len(starts), 1)
        self.assertTrue(ends, "request completion must be logged")
        self.assertIn("stream_error", ends[-1])


if __name__ == "__main__":
    unittest.main()
