"""Tests for benchmarks/compaction_recovery.py — pure helpers only (no network)."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from benchmarks.compaction_recovery import (  # noqa: E402
    est_cost,
    latest_session,
    parse_session_line,
    usage_total,
    tool_calls,
)


class ParseSessionLineTest(unittest.TestCase):
    def test_full_line(self):
        line = ("session=abc123 iterations=14 tool_calls=17 compactions=2 "
                "ok=True reason=model finished")
        info = parse_session_line(line)
        self.assertEqual(info["session"], "abc123")
        self.assertEqual(info["iterations"], 14)
        self.assertEqual(info["compactions"], 2)
        self.assertTrue(info["ok"])
        self.assertEqual(info["reason"], "model finished")

    def test_missing_line_yields_defaults(self):
        info = parse_session_line("no summary here\nother output")
        self.assertEqual(info, {"session": "", "iterations": 0, "compactions": 0,
                                "ok": False, "reason": ""})

    def test_ok_false_and_numeric_reason(self):
        line = "session=s1 iterations=3 compactions=0 ok=False reason=llm_error timeout"
        info = parse_session_line(line)
        self.assertFalse(info["ok"])
        self.assertEqual(info["reason"], "llm_error timeout")
        self.assertEqual(info["compactions"], 0)


class UsageAndCostTest(unittest.TestCase):
    def test_usage_total_reads_jsonl(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            (home / "usage.jsonl").write_text(
                "\n".join([
                    json.dumps({"input_tokens": 100, "output_tokens": 10,
                                "cache_read_input_tokens": 5}),
                    json.dumps({"input_tokens": 50, "output_tokens": 30,
                                "cache_read_input_tokens": 0}),
                    "not json",
                ]) + "\n",
                encoding="utf-8")
            total = usage_total(home)
            self.assertEqual(total, {"input_tokens": 150, "output_tokens": 40,
                                     "cache_read_input_tokens": 5})

    def test_usage_total_missing_file(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(usage_total(Path(td)),
                             {"input_tokens": 0, "output_tokens": 0,
                              "cache_read_input_tokens": 0})

    def test_est_cost_prices_per_1m(self):
        usage = {"input_tokens": 1_000_000, "output_tokens": 500_000,
                 "cache_read_input_tokens": 2_000_000}
        self.assertEqual(est_cost(usage, (1.0, 0.1, 4.0)), 1 + 0.2 + 2.0)

    def test_est_cost_empty(self):
        empty = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
        self.assertEqual(est_cost(empty, (1.0, 0.1, 4.0)), 0.0)


class SessionDiscoveryTest(unittest.TestCase):
    def test_latest_session_picks_most_recent(self):
        import tempfile
        import os
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            (home / "sessions").mkdir()
            a = home / "sessions" / "a.jsonl"
            b = home / "sessions" / "b.jsonl"
            a.write_text("{}", encoding="utf-8")
            os.utime(a, (1000, 1000))
            b.write_text("{}", encoding="utf-8")
            os.utime(b, (2000, 2000))
            self.assertEqual(latest_session(home), b)

    def test_latest_session_none_when_missing(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            self.assertIsNone(latest_session(Path(td)))

    def test_tool_calls_counts_assistant_tool_use(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            (home / "sessions").mkdir()
            (home / "sessions" / "s.jsonl").write_text(
                "\n".join([
                    json.dumps({"message": {"role": "assistant", "tool_calls": [
                        {"function": {"name": "Read"}}]}}),
                    json.dumps({"message": {"role": "tool", "content": "x"}}),
                    json.dumps({"message": {"role": "assistant", "tool_calls": [
                        {"function": {"name": "Read"}},
                        {"function": {"name": "Bash"}}]}}),
                    "bad line",
                ]) + "\n",
                encoding="utf-8")
            self.assertEqual(tool_calls(home), {"Read": 2, "Bash": 1})


if __name__ == "__main__":
    unittest.main()
