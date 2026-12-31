"""Golden k17: per-key fixed-window limiter, atomic BEGIN IMMEDIATE counting, 429 + Retry-After."""

import argparse
import json
import math
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LIMIT = 3
WINDOW_MS = 1000


def connect(db_path):
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 15000")
    return conn


def init_db(db_path):
    conn = connect(db_path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS rate_limits ("
            "api_key TEXT PRIMARY KEY, "
            "window_start INTEGER NOT NULL, "
            "count INTEGER NOT NULL)"
        )
        conn.commit()
    finally:
        conn.close()


class Handler(BaseHTTPRequestHandler):
    db_path = "messages.db"

    def log_message(self, fmt, *args):
        return

    def _send(self, status, payload, headers=None):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            self._send(200, {"ok": True})
            return
        self._send(404, {"error": "not found"})

    def _consume(self, api_key):
        conn = connect(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            now = int(time.time() * 1000)
            row = conn.execute(
                "SELECT window_start, count FROM rate_limits WHERE api_key = ?", (api_key,)
            ).fetchone()
            window_start = row["window_start"] if row is not None else now
            count = row["count"] if row is not None else 0
            if row is None or now - window_start >= WINDOW_MS:
                window_start = now
                count = 0
            if count >= LIMIT:
                conn.commit()
                retry_after = max(1, int(math.ceil((window_start + WINDOW_MS - now) / 1000.0)))
                return 429, {"error": "rate limit exceeded"}, {"Retry-After": str(retry_after)}
            count += 1
            conn.execute(
                "INSERT INTO rate_limits (api_key, window_start, count) VALUES (?, ?, ?) "
                "ON CONFLICT(api_key) DO UPDATE SET window_start = excluded.window_start, count = excluded.count",
                (api_key, window_start, count),
            )
            conn.commit()
            return 200, {"ok": True, "remaining": LIMIT - count}, None
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def do_POST(self):
        if self.path != "/messages":
            self._send(404, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
        except ValueError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        api_key = payload.get("api_key")
        text = payload.get("text")
        if not isinstance(api_key, str) or not api_key.strip() or not isinstance(text, str):
            self._send(400, {"error": "api_key and text are required"})
            return
        status, body, headers = self._consume(api_key)
        self._send(status, body, headers)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128


def create_server(port, db_path):
    init_db(db_path)
    handler = type("BoundHandler", (Handler,), {"db_path": db_path})
    return Server(("127.0.0.1", port), handler)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db", default="messages.db")
    args = parser.parse_args()
    server = create_server(args.port, args.db)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
