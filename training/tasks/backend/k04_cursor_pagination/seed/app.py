"""Starter item service: OFFSET paging, N+1 owner lookups, no cursor, no index."""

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
            "name TEXT NOT NULL UNIQUE)"
        )
        conn.execute(
            "CREATE TABLE IF NOT EXISTS items ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "owner_id INTEGER NOT NULL, "
            "title TEXT NOT NULL, "
            "created_at INTEGER NOT NULL)"
        )
        conn.commit()
    finally:
        conn.close()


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

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path != "/items":
            self._send(404, {"error": "not found"})
            return
        query = parse_qs(parsed.query)
        try:
            limit = int((query.get("limit") or ["10"])[0])
            offset = int((query.get("offset") or ["0"])[0])
        except ValueError:
            self._send(400, {"error": "bad number"})
            return
        conn = connect(self.db_path)
        try:
            rows = conn.execute(
                "SELECT id, owner_id, title, created_at FROM items ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
            items = []
            for row in rows:
                owner = conn.execute("SELECT name FROM users WHERE id = ?", (row["owner_id"],)).fetchone()
                items.append(
                    {
                        "id": row["id"],
                        "owner": owner["name"] if owner else "",
                        "title": row["title"],
                        "created_at": row["created_at"],
                    }
                )
        finally:
            conn.close()
        self._send(200, {"items": items, "next_cursor": None})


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
