"""The forge library: every template must compile and pass its own self-test.

A template that cannot run is worse than no template, so this suite runs the
whole library rather than the one capability a demo happens to use.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core.agent import Agent  # noqa: E402
from agora.core.llm import RuleBackend  # noqa: E402
from agora.core.tools import TEMPLATES, ToolRegistry, Toolsmith  # noqa: E402

CAPABILITIES = sorted(TEMPLATES.keys())


class TemplateLibraryTest(unittest.TestCase):
    def test_every_template_compiles(self):
        import py_compile

        for capability, spec in TEMPLATES.items():
            with self.subTest(capability=capability):
                path = Path(tempfile.mkdtemp()) / ("%s.py" % capability.replace(".", "_"))
                path.write_text(spec["source"], encoding="utf-8")
                py_compile.compile(str(path), doraise=True)

    def test_every_template_passes_its_selftest(self):
        home = Path(tempfile.mkdtemp(prefix="agora-forge-"))
        registry = ToolRegistry(home / "tools")
        smith = Toolsmith(registry, SandboxStub())
        for capability in CAPABILITIES:
            with self.subTest(capability=capability):
                tool = smith.forge(capability, "selftest")
                result = smith.selftest(tool)
                if result is None:
                    continue  # no fixture for this one
                self.assertTrue(result.ok, "%s selftest failed: %s" % (capability, result.stderr[-300:]))

    def test_the_library_is_wide_enough_to_compound(self):
        self.assertGreaterEqual(len(TEMPLATES), 10)
        domains = {capability.split(".")[0] for capability in CAPABILITIES}
        self.assertGreaterEqual(len(domains), 6)


class SandboxStub:
    """Minimal sandbox that only needs to run a template."""

    def __init__(self):
        from agora.core.sandbox import Sandbox

        self._sandbox = Sandbox(Path(tempfile.mkdtemp(prefix="agora-stub-")))

    def run_python(self, source, args=None, timeout=20.0, allow_network=True, files=None):
        return self._sandbox.run_python(source, args, timeout=timeout, allow_network=allow_network, files=files)


class DetectionTest(unittest.TestCase):
    def test_common_requests_map_to_the_right_capability(self):
        backend = RuleBackend()
        cases = {
            "统计 /tmp/x.csv 各地区销售额": "csv.aggregate",
            "统计 /tmp/x.log 日志里的 ERROR": "log.errors",
            "统计 /tmp/x.txt 的词数": "text.wordcount",
            "计算 /tmp/x.txt 的 sha256 哈希": "data.hash",
            "整理去重 /tmp/x.txt 的内容": "text.normalize",
            "把 /tmp/x.txt 的内容反转": "text.reverse",
            "提取 /tmp/x.txt 里的订单号": "text.extract",
            "抓取 https://example.com 接口": "http.fetch",
        }
        for task, expected in cases.items():
            with self.subTest(task=task):
                capability, _ = backend._detect(task)
                self.assertEqual(capability, expected)


class CompoundingTest(unittest.TestCase):
    def test_capitalized_agent_keeps_more_capabilities_than_a_cold_one(self):
        import shutil

        home = Path(tempfile.mkdtemp(prefix="agora-comp-"))
        agent = Agent(home, name="comp")
        demo = Path(__file__).resolve().parents[1] / "demo"

        tasks = [
            "统计 %s 各地区销售额" % (demo / "sales.csv"),
            "统计 %s 的词数" % (demo / "notes.txt"),
            "计算 %s 的 sha256 哈希" % (demo / "notes.txt"),
        ]
        for task in tasks:
            self.assertTrue(agent.run_task(task)["ok"], task)
        agent.cycle()

        self.assertGreaterEqual(len(agent.tools.capabilities()), 3)
        self.assertGreater(agent.capital.capital(), 0)

        # A cold agent with the same starting point cannot do the second task.
        cold = Agent(Path(tempfile.mkdtemp(prefix="agora-cold-")), name="cold")
        outcome = cold.run_task(tasks[1], allow_forge=False)
        self.assertFalse(outcome["ok"])
        shutil.rmtree(str(cold.tools.root), ignore_errors=True)


class _FakeLLM:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.prompts = []

    def complete(self, system, user):
        self.prompts.append(user)
        return self.outputs.pop(0)


class APICoderContractTest(unittest.TestCase):
    def test_code_block_without_sys_import_gets_working_wrapper(self):
        from agora.core.models import APICoder

        fake = _FakeLLM([
            '```python\nimport json\n\ndef run(args):\n    return {"words": len(args.get("text", "").split())}\n```\n'
            '```json\n{"example_args": {"text": "a b c"}, "description": "count words"}\n```'
        ])
        coder = APICoder(client=fake)
        out = coder.generate("text.count_words", "count words")
        agent = Agent(Path(tempfile.mkdtemp(prefix="agora-coder-")), name="t")
        res = agent.sandbox.run_python(out["source"], {"text": "one two three four"})
        self.assertTrue(res.ok, res.stderr)
        self.assertEqual(res.value, {"words": 4})
        self.assertEqual(out["example_args"], {"text": "a b c"})

    def test_broken_first_answer_retries_with_feedback(self):
        from agora.core.models import APICoder

        fake = _FakeLLM([
            "抱歉，我不会写代码。",
            '```python\ndef run(args):\n    return {"n": args.get("n", 0) + 1}\n```',
        ])
        out = APICoder(client=fake).generate("math.inc", "increment n")
        self.assertEqual(len(fake.prompts), 2)
        self.assertIn("不合格", fake.prompts[1])
        agent = Agent(Path(tempfile.mkdtemp(prefix="agora-coder-")), name="t")
        res = agent.sandbox.run_python(out["source"], {"n": 4})
        self.assertTrue(res.ok)
        self.assertEqual(res.value, {"n": 5})


if __name__ == "__main__":
    unittest.main()
