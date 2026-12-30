"""Golden k02: one IMMEDIATE transaction per transfer, guarded debit, busy retry."""

import argparse
import json
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse


def connect(db_path):
    conn = sqlite3.connect(db_path, timeout=30.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 15000")
    return conn


def init_db(db_path):
    conn = connect(db_path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS accounts ("
            "id INTEGER PRIMARY KEY, "
            "balance INTEGER NOT NULL CHECK (balance >= 0))"
        )
    finally:
        conn.close()


def read_balance(conn, account_id):
    row = conn.execute("SELECT balance FROM accounts WHERE id = ?", (account_id,)).fetchone()
    return None if row is None else row["balance"]


def parse_transfer(data):
    if not isinstance(data, dict):
        return None
    source = data.get("from")
    target = data.get("to")
    amount = data.get("amount")
    for value in (source, target, amount):
        if isinstance(value, bool) or not isinstance(value, int):
            return None
    if amount <= 0 or source == target:
        return None
    return source, target, amount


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

    def _transfer(self, source, target, amount):
        conn = connect(self.db_path)
        try:
            for _ in range(20):
                try:
                    conn.execute("BEGIN IMMEDIATE")
                except sqlite3.OperationalError:
                    time.sleep(0.01)
                    continue
                try:
                    if read_balance(conn, source) is None or read_balance(conn, target) is None:
                        conn.execute("ROLLBACK")
                        return 404, {"error": "account not found"}
                    debit = conn.execute(
                        "UPDATE accounts SET balance = balance - ? WHERE id = ? AND balance >= ?",
                        (amount, source, amount),
                    )
                    if debit.rowcount == 0:
                        conn.execute("ROLLBACK")
                        return 409, {"error": "insufficient funds"}
                    conn.execute("UPDATE accounts SET balance = balance + ? WHERE id = ?", (amount, target))
                    source_now = read_balance(conn, source)
                    target_now = read_balance(conn, target)
                    conn.execute("COMMIT")
                    return 200, {
                        "from": source,
                        "to": target,
                        "amount": amount,
                        "from_balance": source_now,
                        "to_balance": target_now,
                    }
                except sqlite3.OperationalError:
                    try:
                        conn.execute("ROLLBACK")
                    except sqlite3.Error:
                        pass
                    time.sleep(0.01)
            return 503, {"error": "database busy, try again"}
        finally:
            conn.close()

    def do_POST(self):
        if urlparse(self.path).path != "/transfer":
            self._send(404, {"error": "not found"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            self._send(400, {"error": "invalid json"})
            return
        parsed = parse_transfer(data)
        if parsed is None:
            self._send(400, {"error": "amount must be a positive integer and from must differ from to"})
            return
        status, payload = self._transfer(*parsed)
        self._send(status, payload)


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
