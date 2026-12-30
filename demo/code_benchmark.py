"""Real benchmark: run the programming kernel against a local model.

    python3 demo/code_benchmark.py --model qwen2.5:3b

Builds a throwaway project with a real failing test, asks the kernel to make
all tests pass, then checks the project's own test suite and prints metrics
(iterations, tool calls, whether it read/edited/verified). Everything is local:
no network beyond the configured OpenAI-compatible endpoint.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core.agent import Agent  # noqa: E402
from agora.core.chat import OpenAIChatClient, pick_model  # noqa: E402
from agora.core.kernel import Kernel, KernelConfig, SYSTEM_PROMPT  # noqa: E402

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

SCRIPT = [
    {"tools": [("Glob", {"pattern": "*.py"})]},
    {"tools": [("Bash", {"command": "python3 -m unittest discover"})]},
    {"tools": [("Read", {"file_path": "stats.py"})]},
    {
        "tools": [
            (
                "Edit",
                {
                    "file_path": "stats.py",
                    "line_start": 11,
                    "new_string": (
                        "    if len(ordered) % 2:\n"
                        "        return ordered[middle]\n"
                        "    return (ordered[middle - 1] + ordered[middle]) / 2"
                    ),
                },
            )
        ]
    },
    {"tools": [("Bash", {"command": "python3 -m unittest discover"})]},
    {"text": "Fixed median in stats.py: even-length input now averages the two middle values. All tests pass."},
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="")
    parser.add_argument("--max-iterations", type=int, default=30)
    parser.add_argument("--scripted", action="store_true", help="use the deterministic scripted model (offline)")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    model = "scripted" if args.scripted else (args.model or pick_model())
    project = Path(tempfile.mkdtemp(prefix="agora-bench-"))
    (project / "stats.py").write_text(STATS, encoding="utf-8")
    (project / "test_stats.py").write_text(TEST, encoding="utf-8")
    home = Path(tempfile.mkdtemp(prefix="agora-bench-home-"))

    before = subprocess.run([sys.executable, "-m", "unittest", "discover"], cwd=str(project), capture_output=True, text=True)
    agent = Agent(home, name="bench")
    config = KernelConfig(
        working_dir=project,
        model=model,
        max_iterations=args.max_iterations,
        system=agent.kernel_system_prompt(SYSTEM_PROMPT),
    )
    if args.scripted:
        from agora.core.chat import ScriptedChatClient

        client = ScriptedChatClient(SCRIPT)
    else:
        client = OpenAIChatClient(model=model)
    kernel = Kernel(agent=agent, config=config, client=client)
    result = kernel.run(TASK)

    if args.verbose:
        for step in result.steps:
            mark = "ok " if step.ok else "ERR"
            detail = (step.output or step.error).replace("\n", " ")[:120]
            print("[%s] %-10s %s" % (mark, step.tool, detail))

    after = subprocess.run([sys.executable, "-m", "unittest", "discover"], cwd=str(project), capture_output=True, text=True)
    tools = [s.tool for s in result.steps]
    report = {
        "model": model,
        "tests_failed_before": before.returncode != 0,
        "tests_pass_after": after.returncode == 0,
        "iterations": result.iterations,
        "tool_calls": result.tool_calls,
        "read": "Read" in tools or "Grep" in tools,
        "edited": "Edit" in tools or "Write" in tools,
        "verified": "Bash" in tools,
        "kernel_ok": result.ok,
        "reason": result.reason,
        "answer": result.text.strip()[:400],
    }
    import json

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["tests_pass_after"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
