"""Golden k06: strong ETag, 304 on If-None-Match, If-Match CAS updates with 428/412."""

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


def etag_for(version):
    return '"%d"' % version


def now_ms():
    return int(time.time() * 1000)


class Handler(BaseHTTPRequestHandler):
    db_path = "docs.db"

    def log_message(self, fmt, *args):
        return

    def _send(self, status, payload, headers=None):
        body = b"" if payload is None else json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if body:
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
        conn = connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT id, title, body, version FROM docs WHERE id = ?", (doc_id,)
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            self._send(404, {"error": "not found"})
            return
        etag = etag_for(row["version"])
        if self.headers.get("If-None-Match") == etag:
            self._send(304, None, {"ETag": etag})
            return
        self._send(
            200,
            {"id": row["id"], "title": row["title"], "body": row["body"], "version": row["version"]},
            {"ETag": etag},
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
                "INSERT INTO docs (title, body, version, updated_at) VALUES (?, ?, 1, ?)",
                (title, body, now_ms()),
            )
            conn.commit()
            doc_id = cur.lastrowid
        finally:
            conn.close()
        self._send(
            201,
            {"id": doc_id, "title": title, "body": body, "version": 1},
            {"ETag": etag_for(1)},
        )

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
        if_match = self.headers.get("If-Match")
        if if_match is None:
            self._send(428, {"error": "If-Match is required"})
            return
        conn = connect(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT version FROM docs WHERE id = ?", (doc_id,)).fetchone()
            if row is None:
                conn.commit()
                self._send(404, {"error": "not found"})
                return
            if if_match != etag_for(row["version"]):
                conn.commit()
                self._send(412, {"error": "precondition failed"})
                return
            cur = conn.execute(
                "UPDATE docs SET title = ?, body = ?, version = version + 1, updated_at = ? "
                "WHERE id = ? AND version = ?",
                (title, body, now_ms(), doc_id, row["version"]),
            )
            if cur.rowcount != 1:
                conn.rollback()
                self._send(412, {"error": "precondition failed"})
                return
            conn.commit()
            version = row["version"] + 1
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        self._send(
            200,
            {"id": doc_id, "title": title, "body": body, "version": version},
            {"ETag": etag_for(version)},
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
