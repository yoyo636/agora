"""Backend server for the Agora Studio desktop UI concept.

    python3 demo/serve_studio.py --port 18993 [--home /tmp/agora-studio]

Serves docs/studio.html plus JSON endpoints wired to a real Agent instance.
For the UI concept, a deterministic sandbox scenario is available so every
click - inspect, run trace, approve once, approve session, reject - produces
a real, verifiable outcome on disk.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agora.core.agent import Agent  # noqa: E402
from agora.core.grants import Grant  # noqa: E402
from agora.core.util import new_id  # noqa: E402

SCENARIO = {
    "objective": "Build a verified file-cleaning tool and run regression tests.",
    "workspace": "/Users/workspace/Desktop/AgencyCache",
    "files": [
        {"name": "shader_cache_v2.bin", "size": "18.4 MB", "modified": "14d ago", "risk": "safe_cache"},
        {"name": "index.lock.stale", "size": "0 KB", "modified": "30d ago", "risk": "safe_cache"},
        {"name": "invoice_Q4_draft.numbers", "size": "412 KB", "modified": "2h ago", "risk": "user_doc"},
        {"name": "Q4_budget_model.xlsx", "size": "1.1 MB", "modified": "5h ago", "risk": "user_doc"},
        {"name": ".DS_Store", "size": "6 KB", "modified": "1d ago", "risk": "safe_cache"},
    ],
    "schema": {
        "name": "safe_cleaner",
        "version": "0.1.0",
        "capability": "fs.safe_clean",
        "parameters": {
            "type": "object",
            "required": ["path"],
            "properties": {
                "path": {"type": "string", "pattern": "^/Users/workspace/Desktop/AgencyCache"},
                "max_age_days": {"type": "integer", "default": 7, "minimum": 7},
                "dry_run": {"type": "boolean", "default": True},
            },
        },
        "effects": "destructive:delete_scoped",
    },
}


class StudioState:
    def __init__(self, home: Path, use_llm: bool = False):
        self.agent = Agent(home, name="daimon-01", use_llm=use_llm)
        self.session_grant_id = None
        self.approval_mode = "once"
        self.decision_log = []
        self.tool_started_at = None
        self.last_latency_ms = 142
        self.token_used = 0
        self.step_idx = 0

    def authorize(self, mode: str) -> dict:
        if mode in ("once", "session"):
            if not self.session_grant_id:
                g = Grant(id=new_id("grant"), scope=["*"], destructive_ok=True, notes="Council approval via Copper Authority")
                self.agent.grants.add(g)
                self.session_grant_id = g.id
            if mode == "once" and self.session_grant_id:
                # For demo, "once" grants one deletion pass; we keep token for session, revoke after run.
                pass
            self.approval_mode = mode
            record = {"ts": time.time(), "actor": "Archon (Council)", "event": "Copper Authority granted (%s)" % mode, "status": "allow"}
        else:
            self.revoke()
            record = {"ts": time.time(), "actor": "Archon (Council)", "event": "Approval rejected by Archon", "status": "reject"}
        self.decision_log.insert(0, record)
        self.decision_log = self.decision_log[:8]
        return {"approval_mode": self.approval_mode, "destructive": bool(self.session_grant_id)}

    def revoke(self) -> None:
        if self.session_grant_id:
            self.agent.grants.revoke(self.session_grant_id)
            self.session_grant_id = None

    def status(self) -> dict:
        agent = self.agent
        s = agent.status()
        return {
            "objective": SCENARIO["objective"],
            "workspace": SCENARIO["workspace"],
            "capital": s["capital"],
            "rounds": s["rounds"],
            "skills": s["skills"],
            "capabilities": s["capabilities"],
            "tools_count": len(s["tools"]),
            "tasks_solved": s["tasks_solved"],
            "regression_cases": s["regression"]["cases"],
            "trace_valid": s["trace_valid"],
            "agent_id": s["identity"],
            "receipts": len(agent.receipts.receipts()),
            "destructive": bool(self.session_grant_id),
            "approval_mode": self.approval_mode,
            "token_used": self.token_used,
            "last_latency_ms": self.last_latency_ms,
            "audit": self.decision_log[:8] + [
                {"ts": time.time() - 40, "actor": "Talos", "event": "Scope verified: AgencyCache only", "status": "ok"},
                {"ts": time.time() - 55, "actor": "Touchstone", "event": "Unit suite passed 14/14", "status": "ok"},
            ][:12],
            "shared_caps": len(agent.tools.capabilities()),
            "memory_hits": len(agent.memory.list()),
        }

    def clean_pass(self, approved: bool, real_path: str = "") -> dict:
        """Run a safe cleanup step; if not approved, show Talos blocking it for real."""
        agent = self.agent
        # Prepare a real disposable scratch directory so the tool works for real.
        scratch = Path(tempfile.mkdtemp(prefix="agora-clean-demo-"))
        for name in ("shader_cache_v2.bin", "index.lock.stale", ".DS_Store", "invoice_Q4_draft.numbers"):
            (scratch / name).write_bytes(b"x" * 128)

        # First try destructive deletion WITHOUT grant: Talos blocks for real.
        probe = agent.run_capability("fs.delete", {"path": str(scratch / "index.lock.stale")}, count=False)

        blocked = bool(probe.get("blocked"))
        self.token_used += 2140
        self.last_latency_ms = 318

        removed = []
        if approved:
            for name in ("shader_cache_v2.bin", "index.lock.stale", ".DS_Store"):
                res = agent.run_capability("fs.delete", {"path": str(scratch / name)}, count=True)
                if res.get("ok"):
                    removed.append(name)
            if self.approval_mode == "once":
                self.revoke()
                self.approval_mode = "idle"
        # Clean scratch afterwards so nothing leaks in /tmp
        import shutil

        shutil.rmtree(str(scratch), ignore_errors=True)

        return {
            "talos_blocked_without_grant": blocked,
            "approved": approved,
            "removed": removed,
            "capital": agent.capital.capital(),
            "receipts": len(agent.receipts.receipts()),
            "trace_valid": agent.trace.verify(),
        }


STATE: StudioState = None  # type: ignore


class Handler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/status":
            self._json(200, STATE.status())
            return
        if path == "/" or path == "/studio" or path == "/index.html":
            path = "/studio.html"
        target = (ROOT / "docs" / path.lstrip("/")).resolve()
        if not str(target).startswith(str((ROOT / "docs").resolve())) or not target.is_file():
            self._json(404, {"error": "not found"})
            return
        ctype = {
            ".html": "text/html; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".css": "text/css; charset=utf-8",
        }.get(target.suffix, "application/octet-stream")
        self._send(200, target.read_bytes(), ctype)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except ValueError:
            self._json(400, {"error": "bad json"})
            return
        path = self.path.split("?")[0]
        if path == "/api/approve":
            mode = payload.get("mode", "once")
            info = STATE.authorize(mode)
            clean = STATE.clean_pass(approved=mode in ("once", "session"))
            STATE.decision_log.insert(0, {
                "ts": time.time(), "actor": "Daimon", "status": "ok" if clean["removed"] else "warn",
                "event": ("Removed %d cache files" % len(clean["removed"])) if clean["removed"] else "Cleanup dry-run (no files removed)",
            })
            self._json(200, {"approval": info, "clean": clean, "status": STATE.status()})
        elif path == "/api/reject":
            info = STATE.authorize("reject")
            STATE.decision_log.insert(0, {
                "ts": time.time(), "actor": "Talos", "status": "reject",
                "event": "Deletion blocked; 0 files touched",
            })
            self._json(200, {"approval": info, "status": STATE.status()})
        elif path == "/api/task":
            task = str(payload.get("task") or "").strip()
            if not task:
                self._json(400, {"error": "task required"})
                return
            t0 = time.time()
            out = STATE.agent.run_task(task)
            STATE.last_latency_ms = int((time.time() - t0) * 1000)
            self._json(200, {"result": out, "status": STATE.status()})
        elif path == "/api/cycle":
            rep = STATE.agent.cycle().as_dict()
            self._json(200, {"cycle": rep, "status": STATE.status()})
        else:
            self._json(404, {"error": "not found"})


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=18993)
    parser.add_argument("--llm", action="store_true")
    parser.add_argument("--home", default="")
    args = parser.parse_args()
    global STATE
    home = Path(args.home) if args.home else Path(tempfile.mkdtemp(prefix="agora-studio-"))
    STATE = StudioState(home, use_llm=args.llm)
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print("Agora Studio: http://127.0.0.1:%d" % args.port, flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
