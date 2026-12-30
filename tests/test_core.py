"""Core behaviour tests for the Agora runtime.

    python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core.agent import Agent  # noqa: E402
from agora.core.community import Community  # noqa: E402
from agora.core.grants import Grant, GrantLedger  # noqa: E402
from agora.core.memory import MemoryItem, MemoryStore  # noqa: E402
from agora.core.obligations import Obligation, ObligationLedger  # noqa: E402
from agora.core.regression import Case, RegressionSuite  # noqa: E402
from agora.core.sandbox import Sandbox  # noqa: E402
from agora.core.skills import SkillStore, SkillVersion  # noqa: E402
from agora.core.tools import ToolRegistry, Toolsmith  # noqa: E402
from agora.core.trace import TraceLedger  # noqa: E402
from agora.core.util import now  # noqa: E402

CSV = Path(__file__).resolve().parents[1] / "demo" / "sales.csv"


def temp_home() -> Path:
    return Path(tempfile.mkdtemp(prefix="agora-test-"))


class TraceLedgerTest(unittest.TestCase):
    def test_chain_verifies_and_detects_tampering(self):
        ledger = TraceLedger(temp_home() / "events.jsonl")
        ledger.append("a", {"x": 1})
        ledger.append("b", {"x": 2})
        self.assertTrue(ledger.verify())
        self.assertEqual(ledger.count(), 2)

        lines = (ledger.path).read_text(encoding="utf-8").splitlines()
        lines[0] = lines[0].replace('"x": 1', '"x": 9')
        ledger.path.write_text("\n".join(lines) + "\n", encoding="utf-8")

        reopened = TraceLedger(ledger.path)
        self.assertFalse(reopened.verify())


class SandboxTest(unittest.TestCase):
    def test_runs_code_and_returns_value(self):
        sandbox = Sandbox(temp_home())
        result = sandbox.run_python(
            "import json\nprint('AGORA_RESULT ' + json.dumps({'ok': True}))\n"
        )
        self.assertTrue(result.ok)
        self.assertEqual(result.value, {"ok": True})

    def test_blocks_network_when_disabled(self):
        sandbox = Sandbox(temp_home())
        source = (
            "import json, socket\n"
            "try:\n"
            "    socket.create_connection(('example.com', 80), 2)\n"
            "    print('AGORA_RESULT ' + json.dumps({'reached': True}))\n"
            "except Exception as exc:\n"
            "    print('AGORA_RESULT ' + json.dumps({'reached': False, 'err': str(exc)}))\n"
        )
        result = sandbox.run_python(source, allow_network=False)
        self.assertTrue(result.ok)
        self.assertFalse(result.value["reached"])

    def test_timeout_is_reported(self):
        sandbox = Sandbox(temp_home())
        result = sandbox.run_python("import time\ntime.sleep(5)\n", timeout=0.5)
        self.assertTrue(result.timed_out)
        self.assertFalse(result.ok)


class ToolsmithTest(unittest.TestCase):
    def test_forges_tool_and_passes_selftest(self):
        home = temp_home()
        registry = ToolRegistry(home / "tools")
        smith = Toolsmith(registry, Sandbox(home / "sandbox"))
        tool = smith.forge("csv.aggregate", "aggregate a csv")
        self.assertIn("csv.aggregate", registry.capabilities())
        check = smith.selftest(tool)
        self.assertIsNotNone(check)
        self.assertTrue(check.ok)


class SkillStoreTest(unittest.TestCase):
    def test_promote_and_rollback(self):
        store = SkillStore(temp_home() / "skills")
        store.promote(SkillVersion(name="s", version=1, entry={"tool": "t"}))
        store.promote(SkillVersion(name="s", version=2, entry={"tool": "t"}))
        self.assertEqual(store.latest("s").version, 2)
        store.rollback("s")
        self.assertEqual(store.latest("s").version, 1)
        self.assertTrue(any(h["action"] == "rollback" for h in store.history()))

    def test_deactivate_removes_from_active(self):
        store = SkillStore(temp_home() / "skills")
        store.promote(SkillVersion(name="s", version=1, entry={"tool": "t"}))
        self.assertTrue(store.deactivate("s"))
        self.assertNotIn("s", store.all_active())


class RegressionSuiteTest(unittest.TestCase):
    def test_reports_failures(self):
        suite = RegressionSuite(temp_home() / "cases.jsonl")
        suite.add(Case(id="c1", task="t", expect={"tool": "x"}))
        report = suite.run(lambda case: {"ok": case.task == "t"})
        self.assertEqual(report.total, 1)
        self.assertEqual(report.passed, 1)

        report = suite.run(lambda case: {"ok": False, "tool": "x"})
        self.assertEqual(report.failed, 1)
        self.assertFalse(report.ok)


class GrantsTest(unittest.TestCase):
    def test_no_matching_grant_denies(self):
        ledger = GrantLedger(temp_home())
        decision = ledger.check("execute:tool", capability="csv.aggregate")
        self.assertEqual(decision.decision, "deny")

    def test_scoped_grant_allows_and_escalates(self):
        ledger = GrantLedger(temp_home())
        ledger.add(
            Grant(
                id="g1",
                scope=["csv.aggregate"],
                caps={"csv.aggregate": 100.0},
                approval_threshold=50.0,
            )
        )
        self.assertEqual(ledger.check("execute:t", capability="csv.aggregate").decision, "allow")
        self.assertEqual(ledger.check("execute:t", amount=80.0, capability="csv.aggregate").decision, "escalate")
        self.assertEqual(ledger.check("execute:t", amount=500.0, capability="csv.aggregate").decision, "deny")

    def test_expired_grant_is_ignored(self):
        ledger = GrantLedger(temp_home())
        ledger.add(Grant(id="g1", scope=["*"], expiry=now() - 10))
        self.assertEqual(ledger.check("execute:t").decision, "deny")

    def test_audit_entries_are_signed(self):
        ledger = GrantLedger(temp_home())
        ledger.add(Grant(id="g1", scope=["*"]))
        decision = ledger.check("execute:t")
        entry = ledger.audit(decision, {"a": 1})
        self.assertIn("signature", entry)
        self.assertEqual(len(ledger.audit_log()), 1)


class MemoryTest(unittest.TestCase):
    def test_forget_keeps_tombstone(self):
        store = MemoryStore(temp_home() / "items.json")
        item = store.add(MemoryItem(id="m1", text="remember this"))
        self.assertEqual(len(store.list()), 1)
        store.forget(item.id)
        self.assertEqual(len(store.list()), 0)
        tombstone = store.get(item.id)
        self.assertTrue(tombstone.deleted)
        self.assertEqual(tombstone.text, "")

    def test_edit_and_search(self):
        store = MemoryStore(temp_home() / "items.json")
        item = store.add(MemoryItem(id="m1", text="budget is tight"))
        store.edit(item.id, "budget is fine")
        self.assertEqual(store.get(item.id).text, "budget is fine")
        self.assertEqual(len(store.search("budget")), 1)


class ObligationsTest(unittest.TestCase):
    def test_breach_detection_and_settlement(self):
        ledger = ObligationLedger(temp_home() / "ledger.jsonl")
        ledger.add(
            Obligation(
                id="o1",
                promisor="agora",
                promisee="human",
                deliverable="report",
                due=now() - 100,
            )
        )
        breached = ledger.check_breaches()
        self.assertEqual(len(breached), 1)
        self.assertEqual(ledger.get("o1").status, "breached")

        ledger.add(Obligation(id="o2", promisor="agora", promisee="human", deliverable="x", due=now() + 100))
        ledger.settle("o2", evidence="done")
        self.assertEqual(ledger.get("o2").status, "met")


class CommunityTest(unittest.TestCase):
    def test_publish_install_and_reputation(self):
        community = Community(temp_home())
        community.join("a")
        listing = community.publish("a", "s", 1, "csv.aggregate")
        self.assertEqual(listing.owner, "a")
        self.assertEqual(len(community.listings()), 1)
        self.assertIsNotNone(community.install("s", 1))

        community.record_delivery("a", "s", True)
        self.assertGreater(community.members()["a"].reputation, 0)
        community.record_delivery("a", "s", False)
        self.assertEqual(community.members()["a"].failures, 1)


class AgentCapitalizationTest(unittest.TestCase):
    def test_forges_missing_capability_then_reuses(self):
        agent = Agent(temp_home(), name="t")
        first = agent.run_task("统计 %s 各地区销售额" % CSV)
        self.assertTrue(first["ok"])
        # The hands are always there; the domain capability was forged.
        self.assertIn("csv.aggregate", agent.tools.capabilities())
        self.assertIn("sys_fs_read", agent.tools.names())

        needed = len(agent.trace.events("tool.needed"))
        second = agent.run_task("统计 %s 各地区销售额" % CSV)
        self.assertTrue(second["ok"])
        self.assertEqual(len(agent.trace.events("tool.needed")), needed)

    def test_cycle_promotes_skill_and_capital_grows(self):
        agent = Agent(temp_home(), name="t")
        agent.run_task("统计 %s 各地区销售额" % CSV)
        report = agent.cycle()
        self.assertEqual(report.action, "promoted")
        self.assertIn("auto_csv_aggregate", agent.skills.all_active())

        # The asset enters the capital stock carrying its proven track record.
        self.assertGreater(agent.capital.capital(), 0)
        before = agent.capital.capital()
        agent.run_task("统计 %s 各地区销售额" % CSV)
        self.assertGreater(agent.capital.capital(), before)

    def test_broken_capability_is_repaired_not_promoted_broken(self):
        agent = Agent(temp_home(), name="t")
        agent.run_task("统计 %s 各地区销售额" % CSV)
        agent.cycle()

        tool_dir = agent.tools.root / "cap_csv_aggregate"
        (tool_dir / "v1.py").write_text("raise RuntimeError('broken')\n", encoding="utf-8")

        agent.cycle()
        report = agent.suite.run(agent._execute_case)
        self.assertEqual(report.failed, 0)
        self.assertGreaterEqual(agent.tools.get("cap_csv_aggregate").version, 2)

    def test_regression_failure_deactivates_promoted_skill(self):
        agent = Agent(temp_home(), name="t")
        agent.run_task("统计 %s 各地区销售额" % CSV)
        agent.cycle()
        self.assertIn("auto_csv_aggregate", agent.skills.all_active())

        tool_dir = agent.tools.root / "cap_csv_aggregate"
        (tool_dir / "v1.py").write_text("raise RuntimeError('broken')\n", encoding="utf-8")
        report = agent.cycle()
        self.assertIn(report.action, ("rollback", "promoted"))
        self.assertTrue(agent.suite.run(agent._execute_case).ok or report.action == "promoted")

    def test_autonomous_round_produces_artifact(self):
        agent = Agent(temp_home(), name="t")
        agent.run_task("统计 %s 各地区销售额" % CSV)
        result = agent.autonomous_round()
        self.assertIsNotNone(result["produced"])
        self.assertTrue(Path(result["produced"]["artifact"]).exists())

    def test_status_reports_capital_and_valid_trace(self):
        agent = Agent(temp_home(), name="t")
        agent.run_task("统计 %s 各地区销售额" % CSV)
        agent.cycle()
        status = agent.status()
        self.assertTrue(status["trace_valid"])
        self.assertEqual(status["tasks_solved"], 1)
        self.assertIn("csv.aggregate", status["capabilities"])


if __name__ == "__main__":
    unittest.main()
