"""Starter k19: naive file server, joins the requested path straight onto data/."""

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse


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

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/files":
            names = sorted(p.name for p in self.data_dir.iterdir())
            self._send(200, json.dumps({"files": names}).encode("utf-8"))
            return
        if path.startswith("/files/"):
            name = unquote(path[len("/files/"):])
            target = self.data_dir / name
            if not target.exists():
                self._send(404, json.dumps({"error": "not found"}).encode("utf-8"))
                return
            self._send(200, target.read_bytes(), "application/octet-stream")
            return
        self._send(404, json.dumps({"error": "not found"}).encode("utf-8"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--data", default="data")
    args = parser.parse_args()
    handler = type("BoundHandler", (Handler,), {"data_dir": Path(args.data)})
    ThreadingHTTPServer(("127.0.0.1", args.port), handler).serve_forever()


if __name__ == "__main__":
    main()
