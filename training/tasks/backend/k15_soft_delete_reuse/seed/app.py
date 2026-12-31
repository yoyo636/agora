"""Starter account service: hard delete, UNIQUE(email) blocks reuse, no restore."""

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
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "email TEXT NOT NULL UNIQUE, "
            "display_name TEXT NOT NULL, "
            "created_at INTEGER NOT NULL, "
            "deleted_at INTEGER)"
        )
        conn.commit()
    finally:
        conn.close()


class Handler(BaseHTTPRequestHandler):
    db_path = "accounts.db"

    def log_message(self, fmt, *args):
        return

    def _send(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except ValueError:
            return {}

    def do_GET(self):
        path = urlparse(self.path).path
        conn = connect(self.db_path)
        try:
            if path == "/accounts":
                # BUG: no deleted_at filter (rows are hard-deleted today, but the schema is wrong).
                rows = conn.execute("SELECT id, email, display_name FROM accounts ORDER BY id").fetchall()
                self._send(200, {"accounts": [dict(row) for row in rows]})
                return
            parts = path.strip("/").split("/")
            if len(parts) == 2 and parts[0] == "accounts":
                try:
                    account_id = int(parts[1])
                except ValueError:
                    self._send(404, {"error": "not found"})
                    return
                row = conn.execute(
                    "SELECT id, email, display_name FROM accounts WHERE id = ?", (account_id,)
                ).fetchone()
                if row is None:
                    self._send(404, {"error": "not found"})
                    return
                self._send(200, dict(row))
                return
            self._send(404, {"error": "not found"})
        finally:
            conn.close()

    def do_POST(self):
        path = urlparse(self.path).path
        payload = self._body()
        if path == "/accounts":
            email = payload.get("email")
            display_name = payload.get("display_name")
            if not isinstance(email, str) or not email.strip() or not isinstance(display_name, str) or not display_name.strip():
                self._send(400, {"error": "email and display_name are required"})
                return
            conn = connect(self.db_path)
            try:
                cur = conn.execute(
                    "INSERT INTO accounts (email, display_name, created_at) VALUES (?, ?, 0)",
                    (email, display_name),
                )
                conn.commit()
                account_id = cur.lastrowid
            except sqlite3.IntegrityError:
                self._send(409, {"error": "email already exists"})
                return
            finally:
                conn.close()
            self._send(201, {"id": account_id, "email": email, "display_name": display_name})
            return
        parts = path.strip("/").split("/")
        if len(parts) == 3 and parts[0] == "accounts" and parts[2] == "restore":
            # BUG: restore is not implemented and hard-deleted rows are gone anyway.
            self._send(404, {"error": "not found"})
            return
        self._send(404, {"error": "not found"})

    def do_DELETE(self):
        parts = urlparse(self.path).path.strip("/").split("/")
        if len(parts) != 2 or parts[0] != "accounts":
            self._send(404, {"error": "not found"})
            return
        try:
            account_id = int(parts[1])
        except ValueError:
            self._send(404, {"error": "not found"})
            return
        conn = connect(self.db_path)
        try:
            # BUG: physical delete, so the audit row and the email history are lost.
            cur = conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
            conn.commit()
            if cur.rowcount != 1:
                self._send(404, {"error": "not found"})
                return
            self._send(200, {"ok": True, "id": account_id})
        finally:
            conn.close()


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
    parser.add_argument("--db", default="accounts.db")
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
