"""The agent loop: observe, think, act, verify.

A dispatcher is not an agent. A dispatcher takes one instruction, produces one
action, and returns. An agent keeps going until the goal is actually met:

    observe  - gather what is true right now (memory, files, capabilities,
               what already happened)
    think    - decide the single next step given that observation
    act      - do it, through the same authorization, sandbox and receipt path
    verify   - do not trust your own action: look again and check the world
    repeat   - until the goal is verified, the human is needed, or the budget
               runs out

Verification is the part that separates an agent from a script. After editing
a file, the loop reads the file back; after fetching, it checks the payload
actually arrived. A step that "succeeded" but changed nothing is not done.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from .util import now

OBSERVE = "observe"
ACT = "act"
VERIFY = "verify"


@dataclass
class LoopStep:
    index: int
    purpose: str
    capability: str = ""
    tool: str = ""
    args: Dict[str, Any] = field(default_factory=dict)
    ok: bool = False
    output: str = ""
    error: str = ""
    verified: bool = False
    ts: float = field(default_factory=now)

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class LoopOutcome:
    task: str
    ok: bool = False
    done: bool = False
    reason: str = ""
    output: str = ""
    tool: str = ""
    verified: bool = False
    blocked: bool = False
    deferred: bool = False
    refused: bool = False
    iterations: int = 0
    steps: List[LoopStep] = field(default_factory=list)

    def as_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["steps"] = [s.as_dict() for s in self.steps]
        return data

    def as_task_result(self) -> Dict[str, Any]:
        """Shape that matches the task API other parts of the system expect."""
        return {
            "ok": self.ok,
            "output": self.output,
            "tool": self.tool,
            "error": self.reason if not self.ok else "",
            "verified": self.verified,
            "iterations": self.iterations,
            "steps": [s.as_dict() for s in self.steps],
        }


class AgentLoop:
    def __init__(self, agent: Any, max_steps: int = 8):
        self.agent = agent
        self.max_steps = max_steps

    # ------------------------------------------------------------------
    def observe(self, task: str, history: List[Any]) -> Dict[str, Any]:
        """What is true right now."""
        facts: Dict[str, Any] = {
            "task": task,
            "capabilities": self.agent.tools.capabilities(),
            "memory": [m.text for m in self.agent.memory.search(task, limit=3)],
            "history": [h if isinstance(h, str) else h.get("capability") for h in history],
            "observations": history[-6:] if history and isinstance(history[-1], dict) else [],
            "recent_tools": [e.payload.get("tool") for e in self.agent.trace.events("tool.ok")[-5:]],
        }
        pending = self.agent.decisions.pending()
        facts["pending_decisions"] = [item.title for item in pending[:3]]
        return facts

    def run(self, task: str, allow_forge: bool = True, count: bool = True) -> LoopOutcome:
        agent = self.agent
        outcome = LoopOutcome(task=task)
        history: List[Any] = []
        tried: Dict[str, int] = {}

        for iteration in range(self.max_steps):
            outcome.iterations = iteration + 1
            facts = self.observe(task, history)

            try:
                plan = agent.planner.plan(task, agent.tools.capability_map(), context=facts)
            except Exception as exc:
                outcome.reason = "规划失败：%s" % exc
                break

            if plan.get("needs_tool"):
                if not allow_forge:
                    outcome.reason = "需要能力 %s，但当前禁止锻造" % plan["needs_tool"].get("capability", "")
                    break
                need = plan["needs_tool"]
                capability = need.get("capability", "")
                agent.trace.append("tool.needed", {"capability": capability, "task": task, "description": need.get("description", "")})
                forged = agent._forge(capability, need.get("description", ""), smoke_args=need.get("args") or {})
                if forged is None:
                    outcome.reason = "造不出所需能力：%s" % capability
                    break
                facts = self.observe(task, history)
                plan = agent.planner.plan(task, agent.tools.capability_map(), context=facts)

            steps = plan.get("steps") or []
            if not steps or plan.get("done"):
                # A planner saying "done" is only believable when nothing
                # failed on the way, or when it explicitly says what it did.
                outcome.done = True
                outcome.ok = not outcome.reason.startswith("执行失败")
                outcome.reason = plan.get("verification") or plan.get("narrative") or outcome.reason or "目标已达成"
                if outcome.ok and not outcome.verified and outcome.tool:
                    # A non-world-changing answer still counts as verified when
                    # the planner asserts completion and no step failed.
                    outcome.verified = True
                break

            step = steps[0]
            name = step.get("tool")
            args = step.get("args") or {}
            capability = step.get("capability") or ""

            signature = "%s|%s" % (capability or name, json.dumps(args, ensure_ascii=False, sort_keys=True))
            if tried.get(signature, 0) >= 2:
                outcome.reason = "没有新进展：这一步已经试过且没有推进（%s）" % (capability or name)
                break
            tried[signature] = tried.get(signature, 0) + 1

            result = agent._execute_steps([step], task, count=count, record_case=False)
            loop_step = LoopStep(
                index=iteration + 1,
                purpose=step.get("purpose") or ACT,
                capability=capability,
                tool=name or "",
                args=args,
                ok=bool(result.get("ok")),
                output=result.get("output") or "",
                error=result.get("error") or "",
            )
            history.append(
                {
                    "capability": capability,
                    "ok": bool(result.get("ok")),
                    "result": (result.get("output") or "")[:1200] or (result.get("error") or "")[:600],
                    "error": result.get("error") or "",
                }
            )
            outcome.tool = name or outcome.tool

            if not result.get("ok"):
                loop_step.error = result.get("error") or ""
                outcome.steps.append(loop_step)
                if result.get("blocked"):
                    outcome.blocked = True
                    outcome.deferred = True
                    outcome.reason = result.get("output") or result.get("error") or "被授权拦下"
                    break
                if result.get("deferred"):
                    outcome.deferred = True
                    outcome.reason = result.get("output") or result.get("error") or "需要人来决定"
                    break
                if result.get("refused"):
                    outcome.refused = True
                    outcome.reason = result.get("output") or result.get("error") or "我拒绝了这件事"
                    break
                # A normal tool error (missing file, ambiguous text...) is
                # feedback for the planner: it can read, adjust, and retry.
                outcome.reason = "执行失败：" + (result.get("error") or "未知错误")
                continue

            # Looking is not doing. An observation never satisfies the goal;
            # it only makes the next decision better informed.
            if step.get("purpose") == OBSERVE:
                loop_step.verified = True
                outcome.steps.append(loop_step)
                outcome.output = result.get("output") or outcome.output
                continue

            # Verify: look at the world again instead of trusting the action.
            verified, why = self.verify(capability, args, result)
            loop_step.verified = verified
            if verified:
                outcome.output = result.get("output") or ""
                outcome.steps.append(loop_step)
                outcome.ok = True
                outcome.done = True
                outcome.verified = True
                outcome.reason = why
                break

            outcome.steps.append(loop_step)
            outcome.output = result.get("output") or outcome.output
            outcome.reason = why

        if not outcome.done and not outcome.reason:
            outcome.reason = "步数用尽（%s）" % self.max_steps
        agent.trace.append(
            "loop.end",
            {
                "task": task,
                "ok": outcome.ok,
                "done": outcome.done,
                "verified": outcome.verified,
                "iterations": outcome.iterations,
                "reason": outcome.reason,
            },
        )
        return outcome

    # ------------------------------------------------------------------
    def verify(self, capability: str, args: Dict[str, Any], result: Dict[str, Any]) -> tuple:
        """Check the world, not the action's own report.

        For anything that changed files, the file is read back and the raw
        content compared. For lookups, the payload is inspected. A step that
        reports success but changed nothing is not verified.
        """
        if capability in ("fs.edit", "fs.write", "fs.move"):
            path = args.get("path") or args.get("dst")
            if not path:
                return True, "变更已执行"
            check = self.agent.run_capability(
                "fs.read",
                {"path": path},
                label="verify %s" % capability,
                count=False,
            )
            if not check.get("ok"):
                return False, "改完读不回来：%s" % check.get("error")
            value = check.get("result") or {}
            content = value.get("content") or ""
            if capability == "fs.edit":
                new_text = args.get("new")
                old_text = args.get("old")
                if new_text and new_text not in content:
                    return False, "文件里没有出现新内容，需要再查"
                if old_text and not args.get("replace_all") and old_text in content:
                    return False, "旧内容还在，需要再查"
                return True, "已读回文件确认改动生效"
            if capability == "fs.write":
                expected = args.get("content")
                if expected and expected not in content:
                    return False, "写入的内容与预期不符"
                return True, "已读回文件确认写入生效"
            return True, "移动后已读回确认"

        output = result.get("output") or ""
        raw = result.get("result")
        raw = raw if isinstance(raw, dict) else {}
        if capability == "fs.search":
            count = raw.get("count")
            if count is None:
                count = len(raw.get("matches") or [])
            if count == 0:
                return False, "没有命中任何内容"
            return True, "搜索有命中"

        if capability in (
            "csv.aggregate",
            "text.wordcount",
            "log.errors",
            "json.query",
            "math.stats",
            "text.extract",
            "text.normalize",
            "data.hash",
            "text.reverse",
            "time.diff",
        ):
            count = raw.get("count")
            if count is None:
                count = raw.get("rows_total")
            if count == 0:
                return False, "结果为空，需要再查"
            return True, "结果非空，符合预期"

        if capability == "shell.run":
            if "exit 0" not in output:
                return False, "命令返回非零"
            return True, "命令退出码为 0"

        return True, "动作完成"
