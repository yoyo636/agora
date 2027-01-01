"""Starter notes service: single file, no auth, offset pagination, no migrations."""

import argparse
import json
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs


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
            "email TEXT NOT NULL UNIQUE, "
            "password TEXT NOT NULL, "
            "created_at INTEGER NOT NULL)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS notes ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "user_id INTEGER NOT NULL, "
            "title TEXT NOT NULL, "
            "created_at INTEGER NOT NULL)"
        )
        conn.commit()
    finally:
        conn.close()


def now_ms():
    return int(time.time() * 1000)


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

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except ValueError:
            return {}

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/":
            return self._send(200, {"service": "notes"})
        if parsed.path == "/notes":
            conn = connect(self.db_path)
            try:
                query = parse_qs(parsed.query)
                try:
                    page = max(1, int(query.get("page", ["1"])[0]))
                except ValueError:
                    return self._send(400, {"error": "bad page"})
                rows = conn.execute(
                    "SELECT id, title, created_at FROM notes ORDER BY (created_at, id) LIMIT 20 OFFSET ?",
                    ((page - 1) * 20,),
                ).fetchall()
                return self._send(200, {"notes": [dict(r) for r in rows], "page": page})
            finally:
                conn.close()
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        body = self._body()
        if parsed.path == "/users":
            email = body.get("email") or ""
            password = body.get("password") or ""
            if "@" not in email or len(password) < 6:
                return self._send(400, {"error": "bad request"})
            conn = connect(self.db_path)
            try:
                try:
                    cur = conn.execute(
                        "INSERT INTO users (email, password, created_at) VALUES (?, ?, ?)",
                        (email, password, now_ms()),
                    )
                    conn.commit()
                except sqlite3.IntegrityError:
                    return self._send(409, {"error": "duplicate"})
            finally:
                conn.close()
            return self._send(201, {"id": cur.lastrowid, "email": email})
        if parsed.path == "/notes":
            title = body.get("title") or ""
            if not title:
                return self._send(400, {"error": "bad request"})
            conn = connect(self.db_path)
            try:
                cur = conn.execute(
                    "INSERT INTO notes (user_id, title, created_at) VALUES (1, ?, ?)",
                    (title, now_ms()),
                )
                conn.commit()
            finally:
                conn.close()
            return self._send(201, {"id": cur.lastrowid, "user_id": 1, "title": title, "created_at": now_ms()})
        return self._send(404, {"error": "not found"})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--db", default="notes.db")
    args = parser.parse_args()
    init_db(args.db)
    Handler.db_path = args.db
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.serve_forever()


if __name__ == "__main__":
    main()
