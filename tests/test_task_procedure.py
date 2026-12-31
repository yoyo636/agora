"""Task-class procedure mining: classify, distill from green traces, filter injection."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agora.core.agent import Agent  # noqa: E402
from agora.core.domains import classify_task  # noqa: E402
from agora.core.lessons import (  # noqa: E402
    LessonMiner,
    procedure_from_steps,
    procedures_text,
    task_procedure_name,
)
from agora.core.skills import SkillStore  # noqa: E402


def step(tool, ok=True, args=None, error="", output=""):
    return SimpleNamespace(tool=tool, ok=ok, args=args or {}, error=error, output=output)


BACKEND_TASK = (
    "This project is a small standard-library HTTP service (app.py, started with "
    "`python3 app.py --port PORT --db FILE`). Fix the service so that ..."
)
BLENDER_TASK = (
    "Write build.py in the project root. When run as `blender --background --factory-startup "
    "--python build.py`, it must build a single mesh object named Crate ..."
)
GAME_TASK = (
    "Create a small Godot 4 project in this directory. project.godot must set run/main_scene "
    "to res://main.tscn and define the input actions ..."
)


class ClassifyTest(unittest.TestCase):
    def test_classes_come_from_brief_and_domain(self):
        self.assertEqual(classify_task(BACKEND_TASK, "backend"), "backend/http-service")
        self.assertEqual(
            classify_task("This project is a legacy SQLite accounts table ... write migrate.py ...", "backend"),
            "backend/sqlite-migration",
        )
        self.assertEqual(classify_task("Something else entirely", "backend"), "backend/general")
        self.assertEqual(classify_task(BLENDER_TASK, "blender"), "blender/build-script")
        self.assertEqual(classify_task(GAME_TASK, "game"), "game/godot-project")
        self.assertEqual(classify_task("no hints", ""), "general/general")
        # aliases resolve like the domain pack
        self.assertEqual(classify_task(BLENDER_TASK, "bpy"), "blender/build-script")
        # the same brief without a domain stays generic rather than guessing
        self.assertEqual(classify_task(BLENDER_TASK, "none"), "none/general")


class DistillTest(unittest.TestCase):
    def test_failed_sessions_teach_nothing(self):
        steps = [step("Write", args={"file_path": "/w/build.py"}), step("BlenderRun")]
        self.assertIsNone(procedure_from_steps(BLENDER_TASK, "blender", steps, ok=False))
        self.assertIsNone(procedure_from_steps(BLENDER_TASK, "blender", [], ok=True))

    def test_body_records_files_order_verification_and_recovery(self):
        steps = [
            step("Read", args={"file_path": "/Users/someone/work/app.py"}),
            step("Edit", args={"file_path": "/Users/someone/work/app.py"}, ok=True),
            step("Bash", ok=False, error="Traceback (most recent call last): File \"/Users/someone/work/t.py\" line 3"),
            step("Bash", ok=True, output="ok"),
            step("HttpRequest", ok=True),
            step("HttpRequest", ok=True),
            step("SqliteQuery", ok=True),
        ]
        proc = procedure_from_steps(BACKEND_TASK, "backend", steps, ok=True)
        self.assertIsNotNone(proc)
        self.assertEqual(proc["task_class"], "backend/http-service")
        self.assertEqual(proc["files"], ["app.py"])
        self.assertEqual(proc["tool_order"], ["Read", "Edit", "Bash", "HttpRequest", "SqliteQuery"])
        self.assertEqual(proc["verified_with"], {"Bash": 1, "HttpRequest": 2, "SqliteQuery": 1})
        body = proc["body"]
        self.assertIn("Files changed: app.py.", body)
        self.assertIn("Working order: Read -> Edit -> Bash -> HttpRequest -> SqliteQuery.", body)
        self.assertIn("verified with Bash x1, HttpRequest x2, SqliteQuery x1", body)
        self.assertIn("Bash failed 1 time(s) then succeeded", body)
        # no machine paths or usernames leak into the procedure text
        self.assertNotIn("/Users/", body)
        self.assertNotIn("someone", body)
        self.assertIn("<path>", body)

    def test_verification_tail_only_counts_checks_after_last_edit(self):
        steps = [
            step("Bash", ok=True),
            step("Write", args={"file_path": "project.godot"}, ok=True),
            step("Write", args={"file_path": "scripts/player.gd"}, ok=True),
            step("GodotRun", ok=True),
            step("GodotRun", ok=True),
        ]
        proc = procedure_from_steps(GAME_TASK, "game", steps, ok=True)
        self.assertEqual(proc["files"], ["project.godot", "player.gd"])
        self.assertEqual(proc["verified_with"], {"GodotRun": 2})
        self.assertNotIn("Bash x1", proc["body"])

    def test_no_edit_run_has_no_verification_claim(self):
        proc = procedure_from_steps(GAME_TASK, "game", [step("Read", ok=True)], ok=True)
        self.assertIsNotNone(proc)
        self.assertEqual(proc["verified_with"], {})
        self.assertNotIn("verified with", proc["body"])


class InjectionTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="agora-taskproc-"))
        self.skills = SkillStore(self.home / "skills")

    def test_class_procedure_only_injected_into_its_class(self):
        proc = procedure_from_steps(
            BLENDER_TASK,
            "blender",
            [
                step("Write", args={"file_path": "build.py"}),
                step("BlenderRun", ok=True),
                step("BlenderInspect", ok=True),
            ],
            ok=True,
        )
        miner = LessonMiner(self.skills)
        skill = miner.promote_task_procedure(proc)
        self.assertEqual(skill.name, task_procedure_name("blender/build-script"))
        self.assertEqual(skill.kind, "procedure")

        self.assertIn("Working procedure for blender/build-script", procedures_text(self.skills, task_class="blender/build-script"))
        self.assertEqual(procedures_text(self.skills, task_class="game/godot-project"), "")
        self.assertEqual(procedures_text(self.skills), "")

    def test_generic_lessons_apply_to_every_class(self):
        miner = LessonMiner(self.skills)
        miner.promote([
            SimpleNamespace(
                id="read-before-edit", title="Read before editing", body="read first", occurrences=1
            )
        ])
        proc = procedure_from_steps(
            BACKEND_TASK, "backend", [step("Edit", args={"file_path": "app.py"}), step("Bash", ok=True)], ok=True
        )
        miner.promote_task_procedure(proc)
        other = procedures_text(self.skills, task_class="backend/sqlite-migration")
        self.assertIn("Read before editing", other)
        self.assertNotIn("Working procedure for backend/http-service", other)
        own = procedures_text(self.skills, task_class="backend/http-service")
        self.assertIn("Read before editing", own)
        self.assertIn("Working procedure for backend/http-service", own)

    def test_promotion_is_idempotent_and_versions_on_change(self):
        miner = LessonMiner(self.skills)
        steps_one = [step("Write", args={"file_path": "build.py"}), step("BlenderRun", ok=True)]
        first = miner.promote_task_procedure(procedure_from_steps(BLENDER_TASK, "blender", steps_one, ok=True))
        self.assertEqual(first.version, 1)
        again = miner.promote_task_procedure(procedure_from_steps(BLENDER_TASK, "blender", steps_one, ok=True))
        self.assertIsNone(again)

        steps_two = steps_one + [step("BlenderInspect", ok=True)]
        second = miner.promote_task_procedure(procedure_from_steps(BLENDER_TASK, "blender", steps_two, ok=True))
        self.assertEqual(second.version, 2)
        self.assertIn("BlenderInspect", self.skills.latest(second.name).entry["text"])


class AgentIntegrationTest(unittest.TestCase):
    def test_kernel_system_prompt_filters_by_task_class(self):
        home = Path(tempfile.mkdtemp(prefix="agora-taskproc-agent-"))
        agent = Agent(home, name="tester")
        result = agent.mine_task_procedure(
            BLENDER_TASK,
            "blender",
            [step("Write", args={"file_path": "build.py"}), step("BlenderRun", ok=True)],
            True,
        )
        self.assertIsNotNone(result)

        blender_prompt = agent.kernel_system_prompt("BASE", domain="blender", task=BLENDER_TASK)
        self.assertIn("Working procedure for blender/build-script", blender_prompt)
        game_prompt = agent.kernel_system_prompt("BASE", domain="game", task=GAME_TASK)
        self.assertNotIn("Working procedure for blender/build-script", game_prompt)
        # without a task there is no class, so class procedures are withheld
        self.assertNotIn("Working procedure for blender/build-script", agent.kernel_system_prompt("BASE", domain="blender"))

    def test_failed_session_does_not_promote(self):
        home = Path(tempfile.mkdtemp(prefix="agora-taskproc-agent2-"))
        agent = Agent(home, name="tester2")
        self.assertIsNone(
            agent.mine_task_procedure(BLENDER_TASK, "blender", [step("Write", args={"file_path": "build.py"})], False)
        )
        self.assertEqual(agent.skills.all_active(), {})


if __name__ == "__main__":
    unittest.main()
