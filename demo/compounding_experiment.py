"""Controlled experiment: does capitalization compound?

Two groups face the exact same stream of work. Each wave introduces NEW
capabilities the agent has never forged before, plus repeats of earlier ones.

  capitalized - after each wave it runs capitalization cycles. Forged
                tools are promoted into skills and kept for life.
  static      - never capitalizes. Between waves its toolkit is wiped, so
                every wave it has to rediscover and reforge from scratch.

If compounding is real, the capitalized group should need fewer forge
operations over the stream and end with a much larger capability stock.

    python3 demo/compounding_experiment.py
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core.agent import Agent  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo"

CSV = str(DEMO / "sales.csv")
LOG = str(DEMO / "orders.log")
NOTE = str(DEMO / "notes.txt")
CONF = str(DEMO / "conf.json")

# Each wave adds new kinds of work that have never been forged before.
WAVES = [
    ["统计 %s 各地区销售额" % CSV],
    ["统计 %s 各地区销售额" % CSV, "统计 %s 日志里的 ERROR" % LOG],
    [
        "统计 %s 日志里的 ERROR" % LOG,
        "统计 %s 的词数" % NOTE,
        "计算 %s 的 sha256 哈希" % NOTE,
    ],
    [
        "统计 %s 的词数" % NOTE,
        "整理去重 %s 的内容" % NOTE,
        "查询 %s 里的用户名字，query 是「user.name」" % CONF,
    ],
    [
        "查询 %s 里的用户名字，query 是「user.name」" % CONF,
        "把 %s 的内容反转" % NOTE,
        "统计 %s 各地区销售额" % CSV,
        "提取 %s 里的订单号" % LOG,
    ],
]

# The final exam: every capability the stream touched, with forging switched
# off. Whoever still can do the work got there by capitalizing, not by
# starting over.
EVAL = [
    "统计 %s 各地区销售额" % CSV,
    "统计 %s 日志里的 ERROR" % LOG,
    "统计 %s 的词数" % NOTE,
    "计算 %s 的 sha256 哈希" % NOTE,
    "整理去重 %s 的内容" % NOTE,
    "查询 %s 里的用户名字，query 是「user.name」" % CONF,
    "把 %s 的内容反转" % NOTE,
    "提取 %s 里的订单号" % LOG,
]


def run_eval(agent: Agent) -> dict:
    """Solve the whole exam without forging anything."""
    solved = 0
    details = []
    for task in EVAL:
        outcome = agent.run_task(task, allow_forge=False)
        if outcome["ok"]:
            solved += 1
        details.append({"task": task.split(" ")[0], "ok": bool(outcome["ok"])})
    return {"solved": solved, "total": len(EVAL), "details": details}


def run_group(capitalize: bool) -> dict:
    home = Path(tempfile.mkdtemp(prefix="agora-exp-"))
    agent = Agent(home, name="exp-%s" % ("cap" if capitalize else "static"))
    log = []
    for wave_index, tasks in enumerate(WAVES, start=1):
        if not capitalize:
            # Never capitalized: every wave starts with an empty toolkit.
            shutil.rmtree(str(agent.tools.root), ignore_errors=True)
            agent.tools.root.mkdir(parents=True, exist_ok=True)

        solved = 0
        forged_before = agent.trace.count("tool.forged")
        for task in tasks:
            if agent.run_task(task)["ok"]:
                solved += 1
        forged = agent.trace.count("tool.forged") - forged_before

        if capitalize:
            agent.cycle()
            # And reuse what it capitalized: that reuse is what compounds.
            agent.autonomous_round()

        log.append(
            {
                "wave": wave_index,
                "tasks": len(tasks),
                "solved": solved,
                "forged": forged,
                "capabilities": len(agent.tools.capabilities()),
                "capital": round(agent.capital.capital(), 2),
            }
        )
    result = {
        "name": agent.name,
        "waves": log,
        "capital": agent.capital.capital(),
        "capabilities": agent.tools.capabilities(),
        "skills": list(agent.skills.all_active().keys()),
    }
    return result, agent


def main() -> int:
    (DEMO / "orders.log").write_text(
        "INFO start\nERROR boom\nWARN slow\nERROR again\norder-101\norder-102\n", encoding="utf-8"
    )
    (DEMO / "notes.txt").write_text("alpha beta gamma\nalpha delta\n", encoding="utf-8")
    (DEMO / "conf.json").write_text('{"user": {"name": "linbo"}}', encoding="utf-8")

    cap, cap_agent = run_group(True)
    static, static_agent = run_group(False)

    cap_eval = run_eval(cap_agent)
    static_eval = run_eval(static_agent)

    total_tasks = sum(w["tasks"] for w in cap["waves"])
    cap_solved = sum(w["solved"] for w in cap["waves"])
    static_solved = sum(w["solved"] for w in static["waves"])
    cap_forged = sum(w["forged"] for w in cap["waves"])
    static_forged = sum(w["forged"] for w in static["waves"])

    print("波次 | 任务数 | 资本化组完成 | 不资本化组完成 | 资本化组新造 | 不资本化组新造")
    for i, w in enumerate(cap["waves"]):
        s = static["waves"][i]
        print(" %d   |  %2d   |      %2d      |       %2d       |      %2d      |      %2d" % (w["wave"], w["tasks"], w["solved"], s["solved"], w["forged"], s["forged"]))

    print("\n总计: 资本化组完成 %d/%d，造工具 %d 次；不资本化组完成 %d/%d，造工具 %d 次" % (cap_solved, total_tasks, cap_forged, static_solved, total_tasks, static_forged))
    print("能力指数: 资本化组 %.2f vs 不资本化组 %.2f" % (cap_solved / total_tasks, static_solved / total_tasks))
    print("最终能力种类: 资本化组 %d 种（%s） vs 不资本化组 %d 种" % (len(cap["capabilities"]), cap["capabilities"], len(static["capabilities"])))
    print("最终资本: 资本化组 %.2f vs 不资本化组 %.2f" % (cap["capital"], static["capital"]))

    # Last wave is the real test: only the capitalized group keeps its stock.
    last_cap = cap["waves"][-1]["solved"] / cap["waves"][-1]["tasks"]
    last_static = static["waves"][-1]["solved"] / static["waves"][-1]["tasks"]
    print("最后一波完成率: 资本化组 %.0f%% vs 不资本化组 %.0f%%" % (last_cap * 100, last_static * 100))

    print("\n--- 结业测验：禁用锻造，只看存量能力 ---")
    print("资本化组: %d/%d（存量能力 %s）" % (cap_eval["solved"], cap_eval["total"], cap["capabilities"]))
    print("不资本化组: %d/%d（存量能力 %s）" % (static_eval["solved"], static_eval["total"], static["capabilities"]))
    retention = cap_eval["solved"] / float(cap_eval["total"])
    static_retention = static_eval["solved"] / float(static_eval["total"])

    ok = (
        cap_solved == total_tasks
        and cap_forged < static_forged
        and len(cap["capabilities"]) >= 6
        and retention > static_retention
        and retention >= 0.75
    )
    print("\n结论: %s" % (
        "PASS —— 资本化组用 %d 次锻造覆盖全部 %d 个任务，不资本化组用了 %d 次；禁用锻造后资本化组仍保有 %d/%d 的能力（%.0f%%），不资本化组只剩 %d/%d（%.0f%%）"
        % (
            cap_forged, total_tasks, static_forged,
            cap_eval["solved"], cap_eval["total"], retention * 100,
            static_eval["solved"], static_eval["total"], static_retention * 100,
        )
        if ok else "FAIL"
    ))

    report = {
        "capitalized": cap,
        "static": static,
        "eval_capitalized": cap_eval,
        "eval_static": static_eval,
        "pass": ok,
    }
    (ROOT / "COMPOUNDING.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
