"""Training arena: task contract, oracle isolation, and scripted end-to-end runs."""

from __future__ import annotations

import shutil
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from training import harness  # noqa: E402


class ArenaContractTest(unittest.TestCase):
    def test_tasks_are_well_formed(self):
        tasks = harness.load_tasks()
        self.assertGreaterEqual(len(tasks), 9)
        seen = set()
        for task in tasks:
            self.assertNotIn(task.id, seen)
            seen.add(task.id)
            self.assertIn(task.domain, ("blender", "game", "backend"))
            self.assertTrue(task.prompt.strip())
            self.assertTrue(task.oracle_script.exists(), "%s has no oracle.py" % task.id)
            self.assertTrue(task.requires, "%s must declare its tool requirements" % task.id)
            self.assertTrue(task.oracle, "%s must declare an oracle argv" % task.id)

    def test_oracle_is_not_inside_the_agent_workspace(self):
        for task in harness.load_tasks():
            if task.seed_dir.exists():
                self.assertFalse((task.seed_dir / "oracle.py").exists(), "%s leaks its oracle into seed/" % task.id)
            for item in task.golden_dir.rglob("*") if task.golden_dir.exists() else []:
                if item.is_file():
                    self.assertNotIn("oracle", item.name)

    def test_scripted_runner_needs_golden(self):
        tasks = harness.load_tasks(domain="backend")
        task = next(t for t in tasks if t.id == "k01_idempotent_charges")
        self.assertTrue(task.has_golden())
        workdir = harness.prepare_workspace(task)
        try:
            record = harness.evaluate_task(task, harness.ScriptedRunner())
            self.assertEqual(record["status"], "pass", record)
            self.assertTrue(record["oracle_ok"])
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def test_missing_requirement_is_skipped_not_failed(self):
        task = harness.Task(
            id="virtual",
            domain="blender",
            title="virtual",
            difficulty="core",
            prompt="x",
            requires=["definitely-not-installed-binary-xyz"],
            path=Path("/tmp"),
        )
        record = harness.evaluate_task(task, harness.ScriptedRunner())
        self.assertEqual(record["status"], "skipped")
        self.assertIn("missing requirement", record["error"])
        summary = harness.summarize([record])
        self.assertEqual(summary["pass_rate"], 0.0)
        self.assertEqual(summary["skipped"], 1)

    def test_seed_fails_oracle_for_backend_core_task(self):
        task = harness.load_tasks(domain="backend", task_id="k04_cursor_pagination")[0]
        workdir = harness.prepare_workspace(task)
        try:
            result = harness.run_oracle(task, workdir)
            self.assertFalse(result["ok"], "the starter state must fail the hidden oracle")
            self.assertTrue(result["detail"])
        finally:
            shutil.rmtree(workdir, ignore_errors=True)

    def test_parse_oracle_payload(self):
        payload = harness.parse_oracle('noise\nORACLE_RESULT {"ok": true, "checks": {"a": 1}}\n')
        self.assertEqual(payload, {"ok": True, "checks": {"a": 1}})
        self.assertEqual(harness.parse_oracle("nothing here"), {})

    def test_summary_and_report_render(self):
        records = [
            {"task": "t1", "domain": "backend", "difficulty": "core", "status": "pass", "oracle_ok": True, "agent_seconds": 1.0},
            {"task": "t2", "domain": "backend", "difficulty": "hard", "status": "fail", "oracle_ok": False, "agent_seconds": 2.0},
            {"task": "t3", "domain": "blender", "difficulty": "core", "status": "skipped", "oracle_ok": False, "agent_seconds": 0.0},
        ]
        summary = harness.summarize(records)
        self.assertEqual((summary["pass"], summary["fail"], summary["skipped"]), (1, 1, 1))
        self.assertEqual(summary["pass_rate"], 0.5)
        self.assertEqual(summary["by_domain"]["backend"]["pass"], 1)
        markdown = harness.render_markdown(records, "demo")
        self.assertIn("| backend | 1 | 1 | 0 | 50% |", markdown)
        self.assertIn("t3", markdown)

    def test_engine_requirements_match_available_tools(self):
        tasks = harness.load_tasks(domain="blender")
        self.assertTrue(tasks)
        if harness.find_binary("blender") is None:
            self.skipTest("blender is not installed on this machine")
        self.assertEqual(tasks[0].missing_requirements(), [])


if __name__ == "__main__":
    unittest.main()
