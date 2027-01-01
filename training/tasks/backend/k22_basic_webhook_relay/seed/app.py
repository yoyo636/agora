"""Starter: accepts webhooks, never verifies, never relays. Fails the oracle."""
import json
import sqlite3
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

DB = None


def init_db(path):
    global DB
    DB = sqlite3.connect(path)


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n)
        try:
            body = json.loads(raw)
        except Exception:
            return self._send(400, {"error": "bad_json"})
        event_id = body.get("event_id")
        if not event_id:
            return self._send(400, {"error": "bad_request"})
        DB.execute(
            "INSERT OR IGNORE INTO deliveries(event_id, payload, status, attempts, created_at, updated_at)"
            " VALUES(?,?,?,?,?,?)",
            (event_id, json.dumps(body.get("data") or {}), "delivered", 1, int(time.time()), int(time.time())),
        )
        DB.commit()
        self._send(200, {"status": "accepted"})

    def do_GET(self):
        rows = DB.execute("SELECT * FROM deliveries ORDER BY id DESC").fetchall()
        self._send(200, {"deliveries": [
            {"id": r[0], "event_id": r[1], "status": r[2], "attempts": r[3]} for r in rows
        ]})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    port = 8080
    dbfile = "relay.db"
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == "--port":
            port = int(args[i + 1])
        if a == "--db":
            dbfile = args[i + 1]
    conn = sqlite3.connect(dbfile)
    conn.execute("CREATE TABLE IF NOT EXISTS deliveries(id INTEGER PRIMARY KEY AUTOINCREMENT,"
                 " event_id TEXT NOT NULL UNIQUE, payload TEXT NOT NULL, status TEXT NOT NULL,"
                 " attempts INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL,"
                 " updated_at INTEGER NOT NULL)")
    conn.commit()
    conn.close()
    init_db(dbfile)
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
