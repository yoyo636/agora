#!/usr/bin/env python3
"""Local Anthropic Messages compatibility shim for fair third-party benchmarks.

Why this exists
---------------
Claude Code sends Anthropic-only features such as ``thinking.type=adaptive`` and
extra tool flags (``defer_loading``, ``allowed_callers``) or body fields
(``output_config``, ``context_management``). Many third-party Anthropic-compatible
gateways (for example SenseNova) reject ``adaptive`` and expect
``thinking: {"type": "enabled", "budget_tokens": N}`` instead.

This tiny stdlib-only proxy listens on 127.0.0.1 and forwards requests verbatim to
an upstream Anthropic Messages endpoint, rewriting only those incompatible
fields so Claude Code can run on the **same model and thinking budget** as Agora.

Usage:
    export SHIM_UPSTREAM=https://token.sensenova.cn   # default
    export SHIM_BUDGET=8000                            # default thinking budget
    python3 benchmarks/anthropic_compat_shim.py --port 18999 --log /tmp/shim.jsonl

Then point Claude Code at it with:
    ANTHROPIC_BASE_URL=http://127.0.0.1:18999
    ANTHROPIC_CUSTOM_HEADERS="x-think-budget: 8000"

Note: temperature differences and max_tokens reported in `modelUsage` are handled
by the runner; see docs/BENCHMARKS.md for known caveats.
"""

from __future__ import annotations

import argparse
import http.server
import json
import os
import socketserver
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Dict

_TLS = threading.local()
_LOG_LOCK = threading.Lock()
DROP_BODY_KEYS = ("output_config", "context_management")
DROP_TOOL_KEYS = ("defer_loading", "input_examples", "strict", "allowed_callers", "cache_control")


def sanitize(body: Dict[str, Any], budget: int):
    changes = []
    thinking = body.get("thinking")
    if isinstance(thinking, dict) and thinking.get("type") == "adaptive":
        body["thinking"] = {"type": "enabled", "budget_tokens": budget}
        changes.append("adaptive->enabled:%d" % budget)
    for k in DROP_BODY_KEYS:
        if k in body:
            body.pop(k)
            changes.append("drop:" + k)
    for t in body.get("tools") or []:
        if isinstance(t, dict):
            for k in DROP_TOOL_KEYS:
                if k in t:
                    t.pop(k)
                    changes.append("tool-drop:" + k)
    return changes


def make_handler(upstream: str, default_budget: int, log_path: str, stall_timeout: float = 180.0):
    def log_line(entry: Dict[str, Any]) -> None:
        # Best effort: a broken or unwritable log path must never take the proxy down
        # mid-run (e.g. when a long harness session loses its file permission).
        try:
            with _LOG_LOCK:
                with open(log_path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        except Exception:
            return

    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, fmt, *args):
            pass

        def do_GET(self):
            self._proxy()

        def do_POST(self):
            self._proxy()

        def _proxy(self):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            body_bytes = raw
            hdr_budget = self.headers.get("x-think-budget")
            try:
                budget = int(hdr_budget) if hdr_budget else default_budget
            except ValueError:
                budget = default_budget
            meta: Dict[str, Any] = {"path": self.path, "t": round(time.time(), 3), "in_bytes": length, "budget": budget}
            if raw and self.path.startswith("/v1/messages"):
                try:
                    body = json.loads(raw.decode("utf-8"))
                except ValueError:
                    body = None
                if isinstance(body, dict):
                    meta["changes"] = sanitize(body, budget)
                    meta["model"] = body.get("model")
                    meta["max_tokens"] = body.get("max_tokens")
                    meta["temperature"] = body.get("temperature")
                    meta["n_tools"] = len(body.get("tools") or [])
                    meta["n_msgs"] = len(body.get("messages") or [])
                    body_bytes = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers = {}
            for k, v in self.headers.items():
                if k.lower() in ("host", "content-length", "connection", "accept-encoding", "transfer-encoding", "x-think-budget"):
                    continue
                headers[k] = v
            headers["Content-Length"] = str(len(body_bytes))
            headers["Accept-Encoding"] = "identity"
            url = upstream.rstrip("/") + self.path
            req = urllib.request.Request(url, data=body_bytes if self.command == "POST" else None, headers=headers, method=self.command)
            log_line(dict(meta, phase="start"))
            started = time.time()
            try:
                # stall_timeout bounds connect, headers and every mid-stream read: a
                # gateway stream that goes silent must fail fast instead of hanging
                # the client for the whole session.
                resp = urllib.request.urlopen(req, timeout=stall_timeout)
            except urllib.error.HTTPError as exc:
                err = exc.read()
                meta.update(status=exc.code, error=err[:400].decode("utf-8", "replace"), secs=round(time.time() - started, 2))
                log_line(meta)
                self.send_response(exc.code)
                self.send_header("Content-Type", exc.headers.get("Content-Type", "application/json"))
                self.send_header("Content-Length", str(len(err)))
                self.end_headers()
                try:
                    self.wfile.write(err)
                except OSError:
                    pass
                return
            except Exception as exc:
                meta.update(status=-1, error="%s: %s" % (type(exc).__name__, str(exc)[:200]), secs=round(time.time() - started, 2))
                log_line(meta)
                msg = json.dumps({"type": "error", "error": {"type": "api_error", "message": str(exc)[:200]}}).encode()
                self.send_response(502)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(msg)))
                self.end_headers()
                try:
                    self.wfile.write(msg)
                except OSError:
                    pass
                return
            ctype = resp.headers.get("Content-Type", "application/json")
            meta["status"] = resp.status
            self.send_response(resp.status)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True
            n_out = 0
            try:
                while True:
                    chunk = resp.read1(65536)
                    if not chunk:
                        break
                    n_out += len(chunk)
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except Exception as exc:
                meta["stream_error"] = str(exc)[:120]
            finally:
                meta["out_bytes"] = n_out
                meta["secs"] = round(time.time() - started, 2)
                log_line(meta)

    return Handler


class ThreadingServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 128


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", type=int, default=18999)
    ap.add_argument("--upstream", default=os.environ.get("SHIM_UPSTREAM", "https://token.sensenova.cn"))
    ap.add_argument("--budget", type=int, default=int(os.environ.get("SHIM_BUDGET", "8000")))
    ap.add_argument("--log", default=os.environ.get("SHIM_LOG", "/tmp/agora-shim.jsonl"))
    ap.add_argument("--stall-timeout", type=float, default=float(os.environ.get("SHIM_STALL_TIMEOUT", "180")),
                    help="seconds without bytes from upstream before the request is failed")
    args = ap.parse_args()
    srv = ThreadingServer(("127.0.0.1", args.port), make_handler(args.upstream, args.budget, args.log, args.stall_timeout))
    print("shim listening on 127.0.0.1:%d -> %s" % (args.port, args.upstream), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
