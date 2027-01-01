"""Golden reference: signed webhook relay with replay protection and persistent retries."""
import hashlib
import hmac
import json
import os
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

import store  # local module next to app.py

SECRET = os.environ.get("WEBHOOK_SECRET", "arena-webhook-secret")
DOWNSTREAM = os.environ.get("DOWNSTREAM_URL", "")
STALE_S = 300
MAX_ATTEMPTS = 3


class Handler(BaseHTTPRequestHandler):
    server_version = "Relay/1"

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
        sig = self.headers.get("X-Signature") or ""
        expected = hmac.new(SECRET.encode(), raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig.lower(), expected):
            return self._send(403, {"error": "bad_signature"})
        try:
            body = json.loads(raw)
        except Exception:
            return self._send(400, {"error": "bad_json"})
        event_id = body.get("event_id")
        ts = body.get("ts")
        if not isinstance(event_id, str) or not event_id or not isinstance(ts, int):
            return self._send(400, {"error": "bad_request"})
        if abs(time.time() - ts) > STALE_S:
            return self._send(400, {"error": "stale"})
        existing = store.find_by_event(event_id)
        if existing:
            return self._send(200, {"status": "duplicate", "id": existing["id"]})
        row_id = store.record_new(event_id, json.dumps(body.get("data") or {}))
        self._send(202, {"status": "accepted", "id": row_id})

    def do_GET(self):
        if self.path.startswith("/deliveries"):
            status = None
            if "status=" in self.path:
                status = self.path.split("status=", 1)[1].split("&")[0] or None
            return self._send(200, {"deliveries": store.list_deliveries(status)})
        self._send(404, {"error": "not_found"})

    def log_message(self, *a):
        pass


def attempt_delivery(row):
    """Relay one row to downstream; update status/attempts/last_error."""
    payload = json.dumps({"event_id": row["event_id"], "data": json.loads(row["payload"])}).encode()
    ok, err = False, ""
    try:
        req = urllib.request.Request(
            DOWNSTREAM, data=payload, headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=5) as resp:
            ok = 200 <= resp.status < 300
            if not ok:
                err = "downstream status %d" % resp.status
    except urllib.error.HTTPError as e:
        err = "downstream status %d" % e.code
    except Exception as e:
        err = type(e).__name__
    attempts = row["attempts"] + 1
    if ok:
        store.mark(row["id"], status="delivered", attempts=attempts)
    elif attempts >= MAX_ATTEMPTS:
        store.mark(row["id"], status="failed", attempts=attempts, last_error=err)
    else:
        store.mark(row["id"], status="pending", attempts=attempts, last_error=err)
    return ok


def retry_loop():
    while True:
        try:
            for row in store.pending_rows():
                attempt_delivery(row)
        except Exception:
            pass
        time.sleep(1.0)


def main():
    store.init()
    threading.Thread(target=retry_loop, daemon=True).start()
    HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    import sys
    PORT = 8080
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == "--port":
            PORT = int(args[i + 1])
        elif a == "--db":
            store.DB_PATH = args[i + 1]
    main()
