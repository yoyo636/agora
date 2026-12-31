"""Golden k05: BEGIN IMMEDIATE claim with lease expiry, holder-checked ack/fail, index."""

import argparse
import json
import sqlite3
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

MAX_ATTEMPTS = 3
MAX_LEASE_MS = 600000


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
            "CREATE TABLE IF NOT EXISTS jobs ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "name TEXT NOT NULL, "
            "state TEXT NOT NULL DEFAULT 'pending', "
            "attempts INTEGER NOT NULL DEFAULT 0, "
            "worker TEXT, "
            "lease_until INTEGER, "
            "created_at INTEGER NOT NULL)"
        )
        conn.execute("CREATE INDEX IF NOT EXISTS ix_jobs_state_lease ON jobs(state, lease_until)")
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
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except ValueError:
            return {}
        return payload if isinstance(payload, dict) else {}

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

    def _claim(self, payload):
        worker = payload.get("worker")
        lease_ms = payload.get("lease_ms")
        if not isinstance(worker, str) or not worker.strip():
            return None, "worker is required"
        if isinstance(lease_ms, bool) or not isinstance(lease_ms, int) or not 1 <= lease_ms <= MAX_LEASE_MS:
            return None, "lease_ms must be between 1 and %d" % MAX_LEASE_MS
        conn = connect(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            now = now_ms()
            row = conn.execute(
                "SELECT id, name, attempts FROM jobs "
                "WHERE state = 'claimed' AND lease_until IS NOT NULL AND lease_until <= ? "
                "ORDER BY lease_until, id LIMIT 1",
                (now,),
            ).fetchone()
            if row is None:
                row = conn.execute(
                    "SELECT id, name, attempts FROM jobs WHERE state = 'pending' ORDER BY id LIMIT 1"
                ).fetchone()
            if row is None:
                conn.commit()
                return {"job": None}, ""
            conn.execute(
                "UPDATE jobs SET state = 'claimed', worker = ?, attempts = attempts + 1, lease_until = ? WHERE id = ?",
                (worker, now + lease_ms, row["id"]),
            )
            conn.commit()
            return {"job": {"id": row["id"], "name": row["name"], "attempts": row["attempts"] + 1}}, ""
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _transition(self, job_id, payload, action):
        worker = payload.get("worker")
        if not isinstance(worker, str) or not worker.strip():
            return 400, {"error": "worker is required"}
        conn = connect(self.db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT id, state, attempts, worker, lease_until FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
            if row is None:
                conn.commit()
                return 404, {"error": "not found"}
            now = now_ms()
            held = (
                row["state"] == "claimed"
                and row["worker"] == worker
                and row["lease_until"] is not None
                and row["lease_until"] > now
            )
            if not held:
                conn.commit()
                return 409, {"error": "lease not held by worker"}
            if action == "ack":
                conn.execute("UPDATE jobs SET state = 'done', lease_until = NULL WHERE id = ?", (job_id,))
                conn.commit()
                return 200, {"ok": True, "state": "done"}
            state = "dead" if row["attempts"] >= MAX_ATTEMPTS else "pending"
            conn.execute(
                "UPDATE jobs SET state = ?, worker = NULL, lease_until = NULL WHERE id = ?",
                (state, job_id),
            )
            conn.commit()
            return 200, {"ok": True, "state": state}
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def do_POST(self):
        parsed = urlparse(self.path)
        payload = self._body()
        if parsed.path == "/jobs":
            name = payload.get("name")
            if not isinstance(name, str) or not name.strip():
                self._send(400, {"error": "name is required"})
                return
            conn = connect(self.db_path)
            try:
                cur = conn.execute("INSERT INTO jobs (name, created_at) VALUES (?, ?)", (name, now_ms()))
                conn.commit()
                job_id = cur.lastrowid
            finally:
                conn.close()
            self._send(201, {"id": job_id, "state": "pending"})
            return

        if parsed.path == "/jobs/claim":
            result, error = self._claim(payload)
            if result is None:
                self._send(400, {"error": error})
                return
            self._send(200, result)
            return

        parts = parsed.path.strip("/").split("/")
        if len(parts) == 3 and parts[0] == "jobs" and parts[2] in ("ack", "fail"):
            try:
                job_id = int(parts[1])
            except ValueError:
                self._send(404, {"error": "not found"})
                return
            status, body = self._transition(job_id, payload, parts[2])
            self._send(status, body)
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
