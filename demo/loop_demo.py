"""Demonstration: the agent loop.

    python3 demo/loop_demo.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core.agent import Agent  # noqa: E402


def banner(title: str) -> None:
    print("\n" + "=" * 68)
    print(title)
    print("=" * 68)


def show(result: dict) -> None:
    print("ok=%s verified=%s iterations=%s" % (result.get("ok"), result.get("verified"), result.get("iterations")))
    for step in result.get("steps", []):
        print("  步%s [%s] %s → ok=%s verified=%s" % (
            step["index"], step["purpose"], step["capability"] or step["tool"],
            step["ok"], step["verified"]))
    if result.get("error"):
        print("  结束原因: %s" % result["error"])


def main() -> int:
    agent = Agent(Path(tempfile.mkdtemp(prefix="agora-loop-")), name="loop")
    work = Path(tempfile.mkdtemp(prefix="agora-work-"))
    todo = work / "todo.md"
    todo.write_text("# 待办\n- [ ] draft the report\n- [ ] review the PR\n", encoding="utf-8")

    banner("1. 改文件：观察 → 行动 → 读回验证")
    result = agent.run_task("把 %s 里的「draft」改成「finish」" % todo)
    show(result)
    print("文件现在: %s" % todo.read_text(encoding="utf-8").strip().splitlines()[-1])

    banner("2. 写新文件：先看它存不存在，再写，再读回确认")
    out = work / "report.md"
    result = agent.run_task("写入 %s 内容是「# 周报\n本周 3 项完成。」" % out)
    show(result)
    print("文件存在: %s" % out.exists())

    banner("3. 分析任务：一步到位并验证结果非空")
    result = agent.run_task("统计 %s 各地区销售额" % (Path(__file__).resolve().parent / "sales.csv"))
    show(result)
    print("输出: %s" % result["output"])

    banner("4. 它会先看再动：观察步骤在事件账本里")
    for event in agent.trace.events("tool.ok")[-8:]:
        print("  %s ← %s" % (event.payload.get("tool"), str(event.payload.get("args"))[:60]))

    banner("5. 验证失败时不会假装成功")
    empty = Path(tempfile.mkdtemp(prefix="agora-empty-"))

    class Stuck:
        def plan(self, task, available, context=None):
            return {"steps": [{"op": "tool", "tool": available["fs.search"][0],
                               "args": {"path": str(empty), "pattern": "nothing"},
                               "capability": "fs.search"}]}

    agent.planner = Stuck()
    result = agent.run_task("搜索不存在的模式")
    show(result)
    print("→ 空结果没有被当成成功，循环也不在同一件事上空转")

    banner("6. 停下来是因为有理由，不是因为没电了")
    for event in agent.trace.events("loop.end")[-3:]:
        print("  ok=%s done=%s verified=%s iterations=%s ← %s" % (
            event.payload.get("ok"), event.payload.get("done"), event.payload.get("verified"),
            event.payload.get("iterations"), event.payload.get("reason")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
