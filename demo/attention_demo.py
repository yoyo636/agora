"""Demonstration: identity, receipts, refusals and the decision brief.

    python3 demo/attention_demo.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core.agent import Agent  # noqa: E402
from agora.core.obligations import Obligation  # noqa: E402
from agora.core.util import now  # noqa: E402

CSV = Path(__file__).resolve().parents[1] / "demo" / "sales.csv"


def banner(title: str) -> None:
    print("\n" + "=" * 68)
    print(title)
    print("=" * 68)


def main() -> int:
    agent = Agent(Path(tempfile.mkdtemp(prefix="agora-attn-")), name="agora-attn")

    banner("1. 代理身份：它不是工具，是一个可以被验证的主体")
    info = agent.identity_info()
    print("agent_id: %s" % info["agent_id"])
    print("签名后端: %s" % info["key_kind"])
    print("第三方如何验证: %s" % info["credential"]["key"]["verifiable_by"])
    print("说明: %s" % info["credential"]["key"]["note"])

    banner("2. 干活，并且留下可被第三方核对的凭证")
    result = agent.run_task("统计 %s 各地区销售额" % CSV)
    print("任务结果: ok=%s" % result["ok"])
    receipts = agent.receipts.receipts()
    latest = receipts[-1]
    print("凭证 #%s" % latest.id)
    print("  动作: %s" % latest.action)
    print("  能力: %s" % latest.capability)
    print("  授权: %s" % latest.grant_id)
    print("  输入摘要: %s..." % latest.input_digest[:16])
    print("  输出摘要: %s..." % latest.output_digest[:16])
    print("链与签名校验: %s" % agent.verify_receipts())

    banner("3. 劝退：不是所有事它都该自己干")
    risky = agent.run_task("把 %s 发邮件给客户" % CSV)
    print("结果: deferred=%s" % risky.get("deferred"))
    print("理由: %s" % risky.get("output"))
    print("替代方案: %s" % risky.get("alternatives"))

    banner("4. 决策简报：只给你需要拍板的几件事")
    for index in range(3):
        agent.obligations.add(
            Obligation(
                id="obl-%d" % index,
                promisor="agora",
                promisee="human",
                deliverable="第 %d 份交付物" % index,
                due=now() + (index + 1) * 7200,
            )
        )
    agent.obligations.add(
        Obligation(
            id="obl-late",
            promisor="agora",
            promisee="human",
            deliverable="上周就该交的复盘",
            due=now() - 3600,
        )
    )
    agent.obligations.check_breaches()

    items = agent.brief(limit=3)
    for item in items:
        print("- [%s] %s" % (item.source, item.title))
        print("    为什么找你: %s" % item.why)

    banner("5. 你否决之后，它记住，不再问第二遍")
    target = items[0]
    answer = agent.respond(target.id, "reject", note="先别做这个")
    print("已记下: %s" % answer["remembered"])
    again = agent.brief(limit=3)
    print("它还会再问吗: %s" % (target.id in [i.id for i in again]))

    banner("6. 状态")
    status = agent.status()
    for key in ("identity", "receipts", "pending_decisions", "obligations_open", "trace_valid"):
        print("%-18s %s" % (key, status[key]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
