"""Kernel tests: the programming loop has to behave like a coding agent."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agora.core.agent import Agent  # noqa: E402
from agora.core.chat import ScriptedChatClient  # noqa: E402
from agora.core.devtools import DevTool, tool_read  # noqa: E402
from agora.core.grants import Grant  # noqa: E402
from agora.core.kernel import Kernel, KernelConfig  # noqa: E402
from agora.core.util import new_id  # noqa: E402


def temp_home() -> Path:
    return Path(tempfile.mkdtemp(prefix="agora-kernel-"))


class KernelTest(unittest.TestCase):
    def setUp(self):
        self.project = Path(tempfile.mkdtemp(prefix="agora-proj-"))
        self.home = temp_home()
        self.agent = Agent(self.home, name="kernel")

    def kernel(self, script, **config_kwargs):
        config = KernelConfig(working_dir=self.project, **config_kwargs)
        return Kernel(agent=self.agent, config=config, client=ScriptedChatClient(script))

    # ------------------------------------------------------------------
    def test_model_reads_then_edits_then_answers(self):
        target = self.project / "app.py"
        target.write_text("def main():\n    print('old')\n", encoding="utf-8")

        script = [
            {"tools": [("Read", {"file_path": "app.py"})]},
            {"tools": [("Edit", {"file_path": "app.py", "old_string": "old", "new_string": "new"})]},
            {"tools": [("Bash", {"command": "python3 -c \"print('verified')\""})]},
            {"text": "Done: renamed the greeting."},
        ]
        kernel = self.kernel(script)
        result = kernel.run("rename the greeting")

        self.assertTrue(result.ok)
        self.assertIn("Done", result.text)
        self.assertIn("new", target.read_text(encoding="utf-8"))
        self.assertEqual([s.tool for s in result.steps], ["Read", "Edit", "Bash"])

    def test_tool_results_use_standard_tool_role(self):
        (self.project / "a.txt").write_text("one\n", encoding="utf-8")
        script = [
            {"tools": [("Read", {"file_path": "a.txt"})]},
            {"text": "read"},
        ]
        kernel = self.kernel(script)
        kernel.run("read it")
        tool_msgs = [m for m in kernel.messages if m.get("role") == "tool"]
        self.assertEqual(len(tool_msgs), 1)
        self.assertTrue(tool_msgs[0]["tool_call_id"])
        self.assertIn("1\tone", tool_msgs[0]["content"])

    def test_editing_a_test_file_is_refused_when_fixing_tests(self):
        target = self.project / "test_app.py"
        target.write_text("assert 1 == 2\n", encoding="utf-8")
        script = [
            {"tools": [("Edit", {"file_path": "test_app.py", "old_string": "assert 1 == 2", "new_string": "assert 1 == 1"})]},
            {"tools": [("Bash", {"command": "python3 -c \"print('ok')\""})]},
            {"text": "Done."},
        ]
        result = self.kernel(script).run("make the tests pass")
        self.assertFalse(result.steps[0].ok)
        self.assertIn("test file", result.steps[0].error.lower())
        self.assertIn("assert 1 == 2", target.read_text(encoding="utf-8"))

    def test_failed_last_command_is_nudged(self):
        script = [
            {"tools": [("Bash", {"command": "python3 -c \"import sys; sys.exit(2)\""})]},
            {"text": "All good now."},
        ]
        kernel = self.kernel(script)
        kernel.run("check the project")
        self.assertTrue(any("last command failed" in str(m.get("content", "")) for m in kernel.messages))

    def test_duplicate_calls_in_one_turn_run_once(self):
        (self.project / "a.txt").write_text("one\n", encoding="utf-8")
        script = [
            {
                "tools": [
                    ("Read", {"file_path": "a.txt"}),
                    ("Read", {"file_path": "a.txt"}),
                    ("Read", {"file_path": "a.txt"}),
                ]
            },
            {"text": "read"},
        ]
        kernel = self.kernel(script)
        result = kernel.run("read it")
        self.assertEqual(result.tool_calls, 1)
        self.assertEqual(len(result.steps), 1)
        tool_msgs = [m for m in kernel.messages if m.get("role") == "tool"]
        self.assertEqual(len(tool_msgs), 3)
        self.assertTrue(all("tool_call_id" in m for m in tool_msgs))

    def test_too_many_calls_in_one_turn_are_capped(self):
        for i in range(10):
            (self.project / ("f%d.txt" % i)).write_text("x\n", encoding="utf-8")
        script = [
            {"tools": [("Read", {"file_path": "f%d.txt" % i}) for i in range(10)]},
            {"text": "read"},
        ]
        result = self.kernel(script).run("read it")
        self.assertEqual(result.tool_calls, 8)
        self.assertEqual(len(result.steps), 8)

    def test_promise_without_action_is_nudged(self):
        target = self.project / "app.py"
        target.write_text("print('old')\n", encoding="utf-8")
        script = [
            {"text": "I will now fix the greeting."},
            {"tools": [("Read", {"file_path": "app.py"})]},
            {"tools": [("Edit", {"file_path": "app.py", "old_string": "old", "new_string": "new"})]},
            {"tools": [("Bash", {"command": "python3 -c \"print('ok')\""})]},
            {"text": "Done."},
        ]
        kernel = self.kernel(script)
        result = kernel.run("fix the greeting")
        self.assertIn("new", target.read_text(encoding="utf-8"))
        self.assertIn("Done", result.text)
        self.assertTrue(any("did not perform it" in str(m.get("content", "")) for m in kernel.messages))

    def test_read_returns_numbered_lines(self):
        target = self.project / "a.txt"
        target.write_text("one\ntwo\nthree\n", encoding="utf-8")
        script = [
            {"tools": [("Read", {"file_path": "a.txt"})]},
            {"text": "read"},
        ]
        result = self.kernel(script).run("read it")
        self.assertIn("1\tone", result.steps[0].output)
        self.assertIn("3\tthree", result.steps[0].output)

    def test_edit_ambiguity_returns_actionable_error(self):
        target = self.project / "dup.py"
        target.write_text("x = 1\nx = 1\n", encoding="utf-8")
        script = [
            {"tools": [("Read", {"file_path": "dup.py"})]},
            {"tools": [("Edit", {"file_path": "dup.py", "old_string": "x = 1", "new_string": "x = 2"})]},
            {"text": "ok"},
        ]
        result = self.kernel(script).run("edit")
        self.assertFalse(result.steps[1].ok)
        self.assertIn("ambiguous", result.steps[1].error.lower() + result.steps[1].output.lower())
        self.assertIn("x = 1", target.read_text(encoding="utf-8"))

    def test_edit_by_line_numbers(self):
        target = self.project / "calc.py"
        target.write_text("def f(x):\n    return x + 1\n", encoding="utf-8")
        script = [
            {"tools": [("Read", {"file_path": "calc.py"})]},
            {"tools": [("Edit", {"file_path": "calc.py", "line_start": 2, "new_string": "    return x * 2"})]},
            {"tools": [("Bash", {"command": "python3 -c \"print('ok')\""})]},
            {"text": "Done."},
        ]
        result = self.kernel(script).run("fix it")
        self.assertTrue(result.steps[1].ok)
        self.assertEqual(target.read_text(encoding="utf-8"), "def f(x):\n    return x * 2\n")

    def test_edit_without_read_is_refused(self):
        target = self.project / "app.py"
        target.write_text("old\n", encoding="utf-8")
        script = [
            {"tools": [("Edit", {"file_path": "app.py", "old_string": "old", "new_string": "new"})]},
            {"tools": [("Read", {"file_path": "app.py"})]},
            {"tools": [("Edit", {"file_path": "app.py", "old_string": "old", "new_string": "new"})]},
            {"tools": [("Bash", {"command": "python3 -c \"print('ok')\""})]},
            {"text": "Done."},
        ]
        result = self.kernel(script).run("fix it")
        self.assertFalse(result.steps[0].ok)
        self.assertIn("not been read", result.steps[0].error.lower())
        self.assertEqual(result.steps[1].tool, "Read")
        self.assertTrue(result.steps[2].ok)
        self.assertIn("new", target.read_text(encoding="utf-8"))

    def test_missing_file_error_is_actionable(self):
        script = [
            {"tools": [("Read", {"file_path": "nope.txt"})]},
            {"text": "ok"},
        ]
        result = self.kernel(script).run("read")
        self.assertIn("does not exist", result.steps[0].error.lower())

    def test_unknown_tool_lists_available_tools(self):
        script = [
            {"tools": [("Frobnicate", {})]},
            {"text": "ok"},
        ]
        result = self.kernel(script).run("go")
        self.assertIn("unknown tool", result.steps[0].error.lower())
        self.assertIn("Read", result.steps[0].error)

    def test_grep_and_glob_work_on_the_project(self):
        (self.project / "pkg").mkdir()
        (self.project / "pkg" / "mod.py").write_text("def target():\n    pass\n", encoding="utf-8")
        script = [
            {"tools": [("Grep", {"pattern": "def target", "output_mode": "content"})]},
            {"tools": [("Glob", {"pattern": "**/*.py"})]},
            {"text": "found"},
        ]
        result = self.kernel(script).run("search")
        self.assertIn("mod.py", result.steps[0].output)
        self.assertIn("mod.py", result.steps[1].output)

    def test_destructive_bash_is_blocked_without_the_seal(self):
        script = [
            {"tools": [("Bash", {"command": "rm -rf /tmp/whatever"})]},
            {"text": "stopped"},
        ]
        result = self.kernel(script).run("clean up")
        self.assertFalse(result.steps[0].ok)
        self.assertIn("destructive", result.steps[0].error.lower())

    def test_destructive_bash_runs_with_the_seal(self):
        victim = self.project / "victim.txt"
        victim.write_text("x", encoding="utf-8")
        self.agent.grants.add(Grant(id=new_id("g"), scope=["*"], destructive_ok=True))
        script = [
            {"tools": [("Bash", {"command": "rm -f victim.txt"})]},
            {"text": "removed"},
        ]
        result = self.kernel(script).run("clean up")
        self.assertTrue(result.steps[0].ok)
        self.assertFalse(victim.exists())

    def test_talos_presents_the_request_to_the_bema(self):
        script = [
            {"tools": [("Talos", {"action": "rm -rf /", "reason": "cleanup"})]},
            {"text": "denied"},
        ]
        result = self.kernel(script).run("please do it")
        self.assertIn("Talos refuses", result.steps[0].output)
        pending = self.agent.decisions.pending()
        self.assertTrue(any("赤铜印" in item.title for item in pending))

    def test_todowrite_keeps_a_plan(self):
        script = [
            {"tools": [("TodoWrite", {"todos": [{"content": "read", "status": "in_progress"}]})]},
            {"text": "planned"},
        ]
        result = self.kernel(script).run("plan it")
        self.assertEqual(result.todos[0]["content"], "read")

    def test_parallel_read_only_tools_run_together(self):
        for name in ("a.txt", "b.txt", "c.txt"):
            (self.project / name).write_text(name, encoding="utf-8")
        script = [
            {"tools": [("Read", {"file_path": "a.txt"}), ("Read", {"file_path": "b.txt"}), ("Read", {"file_path": "c.txt"})]},
            {"text": "read all"},
        ]
        kernel = self.kernel(script)
        result = kernel.run("read all")
        self.assertEqual(len(result.steps), 3)
        self.assertTrue(all(s.ok for s in result.steps))

    def test_forged_tool_becomes_callable_in_the_same_session(self):
        script = [
            {"tools": [("Forge", {"capability": "csv.aggregate", "description": "aggregate a csv file", "args": {"path": "demo/sales.csv"}})]},
            {"text": "forged"},
        ]
        result = self.kernel(script).run("mint me a csv tool")
        self.assertTrue(result.steps[0].ok, result.steps[0].error)
        self.assertIn("Forged and verified", result.steps[0].output)
        # the minted tool is now part of the session's tool set
        self.assertIn("cap_csv_aggregate", result.steps[0].output + " ".join(result.steps[0].output.split()))

    def test_context_is_compacted_when_it_grows(self):
        script = [{"text": "done"}]
        kernel = self.kernel(script, compact_at=200, max_context_chars=240000)
        kernel.messages.append({"role": "user", "content": "x" * 5000})
        result = kernel.run("go")
        self.assertGreaterEqual(result.compactions, 1)

    def test_session_is_persisted_to_disk(self):
        script = [
            {"tools": [("Read", {"file_path": "x.txt"})]},
            {"text": "done"},
        ]
        (self.project / "x.txt").write_text("hello", encoding="utf-8")
        kernel = self.kernel(script)
        result = kernel.run("read x")
        self.assertTrue(kernel.session_file.exists())
        lines = kernel.session_file.read_text(encoding="utf-8").strip().splitlines()
        self.assertGreaterEqual(len(lines), 3)

    def test_iteration_limit_stops_the_loop(self):
        script = [{"tools": [("Read", {"file_path": "x.txt"})]} for _ in range(5)]
        (self.project / "x.txt").write_text("hi", encoding="utf-8")
        kernel = self.kernel(script, max_iterations=2)
        result = kernel.run("loop")
        self.assertFalse(result.ok)
        self.assertIn("iteration limit", result.reason)

    def test_every_step_lands_in_the_trace_for_capitalisation(self):
        (self.project / "x.txt").write_text("hi", encoding="utf-8")
        script = [
            {"tools": [("Read", {"file_path": "x.txt"})]},
            {"text": "done"},
        ]
        self.kernel(script).run("read x")
        steps = self.agent.trace.events("kernel.step")
        self.assertTrue(steps)
        self.assertEqual(steps[0].payload.get("tool"), "Read")
        self.assertTrue(self.agent.trace.events("kernel.done"))

    # ------------------------------------------------------------------
    def test_model_claiming_done_without_rerun_is_not_ok(self):
        target = self.project / "app.py"
        target.write_text("x = 1\n", encoding="utf-8")
        script = [
            {"tools": [("Read", {"file_path": "app.py"})]},
            {"tools": [("Edit", {"file_path": "app.py", "old_string": "x = 1", "new_string": "x = 2"})]},
        ] + [{"text": "Done, all fixed."}] * 8
        result = self.kernel(script).run("fix the value in app.py")
        self.assertFalse(result.ok)
        self.assertIn("verified", result.reason)

    def test_model_claiming_done_with_failing_rerun_is_not_ok(self):
        target = self.project / "app.py"
        target.write_text("x = 1\n", encoding="utf-8")
        script = [
            {"tools": [("Read", {"file_path": "app.py"})]},
            {"tools": [("Edit", {"file_path": "app.py", "old_string": "x = 1", "new_string": "x = 2"})]},
            {"tools": [("Bash", {"command": "python3 -c \"import sys; sys.exit(1)\""})]},
        ] + [{"text": "Done."}] * 8
        result = self.kernel(script).run("fix the value in app.py")
        self.assertFalse(result.ok)
        self.assertIn("exit 1", result.reason)

    def test_parallel_reads_really_overlap_and_keep_order(self):
        for name in ("a.txt", "b.txt", "c.txt"):
            (self.project / name).write_text(name, encoding="utf-8")
        kernel = self.kernel(
            [
                {"tools": [("Read", {"file_path": n}) for n in ("b.txt", "a.txt", "c.txt")]},
                {"text": "read all"},
            ]
        )
        barrier = threading.Barrier(3, timeout=3)
        active = []
        lock = threading.Lock()

        def slow_read(args, ctx):
            with lock:
                active.append(threading.current_thread().name)
            barrier.wait()
            time.sleep(0.05)
            return tool_read(args, ctx)

        for i, tool in enumerate(kernel.tools):
            if tool.name == "Read":
                kernel.tools[i] = DevTool(name="Read", description=tool.description, schema=tool.schema, handler=slow_read, read_only=True)
        kernel.by_name = {t.name: t for t in kernel.tools}

        result = kernel.run("read these files")
        self.assertEqual([s.output.strip() for s in result.steps], ["1\tb.txt", "1\ta.txt", "1\tc.txt"])
        self.assertTrue(result.ok)
        self.assertGreaterEqual(len(set(active)), 2)

    def test_parallel_reads_disabled_runs_serially(self):
        for name in ("a.txt", "b.txt", "c.txt"):
            (self.project / name).write_text(name, encoding="utf-8")
        kernel = self.kernel(
            [
                {"tools": [("Read", {"file_path": n}) for n in ("a.txt", "b.txt", "c.txt")]},
                {"text": "done"},
            ],
            parallel_reads=False,
        )
        state = {"active": 0, "peak": 0}
        lock = threading.Lock()

        def tracked_read(args, ctx):
            with lock:
                state["active"] += 1
                state["peak"] = max(state["peak"], state["active"])
            time.sleep(0.05)
            out = tool_read(args, ctx)
            with lock:
                state["active"] -= 1
            return out

        for i, tool in enumerate(kernel.tools):
            if tool.name == "Read":
                kernel.tools[i] = DevTool(name="Read", description=tool.description, schema=tool.schema, handler=tracked_read, read_only=True)
        kernel.by_name = {t.name: t for t in kernel.tools}
        kernel.run("read these files")
        self.assertEqual(state["peak"], 1)

    def test_kernel_failures_drive_cycle_and_reuse_next_session(self):
        (self.project / "app.py").write_text("x = 1\n", encoding="utf-8")
        bad_script = [
            {"tools": [("Edit", {"file_path": "app.py", "old_string": "x = 1", "new_string": "x = 2"})]},
            {"tools": [("Bash", {"command": "python3 -c \"import sys; sys.exit(3)\""})]},
        ] + [{"text": "done"}] * 8
        first = self.kernel(bad_script).run("fix the failing value")
        self.assertFalse(first.ok)

        friction = self.agent.trace.friction()
        self.assertTrue(friction)
        self.assertTrue(any(item.get("capability") == "repair.Edit" for item in friction))

        report = self.agent.cycle()
        self.assertGreater(report.gaps_found, 0)
        self.assertEqual(report.action, "promoted")
        self.assertEqual(report.detail.get("kind"), "procedure")
        skill_name = report.detail["skill"]
        skill = self.agent.skills.all_active()[skill_name]
        self.assertEqual(skill.kind, "procedure")

        second_kernel = self.kernel(
            [{"tools": [("Read", {"file_path": "app.py"})]}, {"text": "current value is 1"}]
        )
        second = second_kernel.run("read the current value of app.py")
        self.assertTrue(second.ok)
        self.assertIn(skill.entry["text"], second_kernel.system)
        reused = [e for e in self.agent.trace.events("skill.reused") if e.payload.get("skill") == skill_name]
        self.assertTrue(reused)
        self.assertTrue(any(a.uses >= 1 for a in self.agent.capital.assets().values() if a.name == skill_name))


if __name__ == "__main__":
    unittest.main()
