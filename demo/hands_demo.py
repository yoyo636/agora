"""Demonstration: the agent's hands.

    python3 demo/hands_demo.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core.agent import Agent  # noqa: E402
from agora.core.grants import Grant  # noqa: E402
from agora.core.util import new_id  # noqa: E402


def banner(title: str) -> None:
    print("\n" + "=" * 68)
    print(title)
    print("=" * 68)


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="agora-hands-"))
    agent = Agent(Path(tempfile.mkdtemp(prefix="agora-home-")), name="hands")

    todo = work / "todo.md"
    todo.write_text("# 待办\n- [ ] 写周报\n- [ ] 修 bug\n", encoding="utf-8")

    banner("1. 天生有手：不需要先学任何领域能力")
    print("内置能力: %s" % agent.tools.capabilities())

    banner("2. 读")
    result = agent.run_task("读取 %s" % todo)
    print("输出: %s" % result["output"])

    banner("3. 改：真的把文件改了")
    result = agent.run_task("把 %s 里的「写周报」改成「写月报」" % todo)
    print("输出: %s" % result["output"])
    print("文件现在长这样:\n%s" % todo.read_text(encoding="utf-8"))

    banner("4. 搜")
    result = agent.run_capability("fs.search", {"path": str(work), "pattern": "修"})
    print("输出: %s" % result["output"])

    banner("5. 写：新文件")
    new_file = work / "report.md"
    result = agent.run_capability("fs.write", {"path": str(new_file), "content": "# 周报\n本周完成 3 项。\n"})
    print("输出: %s" % result["output"])
    print("文件内容: %s" % new_file.read_text(encoding="utf-8").strip())

    banner("6. 破坏性动作默认被拦下")
    result = agent.run_capability("fs.delete", {"path": str(todo)})
    print("结果: blocked=%s" % result.get("blocked"))
    print("理由: %s" % result.get("output"))
    print("文件还在吗: %s" % todo.exists())

    banner("7. 给一份显式授权，它就能做了")
    agent.grants.add(Grant(id=new_id("g"), scope=["*"], destructive_ok=True, notes="演示授权"))
    result = agent.run_capability("fs.delete", {"path": str(todo)})
    print("结果: ok=%s %s" % (result.get("ok"), result.get("output")))
    print("文件还在吗: %s" % todo.exists())

    banner("8. 每次动手都留了凭证和变更记录")
    mutations = agent.trace.events("mutation")
    print("变更记录 %s 条:" % len(mutations))
    for event in mutations:
        payload = event.payload
        print("  %s → %s（%s… → %s…）" % (payload.get("path"), payload.get("capability"), str(payload.get("before"))[:8], str(payload.get("after"))[:8]))
    print("凭证链: %s" % agent.verify_receipts())

    banner("9. 被拦下的动作会出现在你的简报里")
    items = agent.brief()
    for item in items:
        print("- [%s] %s" % (item.source, item.title))
    return 0


if __name__ == "__main__":
    sys.exit(main())
