"""Golden k03: token-derived identity, parameterised SQL, ownership on every query."""

import argparse
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse


def connect(db_path):
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 10000")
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

    def _json_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length == 0:
            self._send(400, {"error": "missing json body"})
            return None
        try:
            data = json.loads(self.rfile.read(length))
        except ValueError:
            self._send(400, {"error": "invalid json"})
            return None
        if not isinstance(data, dict):
            self._send(400, {"error": "json object expected"})
            return None
        return data

    def _caller(self, conn):
        header = self.headers.get("Authorization") or ""
        parts = header.split(None, 1)
        if len(parts) != 2 or parts[0].lower() != "bearer":
            return None
        token = parts[1].strip()
        if not token:
            return None
        return conn.execute(
            "SELECT id, username, api_key FROM users WHERE api_key = ?", (token,)
        ).fetchone()

    def _unauthorised(self):
        self._send(401, {"error": "authentication required"})

    def do_POST(self):
        path = urlparse(self.path).path
        conn = connect(self.db_path)
        try:
            if path == "/login":
                data = self._json_body()
                if data is None:
                    return
                username = data.get("username")
                password = data.get("password")
                if not isinstance(username, str) or not isinstance(password, str):
                    self._send(401, {"error": "invalid credentials"})
                    return
                row = conn.execute(
                    "SELECT id, username, api_key FROM users WHERE username = ? AND password = ?",
                    (username, password),
                ).fetchone()
                if row is None:
                    self._send(401, {"error": "invalid credentials"})
                    return
                self._send(200, {"token": row["api_key"], "username": row["username"]})
                return
            if path == "/notes":
                user = self._caller(conn)
                if user is None:
                    self._unauthorised()
                    return
                data = self._json_body()
                if data is None:
                    return
                body = data.get("body")
                if not isinstance(body, str) or not body.strip():
                    self._send(400, {"error": "body must be a non-empty string"})
                    return
                cursor = conn.execute(
                    "INSERT INTO notes (owner_id, body) VALUES (?, ?)", (user["id"], body)
                )
                conn.commit()
                self._send(201, {"id": cursor.lastrowid, "owner_id": user["id"], "body": body})
                return
            self._send(404, {"error": "not found"})
        finally:
            conn.close()

    def do_GET(self):
        path = urlparse(self.path).path
        conn = connect(self.db_path)
        try:
            if path == "/notes":
                user = self._caller(conn)
                if user is None:
                    self._unauthorised()
                    return
                rows = conn.execute(
                    "SELECT id, owner_id, body FROM notes WHERE owner_id = ? ORDER BY id", (user["id"],)
                ).fetchall()
                self._send(200, {"notes": [dict(row) for row in rows]})
                return
            if path.startswith("/notes/"):
                user = self._caller(conn)
                if user is None:
                    self._unauthorised()
                    return
                try:
                    note_id = int(path.rsplit("/", 1)[1])
                except ValueError:
                    self._send(400, {"error": "bad id"})
                    return
                row = conn.execute(
                    "SELECT id, owner_id, body FROM notes WHERE id = ? AND owner_id = ?",
                    (note_id, user["id"]),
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
        path = urlparse(self.path).path
        if not path.startswith("/notes/"):
            self._send(404, {"error": "not found"})
            return
        conn = connect(self.db_path)
        try:
            user = self._caller(conn)
            if user is None:
                self._unauthorised()
                return
            try:
                note_id = int(path.rsplit("/", 1)[1])
            except ValueError:
                self._send(400, {"error": "bad id"})
                return
            cursor = conn.execute(
                "DELETE FROM notes WHERE id = ? AND owner_id = ?", (note_id, user["id"])
            )
            conn.commit()
            if cursor.rowcount == 0:
                self._send(404, {"error": "not found"})
                return
            self._send(200, {"deleted": note_id})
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
