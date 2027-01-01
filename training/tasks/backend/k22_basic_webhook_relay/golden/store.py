"""Storage half of the golden relay: sqlite schema + row helpers."""
import os
import sqlite3
import time

DB_PATH = os.environ.get("RELAY_DB", "relay.db")
_conn = None


def init():
    global _conn
    _conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    _conn.row_factory = sqlite3.Row
    _conn.execute("CREATE TABLE IF NOT EXISTS deliveries("
                  "id INTEGER PRIMARY KEY AUTOINCREMENT,"
                  "event_id TEXT NOT NULL UNIQUE,"
                  "payload TEXT NOT NULL,"
                  "status TEXT NOT NULL,"
                  "attempts INTEGER NOT NULL DEFAULT 0,"
                  "last_error TEXT,"
                  "created_at INTEGER NOT NULL,"
                  "updated_at INTEGER NOT NULL)")
    _conn.commit()


def _now():
    return int(time.time())


def find_by_event(event_id):
    row = _conn.execute("SELECT * FROM deliveries WHERE event_id=?", (event_id,)).fetchone()
    return dict(row) if row else None


def record_new(event_id, payload):
    now = _now()
    cur = _conn.execute(
        "INSERT INTO deliveries(event_id,payload,status,attempts,created_at,updated_at)"
        " VALUES(?,?,?,?,?,?)",
        (event_id, payload, "pending", 0, now, now))
    _conn.commit()
    return cur.lastrowid


def mark(row_id, status, attempts, last_error=None):
    _conn.execute("UPDATE deliveries SET status=?, attempts=?, last_error=?, updated_at=? WHERE id=?",
                  (status, attempts, last_error, _now(), row_id))
    _conn.commit()


def pending_rows():
    rows = _conn.execute(
        "SELECT * FROM deliveries WHERE status='pending' ORDER BY id").fetchall()
    return [dict(r) for r in rows]


def list_deliveries(status=None):
    if status:
        rows = _conn.execute(
            "SELECT * FROM deliveries WHERE status=? ORDER BY id DESC", (status,)).fetchall()
    else:
        rows = _conn.execute("SELECT * FROM deliveries ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]
