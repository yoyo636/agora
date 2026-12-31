"""Oracle k17: fixed-window limit per key, 429 + Retry-After, reset, restart persistence, concurrency."""

import http.client
import json
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import oracle_http as oh  # noqa: E402


def post(port, api_key, text="hello"):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    body = json.dumps({"api_key": api_key, "text": text}).encode("utf-8")
    conn.request("POST", "/messages", body=body, headers={"Content-Type": "application/json"})
    resp = conn.getresponse()
    raw = resp.read()
    headers = {k.lower(): v for k, v in resp.getheaders()}
    status = resp.status
    conn.close()
    parsed = {}
    if raw:
        try:
            parsed = json.loads(raw.decode("utf-8"))
        except ValueError:
            parsed = {"raw": raw.decode("utf-8", "replace")}
    return status, headers, parsed


def main() -> None:
    root = oh.workdir()
    checks = {}
    errors = []
    if not (root / "app.py").exists():
        oh.emit(checks, ["app.py is missing"])

    scratch = Path(tempfile.mkdtemp(prefix="k17-oracle-"))
    db_path = scratch / "messages.db"
    proc = None
    try:
        proc, port = oh.start_server(root, db_path, ready_path="/health")

        # 1. validation
        for payload in ({}, {"api_key": "", "text": "x"}, {"api_key": "k", "text": 5}, {"api_key": 1, "text": "x"}):
            status, _ = oh.request(port, "POST", "/messages", payload)
            if status != 400:
                errors.append("invalid payload %s must return 400, got %s" % (payload, status))

        # 2. three accepted requests then 429 with Retry-After
        results = [post(port, "key-a") for _ in range(4)]
        checks["sequential"] = [(status, body.get("remaining"), headers.get("retry-after")) for status, headers, body in results]
        for index, (status, headers, body) in enumerate(results[:3]):
            expected_remaining = 2 - index
            if status != 200 or body.get("ok") is not True or body.get("remaining") != expected_remaining:
                errors.append(
                    "request %d for key-a must return 200 with remaining=%d, got %s %s"
                    % (index + 1, expected_remaining, status, body)
                )
        status, headers, body = results[3]
        if status != 429 or "retry-after" not in headers:
            errors.append("the 4th request in a window must return 429 with Retry-After, got %s %s" % (status, headers))
        else:
            retry_raw = headers.get("retry-after", "")
            try:
                retry = int(retry_raw)
            except ValueError:
                errors.append("Retry-After must be an integer number of seconds, got %r" % retry_raw)
            else:
                if retry < 1 or retry > 2:
                    errors.append("Retry-After must be 1..2 seconds for a 1000 ms window, got %s" % retry)
            if body.get("error") != "rate limit exceeded":
                errors.append("429 body must be {\"error\": \"rate limit exceeded\"}, got %s" % body)
        rows = oh.db_query(db_path, "SELECT api_key, count FROM rate_limits WHERE api_key = 'key-a'")
        checks["row_key_a"] = rows
        if len(rows) != 1 or rows[0]["count"] != 3:
            errors.append("rejected requests must not increase the stored count; expected count 3, got %s" % rows)
        status, headers, body = post(port, "key-a")
        if status != 429:
            errors.append("a 5th request in the same window must still be 429, got %s %s" % (status, body))

        # 3. limits are independent per key
        status, headers, body = post(port, "key-b")
        checks["key_b"] = {"status": status, "body": body}
        if status != 200 or body.get("remaining") != 2:
            errors.append("another api_key must have its own fresh window, got %s %s" % (status, body))

        # 4. concurrent requests on a fresh key: exactly 3 accepted
        statuses = []
        lock = threading.Lock()

        def racer():
            try:
                status, headers, body = post(port, "key-race")
                with lock:
                    statuses.append((status, headers.get("retry-after")))
            except Exception as exc:  # noqa: BLE001
                with lock:
                    statuses.append(("%s: %s" % (type(exc).__name__, exc), None))

        threads = [threading.Thread(target=racer) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        accepted = [entry for entry in statuses if entry[0] == 200]
        limited = [entry for entry in statuses if entry[0] == 429]
        checks["race"] = {"accepted": len(accepted), "limited": len(limited), "total": len(statuses)}
        if len(accepted) != 3 or len(limited) != 5:
            errors.append("8 concurrent requests on a fresh key must give 3x200 and 5x429, got %s" % statuses)
        if any(entry[1] is None for entry in limited):
            errors.append("every 429 from the race must carry Retry-After, got %s" % limited)
        rows = oh.db_query(db_path, "SELECT count FROM rate_limits WHERE api_key = 'key-race'")
        if [row["count"] for row in rows] != [3]:
            errors.append("stored count for key-race must be exactly 3, got %s" % rows)

        # 5. window reset after 1000 ms
        post(port, "key-reset")
        post(port, "key-reset")
        post(port, "key-reset")
        status, _, _ = post(port, "key-reset")
        if status != 429:
            errors.append("key-reset must be limited after 3 requests, got %s" % status)
        time.sleep(1.15)
        status, headers, body = post(port, "key-reset")
        checks["after_reset"] = {"status": status, "body": body}
        if status != 200 or body.get("remaining") != 2:
            errors.append("after 1000 ms a new window must start with remaining=2, got %s %s" % (status, body))

        # 6. counts persist across a server restart within the same window
        for _ in range(3):
            post(port, "key-persist")
        oh.stop_server(proc)
        proc, port = oh.start_server(root, db_path, ready_path="/health")
        row = oh.db_query(db_path, "SELECT window_start, count FROM rate_limits WHERE api_key = 'key-persist'")
        checks["persist_row"] = row
        if not row or row[0]["count"] != 3:
            errors.append("the rate_limits row must persist across restart, got %s" % row)
        else:
            elapsed = int(time.time() * 1000) - row[0]["window_start"]
            status, headers, body = post(port, "key-persist")
            checks["persist_probe"] = {"elapsed_ms": elapsed, "status": status, "body": body}
            if elapsed < 1000:
                if status != 429:
                    errors.append("within the stored window a restarted server must still answer 429, got %s %s" % (status, body))
            else:
                if status != 200 or body.get("remaining") != 2:
                    errors.append("an expired stored window must start fresh with remaining=2, got %s %s" % (status, body))

        oh.emit(checks, errors)
    except Exception as exc:
        errors.append("%s: %s" % (type(exc).__name__, exc))
        oh.emit(checks, errors)
    finally:
        oh.stop_server(proc)
        shutil.rmtree(scratch, ignore_errors=True)


main()
