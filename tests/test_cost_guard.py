"""Cost discipline: usage normalisation, cost estimates and the --max-cost guard."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agora.core.agent import Agent  # noqa: E402
from agora.core.chat import ScriptedChatClient  # noqa: E402
from agora.core.kernel import Kernel, KernelConfig  # noqa: E402
from agora.core.usage import (  # noqa: E402
    add_usage,
    empty_usage,
    estimate_cost,
    format_usage,
    normalize_usage,
    parse_prices,
)

PRICES = {"input": 1.0, "cache_read": 0.1, "output": 4.0}


class UsageMathTest(unittest.TestCase):
    def test_normalize_anthropic_shape(self):
        u = normalize_usage(
            {"input_tokens": 100, "cache_read_input_tokens": 900, "cache_creation_input_tokens": 50, "output_tokens": 20}
        )
        self.assertEqual(u, {"input_tokens": 100, "cache_read_input_tokens": 900, "cache_creation_input_tokens": 50, "output_tokens": 20})

    def test_normalize_openai_shape_subtracts_cached_prompt_tokens(self):
        u = normalize_usage(
            {"prompt_tokens": 1000, "completion_tokens": 200, "prompt_tokens_details": {"cached_tokens": 600}}
        )
        self.assertEqual(u["input_tokens"], 400)
        self.assertEqual(u["cache_read_input_tokens"], 600)
        self.assertEqual(u["output_tokens"], 200)

    def test_normalize_ollama_shape(self):
        u = normalize_usage({"prompt_eval_count": 300, "eval_count": 40})
        self.assertEqual(u["input_tokens"], 300)
        self.assertEqual(u["cache_read_input_tokens"], 0)
        self.assertEqual(u["output_tokens"], 40)

    def test_estimate_cost_and_format(self):
        totals = empty_usage()
        add_usage(totals, {"input_tokens": 1_000_000, "cache_read_input_tokens": 1_000_000, "output_tokens": 1_000_000})
        self.assertAlmostEqual(estimate_cost(totals, PRICES), 5.1, places=6)
        self.assertIsNone(estimate_cost(totals, None))
        self.assertEqual(format_usage(totals), "input=1,000,000 cache_read=1,000,000 output=1,000,000")

    def test_parse_prices(self):
        self.assertEqual(parse_prices("1,0.1,4"), PRICES)
        self.assertIsNone(parse_prices(""))
        with self.assertRaises(ValueError):
            parse_prices("1,2")
        with self.assertRaises(ValueError):
            parse_prices("a,b,c")


class KernelCostTest(unittest.TestCase):
    def setUp(self):
        self.project = Path(tempfile.mkdtemp(prefix="agora-cost-proj-"))
        self.home = Path(tempfile.mkdtemp(prefix="agora-cost-home-"))
        self.agent = Agent(self.home, name="cost")

    def test_usage_totals_accumulate_across_turns(self):
        (self.project / "a.txt").write_text("hi\n", encoding="utf-8")
        script = [
            {"tools": [("Read", {"file_path": "a.txt"})], "usage": {"input_tokens": 1000, "cache_read_input_tokens": 500, "output_tokens": 100}},
            {"text": "read it", "usage": {"input_tokens": 2000, "cache_read_input_tokens": 800, "output_tokens": 50}},
        ]
        config = KernelConfig(working_dir=self.project, prices=dict(PRICES))
        result = Kernel(agent=self.agent, config=config, client=ScriptedChatClient(script)).run("read a.txt")
        self.assertTrue(result.ok, result.reason)
        self.assertEqual(
            result.usage_totals,
            {"input_tokens": 3000, "cache_read_input_tokens": 1300, "cache_creation_input_tokens": 0, "output_tokens": 150},
        )
        self.assertAlmostEqual(result.cost_cny, 0.00373, places=6)

    def test_max_cost_stops_before_tool_work(self):
        script = [
            {"tools": [("Write", {"file_path": "never.txt", "content": "x"})], "usage": {"input_tokens": 900000, "output_tokens": 10000}},
            {"text": "should never be reached", "usage": {"input_tokens": 1, "output_tokens": 1}},
        ]
        config = KernelConfig(working_dir=self.project, prices=dict(PRICES), max_cost_cny=0.5)
        result = Kernel(agent=self.agent, config=config, client=ScriptedChatClient(script)).run("write never.txt")
        self.assertFalse(result.ok)
        self.assertEqual(result.reason, "cost budget reached")
        self.assertIn("max-cost", result.text)
        self.assertFalse((self.project / "never.txt").exists())
        self.assertEqual(result.usage_totals["output_tokens"], 10000)
        self.assertGreaterEqual(result.cost_cny, 0.5)

    def test_without_prices_cost_is_none_and_never_stops(self):
        script = [
            {"tools": [("Read", {"file_path": "a.txt"})], "usage": {"prompt_tokens": 900000, "completion_tokens": 10000}},
            {"text": "done", "usage": {"prompt_tokens": 10, "completion_tokens": 5}},
        ]
        (self.project / "a.txt").write_text("hi\n", encoding="utf-8")
        config = KernelConfig(working_dir=self.project, max_cost_cny=0.01)
        result = Kernel(agent=self.agent, config=config, client=ScriptedChatClient(script)).run("read a.txt")
        self.assertTrue(result.ok, result.reason)
        self.assertIsNone(result.cost_cny)
        self.assertEqual(result.usage_totals["input_tokens"], 900010)


if __name__ == "__main__":
    unittest.main()
