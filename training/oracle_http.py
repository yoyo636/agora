"""Shared helpers for backend oracles: start the real server, speak HTTP, read SQLite."""

import json
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


def workdir() -> Path:
    tail = sys.argv[1:]
    if not tail:
        raise SystemExit("usage: oracle.py <workdir>")
    return Path(tail[0]).resolve()


def emit(checks, errors):
    print("ORACLE_RESULT " + json.dumps({"ok": not errors, "checks": checks, "errors": errors}))
    sys.exit(0 if not errors else 1)


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def request(port, method, path, payload=None, timeout=15, headers=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    merged = {"Content-Type": "application/json"}
    if headers:
        merged.update(headers)
    req = urllib.request.Request(
        "http://127.0.0.1:%d%s" % (port, path),
        data=data,
        method=method,
        headers=merged,
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
            return response.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            body = json.loads(raw) if raw else {}
        except ValueError:
            body = {"raw": raw}
        return exc.code, body


def start_server(root: Path, db_path: Path, ready_path: str = "/"):
    port = free_port()
    proc = subprocess.Popen(
        [sys.executable, "app.py", "--port", str(port), "--db", str(db_path)],
        cwd=str(root),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    deadline = time.time() + 10.0
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        try:
            request(port, "GET", ready_path, timeout=1)
            return proc, port
        except (urllib.error.URLError, ConnectionError, OSError):
            time.sleep(0.05)
    proc.kill()
    tail = ((proc.stderr.read() if proc.stderr else "") or "").strip().splitlines()[-3:]
    raise RuntimeError("server did not start: %s" % " | ".join(tail))


def stop_server(proc):
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()


def db_query(db_path: Path, sql: str, params=()):
    conn = sqlite3.connect(str(db_path), timeout=15.0)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def db_execute(db_path: Path, sql: str, params=()):
    conn = sqlite3.connect(str(db_path), timeout=15.0)
    try:
        conn.execute(sql, params)
        conn.commit()
    finally:
        conn.close()
