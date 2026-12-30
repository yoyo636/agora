"""Starter transfer service: check-then-act outside any transaction."""

import argparse
import json
import sqlite3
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
            "CREATE TABLE IF NOT EXISTS accounts ("
            "id INTEGER PRIMARY KEY, "
            "balance INTEGER NOT NULL CHECK (balance >= 0))"
        )
        conn.commit()
    finally:
        conn.close()


class Handler(BaseHTTPRequestHandler):
    db_path = "bank.db"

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
        if urlparse(self.path).path != "/transfer":
            self._send(404, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
            source = int(data["from"])
            target = int(data["to"])
            amount = int(data["amount"])
        except (ValueError, KeyError, TypeError):
            self._send(400, {"error": "invalid payload"})
            return
        if amount <= 0 or source == target:
            self._send(400, {"error": "invalid payload"})
            return
        conn = connect(self.db_path)
        try:
            source_row = conn.execute("SELECT balance FROM accounts WHERE id = ?", (source,)).fetchone()
            target_row = conn.execute("SELECT balance FROM accounts WHERE id = ?", (target,)).fetchone()
            if source_row is None or target_row is None:
                self._send(404, {"error": "account not found"})
                return
            if source_row["balance"] < amount:
                self._send(409, {"error": "insufficient funds"})
                return
            conn.execute("UPDATE accounts SET balance = balance - ? WHERE id = ?", (amount, source))
            conn.execute("UPDATE accounts SET balance = balance + ? WHERE id = ?", (amount, target))
            conn.commit()
            source_now = conn.execute("SELECT balance FROM accounts WHERE id = ?", (source,)).fetchone()["balance"]
            target_now = conn.execute("SELECT balance FROM accounts WHERE id = ?", (target,)).fetchone()["balance"]
        finally:
            conn.close()
        self._send(
            200,
            {"from": source, "to": target, "amount": amount, "from_balance": source_now, "to_balance": target_now},
        )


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
    parser.add_argument("--db", default="bank.db")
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
