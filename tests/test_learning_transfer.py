"""Tests for the cross-session learning transfer experiment (#8)."""

from __future__ import annotations

import json
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks"))

import learning_transfer as lt  # noqa: E402


def _write_skill(home: Path, name: str, version: int, kind: str, title: str, text: str) -> None:
    root = home / "skills"
    (root / name).mkdir(parents=True, exist_ok=True)
    index_path = root / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {"active": {}}
    index.setdefault("active", {})[name] = version
    index_path.write_text(json.dumps(index), encoding="utf-8")
    (root / name / ("v%d.json" % version)).write_text(
        json.dumps({"name": name, "version": version, "kind": kind, "entry": {"title": title, "text": text}}),
        encoding="utf-8",
    )


class ParseTest(unittest.TestCase):
    def test_parse_run_output(self):
        out = (
            "All done.\n---\n"
            "session=sess_abc iterations=7 tool_calls=5 compactions=1 ok=True reason=model finished\n"
            "usage: input=1,900 cache_read=900 output=230  est_cost=¥0.0028\n"
        )
        info = lt.parse_run_output(out)
        self.assertEqual(info["session_id"], "sess_abc")
        self.assertEqual(info["iterations"], 7)
        self.assertEqual(info["tool_calls"], 5)
        self.assertTrue(info["ok_flag"])
        self.assertEqual(info["reason"], "model finished")
        self.assertEqual(info["usage"], {"input_tokens": 1900, "cache_read_input_tokens": 900, "output_tokens": 230})
        self.assertAlmostEqual(info["est_cost_cny"], 0.0028)

    def test_parse_without_usage_line(self):
        info = lt.parse_run_output("session=s iterations=1 tool_calls=0 compactions=0 ok=False reason=cost budget reached\n")
        self.assertFalse(info["ok_flag"])
        self.assertEqual(info["reason"], "cost budget reached")
        self.assertEqual(info["usage"]["output_tokens"], 0)
        self.assertIsNone(info["est_cost_cny"])


