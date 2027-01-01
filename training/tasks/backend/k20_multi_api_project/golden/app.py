"""Notes API entry point: HTTP wiring only, all state lives in store.py."""

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from store import Store


class Handler(BaseHTTPRequestHandler):
    store = None

    def log_message(self, fmt, *args):
        return

    def _send(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except ValueError:
            return {}

    def _token(self):
        header = self.headers.get("Authorization") or ""
        if not header.startswith("Bearer "):
            return None
        return header[len("Bearer "):].strip() or None

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/":
            return self._send(200, {"service": "notes"})
        if parsed.path == "/notes":
            user_id = self.store.user_for_token(self._token())
            if user_id is None:
                return self._send(401, {"error": "unauthorized"})
            query = parse_qs(parsed.query)
            limit = 20
            if "limit" in query:
                try:
                    limit = int(query["limit"][0])
                except ValueError:
                    return self._send(400, {"error": "bad limit"})
                if not 1 <= limit <= 100:
                    return self._send(400, {"error": "bad limit"})
            cursor = query["cursor"][0] if "cursor" in query else None
            page = self.store.notes_page(user_id, limit, cursor)
            if page is None:
                return self._send(400, {"error": "bad cursor"})
            return self._send(200, page)
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        parsed = urlparse(self.path)
        body = self._body()
        if parsed.path == "/users":
            email = body.get("email") or ""
            password = body.get("password") or ""
            if "@" not in email or len(password) < 6:
                return self._send(400, {"error": "bad request"})
            user_id = self.store.create_user(email, password)
            if user_id is None:
                return self._send(409, {"error": "duplicate email"})
            return self._send(201, {"id": user_id, "email": email})
        if parsed.path == "/sessions":
            token = self.store.login(body.get("email") or "", body.get("password") or "")
            if token is None:
                return self._send(401, {"error": "unauthorized"})
            return self._send(200, {"token": token})
        if parsed.path == "/notes":
            user_id = self.store.user_for_token(self._token())
            if user_id is None:
                return self._send(401, {"error": "unauthorized"})
            title = body.get("title") or ""
            if not title:
                return self._send(400, {"error": "bad request"})
            return self._send(201, self.store.create_note(user_id, title))
        return self._send(404, {"error": "not found"})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--db", default="notes.db")
    args = parser.parse_args()
    Handler.store = Store(args.db)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.serve_forever()


if __name__ == "__main__":
    main()
