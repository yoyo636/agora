"""Long-horizon goals and community exchange tests."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core.agent import Agent  # noqa: E402

CSV = Path(__file__).resolve().parents[1] / "demo" / "sales.csv"


def temp_home() -> Path:
    return Path(tempfile.mkdtemp(prefix="agora-test3-"))


class GoalTest(unittest.TestCase):
    def _agent(self) -> Agent:
        return Agent(temp_home(), name="t")

    def test_goal_advances_by_itself(self):
        agent = self._agent()
        goal = agent.create_goal(
            title="把销售数据跑通",
            milestones=["统计 %s 各地区销售额" % CSV],
            autonomy=2,
            budget=5.0,
        )
        outcome = agent.advance_goal(goal.id)
        self.assertEqual(outcome["outcome"], "advanced")
        self.assertEqual(agent.goals.get(goal.id).progress, 1.0)
        self.assertGreater(agent.goals.get(goal.id).spent, 0)

    def test_low_autonomy_only_proposes(self):
        agent = self._agent()
        goal = agent.create_goal(
            title="只提议不执行",
            milestones=["统计 %s 各地区销售额" % CSV],
            autonomy=1,
        )
        outcome = agent.advance_goal(goal.id)
        self.assertEqual(outcome["outcome"], "proposed")
        self.assertEqual(agent.goals.get(goal.id).done, [])

    def test_budget_exhaustion_pauses_and_asks(self):
        agent = self._agent()
        goal = agent.create_goal(
            title="预算有限",
            milestones=["统计 %s 各地区销售额" % CSV],
            autonomy=2,
            budget=0.05,
        )
        outcome = agent.advance_goal(goal.id, step_cost=0.1)
        self.assertEqual(outcome["outcome"], "paused_budget")
        self.assertEqual(agent.goals.get(goal.id).status, "paused")
        self.assertTrue(any(i.source == "goal" for i in agent.decisions.items()))

    def test_completed_goal_leaves_an_artifact(self):
        agent = self._agent()
        goal = agent.create_goal(
            title="单步目标",
            milestones=["统计 %s 各地区销售额" % CSV],
            autonomy=2,
        )
        agent.advance_goal(goal.id)
        self.assertEqual(agent.goals.get(goal.id).status, "achieved")
        self.assertTrue(list(agent.artifacts.glob("*.md")))

    def test_blocked_milestone_becomes_a_decision(self):
        agent = self._agent()
        goal = agent.create_goal(
            title="受阻目标",
            milestones=["把 %s 发邮件给客户" % CSV],
            autonomy=2,
        )
        outcome = agent.advance_goal(goal.id)
        self.assertEqual(outcome["outcome"], "blocked")
        self.assertIn("item", outcome)


class CommunityExchangeTest(unittest.TestCase):
    def test_one_agent_forges_another_installs(self):
        shared = Path(tempfile.mkdtemp(prefix="agora-community-"))
        author = Agent(temp_home(), name="author", community_home=shared)
        reader = Agent(temp_home(), name="reader", community_home=shared)

        # The author has no tools and forges one by running a task.
        self.assertTrue(author.run_task("统计 %s 各地区销售额" % CSV)["ok"])
        author.cycle()
        self.assertIn("auto_csv_aggregate", author.skills.all_active())

        # The skill and its code are in the shared market.
        listings = author.community.listings()
        self.assertTrue(listings)
        artifacts = author.community.artifacts()
        self.assertTrue(artifacts)

        # The reader starts with hands but no domain capability.
        self.assertNotIn("csv.aggregate", reader.tools.capabilities())
        tool = reader.install_capability("auto_csv_aggregate", 1)
        self.assertIsNotNone(tool)
        self.assertIn("csv.aggregate", reader.tools.capabilities())

        result = reader.run_task("统计 %s 各地区销售额" % CSV)
        self.assertTrue(result["ok"])
        self.assertEqual(reader.trace.count("tool.needed"), 0)

        members = reader.community.members()
        self.assertIn("author", members)
        self.assertIn("reader", members)

        # Using someone else's capability credits the publisher.
        self.assertGreater(members["author"].reputation, 0)
        self.assertGreater(members["reader"].reputation, 0)
        # And it becomes the reader's own capital.
        self.assertGreater(reader.capital.capital(), 0)


if __name__ == "__main__":
    unittest.main()
