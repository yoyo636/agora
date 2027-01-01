"""Offline tests for multi-seed A/B benchmark plumbing (no network, no API key).

Covers Wilson intervals, result sanitisation, job ordering, metadata writing and
Markdown/JSON rendering for both the legacy single-run layout and the
multi-seed ``{"runs": [...]}`` layout.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "benchmarks"))

import ab_compare  # noqa: E402
import summarize_results  # noqa: E402


def _arm(oracle_ok, wall=10.0, iters=5, tools=6, inp=1000, cache=0, out=200, ok_flag=True, timed_out=False, reason="model finished"):
    return {
        "arm": "x", "wall_s": wall, "timed_out": timed_out, "iterations": iters,
        "ok_flag": ok_flag, "reason": reason, "num_turns": iters, "subtype": "success",
        "usage_sum": {"input_tokens": inp, "cache_read_input_tokens": cache, "output_tokens": out},
        "usage": {"input_tokens": inp, "cache_read_input_tokens": cache, "output_tokens": out},
        "tools": {"Bash": tools}, "n_tool_calls": tools,
        "oracle": {"ok": oracle_ok},
    }


def _write_multiseed_dir(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    # task A: agora passes 3/3, claude passes 1/3
    runs_a = []
    for seed in (1, 2, 3):
        runs_a.append({
            "seed": seed,
            "agora": _arm(True, wall=10.0 + seed, inp=1000, out=100),
            "claude": _arm(seed == 1, wall=20.0, inp=5000, out=500, ok_flag=None, reason="success"),
        })
    (root / "task_a.json").write_text(json.dumps({"task": "task_a", "runs": runs_a}), encoding="utf-8")
    # task B: agora passes 0/3, claude passes 0/3
    runs_b = []
    for seed in (1, 2, 3):
        runs_b.append({
            "seed": seed,
            "agora": _arm(False, wall=30.0, timed_out=True, ok_flag=False, reason="timed_out"),
            "claude": _arm(False, wall=30.0, timed_out=True, ok_flag=False, reason="timed_out"),
        })
    (root / "task_b.json").write_text(json.dumps({"task": "task_b", "runs": runs_b}), encoding="utf-8")
    (root / "run_metadata.json").write_text(json.dumps({
        "schema": "agora-ab-multiseed-v1",
        "prices_cny_per_1m_tokens": {"input": 1.0, "cache_read": 0.1, "output": 4.0},
        "residual_asymmetries": ["temperature differs"],
    }), encoding="utf-8")


class WilsonTest(unittest.TestCase):
    def test_bounds_and_known_values(self):
        lo, hi = summarize_results.wilson_interval(6, 6)
        self.assertAlmostEqual(hi, 1.0, places=6)
        self.assertLess(lo, 0.7)
        self.assertGreater(lo, 0.5)
        lo0, hi0 = summarize_results.wilson_interval(0, 3)
        self.assertGreaterEqual(lo0, 0.0)
        self.assertAlmostEqual(hi0, 0.5615, places=3)  # classic Wilson upper for 0/3
        lo3, hi3 = summarize_results.wilson_interval(3, 3)
        self.assertLess(lo3, 0.7)
        self.assertEqual(summarize_results.wilson_interval(0, 0), (0.0, 0.0))

    def test_interval_widens_with_smaller_n(self):
        lo_big, hi_big = summarize_results.wilson_interval(50, 100)
        lo_small, hi_small = summarize_results.wilson_interval(5, 10)
        self.assertLess(hi_big - lo_big, hi_small - lo_small)


class SanitizeTest(unittest.TestCase):
    def test_strips_workdir_and_secrets(self):
        raw = {
            "workdir": "/tmp/secret-path",
            "reason": "failed with key sk-abcdef123456 in stderr",
            "api_key": "sk-topsecret000000",
            "nested": [{"workdir": "/tmp/x", "note": "ok"}],
        }
        clean = ab_compare.sanitize(raw)
        self.assertNotIn("workdir", clean)
        self.assertNotIn("api_key", clean)
        self.assertNotIn("sk-abcdef123456", clean["reason"])
        self.assertIn("sk-***", clean["reason"])
        self.assertEqual(clean["nested"], [{"note": "ok"}])
        self.assertNotIn("workdir", clean["nested"][0])

    def test_plain_strings_survive(self):
        self.assertEqual(ab_compare.sanitize("hello"), "hello")
        self.assertEqual(ab_compare.sanitize(3), 3)


class JobsTest(unittest.TestCase):
    def test_parse_seeds(self):
        self.assertEqual(ab_compare.parse_seeds("1,2,3"), [1, 2, 3])
        self.assertEqual(ab_compare.parse_seeds("2, 2, 1"), [2, 1])
        with self.assertRaises(SystemExit):
            ab_compare.parse_seeds("")
        with self.assertRaises(SystemExit):
            ab_compare.parse_seeds("a,b")
        with self.assertRaises(SystemExit):
            ab_compare.parse_seeds("0")

    def test_build_jobs_covers_all_pairs_and_is_deterministic(self):
        tasks = ["t1", "t2", "t3"]
        seeds = [1, 2, 3]
        first = ab_compare.build_jobs(tasks, seeds, order_seed=7)
        second = ab_compare.build_jobs(tasks, seeds, order_seed=7)
        self.assertEqual(first, second)
        self.assertEqual(len(first), 9)
        self.assertEqual(set(first), {(t, s) for t in tasks for s in seeds})
        other = ab_compare.build_jobs(tasks, seeds, order_seed=8)
        self.assertEqual(set(other), set(first))

    def test_parse_prices(self):
        self.assertEqual(summarize_results.parse_prices("1,0.1,4"), (1.0, 0.1, 4.0))
        self.assertIsNone(summarize_results.parse_prices(""))
        with self.assertRaises(SystemExit):
            summarize_results.parse_prices("1,2")


class MultiSeedRenderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="agora-multiseed-"))
        _write_multiseed_dir(self.tmp)

    def test_summary_aggregates_ci_and_cost_per_pass(self):
        summary = summarize_results.summarize(str(self.tmp))
        self.assertEqual(summary["schema"], "agora-ab-summary-v1")
        self.assertEqual(summary["runs"], 6)
        agora = summary["arms"]["agora"]
        claude = summary["arms"]["claude"]
        self.assertEqual(agora["runs"], 6)
        self.assertEqual(agora["oracle_pass"], 3)
        self.assertEqual(claude["oracle_pass"], 1)
        lo, hi = agora["wilson_95"]
        self.assertTrue(0.0 <= lo <= 0.5 <= hi <= 1.0)
        self.assertIsNotNone(agora["cost_per_passing_task_cny"])
        # cost per passing task > 0 and is total cost / passes
        self.assertGreater(agora["cost_per_passing_task_cny"], 0.0)
        self.assertGreater(claude["cost_per_passing_task_cny"], agora["cost_per_passing_task_cny"])
        self.assertEqual(summary["paired"]["agora_vs_claude"], {
            "both_pass": 1, "only_agora": 2, "only_claude": 0, "neither": 3, "n": 6,
        })

    def test_render_multiseed_has_ci_and_cost_table(self):
        md = summarize_results.render(str(self.tmp))
        self.assertIn("Wilson CI", md)
        self.assertIn("Cost per passing task", md)
        self.assertIn("Paired outcomes", md)
        self.assertIn("task_a", md)
        self.assertIn("task_b", md)
        self.assertIn("6", md)

    def test_legacy_single_run_layout_still_renders(self):
        legacy = Path(tempfile.mkdtemp(prefix="agora-legacy-"))
        (legacy / "k01.json").write_text(json.dumps({
            "agora": _arm(True, inp=10, out=5),
            "claude": _arm(True, inp=20, out=5, ok_flag=None, reason="success"),
        }), encoding="utf-8")
        md = summarize_results.render(str(legacy))
        self.assertIn("Summary over 1 paired tasks", md)
        self.assertIn("| k01 | Agora | PASS | yes |", md)
        self.assertNotIn("Wilson CI", md)

    def test_cli_json_output_and_json_out(self):
        out_json = self.tmp / "cli-summary.json"
        proc = subprocess.run(
            [sys.executable, str(ROOT / "benchmarks" / "summarize_results.py"), str(self.tmp), "--json-out", str(out_json)],
            capture_output=True, text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Wilson CI", proc.stdout)
        data = json.loads(out_json.read_text(encoding="utf-8"))
        self.assertEqual(data["arms"]["agora"]["oracle_pass"], 3)
        proc2 = subprocess.run(
            [sys.executable, str(ROOT / "benchmarks" / "summarize_results.py"), str(self.tmp), "--format", "json"],
            capture_output=True, text=True,
        )
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertEqual(json.loads(proc2.stdout)["runs"], 6)


class WriteMetadataTest(unittest.TestCase):
    def test_write_result_and_metadata_are_sanitized(self):
        out = Path(tempfile.mkdtemp(prefix="agora-meta-"))
        args = SimpleNamespace(
            tasks=["k01"], arms=["agora", "claude"], model="m", base_url="https://example.invalid",
            protocol="anthropic", claude_base_url="", think_budget=8000, context_tokens=200000,
            max_out=16384, max_iterations=60, model_tier="auto", temperature=None, effort="medium", order_seed=0,
        )
        ab_compare.write_task_result(out, "k01", [{
            "seed": 1,
            "agora": {"arm": "agora", "workdir": "/tmp/leak", "reason": "used sk-livesecret999", "wall_s": 1.0, "n_tool_calls": 1},
            "claude": {"arm": "claude", "workdir": "/tmp/leak2", "wall_s": 2.0, "n_tool_calls": 2},
        }])
        ab_compare.write_metadata(out, args, [1], (1.0, 0.1, 4.0))
        task_payload = json.loads((out / "k01.json").read_text(encoding="utf-8"))
        self.assertNotIn("workdir", task_payload["runs"][0]["agora"])
        self.assertNotIn("sk-livesecret999", json.dumps(task_payload))
        meta = json.loads((out / "run_metadata.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["schema"], "agora-ab-multiseed-v1")
        self.assertEqual(meta["seeds"], [1])
        self.assertTrue(meta["residual_asymmetries"])
        self.assertEqual(meta["prices_cny_per_1m_tokens"], {"input": 1.0, "cache_read": 0.1, "output": 4.0})


if __name__ == "__main__":
    unittest.main()


def _arm3(oracle_ok, wall=10.0, inp=1000, out=100, ok_flag=True):
    return {
        "wall_s": wall, "timed_out": False, "iterations": 4, "ok_flag": ok_flag,
        "reason": "model finished", "num_turns": 4, "subtype": "success",
        "usage_sum": {"input_tokens": inp, "cache_read_input_tokens": 0, "output_tokens": out},
        "tools": {"Bash": 3}, "n_tool_calls": 3, "oracle": {"ok": oracle_ok},
    }


class ThreeArmTest(unittest.TestCase):
    def test_summary_and_render_include_kimi(self):
        root = Path(tempfile.mkdtemp(prefix="agora-3arm-"))
        payload = {"task": "t1", "runs": [{
            "seed": 1,
            "agora": _arm3(True),
            "claude": _arm3(False),
            "kimi": _arm3(True, inp=2000, out=200),
        }]}
        (root / "t1.json").write_text(json.dumps(payload), encoding="utf-8")
        summary = summarize_results.summarize(str(root))
        self.assertEqual(set(summary["arms"]), {"agora", "claude", "kimi"})
        self.assertEqual(summary["arms"]["kimi"]["oracle_pass"], 1)
        self.assertEqual(set(summary["paired"]), {"agora_vs_claude", "agora_vs_kimi", "claude_vs_kimi"})
        self.assertEqual(summary["paired"]["agora_vs_kimi"]["both_pass"], 1)
        self.assertEqual(summary["paired"]["claude_vs_kimi"]["only_kimi"], 1)
        md = summarize_results.render(str(root))
        self.assertIn("Kimi Code", md)
        self.assertIn("Paired outcomes Agora vs Kimi Code", md)

    def test_run_kimi_parses_stream_json_and_wire_usage(self):
        tmp = Path(tempfile.mkdtemp(prefix="agora-kimi-fake-"))
        fake_bin = tmp / "kimi"
        fake_bin.write_text(
            "#!/bin/sh\n"
            'echo \'{"role":"meta","type":"system.version","version":"2.10.0"}\'\n'
            'echo \'{"role":"assistant","content":"","tool_calls":[{"type":"function","id":"c1","function":{"name":"Write","arguments":"{}"}}]}\'\n'
            'echo \'{"role":"tool","tool_call_id":"c1","content":"ok"}\'\n'
            'echo \'{"role":"assistant","content":"done"}\'\n'
            'echo \'{"role":"meta","type":"prompt.completed","reason":"completed"}\'\n'
            'd="$KIMI_CODE_HOME/sessions/wd_x/s1/agents/main"\n'
            'mkdir -p "$d"\n'
            'echo \'{"type":"usage.record","usage":{"inputOther":100,"output":20,"inputCacheRead":30,"inputCacheCreation":5}}\' >> "$d/wire.jsonl"\n'
            'echo \'{"type":"usage.record","usage":{"inputOther":200,"output":10,"inputCacheRead":0,"inputCacheCreation":0}}\' >> "$d/wire.jsonl"\n'
            'echo \'{"type":"turn.ended","reason":"completed"}\' >> "$d/wire.jsonl"\n'
            "exit 0\n",
            encoding="utf-8",
        )
        fake_bin.chmod(0o755)
        args = SimpleNamespace(
            home_base=str(tmp / "homes"), kimi_bin=str(fake_bin),
            kimi_model="sensenova/sensenova-6.9-flash", kimi_config=str(tmp / "missing.toml"),
        )
        task = SimpleNamespace(id="t1", prompt="do it", timeout_s=30)
        wd = tmp / "wd"
        wd.mkdir()
        res = ab_compare.run_kimi(args, task, wd, key="", seed=1)
        self.assertTrue(res["ok_flag"])
        self.assertFalse(res["timed_out"])
        self.assertEqual(res["tools"], {"Write": 1})
        self.assertEqual(res["n_tool_calls"], 1)
        self.assertEqual(res["iterations"], 2)
        self.assertEqual(res["usage_sum"], {"input_tokens": 305, "output_tokens": 30, "cache_read_input_tokens": 30})
        self.assertEqual(res["reason"], "completed")


class CappedProcessTest(unittest.TestCase):
    """One hung arm must never wedge the batch past its deadline."""

    def test_captures_normal_output(self):
        proc, out, err, timed_out, secs = ab_compare._run_capped(
            [sys.executable, "-c", "print('hi')"], ROOT, os.environ, 10,
        )
        self.assertFalse(timed_out)
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(out.strip(), b"hi")

    def test_hanging_child_is_killed_at_deadline(self):
        t0 = time.time()
        proc, out, err, timed_out, secs = ab_compare._run_capped(
            [sys.executable, "-c", "import time; time.sleep(60)"], ROOT, os.environ, 1, grace_s=1,
        )
        self.assertTrue(timed_out)
        self.assertLess(time.time() - t0, 6)
        self.assertLess(secs, 6)

    def test_grandchild_holding_pipes_cannot_block_past_grace(self):
        code = (
            "import subprocess, sys, time\n"
            "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(8)'], start_new_session=True)\n"
            "print('started', flush=True)\n"
            "time.sleep(60)\n"
        )
        t0 = time.time()
        proc, out, err, timed_out, secs = ab_compare._run_capped(
            [sys.executable, "-c", code], ROOT, os.environ, 1, grace_s=0.5,
        )
        self.assertTrue(timed_out)
        self.assertLess(time.time() - t0, 5)
