import os
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run(code: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


class StartupLazyImportTests(unittest.TestCase):
    def test_cli_import_does_not_load_agent(self) -> None:
        proc = _run(
            "import sys, agora.cli; "
            "assert 'agora.core.agent' not in sys.modules, 'agent pulled in by cli import'; "
            "print('ok')"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "ok")

    def test_parser_build_does_not_load_agent(self) -> None:
        proc = _run(
            "import sys; "
            "from agora.cli import build_parser; "
            "build_parser(); "
            "assert 'agora.core.agent' not in sys.modules, 'agent pulled in by build_parser'; "
            "print('ok')"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "ok")

    def test_agora_agent_attribute_is_lazy_and_still_resolves(self) -> None:
        proc = _run(
            "import sys, agora; "
            "assert 'agora.core.agent' not in sys.modules, 'agent pulled in by package import'; "
            "from agora import Agent; "
            "import agora.core.agent as mod; "
            "assert Agent is mod.Agent; "
            "assert agora.Agent is mod.Agent; "
            "print('ok')"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "ok")

    def test_unknown_attribute_raises_attribute_error(self) -> None:
        proc = _run(
            "import agora\n"
            "try:\n"
            "    agora.nope\n"
            "except AttributeError as exc:\n"
            "    assert 'nope' in str(exc)\n"
            "    print('ok')\n"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "ok")


if __name__ == "__main__":
    unittest.main()
