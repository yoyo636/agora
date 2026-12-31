"""Golden k07: soft delete, partial unique index on active emails, restore with conflict detection."""

import argparse
import json
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse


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
            "CREATE TABLE IF NOT EXISTS accounts ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "email TEXT NOT NULL, "
            "display_name TEXT NOT NULL, "
            "created_at INTEGER NOT NULL, "
            "deleted_at INTEGER)"
        )
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS ix_accounts_email_active "
            "ON accounts(email) WHERE deleted_at IS NULL"
        )
        conn.commit()
    finally:
        conn.close()


def now_ms():
    return int(time.time() * 1000)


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
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except ValueError:
            return {}
        return payload if isinstance(payload, dict) else {}

    def _account_id(self, path, extra=0):
        parts = path.strip("/").split("/")
        if len(parts) != 2 + extra or parts[0] != "accounts":
            return None
        try:
            return int(parts[1])
        except ValueError:
            return None

    def do_GET(self):
        path = urlparse(self.path).path
        conn = connect(self.db_path)
        try:
            if path == "/accounts":
                rows = conn.execute(
                    "SELECT id, email, display_name FROM accounts WHERE deleted_at IS NULL ORDER BY id"
                ).fetchall()
                self._send(200, {"accounts": [dict(row) for row in rows]})
                return
            account_id = self._account_id(path)
            if account_id is None:
                self._send(404, {"error": "not found"})
                return
            row = conn.execute(
                "SELECT id, email, display_name FROM accounts WHERE id = ? AND deleted_at IS NULL",
                (account_id,),
            ).fetchone()
            if row is None:
                self._send(404, {"error": "not found"})
                return
            self._send(200, dict(row))
        finally:
            conn.close()

    def do_POST(self):
        path = urlparse(self.path).path
        payload = self._body()
        if path == "/accounts":
            email = payload.get("email")
            display_name = payload.get("display_name")
            if (
                not isinstance(email, str)
                or not email.strip()
                or not isinstance(display_name, str)
                or not display_name.strip()
            ):
                self._send(400, {"error": "email and display_name are required"})
                return
            conn = connect(self.db_path)
            try:
                cur = conn.execute(
                    "INSERT INTO accounts (email, display_name, created_at) VALUES (?, ?, ?)",
                    (email, display_name, now_ms()),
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
            try:
                account_id = int(parts[1])
            except ValueError:
                self._send(404, {"error": "not found"})
                return
            conn = connect(self.db_path)
            try:
                conn.execute("BEGIN IMMEDIATE")
                row = conn.execute(
                    "SELECT id, email, display_name, deleted_at FROM accounts WHERE id = ?",
                    (account_id,),
                ).fetchone()
                if row is None or row["deleted_at"] is None:
                    conn.rollback()
                    self._send(404, {"error": "not found"})
                    return
                try:
                    conn.execute("UPDATE accounts SET deleted_at = NULL WHERE id = ?", (account_id,))
                    conn.commit()
                except sqlite3.IntegrityError:
                    conn.rollback()
                    self._send(409, {"error": "email is held by another active account"})
                    return
                result = {"id": row["id"], "email": row["email"], "display_name": row["display_name"]}
            finally:
                conn.close()
            self._send(200, result)
            return

        self._send(404, {"error": "not found"})

    def do_DELETE(self):
        path = urlparse(self.path).path
        account_id = self._account_id(path)
        if account_id is None:
            self._send(404, {"error": "not found"})
            return
        conn = connect(self.db_path)
        try:
            cur = conn.execute(
                "UPDATE accounts SET deleted_at = ? WHERE id = ? AND deleted_at IS NULL",
                (now_ms(), account_id),
            )
            conn.commit()
            if cur.rowcount != 1:
                self._send(404, {"error": "not found"})
                return
        finally:
            conn.close()
        self._send(200, {"ok": True, "id": account_id})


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
