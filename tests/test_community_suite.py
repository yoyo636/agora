"""Community-wide shared regression suite, quarantine, and health."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core.agent import Agent  # noqa: E402
from agora.core.llm import ShellCoder  # noqa: E402

CSV = Path(__file__).resolve().parents[1] / "demo" / "sales.csv"


def temp_home() -> Path:
    return Path(tempfile.mkdtemp(prefix="agora-test4-"))


def pair() -> tuple:
    shared = Path(tempfile.mkdtemp(prefix="agora-shared-"))
    author = Agent(temp_home(), name="author", community_home=shared)
    reader = Agent(temp_home(), name="reader", community_home=shared)
    return shared, author, reader


class SharedSuiteTest(unittest.TestCase):
    def test_capability_is_published_with_its_proof_cases(self):
        shared, author, reader = pair()
        author.run_task("统计 %s 各地区销售额" % CSV)
        author.cycle()

        cases = reader.community.shared_suite("csv.aggregate")
        self.assertTrue(cases)
        self.assertEqual(cases[0]["owner"], "author")

    def test_install_passes_only_after_community_proof(self):
        shared, author, reader = pair()
        author.run_task("统计 %s 各地区销售额" % CSV)
        author.cycle()

        tool = reader.install_capability("auto_csv_aggregate", 1)
        self.assertIsNotNone(tool)
        health = reader.community.health()
        self.assertTrue(health)
        self.assertEqual(reader.community.unhealthy_members(), [])

    def test_broken_publisher_is_visible_to_everyone(self):
        shared, author, reader = pair()
        author.run_task("统计 %s 各地区销售额" % CSV)
        author.cycle()

        # The publisher's local files changing later must NOT affect the
        # market: the frozen artifact is the contract.
        broken = author.tools.root / "cap_csv_aggregate" / "v1.py"
        broken.write_text("raise RuntimeError('broken')\n", encoding="utf-8")
        report = reader.verify_shared_suite("csv.aggregate")
        self.assertEqual(report["failed"], 0)
        self.assertNotIn("author", report["unhealthy"])

        # Shipping broken code to the market, on the other hand, is visible.
        broken.parent.joinpath("v2.py").write_text("raise RuntimeError('broken')\n", encoding="utf-8")
        import shutil

        shutil.copy(str(author.tools.root / "cap_csv_aggregate" / "v1.json"), str(author.tools.root / "cap_csv_aggregate" / "v2.json"))
        author.community.publish_artifact("author", "auto_csv_aggregate", 1, author.tools.get("cap_csv_aggregate"))
        # overwrite the market's source directly with the broken code
        market_src = reader.community.root / "artifacts" / "auto_csv_aggregate" / "v1.py"
        market_src.write_text("raise RuntimeError('broken')\n", encoding="utf-8")

        report = reader.verify_shared_suite("csv.aggregate")
        self.assertGreater(report["failed"], 0)
        self.assertIn("author", report["unhealthy"])

    def test_capability_that_fails_the_suite_is_quarantined(self):
        shared, author, reader = pair()
        author.run_task("统计 %s 各地区销售额" % CSV)
        author.cycle()

        # The publisher ships code that does not pass the proof cases.
        market_src = reader.community.root / "artifacts" / "auto_csv_aggregate" / "v1.py"
        market_src.write_text("raise RuntimeError('broken')\n", encoding="utf-8")

        tool = reader.install_capability("auto_csv_aggregate", 1)
        self.assertIsNone(tool)
        self.assertTrue(reader.community.is_quarantined("auto_csv_aggregate", 1))
        self.assertNotIn("csv.aggregate", reader.tools.capabilities())

    def test_quarantined_capability_cannot_be_installed(self):
        shared, author, reader = pair()
        author.run_task("统计 %s 各地区销售额" % CSV)
        author.cycle()
        reader.community.quarantine("auto_csv_aggregate", 1, "手动隔离")
        self.assertIsNone(reader.install_capability("auto_csv_aggregate", 1))
        self.assertNotIn("csv.aggregate", reader.tools.capabilities())


class CoderTest(unittest.TestCase):
    def test_shell_coder_produces_a_tool_from_a_command(self):
        source = (
            "import json, sys\n"
            "print('AGORA_RESULT ' + json.dumps({'rows': [], 'count': 0}))\n"
        )
        command = "cat " + str(Path(__file__).resolve().parent / "fixtures" / "coder.py")
        coder = ShellCoder(command)
        agent = Agent(temp_home(), name="t", coder=coder)
        tool = agent.toolsmith.forge("custom.thing", "a custom capability")
        self.assertIn("custom.thing", tool.capabilities)
        self.assertIn("AGORA_RESULT", tool.source)


if __name__ == "__main__":
    unittest.main()
