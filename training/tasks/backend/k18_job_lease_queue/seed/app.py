"""Starter job queue: non-atomic claim, leases never expire, ack ignores the holder, no index."""

import argparse
import json
import sqlite3
import time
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
            "CREATE TABLE IF NOT EXISTS jobs ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "name TEXT NOT NULL, "
            "state TEXT NOT NULL DEFAULT 'pending', "
            "attempts INTEGER NOT NULL DEFAULT 0, "
            "worker TEXT, "
            "lease_until INTEGER, "
            "created_at INTEGER NOT NULL)"
        )
        conn.commit()
    finally:
        conn.close()


def now_ms():
    return int(time.time() * 1000)


class Handler(BaseHTTPRequestHandler):
    db_path = "jobs.db"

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
        if parsed.path != "/jobs/stats":
            self._send(404, {"error": "not found"})
            return
        conn = connect(self.db_path)
        try:
            stats = {"pending": 0, "claimed": 0, "done": 0, "dead": 0}
            for row in conn.execute("SELECT state, COUNT(*) AS n FROM jobs GROUP BY state").fetchall():
                stats[row["state"]] = row["n"]
        finally:
            conn.close()
        self._send(200, stats)

    def do_POST(self):
        parsed = urlparse(self.path)
        payload = self._body()
        if parsed.path == "/jobs":
            name = payload.get("name") or ""
            if not isinstance(name, str) or not name.strip():
                self._send(400, {"error": "name is required"})
                return
            conn = connect(self.db_path)
            try:
                cur = conn.execute(
                    "INSERT INTO jobs (name, created_at) VALUES (?, ?)",
                    (name, now_ms()),
                )
                conn.commit()
                job_id = cur.lastrowid
            finally:
                conn.close()
            self._send(201, {"id": job_id, "state": "pending"})
            return

        if parsed.path == "/jobs/claim":
            worker = payload.get("worker") or ""
            lease_ms = payload.get("lease_ms")
            if not isinstance(worker, str) or not worker.strip() or not isinstance(lease_ms, int):
                self._send(400, {"error": "worker and lease_ms are required"})
                return
            conn = connect(self.db_path)
            try:
                # BUG: check and update are separate statements without a transaction,
                # so two workers can select the same pending row.
                row = conn.execute(
                    "SELECT id, name, attempts FROM jobs WHERE state = 'pending' ORDER BY id LIMIT 1"
                ).fetchone()
                if row is None:
                    self._send(200, {"job": None})
                    return
                conn.execute(
                    "UPDATE jobs SET state = 'claimed', worker = ?, attempts = attempts + 1, lease_until = ? WHERE id = ?",
                    (worker, now_ms() + lease_ms, row["id"]),
                )
                conn.commit()
                job = {"id": row["id"], "name": row["name"], "attempts": row["attempts"] + 1}
            finally:
                conn.close()
            self._send(200, {"job": job})
            return

        parts = parsed.path.strip("/").split("/")
        if len(parts) == 3 and parts[0] == "jobs" and parts[2] in ("ack", "fail"):
            try:
                job_id = int(parts[1])
            except ValueError:
                self._send(404, {"error": "not found"})
                return
            conn = connect(self.db_path)
            try:
                row = conn.execute("SELECT id FROM jobs WHERE id = ?", (job_id,)).fetchone()
                if row is None:
                    self._send(404, {"error": "not found"})
                    return
                if parts[2] == "ack":
                    conn.execute("UPDATE jobs SET state = 'done' WHERE id = ?", (job_id,))
                    conn.commit()
                    self._send(200, {"ok": True, "state": "done"})
                else:
                    conn.execute("UPDATE jobs SET state = 'dead' WHERE id = ?", (job_id,))
                    conn.commit()
                    self._send(200, {"ok": True, "state": "dead"})
            finally:
                conn.close()
            return

        self._send(404, {"error": "not found"})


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
    parser.add_argument("--db", default="jobs.db")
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
