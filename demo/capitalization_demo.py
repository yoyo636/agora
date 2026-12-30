"""End-to-end demonstration of the capitalization loop.

    python3 demo/capitalization_demo.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core.agent import Agent  # noqa: E402

CSV = Path(__file__).resolve().parent / "sales.csv"


def banner(title: str) -> None:
    print("\n" + "=" * 68)
    print(title)
    print("=" * 68)


def main() -> int:
    home = Path(tempfile.mkdtemp(prefix="agora-demo-"))
    agent = Agent(home, name="agora-demo")
    print("agent home: %s" % home)

    banner("1. 冷启动：任务需要 csv.aggregate，但工具箱是空的")
    before = agent.status()
    print("能力清单: %s" % (before["capabilities"] or "空"))
    first = agent.run_task("统计 %s 各地区销售额" % CSV)
    print("结果: ok=%s tool=%s" % (first["ok"], first.get("tool")))
    print("输出: %s" % first.get("output"))
    print("→ agent 现场造了一个工具: %s" % (agent.tools.names() or "无"))

    banner("2. 同一个任务再来一次：不再造工具，直接复用")
    second = agent.run_task("统计 %s 各地区销售额" % CSV)
    print("结果: ok=%s tool=%s" % (second["ok"], second.get("tool")))
    print("→ 复用即资本：工具被第二次使用")

    banner("3. 资本化循环：把这次的摩擦蒸馏成资产并晋升")
    report = agent.cycle()
    print("轮次: %s" % report.round)
    print("发现缺口: %s 个 → 目标能力: %s" % (report.gaps_found, report.gap))
    print("动作: %s  详情: %s" % (report.action, report.detail))
    print("资本: %.2f → %.2f" % (report.capital_before, report.capital_after))
    print("已晋升技能: %s" % {k: v.version for k, v in agent.skills.all_active().items()})

    banner("4. 复用已晋升的技能：资产开始产生价值")
    again = agent.run_task("统计 %s 各地区销售额" % CSV)
    print("结果: ok=%s tool=%s" % (again["ok"], again.get("tool")))
    print("资本: %.2f" % agent.capital.capital())
    print("资产: %s" % {k: v.as_dict() for k, v in agent.capital.assets().items()})

    banner("5. 自主行动：用自己的新能力去干活，并留下产物")
    autonomous = agent.autonomous_round()
    produced = autonomous.get("produced")
    if produced:
        print("产物: %s" % produced["artifact"])
        print("内容摘要: %s" % produced["output"][:160])
    else:
        print("本轮未产生新产物")

    banner("6. 复合后的状态")
    status = agent.status()
    for key in ("tasks_total", "tasks_solved", "capability_index", "capabilities", "skills", "capital", "rounds", "regression"):
        print("%-16s %s" % (key, status[key]))
    print("账本自洽: %s" % status["trace_valid"])

    banner("7. 再跑几轮，看资本是否继续复利")
    for i in range(3):
        result = agent.autonomous_round()
        rep = result["report"]
        print("第 %s 轮: 动作=%s 资本=%.2f 能力指数=%.2f" % (rep["round"], rep["action"], rep["capital_after"], rep["capability_index"]))

    print("\n最终状态: %s" % {k: agent.status()[k] for k in ("capabilities", "capital", "rounds", "capability_index")})
    return 0


if __name__ == "__main__":
    sys.exit(main())
