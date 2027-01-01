"""Cross-platform process helpers (agora.core.proc).

The suite runs on macOS/Linux; the Windows branches are exercised by
monkeypatching ``proc.IS_WINDOWS`` so the logic is verified without a
Windows host. Everything that used to be POSIX-only (process groups,
killpg, bash-flavoured shell=True, locale-default decoding) goes through
this module.
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agora.core import proc
from agora.core.devtools import is_destructive_command
from agora.core.runtime import detect_checks


class TestShellSelection(unittest.TestCase):
    def test_posix_shell_argv_is_plain_string(self):
        if proc.IS_WINDOWS:
            self.skipTest("POSIX only")
        self.assertEqual(proc.shell_argv("echo hi"), "echo hi")

    def test_posix_shell_name(self):
        if proc.IS_WINDOWS:
            self.skipTest("POSIX only")
        self.assertEqual(proc.shell_name(), "bash")

    def test_windows_shell_argv_prefers_bash(self):
        with mock.patch.object(proc, "IS_WINDOWS", True), \
                mock.patch.object(proc, "_windows_bash", return_value=r"C:\Git\bin\bash.exe"):
            argv = proc.shell_argv("rm -rf build")
            self.assertEqual(argv, [r"C:\Git\bin\bash.exe", "-lc", "rm -rf build"])
            self.assertEqual(proc.shell_name(), "bash (Git Bash)")

    def test_windows_shell_argv_falls_back_to_cmd(self):
        with mock.patch.object(proc, "IS_WINDOWS", True), \
                mock.patch.object(proc, "_windows_bash", return_value=None):
            self.assertEqual(proc.shell_argv("dir"), "dir")
            self.assertEqual(proc.shell_name(), "cmd.exe")

    def test_windows_bash_note_mentions_python(self):
        with mock.patch.object(proc, "IS_WINDOWS", True), \
                mock.patch.object(proc, "_windows_bash", return_value="bash.exe"):
            note = proc.shell_note()
        self.assertIn("Git Bash", note)
        self.assertIn("python", note)

    def test_windows_cmd_note_warns_about_syntax(self):
        with mock.patch.object(proc, "IS_WINDOWS", True), \
                mock.patch.object(proc, "_windows_bash", return_value=None):
            note = proc.shell_note()
        self.assertIn("cmd.exe", note)
        self.assertIn("python", note)

    def test_posix_note_names_bash_and_python3(self):
        if proc.IS_WINDOWS:
            self.skipTest("POSIX only")
        note = proc.shell_note()
        self.assertIn("bash", note)
        self.assertIn("python3", note)

    def test_shell_env_prefix_posix_uses_export(self):
        if proc.IS_WINDOWS:
            self.skipTest("POSIX only")
        prefix = proc.shell_env_prefix({"PYTHONDONTWRITEBYTECODE": "1"})
        self.assertIn("export PYTHONDONTWRITEBYTECODE=", prefix)
        self.assertTrue(prefix.rstrip().endswith(";"))

    def test_shell_env_prefix_cmd_uses_set(self):
        with mock.patch.object(proc, "IS_WINDOWS", True), \
                mock.patch.object(proc, "_windows_bash", return_value=None), \
                mock.patch.dict(os.environ, {"ComSpec": r"C:\Windows\system32\cmd.exe"}):
            prefix = proc.shell_env_prefix({"A": "1"})
        self.assertIn('set "A=1"', prefix)
        self.assertIn("&&", prefix)

    def test_shell_env_prefix_empty_mapping(self):
        self.assertEqual(proc.shell_env_prefix({}), "")


class TestTextRun(unittest.TestCase):
    def test_utf8_decoding_is_forced(self):
        result = proc.text_run(
            [sys.executable, "-c", "print('中文 ok')"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("中文 ok", result.stdout)

    def test_run_shell_captures_output(self):
        result = proc.run_shell("echo hello-agora")
        self.assertEqual(result.returncode, 0)
        self.assertIn("hello-agora", result.stdout)

    def test_run_shell_passes_stdin(self):
        result = proc.run_shell("cat", input_text="payload-123")
        if result.returncode != 0:
            self.skipTest("cat unavailable on this host")
        self.assertIn("payload-123", result.stdout)


class TestSpawnAndTreeKill(unittest.TestCase):
    def test_posix_spawn_kwargs_have_session(self):
        if proc.IS_WINDOWS:
            self.skipTest("POSIX only")
        self.assertEqual(proc._spawn_kwargs(), {"start_new_session": True})

    def test_windows_spawn_kwargs_empty(self):
        with mock.patch.object(proc, "IS_WINDOWS", True):
            self.assertEqual(proc._spawn_kwargs(), {})

    @staticmethod
    def _sleep_child():
        return subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **proc._spawn_kwargs(),
        )

    def test_kill_tree_stops_child(self):
        child = self._sleep_child()
        proc.kill_tree(child)
        child.wait(timeout=15)
        self.assertIsNotNone(child.poll())

    def test_terminate_tree_stops_child(self):
        child = self._sleep_child()
        proc.terminate_tree(child)
        try:
            child.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill_tree(child)
            child.wait(timeout=15)
            self.fail("terminate_tree did not stop the child")
        self.assertIsNotNone(child.poll())

    def test_kill_tree_on_dead_process_is_noop(self):
        child = self._sleep_child()
        proc.kill_tree(child)
        child.wait(timeout=15)
        proc.kill_tree(child)  # must not raise
        self.assertIsNotNone(child.poll())


class TestWindowsDestructivePatterns(unittest.TestCase):
    def test_windows_destructive_commands_are_caught(self):
        self.assertTrue(is_destructive_command("rd /s /q C:\\build"))
        self.assertTrue(is_destructive_command("del /s /q *.tmp"))
        self.assertTrue(is_destructive_command("Remove-Item -Recurse -Force C:\\x"))
        self.assertTrue(is_destructive_command("format C:"))
        self.assertTrue(is_destructive_command("diskpart"))

    def test_benign_windows_commands_pass(self):
        self.assertFalse(is_destructive_command("dir /b"))
        self.assertFalse(is_destructive_command("del results.txt"))
        self.assertFalse(is_destructive_command("Remove-Item old.txt"))


class TestPythonCommand(unittest.TestCase):
    def test_python_cmd_follows_platform(self):
        # PYTHON_CMD is computed at import time; assert it matches the host.
        self.assertEqual(proc.PYTHON_CMD, "python" if proc.IS_WINDOWS else "python3")

    def test_detect_checks_uses_platform_python(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
            (root / "tests").mkdir()
            (root / "tests" / "test_x.py").write_text("", encoding="utf-8")
            checks = detect_checks(root)
        self.assertTrue(checks)
        self.assertTrue(checks[0].startswith(proc.PYTHON_CMD + " -m unittest"))


class TestSystemPromptShellNote(unittest.TestCase):
    def test_prompt_carries_shell_environment(self):
        from agora.core.kernel import SYSTEM_PROMPT
        self.assertIn("Shell environment", SYSTEM_PROMPT)
        self.assertIn(proc.PYTHON_CMD + " -m unittest", SYSTEM_PROMPT)


if __name__ == "__main__":
    unittest.main()
