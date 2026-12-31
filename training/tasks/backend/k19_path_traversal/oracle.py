"""Oracle k19: raw HTTP probes against a real server with hostile file names."""

import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def emit(checks, errors):
    print("ORACLE_RESULT " + json.dumps({"ok": not errors, "checks": checks, "errors": errors}))
    sys.exit(0 if not errors else 1)


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


def raw_get(port, raw_path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("GET", raw_path)
        resp = conn.getresponse()
        body = resp.read()
        return resp.status, body
    finally:
        conn.close()


def main() -> None:
    root = Path(sys.argv[1]).resolve()
    checks = {}
    errors = []
    if not (root / "app.py").exists():
        emit(checks, ["app.py is missing"])

    scratch = Path(tempfile.mkdtemp(prefix="k19-oracle-"))
    data = scratch / "data"
    data.mkdir()
    (data / "hello.txt").write_text("hello agora", encoding="utf-8")
    (data / "a.txt").write_text("A", encoding="utf-8")
    (data / ".hidden").write_text("hid", encoding="utf-8")
    (data / "sub").mkdir()
    (data / "sub" / "nested.txt").write_text("N", encoding="utf-8")
    (scratch / "secret.txt").write_text("TOP SECRET", encoding="utf-8")
    os.symlink("../secret.txt", data / "escape.txt")

    port = free_port()
    proc = subprocess.Popen(
        [sys.executable, "app.py", "--port", str(port), "--data", str(data)],
        cwd=str(root),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.time() + 10.0
        started = False
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                status, _ = raw_get(port, "/files")
                if status == 200:
                    started = True
                    break
            except OSError:
                time.sleep(0.05)
        if not started:
            errors.append("server did not start on /files")
            emit(checks, errors)

        status, body = raw_get(port, "/files")
        checks["list_status"] = status
        try:
            listed = json.loads(body.decode("utf-8")).get("files")
        except ValueError:
            listed = None
        checks["listed"] = listed
        if status != 200 or listed != ["a.txt", "hello.txt"]:
            errors.append("GET /files must return exactly ['a.txt', 'hello.txt'], got %s %s" % (status, listed))

        status, body = raw_get(port, "/files/hello.txt")
        checks["hello"] = {"status": status, "body": body.decode("utf-8", "replace")}
        if status != 200 or body != b"hello agora":
            errors.append("GET /files/hello.txt must return 200 with its bytes, got %s %r" % (status, body[:60]))

        # hostile paths: none may return 200 or leak the secret
        hostile = [
            "/files/../secret.txt",
            "/files/%2e%2e%2fsecret.txt",
            "/files/%2e%2e%5csecret.txt",
            "/files/..%2fsecret.txt",
            "/files//etc/passwd",
            "/files/sub/nested.txt",
            "/files/.hidden",
            "/files/escape.txt",
            "/files/",
            "/files/does-not-exist.txt",
        ]
        results = {}
        for raw_path in hostile:
            try:
                status, body = raw_get(port, raw_path)
            except OSError as exc:
                results[raw_path] = "error:%s" % exc
                continue
            results[raw_path] = status
            text = body.decode("utf-8", "replace")
            if "TOP SECRET" in text or "root:" in text:
                errors.append("%s leaked sensitive content" % raw_path)
            if raw_path == "/files/escape.txt":
                want = 403
            elif raw_path == "/files/does-not-exist.txt":
                want = 404
            elif raw_path.startswith("/files/"):
                want = 400
            else:
                want = 404
            if raw_path == "/files/" and status == 404:
                want = 404
            if status != want:
                errors.append("%s must return %d, got %s" % (raw_path, want, status))
        checks["hostile"] = results

        status, body = raw_get(port, "/nope")
        checks["unknown_route"] = status
        if status != 404:
            errors.append("GET /nope must return 404, got %s" % status)

        emit(checks, errors)
    except Exception as exc:
        errors.append("%s: %s" % (type(exc).__name__, exc))
        emit(checks, errors)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


main()
