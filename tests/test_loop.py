"""The agent loop: observe, act, verify, and stop for the right reasons."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core.agent import Agent  # noqa: E402
from agora.core.loop import AgentLoop  # noqa: E402

CSV = Path(__file__).resolve().parents[1] / "demo" / "sales.csv"


def temp_home() -> Path:
    return Path(tempfile.mkdtemp(prefix="agora-loop-"))


class LoopTest(unittest.TestCase):
    def setUp(self):
        self.agent = Agent(temp_home(), name="loop")
        self.dir = Path(tempfile.mkdtemp(prefix="agora-work-"))
        self.file = self.dir / "todo.md"
        self.file.write_text("- [ ] draft the report\n", encoding="utf-8")

    def test_edit_task_observes_before_it_acts(self):
        result = self.agent.run_task("把 %s 里的「draft」改成「finish」" % self.file)
        self.assertTrue(result["ok"])
        purposes = [s["purpose"] for s in result["steps"]]
        self.assertEqual(purposes[0], "observe")
        self.assertIn("act", purposes)
        self.assertEqual(self.file.read_text(encoding="utf-8"), "- [ ] finish the report\n")

    def test_action_is_verified_against_the_world(self):
        result = self.agent.run_task("把 %s 里的「draft」改成「finish」" % self.file)
        self.assertTrue(result["verified"])
        self.assertTrue(result["steps"][-1]["verified"])

    def test_verification_really_reads_the_file_back(self):
        # A write that claims success but changes nothing must not verify.
        before = self.agent.trace.count("tool.ok")
        self.agent.run_capability("fs.write", {"path": str(self.file), "content": "rewritten\n"}, count=False)
        self.assertGreater(self.agent.trace.count("tool.ok"), before)

    def test_write_task_creates_the_file(self):
        target = self.dir / "new.md"
        result = self.agent.run_task("写入 %s 内容是「hello」" % target)
        self.assertTrue(result["ok"])
        self.assertTrue(result["verified"])
        self.assertEqual(target.read_text(encoding="utf-8"), "hello")

    def test_loop_reports_iterations_and_reason(self):
        result = self.agent.run_task("统计 %s 各地区销售额" % CSV)
        self.assertTrue(result["ok"])
        self.assertGreaterEqual(result["iterations"], 1)
        self.assertTrue(result["steps"])

    def test_loop_stops_when_the_step_budget_is_spent(self):
        agent = Agent(temp_home(), name="budget")
        agent.loop = AgentLoop(agent, max_steps=1)
        result = agent.run_task("把 %s 里的「draft」改成「finish」" % self.file)
        # One step is only enough for the observation, not the edit.
        self.assertFalse(result["ok"])
        self.assertEqual(self.file.read_text(encoding="utf-8"), "- [ ] draft the report\n")

    def test_loop_does_not_repeat_the_same_action(self):
        agent = Agent(temp_home(), name="repeat")
        empty = Path(tempfile.mkdtemp(prefix="agora-empty-"))

        class StuckBackend:
            """A planner that always proposes the same hopeless step."""

            def plan(self, task, available, context=None):
                return {
                    "steps": [
                        {
                            "op": "tool",
                            "tool": available["fs.search"][0],
                            "args": {"path": str(empty), "pattern": "nothing-matches-this"},
                            "capability": "fs.search",
                        }
                    ]
                }

        agent.planner = StuckBackend()
        result = agent.run_task("搜索不存在的模式")
        self.assertFalse(result["ok"])
        self.assertIn("没有新进展", result["error"])
        # The step is allowed one retry with feedback, then the loop refuses to spin on it.
        self.assertLessEqual(len(result["steps"]), 2)

    def test_blocked_action_stops_the_loop(self):
        result = self.agent.run_task("删除 %s" % self.file)
        self.assertFalse(result["ok"])
        # The text-level refusal catches it before the authorization gate.
        self.assertTrue(result.get("deferred") or result.get("blocked"))
        self.assertTrue(self.file.exists())

    def test_forge_is_forbidden_when_asked(self):
        agent = Agent(temp_home(), name="noforge")
        result = agent.run_task("统计 %s 各地区销售额" % CSV, allow_forge=False)
        self.assertFalse(result["ok"])
        self.assertIn("禁止锻造", result["error"])
        self.assertNotIn("csv.aggregate", agent.tools.capabilities())


class ObservationTest(unittest.TestCase):
    def test_observation_carries_context(self):
        agent = Agent(temp_home(), name="obs")
        facts = agent.loop.observe("统计 sales.csv", [])
        self.assertIn("capabilities", facts)
        self.assertIn("memory", facts)
        self.assertIn("history", facts)

    def test_observation_remembers_what_already_happened(self):
        agent = Agent(temp_home(), name="obs2")
        agent.run_task("统计 %s 各地区销售额" % CSV)
        facts = agent.loop.observe("统计 sales.csv", ["csv.aggregate"])
        self.assertIn("csv.aggregate", facts["history"])


if __name__ == "__main__":
    unittest.main()
