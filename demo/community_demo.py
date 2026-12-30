"""Demonstration: two agents, one shared capability market.

    python3 demo/community_demo.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core.agent import Agent  # noqa: E402

CSV = Path(__file__).resolve().parents[1] / "demo" / "sales.csv"


def banner(title: str) -> None:
    print("\n" + "=" * 68)
    print(title)
    print("=" * 68)


def main() -> int:
    shared = Path(tempfile.mkdtemp(prefix="agora-community-"))
    author = Agent(Path(tempfile.mkdtemp(prefix="agora-author-")), name="author", community_home=shared)
    reader = Agent(Path(tempfile.mkdtemp(prefix="agora-reader-")), name="reader", community_home=shared)

    banner("1. author 什么都不懂，只能自己造")
    print("author 的工具箱: %s" % (author.tools.names() or "空"))
    author.run_task("统计 %s 各地区销售额" % CSV)
    print("造完之后: %s" % author.tools.names())

    banner("2. 资本化一轮，把能力晋升并挂到共享市场")
    report = author.cycle()
    print("动作: %s  技能: %s" % (report.action, report.detail.get("skill")))
    print("市场条目: %s" % [(l.skill, l.owner, l.capability) for l in author.community.listings()])
    print("市场里的代码: %s" % [m["skill"] for m in author.community.artifacts()])

    banner("3. reader 从市场直接安装，不重复造轮子")
    print("reader 的工具箱: %s" % (reader.tools.names() or "空"))
    tool = reader.install_capability("auto_csv_aggregate", 1)
    print("安装到: %s (来源: %s)" % (tool.name, tool.origin))
    result = reader.run_task("统计 %s 各地区销售额" % CSV)
    print("reader 独立完成: ok=%s" % result["ok"])
    print("reader 是否需要自己造工具: %s" % (reader.trace.count("tool.needed") > 0))

    banner("4. 社区成员与声誉")
    for name, member in sorted(reader.community.members().items()):
        print("%-8s 声誉=%.1f 交付=%d 失败=%d 发布=%s" % (name, member.reputation, member.deliveries, member.failures, member.published))

    banner("5. 长周期目标：agent 自己往下推")
    goal = reader.create_goal(
        title="每周销售复盘",
        milestones=["统计 %s 各地区销售额" % CSV],
        autonomy=2,
        budget=2.0,
    )
    for _ in range(2):
        step = reader.advance_goal(goal.id)
        print("推进结果: %s  进度: %.0f%%" % (step["outcome"], reader.goals.get(goal.id).progress * 100))
    print("目标状态: %s" % reader.goals.get(goal.id).status)
    return 0


if __name__ == "__main__":
    sys.exit(main())
