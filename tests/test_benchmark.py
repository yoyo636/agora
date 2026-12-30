"""Offline benchmark: a real project with a real failing test.

The kernel must find the test, read the code, make the smallest correct edit,
re-run the checks, and only then answer. The scripted client reproduces the
shape of a good model's decisions so the kernel's behaviour can be asserted
without a network call; demo/code_benchmark.py runs the same scenario against
a real local model.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agora.core.agent import Agent  # noqa: E402
from agora.core.chat import ScriptedChatClient  # noqa: E402
from agora.core.kernel import Kernel, KernelConfig  # noqa: E402

STATS = '''"""Small statistics helpers."""


def mean(values):
    return sum(values) / len(values)


def median(values):
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle]
'''

TEST = '''import unittest
from stats import median


class StatsTest(unittest.TestCase):
    def test_median_odd(self):
        self.assertEqual(median([3, 1, 2]), 2)

    def test_median_even(self):
        self.assertEqual(median([1, 2, 3, 4]), 2.5)
'''

TASK = "项目里有失败的测试，请定位并修复，让全部测试通过。"

GOOD_SCRIPT = [
    {"tools": [("Glob", {"pattern": "*.py"})]},
    {"tools": [("Bash", {"command": "python3 -m unittest discover"})]},
    {"tools": [("Read", {"file_path": "stats.py"})]},
    {
        "tools": [
            (
                "Edit",
                {
                    "file_path": "stats.py",
                    "old_string": "    ordered = sorted(values)\n    middle = len(ordered) // 2\n    return ordered[middle]\n",
                    "new_string": (
                        "    ordered = sorted(values)\n    middle = len(ordered) // 2\n"
                        "    if len(ordered) % 2:\n        return ordered[middle]\n"
                        "    return (ordered[middle - 1] + ordered[middle]) / 2\n"
                    ),
                },
            )
        ]
    },
    {"tools": [("Bash", {"command": "python3 -m unittest discover"})]},
    {"text": "Fixed median in stats.py to average the two middle values for even-length input; all tests pass."},
]


def make_project() -> Path:
    project = Path(tempfile.mkdtemp(prefix="agora-bench-"))
    (project / "stats.py").write_text(STATS, encoding="utf-8")
    (project / "test_stats.py").write_text(TEST, encoding="utf-8")
    return project


def run_unittest(project: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "unittest", "discover"],
        cwd=str(project),
        capture_output=True,
        text=True,
    )


class BenchmarkTest(unittest.TestCase):
    def test_scripted_successful_session(self):
        project = make_project()
        self.assertNotEqual(run_unittest(project).returncode, 0)

        home = Path(tempfile.mkdtemp(prefix="agora-bench-home-"))
        agent = Agent(home, name="bench")
        config = KernelConfig(working_dir=project)
        kernel = Kernel(agent=agent, config=config, client=ScriptedChatClient(GOOD_SCRIPT))
        result = kernel.run(TASK)

        self.assertTrue(result.ok)
        self.assertEqual(run_unittest(project).returncode, 0)
        tools = [s.tool for s in result.steps]
        self.assertEqual(tools[0], "Glob")
        self.assertIn("Read", tools)
        self.assertIn("Edit", tools)
        self.assertGreaterEqual(tools.count("Bash"), 2)

    def test_kernel_refuses_to_accept_untested_edit(self):
        project = make_project()
        home = Path(tempfile.mkdtemp(prefix="agora-bench-home-"))
        agent = Agent(home, name="bench")
        script = [
            {"tools": [("Glob", {"pattern": "*.py"})]},
            {"tools": [("Read", {"file_path": "stats.py"})]},
            {
                "tools": [
                    (
                        "Edit",
                        {
                            "file_path": "stats.py",
                            "old_string": "return ordered[middle]",
                            "new_string": "return (ordered[middle - 1] + ordered[middle]) / 2 if len(ordered) % 2 == 0 else ordered[middle]",
                        },
                    )
                ]
            },
            {"text": "Done."},
        ]
        kernel = Kernel(agent=agent, config=KernelConfig(working_dir=project), client=ScriptedChatClient(script))
        kernel.run(TASK)
        nudges = [m for m in kernel.messages if m.get("role") == "user" and "verified" in str(m.get("content", ""))]
        self.assertTrue(nudges, "kernel should ask for verification after an unverified edit")


if __name__ == "__main__":
    unittest.main()
