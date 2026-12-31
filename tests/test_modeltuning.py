"""Tests for model auto-classification, per-tier profiles and kernel convergence."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agora.core.agent import Agent  # noqa: E402
from agora.core.chat import ScriptedChatClient  # noqa: E402
from agora.core.devtools import DevTool  # noqa: E402
from agora.core.kernel import Kernel, KernelConfig  # noqa: E402
from agora.core.modeltuning import (  # noqa: E402
    classify_model,
    load_cached_probe,
    resolve_profile,
    run_micro_probe,
    save_cached_probe,
)


class ModelClassificationTest(unittest.TestCase):
    def test_known_tiers(self):
        cases = {
            "claude-opus-5-5": "strong",
            "claude-sonnet-5-5": "strong",
            "gpt-5-pro": "strong",
            "deepseek-r1": "strong",
            "sensenova-6.9-flash": "medium",
            "gemini-2.5-flash": "medium",
            "claude-haiku-4-5": "medium",
            "qwen2.5:7b": "weak",
            "qwen2.5:3b": "weak",
            "gemini-2.5-flash-lite": "weak",
            "llama3.3:70b": "strong",
            "some-unheard-model-v1": "medium",
        }
        for model, expected in cases.items():
            self.assertEqual(classify_model(model)[0], expected, model)

    def test_gateway_and_moe_model_ids(self):
        cases = {
            # MoE ids: total vs active params must not be confused with dense sizes
            "qwen/qwen3-30b-a3b-instruct": "medium",
            "qwen/qwen3-235b-a22b": "strong",
            "qwen3-coder-30b-a3b-instruct": "medium",
            "mixtral-8x7b": "medium",
            # reasoning / coding flagships must not be weak or silently medium
            "kimi-k2.6": "strong",
            "kimi-k2-thinking": "strong",
            "minimax-m2": "strong",
            "deepseek-v3.2": "strong",
            "qwen3-coder-480b": "strong",
            "gpt-5.1-codex": "strong",
            "gpt-5-codex": "strong",
            "o3": "strong",
            "glm-4.6": "strong",
            "grok-4": "strong",
            # 'gemini' must not be matched by the 'mini' lightweight tag
            "gemini-2.5-pro": "strong",
            "gemini-3-pro": "strong",
            # small instruct models reliably weak
            "meta-llama/llama-3.1-8b-instruct": "weak",
            "gemma-3-4b-it": "weak",
            "qwen2.5-1.5b": "weak",
            "llama-3.2-3b": "weak",
            # lightweight variants stay medium
            "claude-haiku-4-5": "medium",
            "gpt-5-mini": "medium",
            "gpt-5.2-mini": "medium",
            "o4-mini": "medium",
            "glm-4.5-air": "medium",
            "qwq-32b": "medium",
            "gemini-2.5-flash": "medium",
        }
        for model, expected in cases.items():
            self.assertEqual(classify_model(model)[0], expected, model)

    def test_moe_reason_mentions_total_and_active(self):
        tier, _score, reasons, _src = classify_model("qwen/qwen3-30b-a3b-instruct")
        self.assertEqual(tier, "medium")
        joined = " ".join(reasons)
        self.assertIn("30B total", joined)
        self.assertIn("3B active", joined)

    def test_override_wins_and_probe_can_downgrade(self):
        p = resolve_profile("claude-opus-5-5", tier="weak", domain="backend")
        self.assertEqual(p.tier, "weak")
        self.assertEqual(p.source, "override")
        self.assertEqual(classify_model("sensenova-6.9-flash", probe_score=20)[0], "weak")

    def test_probe_cache_roundtrip_and_runner(self):
        home = Path(tempfile.mkdtemp(prefix="agora-mt-"))
        save_cached_probe(home, "m", "http://x", {"score": 100, "format_ok": True, "logic_ok": True})
        rec = load_cached_probe(home, "m", "http://x")
        self.assertIsNotNone(rec)
        self.assertEqual(rec["score"], 100)
        self.assertIsNone(load_cached_probe(home, "m", "http://other"))
        fake = ScriptedChatClient([
            {"text": '{"ready": true, "count": 3}'},
            {"text": "def first(xs):\n    if xs:\n        return xs[0]\n    return None"},
        ])
        res = run_micro_probe(fake)
        self.assertEqual(res["score"], 100)


class ProfileKernelTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="agora-home-"))
        self.wd = Path(tempfile.mkdtemp(prefix="agora-wd-"))
        self.agent = Agent(self.home, name="mt-test")

    def _kernel(self, script, tier="medium", domain="", **kw):
        cfg = KernelConfig(working_dir=self.wd, model="sensenova-6.9-flash", model_tier=tier, domain=domain, **kw)
        return Kernel(agent=self.agent, config=cfg, client=ScriptedChatClient(script))

    def test_active_tool_budget_scales_with_tier(self):
        weak = self._kernel([], tier="weak", domain="backend")
        med = self._kernel([], tier="medium", domain="backend")
        strong = self._kernel([], tier="strong", domain="backend")
        weak_n = [t.name for t in weak.tools]
        strong_n = [t.name for t in strong.tools]
        self.assertLess(len(weak_n), len(strong_n))
        self.assertIn("ToolLoad", weak_n)
        self.assertNotIn("WebFetch", weak_n)
        self.assertLess(weak._tool_schema_tokens(), 2300)
        self.assertLess(med._tool_schema_tokens(), 3500)
        # legacy mode (model_tier="") still exposes Forge/Talos without ToolLoad
        legacy = self._kernel([], tier="", domain="backend")
        self.assertIn("Forge", [t.name for t in legacy.tools])
        self.assertIsNone(legacy.profile)

    def test_tool_load_and_direct_autoload_of_deferred_tools(self):
        (self.wd / "d.json").write_text('{"k": [10, 20]}', encoding="utf-8")
        script = [
            {"tools": [("ToolLoad", {"names": ["JsonQuery"]})]},
            {"tools": [("JsonQuery", {"file_path": "d.json", "path": "k.0"})]},
            {"text": "value is 10"},
        ]
        k = self._kernel(script, tier="medium", domain="backend")
        self.assertNotIn("JsonQuery", [t.name for t in k.tools])
        self.assertIn("ToolLoad", k.by_name)
        res = k.run("read value")
        self.assertTrue(res.ok)
        self.assertIn("Enabled tools: JsonQuery", k.steps[0].output)
        self.assertFalse(k.steps[0].output.startswith("Error:"), k.steps[0].output)
        self.assertIn("JsonQuery", [t.name for t in k.tools])
        # direct call to another deferred tool auto-loads it without an unknown-tool error
        k2 = self._kernel([
            {"tools": [("JsonQuery", {"file_path": "d.json", "path": "k.1"})]},
            {"text": "value is 20"},
        ], tier="medium", domain="backend")
        res2 = k2.run("read value")
        self.assertTrue(res2.ok)
        self.assertIn("20", str(k2.steps[0].output))

    def test_domain_verification_counts_without_bash(self):
        fake_godot = DevTool(
            name="GodotCheck",
            description="fake godot check for test",
            schema={"type": "object", "properties": {}},
            handler=lambda a, c: "Godot project OK",
        )
        script = [
            {"tools": [("Write", {"file_path": "main.gd", "content": "extends Node\n"})]},
            {"tools": [("GodotCheck", {})]},
            {"text": "Created main.gd and verified with GodotCheck."},
        ]
        cfg = KernelConfig(working_dir=self.wd, model="sensenova-6.9-flash", model_tier="medium", domain="game")
        k = Kernel(agent=self.agent, config=cfg, client=ScriptedChatClient(script), extra_tools=[fake_godot])
        res = k.run("create a Godot script and verify")
        self.assertTrue(res.ok, res.reason)
        self.assertEqual(res.reason, "model finished")
        # without the check it must nudge mentioning GodotCheck / GodotRun
        script2 = [
            {"tools": [("Write", {"file_path": "main2.gd", "content": "extends Node\n"})]},
            {"text": "Done."},
            {"text": "Done."},
            {"text": "Done."},
            {"text": "Done."},
            {"text": "Done."},
        ]
        cfg2 = KernelConfig(working_dir=self.wd, model="sensenova-6.9-flash", model_tier="medium", domain="game")
        k2 = Kernel(agent=self.agent, config=cfg2, client=ScriptedChatClient(script2), extra_tools=[fake_godot])
        res2 = k2.run("create a Godot script")
        self.assertFalse(res2.ok)
        self.assertIn("never verified", res2.reason)
        nudges = [m["content"] for m in k2.messages if m.get("role") == "user" and "You changed a file" in str(m.get("content"))]
        self.assertTrue(nudges and "GodotCheck" in nudges[0])

    def test_verification_plateau_stops_cleanly_without_task_failed(self):
        (self.wd / "app.py").write_text("x = 1\n", encoding="utf-8")
        script = [
            {"tools": [("Read", {"file_path": "app.py"})]},
            {"tools": [("Edit", {"file_path": "app.py", "old_string": "x = 1", "new_string": "x = 2"})]},
            {"tools": [("Bash", {"command": "python3 -c \"print('ok')\""})]},
        ] + [{"tools": [("Bash", {"command": "python3 -c \"print('extra check %d')\"" % i})]} for i in range(40)]
        k = self._kernel(script, tier="medium", domain="none", max_iterations=40)
        res = k.run("fix x in app.py")
        self.assertTrue(res.ok, res.reason)
        self.assertIn("verified", res.reason)
        self.assertLess(res.iterations, 10)
        self.assertEqual(len(self.agent.trace.events("task.failed")), 0)
        # lessons mining must not treat this run as a task failure
        self.assertFalse([s for s in res.steps if s.tool == "Bash" and not s.ok])

    def test_iteration_limit_with_verified_changes_is_ok(self):
        (self.wd / "app.py").write_text("x = 1\n", encoding="utf-8")
        script = [
            {"tools": [("Read", {"file_path": "app.py"})]},
            {"tools": [("Edit", {"file_path": "app.py", "old_string": "x = 1", "new_string": "x = 2"})]},
        ] + [{"tools": [("Bash", {"command": "python3 -c \"print('ok')\""})]} for _ in range(6)]
        k = self._kernel(script, tier="medium", domain="none", max_iterations=4)
        res = k.run("change x in app.py")
        self.assertTrue(res.ok, res.reason)
        self.assertIn("iteration limit", res.reason)
        self.assertEqual(self.agent.trace.events("task.failed"), [])

    def test_unverified_claims_still_fail_after_tier_nudges(self):
        (self.wd / "app.py").write_text("x = 1\n", encoding="utf-8")
        script = [
            {"tools": [("Read", {"file_path": "app.py"})]},
            {"tools": [("Edit", {"file_path": "app.py", "old_string": "x = 1", "new_string": "x = 2"})]},
        ] + [{"text": "Done, fixed it."}] * 10
        k = self._kernel(script, tier="medium", domain="none", max_iterations=20)
        res = k.run("fix app.py")
        self.assertFalse(res.ok)
        self.assertIn("never verified", res.reason)
        self.assertEqual(self.agent.trace.events("task.failed")[-1].payload.get("error"), res.reason)


    def test_backend_contract_rejects_bash_only_verification(self):
        from agora.core.kernel import KernelResult, StepRecord

        k = self._kernel([], tier="medium", domain="backend")
        bash_only = KernelResult()
        bash_only.steps = [
            StepRecord(index=1, tool="Edit", ok=True, output="Edited server.py"),
            StepRecord(index=2, tool="Bash", ok=True, output="syntax ok\n[exit 0]"),
        ]
        gap = k._verification_gap(bash_only)
        self.assertIn("verification contract", gap)
        self.assertIn("HttpRequest", gap)
        for tool, out in (
            ("HttpRequest", "HTTP 200 OK (0.12s)"),
            ("HttpBatch", '{"total": 2, "statuses": {"200": 2}}'),
            ("SqliteQuery", "1 row(s) from app.db"),
            ("TestRun", "Ran 3 tests\n[exit 0]"),
        ):
            ok = KernelResult()
            ok.steps = [
                StepRecord(index=1, tool="Edit", ok=True, output="Edited server.py"),
                StepRecord(index=2, tool=tool, ok=True, output=out),
            ]
            self.assertEqual(k._verification_gap(ok), "", tool)
        refused = KernelResult()
        refused.steps = [
            StepRecord(index=1, tool="Edit", ok=True, output="Edited server.py"),
            StepRecord(index=2, tool="HttpRequest", ok=False, error="Error: connection refused"),
        ]
        self.assertIn("HttpRequest", k._verification_gap(refused))
        # A domain without named evidence tools keeps the generic Bash/TestRun rule.
        plain = self._kernel([], tier="medium", domain="none")
        self.assertEqual(plain._verification_gap(bash_only), "")

    def test_blender_and_game_contracts_reject_bash_only_verification(self):
        from agora.core.kernel import KernelResult, StepRecord

        for domain, tools in (
            ("blender", ("BlenderRun", "BlenderInspect", "BlenderRender")),
            ("game", ("GodotRun", "GodotCheck")),
        ):
            k = self._kernel([], tier="medium", domain=domain)
            bash_only = KernelResult()
            bash_only.steps = [
                StepRecord(index=1, tool="Write", ok=True, output="Wrote build.py"),
                StepRecord(index=2, tool="Bash", ok=True, output="syntax ok\n[exit 0]"),
            ]
            gap = k._verification_gap(bash_only)
            self.assertIn("verification contract", gap, domain)
            self.assertIn(tools[1], gap, domain)
            for tool in tools:
                ok = KernelResult()
                ok.steps = [
                    StepRecord(index=1, tool="Write", ok=True, output="Wrote build.py"),
                    StepRecord(index=2, tool=tool, ok=True, output="ok"),
                ]
                self.assertEqual(k._verification_gap(ok), "", (domain, tool))
            # A failing domain tool is not evidence, and a later Bash does not rescue it.
            failed = KernelResult()
            failed.steps = [
                StepRecord(index=1, tool="Write", ok=True, output="Wrote build.py"),
                StepRecord(index=2, tool=tools[1], ok=False, error="Error: not found"),
                StepRecord(index=3, tool="Bash", ok=True, output="syntax ok\n[exit 0]"),
            ]
            self.assertIn("verification contract", k._verification_gap(failed), domain)

    def test_blender_edit_bash_only_gets_contract_nudge(self):
        (self.wd / "build.py").write_text("print(1)\n", encoding="utf-8")
        script = [
            {"tools": [("Read", {"file_path": "build.py"})]},
            {"tools": [("Edit", {"file_path": "build.py", "old_string": "print(1)", "new_string": "print(2)"})]},
            {"tools": [("Bash", {"command": "python3 -m py_compile build.py"})]},
        ] + [{"text": "Updated build.py and checked syntax."}] * 8
        k = self._kernel(script, tier="medium", domain="blender", max_iterations=20)
        res = k.run("tweak build.py")
        self.assertFalse(res.ok)
        self.assertIn("verification contract", res.reason)
        self.assertIn("BlenderInspect", res.reason)
        nudges = [
            str(m.get("content")) for m in k.messages
            if m.get("role") == "user" and "verification contract" in str(m.get("content"))
        ]
        self.assertTrue(nudges)
        self.assertIn("Blender", nudges[0])

    def test_backend_edit_bash_only_gets_contract_nudge(self):
        (self.wd / "server.py").write_text("x = 1\n", encoding="utf-8")
        script = [
            {"tools": [("Read", {"file_path": "server.py"})]},
            {"tools": [("Edit", {"file_path": "server.py", "old_string": "x = 1", "new_string": "x = 2"})]},
            {"tools": [("Bash", {"command": "python3 -m py_compile server.py"})]},
        ] + [{"text": "Fixed server.py and verified with Bash."}] * 8
        k = self._kernel(script, tier="medium", domain="backend", max_iterations=20)
        res = k.run("fix server.py")
        self.assertFalse(res.ok)
        self.assertIn("verification contract", res.reason)
        nudges = [
            str(m.get("content")) for m in k.messages
            if m.get("role") == "user" and "verification contract" in str(m.get("content"))
        ]
        self.assertTrue(nudges)
        self.assertIn("HttpRequest", nudges[0])


if __name__ == "__main__":
    unittest.main()
