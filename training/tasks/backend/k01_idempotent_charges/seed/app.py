"""Starter charge service: every POST /charges inserts a new row."""

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse


def connect(db_path):
    conn = sqlite3.connect(db_path, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path):
    conn = connect(db_path)
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS charges ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "idempotency_key TEXT NOT NULL, "
            "amount INTEGER NOT NULL, "
            "currency TEXT NOT NULL, "
            "created_at TEXT NOT NULL)"
        )
        conn.commit()
    finally:
        conn.close()


class Handler(BaseHTTPRequestHandler):
    db_path = "charges.db"

    def log_message(self, fmt, *args):
        return

    def _send(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if urlparse(self.path).path != "/charges":
            self._send(404, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            self._send(400, {"error": "invalid json"})
            return
        conn = connect(self.db_path)
        try:
            cursor = conn.execute(
                "INSERT INTO charges (idempotency_key, amount, currency, created_at) VALUES (?, ?, ?, ?)",
                (
                    str(data.get("idempotency_key", "")),
                    int(data.get("amount", 0)),
                    str(data.get("currency", "")),
                    datetime.now(timezone.utc).isoformat(),
                ),
            )
            conn.commit()
            charge_id = cursor.lastrowid
        finally:
            conn.close()
        self._send(
            201,
            {
                "id": charge_id,
                "idempotency_key": data.get("idempotency_key"),
                "amount": data.get("amount"),
                "currency": data.get("currency"),
            },
        )

    def do_GET(self):
        path = urlparse(self.path).path
        if not path.startswith("/charges/"):
            self._send(404, {"error": "not found"})
            return
        try:
            charge_id = int(path.rsplit("/", 1)[1])
        except ValueError:
            self._send(400, {"error": "bad id"})
            return
        conn = connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT id, idempotency_key, amount, currency FROM charges WHERE id = ?", (charge_id,)
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            self._send(404, {"error": "not found"})
            return
        self._send(200, dict(row))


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
    parser.add_argument("--db", default="charges.db")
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
