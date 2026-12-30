"""Golden k04: keyset cursor over (created_at, id) with one joined query per page."""

import argparse
import base64
import binascii
import json
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

BASE_SELECT = (
    "SELECT i.id AS id, i.title AS title, i.created_at AS created_at, u.name AS owner "
    "FROM items i JOIN users u ON u.id = i.owner_id "
)
ORDER = " ORDER BY i.created_at DESC, i.id DESC LIMIT ?"


def connect(db_path):
    conn = sqlite3.connect(db_path, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


def init_db(db_path):
    conn = connect(db_path)
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS users ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "name TEXT NOT NULL UNIQUE)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS items ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "owner_id INTEGER NOT NULL, "
            "title TEXT NOT NULL, "
            "created_at INTEGER NOT NULL)"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS ix_items_created_id ON items(created_at, id)")
        conn.commit()
    finally:
        conn.close()


def encode_cursor(created_at, item_id):
    raw = json.dumps([created_at, item_id], separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_cursor(token):
    try:
        padded = token + "=" * (-len(token) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
    except (ValueError, binascii.Error, UnicodeEncodeError):
        return None
    if not isinstance(payload, list) or len(payload) != 2:
        return None
    created_at, item_id = payload
    for value in (created_at, item_id):
        if isinstance(value, bool) or not isinstance(value, int):
            return None
    return created_at, item_id


class Handler(BaseHTTPRequestHandler):
    db_path = "items.db"

    def log_message(self, fmt, *args):
        return

    def _send(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _page(self, query):
        raw_limit = (query.get("limit") or ["10"])[0]
        try:
            limit = int(raw_limit)
        except ValueError:
            return None, "limit must be an integer"
        if not 1 <= limit <= 50:
            return None, "limit must be between 1 and 50"
        raw_cursor = query.get("cursor")
        cursor = None
        if raw_cursor is not None:
            cursor = decode_cursor(raw_cursor[0])
            if cursor is None:
                return None, "malformed cursor"
        conn = connect(self.db_path)
        try:
            if cursor is None:
                rows = conn.execute(BASE_SELECT + ORDER, (limit + 1,)).fetchall()
            else:
                created_at, item_id = cursor
                sql = (
                    BASE_SELECT
                    + " WHERE (i.created_at < ? OR (i.created_at = ? AND i.id < ?))"
                    + ORDER
                )
                rows = conn.execute(sql, (created_at, created_at, item_id, limit + 1)).fetchall()
        finally:
            conn.close()
        has_more = len(rows) > limit
        page = rows[:limit]
        next_cursor = None
        if has_more and page:
            next_cursor = encode_cursor(page[-1]["created_at"], page[-1]["id"])
        return {
            "items": [
                {
                    "id": row["id"],
                    "owner": row["owner"],
                    "title": row["title"],
                    "created_at": row["created_at"],
                }
                for row in page
            ],
            "next_cursor": next_cursor,
        }, ""

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path != "/items":
            self._send(404, {"error": "not found"})
            return
        payload, error = self._page(parse_qs(parsed.query, keep_blank_values=True))
        if payload is None:
            self._send(400, {"error": error})
            return
        self._send(200, payload)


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
    parser.add_argument("--db", default="items.db")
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
