"""The agent's hands: reading, changing and acting on the world."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core.agent import Agent  # noqa: E402
from agora.core.grants import Grant  # noqa: E402
from agora.core.util import new_id  # noqa: E402


def temp_home() -> Path:
    return Path(tempfile.mkdtemp(prefix="agora-hands-"))


class HandsTest(unittest.TestCase):
    def setUp(self):
        self.agent = Agent(temp_home(), name="hands")
        self.dir = Path(tempfile.mkdtemp(prefix="agora-work-"))
        self.file = self.dir / "notes.txt"

    def test_hands_are_installed_from_the_start(self):
        capabilities = self.agent.tools.capabilities()
        for expected in ("fs.read", "fs.write", "fs.edit", "fs.list", "fs.search", "fs.delete", "shell.run", "git.run"):
            self.assertIn(expected, capabilities)

    def test_read_returns_content(self):
        self.file.write_text("alpha\nbeta\n", encoding="utf-8")
        result = self.agent.run_capability("fs.read", {"path": str(self.file)})
        self.assertTrue(result["ok"])
        self.assertIn("alpha", result["output"])

    def test_write_creates_a_file(self):
        result = self.agent.run_capability("fs.write", {"path": str(self.file), "content": "hello\n"})
        self.assertTrue(result["ok"])
        self.assertEqual(self.file.read_text(encoding="utf-8"), "hello\n")

    def test_edit_changes_content(self):
        self.file.write_text("hello world\n", encoding="utf-8")
        result = self.agent.run_capability("fs.edit", {"path": str(self.file), "old": "world", "new": "agora"})
        self.assertTrue(result["ok"])
        self.assertEqual(self.file.read_text(encoding="utf-8"), "hello agora\n")

    def test_edit_refuses_ambiguous_or_missing_targets(self):
        self.file.write_text("dup\ndup\n", encoding="utf-8")
        missing = self.agent.run_capability("fs.edit", {"path": str(self.file), "old": "nope", "new": "x"})
        self.assertFalse(missing["ok"])
        self.assertIn("not found", missing["error"])

        ambiguous = self.agent.run_capability("fs.edit", {"path": str(self.file), "old": "dup", "new": "x"})
        self.assertFalse(ambiguous["ok"])
        self.assertIn("ambiguous", ambiguous["error"])

        self.file.write_text("dup\ndup\n", encoding="utf-8")
        forced = self.agent.run_capability("fs.edit", {"path": str(self.file), "old": "dup", "new": "x", "replace_all": True})
        self.assertTrue(forced["ok"])
        self.assertEqual(self.file.read_text(encoding="utf-8"), "x\nx\n")

    def test_search_finds_matches(self):
        self.file.write_text("needle here\nnothing\n", encoding="utf-8")
        result = self.agent.run_capability("fs.search", {"path": str(self.dir), "pattern": "needle"})
        self.assertTrue(result["ok"])
        self.assertIn("needle", result["output"])

    def test_list_shows_directory(self):
        self.file.write_text("x", encoding="utf-8")
        result = self.agent.run_capability("fs.list", {"path": str(self.dir)})
        self.assertTrue(result["ok"])
        self.assertIn("notes.txt", result["output"])

    def test_mutations_are_recorded_with_digests(self):
        self.file.write_text("before\n", encoding="utf-8")
        self.agent.run_capability("fs.edit", {"path": str(self.file), "old": "before", "new": "after"})
        mutations = self.agent.trace.events("mutation")
        self.assertEqual(len(mutations), 1)
        payload = mutations[0].payload
        self.assertEqual(payload["path"], str(self.file))
        self.assertTrue(payload["before"])
        self.assertTrue(payload["after"])
        self.assertNotEqual(payload["before"], payload["after"])

    def test_every_action_gets_a_receipt(self):
        self.file.write_text("x\n", encoding="utf-8")
        self.agent.run_capability("fs.read", {"path": str(self.file)})
        receipts = self.agent.receipts.receipts()
        self.assertTrue(receipts)
        self.assertEqual(receipts[-1].capability, "fs.read")


class AuthorizationTest(unittest.TestCase):
    def setUp(self):
        self.agent = Agent(temp_home(), name="hands")
        self.file = Path(tempfile.mkdtemp()) / "victim.txt"
        self.file.write_text("important\n", encoding="utf-8")

    def test_destructive_actions_are_blocked_by_default(self):
        result = self.agent.run_capability("fs.delete", {"path": str(self.file)})
        self.assertFalse(result["ok"])
        self.assertTrue(result.get("blocked"))
        self.assertTrue(self.file.exists())
        self.assertIn("授权", result["output"])

    def test_shell_is_destructive_too(self):
        result = self.agent.run_capability("shell.run", {"command": "echo hi"})
        self.assertFalse(result["ok"])
        self.assertTrue(result.get("blocked"))

    def test_explicit_grant_unlocks_destructive_actions(self):
        self.agent.grants.add(Grant(id=new_id("g"), scope=["*"], destructive_ok=True, notes="测试授权"))
        result = self.agent.run_capability("fs.delete", {"path": str(self.file)})
        self.assertTrue(result["ok"])
        self.assertFalse(self.file.exists())

    def test_blocked_action_is_surfaced_in_the_brief(self):
        self.agent.run_capability("fs.delete", {"path": str(self.file)})
        items = self.agent.brief()
        self.assertTrue(any(i.source == "deferral" for i in items))


class TaskLevelHandsTest(unittest.TestCase):
    """The planner has to route natural language to the right hand."""

    def setUp(self):
        self.agent = Agent(temp_home(), name="hands")
        self.file = Path(tempfile.mkdtemp()) / "todo.md"
        self.file.write_text("- [ ] write the report\n", encoding="utf-8")

    def test_read_task_uses_the_read_hand(self):
        result = self.agent.run_task("读取 %s" % self.file)
        self.assertTrue(result["ok"])
        self.assertEqual(result["tool"], "sys_fs_read")

    def test_edit_task_changes_the_file(self):
        result = self.agent.run_task("把 %s 里的「write」改成「finish」" % self.file)
        self.assertTrue(result["ok"])
        self.assertIn("finish", self.file.read_text(encoding="utf-8"))

    def test_write_task_creates_the_file(self):
        target = Path(tempfile.mkdtemp()) / "out.txt"
        result = self.agent.run_task("写入 %s 内容是「hello」" % target)
        self.assertTrue(result["ok"])
        self.assertIn("hello", target.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
