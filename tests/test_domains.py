"""Domain packs: playbook injection, alias resolution and lesson-rule merging."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agora.cli import build_parser  # noqa: E402
from agora.core.agent import Agent  # noqa: E402
from agora.core.domains import (  # noqa: E402
    DOMAINS,
    domain_catalog,
    domain_lesson_rules,
    domain_prompt,
    resolve_domain,
)
from agora.core.lessons import LESSON_RULES, LessonMiner  # noqa: E402
from agora.core.skills import SkillStore  # noqa: E402


def temp_home() -> Path:
    return Path(tempfile.mkdtemp(prefix="agora-domain-"))


class DomainPackTest(unittest.TestCase):
    def test_three_arenas_registered(self):
        self.assertEqual(sorted(DOMAINS), ["backend", "blender", "game"])
        catalog = domain_catalog()
        for entry in catalog:
            self.assertTrue(entry["title"])
            self.assertTrue(entry["verify"])
            self.assertTrue(entry["tools"])

    def test_aliases_and_unknown(self):
        self.assertEqual(resolve_domain("blender").id, "blender")
        self.assertEqual(resolve_domain("bpy").id, "blender")
        self.assertEqual(resolve_domain("Godot").id, "game")
        self.assertEqual(resolve_domain("api").id, "backend")
        self.assertIsNone(resolve_domain(""))
        self.assertIsNone(resolve_domain("none"))
        self.assertIsNone(resolve_domain("astrophysics"))
        self.assertEqual(domain_prompt("none"), "")
        self.assertEqual(domain_prompt("unknown-domain"), "")

    def test_playbooks_carry_verification_contract(self):
        blender = domain_prompt("blender")
        self.assertIn("Verification contract:", blender)
        self.assertIn("--background --factory-startup", blender)
        self.assertIn("non-manifold", blender)
        backend = domain_prompt("backend")
        self.assertIn("BEGIN IMMEDIATE", backend)
        self.assertIn("parameterise", backend.lower())
        game = domain_prompt("game")
        self.assertIn("--headless", game)
        self.assertIn("CharacterBody3D", game)

    def test_domain_rules_are_merged_into_lesson_rules(self):
        ids = {rule["id"] for rule in LESSON_RULES}
        for rule in domain_lesson_rules():
            self.assertIn(rule["id"], ids)
            self.assertIn(rule["domain"], DOMAINS)
        self.assertIn("blender-run-inside-blender", ids)
        self.assertIn("backend-sqlite-concurrency", ids)
        self.assertIn("godot-headless-import", ids)

    def test_lesson_miner_learns_domain_failures(self):
        class Event:
            def __init__(self, payload):
                self.kind = "kernel.step"
                self.payload = payload

        home = temp_home()
        miner = LessonMiner(SkillStore(home / "skills"))
        events = [
            Event({"ok": False, "error": "ModuleNotFoundError: No module named 'bpy'" , "output": ""}),
            Event({"ok": False, "error": "sqlite3.OperationalError: database is locked", "output": ""}),
            Event({"ok": False, "error": "Failed loading resource: res://main.tscn", "output": ""}),
        ]
        lessons = miner.mine(events)
        mined = {lesson.id for lesson in lessons}
        self.assertIn("blender-run-inside-blender", mined)
        self.assertIn("backend-sqlite-concurrency", mined)
        self.assertIn("godot-headless-import", mined)
        promoted = miner.promote(lessons)
        self.assertEqual(len(promoted), 3)
        stored = SkillStore(home / "skills").all_active()
        self.assertIn("lesson_blender-run-inside-blender", stored)

    def test_agent_prompt_with_and_without_domain(self):
        agent = Agent(temp_home(), name="tester")
        base = "BASE RULES"
        self.assertEqual(agent.kernel_system_prompt(base), base)
        prompted = agent.kernel_system_prompt(base, domain="blender")
        self.assertIn(base, prompted)
        self.assertIn("Domain pack — Blender", prompted)
        self.assertIn("Verification contract:", prompted)
        self.assertNotIn("Domain pack — Backend", prompted)
        self.assertEqual(agent.kernel_system_prompt(base, domain="nope"), base)

    def test_cli_accepts_domain_flag(self):
        args = build_parser().parse_args(["code", "build it", "--domain", "backend"])
        self.assertEqual(args.domain, "backend")
        args = build_parser().parse_args(["code", "build it"])
        self.assertEqual(args.domain, "")

    def test_domain_is_inferred_from_the_workspace(self):
        from agora.core.domains import infer_domain
        import shutil
        import tempfile

        root = Path(tempfile.mkdtemp(prefix="agora-infer-"))
        try:
            self.assertEqual(infer_domain(root), "")
            (root / "project.godot").write_text("config_version=5\n", encoding="utf-8")
            self.assertEqual(infer_domain(root), "game")
            (root / "project.godot").unlink()
            (root / "build.py").write_text("import bpy\nfrom bpy import data\n", encoding="utf-8")
            self.assertEqual(infer_domain(root), "blender")
            (root / "build.py").unlink()
            (root / "scene.blend").write_bytes(b"BLENDER")
            self.assertEqual(infer_domain(root), "blender")
            (root / "scene.blend").unlink()
            (root / "server.py").write_text("print('hello')\n", encoding="utf-8")
            self.assertEqual(infer_domain(root), "")
        finally:
            shutil.rmtree(root, ignore_errors=True)

    def test_blender_playbook_is_brief_dependent_on_transforms(self):
        """b16-style oracles demand identity transforms; b14-style demand live location.

        The playbook must not take sides absolutely: it names both conventions and
        defers to the brief (regression guard for the 2027-01 b16 A/B loss).
        """
        playbook = DOMAINS["blender"].playbook
        self.assertNotIn("NEVER apply location", playbook)
        self.assertIn("transform_apply", playbook)
        self.assertIn("Only keep `obj.location` unapplied", playbook)
        self.assertIn("matrix_world", playbook)


if __name__ == "__main__":
    unittest.main()
