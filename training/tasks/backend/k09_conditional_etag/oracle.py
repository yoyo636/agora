"""Oracle k06: strong ETag, 304 If-None-Match, 428/412 If-Match, atomic concurrent PUTs."""

import http.client
import json
import shutil
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import oracle_http as oh  # noqa: E402


def raw(port, method, path, payload=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    body = None if payload is None else json.dumps(payload).encode("utf-8")
    merged = {"Content-Type": "application/json"}
    if headers:
        merged.update(headers)
    conn.request(method, path, body=body, headers=merged)
    resp = conn.getresponse()
    data = resp.read()
    hdrs = {k.lower(): v for k, v in resp.getheaders()}
    conn.close()
    parsed = {}
    if data:
        try:
            parsed = json.loads(data.decode("utf-8"))
        except ValueError:
            parsed = {"raw": data.decode("utf-8", "replace")}
    return resp.status, hdrs, parsed


def is_strong_etag(value):
    return bool(value) and value.startswith('"') and value.endswith('"') and len(value) >= 3


def main() -> None:
    root = oh.workdir()
    checks = {}
    errors = []
    if not (root / "app.py").exists():
        oh.emit(checks, ["app.py is missing"])

    scratch = Path(tempfile.mkdtemp(prefix="k06-oracle-"))
    db_path = scratch / "docs.db"
    proc = None
    try:
        proc, port = oh.start_server(root, db_path, ready_path="/docs/1")

        # 1. create
        status, headers, body = raw(port, "POST", "/docs", {"title": "t1", "body": "b1"})
        etag1 = headers.get("etag", "")
        checks["create"] = {"status": status, "etag": etag1, "body": body}
        if status != 201 or body.get("version") != 1 or body.get("title") != "t1" or body.get("body") != "b1":
            errors.append("POST /docs must return 201 with version 1 and the stored fields, got %s %s" % (status, body))
        if not is_strong_etag(etag1):
            errors.append("201 response must carry a strong quoted ETag, got %r" % etag1)
            oh.emit(checks, errors)
        doc_id = body.get("id")
        if not isinstance(doc_id, int):
            errors.append("201 body must include an integer id, got %s" % body)

        # 2. conditional GET
        status, headers, body = raw(port, "GET", "/docs/%d" % doc_id)
        checks["get"] = {"status": status, "etag": headers.get("etag", "")}
        if status != 200 or headers.get("etag") != etag1 or body.get("version") != 1:
            errors.append("GET must return 200 with the same ETag and version 1, got %s %s %s" % (status, headers.get("etag"), body))
        status, headers, body = raw(port, "GET", "/docs/%d" % doc_id, headers={"If-None-Match": etag1})
        checks["conditional_get"] = {"status": status, "etag": headers.get("etag", ""), "body": body}
        if status != 304 or body:
            errors.append("GET with matching If-None-Match must return 304 with an empty body, got %s %s" % (status, body))
        status, headers, body = raw(port, "GET", "/docs/%d" % doc_id, headers={"If-None-Match": '"999"'})
        if status != 200:
            errors.append("GET with a stale If-None-Match must return 200, got %s" % status)
        status, _, _ = raw(port, "GET", "/docs/9999")
        if status != 404:
            errors.append("GET of a missing document must return 404, got %s" % status)

        # 3. validation and precondition failures
        status, _, _ = raw(port, "POST", "/docs", {"title": "t", "body": 5})
        if status != 400:
            errors.append("POST with a non-string body must return 400, got %s" % status)
        status, _, _ = raw(port, "PUT", "/docs/%d" % doc_id, {"title": "t2", "body": "b2"})
        if status != 428:
            errors.append("PUT without If-Match must return 428, got %s" % status)
        status, _, _ = raw(
            port, "PUT", "/docs/%d" % doc_id, {"title": "t2", "body": "b2"}, headers={"If-Match": '"999"'}
        )
        if status != 412:
            errors.append("PUT with a stale If-Match must return 412, got %s" % status)
        status, _, _ = raw(
            port, "PUT", "/docs/9999", {"title": "t2", "body": "b2"}, headers={"If-Match": etag1}
        )
        if status != 404:
            errors.append("PUT of a missing document must return 404, got %s" % status)
        status, _, body = raw(port, "GET", "/docs/%d" % doc_id)
        if body.get("version") != 1 or body.get("title") != "t1":
            errors.append("failed preconditions must not change the document, got %s" % body)

        # 4. successful conditional PUT bumps version and ETag
        status, headers, body = raw(
            port, "PUT", "/docs/%d" % doc_id, {"title": "t2", "body": "b2"}, headers={"If-Match": etag1}
        )
        etag2 = headers.get("etag", "")
        checks["put_ok"] = {"status": status, "etag": etag2, "body": body}
        if status != 200 or body.get("version") != 2 or body.get("title") != "t2" or body.get("body") != "b2":
            errors.append("PUT with matching If-Match must return 200 with version 2, got %s %s" % (status, body))
        if not is_strong_etag(etag2) or etag2 == etag1:
            errors.append("ETag must be a new strong value after an update, got %r -> %r" % (etag1, etag2))
            oh.emit(checks, errors)
        status, headers, body = raw(port, "GET", "/docs/%d" % doc_id, headers={"If-None-Match": etag1})
        if status != 200:
            errors.append("the old ETag must no longer match after an update, got %s" % status)
        status, _, body = raw(port, "GET", "/docs/%d" % doc_id, headers={"If-None-Match": etag2})
        if status != 304:
            errors.append("the new ETag must match If-None-Match, got %s" % status)
        status, _, _ = raw(
            port, "PUT", "/docs/%d" % doc_id, {"title": "t3", "body": "b3"}, headers={"If-Match": etag1}
        )
        if status != 412:
            errors.append("reusing the previous ETag must return 412, got %s" % status)
        rows = oh.db_query(db_path, "SELECT version, title, body, updated_at FROM docs WHERE id = ?", (doc_id,))
        checks["db_after_put"] = rows
        if len(rows) != 1 or rows[0]["version"] != 2 or rows[0]["updated_at"] <= 0:
            errors.append("the stored row must have version 2 and a positive updated_at, got %s" % rows)

        # 5. concurrent PUTs with the same ETag: exactly one winner
        results = []
        lock = threading.Lock()
        bodies = ["race-%02d" % i for i in range(12)]

        def racer(index):
            try:
                status, headers, body = raw(
                    port,
                    "PUT",
                    "/docs/%d" % doc_id,
                    {"title": "race", "body": bodies[index]},
                    headers={"If-Match": etag2},
                )
                with lock:
                    results.append((index, status, body.get("version"), headers.get("etag", "")))
            except Exception as exc:  # noqa: BLE001
                with lock:
                    results.append((index, -1, None, "%s: %s" % (type(exc).__name__, exc)))

        threads = [threading.Thread(target=racer, args=(i,)) for i in range(12)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=60)
        ok = [entry for entry in results if entry[1] == 200]
        conflicts = [entry for entry in results if entry[1] == 412]
        checks["race"] = {"ok": len(ok), "conflicts": len(conflicts), "total": len(results)}
        if len(ok) != 1 or len(conflicts) != 11:
            errors.append("12 concurrent PUTs with one ETag must yield 1x200 and 11x412, got %s" % sorted(results))
        winner_index = ok[0][0] if ok else None
        rows = oh.db_query(db_path, "SELECT version, title, body FROM docs WHERE id = ?", (doc_id,))
        final = rows[0] if rows else {}
        checks["db_after_race"] = final
        if final.get("version") != 3:
            errors.append("final version after the race must be 3, got %s" % final)
        if winner_index is not None and final.get("body") != bodies[winner_index]:
            errors.append(
                "stored body must equal the winner's payload (%s), got %s" % (bodies[winner_index], final.get("body"))
            )

        oh.emit(checks, errors)
    except Exception as exc:
        errors.append("%s: %s" % (type(exc).__name__, exc))
        oh.emit(checks, errors)
    finally:
        oh.stop_server(proc)
        shutil.rmtree(scratch, ignore_errors=True)


main()