class SkillsAndTriggersTest(unittest.TestCase):
    def test_active_procedures_only_procedure_kind(self):
        home = Path(tempfile.mkdtemp(prefix="agora-lt-home-"))
        _write_skill(home, "lesson_read-before-edit", 2, "procedure", "Read before editing", "read first")
        _write_skill(home, "cap_text_count", 1, "capability", "Count", "code")
        got = lt.active_procedures(home)
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["id"], "read-before-edit")
        self.assertEqual(got[0]["name"], "lesson_read-before-edit")
        self.assertEqual(got[0]["title"], "Read before editing")

    def test_scan_lesson_triggers_counts_error_matches(self):
        home = Path(tempfile.mkdtemp(prefix="agora-lt-home-"))
        sessions = home / "sessions"
        sessions.mkdir()
        lines = [
            {"type": "message", "message": {"role": "tool", "content": "Error: old_string is ambiguous: it appears 3 times in a.py"}},
            {"type": "message", "message": {"role": "tool", "content": "file contents with old_string not found text"}},
            {"type": "message", "message": {"role": "tool", "content": "Error: something unrelated"}},
        ]
        (sessions / "s.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
        hits = lt.scan_lesson_triggers(home, ["read-before-edit", "verify-after-change"])
        self.assertEqual(hits["read-before-edit"], 1)
        self.assertEqual(hits["verify-after-change"], 0)

    def test_scan_repair_tool_lesson_counts_tool_errors(self):
        home = Path(tempfile.mkdtemp(prefix="agora-lt-home-"))
        sessions = home / "sessions"
        sessions.mkdir()
        lines = [
            {"message": {"role": "tool", "name": "Bash", "content": "Error: exit 1"}},
            {"message": {"role": "tool", "name": "Bash", "content": "all fine"}},
            {"message": {"role": "tool", "name": "Edit", "content": "Error: old_string not found"}},
        ]
        (sessions / "s.jsonl").write_text("\n".join(json.dumps(x) for x in lines), encoding="utf-8")
        hits = lt.scan_lesson_triggers(home, ["repair_Bash", "repair_Edit"])
        self.assertEqual(hits, {"repair_Bash": 1, "repair_Edit": 1})

    def test_publish_safe_scrubs_local_paths(self):
        clean = lt.publish_safe({"body": "failed at /private/var/folders/ab/cd/T/x and /Users/alice/proj sk-abcdef123456"})
        self.assertNotIn("/Users/alice", clean["body"])
        self.assertNotIn("var/folders", clean["body"])
        self.assertNotIn("sk-abcdef123456", clean["body"])
        self.assertIn("<local-path>", clean["body"])

    def test_redact_lesson_body_drops_concrete_excerpt(self):
        raw = (
            "Before calling Bash, check its inputs and context: in earlier sessions Bash failed repeatedly "
            "(for example total 0 drwxr-xr-x 2 alice staff 64 Jan 1 . /Users/alice/secret [exit 1]). "
            "Do not retry the same arguments on a guess."
        )
        out = lt.redact_lesson_body(raw)
        self.assertNotIn("alice", out)
        self.assertNotIn("drwxr-xr-x", out)
        self.assertNotIn("/Users/", out)
        self.assertIn("<excerpt omitted", out)
        self.assertIn("Before calling Bash", out)
        self.assertTrue(out.endswith("Do not retry the same arguments on a guess."))
        # Already-sanitized bodies (path replaced and closing paren eaten) must still be redacted.
        pre = raw.replace("/Users/alice/secret", "<local-path>").replace("1]).", "1]")
        pre = lt.publish_safe(pre)
        out2 = lt.redact_lesson_body(pre)
        self.assertNotIn("drwxr-xr-x", out2)
        self.assertIn("<excerpt omitted", out2)

    def test_build_jobs_is_deterministic_and_complete(self):
        a = lt.build_jobs(["t1", "t2"], [1, 2, 3], order_seed=7)
        b = lt.build_jobs(["t1", "t2"], [1, 2, 3], order_seed=7)
        self.assertEqual(a, b)
        self.assertEqual(len(a), 6)
        self.assertEqual(set(a), {(t, s) for t in ("t1", "t2") for s in (1, 2, 3)})


class SummarizeTest(unittest.TestCase):
    def _rec(self, arm, task, seed, ok, hits=None, lessons=None):
        return {
            "task": task, "seed": seed, "arm": arm, "oracle_ok": ok, "agent_ok": ok, "timed_out": False,
            "wall_s": 10.0, "iterations": 5, "tool_calls": 4, "est_cost_cny": 0.1,
            "usage": {"input_tokens": 100, "cache_read_input_tokens": 50, "output_tokens": 20},
            "injected_lessons": lessons or [], "lesson_trigger_hits": hits or {},
        }

    def test_paired_and_lessons_summary(self):
        recs = [
            self._rec("control", "t1", 1, False),
            self._rec("treatment", "t1", 1, True, {"read-before-edit": 0}, ["read-before-edit"]),
            self._rec("control", "t1", 2, True),
            self._rec("treatment", "t1", 2, True, {"read-before-edit": 1}, ["read-before-edit"]),
        ]
        summary = lt.summarize_experiment(recs)
        self.assertEqual(summary["arms"]["control"]["oracle_pass"], 1)
        self.assertEqual(summary["arms"]["treatment"]["oracle_pass"], 2)
        self.assertEqual(summary["arms"]["treatment"]["clean_finish"], 2)
        self.assertEqual(summary["paired"], {"both_pass": 1, "only_control": 0, "only_treatment": 1, "neither": 0, "n": 2})
        st = summary["lessons"]["read-before-edit"]
        self.assertEqual(st["runs"], 2)
        self.assertEqual(st["runs_with_trigger"], 1)
        self.assertEqual(st["runs_without_trigger"], 1)
        self.assertEqual(st["hits"], 1)
        md = lt.render_markdown(summary, {"lessons": [{"name": "lesson_read-before-edit", "title": "Read before editing"}]},
                                {"model": "m", "base_url": "u", "protocol": "anthropic", "seeds": [1, 2],
                                 "mine_tasks": ["a"], "eval_tasks": ["t1"], "prices": "1,0.1,4"})
        self.assertIn("Treatment (mined lessons)", md)
        self.assertIn("read-before-edit", md)
        self.assertIn("both pass 1", md)


class RunSingleTest(unittest.TestCase):
    def test_treatment_copies_lessons_and_records_usage(self):
        tmp = Path(tempfile.mkdtemp(prefix="agora-lt-run-"))
        template = tmp / "template"
        _write_skill(template, "lesson_verify-after-change", 1, "procedure", "Prove changes", "verify")

        def fake_prepare(task):
            wd = tmp / "wd"
            wd.mkdir(exist_ok=True)
            return wd

        def fake_executor(args, task, workdir, home, key):
            if home.name.endswith("treatment-0") or "treatment" in home.name:
                sessions = home / "sessions"
                sessions.mkdir(exist_ok=True)
                (sessions / "s.jsonl").write_text(
                    json.dumps({"message": {"role": "tool", "content": "Error: Traceback (most recent call last): boom"}}) + "\n",
                    encoding="utf-8",
                )
            return {
                "returncode": 0, "timed_out": False, "wall_s": 3.5,
                "stdout": "done\nsession=sess_x iterations=4 tool_calls=3 compactions=0 ok=True reason=model finished\n"
                          "usage: input=500 cache_read=100 output=40  est_cost=¥0.0",
                "stderr": "",
            }

        args = types.SimpleNamespace(keep_workdirs=False, keep_homes=True)
        task = types.SimpleNamespace(id="t1", domain="backend", prompt="do", timeout_s=10)
        fake_oracle = lambda task, wd: {"ok": True, "detail": "ok"}
        ctrl = lt.run_single(args, task, 1, "control", template, "k", tmp, fake_executor, fake_prepare, fake_oracle)
        treat = lt.run_single(args, task, 1, "treatment", template, "k", tmp, fake_executor, fake_prepare, fake_oracle)
        self.assertEqual(ctrl["injected_lessons"], [])
        self.assertEqual(treat["injected_lessons"], ["verify-after-change"])
        self.assertTrue(treat["oracle_ok"])
        self.assertEqual(treat["iterations"], 4)
        self.assertEqual(treat["usage"], {"input_tokens": 500, "cache_read_input_tokens": 100, "output_tokens": 40})
        self.assertEqual(treat["lesson_trigger_hits"]["verify-after-change"], 1)


if __name__ == "__main__":
    unittest.main()
