"""Serve the Agora launch site with a live backend behind its inputs.

    python3 demo/serve_launch.py --port 18992 [--llm] [--home /tmp/agora-launch]

Endpoints (all JSON, stdlib http.server only):
    GET  /api/status     capital, skills, round count, tools, refusals
    POST /api/run        {"task": "..."} -> runs through Agent.run_task (the loop)
    POST /api/cycle      {}              -> runs one capitalization cycle
    POST /api/grant      {"destructive": true/false} -> toggle destructive grant
    POST /api/brief      {"response": "approve"|"reject"} -> answer the brief
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agora.core.agent import Agent  # noqa: E402
from agora.core.grants import Grant  # noqa: E402
from agora.core.util import new_id  # noqa: E402


class State:
    def __init__(self, home: Path, use_llm: bool):
        self.agent = Agent(home, name="agora-launch", use_llm=use_llm)
        self.destructive_grant_id = None

    def set_destructive(self, enabled: bool) -> bool:
        agent = self.agent
        if enabled:
            if not self.destructive_grant_id:
                grant = Grant(id=new_id("grant"), scope=["*"], destructive_ok=True, notes="议事台临时代执政官所钤赤铜大权")
                agent.grants.add(grant)
                self.destructive_grant_id = grant.id
            return True
        if self.destructive_grant_id:
            agent.grants.revoke(self.destructive_grant_id)
            self.destructive_grant_id = None
        return False

    def snapshot(self) -> dict:
        s = self.agent.status()
        return {
            "capital": s["capital"],
            "rounds": s["rounds"],
            "skills": s["skills"],
            "capabilities": s["capabilities"],
            "tasks_solved": s["tasks_solved"],
            "pending_decisions": s["pending_decisions"],
            "destructive": bool(self.destructive_grant_id),
            "brief": [i.as_dict() for i in self.agent.brief(limit=3)],
        }


STATE: State = None  # type: ignore


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def log_message(self, fmt, *args):  # keep terminal quiet
        pass

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/status":
            self._json(200, STATE.snapshot())
            return
        if path == "/" or path == "/index.html":
            path = "/launch.html"
        target = (ROOT / "docs" / path.lstrip("/")).resolve()
        if not str(target).startswith(str((ROOT / "docs").resolve())) or not target.is_file():
            self._json(404, {"error": "not found"})
            return
        ctype = {
            ".html": "text/html; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".svg": "image/svg+xml",
        }.get(target.suffix, "application/octet-stream")
        self._send(200, target.read_bytes(), ctype)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except ValueError:
            self._json(400, {"error": "invalid json"})
            return

        path = self.path.split("?")[0]
        agent = STATE.agent
        if path == "/api/run":
            task = str(payload.get("task") or "").strip()
            if not task:
                self._json(400, {"error": "task required"})
                return
            result = agent.run_task(task)
            result["capital"] = agent.capital.capital()
            result["skills"] = {k: v.version for k, v in agent.skills.all_active().items()}
            result["destructive"] = bool(STATE.destructive_grant_id)
            self._json(200, result)
        elif path == "/api/cycle":
            report = agent.cycle().as_dict()
            report["capital_total"] = agent.capital.capital()
            report["skills"] = {k: v.version for k, v in agent.skills.all_active().items()}
            self._json(200, report)
        elif path == "/api/grant":
            enabled = STATE.set_destructive(bool(payload.get("destructive")))
            self._json(200, {"destructive": enabled})
        else:
            self._json(404, {"error": "not found"})


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18992)
    parser.add_argument("--llm", action="store_true", help="let the real model plan the steps")
    parser.add_argument("--home", default="")
    args = parser.parse_args()
    global STATE
    home = Path(args.home) if args.home else Path(tempfile.mkdtemp(prefix="agora-launch-"))
    STATE = State(home, use_llm=args.llm)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print("Agora launch server: http://127.0.0.1:%d  (llm=%s, home=%s)" % (args.port, args.llm, home), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
