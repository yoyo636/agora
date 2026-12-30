"""Golden k01: unique idempotency key, serialized writers, explicit replay/conflict."""

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse


def connect(db_path):
    conn = sqlite3.connect(db_path, timeout=30.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


def init_db(db_path):
    conn = connect(db_path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS charges ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "idempotency_key TEXT NOT NULL, "
            "amount INTEGER NOT NULL, "
            "currency TEXT NOT NULL, "
            "created_at TEXT NOT NULL)"
        )
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_charges_key ON charges(idempotency_key)")
    finally:
        conn.close()


def validate(data):
    if not isinstance(data, dict):
        return None
    key = data.get("idempotency_key")
    amount = data.get("amount")
    currency = data.get("currency")
    if not isinstance(key, str) or not key.strip():
        return None
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
        return None
    if not isinstance(currency, str) or not currency.strip():
        return None
    return key, amount, currency


def charge_payload(row):
    return {
        "id": row["id"],
        "idempotency_key": row["idempotency_key"],
        "amount": row["amount"],
        "currency": row["currency"],
    }


def find_charge(conn, key):
    return conn.execute(
        "SELECT id, idempotency_key, amount, currency FROM charges WHERE idempotency_key = ?", (key,)
    ).fetchone()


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
        parsed = validate(data)
        if parsed is None:
            self._send(400, {"error": "amount must be a positive integer; idempotency_key and currency must be non-empty strings"})
            return
        key, amount, currency = parsed
        conn = connect(self.db_path)
        try:
            for _ in range(5):
                conn.execute("BEGIN IMMEDIATE")
                row = find_charge(conn, key)
                if row is not None:
                    conn.execute("COMMIT")
                    if row["amount"] == amount and row["currency"] == currency:
                        self._send(200, charge_payload(row))
                    else:
                        self._send(409, {"error": "idempotency_key already used with a different payload"})
                    return
                try:
                    cursor = conn.execute(
                        "INSERT INTO charges (idempotency_key, amount, currency, created_at) VALUES (?, ?, ?, ?)",
                        (key, amount, currency, datetime.now(timezone.utc).isoformat()),
                    )
                    conn.execute("COMMIT")
                except sqlite3.IntegrityError:
                    conn.execute("ROLLBACK")
                    continue
                self._send(
                    201,
                    {"id": cursor.lastrowid, "idempotency_key": key, "amount": amount, "currency": currency},
                )
                return
            self._send(409, {"error": "idempotency key could not be resolved"})
        finally:
            conn.close()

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
        self._send(200, charge_payload(row))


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
