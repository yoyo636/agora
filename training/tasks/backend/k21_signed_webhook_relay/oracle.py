"""Oracle k21: HMAC signature + stale rejection, replay protection, downstream relay
with retries (attempts/failed), persistence and retry-resume across restarts.

The oracle runs its own downstream server with switchable behaviour:
  * "fail2": the first two POSTs answer 500, everything after 200 (tests retry)
  * "hang": accept and never respond within the test window (tests resume)
  * "ok": every POST answers 200
"""

import ast
import hashlib
import hmac
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import oracle_http as oh  # noqa: E402

SECRET = b"arena-webhook-secret"


class Downstream(BaseHTTPRequestHandler):
    mode = "fail2"          # shared class state, switched by the oracle
    calls = 0
    lock = threading.Lock()

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n)
        with Downstream.lock:
            Downstream.calls += 1
            idx = Downstream.calls
            mode = Downstream.mode
        if mode == "hang":
            time.sleep(30)
            return
        if mode == "fail2" and idx <= 2:
            body = b'{"error":"boom"}'
            self.send_response(500)
        else:
            body = b'{"ok":true}'
            self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def start_downstream():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Downstream)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def signed_body(event_id, data):
    raw = json.dumps({"event_id": event_id, "data": data, "ts": int(time.time())}).encode()
    sig = hmac.new(SECRET, raw, hashlib.sha256).hexdigest()
    return raw, sig


def post_raw(port, path, raw, sig):
    req = urllib.request.Request(
        "http://127.0.0.1:%d%s" % (port, path), data=raw, method="POST",
        headers={"Content-Type": "application/json", "X-Signature": sig})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, (json.loads(resp.read().decode() or "{}"))
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, json.loads(raw or "{}")
        except ValueError:
            return e.code, {"raw": raw}


def wait_ready(port, deadline_s=12):
    deadline = time.time() + deadline_s
    while time.time() < deadline:
        try:
            status, _ = oh.request(port, "GET", "/deliveries", timeout=2)
            if status == 200:
                return True
        except (urllib.error.URLError, ConnectionError, OSError):
            pass
        time.sleep(0.1)
    return False


def start_app(root, db_path, downstream_port):
    port = oh.free_port()
    env = dict(os.environ)
    env["DOWNSTREAM_URL"] = "http://127.0.0.1:%d/hook" % downstream_port
    env.pop("WEBHOOK_SECRET", None)  # exercise the documented default
    proc = subprocess.Popen(
        [sys.executable, "app.py", "--port", str(port), "--db", str(db_path)],
        cwd=str(root), stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, env=env)
    if not wait_ready(port):
        proc.kill()
        tail = ((proc.stderr.read() if proc.stderr else "") or "").strip().splitlines()[-3:]
        raise RuntimeError("app did not start: %s" % " | ".join(tail))
    return proc, port


def wait_status(db_path, event_id, want, timeout_s, attempts_range=None):
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        rows = oh.db_query(db_path, "SELECT * FROM deliveries WHERE event_id=?", (event_id,))
        if rows:
            row = rows[0]
            if row["status"] == want and (attempts_range is None or row["attempts"] in attempts_range):
                return row
        time.sleep(0.15)
    return None


