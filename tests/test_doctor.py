import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core.doctor import format_checks, run_checks


class DoctorTest(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="agora-doctor-")) / "agent-home"

    def _by_name(self, checks):
        return {c["name"]: c for c in checks}

    def test_ok_checks_with_key_and_secret_not_leaked(self):
        secret = "sk-super-secret-value"
        checks = run_checks(self.home, "sensenova-6.9-flash", env={"AGORA_LLM_API_KEY": secret})
        by_name = self._by_name(checks)
        self.assertEqual(by_name["python"]["status"], "ok")
        self.assertEqual(by_name["home"]["status"], "ok")
        self.assertEqual(by_name["model"]["status"], "ok")
        self.assertIn("medium", by_name["model"]["detail"])
        self.assertEqual(by_name["credentials"]["status"], "ok")
        self.assertIn("AGORA_LLM_API_KEY", by_name["credentials"]["detail"])
        rendered = format_checks(checks)
        self.assertNotIn(secret, rendered)
        self.assertIn("agora doctor", rendered)
        self.assertTrue((self.home).is_dir())

    def test_remote_endpoint_without_key_warns(self):
        checks = run_checks(self.home, "qwen2.5:3b", env={}, base_url="https://api.example.com/v1")
        creds = self._by_name(checks)["credentials"]
        self.assertEqual(creds["status"], "warn")
        self.assertIn("AGORA_LLM_API_KEY", creds["detail"])

    def test_local_endpoint_or_explicit_key_needs_no_env(self):
        local = self._by_name(run_checks(self.home, "qwen2.5:3b", env={}, base_url="http://127.0.0.1:11434/v1"))
        self.assertEqual(local["credentials"]["status"], "ok")
        default = self._by_name(run_checks(self.home, "qwen2.5:3b", env={}))
        self.assertEqual(default["credentials"]["status"], "ok")
        explicit = self._by_name(run_checks(self.home, "qwen2.5:3b", env={}, base_url="https://x.test/v1", api_key="sk-x"))
        self.assertEqual(explicit["credentials"]["status"], "ok")
        self.assertNotIn("sk-x", explicit["credentials"]["detail"])

    def test_binary_override_is_respected_only_when_file_exists(self):
        missing = self._by_name(run_checks(self.home, "qwen2.5:3b", env={"AGORA_BLENDER_BIN": "/nope/blender"}))
        self.assertEqual(missing["blender"]["status"], "warn")
        fake = self.home / "fake-blender"
        self.home.mkdir(parents=True, exist_ok=True)
        fake.write_text("#!/bin/sh\n", encoding="utf-8")
        found = self._by_name(run_checks(self.home, "qwen2.5:3b", env={"AGORA_BLENDER_BIN": str(fake)}))
        self.assertEqual(found["blender"]["status"], "ok")
        self.assertEqual(found["blender"]["detail"], str(fake))

    def test_probe_success_and_failure_are_reported(self):
        ok = self._by_name(run_checks(self.home, "qwen2.5:3b", env={}, probe=lambda: (True, "reachable")))
        self.assertEqual(ok["probe"]["status"], "ok")
        self.assertIn("reachable", ok["probe"]["detail"])
        failed = self._by_name(run_checks(self.home, "qwen2.5:3b", env={}, probe=lambda: (False, "HTTP 401")))
        self.assertEqual(failed["probe"]["status"], "fail")
        self.assertIn("HTTP 401", failed["probe"]["detail"])
        raised = self._by_name(run_checks(self.home, "qwen2.5:3b", env={}, probe=lambda: (_ for _ in ()).throw(RuntimeError("boom"))))
        self.assertEqual(raised["probe"]["status"], "fail")
        self.assertIn("boom", raised["probe"]["detail"])

    def test_cli_parser_wires_doctor(self):
        from agora.cli import build_parser

        parser = build_parser()
        args = parser.parse_args(["doctor", "--model", "qwen2.5:3b", "--probe", "--json"])
        self.assertEqual(args.func.__name__, "cmd_doctor")
        self.assertEqual(args.model, "qwen2.5:3b")
        self.assertTrue(args.probe)
        self.assertTrue(args.json)
        self.assertEqual(args.home, "~/.agora")


if __name__ == "__main__":
    unittest.main()
