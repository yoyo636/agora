"""Tests for benchmarks/paired_sign_test.py — pure statistics and pairing."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from benchmarks.paired_sign_test import (  # noqa: E402
    _binom_two_sided,
    _fisher_two_sided,
    collect,
    report,
    score,
)


class TestBinom(unittest.TestCase):
    def test_no_discordant_pairs_is_certain(self):
        self.assertEqual(_binom_two_sided(0, 0), 1.0)

    def test_all_one_way_n6(self):
        # 6-0 discordant: p = 2 * (1/64) = 0.03125
        self.assertAlmostEqual(_binom_two_sided(6, 6), 0.03125, places=5)

    def test_all_one_way_n4(self):
        self.assertAlmostEqual(_binom_two_sided(4, 4), 0.125, places=5)

    def test_even_split_is_never_significant(self):
        self.assertEqual(_binom_two_sided(3, 6), 1.0)

    def test_extremes_are_most_significant(self):
        # k=0 (all one way) is the most significant end; p grows toward n/2.
        for n in (5, 8, 11):
            p0 = _binom_two_sided(0, n)
            for k in range(1, n // 2 + 1):
                self.assertGreaterEqual(_binom_two_sided(k, n), p0)


class TestFisher(unittest.TestCase):
    def test_degenerate_table_is_never_significant(self):
        self.assertEqual(_fisher_two_sided(0, 0, 0, 0), 1.0)

    def test_perfect_separation_n6_vs_n6(self):
        # 6/6 vs 0/6 must be maximal significance for this table size.
        p = _fisher_two_sided(6, 0, 0, 6)
        self.assertLess(p, 0.01)

    def test_9v5_of_9v9_close_to_computed_reference(self):
        # g13 9-seed standing: agora 9/9 clean vs claude 5/9 clean.
        p = _fisher_two_sided(9, 0, 5, 4)
        self.assertTrue(0.05 < p < 0.15)

    def test_identical_rates_are_one(self):
        self.assertAlmostEqual(_fisher_two_sided(3, 3, 3, 3), 1.0, places=4)


class TestPairing(unittest.TestCase):
    def _run(self, arm, ok, wall):
        return {"arm": arm, "oracle_ok": ok, "wall_s": wall, "timed_out": False}

    def test_collect_reads_paired_task_json(self):
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            payload = {"runs": [{
                "seed": 1,
                "agora": {"arm": "agora", "wall_s": 10.0, "oracle": {"ok": True}},
                "claude": {"arm": "claude", "wall_s": 20.0, "oracle": {"ok": True}},
            }]}
            path = Path(td) / "t1.json"
            path.write_text(json.dumps(payload))
            records = collect([td])
        self.assertIn(("t1", 1, "agora"), records)
        self.assertIn(("t1", 1, "claude"), records)

    def test_score_marks_wall_at_timeout_unclean(self):
        pairs = score({
            ("t", 1, "agora"): {"oracle_ok": True, "wall_s": 100.0, "timed_out": False},
            ("t", 1, "claude"): {"oracle_ok": True, "wall_s": 900.0, "timed_out": False},
        })
        self.assertTrue(pairs[0]["agora"]["clean"])
        self.assertFalse(pairs[0]["claude"]["clean"])

    def test_score_requires_both_arms(self):
        pairs = score({("t", 1, "agora"): {"oracle_ok": True, "wall_s": 5.0}})
        self.assertEqual(pairs, [])

    def test_report_counts_discordant_only(self):
        pairs = [
            {"task": "t", "seed": 1,
             "agora": {"pass": True, "clean": True, "wall": 10.0},
             "claude": {"pass": True, "clean": False, "wall": 900.0}},
            {"task": "t", "seed": 2,
             "agora": {"pass": True, "clean": True, "wall": 11.0},
             "claude": {"pass": True, "clean": False, "wall": 900.0}},
            {"task": "t", "seed": 3,
             "agora": {"pass": True, "clean": True, "wall": 12.0},
             "claude": {"pass": True, "clean": True, "wall": 20.0}},
        ]
        text = report(pairs)
        self.assertIn("clean: discordant 2 (agora-only 2, claude-only 0)", text)
        self.assertIn("agora faster in 3/3 pairs — wall sign test p = 2.50e-01", text)
        self.assertIn("sign test p = 0.5000", text)

    def test_empty_run_list_is_tolerated(self):
        self.assertEqual(collect([]), {})


if __name__ == "__main__":
    unittest.main()
