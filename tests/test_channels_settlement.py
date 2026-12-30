"""Channel intake and community settlement tests."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core.agent import Agent  # noqa: E402
from agora.core.channels import FileChannel  # noqa: E402

CSV = Path(__file__).resolve().parents[1] / "demo" / "sales.csv"


def temp_home() -> Path:
    return Path(tempfile.mkdtemp(prefix="agora-test5-"))


class ChannelTest(unittest.TestCase):
    def _channel(self) -> tuple:
        root = Path(tempfile.mkdtemp(prefix="agora-chan-"))
        inbox = root / "inbox.jsonl"
        outbox = root / "outbox.jsonl"
        inbox.write_text(
            json.dumps({"id": "m1", "text": "统计 %s 各地区销售额" % CSV, "from": "linbo"}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return FileChannel(inbox, outbox), inbox, outbox

    def test_message_from_channel_is_executed_and_answered(self):
        channel, inbox, outbox = self._channel()
        agent = Agent(temp_home(), name="t")
        handled = agent.handle_channel(channel)
        self.assertEqual(len(handled), 1)
        self.assertTrue(handled[0]["outcome"]["ok"])

        replies = [json.loads(line) for line in outbox.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len(replies), 1)
        self.assertEqual(replies[0]["to"], "linbo")
        self.assertTrue(replies[0]["text"].startswith("完成"))

    def test_same_message_is_not_handled_twice(self):
        channel, inbox, outbox = self._channel()
        agent = Agent(temp_home(), name="t")
        agent.handle_channel(channel)
        self.assertEqual(agent.handle_channel(channel), [])

    def test_risky_request_is_escalated_in_the_reply(self):
        root = Path(tempfile.mkdtemp(prefix="agora-chan-"))
        inbox = root / "inbox.jsonl"
        outbox = root / "outbox.jsonl"
        inbox.write_text(
            json.dumps({"id": "m2", "text": "把 %s 发邮件给客户" % CSV, "from": "linbo"}, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        agent = Agent(temp_home(), name="t")
        handled = agent.handle_channel(FileChannel(inbox, outbox))
        reply = handled[0]["reply"]
        self.assertTrue(reply.startswith("需要你确认"))

        replies = [json.loads(line) for line in outbox.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.assertEqual(len(replies), 1)

    def test_channel_work_is_traced(self):
        channel, inbox, outbox = self._channel()
        agent = Agent(temp_home(), name="t")
        agent.handle_channel(channel)
        self.assertEqual(agent.trace.count("channel.message"), 1)
        self.assertEqual(agent.trace.count("channel.reply"), 1)


class SettlementTest(unittest.TestCase):
    def test_contributions_are_scored_and_settled(self):
        shared = Path(tempfile.mkdtemp(prefix="agora-shared-"))
        author = Agent(temp_home(), name="author", community_home=shared)
        reader = Agent(temp_home(), name="reader", community_home=shared)

        author.run_task("统计 %s 各地区销售额" % CSV)
        author.cycle()
        reader.install_capability("auto_csv_aggregate", 1)
        reader.run_task("统计 %s 各地区销售额" % CSV)

        board = reader.community.leaderboard()
        self.assertEqual(len(board), 2)
        self.assertTrue(all("score" in row for row in board))

        settlement = reader.community.settle("author")
        self.assertIn("score", settlement)
        self.assertEqual(len(reader.community.settlements()), 1)

        report = reader.community.governance_report()
        self.assertIn("quarantined", report)
        self.assertIn("leaderboard", report)
        self.assertIn("reader", report["unsettled"])
        self.assertNotIn("author", report["unsettled"])


if __name__ == "__main__":
    unittest.main()
