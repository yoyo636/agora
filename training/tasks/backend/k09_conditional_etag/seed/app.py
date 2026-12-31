"""Starter document service: no ETag, no conditional GET/PUT, read-then-write version bump."""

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
            "CREATE TABLE IF NOT EXISTS docs ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "title TEXT NOT NULL, "
            "body TEXT NOT NULL, "
            "version INTEGER NOT NULL, "
            "updated_at INTEGER NOT NULL)"
        )
        conn.commit()
    finally:
        conn.close()


class Handler(BaseHTTPRequestHandler):
    db_path = "docs.db"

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

    def _doc(self, doc_id):
        conn = connect(self.db_path)
        try:
            return conn.execute("SELECT id, title, body, version FROM docs WHERE id = ?", (doc_id,)).fetchone()
        finally:
            conn.close()

    def do_GET(self):
        parts = urlparse(self.path).path.strip("/").split("/")
        if len(parts) != 2 or parts[0] != "docs":
            self._send(404, {"error": "not found"})
            return
        try:
            doc_id = int(parts[1])
        except ValueError:
            self._send(404, {"error": "not found"})
            return
        row = self._doc(doc_id)
        if row is None:
            self._send(404, {"error": "not found"})
            return
        # BUG: ignores If-None-Match and sends no ETag.
        self._send(
            200,
            {"id": row["id"], "title": row["title"], "body": row["body"], "version": row["version"]},
        )

    def do_POST(self):
        if urlparse(self.path).path != "/docs":
            self._send(404, {"error": "not found"})
            return
        payload = self._body()
        title = payload.get("title")
        body = payload.get("body")
        if not isinstance(title, str) or not isinstance(body, str):
            self._send(400, {"error": "title and body must be strings"})
            return
        conn = connect(self.db_path)
        try:
            cur = conn.execute(
                "INSERT INTO docs (title, body, version, updated_at) VALUES (?, ?, 1, 0)",
                (title, body),
            )
            conn.commit()
            doc_id = cur.lastrowid
        finally:
            conn.close()
        self._send(201, {"id": doc_id, "title": title, "body": body, "version": 1})

    def do_PUT(self):
        parts = urlparse(self.path).path.strip("/").split("/")
        if len(parts) != 2 or parts[0] != "docs":
            self._send(404, {"error": "not found"})
            return
        try:
            doc_id = int(parts[1])
        except ValueError:
            self._send(404, {"error": "not found"})
            return
        payload = self._body()
        title = payload.get("title")
        body = payload.get("body")
        if not isinstance(title, str) or not isinstance(body, str):
            self._send(400, {"error": "title and body must be strings"})
            return
        conn = connect(self.db_path)
        try:
            row = conn.execute("SELECT version FROM docs WHERE id = ?", (doc_id,)).fetchone()
            if row is None:
                self._send(404, {"error": "not found"})
                return
            # BUG: ignores If-Match, and bumps version from a stale Python read.
            version = row["version"] + 1
            conn.execute(
                "UPDATE docs SET title = ?, body = ?, version = ?, updated_at = 0 WHERE id = ?",
                (title, body, version, doc_id),
            )
            conn.commit()
        finally:
            conn.close()
        self._send(200, {"id": doc_id, "title": title, "body": body, "version": version})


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
    parser.add_argument("--db", default="docs.db")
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
