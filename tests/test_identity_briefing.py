"""Identity, receipts, refusal policy and decision brief tests."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core.agent import Agent  # noqa: E402
from agora.core.briefing import RefusalEngine  # noqa: E402
from agora.core.identity import Identity  # noqa: E402
from agora.core.obligations import Obligation  # noqa: E402
from agora.core.util import now  # noqa: E402

CSV = Path(__file__).resolve().parents[1] / "demo" / "sales.csv"


def temp_home() -> Path:
    return Path(tempfile.mkdtemp(prefix="agora-test2-"))


class IdentityTest(unittest.TestCase):
    def test_identity_is_stable_and_credential_verifies(self):
        root = temp_home()
        identity = Identity(root, name="a")
        again = Identity(root, name="a")
        self.assertEqual(identity.agent_id, again.agent_id)

        credential = identity.credential(scopes=["csv.aggregate"])
        self.assertTrue(identity.verify_credential(credential))

        tampered = dict(credential)
        tampered["scopes"] = ["*"]
        self.assertFalse(identity.verify_credential(tampered))

    def test_credential_states_how_it_can_be_verified(self):
        identity = Identity(temp_home(), name="a")
        credential = identity.credential()
        self.assertIn(credential["key"]["verifiable_by"], ("public_key", "shared_secret"))
        self.assertEqual(credential["agent_id"], identity.agent_id)


class RefusalEngineTest(unittest.TestCase):
    def test_normal_action_is_allowed(self):
        engine = RefusalEngine()
        decision = engine.evaluate("统计 sales.csv 各地区销售额")
        self.assertEqual(decision.decision, "act")

    def test_high_risk_action_is_deferred(self):
        engine = RefusalEngine()
        decision = engine.evaluate("把报表发邮件给客户")
        self.assertEqual(decision.decision, "defer")
        self.assertTrue(decision.alternatives)

    def test_policy_can_decline(self):
        engine = RefusalEngine({"decline_patterns": ["骚扰"]})
        decision = engine.evaluate("批量骚扰陌生人")
        self.assertEqual(decision.decision, "decline")

    def test_cost_above_budget_is_deferred(self):
        engine = RefusalEngine({"max_auto_cost": 0.5})
        self.assertEqual(engine.evaluate("买一份大报告", cost=2.0).decision, "defer")
        self.assertEqual(engine.evaluate("买一份小报告", cost=0.1).decision, "act")


class ReceiptTest(unittest.TestCase):
    def test_task_produces_signed_receipt(self):
        agent = Agent(temp_home(), name="t")
        result = agent.run_task("统计 %s 各地区销售额" % CSV)
        self.assertTrue(result["ok"])

        receipts = agent.receipts.receipts()
        self.assertEqual(len(receipts), 1)
        verification = agent.verify_receipts()
        self.assertTrue(verification["chain_valid"])
        self.assertTrue(verification["signatures_valid"])

    def test_replays_do_not_pollute_the_receipt_ledger(self):
        agent = Agent(temp_home(), name="t")
        agent.run_task("统计 %s 各地区销售额" % CSV)
        agent.cycle()
        self.assertEqual(len(agent.receipts.receipts()), 1)

    def test_tampered_receipt_breaks_the_chain(self):
        agent = Agent(temp_home(), name="t")
        agent.run_task("统计 %s 各地区销售额" % CSV)
        path = agent.receipts.path
        lines = path.read_text(encoding="utf-8").splitlines()
        lines[0] = lines[0].replace('"action": "', '"action": "x', 1)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertFalse(agent.verify_receipts()["chain_valid"])


class AgentRefusalTest(unittest.TestCase):
    def test_risky_task_is_handed_to_the_human(self):
        agent = Agent(temp_home(), name="t")
        result = agent.run_task("把 %s 发邮件给客户" % CSV)
        self.assertFalse(result["ok"])
        self.assertTrue(result.get("deferred"))
        self.assertTrue(agent.trace.events("action.deferred"))

    def test_refused_action_surfaces_in_the_brief(self):
        agent = Agent(temp_home(), name="t")
        agent.run_task("把 %s 发邮件给客户" % CSV)
        items = agent.brief()
        self.assertTrue(items)
        self.assertEqual(items[0].source, "deferral")
        self.assertIn("待你拍板", items[0].title)


class BriefTest(unittest.TestCase):
    def _agent_with_obligations(self, count: int = 4) -> Agent:
        agent = Agent(temp_home(), name="t")
        for index in range(count):
            agent.obligations.add(
                Obligation(
                    id="obl-%d" % index,
                    promisor="agora",
                    promisee="human",
                    deliverable="交付 %d" % index,
                    due=now() + (index + 1) * 3600,
                )
            )
        return agent

    def test_brief_is_capped_and_ordered(self):
        agent = self._agent_with_obligations(4)
        items = agent.brief(limit=3)
        self.assertEqual(len(items), 3)
        deadlines = [i.deadline for i in items if i.deadline is not None]
        self.assertEqual(deadlines, sorted(deadlines))

    def test_breached_obligation_outranks_the_rest(self):
        agent = self._agent_with_obligations(2)
        agent.obligations.add(
            Obligation(
                id="obl-late",
                promisor="agora",
                promisee="human",
                deliverable="过期交付",
                due=now() - 100,
            )
        )
        agent.obligations.check_breaches()
        items = agent.brief(limit=3)
        self.assertEqual(items[0].source, "breach")

    def test_rejection_is_remembered_and_not_asked_again(self):
        agent = self._agent_with_obligations(2)
        items = agent.brief(limit=3)
        target = items[0]
        answer = agent.respond(target.id, "reject", note="这事不重要")
        self.assertTrue(answer["remembered"])

        memory_texts = [m.text for m in agent.memory.list()]
        self.assertTrue(any("不要再主动提议" in text for text in memory_texts))

        later = agent.brief(limit=3)
        self.assertNotIn(target.id, [i.id for i in later])


if __name__ == "__main__":
    unittest.main()
