"""Starter notes service: string-built SQL, no tokens, no ownership checks."""

import argparse
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


def connect(db_path):
    conn = sqlite3.connect(db_path, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path):
    conn = connect(db_path)
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS users ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "username TEXT NOT NULL UNIQUE, "
            "password TEXT NOT NULL, "
            "api_key TEXT NOT NULL UNIQUE)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS notes ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "owner_id INTEGER NOT NULL, "
            "body TEXT NOT NULL)"
        )
        conn.commit()
    finally:
        conn.close()


class Handler(BaseHTTPRequestHandler):
    db_path = "notes.db"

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
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        try:
            data = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            self._send(400, {"error": "invalid json"})
            return
        conn = connect(self.db_path)
        try:
            if parsed.path == "/login":
                username = str(data.get("username", ""))
                password = str(data.get("password", ""))
                query = "SELECT id, username, api_key FROM users WHERE username = '%s' AND password = '%s'" % (
                    username,
                    password,
                )
                row = conn.execute(query).fetchone()
                if row is None:
                    self._send(401, {"error": "invalid credentials"})
                    return
                self._send(200, {"token": row["api_key"], "username": row["username"]})
                return
            if parsed.path == "/notes":
                user = (parse_qs(parsed.query).get("user") or [""])[0]
                owner = conn.execute(
                    "SELECT id FROM users WHERE username = '%s'" % user
                ).fetchone()
                if owner is None:
                    self._send(404, {"error": "unknown user"})
                    return
                cursor = conn.execute(
                    "INSERT INTO notes (owner_id, body) VALUES (?, ?)",
                    (owner["id"], data.get("body")),
                )
                conn.commit()
                self._send(201, {"id": cursor.lastrowid, "owner_id": owner["id"], "body": data.get("body")})
                return
            self._send(404, {"error": "not found"})
        finally:
            conn.close()

    def do_GET(self):
        parsed = urlparse(self.path)
        conn = connect(self.db_path)
        try:
            if parsed.path == "/notes":
                user = (parse_qs(parsed.query).get("user") or [""])[0]
                rows = conn.execute(
                    "SELECT id, owner_id, body FROM notes WHERE owner_id = "
                    "(SELECT id FROM users WHERE username = '%s') ORDER BY id" % user
                ).fetchall()
                self._send(200, {"notes": [dict(row) for row in rows]})
                return
            if parsed.path.startswith("/notes/"):
                try:
                    note_id = int(parsed.path.rsplit("/", 1)[1])
                except ValueError:
                    self._send(400, {"error": "bad id"})
                    return
                row = conn.execute(
                    "SELECT id, owner_id, body FROM notes WHERE id = ?", (note_id,)
                ).fetchone()
                if row is None:
                    self._send(404, {"error": "not found"})
                    return
                self._send(200, dict(row))
                return
            self._send(404, {"error": "not found"})
        finally:
            conn.close()

    def do_DELETE(self):
        parsed = urlparse(self.path)
        if not parsed.path.startswith("/notes/"):
            self._send(404, {"error": "not found"})
            return
        try:
            note_id = int(parsed.path.rsplit("/", 1)[1])
        except ValueError:
            self._send(400, {"error": "bad id"})
            return
        conn = connect(self.db_path)
        try:
            conn.execute("DELETE FROM notes WHERE id = ?", (note_id,))
            conn.commit()
        finally:
            conn.close()
        self._send(204, {})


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
    parser.add_argument("--db", default="notes.db")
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
