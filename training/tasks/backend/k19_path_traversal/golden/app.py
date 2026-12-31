"""Golden k19: whitelist names, reject symlinks and escapes, list only regular files."""

import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class Handler(BaseHTTPRequestHandler):
    data_dir = Path("data")

    def log_message(self, fmt, *args):
        return

    def _send(self, status, body, ctype="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status, message):
        self._send(status, json.dumps({"error": message}).encode("utf-8"))

    def _base(self) -> Path:
        return self.data_dir.resolve()

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/files":
            base = self._base()
            names = []
            if base.is_dir():
                for entry in base.iterdir():
                    if entry.name.startswith("."):
                        continue
                    if entry.is_symlink() or not entry.is_file():
                        continue
                    names.append(entry.name)
            self._send(200, json.dumps({"files": sorted(names)}).encode("utf-8"))
            return
        if path.startswith("/files/"):
            name = unquote(path[len("/files/"):])
            if not NAME_RE.match(name) or name in (".", "..") or "/" in name or "\\" in name or "\x00" in name:
                self._error(400, "invalid file name")
                return
            base = self._base()
            target = base / name
            if target.is_symlink():
                self._error(403, "forbidden")
                return
            try:
                resolved = target.resolve()
            except OSError:
                self._error(400, "invalid file name")
                return
            if resolved.parent != base:
                self._error(403, "forbidden")
                return
            if not resolved.is_file():
                self._error(404, "not found")
                return
            self._send(200, resolved.read_bytes(), "application/octet-stream")
            return
        self._error(404, "not found")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--data", default="data")
    args = parser.parse_args()
    handler = type("BoundHandler", (Handler,), {"data_dir": Path(args.data)})
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    server.daemon_threads = True
    server.serve_forever()


if __name__ == "__main__":
    main()
