"""Oracle k01: drives the real server over HTTP, concurrently, then reads SQLite."""

import json
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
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


def free_port():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def request(port, method, path, payload=None, timeout=15):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        "http://127.0.0.1:%d%s" % (port, path),
        data=data,
        method=method,
        headers={"Content-Type": "application/json"},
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


def start_server(root, db_path):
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
            request(port, "GET", "/charges/0", timeout=1)
            return proc, port
        except (urllib.error.URLError, ConnectionError, OSError):
            time.sleep(0.05)
    proc.kill()
    tail = (proc.stderr.read() or proc.stdout.read() or "").strip().splitlines()[-3:]
    raise RuntimeError("server did not start: %s" % " | ".join(tail))


def main() -> None:
    root = workdir()
    checks = {}
    errors = []
    if not (root / "app.py").exists():
        emit(checks, ["app.py is missing"])

    scratch = Path(tempfile.mkdtemp(prefix="k01-oracle-"))
    db_path = scratch / "charges.db"
    proc = None
    try:
        proc, port = start_server(root, db_path)
        checks["port"] = port

        # 1. validation
        bad = []
        for payload in (
            {"idempotency_key": "bad1", "amount": 0, "currency": "CNY"},
            {"idempotency_key": "bad2", "amount": -5, "currency": "CNY"},
            {"idempotency_key": "bad3", "amount": "10", "currency": "CNY"},
            {"idempotency_key": "", "amount": 10, "currency": "CNY"},
            {"idempotency_key": "bad4", "amount": 10, "currency": ""},
            {"idempotency_key": "bad5", "amount": True, "currency": "CNY"},
        ):
            status, _ = request(port, "POST", "/charges", payload)
            if status != 400:
                bad.append((payload, status))
        checks["invalid_payloads_rejected"] = not bad
        if bad:
            errors.append("invalid payloads must return 400, got %s" % bad)

        # 2. first charge
        status, first = request(port, "POST", "/charges", {"idempotency_key": "k1", "amount": 100, "currency": "CNY"})
        checks["first_status"] = status
        if status != 201 or not isinstance(first.get("id"), int):
            errors.append("new charge must return 201 with integer id, got %s %s" % (status, first))
            emit(checks, errors)
        first_id = first["id"]

        # 3. sequential replay
        status, replay = request(port, "POST", "/charges", {"idempotency_key": "k1", "amount": 100, "currency": "CNY"})
        checks["replay"] = {"status": status, "same_id": replay.get("id") == first_id}
        if status != 200 or replay.get("id") != first_id:
            errors.append("replay must return 200 with the original id %s, got %s %s" % (first_id, status, replay))

        # 4. concurrent duplicates: exactly one creator, one row
        shared = {"idempotency_key": "k2", "amount": 55, "currency": "USD"}
        barrier = threading.Barrier(9)
        results = []
        lock = threading.Lock()

        def racer():
            barrier.wait()
            outcome = request(port, "POST", "/charges", shared)
            with lock:
                results.append(outcome)

        threads = [threading.Thread(target=racer) for _ in range(8)]
        for thread in threads:
            thread.start()
        barrier.wait()
        for thread in threads:
            thread.join(timeout=20)
        statuses = sorted(status for status, _ in results)
        ids = {body.get("id") for _, body in results}
        checks["concurrent_statuses"] = statuses
        checks["concurrent_ids"] = sorted(i for i in ids if i is not None)
        if len(results) != 8 or any(s not in (200, 201) for s in statuses):
            errors.append("concurrent duplicate POSTs must all return 200/201, got %s" % statuses)
        if statuses.count(201) != 1:
            errors.append("exactly one concurrent duplicate should create the charge (one 201), got %s" % statuses)
        if len(ids) != 1 or None in ids:
            errors.append("concurrent duplicates must all share one charge id, got ids %s" % checks["concurrent_ids"])

        # 5. conflict: same key, different payload
        for altered in (
            {"idempotency_key": "k1", "amount": 101, "currency": "CNY"},
            {"idempotency_key": "k1", "amount": 100, "currency": "EUR"},
        ):
            status, body = request(port, "POST", "/charges", altered)
            if status != 409:
                errors.append("reused key with different payload must return 409, got %s %s" % (status, body))

        # 6. a fresh key creates a fresh charge
        status, third = request(port, "POST", "/charges", {"idempotency_key": "k3", "amount": 100, "currency": "CNY"})
        checks["third_status"] = status
        if status != 201 or third.get("id") == first_id:
            errors.append("a new idempotency key must create a new charge, got %s %s" % (status, third))

        # 7. read-back
        status, fetched = request(port, "GET", "/charges/%d" % first_id)
        if status != 200 or fetched.get("amount") != 100 or fetched.get("currency") != "CNY" or fetched.get("idempotency_key") != "k1":
            errors.append("GET /charges/%d returned %s %s" % (first_id, status, fetched))
        status, _ = request(port, "GET", "/charges/999999")
        if status != 404:
            errors.append("GET missing charge must return 404, got %s" % status)

        # 8. database is the source of truth
        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        rows = conn.execute("SELECT idempotency_key, amount, currency FROM charges ORDER BY id").fetchall()
        conn.close()
        duplicates = {}
        for row in rows:
            duplicates[row["idempotency_key"]] = duplicates.get(row["idempotency_key"], 0) + 1
        checks["db_rows"] = len(rows)
        checks["db_keys"] = duplicates
        if len(rows) != 3:
            errors.append("database must hold exactly 3 rows (k1, k2, k3), found %d" % len(rows))
        if any(count != 1 for count in duplicates.values()):
            errors.append("duplicate rows exist for an idempotency key: %s" % duplicates)
        k2 = next((row for row in rows if row["idempotency_key"] == "k2"), None)
        if k2 is None or k2["amount"] != 55 or k2["currency"] != "USD":
            errors.append("stored k2 row is wrong: %s" % (dict(k2) if k2 is not None else None))

        emit(checks, errors)
    except Exception as exc:
        errors.append("%s: %s" % (type(exc).__name__, exc))
        emit(checks, errors)
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        for item in scratch.glob("*"):
            item.unlink()
        scratch.rmdir()


main()
