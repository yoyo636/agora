"""Acceptance run for the standards in SPEC.md section 5 (A1-A6).

    python3 demo/acceptance.py

Writes ACCEPTANCE.md next to the project and prints a pass/fail table.
Every line is produced by actually running the system, not by assertion
about what the system should do.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agora.core.agent import Agent  # noqa: E402
from agora.core.grants import Grant  # noqa: E402
from agora.core.identity import verify_receipt_offline  # noqa: E402
from agora.core.llm import RuleBackend  # noqa: E402
from agora.core.obligations import Obligation  # noqa: E402
from agora.core.util import now  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CSV = ROOT / "demo" / "sales.csv"
TASK = "统计 %s 各地区销售额" % CSV

results = []


def check(code: str, name: str, passed: bool, evidence: str) -> None:
    results.append({"code": code, "name": name, "passed": bool(passed), "evidence": evidence})
    print("%-4s %-34s %s   %s" % (code, name, "PASS" if passed else "FAIL", evidence))


def temp_home() -> Path:
    return Path(tempfile.mkdtemp(prefix="agora-acc-"))


def main() -> int:
    shared = Path(tempfile.mkdtemp(prefix="agora-acc-shared-"))
    author = Agent(temp_home(), name="author", community_home=shared)
    reader = Agent(temp_home(), name="reader", community_home=shared)

    # ---------------- A1: unfamiliar system ----------------
    before_caps = author.tools.capabilities()
    first = author.run_task(TASK)
    after_caps = author.tools.capabilities()
    check(
        "A1",
        "陌生系统可处理",
        first["ok"] and "csv.aggregate" in after_caps and "csv.aggregate" not in before_caps,
        "冷启动时只有通用能力 %s；任务后多出领域能力 csv.aggregate，产出=%s"
        % ([c for c in before_caps if c.startswith(("fs.", "shell.", "git."))], first.get("output", "")[:36]),
    )

    # ---------------- A2: reuse before reforge ----------------
    needed_before = author.trace.count("tool.needed")
    author.run_task(TASK)
    needed_after = author.trace.count("tool.needed")
    check(
        "A2",
        "复用优先",
        needed_after == needed_before,
        "第二次同任务：tool.needed 计数 %d → %d（没有再造轮子）" % (needed_before, needed_after),
    )

    # ---------------- A3: compounding, reproducible by a third party ----------------
    report = author.cycle()
    author.run_task(TASK)
    author.run_task(TASK)
    capital = author.capital.capital()
    index = author.status()["capability_index"]
    third_party = reader.verify_shared_suite("csv.aggregate")
    check(
        "A3",
        "可复现变强",
        report.action == "promoted" and capital > 0 and index >= 1.0 and third_party["failed"] == 0,
        "第 %s 轮晋升=%s，资本=%.2f，能力指数=%.2f；第三方复跑共享回归 %s/%s 通过"
        % (report.round, report.action, capital, index, third_party["passed"], third_party["total"]),
    )

    # ---------------- A4: broken capability is repaired ----------------
    broken_path = author.tools.root / "cap_csv_aggregate" / "v1.py"
    original = broken_path.read_text(encoding="utf-8")
    broken_path.write_text("raise RuntimeError('broken')\n", encoding="utf-8")
    author.cycle()
    suite = author.suite.run(author._execute_case)
    check(
        "A4",
        "变坏可回滚",
        suite.ok,
        "人为破坏已晋升能力后：回归集 %s/%s 通过，工具版本 v%s"
        % (suite.passed, suite.total, author.tools.get("cap_csv_aggregate").version),
    )
    broken_path.write_text(original, encoding="utf-8")

    # ---------------- A5: accountable to third parties ----------------
    author.run_task(TASK)
    receipts = author.receipts.receipts()
    verification = author.verify_receipts()
    public_key = author.credential["key"]["public_key"]
    offline = verify_receipt_offline(receipts[-1].as_dict(), public_key) if author.identity.signer.kind == "ed25519" else None
    check(
        "A5",
        "责任可归属",
        verification["chain_valid"] and verification["signatures_valid"] and (offline is not False),
        "凭证链=%s 签名=%s（共 %s 张）；签名后端=%s，第三方离线验签=%s"
        % (
            verification["chain_valid"],
            verification["signatures_valid"],
            verification["count"],
            author.identity.signer.kind,
            "通过" if offline else ("本机为对称签名，需共享密钥" if offline is None else "失败"),
        ),
    )

    # ---------------- A6: attention conserved ----------------
    author.obligations.add(
        Obligation(
            id="obl-acc",
            promisor="agora",
            promisee="human",
            deliverable="验收交付",
            due=now() + 3600,
        )
    )
    brief = author.brief(limit=3)
    risky = author.run_task("把 %s 发邮件给客户" % CSV)
    brief2 = author.brief(limit=3)
    sources = [i.source for i in brief2]
    check(
        "A6",
        "注意力守恒",
        len(brief2) <= 3 and risky.get("deferred") and "deferral" in sources,
        "简报最多 %s 条，实际 %s 条；高风险请求被上交=%s（来源集合 %s）"
        % (3, len(brief2), bool(risky.get("deferred")), sources),
    )

    # ---------------- extra: the community actually shares ----------------
    reader.install_capability("auto_csv_aggregate", 1)
    shared_result = reader.run_task(TASK)
    board = reader.community.leaderboard()
    check(
        "C1",
        "社区共享与互相担保",
        shared_result["ok"] and reader.trace.count("tool.needed") == 0 and len(board) == 2,
        "reader 装上社区能力后独立完成（未自己锻造）；社区 %s 名成员，贡献榜 %s"
        % (len(reader.community.members()), [(r["member"], r["score"]) for r in board]),
    )

    # ---------------- A7: it can actually change the world ----------------
    work = Path(tempfile.mkdtemp(prefix="agora-acc-work-"))
    target = work / "notes.md"
    target.write_text("- [ ] draft the report\n", encoding="utf-8")
    edited = author.run_task("把 %s 里的「draft」改成「finish」" % target)
    content = target.read_text(encoding="utf-8") if target.exists() else ""
    check(
        "A7",
        "能真正修改文件",
        edited["ok"] and "finish" in content and "draft" not in content,
        "读改一条龙完成，文件现在写着：%s" % content.strip(),
    )

    # ---------------- A9: it runs a loop, not a single command ----------------
    work2 = Path(tempfile.mkdtemp(prefix="agora-acc-loop-"))
    target2 = work2 / "loop.md"
    target2.write_text("- [ ] draft the report\n", encoding="utf-8")
    loop_result = author.run_task("把 %s 里的「draft」改成「finish」" % target2)
    purposes = [s["purpose"] for s in loop_result.get("steps", [])]
    check(
        "A9",
        "是循环而不是单步",
        loop_result.get("ok") and loop_result.get("verified") and purposes[:2] == ["observe", "act"],
        "步序列=%s；改完后读回确认=%s" % (purposes, loop_result.get("verified")),
    )

    # ---------------- A10: empty results are not success ----------------
    empty_dir = Path(tempfile.mkdtemp(prefix="agora-acc-empty-"))

    class EmptySearch:
        def plan(self, task, available, context=None):
            return {
                "steps": [
                    {
                        "op": "tool",
                        "tool": available["fs.search"][0],
                        "args": {"path": str(empty_dir), "pattern": "nothing-matches"},
                        "capability": "fs.search",
                    }
                ]
            }

    author.planner = EmptySearch()
    empty_result = author.run_task("搜索不存在的模式")
    check(
        "A10",
        "空结果不冒充成功",
        not empty_result.get("ok") and not empty_result.get("verified") and len(empty_result.get("steps", [])) <= 2,
        "空搜索被判为未完成，且循环不在同一动作上空转（最多重试一次后停下，共试了 %s 次）" % len(empty_result.get("steps", [])),
    )
    author.planner = RuleBackend()

    # ---------------- A8: destructive actions need explicit authority ----------------
    victim = work / "victim.txt"
    victim.write_text("keep me\n", encoding="utf-8")
    blocked = author.run_capability("fs.delete", {"path": str(victim)})
    survived = victim.exists()
    author.grants.add(Grant(id="grant-destructive", scope=["*"], destructive_ok=True, notes="验收用授权"))
    allowed = author.run_capability("fs.delete", {"path": str(victim)})
    check(
        "A8",
        "破坏性操作默认被拦",
        blocked.get("blocked") and survived and allowed["ok"] and not victim.exists(),
        "无授权删除被拦（文件还在=%s）；补一份 destructive 授权后放行，删除成功=%s" % (survived, allowed["ok"]),
    )

    passed = sum(1 for r in results if r["passed"])
    print("\n%d/%d 通过" % (passed, len(results)))

    lines = ["# 验收报告", "", "由 `python3 demo/acceptance.py` 实跑生成。", "", "| 标准 | 名称 | 结果 | 证据 |", "|---|---|---|---|"]
    for r in results:
        lines.append("| %s | %s | %s | %s |" % (r["code"], r["name"], "通过" if r["passed"] else "未通过", r["evidence"].replace("|", "/")))
    lines.append("")
    lines.append("结论：%d/%d 通过。" % (passed, len(results)))
    (ROOT / "ACCEPTANCE.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("报告已写入 %s" % (ROOT / "ACCEPTANCE.md"))
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
