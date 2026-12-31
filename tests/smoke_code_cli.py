#!/usr/bin/env python3
"""End-to-end smoke for ``agora code``: no network, no secrets.

Spins up a tiny local OpenAI-compatible server with a scripted fake model and
drives the real CLI through the full kernel loop:

1. normal run: Write a file -> verify it with Bash -> final answer, checking
   that the file, session file, usage line and estimated cost all appear;
2. budget run: a first turn whose token usage already exceeds ``--max-cost``
   stops before any tool work happens (the file must not be created).

Run from the repository root: ``python3 tests/smoke_code_cli.py``.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def chat_tool(call_id, name, args, usage):
    return {
        "id": "chatcmpl-" + call_id,
        "object": "chat.completion",
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": call_id,
                            "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)},
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": usage,
    }


def chat_text(text, usage):
    return {
        "id": "chatcmpl-smoke",
        "object": "chat.completion",
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}
        ],
        "usage": usage,
    }


class FakeHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # silence test output
        pass

    def _send(self, code, payload):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path.rstrip("/").endswith("/models"):
            self._send(200, {"object": "list", "data": [{"id": "smoke-model"}]})
            return
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self.path.rstrip("/").endswith("/chat/completions"):
            self._send(404, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        try:
            json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            pass
        self._send(200, self.server.next_reply())


class FakeServer:
    def __init__(self):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), FakeHandler)
        self.httpd.next_reply = self.next_reply
        self._script = []
        self._lock = threading.Lock()
        self.seen = 0
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self):
        return "http://127.0.0.1:%d/v1" % self.httpd.server_address[1]

    def load(self, script):
        with self._lock:
            self._script = list(script)
            self.seen = 0

    def next_reply(self):
        with self._lock:
            self.seen += 1
            if not self._script:
                return chat_text("(script exhausted)", {"prompt_tokens": 1, "completion_tokens": 1})
            return self._script.pop(0)

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def run_cli(server, home, cwd, extra):
    env = dict(os.environ)
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env.pop(key, None)
    env["NO_PROXY"] = "127.0.0.1,localhost"
    argv = [
        sys.executable, "-m", "agora.cli",
        "--home", str(home),
        "code", "Create hello.txt containing exactly 'hello from smoke'",
        "--cwd", str(cwd),
        "--model", "smoke-model",
        "--base-url", server.base_url,
        "--api-key", "smoke-not-a-secret",
        "--protocol", "openai",
        "--prices", "1,0.1,4",
        "--no-snapshot",
    ] + extra
    return subprocess.run(argv, cwd=str(ROOT), env=env, capture_output=True, text=True, timeout=120)


def check(cond, message):
    if not cond:
        raise SystemExit("SMOKE FAILED: " + message)


def main():
    server = FakeServer()
    try:
        # scenario 1: write -> verify -> final answer
        root = Path(tempfile.mkdtemp(prefix="agora-smoke-"))
        home = root / "home"
        cwd = root / "proj"
        cwd.mkdir(parents=True)
        server.load([
            chat_tool(
                "call_1", "Write", {"file_path": "hello.txt", "content": "hello from smoke\n"},
                {"prompt_tokens": 800, "completion_tokens": 120, "total_tokens": 920},
            ),
            chat_tool(
                "call_2", "Bash",
                {"command": "python3 -c \"import pathlib,sys; sys.exit(0 if pathlib.Path('hello.txt').read_text() == 'hello from smoke\\n' else 1)\""},
                {"prompt_tokens": 1100, "completion_tokens": 80, "prompt_tokens_details": {"cached_tokens": 400}},
            ),
            chat_text(
                "Created hello.txt and verified its contents.",
                {"prompt_tokens": 900, "completion_tokens": 30, "prompt_tokens_details": {"cached_tokens": 500}},
            ),
        ])
        proc = run_cli(server, home, cwd, [])
        out = proc.stdout + "\n" + proc.stderr
        check(proc.returncode == 0, "exit code %s\n%s" % (proc.returncode, out))
        check((cwd / "hello.txt").read_text(encoding="utf-8") == "hello from smoke\n", "hello.txt content mismatch")
        check("session=" in proc.stdout and "ok=True" in proc.stdout, "missing kernel summary:\n" + out)
        check("usage: input=" in proc.stdout and "est_cost=¥" in proc.stdout, "missing usage/cost summary:\n" + out)
        # expected totals: input = 800 + (1100-400) + (900-500) = 1900; cache_read = 900; output = 230
        check("input=1,900 cache_read=900 output=230" in proc.stdout, "unexpected usage totals:\n" + out)
        check(server.seen == 3, "expected 3 model calls, got %d" % server.seen)
        sessions = list((home / "sessions").glob("*.jsonl"))
        check(sessions and sessions[0].stat().st_size > 0, "session file missing or empty")

        # scenario 2: budget stop before any tool work
        home2 = root / "home2"
        cwd2 = root / "proj2"
        cwd2.mkdir(parents=True)
        server.load([
            chat_tool(
                "call_1", "Write", {"file_path": "never.txt", "content": "should not exist"},
                {"prompt_tokens": 1_000_000, "completion_tokens": 50_000},
            ),
        ])
        proc2 = run_cli(server, home2, cwd2, ["--max-cost", "0.1"])
        out2 = proc2.stdout + "\n" + proc2.stderr
        check(proc2.returncode != 0, "budget run should exit non-zero\n" + out2)
        check("cost budget reached" in out2, "missing budget reason:\n" + out2)
        check(not (cwd2 / "never.txt").exists(), "tool ran despite budget stop")
        check(server.seen == 1, "expected 1 model call in budget run, got %d" % server.seen)

        shutil.rmtree(root, ignore_errors=True)
        print("smoke ok: agora code end-to-end loop + cost guard verified")
    finally:
        server.close()


if __name__ == "__main__":
    main()
