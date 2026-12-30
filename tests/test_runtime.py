"""Runtime tools: background processes, HTTP probing, SQLite inspection, conventions."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agora.core.chat import AssistantTurn  # noqa: E402
from agora.core.devtools import ToolContext  # noqa: E402
from agora.core.kernel import Kernel, KernelConfig  # noqa: E402
from agora.core.runtime import (  # noqa: E402
    ProcessTable,
    detect_checks,
    project_instructions,
    runtime_tools,
    tool_http,
    tool_process_list,
    tool_process_logs,
    tool_process_start,
    tool_process_stop,
    tool_sqlite,
    workspace_brief,
)

SERVER_SRC = """
import json, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        self._send(200, {"ok": True, "path": self.path})
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        data = json.loads(self.rfile.read(n) or b"{}")
        if data.get("bad"):
            self._send(400, {"error": "bad"})
            return
        self._send(201, {"echo": data})

ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), H).serve_forever()
"""


class ProcessHttpSqliteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="agora-runtime-test-"))
        self.ctx = ToolContext(working_dir=self.tmp)
        (self.tmp / "server.py").write_text(SERVER_SRC, encoding="utf-8")
        self.port = 18700 + (abs(hash(self.tmp.name)) % 400)

    def tearDown(self):
        table = self.ctx.state.get("processes")
        if table is not None:
            table.stop_all()
        import shutil

        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_tools_are_registered(self):
        names = [t.name for t in runtime_tools()]
        for expected in ("ProcessStart", "ProcessLogs", "ProcessStop", "ProcessList", "HttpRequest", "SqliteQuery"):
            self.assertIn(expected, names)

    def test_background_server_can_be_driven_and_stopped(self):
        started = tool_process_start(
            {"name": "api", "command": "%s server.py %d" % (sys.executable, self.port)}, self.ctx
        )
        self.assertIn("[running]", started)
        self.assertIn("api", tool_process_list({}, self.ctx))

        get = tool_http({"url": "http://127.0.0.1:%d/health" % self.port}, self.ctx)
        self.assertTrue(get.startswith("HTTP 200"), get)
        self.assertIn('"ok": true', get)

        created = tool_http(
            {"url": "http://127.0.0.1:%d/items" % self.port, "method": "POST", "json": {"name": "crate"}}, self.ctx
        )
        self.assertTrue(created.startswith("HTTP 201"), created)
        self.assertIn('"name": "crate"', created)

        rejected = tool_http(
            {"url": "http://127.0.0.1:%d/items" % self.port, "method": "POST", "json": {"bad": True}}, self.ctx
        )
        self.assertTrue(rejected.startswith("HTTP 400"), rejected)

        logs = tool_process_logs({"name": "api"}, self.ctx)
        self.assertIn("[running] api", logs)
        stopped = tool_process_stop({"name": "api"}, self.ctx)
        self.assertIn("[stopped] api", stopped)

    def test_duplicate_name_and_missing_process_are_explained(self):
        first = tool_process_start({"name": "sleeper", "command": "sleep 30"}, self.ctx)
        self.assertIn("[running]", first)
        again = tool_process_start({"name": "sleeper", "command": "sleep 30"}, self.ctx)
        self.assertTrue(again.startswith("Error:"), again)
        self.assertIn("already running", again)
        missing = tool_process_logs({"name": "ghost"}, self.ctx)
        self.assertTrue(missing.startswith("Error:"))
        self.assertIn("Known processes", missing)

    def test_refused_connection_points_at_process_start(self):
        result = tool_http({"url": "http://127.0.0.1:9/nope", "timeout": 1}, self.ctx)
        self.assertTrue(result.startswith("Error:"), result)
        self.assertIn("ProcessStart", result)

    def test_crashed_process_is_reported_as_exited(self):
        started = tool_process_start({"name": "crasher", "command": "echo boom; exit 3"}, self.ctx)
        self.assertIn("boom", started)
        logs = tool_process_logs({"name": "crasher"}, self.ctx)
        self.assertIn("exited(3)", logs)

    def test_sqlite_is_read_only_by_default(self):
        db = self.tmp / "shop.db"
        import sqlite3

        conn = sqlite3.connect(str(db))
        conn.execute("CREATE TABLE charges (id INTEGER PRIMARY KEY, amount INTEGER)")
        conn.execute("INSERT INTO charges (amount) VALUES (42)")
        conn.commit()
        conn.close()

        rows = tool_sqlite({"db": "shop.db", "sql": "SELECT id, amount FROM charges"}, self.ctx)
        self.assertIn("1 row(s)", rows)
        self.assertIn('"amount": 42', rows)

        refused = tool_sqlite({"db": "shop.db", "sql": "DELETE FROM charges"}, self.ctx)
        self.assertTrue(refused.startswith("Error:"))
        self.assertIn("write=true", refused)

        wrote = tool_sqlite({"db": "shop.db", "sql": "INSERT INTO charges (amount) VALUES (?)", "params": [7], "write": True}, self.ctx)
        self.assertIn("1 row(s) affected", wrote)
        count = tool_sqlite({"db": "shop.db", "sql": "SELECT COUNT(*) AS n FROM charges"}, self.ctx)
        self.assertIn('"n": 2', count)

        broken = tool_sqlite({"db": "shop.db", "sql": "SELECT * FROM nope"}, self.ctx)
        self.assertTrue(broken.startswith("Error:"))
        self.assertIn("SQLite", broken)

    def test_process_table_stops_everything(self):
        table = ProcessTable(self.tmp / "logs")
        item = table.start("one", "sleep 30", self.tmp, settle=0.2)
        self.assertTrue(item.alive())
        table.stop_all()
        self.assertFalse(item.alive())


class ConventionsTest(unittest.TestCase):
    def test_project_instructions_are_loaded_and_truncated(self):
        tmp = Path(tempfile.mkdtemp(prefix="agora-instr-"))
        try:
            (tmp / ".git").mkdir()
            (tmp / "AGENTS.md").write_text("Always run the tests.\n", encoding="utf-8")
            sub = tmp / "pkg"
            sub.mkdir()
            (sub / "CLAUDE.md").write_text("Use tabs.\n", encoding="utf-8")
            text = project_instructions(sub)
            self.assertIn("Always run the tests.", text)
            self.assertIn("Use tabs.", text)
            self.assertIn("CLAUDE.md", text)
            self.assertLessEqual(len(project_instructions(sub, max_chars=30)), 30 + len("--- CLAUDE.md ---\n"))
        finally:
            import shutil

            shutil.rmtree(tmp, ignore_errors=True)

    def test_detect_checks_reads_project_markers(self):
        tmp = Path(tempfile.mkdtemp(prefix="agora-checks-"))
        try:
            (tmp / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
            (tmp / "tests").mkdir()
            (tmp / "tests" / "test_x.py").write_text("pass\n", encoding="utf-8")
            checks = detect_checks(tmp)
            self.assertEqual(checks[0], "python3 -m unittest discover -s tests -v")

            pkg = Path(tempfile.mkdtemp(prefix="agora-checks-node-"))
            try:
                (pkg / "package.json").write_text(json.dumps({"scripts": {"test": "vitest run"}}), encoding="utf-8")
                self.assertIn("npm test", detect_checks(pkg))
            finally:
                import shutil

                shutil.rmtree(pkg, ignore_errors=True)
        finally:
            import shutil

            shutil.rmtree(tmp, ignore_errors=True)

    def test_workspace_brief_mentions_instructions_and_checks(self):
        tmp = Path(tempfile.mkdtemp(prefix="agora-brief-"))
        try:
            (tmp / "AGENTS.md").write_text("No unrelated refactors.\n", encoding="utf-8")
            (tmp / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
            (tmp / "test_a.py").write_text("", encoding="utf-8")
            brief = workspace_brief(tmp)
            self.assertIn("No unrelated refactors.", brief)
            self.assertIn("python3 -m unittest discover", brief)
        finally:
            import shutil

            shutil.rmtree(tmp, ignore_errors=True)


class FakeClient:
    def complete(self, *args, **kwargs):
        return AssistantTurn(content="finished")


class KernelRuntimeWiringTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="agora-kernel-rt-"))
        (self.tmp / "AGENTS.md").write_text("Project rule: keep the API stable.\n", encoding="utf-8")

    def tearDown(self):
        import shutil

        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_kernel_gets_runtime_tools_workspace_brief_and_extra_tools(self):
        from agora.core.devtools import DevTool

        extra = DevTool(name="BlenderInspect", description="x", schema={"type": "object", "properties": {}}, handler=lambda a, c: "")
        kernel = Kernel(
            config=KernelConfig(working_dir=self.tmp, model="fake"),
            client=FakeClient(),
            extra_tools=[extra],
        )
        names = set(kernel.by_name)
        self.assertIn("ProcessStart", names)
        self.assertIn("HttpRequest", names)
        self.assertIn("SqliteQuery", names)
        self.assertIn("BlenderInspect", names)
        self.assertIn("keep the API stable", kernel.system)
        self.assertIn("Workspace:", kernel.system)

    def test_refused_command_does_not_count_as_failed_verification(self):
        from agora.core.kernel import KernelResult, StepRecord

        kernel = Kernel(config=KernelConfig(working_dir=self.tmp, model="fake"), client=FakeClient())
        refused = "Error: This command is destructive and was not authorised. Call Talos with the command to request the bronze seal, or ask the owner."
        result = KernelResult()
        result.steps = [
            StepRecord(index=1, tool="Edit", ok=True, output="Edited"),
            StepRecord(index=2, tool="Bash", ok=True, output="Ran 12 tests\n[exit 0]"),
            StepRecord(index=3, tool="Bash", ok=False, error=refused),
        ]
        self.assertEqual(kernel._verification_gap(result), "")

        only_refused = KernelResult()
        only_refused.steps = [
            StepRecord(index=1, tool="Edit", ok=True, output="Edited"),
            StepRecord(index=2, tool="Bash", ok=False, error=refused),
        ]
        self.assertIn("never verified", kernel._verification_gap(only_refused))

    def test_finished_session_stops_background_processes(self):
        kernel = Kernel(config=KernelConfig(working_dir=self.tmp, model="fake"), client=FakeClient())
        table = ProcessTable(self.tmp / "logs")
        item = table.start("linger", "sleep 30", self.tmp, settle=0.2)
        kernel.ctx.state["processes"] = table
        kernel._cleanup_processes()
        self.assertFalse(item.alive())


if __name__ == "__main__":
    unittest.main()
