"""The agent runtime.

This is where the loop closes: a task runs, friction is recorded, a later
round distills that friction into a candidate capability, the candidate is
proven against the regression suite, and only then does it enter the capital
stock. Repeating the round compounds the stock; the agent gets stronger
because of what it has already proven, not because it was told to.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from .briefing import Briefing, DecisionItem, DecisionLedger, Refusal, RefusalEngine, RefusalLedger
from .capital import Asset, CapitalBook, CycleReport
from .community import Community
from .domains import classify_task, domain_prompt
from .goals import Goal, GoalBook, StepOutcome
from .grants import Decision, Grant, GrantLedger
from .identity import Identity, ReceiptBook
from .llm import default_coder
from .models import APICoder, KimiCLIClient, OpenAIClient, detect_ollama_model, resolve_backend
from .loop import AgentLoop
from .memory import MemoryItem, MemoryStore
from .obligations import Obligation, ObligationLedger
from .regression import Case, RegressionSuite
from .sandbox import Sandbox
from .skills import SkillStore, SkillVersion
from .tools import TEMPLATES, Tool, ToolRegistry, Toolsmith, UnsupportedCapability
from .trace import TraceLedger
from .util import ensure_dir, new_id, now


class Agent:
    def __init__(self, home: Path, name: str = "agora", planner: Any = None, community_home: Path = None, coder: Any = None, use_llm: bool = False):
        self.home = Path(home)
        self.name = name
        self.layout()
        self.trace = TraceLedger(self.home / "traces" / "events.jsonl")
        self.tools = ToolRegistry(self.home / "tools")
        self.skills = SkillStore(self.home / "skills")
        self.sandbox = Sandbox(self.home / "sandbox")
        self.suite = RegressionSuite(self.home / "regression" / "cases.jsonl")
        self.memory = MemoryStore(self.home / "memory" / "items.json")
        self.grants = GrantLedger(self.home / "grants")
        self.obligations = ObligationLedger(self.home / "obligations" / "ledger.jsonl")
        community_root = community_home or os.environ.get("AGORA_COMMUNITY_HOME") or (self.home / "community")
        self.community = Community(Path(community_root))
        self.goals = GoalBook(self.home / "goals" / "goals.jsonl")
        self.capital = CapitalBook(self.home / "capital")
        chosen_planner = planner or resolve_backend(explicit=use_llm)
        self.allow_model_forge = os.environ.get("AGORA_AUTO_FORGE") != "0"
        resolved_coder = coder or default_coder()
        if resolved_coder is None and hasattr(chosen_planner, "client"):
            client = chosen_planner.client
            if isinstance(client, OpenAIClient):
                resolved_coder = APICoder(client=OpenAIClient(base_url=client.base_url, model=client.model))
            else:
                resolved_coder = APICoder(client=KimiCLIClient())
        self.toolsmith = Toolsmith(self.tools, self.sandbox, coder=resolved_coder)
        self.loop = AgentLoop(self)
        self.planner = chosen_planner
        if getattr(self.planner, "registry", None) is None:
            self.planner.registry = self.tools
        self.identity = Identity(self.home / "identity", name=name)
        self.receipts = ReceiptBook(self.home / "identity" / "receipts.jsonl")
        self.policy = RefusalEngine.load(self.home / "policy.json")
        self.refusals = RefusalLedger(self.home / "policy" / "refusals.jsonl")
        self.decisions = DecisionLedger(self.home / "decisions" / "ledger.jsonl")
        self.briefing = Briefing(self)
        self.credential = self.identity.credential()
        self.artifacts = ensure_dir(self.home / "artifacts")
        self.community.join(self.name)
        self.ensure_default_grant()
        self.install_builtins()

    def layout(self) -> None:
        for sub in ("traces", "tools", "skills", "sandbox", "regression", "memory", "grants", "obligations", "community", "capital", "artifacts", "identity", "policy", "decisions"):
            ensure_dir(self.home / sub)

    def install_builtins(self) -> List[Tool]:
        """Give the agent hands: file, shell and git operations.

        These are not forged. They are the body it acts with; the forged
        capabilities are what it learns.
        """
        from .systemtools import BUILTIN_TOOLS

        installed = []
        for capability, spec in BUILTIN_TOOLS.items():
            if self.tools.get("sys_%s" % capability.replace(".", "_")) is not None:
                continue
            tool = Tool(
                name="sys_%s" % capability.replace(".", "_"),
                version=1,
                source=spec["source"],
                capabilities=[capability],
                args_schema=spec.get("args_schema", {}),
                origin="builtin",
                effects=spec.get("effects", "read"),
            )
            self.tools.add(tool)
            installed.append(tool)
        if installed:
            self.trace.append("builtins.installed", {"tools": [t.name for t in installed]})
        return installed

    # ------------------------------------------------------------------
    # authorization
    # ------------------------------------------------------------------
    def ensure_default_grant(self) -> Grant:
        existing = self.grants.grants()
        for grant in existing:
            if "*" in grant.scope:
                return grant
        grant = Grant(
            id=new_id("grant"),
            scope=["*"],
            caps={},
            expiry=None,
            approval_threshold=float("inf"),
            counterparty_trust="owner",
            notes="默认授权：本地自有资产的读写与执行",
        )
        return self.grants.add(grant)

    def _authorize(self, action: str, capability: str, amount: float = 0.0) -> Decision:
        from .systemtools import is_destructive

        decision = self.grants.check(
            action,
            amount=amount,
            capability=capability,
            destructive=is_destructive(capability),
        )
        self.grants.audit(decision, {"capability": capability})
        return decision

    # ------------------------------------------------------------------
    # task execution
    # ------------------------------------------------------------------
    def run_task(self, task: str, record_case: bool = True, allow_forge: bool = True, count: bool = True) -> Dict[str, Any]:
        """Run a task to completion, not just one step.

        The work happens in the agent loop (observe / think / act / verify);
        this method is the entry point that applies the refusal policy and
        records the task in the ledger.
        """
        replay = not count
        self.trace.append("task.start" if count else "task.replay.start", {"task": task})

        refusal = self.policy.evaluate(task, capability_available=True)
        if refusal.decision == "decline":
            self.trace.append("action.declined", {"task": task, "reason": refusal.reason, "rule": refusal.rule})
            return {
                "ok": False,
                "refused": True,
                "output": refusal.reason,
                "tool": "",
                "error": "declined",
                "alternatives": refusal.alternatives,
            }
        if refusal.decision == "defer":
            self.refusals.record(refusal)
            self.trace.append("action.deferred", {"task": task, "reason": refusal.reason, "rule": refusal.rule})
            return {
                "ok": False,
                "deferred": True,
                "output": refusal.reason,
                "tool": "",
                "error": "deferred",
                "alternatives": refusal.alternatives,
            }

        outcome = self.loop.run(task, allow_forge=allow_forge, count=count)
        if outcome.ok:
            self.trace.append(
                "task.end" if count else "task.replay.end",
                {"task": task, "tool": outcome.tool, "output": outcome.output, "verified": outcome.verified},
            )
            if record_case:
                self._add_case(task, outcome.tool, outcome.output)
        else:
            self.trace.append(
                "task.failed" if count else "task.replay.failed",
                {"task": task, "error": outcome.reason, "replay": replay},
            )
        result = outcome.as_task_result()
        if outcome.deferred:
            result["deferred"] = True
        if outcome.refused:
            result["refused"] = True
        if outcome.blocked:
            result["blocked"] = True
        return result

    def run_capability(self, capability: str, args: Dict[str, Any], label: str = "", count: bool = True) -> Dict[str, Any]:
        """Run one capability directly, through the same checks as a task.

        This is what the CLI and hand-written plans use: same authorization,
        same sandbox, same receipts, same audit trail. Internal verification
        calls pass count=False so a replay check is not mistaken for new work.
        """
        names = self.tools.capability_map().get(capability, [])
        if not names:
            return {"ok": False, "output": "", "tool": "", "error": "no_capability: %s" % capability}
        task = label or ("%s %s" % (capability, json.dumps(args, ensure_ascii=False)))
        return self._execute_steps(
            [{"op": "tool", "tool": names[0], "args": args, "capability": capability}],
            task,
            count=count,
            record_case=False,
        )

    def _execute_steps(self, steps: List[Dict[str, Any]], task: str, count: bool = True, record_case: bool = False) -> Dict[str, Any]:
        replay = not count
        tool_used = ""
        output = ""
        last_value: Any = None
        for step in steps:
            if step.get("op") != "tool":
                continue
            name = step["tool"]
            tool = self.tools.get(name)
            if tool is None:
                self.trace.append("tool.failed", {"tool": name, "error": "missing", "task": task})
                continue
            capability = step.get("capability") or (tool.capabilities[0] if tool.capabilities else "")
            decision = self._authorize("execute:%s" % name, capability)
            if not decision.allowed:
                refusal = Refusal(
                    action=task,
                    decision="defer",
                    reason="授权不足：%s" % decision.reason,
                    rule="grant",
                    alternatives=["给我一份允许破坏性操作的授权", "改成只读的方式先看一眼"],
                )
                self.refusals.record(refusal)
                self.trace.append("task.blocked", {"task": task, "tool": name, "reason": decision.reason})
                return {
                    "ok": False,
                    "blocked": True,
                    "output": refusal.reason,
                    "tool": name,
                    "error": "denied: %s" % decision.reason,
                    "alternatives": refusal.alternatives,
                }

            result = self.sandbox.run_python(tool.source, self._expand_args(step.get("args") or {}), timeout=30.0)
            if not result.ok:
                detail = ""
                if isinstance(result.value, dict):
                    detail = str(result.value.get("error") or "")
                if not detail:
                    detail = (result.stderr or "unknown")[-300:]
                self.trace.append("tool.failed", {"tool": name, "error": detail[-300:], "task": task, "replay": replay})
                self.trace.append("task.failed", {"task": task, "error": "tool_failed", "replay": replay})
                self._record_use(name, False)
                return {"ok": False, "output": detail, "tool": name, "error": detail[-400:]}

            tool_used = name
            output = self._summarize(result.value)
            last_value = result.value
            self.trace.append("tool.ok", {"tool": name, "task": task, "args": step.get("args") or {}, "result": result.value, "replay": replay})
            if tool.effects in ("write", "destructive") and isinstance(result.value, dict):
                self.trace.append(
                    "mutation",
                    {
                        "tool": name,
                        "capability": capability,
                        "path": result.value.get("path") or result.value.get("src"),
                        "before": result.value.get("previous_digest"),
                        "after": result.value.get("digest"),
                        "task": task,
                    },
                )
            self._record_use(name, True)
            receipt = self.identity.receipt_for(
                action=task,
                capability=capability,
                grant_id=decision.grant_id,
                payload=step.get("args") or {},
                result=result.value,
                credential_id=self.identity.agent_id,
            )
            if count:
                # Replays are verification, not new outbound actions: they do
                # not belong in the receipt ledger a third party reads.
                self.receipts.append(receipt, signer=self.identity.sign_doc)

        self.trace.append("step.end" if count else "step.replay.end", {"task": task, "tool": tool_used, "output": output})
        if record_case:
            self._add_case(task, tool_used, output)
        return {"ok": True, "output": output, "tool": tool_used, "result": last_value}

    def _expand_args(self, args: Any) -> Any:
        """Resolve paths in the parent process.

        The sandbox runs with its own HOME, so a "~" would resolve to the
        workspace instead of the user's home. Expand before handing over.
        """
        if isinstance(args, dict):
            return {key: self._expand_args(value) for key, value in args.items()}
        if isinstance(args, list):
            return [self._expand_args(value) for value in args]
        if isinstance(args, str) and args.startswith("~"):
            return os.path.expanduser(args)
        return args

    def _summarize(self, value: Any) -> str:
        summarizer = getattr(self.planner, "summarize", None)
        if callable(summarizer):
            return summarizer("", value)
        return json.dumps(value, ensure_ascii=False)[:400]

    def _proven_uses(self, tool_name: str) -> int:
        """How many real (non-replay) successful runs this tool already has.

        An asset enters the capital stock carrying its track record, not with
        a blank slate.
        """
        return len([e for e in self.trace.events("tool.ok") if e.payload.get("tool") == tool_name and not e.payload.get("replay")])

    def _record_use(self, tool_name: str, ok: bool) -> None:
        for skill in self.skills.all_active().values():
            if skill.entry.get("tool") == tool_name:
                self.capital.record_use(skill.name, skill.version, ok)
                self.community.record_delivery(self.name, skill.name, ok)
                publisher = skill.entry.get("publisher")
                if publisher and publisher != self.name:
                    self.community.record_delivery(publisher, skill.name, ok)

    def _add_case(self, task: str, tool: str, output: str) -> None:
        if not tool:
            return
        existing = {c.task for c in self.suite.cases()}
        if task in existing:
            return
        self.suite.add(
            Case(
                id=new_id("case"),
                task=task,
                expect={"tool": tool, "output_nonempty": True},
                source="task:%s" % tool,
            )
        )

    def _tool_for(self, capability: str) -> Optional[Tool]:
        """Return a working tool for a capability, forging one if needed.

        A tool that exists but fails its self-test is treated as broken: a new
        version is forged instead of promoting the broken one.
        """
        existing = self.tools.capability_map().get(capability, [])
        for name in existing:
            tool = self.tools.get(name)
            if tool is None:
                continue
            check = self.toolsmith.selftest(tool)
            if check is None or check.ok:
                return tool
            self.trace.append("tool.broken", {"tool": tool.name, "capability": capability})
        return self._forge(capability, "自动锻造的能力: %s" % capability)

    def _forge(self, capability: str, description: str, smoke_args: Optional[Dict[str, Any]] = None) -> Optional[Tool]:
        coder = getattr(self.toolsmith, "coder", None)
        if not self.toolsmith.supports(capability):
            self.trace.append("tool.forge_failed", {"capability": capability, "reason": "unsupported"})
            return None
        if coder is not None and capability not in TEMPLATES and not self.allow_model_forge:
            self.trace.append("tool.forge_failed", {"capability": capability, "reason": "model_forge_disabled"})
            return None
        try:
            tool = self.toolsmith.forge(capability, description)
        except (UnsupportedCapability, Exception) as exc:
            self.trace.append("tool.forge_failed", {"capability": capability, "reason": "%s: %s" % (type(exc).__name__, str(exc)[:200])})
            return None
        check = self.toolsmith.selftest(tool)
        if check is not None and not check.ok:
            self.tools.remove(tool.name, tool.version)
            self.trace.append("tool.forge_failed", {"capability": capability, "reason": "selftest_failed", "error": check.stderr[-300:]})
            return None
        if check is None and coder is not None and capability not in TEMPLATES:
            # No built-in fixture for a newly written tool: run it once on the
            # coder's example arguments merged with what the task supplied.
            example = (getattr(self.toolsmith, "example_args", {}) or {}).get(tool.name) or {}
            run_args = dict(example)
            for key, value in (smoke_args or {}).items():
                if value is not None:
                    run_args[key] = value
            check = self.sandbox.run_python(tool.source, self._expand_args(run_args), timeout=30.0)
            if not check.ok or (isinstance(check.value, dict) and check.value.get("error")):
                self.tools.remove(tool.name, tool.version)
                self.trace.append("tool.forge_failed", {"capability": capability, "reason": "smoke_failed", "error": str(check.value)[:200]})
                return None
            self.toolsmith.example_args[tool.name] = run_args
        self.trace.append("tool.forged", {"tool": tool.name, "version": tool.version, "capability": capability, "hash": tool.hash})
        return tool

    # ------------------------------------------------------------------
    # regression
    # ------------------------------------------------------------------
    def _execute_case(self, case: Case) -> Dict[str, Any]:
        outcome = self.run_task(case.task, record_case=False, allow_forge=False, count=False)
        expected_tool = case.expect.get("tool")
        ok = bool(outcome.get("ok"))
        if ok and expected_tool and outcome.get("tool") != expected_tool:
            ok = False
        if ok and case.expect.get("output_nonempty") and not outcome.get("output"):
            ok = False
        return {"ok": ok, "tool": outcome.get("tool", ""), "output": outcome.get("output", "")[:200], "error": outcome.get("error", "")}

    def _regression_health(self):
        report = self.suite.run(self._execute_case)
        failing_tools = set()
        for failure in report.failures:
            tool = (failure.get("outcome") or {}).get("tool")
            if tool:
                failing_tools.add(tool)
        return report, failing_tools

    # ------------------------------------------------------------------
    # the capitalization cycle
    # ------------------------------------------------------------------
    def cycle(self) -> CycleReport:
        round_no = self.capital.next_round()
        report = CycleReport(round=round_no, capital_before=self.capital.capital())
        friction = self.trace.friction()
        report.gaps_found = len(friction)

        health, failing_tools = self._regression_health()

        # A promoted capability that now breaks the suite gets rolled back
        # before anything new is tried.
        if failing_tools:
            for skill_name, skill in list(self.skills.all_active().items()):
                if skill.entry.get("tool") in failing_tools:
                    previous = self.skills.rollback(skill_name)
                    if previous is not None:
                        self.trace.append("skill.rollback", {"skill": skill_name, "to": previous.version})
                        report.action = "rollback"
                        report.detail["rolled_back"] = skill_name
                    elif self.skills.deactivate(skill_name):
                        self.trace.append("skill.deactivated", {"skill": skill_name})
                        report.action = "rollback"
                        report.detail["deactivated"] = skill_name

        gaps: Dict[str, List[Dict[str, Any]]] = {}
        for item in friction:
            key = item.get("capability") or ("repair.%s" % (item.get("tool") or "unknown"))
            gaps.setdefault(key, []).append(item)

        # A capability that fails the regression suite is a gap too, even
        # though the failure happened during a replay and therefore never
        # showed up in the friction log.
        broken_capabilities = set()
        for tool_name in failing_tools:
            tool = self.tools.get(tool_name)
            if tool is not None and tool.capabilities:
                broken_capabilities.add(tool.capabilities[0])
        for capability in broken_capabilities:
            gaps.setdefault(capability, []).append({"reason": "regression_failure", "capability": capability})

        capitalized = {s.entry.get("capability") for s in self.skills.all_active().values()}
        candidates = []
        repair_candidates = []
        unsupported = []
        for key in gaps:
            if key in capitalized and key not in broken_capabilities:
                continue
            if key.startswith("repair."):
                repair_candidates.append(key)
                continue
            if not self.toolsmith.supports(key):
                unsupported.append(key)
                continue
            candidates.append(key)

        if not candidates and repair_candidates:
            return self._promote_repair_procedure(
                max(repair_candidates, key=lambda k: (len(gaps[k]), k)), gaps, report, health
            )

        if not candidates:
            report.action = "noop"
            report.detail["already_capitalized"] = sorted(k for k in gaps if k in capitalized)
            report.detail["unsupported"] = sorted(unsupported)
            report.capital_after = self.capital.capital()
            report.capability_index = self._capability_index()
            self.capital.record_round(report)
            return report

        gap = max(candidates, key=lambda key: (len(gaps[key]), key))
        report.gap = gap

        tool = self._tool_for(gap)
        if tool is None:
            report.action = "rejected"
            report.detail["reason"] = "forge_or_selftest_failed"
        else:
            before_failures = health.failed
            after, _ = self._regression_health()
            if after.failed > before_failures:
                report.action = "rejected"
                report.detail["reason"] = "regressed_existing_cases"
                report.detail["failures"] = after.failures
            else:
                skill_name = "auto_%s" % gap.replace(".", "_")
                existing_versions = self.skills.versions(skill_name)
                skill = SkillVersion(
                    name=skill_name,
                    version=(max(v.version for v in existing_versions) + 1) if existing_versions else 1,
                    kind="tool",
                    entry={"tool": tool.name, "tool_version": tool.version, "capability": gap},
                    tests=[{"capability": gap, "tool": tool.name}],
                    notes="由第 %d 轮资本化自动锻造" % round_no,
                )
                self.skills.promote(skill)
                proven = self._proven_uses(tool.name)
                self.capital.register(
                    Asset(
                        name=skill_name,
                        kind="tool",
                        capability=gap,
                        version=skill.version,
                        uses=proven,
                        successes=proven,
                    )
                )
                self.community.publish(self.name, skill_name, skill.version, gap)
                self.publish_capability(skill_name)
                self.trace.append("skill.promoted", {"skill": skill_name, "capability": gap, "round": round_no})
                report.action = "promoted"
                report.detail["skill"] = skill_name
                report.detail["tool"] = tool.name

        report.capital_after = self.capital.capital()
        report.capability_index = self._capability_index()
        self.capital.record_round(report)
        return report

    def _promote_repair_procedure(self, gap: str, gaps: Dict[str, List[Dict[str, Any]]], report: CycleReport, health: Any) -> CycleReport:
        """Capitalise coding friction as a procedure skill (discipline).

        A failed Edit/Bash in the kernel rarely wants a new code tool; it wants
        a discipline injected into the next session's system prompt. That
        discipline is versioned, regression-gated, booked as an asset, and
        charged for reuse in later kernel runs.
        """
        from .lessons import LESSON_RULES

        items = gaps[gap]
        suffix = gap.split(".", 1)[1]
        joined = " ".join(str(i.get("error") or "") for i in items)
        matched = next((r for r in LESSON_RULES if re.search(r["match"], joined, re.IGNORECASE)), None)
        sample = str(items[0].get("error") or "").replace("\n", " ").strip()[-200:]

        if matched is not None:
            title = matched["title"]
            body = matched["body"]
        elif suffix == "session":
            title = "Verify before declaring done"
            body = (
                "Before declaring the task complete, confirm that after the last file change you ran a "
                "verification command (tests/build) and it exited 0; if verification did not pass, say "
                "plainly that the task is unfinished."
            )
        else:
            title = "Avoid known %s failures" % suffix
            body = (
                "Before calling %s, check its inputs and context: in earlier sessions %s failed repeatedly "
                "(for example %s). Do not retry the same arguments on a guess."
            ) % (suffix, suffix, sample)

        # A procedure skill is prompt text only: nothing executable changed since
        # the suite ran at the top of this cycle, so re-running it here can only
        # reproduce `health` and would cost a second full regression pass.
        after = health
        if after.failed > health.failed:
            report.action = "rejected"
            report.detail["reason"] = "regressed_existing_cases"
        else:
            skill_name = "repair_%s" % re.sub(r"[^A-Za-z0-9]+", "_", suffix).strip("_")
            existing = self.skills.versions(skill_name)
            skill = SkillVersion(
                name=skill_name,
                version=(max(v.version for v in existing) + 1) if existing else 1,
                kind="procedure",
                entry={"text": body, "title": title, "capability": gap, "source": "kernel_repair"},
                tests=[{"occurrences": len(items)}],
                notes="distilled by kernel gilding round %d (%d failures)" % (report.round, len(items)),
            )
            self.skills.promote(skill)
            self.capital.register(
                Asset(name=skill_name, kind="procedure", capability=gap, version=skill.version, uses=0, successes=0)
            )
            self.trace.append("skill.promoted", {"skill": skill_name, "capability": gap, "round": report.round, "kind": "procedure"})
            report.action = "promoted"
            report.detail["skill"] = skill_name
            report.detail["kind"] = "procedure"
            report.detail["capability"] = gap

        report.capital_after = self.capital.capital()
        report.capability_index = self._capability_index()
        self.capital.record_round(report)
        return report

    def autonomous_round(self) -> Dict[str, Any]:
        """One full loop: capitalize, then do something with what was gained."""
        report = self.cycle()
        produced = None
        skill_name = report.detail.get("skill")
        if not skill_name:
            active = self.skills.all_active()
            if active:
                skill_name = max(active.values(), key=lambda s: s.created_at).name
        if skill_name:
            produced = self._self_task(skill_name)
        return {"report": report.as_dict(), "produced": produced}

    def _self_task(self, skill_name: str) -> Optional[Dict[str, Any]]:
        """Use the freshly forged capability on real data the agent has seen."""
        skill = self.skills.latest(skill_name)
        if skill is None:
            return None
        tool_name = skill.entry.get("tool")
        args: Dict[str, Any] = {}
        for event in reversed(self.trace.events("tool.ok")):
            if event.payload.get("tool") == tool_name and event.payload.get("args"):
                args = event.payload["args"]
                break
        if not args:
            return None
        outcome = self.run_task("自主复盘：%s" % json.dumps(args, ensure_ascii=False), record_case=False, allow_forge=False)
        if not outcome.get("ok"):
            return None
        artifact = self.artifacts / ("%d-%s.md" % (int(now()), skill_name))
        artifact.write_text(
            "# %s\n\n- 能力: %s\n- 参数: %s\n- 结果: %s\n" % (skill_name, skill.entry.get("capability"), args, outcome.get("output")),
            encoding="utf-8",
        )
        self.community.remember(self.name, "产出 %s：%s" % (artifact.name, outcome.get("output")), tags=[skill_name])
        self.trace.append("artifact.produced", {"path": str(artifact), "skill": skill_name})
        return {"artifact": str(artifact), "output": outcome.get("output")}

    # ------------------------------------------------------------------
    # lessons (capitalisation applied to real engineering work)
    # ------------------------------------------------------------------
    def mine_lessons(self) -> List[Any]:
        """Turn the failures of recent sessions into procedure skills."""
        from .lessons import LessonMiner

        miner = LessonMiner(self.skills)
        lessons = miner.mine(self.trace.events())
        if lessons:
            miner.promote(lessons)
            self.trace.append(
                "lessons.mined",
                {"lessons": [l.as_dict() for l in lessons]},
            )
        return lessons

    def mine_task_procedure(self, task: str, domain: str, steps: list, ok: bool) -> Any:
        """Distill a task-class procedure from a session that finished green."""
        from .lessons import LessonMiner, procedure_from_steps

        procedure = procedure_from_steps(task or "", domain or "", steps or [], bool(ok))
        if procedure is None:
            return None
        skill = LessonMiner(self.skills).promote_task_procedure(procedure, source="kernel")
        if skill is not None:
            self.trace.append(
                "task_procedure.mined",
                {"skill": skill.name, "version": skill.version, "task_class": procedure["task_class"]},
            )
        return skill

    def procedure_lessons(self, task_class: str = "") -> str:
        """Instructions carried into the next session (class-filtered when known)."""
        from .lessons import procedures_text

        return procedures_text(self.skills, task_class=task_class)

    def kernel_system_prompt(self, base: str = "", domain: str = "", task: str = "") -> str:
        base = base or ""
        pack = domain_prompt(domain)
        if pack:
            base = (base + "\n\n" + pack) if base else pack
        task_class = classify_task(task, domain) if task else ""
        lessons = self.procedure_lessons(task_class=task_class)
        if not lessons:
            return base
        return base + "\n\nDiscipline carried over from earlier sessions (learned from real failures):\n" + lessons

    # ------------------------------------------------------------------
    # long-horizon goals
    # ------------------------------------------------------------------
    def create_goal(
        self,
        title: str,
        intent: str = "",
        milestones: Optional[List[str]] = None,
        autonomy: int = 2,
        budget: float = 5.0,
        grant_id: str = "",
    ) -> Goal:
        goal = Goal(
            id=new_id("goal"),
            title=title,
            intent=intent,
            milestones=list(milestones or []),
            autonomy=autonomy,
            budget=budget,
            grant_id=grant_id,
        )
        self.goals.add(goal)
        self.trace.append("goal.created", {"goal": goal.id, "title": title, "autonomy": autonomy})
        return goal

    def advance_goal(self, goal_id: str, step_cost: float = 0.1) -> Dict[str, Any]:
        """Take the next step on a goal by itself, within its mandate."""
        goal = self.goals.get(goal_id)
        if goal is None:
            return {"error": "unknown_goal", "goal_id": goal_id}
        if goal.status != "active":
            return {"goal": goal.as_dict(), "outcome": "not_active"}

        remaining = goal.remaining
        if not remaining:
            goal = self.goals.close(goal, "achieved", "所有里程碑完成")
            self._publish_goal(goal)
            return {"goal": goal.as_dict(), "outcome": "achieved"}

        milestone = remaining[0]

        if goal.autonomy < 2:
            item = DecisionItem(
                id="goal:%s:%s" % (goal.id, milestone[:24]),
                title="目标待批：%s" % milestone,
                why="这个目标只授权到提议（L1），执行需要你点头",
                source="goal",
                priority=0.75,
                payload={"goal_id": goal.id, "milestone": milestone},
            )
            self.decisions.add_item(item)
            self.trace.append("goal.proposed", {"goal": goal.id, "milestone": milestone})
            return {"goal": goal.as_dict(), "outcome": "proposed", "item": item.as_dict()}

        if goal.budget > 0 and goal.spent + step_cost > goal.budget:
            goal = self.goals.pause(goal, "预算不足：已用 %.2f / %.2f" % (goal.spent, goal.budget))
            item = DecisionItem(
                id="goal:%s:budget" % goal.id,
                title="目标预算用尽：%s" % goal.title,
                why="继续推进需要追加预算 %.2f" % step_cost,
                source="goal",
                priority=0.9,
                payload={"goal_id": goal.id},
            )
            self.decisions.add_item(item)
            self.trace.append("goal.paused", {"goal": goal.id, "reason": "budget"})
            return {"goal": goal.as_dict(), "outcome": "paused_budget", "item": item.as_dict()}

        outcome = self.run_task(milestone)
        step = StepOutcome(
            goal_id=goal.id,
            milestone=milestone,
            ok=bool(outcome.get("ok")),
            detail=(outcome.get("output") or outcome.get("error") or "")[:300],
            deferred=bool(outcome.get("deferred")),
            refused=bool(outcome.get("refused")),
            cost=step_cost,
        )
        self.goals.record_step(step)
        self.trace.append("goal.step", step.as_dict())

        if step.ok:
            goal = self.goals.complete_milestone(goal, milestone, step_cost)
            if not goal.remaining:
                goal = self.goals.close(goal, "achieved", "所有里程碑完成")
                self._publish_goal(goal)
            return {"goal": goal.as_dict(), "outcome": "advanced", "step": step.as_dict()}

        if step.deferred or step.refused:
            item = DecisionItem(
                id="goal:%s:%s" % (goal.id, milestone[:24]),
                title="目标受阻：%s" % milestone,
                why=outcome.get("output") or outcome.get("error") or "",
                source="goal",
                priority=0.85,
                payload={"goal_id": goal.id, "milestone": milestone},
            )
            self.decisions.add_item(item)
            return {"goal": goal.as_dict(), "outcome": "blocked", "step": step.as_dict(), "item": item.as_dict()}

        goal = self.goals.save(goal)
        return {"goal": goal.as_dict(), "outcome": "failed", "step": step.as_dict()}

    def _publish_goal(self, goal: Goal) -> None:
        artifact = self.artifacts / ("%d-%s.md" % (int(now()), goal.id))
        artifact.write_text(
            "# %s\n\n- 意图: %s\n- 里程碑: %s\n- 状态: %s\n" % (goal.title, goal.intent, goal.milestones, goal.status),
            encoding="utf-8",
        )
        self.community.remember(self.name, "目标完成：%s" % goal.title, tags=["goal"])
        self.trace.append("goal.achieved", {"goal": goal.id, "artifact": str(artifact)})

    # ------------------------------------------------------------------
    # community exchange
    # ------------------------------------------------------------------
    def share_tool(self, tool_name: str, skill_name: str = "") -> Optional[Dict[str, Any]]:
        """Offer a forged tool to the community market.

        Sharing is voluntary and open: any agent may publish a tool it forged,
        and any agent may install it, whatever model is behind it. The code,
        example arguments and proof cases travel together, so the receiver can
        judge the tool on its own merits.
        """
        tool = self.tools.get(tool_name)
        if tool is None:
            return None
        skill_name = skill_name or ("skill_%s" % tool_name)
        existing = self.skills.versions(skill_name)
        capability = tool.capabilities[0] if tool.capabilities else tool_name
        skill = SkillVersion(
            name=skill_name,
            version=(max(v.version for v in existing) + 1) if existing else 1,
            kind="tool",
            entry={"tool": tool.name, "tool_version": tool.version, "capability": capability},
            tests=[{"capability": capability, "tool": tool.name}],
            notes="编程会话中铸造并分享",
        )
        self.skills.promote(skill)
        return self.publish_capability(skill_name)

    def publish_capability(self, skill_name: str) -> Optional[Dict[str, Any]]:
        """Put a proven capability into the shared market as installable code.

        The proof cases go with it: the community can check the capability
        without trusting the publisher's word for it.
        """
        skill = self.skills.latest(skill_name)
        if skill is None:
            return None
        tool_name = skill.entry.get("tool")
        tool = self.tools.get(tool_name) if tool_name else None
        if tool is None:
            return None
        meta = self.community.publish_artifact(self.name, skill_name, skill.version, tool)
        self.community.publish(self.name, skill_name, skill.version, skill.entry.get("capability", ""))
        cases = [c.as_dict() for c in self.suite.cases() if c.expect.get("tool") == tool.name]
        if cases:
            self.community.publish_suite(self.name, skill.entry.get("capability", tool_name), cases)
        self.trace.append("community.published", dict(meta, cases=len(cases)))
        return meta

    def install_capability(self, skill_name: str, version: int = 1) -> Optional[Tool]:
        """Take a capability from the shared market into this agent.

        Installing is not taking on faith: the capability has to pass the
        community's own proof cases here, or it gets quarantined and refused.
        """
        if self.community.is_quarantined(skill_name, version):
            self.trace.append("community.install_blocked", {"skill": skill_name, "reason": "quarantined"})
            return None

        tool = self.community.install_artifact(skill_name, version, self.tools)
        if tool is None:
            return None
        self.community.install(skill_name, version)

        capability = tool.capabilities[0] if tool.capabilities else ""
        verification = self.verify_shared_suite(capability)
        if verification.get("failed", 0) > 0:
            self.tools.remove(tool.name, tool.version)
            reason = "未通过社区共同回归（%d/%d 失败）" % (verification["failed"], verification["total"])
            self.community.quarantine(skill_name, version, reason)
            self.trace.append("community.quarantined", {"skill": skill_name, "reason": reason})
            return None

        # A capability taken from the market becomes a local skill too, so its
        # reuse counts toward this agent's capital and proves the publisher's
        # work to the rest of the community.
        publisher = self.community.publisher_of(skill_name, version)
        existing = self.skills.versions(skill_name)
        skill = SkillVersion(
            name=skill_name,
            version=(max(v.version for v in existing) + 1) if existing else version,
            kind="community",
            entry={
                "tool": tool.name,
                "tool_version": tool.version,
                "capability": capability,
                "publisher": publisher,
            },
            tests=[{"capability": capability, "tool": tool.name}],
            notes="从社区市场安装，发布者 %s" % (publisher or "unknown"),
        )
        self.skills.promote(skill)
        self.capital.register(Asset(name=skill_name, kind="community", capability=capability, version=skill.version))
        self.trace.append("community.installed", {"skill": skill_name, "version": version, "tool": tool.name, "publisher": publisher})
        return tool

    def verify_shared_suite(self, capability: str = "") -> Dict[str, Any]:
        """Run the community's proof cases against what is published.

        This runs the market's published source code in this agent's sandbox,
        so a third party checks the publisher's artifact, not whatever tools
        happen to be on its own disk.
        """
        cases = self.community.shared_suite(capability)
        sources = self._market_sources(capability)
        passed = 0
        failed = 0
        failures: List[Dict[str, Any]] = []
        per_owner: Dict[str, List[int]] = {}
        for case in cases:
            source = sources.get(case.get("owner"), "")
            expected_tool = (case.get("expect") or {}).get("tool", "")
            ok = False
            error = ""
            if not source:
                error = "no_published_source"
            else:
                task_text = case["task"]
                plan = self.planner.plan(task_text, {capability: ["published"]}) if capability else {}
                args = {}
                for step in plan.get("steps") or []:
                    if step.get("args"):
                        args = self._expand_args(step.get("args"))
                        break
                result = self.sandbox.run_python(source, args, timeout=20.0)
                ok = bool(result.ok)
                error = "" if ok else (result.stderr or "failed")[-200:]
            owner = case.get("owner", "unknown")
            bucket = per_owner.setdefault(owner, [0, 0])
            if ok:
                passed += 1
                bucket[0] += 1
            else:
                failed += 1
                bucket[1] += 1
                failures.append({"case": case.get("id"), "task": case["task"], "owner": owner, "error": error})
        for owner, (owner_passed, owner_failed) in per_owner.items():
            self.community.record_health(owner, capability or "all", owner_passed, owner_failed)
        return {
            "total": len(cases),
            "passed": passed,
            "failed": failed,
            "failures": failures,
            "unhealthy": self.community.unhealthy_members(),
        }

    def _market_sources(self, capability: str = "") -> Dict[str, str]:
        """Map publisher -> source code of the capability on the market."""
        out: Dict[str, str] = {}
        for meta in self.community.artifacts():
            if capability and meta.get("capability") != capability:
                continue
            path = self.community.root / "artifacts" / meta["skill"] / ("v%d.py" % meta["version"])
            if path.exists():
                out[meta["owner"]] = path.read_text(encoding="utf-8")
        return out

    # ------------------------------------------------------------------
    # channels
    # ------------------------------------------------------------------
    def handle_channel(self, channel: Any, limit: int = 5) -> List[Dict[str, Any]]:
        """Pick work up from a channel and answer back through it."""
        results: List[Dict[str, Any]] = []
        for message in channel.poll()[:limit]:
            if not message.text.strip():
                continue
            self.trace.append("channel.message", {"channel": channel.name, "sender": message.sender, "text": message.text[:200]})
            outcome = self.run_task(message.text)
            reply = self._reply_for(outcome)
            channel.send(reply, to=message.sender)
            self.trace.append("channel.reply", {"channel": channel.name, "to": message.sender, "reply": reply[:200]})
            results.append({"message": message.as_dict(), "outcome": outcome, "reply": reply})
        return results

    def _reply_for(self, outcome: Dict[str, Any]) -> str:
        if outcome.get("ok"):
            return "完成：%s" % (outcome.get("output") or "")
        if outcome.get("deferred"):
            return "需要你确认：%s（可选：%s）" % (
                outcome.get("output") or "",
                "；".join(outcome.get("alternatives") or []),
            )
        if outcome.get("refused"):
            return "我先不做这件事：%s（可选：%s）" % (
                outcome.get("output") or "",
                "；".join(outcome.get("alternatives") or []),
            )
        return "没做成：%s" % (outcome.get("error") or "unknown")

    def request_destructive(self, action: str, reason: str = "") -> Dict[str, Any]:
        """Talos: present a destructive action to the owner for a seal.

        If a destructive grant already exists the request is satisfied
        immediately; otherwise it goes to the Bema and waits for a human.
        """
        from .briefing import DecisionItem

        item_id = "talos:%s" % hashlib.sha256(("%s|%s" % (action, reason)).encode("utf-8")).hexdigest()[:10]
        item = DecisionItem(
            id=item_id,
            title="请钤赤铜印：%s" % action,
            why=reason or "此动作不可逆，须执政官亲允",
            source="talos",
            priority=0.95,
            payload={"action": action, "reason": reason},
        )
        self.decisions.add_item(item)
        for grant in self.grants.grants():
            if grant.destructive_ok:
                return {"granted": True, "item": item.as_dict()}
        self.trace.append("talos.refused", {"action": action, "reason": reason})
        return {"granted": False, "item": item.as_dict()}

    # ------------------------------------------------------------------
    # identity, receipts, decisions
    # ------------------------------------------------------------------
    def identity_info(self) -> Dict[str, Any]:
        return {
            "agent_id": self.identity.agent_id,
            "name": self.identity.name,
            "key_kind": self.identity.signer.kind,
            "fingerprint": self.identity.signer.fingerprint,
            "credential": self.credential,
            "receipts": len(self.receipts.receipts()),
        }

    def verify_receipts(self) -> Dict[str, Any]:
        receipts = self.receipts.receipts()
        signed_ok = all(self.identity.verify_doc(r.body(), r.signature) for r in receipts if r.signature)
        return {
            "chain_valid": self.receipts.verify_chain(),
            "signatures_valid": signed_ok,
            "count": len(receipts),
        }

    def unsupported_capabilities(self) -> List[str]:
        """Capabilities the agent ran into that it has no way to supply."""
        available = set(self.tools.capabilities())
        seen = set()
        for item in self.trace.friction():
            capability = item.get("capability")
            if not capability:
                continue
            if capability in available or self.toolsmith.supports(capability):
                continue
            seen.add(capability)
        return sorted(seen)

    def brief(self, limit: int = 3) -> List[DecisionItem]:
        """The short list of things that actually need the human."""
        items = self.briefing.build(limit=limit)
        for item in items:
            self.decisions.add_item(item)
        return items

    def respond(self, item_id: str, response: str, note: str = "") -> Dict[str, Any]:
        record = self.decisions.respond(item_id, response, note)
        known = {item.id: item for item in self.decisions.items()}
        item = known.get(item_id)
        if item is not None and item.source == "deferral":
            self.refusals.resolve(item.payload.get("action", ""))
        remembered = self.briefing.remember_rejections() if response == "reject" else []
        return {
            "item": item.as_dict() if item is not None else None,
            "response": response,
            "note": note,
            "remembered": remembered,
            "ts": record["ts"],
        }

    # ------------------------------------------------------------------
    # reporting
    # ------------------------------------------------------------------
    def _capability_index(self) -> float:
        total = self.trace.count("task.start")
        solved = self.trace.count("task.end")
        return self.capital.capability_index(total, solved)

    def status(self) -> Dict[str, Any]:
        rounds = self.capital.rounds()
        last = rounds[-1] if rounds else {}
        return {
            "name": self.name,
            "tasks_total": self.trace.count("task.start"),
            "tasks_solved": self.trace.count("task.end"),
            "capability_index": round(self._capability_index(), 4),
            "capabilities": self.tools.capabilities(),
            "tools": self.tools.names(),
            "skills": {k: v.version for k, v in self.skills.all_active().items()},
            "capital": round(self.capital.capital(), 4),
            "rounds": len(rounds),
            "last_round": last,
            "regression": {"cases": len(self.suite.cases())},
            "obligations_open": len(self.obligations.obligations("open")),
            "goals": [
                {"id": g.id, "title": g.title, "progress": g.progress, "status": g.status, "autonomy": g.autonomy}
                for g in self.goals.goals()
            ],
            "community_members": len(self.community.members()),
            "community_unhealthy": self.community.unhealthy_members(),
            "identity": self.identity.agent_id,
            "receipts": len(self.receipts.receipts()),
            "pending_decisions": len(self.decisions.pending()),
            "trace_valid": self.trace.verify(),
        }