def main() -> None:
    root = oh.workdir()
    checks = {}
    errors = []
    if not (root / "app.py").exists():
        oh.emit(checks, ["app.py is missing"])

    # 1. multi-file split
    py_files = sorted(p.name for p in root.glob("*.py"))
    checks["py_files"] = py_files
    if len(py_files) < 2:
        errors.append("the implementation must be split across at least two .py files")
    else:
        tree = ast.parse((root / "app.py").read_text())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                imported.add(node.module.split(".")[0])
        local_imports = [n for n in imported if (root / (n + ".py")).exists()]
        checks["local_imports"] = local_imports
        if not local_imports:
            errors.append("app.py must import at least one module that lives next to it")

    import tempfile

    scratch = Path(tempfile.mkdtemp(prefix="k21-oracle-"))
    db_path = scratch / "relay.db"
    if db_path.exists():
        db_path.unlink()

    srv, dport = start_downstream()
    proc = None
    try:
        # 2. signature + stale rejection
        Downstream.mode = "fail2"
        proc, port = start_app(root, db_path, dport)
        raw, _sig = signed_body("e1", {"n": 1})
        status, body = post_raw(port, "/webhook", raw, "deadbeef")
        checks["bad_signature"] = status
        if status != 403:
            errors.append("bad signature must be 403, got %s" % status)
        old_raw = json.dumps({"event_id": "e-old", "data": {}, "ts": int(time.time()) - 3600}).encode()
        old_sig = hmac.new(SECRET, old_raw, hashlib.sha256).hexdigest()
        status, body = post_raw(port, "/webhook", old_raw, old_sig)
        checks["stale_ts"] = status
        if status != 400:
            errors.append("stale ts must be 400, got %s" % status)

        # 3. relay with retries: downstream fails twice then succeeds
        raw, sig = signed_body("e1", {"n": 1})
        status, body = post_raw(port, "/webhook", raw, sig)
        checks["accepted"] = status
        if not (200 <= status < 300):
            errors.append("valid webhook must return 2xx, got %s" % status)
        row = wait_status(db_path, "e1", "delivered", 25, attempts_range=(3,))
        if row is None:
            rows = oh.db_query(db_path, "SELECT * FROM deliveries WHERE event_id='e1'")
            errors.append("e1 must reach status delivered with attempts=3, got %s" %
                          (rows[0] if rows else "missing"))
        else:
            checks["e1_attempts"] = row["attempts"]
        calls_after_e1 = Downstream.calls
        if calls_after_e1 < 3:
            errors.append("downstream must see >=3 calls for e1, got %d" % calls_after_e1)

        # 4. replay protection
        status, body = post_raw(port, "/webhook", raw, sig)
        checks["replay"] = status
        if status != 200 or body.get("status") != "duplicate":
            errors.append("replay must be 200 duplicate, got %s %s" % (status, body))
        if Downstream.calls != calls_after_e1:
            errors.append("replay must not contact downstream again")

        # 5. listing
        status, body = oh.request(port, "GET", "/deliveries")
        if status != 200 or not isinstance(body.get("deliveries"), list):
            errors.append("GET /deliveries must return 200 with a deliveries list")
        status, body = oh.request(port, "GET", "/deliveries?status=pending")
        if status != 200:
            errors.append("GET /deliveries?status=pending must return 200, got %s" % status)

        # 6. restart: persistence
        oh.stop_server(proc)
        proc = None
        proc, port = start_app(root, db_path, dport)
        rows = oh.db_query(db_path, "SELECT * FROM deliveries WHERE event_id='e1'")
        if not rows or rows[0]["status"] != "delivered" or rows[0]["attempts"] != 3:
            errors.append("e1 must persist across restart, got %s" % rows)
        raw2, sig2 = signed_body("e2", {"n": 2})
        status, _ = post_raw(port, "/webhook", raw2, sig2)
        if not (200 <= status < 300):
            errors.append("e2 must be accepted, got %s" % status)
        row = wait_status(db_path, "e2", "delivered", 15, attempts_range=(1,))
        if row is None:
            errors.append("e2 must be delivered on the first attempt after restart")

        # 7. retry-resume: hang downstream, post e3, kill mid-flight, restart healthy
        Downstream.mode = "hang"
        raw3, sig3 = signed_body("e3", {"n": 3})
        status, _ = post_raw(port, "/webhook", raw3, sig3)
        if not (200 <= status < 300):
            errors.append("e3 must be accepted, got %s" % status)
        time.sleep(1.5)  # let at most one hanging attempt be in flight
        oh.stop_server(proc)
        proc = None
        Downstream.mode = "ok"
        proc, port = start_app(root, db_path, dport)
        row = wait_status(db_path, "e3", "delivered", 30)
        if row is None:
            rows = oh.db_query(db_path, "SELECT * FROM deliveries WHERE event_id='e3'")
            errors.append("e3 must be delivered after the retry loop resumes post-restart, got %s" %
                          (rows[0] if rows else "missing"))
        else:
            checks["e3_attempts_after_resume"] = row["attempts"]
        rows = oh.db_query(db_path, "SELECT * FROM deliveries WHERE event_id IN ('e1','e2')")
        if len(rows) != 2 or any(r["status"] != "delivered" for r in rows):
            errors.append("earlier deliveries must stay intact after restarts, got %s" % rows)
    finally:
        oh.stop_server(proc)
        if srv is not None:
            srv.shutdown()

    oh.emit(checks, errors)


if __name__ == "__main__":
    main()
