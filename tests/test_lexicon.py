"""Lexicon tests: every special term has a consistent, non-empty mythic mapping."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agora.core import lexicon as lx  # noqa: E402


class LexiconTest(unittest.TestCase):
    def test_core_concepts_are_named(self):
        for key in ("agent", "user", "community", "cycle", "capital_book", "forge", "selftest", "regression", "guardian", "brief"):
            self.assertIn(key, lx.TERMS)
        self.assertEqual(lx.TERMS["cycle"].zh, "点金")
        self.assertEqual(lx.TERMS["cycle"].greek, "Chrysopoeia")
        self.assertEqual(lx.TERMS["agent"].zh, "代蒙")
        self.assertEqual(lx.TERMS["user"].zh, "执政官")

    def test_all_terms_are_complete_and_chinese_first(self):
        for term in lx.TERMS.values():
            with self.subTest(term=term.key):
                self.assertTrue(term.zh)
                self.assertTrue(term.greek)
                self.assertTrue(term.gloss)
                self.assertNotIn(term.greek, term.zh)

    def test_phrase_templates_format_cleanly(self):
        msg = lx.phrase("promote", skill="析表")
        self.assertIn("点金成器", msg)
        self.assertIn("析表", msg)
        brief = lx.phrase("brief.present", count=3)
        self.assertIn("3", brief)

    def test_roman_numerals(self):
        self.assertEqual(lx.numeral(1), "Ⅰ")
        self.assertEqual(lx.numeral(12), "Ⅻ")
        self.assertEqual(lx.numeral(14), "XIV")

    def test_cli_exports_lexicon_and_tokens(self):
        proc = subprocess.run(
            [sys.executable, "-m", "agora.cli", "lexicon", "tokens"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertIn("cycle", data["terms"])
        self.assertIn("marble", data["palette"])

    def test_cycle_greek_flag_adds_inscription(self):
        home = Path(tempfile.mkdtemp(prefix="agora-lex-"))
        task_proc = subprocess.run(
            [sys.executable, "-m", "agora.cli", "--home", str(home), "task", "统计 %s 各地区销售额" % (ROOT / "demo" / "sales.csv")],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        self.assertEqual(task_proc.returncode, 0, task_proc.stderr)
        proc = subprocess.run(
            [sys.executable, "-m", "agora.cli", "--home", str(home), "cycle", "--greek"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertIn("点金成器", data.get("inscription", ""))
        self.assertIn("第 Ⅰ 纪", data.get("epigraph", ""))


if __name__ == "__main__":
    unittest.main()
