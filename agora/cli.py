"""Command line surface for the agent."""

from __future__ import annotations

import argparse
import os
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional


def _agent(args: argparse.Namespace) -> Agent:
    from .core.agent import Agent
    from .core.util import new_id

    use_llm = getattr(args, "llm", False)
    agent = Agent(Path(args.home), name=args.name, use_llm=use_llm)
    if getattr(args, "allow_destructive", False):
        from .core.grants import Grant

        agent.grants.add(Grant(id=new_id("g"), scope=["*"], destructive_ok=True, notes="CLI 显式开启破坏性操作"))
    return agent


def _dump(obj: Any) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=2, default=str))


def cmd_lexicon(args: argparse.Namespace) -> int:
    from .core import lexicon as lx

    if args.topic == "terms":
        _dump(lx.all_terms())
    elif args.topic == "palette":
        _dump(lx.palette())
    elif args.topic == "tokens":
        _dump(lx.tokens())
    else:
        _dump({k: lx.label(k, include_greek=True) for k in lx.TERMS})
    return 0


def cmd_task(args: argparse.Namespace) -> int:
    agent = _agent(args)
    result = agent.run_task(args.task)
    _dump(result)
    return 0 if result.get("ok") else 1


def cmd_cycle(args: argparse.Namespace) -> int:
    from .core import lexicon as lx

    agent = _agent(args)
    report = agent.cycle()
    data = report.as_dict()
    if args.greek:
        skill = (report.detail or {}).get("skill", "")
        greek_msg = {
            "promoted": lx.phrase("promote", skill=skill) + "（Χρυσοποιία Chrysopoeia）",
            "rejected": "试金石前现了凡铁 · 新器已弃，不入城",
            "rollback": lx.phrase("rollback"),
            "noop": "炉火温煦 · 此次无新矿可炼",
        }.get(report.action, report.action)
        data["inscription"] = greek_msg
        data["epigraph"] = "第 %s 纪 · %s" % (lx.numeral(report.round), report.gap or "无")
    _dump(data)
    return 0


def cmd_autonomous(args: argparse.Namespace) -> int:
    agent = _agent(args)
    _dump(agent.autonomous_round())
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    _dump(_agent(args).status())
    return 0


def cmd_skills(args: argparse.Namespace) -> int:
    agent = _agent(args)
    _dump({k: v.as_dict() for k, v in agent.skills.all_active().items()})
    return 0


def cmd_tools(args: argparse.Namespace) -> int:
    agent = _agent(args)
    out = []
    for name in agent.tools.names():
        tool = agent.tools.get(name)
        if tool is not None:
            out.append(tool.as_dict())
    _dump(out)
    return 0


def cmd_capital(args: argparse.Namespace) -> int:
    agent = _agent(args)
    _dump(
        {
            "capital": agent.capital.capital(),
            "assets": {k: v.as_dict() for k, v in agent.capital.assets().items()},
            "rounds": agent.capital.rounds(),
        }
    )
    return 0


def cmd_memory(args: argparse.Namespace) -> int:
    from .core.memory import MemoryItem
    from .core.util import new_id

    agent = _agent(args)
    if args.action == "add":
        item = agent.memory.add(MemoryItem(id=new_id("mem"), kind=args.kind, text=args.text, source="cli"))
        _dump(item.as_dict())
    elif args.action == "list":
        _dump([i.as_dict() for i in agent.memory.list()])
    elif args.action == "forget":
        _dump((agent.memory.forget(args.id) or MemoryItem(id=args.id)).as_dict())
    return 0


def cmd_grants(args: argparse.Namespace) -> int:
    from .core.grants import Grant
    from .core.util import new_id, now

    agent = _agent(args)
    if args.action == "add":
        grant = Grant(
            id=new_id("grant"),
            scope=args.scope.split(",") if args.scope else ["*"],
            caps={},
            expiry=(now() + args.ttl_days * 86400) if args.ttl_days else None,
            approval_threshold=args.threshold,
            destructive_ok=args.destructive,
            notes=args.notes,
        )
        _dump(agent.grants.add(grant).as_dict())
    elif args.action == "list":
        _dump([g.as_dict() for g in agent.grants.grants(include_revoked=True)])
    elif args.action == "revoke":
        _dump((agent.grants.revoke(args.id) or {}).as_dict())
    elif args.action == "audit":
        _dump(agent.grants.audit_log())
    return 0


def cmd_obligations(args: argparse.Namespace) -> int:
    from .core.obligations import Obligation
    from .core.util import new_id, now

    agent = _agent(args)
    if args.action == "add":
        obligation = Obligation(
            id=new_id("obl"),
            promisor=args.promisor,
            promisee=args.promisee,
            deliverable=args.deliverable,
            due=(now() + args.in_days * 86400) if args.in_days else None,
            created_by="human",
        )
        _dump(agent.obligations.add(obligation).as_dict())
    elif args.action == "list":
        _dump([o.as_dict() for o in agent.obligations.obligations()])
    elif args.action == "breaches":
        _dump([o.as_dict() for o in agent.obligations.check_breaches()])
    return 0


def cmd_community(args: argparse.Namespace) -> int:
    agent = _agent(args)
    if args.action == "members":
        _dump({k: v.as_dict() for k, v in agent.community.members().items()})
    elif args.action == "listings":
        _dump([l.as_dict() for l in agent.community.listings()])
    elif args.action == "share":
        agent.community.remember(args.name, args.text)
        _dump({"ok": True})
    elif args.action == "artifacts":
        _dump(agent.community.artifacts())
    elif args.action == "suite":
        _dump(agent.community.shared_suite())
    elif args.action == "health":
        _dump({"health": agent.community.health(), "unhealthy": agent.community.unhealthy_members()})
    elif args.action == "quarantine":
        _dump({"quarantined": agent.community.quarantine(args.skill, args.version, args.reason)})
    elif args.action == "settle":
        _dump(agent.community.settle(args.name))
    elif args.action == "leaderboard":
        _dump(agent.community.leaderboard())
    elif args.action == "governance":
        _dump(agent.community.governance_report())
    elif args.action == "publish":
        _dump(agent.publish_capability(args.skill))
    elif args.action == "install":
        tool = agent.install_capability(args.skill, args.version)
        _dump({"installed": bool(tool), "tool": tool.as_dict() if tool else None})
    return 0


def cmd_trace(args: argparse.Namespace) -> int:
    agent = _agent(args)
    if args.action == "verify":
        _dump({"valid": agent.trace.verify(), "events": agent.trace.count()})
    else:
        _dump(agent.trace.replay()[-20:])
    return 0


def cmd_goals(args: argparse.Namespace) -> int:
    agent = _agent(args)
    if args.action == "add":
        goal = agent.create_goal(
            title=args.title,
            intent=args.intent,
            milestones=args.milestone or [],
            autonomy=args.autonomy,
            budget=args.budget,
        )
        _dump(goal.as_dict())
    elif args.action == "list":
        _dump([g.as_dict() for g in agent.goals.goals()])
    elif args.action == "advance":
        _dump(agent.advance_goal(args.goal_id))
    return 0


def cmd_fs(args: argparse.Namespace) -> int:
    agent = _agent(args)
    payload: Dict[str, Any] = {}
    capability = "fs.read"
    if args.action == "read":
        payload = {"path": args.path}
    elif args.action == "write":
        capability = "fs.write"
        payload = {"path": args.path, "content": args.content or ""}
    elif args.action == "edit":
        capability = "fs.edit"
        payload = {"path": args.path, "old": args.old or "", "new": args.new or ""}
        if args.replace_all:
            payload["replace_all"] = True
    elif args.action == "list":
        capability = "fs.list"
        payload = {"path": args.path or "."}
    elif args.action == "search":
        capability = "fs.search"
        payload = {"path": args.path or ".", "pattern": args.pattern or ""}
    elif args.action == "delete":
        capability = "fs.delete"
        payload = {"path": args.path}
    elif args.action == "move":
        capability = "fs.move"
        payload = {"src": args.path, "dst": args.dst}
    elif args.action == "shell":
        capability = "shell.run"
        payload = {"command": args.command or ""}
    elif args.action == "git":
        capability = "git.run"
        payload = {"args": args.command.split(), "path": args.path}

    result = agent.run_capability(capability, payload)
    _dump(result)
    return 0 if result.get("ok") else 1


def cmd_doctor(args: argparse.Namespace) -> int:
    """Check the local environment, optional tools and (with --probe) the model endpoint."""
    from .core.chat import pick_model
    from .core.doctor import format_checks, probe_endpoint, run_checks

    model = getattr(args, "model", "") or pick_model()
    protocol = getattr(args, "protocol", "openai") or "openai"
    base_url = getattr(args, "base_url", "") or ""
    api_key = getattr(args, "api_key", "") or ""
    probe = None
    if getattr(args, "probe", False):
        probe = lambda: probe_endpoint(model, base_url, api_key, protocol=protocol)
    checks = run_checks(Path(args.home), model, base_url=base_url, api_key=api_key, probe=probe)
    if getattr(args, "json", False):
        _dump(checks)
    else:
        print(format_checks(checks))
    return 1 if any(c["status"] == "fail" for c in checks) else 0


def cmd_code(args: argparse.Namespace) -> int:
    """Run the programming kernel on a real task, in a real project."""
    from .core.chat import OpenAIChatClient, pick_model
    from .core.kernel import Kernel, KernelConfig, SYSTEM_PROMPT

    agent = _agent(args)
    cwd = Path(args.cwd).expanduser().resolve()
    model = args.model or pick_model()
    if not args.task and not args.resume:
        print("请提供任务描述，或用 --resume <session_id> 续跑已有会话。")
        return 2
    sandbox_runner = None
    sandbox_kind = getattr(args, "sandbox", "") or ""
    if sandbox_kind:
        from .core.container import DEFAULT_IMAGE, ContainerSandbox, SandboxUnavailable

        try:
            sandbox_runner = ContainerSandbox(
                runtime=sandbox_kind,
                workspace=cwd,
                image=getattr(args, "sandbox_image", "") or DEFAULT_IMAGE,
                network=bool(getattr(args, "sandbox_network", False)),
            )
            sandbox_version = sandbox_runner.preflight()
        except SandboxUnavailable as exc:
            print("沙箱不可用：%s" % exc, file=sys.stderr, flush=True)
            return 2
        if getattr(args, "verbose", False):
            print(
                "[sandbox] %s %s image=%s network=%s"
                % (sandbox_kind, sandbox_version, sandbox_runner.image, "enabled" if sandbox_runner.network else "disabled"),
                file=sys.stderr,
                flush=True,
            )

    def _report_retry(attempt, total, err):
        print("[retry %d/%d] 模型请求暂失败（%s），退避后重试…" % (attempt, total, str(err)[:120]), file=sys.stderr, flush=True)

    protocol = getattr(args, "protocol", "openai") or "openai"
    context_tokens = getattr(args, "context_tokens", 0) or 0
    if protocol == "anthropic":
        from .core.chat import AnthropicChatClient

        client = AnthropicChatClient(
            model=model,
            base_url=getattr(args, "base_url", "") or "",
            api_key=getattr(args, "api_key", "") or "",
            num_ctx=context_tokens or getattr(args, "num_ctx", 0),
            thinking_budget=getattr(args, "think_budget", 0),
            timeout=getattr(args, "llm_timeout", 0) or 600.0,
            on_retry=_report_retry,
        )
    else:
        client = OpenAIChatClient(
            model=model,
            base_url=getattr(args, "base_url", "") or "",
            api_key=getattr(args, "api_key", "") or "",
            num_ctx=context_tokens or getattr(args, "num_ctx", 0),
            timeout=getattr(args, "llm_timeout", 0) or 300.0,
            on_retry=_report_retry,
        )
    if not getattr(args, "skip_preflight", False):
        check = client.check_model()
        if not check.get("ok"):
            print("模型预检未通过：%s" % check.get("error"))
            print("提示：本地模型确认 ollama 已启动；远程模型检查 --base-url 与 --api-key（或 AGORA_LLM_API_KEY）。也可用 --skip-preflight 跳过预检。")
            return 2

    if agent.toolsmith.coder is None:
        from .core.models import APICoder, OpenAIClient

        from .core.chat import OpenAIChatClient as _OAIClient

        forge_base = client.base_url if isinstance(client, _OAIClient) else (os.environ.get("AGORA_LLM_BASE_URL") or "")
        forge_key = client.api_key
        agent.toolsmith.coder = APICoder(
            client=OpenAIClient(base_url=forge_base, api_key=forge_key, model=args.forge_model or model)
        )

    session_id = ""
    session_path = None
    if args.resume:
        raw = args.resume
        if "/" in raw or raw.endswith(".jsonl"):
            session_path = Path(raw).expanduser().resolve()
            session_id = session_path.stem
        else:
            session_id = raw
            session_path = Path(agent.home) / "sessions" / ("%s.jsonl" % session_id)
        if not session_path.exists():
            print("会话不存在：%s" % session_path)
            return 2

    from .core.domaintools import domain_tools

    domain = getattr(args, "domain", "") or ""
    if not domain:
        from .core.domains import infer_domain

        domain = infer_domain(cwd)
        if domain and args.verbose:
            print("[domain] inferred %r from the workspace; pass --domain none to disable" % domain, flush=True)
    from .core.domains import resolve_domain
    from .core.modeltuning import load_cached_probe, resolve_profile, run_micro_probe, save_cached_probe

    pack = resolve_domain(domain) if domain and domain != "none" else None
    canon_domain = pack.id if pack else ""
    tier_arg = getattr(args, "model_tier", "auto") or "auto"
    profile = None
    probe_score = None
    if tier_arg not in ("off", "none"):
        if getattr(args, "probe_model", False):
            cached = load_cached_probe(Path(agent.home), model, client.base_url)
            if cached is not None:
                probe_score = float(cached.get("score", 0))
            else:
                pr = run_micro_probe(client)
                probe_score = float(pr.get("score", 0))
                save_cached_probe(Path(agent.home), model, client.base_url, pr)
                print("[model-tier] live micro-probe score=%.0f (%.2fs)" % (probe_score, pr.get("seconds", 0)), file=sys.stderr, flush=True)
        profile = resolve_profile(model, tier=tier_arg, domain=canon_domain, probe_score=probe_score)

    user_temp = getattr(args, "temperature", None)
    effective_temp = user_temp if user_temp is not None else (profile.temperature if profile else 0.2)
    effective_iters = args.max_iterations if args.max_iterations is not None else (profile.max_iterations if profile else 60)
    vision_arg = getattr(args, "vision", "auto") or "auto"
    vision_cfg = {"auto": None, "on": True, "off": False}[vision_arg]
    from .core.usage import format_usage, parse_prices

    try:
        prices = parse_prices(getattr(args, "prices", "") or "")
    except ValueError as exc:
        print("价格参数错误：%s" % exc)
        return 2
    max_cost = float(getattr(args, "max_cost", 0.0) or 0.0)
    if max_cost > 0 and not prices:
        print("--max-cost 需要同时提供 --prices input,cache_read,output（CNY / 1M tokens）才能估算费用。")
        return 2
    config = KernelConfig(
        working_dir=cwd,
        model=model,
        base_url=client.base_url,
        max_iterations=effective_iters,
        parallel_reads=not args.no_parallel,
        system=agent.kernel_system_prompt(SYSTEM_PROMPT, domain=domain if domain != "none" else "", task=args.task),
        max_output_tokens=getattr(args, "max_tokens", 4096) or 4096,
        context_tokens=getattr(args, "context_tokens", 0) or 0,
        snapshot=not getattr(args, "no_snapshot", False),
        session_id=session_id,
        model_tier=tier_arg,
        domain=canon_domain,
        temperature=effective_temp,
        temperature_explicit=(user_temp is not None),
        probe_score=probe_score,
        vision=vision_cfg,
        prices=prices,
        max_cost_cny=max_cost,
        sandbox=sandbox_kind,
        sandbox_image=getattr(args, "sandbox_image", "") or "",
        sandbox_network=bool(getattr(args, "sandbox_network", False)),
        sandbox_runner=sandbox_runner,
        task_prompt=args.task or "",
    )
    kernel = Kernel(agent=agent, config=config, client=client, session_file=session_path, extra_tools=domain_tools(domain))
    if session_path is not None:
        restored = kernel.load_session(session_path)
        print("续跑会话 %s（恢复 %d 条消息）" % (kernel.session_id, restored))

    tier_name = kernel.profile.tier if kernel.profile else "off"
    print(
        "[model-tier] tier=%s (source=%s) active_tools=%d deferred_tools=%d temp=%.2f max_iter=%d"
        % (tier_name, kernel.profile.source if kernel.profile else "off", len(kernel.tools), len(kernel._deferred), config.temperature, config.max_iterations),
        file=sys.stderr,
        flush=True,
    )
    if not args.verbose and getattr(sys.stderr, "isatty", lambda: False)():
        # Interactive runs get live per-tool progress on stderr; stdout stays clean
        # for scripts and the benchmark harness.
        def _print_step_progress(step):
            detail = (step.output or step.error).replace("\n", " ")[:90]
            print(
                "  %s %-11s %5.2fs  %s" % ("✓" if step.ok else "✗", step.tool, step.duration, detail),
                file=sys.stderr,
                flush=True,
            )

        kernel.on_step = _print_step_progress

    if args.verbose:
        def _print_step_live(step):
            mark = "ok " if step.ok else "ERR"
            detail = (step.output or step.error).replace("\n", " ")[:120]
            print("[%s] %-10s %s" % (mark, step.tool, detail), flush=True)

        kernel.on_step = _print_step_live
        print("[start] model=%s num_ctx=%s snapshot=%s" % (model, client.num_ctx, config.snapshot), flush=True)

    result = kernel.run(args.task)
    print(result.text.strip() or "(no final answer)")
    print("---")
    print("session=%s iterations=%s tool_calls=%s compactions=%s ok=%s reason=%s" % (
        result.session_id, result.iterations, result.tool_calls, result.compactions, result.ok, result.reason))
    if any(result.usage_totals.values()):
        cost_bit = ("  est_cost=¥%.4f" % result.cost_cny) if result.cost_cny is not None else ""
        print("usage: %s%s" % (format_usage(result.usage_totals), cost_bit))

    if kernel.snapshot is not None:
        change = kernel.workspace_diff()
        print("工作区改动: %d 修改, %d 删除, %d 新增（快照目录: %s）" % (
            len(change["modified"]), len(change["deleted"]), len(change["created"]), kernel.snapshot.store_dir))
        if any(change.values()):
            print("回滚本次会话改动: python3 -m agora.cli --home %s rollback %s --cwd %s" % (
                agent.home, result.session_id, cwd))

    # Capitalisation runs after the session; a bookkeeping hiccup must never
    # crash a finished run or mask its exit code and rollback command.
    try:
        lessons = agent.mine_lessons()
        if lessons:
            print("戒律入典: %s" % ", ".join("%s(x%d)" % (l.title, l.occurrences) for l in lessons))
        procedure = agent.mine_task_procedure(
            args.task or "", domain if domain != "none" else "", result.steps, result.ok
        )
        if procedure is not None:
            print("任务类经验入典: %s (v%d)" % (procedure.name, procedure.version))
        report = agent.cycle().as_dict()
        if report.get("action"):
            print("点金: %s %s" % (report["action"], report.get("detail", {})))

        # Sharing is the owner's choice: --share offers the tools forged in this
        # session to the community market, nothing is published without it.
        if getattr(args, "share", False):
            shared = []
            already = {a.get("skill") for a in agent.community.artifacts()}
            for name in agent.tools.names():
                tool = agent.tools.get(name)
                if tool is None or tool.origin != "forged":
                    continue
                skill_name = "skill_%s" % name
                if skill_name in already:
                    continue
                if agent.share_tool(name, skill_name):
                    shared.append(skill_name)
            if shared:
                print("共享入市: %s" % ", ".join(shared))
    except Exception as exc:
        print("后处理告警（不影响本次会话结果与工作区快照）: %s: %s" % (type(exc).__name__, str(exc)[:200]), file=sys.stderr)
    if result.ok:
        return 0
    return 130 if "interrupted" in result.reason else 1


def cmd_rollback(args: argparse.Namespace) -> int:
    from .core.checkpoint import WorkspaceSnapshot

    home = Path(args.home).expanduser()
    store = home / "checkpoints" / args.session_id
    if not (store / "manifest.json").exists():
        print("未找到会话 %s 的快照（%s）" % (args.session_id, store))
        return 2
    cwd = Path(args.cwd).expanduser().resolve()
    snap = WorkspaceSnapshot(cwd, store)
    before = snap.diff()
    result = snap.restore()
    agent = _agent(args)
    agent.trace.append("workspace.rollback", {"session": args.session_id, "source": "cli", **result})
    _dump({
        "session": args.session_id,
        "before": {k: len(v) for k, v in before.items()},
        **result,
    })
    return 0 if result.get("clean") and not result.get("failed") else 1


def cmd_channel(args: argparse.Namespace) -> int:
    import time

    from .core.channels import FileChannel

    agent = _agent(args)
    channel = FileChannel(Path(args.inbox), Path(args.outbox), name=args.name)
    if args.action == "poll":
        _dump(agent.handle_channel(channel))
        return 0
    # serve: keep picking work up until interrupted
    while True:
        handled = agent.handle_channel(channel)
        if handled:
            _dump(handled)
        if args.once:
            break
        time.sleep(args.interval)
    return 0


def cmd_identity(args: argparse.Namespace) -> int:
    agent = _agent(args)
    _dump(agent.identity_info())
    return 0


def cmd_receipts(args: argparse.Namespace) -> int:
    agent = _agent(args)
    if args.action == "verify":
        _dump(agent.verify_receipts())
    else:
        _dump([r.as_dict() for r in agent.receipts.receipts()])
    return 0


def cmd_brief(args: argparse.Namespace) -> int:
    agent = _agent(args)
    items = agent.brief(limit=args.limit)
    _dump([i.as_dict() for i in items])
    return 0


def cmd_respond(args: argparse.Namespace) -> int:
    agent = _agent(args)
    _dump(agent.respond(args.item_id, args.response, args.note))
    return 0


def cmd_domains(args: argparse.Namespace) -> int:
    """List specialist domain packs, or print one pack's playbook."""
    from .core.domains import domain_catalog, domain_prompt, resolve_domain

    if args.name:
        pack = resolve_domain(args.name)
        if pack is None:
            print("unknown domain: %s (available: %s)" % (args.name, ", ".join(sorted(d["id"] for d in domain_catalog()))))
            return 2
        print(domain_prompt(pack.id))
        return 0
    _dump(domain_catalog())
    return 0


def cmd_model_tier(args: argparse.Namespace) -> int:
    """Show which optimization tier a model gets and which tools it exposes by default."""
    from .core.chat import pick_model
    from .core.domains import resolve_domain
    from .core.domaintools import domain_tools
    from .core.kernel import Kernel, KernelConfig
    from .core.chat import ScriptedChatClient

    model = args.model or pick_model()
    pack = resolve_domain(args.domain) if args.domain and args.domain != "none" else None
    canon = pack.id if pack else ""
    kernel = Kernel(
        config=KernelConfig(
            model=model,
            model_tier=args.model_tier if args.model_tier else "auto",
            domain=canon,
        ),
        client=ScriptedChatClient([]),
        extra_tools=domain_tools(canon),
    )
    active = [t.name for t in kernel.tools]
    deferred = sorted(kernel._deferred)
    info = {
        "model": model,
        "active_tool_count": len(active),
        "active_tools": active,
        "deferred_tool_count": len(deferred),
        "deferred_tools": deferred,
        "approx_tool_schema_tokens": kernel._tool_schema_tokens(),
        "vision": kernel.vision_enabled,
    }
    if kernel.profile is not None:
        info.update(kernel.profile.as_dict())
    else:
        info["tier"] = "off"
    if args.json:
        _dump(info)
        return 0
    print("model: %s -> tier=%s (source=%s)" % (model, info["tier"], info.get("source", "-")))
    if info.get("reasons"):
        print("reasons: " + "; ".join(info["reasons"]))
    print("settings: temperature=%s max_iterations=%s max_nudges=%s plateau_grace=%s max_tool_result=%s chars vision=%s" % (
        info.get("temperature"), info.get("max_iterations"), info.get("max_nudges"), info.get("plateau_grace"), info.get("max_tool_result_chars"), info.get("vision")
    ))
    print("active tools (%d, ~%d schema tokens): %s" % (info["active_tool_count"], info["approx_tool_schema_tokens"], ", ".join(active)))
    print("deferred tools (%d, reachable via ToolLoad or direct call): %s" % (len(deferred), ", ".join(deferred) if deferred else "(none)"))
    return 0


def cmd_policy(args: argparse.Namespace) -> int:
    agent = _agent(args)
    if args.set:
        for pair in args.set:
            if "=" not in pair:
                continue
            key, value = pair.split("=", 1)
            try:
                agent.policy.policy[key] = float(value) if "." in value else (value == "true" if value in ("true", "false") else value)
            except ValueError:
                agent.policy.policy[key] = value
        agent.policy.save(agent.home / "policy.json")
    _dump(agent.policy.policy)
    return 0


def cmd_ui(args: argparse.Namespace) -> int:
    """Launch the terminal interface (full-screen TUI or plain fallback)."""
    from .ui.launcher import main as ui_main

    return ui_main(list(getattr(args, "ui_args", []) or []))


def build_parser() -> argparse.ArgumentParser:
    from . import __version__

    parser = argparse.ArgumentParser(prog="agora", description="Agora — an agent whose capabilities compound: self-forged tools, gilded lessons, a capital book.")
    parser.add_argument("--version", action="version", version="agora %s" % __version__)
    parser.add_argument("--home", default="~/.agora", help="agent state directory")
    parser.add_argument("--name", default="agora", help="agent name")
    parser.add_argument("--llm", action="store_true", help="use a real model backend (kimi/ollama/WorkBuddy)")
    parser.add_argument("--allow-destructive", action="store_true", help="grant shell.run and delete for this run")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("task", help="run a task")
    p.add_argument("task")
    p.set_defaults(func=cmd_task)

    p = sub.add_parser("cycle", help="run one capitalization cycle")
    p.add_argument("--greek", action="store_true", help="add epigraphic phrasing to the output")
    p.set_defaults(func=cmd_cycle)

    p = sub.add_parser("autonomous", help="capitalize then act on it")
    p.set_defaults(func=cmd_autonomous)

    p = sub.add_parser("status", help="show metrics")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("skills", help="list active skills")
    p.set_defaults(func=cmd_skills)

    p = sub.add_parser("tools", help="list tools")
    p.set_defaults(func=cmd_tools)

    p = sub.add_parser("capital", help="capital book")
    p.set_defaults(func=cmd_capital)

    p = sub.add_parser("memory", help="memory operations")
    p.add_argument("action", choices=["add", "list", "forget"])
    p.add_argument("text", nargs="?", default="")
    p.add_argument("--id", default="")
    p.add_argument("--kind", default="note")
    p.set_defaults(func=cmd_memory)

    p = sub.add_parser("grants", help="authorization contracts")
    p.add_argument("action", choices=["add", "list", "revoke", "audit"])
    p.add_argument("id", nargs="?", default="")
    p.add_argument("--scope", default="")
    p.add_argument("--ttl-days", type=float, default=0)
    p.add_argument("--threshold", type=float, default=0)
    p.add_argument("--destructive", action="store_true", help="allow destructive operations")
    p.add_argument("--notes", default="")
    p.set_defaults(func=cmd_grants)

    p = sub.add_parser("obligations", help="promise ledger")
    p.add_argument("action", choices=["add", "list", "breaches"])
    p.add_argument("--promisor", default="agora")
    p.add_argument("--promisee", default="human")
    p.add_argument("--deliverable", default="")
    p.add_argument("--in-days", type=float, default=0)
    p.set_defaults(func=cmd_obligations)

    p = sub.add_parser("community", help="community layer")
    p.add_argument("action", choices=["members", "listings", "share", "artifacts", "publish", "install", "suite", "health", "quarantine", "settle", "leaderboard", "governance"])
    p.add_argument("--name", default="agora")
    p.add_argument("--text", default="")
    p.add_argument("--skill", default="")
    p.add_argument("--version", type=int, default=1)
    p.add_argument("--reason", default="")
    p.set_defaults(func=cmd_community)

    p = sub.add_parser("trace", help="event ledger")
    p.add_argument("action", choices=["verify", "tail"])
    p.set_defaults(func=cmd_trace)

    p = sub.add_parser("identity", help="agent identity and credential")
    p.set_defaults(func=cmd_identity)

    p = sub.add_parser("receipts", help="signed receipts for actions taken")
    p.add_argument("action", choices=["list", "verify"], nargs="?", default="list")
    p.set_defaults(func=cmd_receipts)

    p = sub.add_parser("brief", help="the short list of decisions that need you")
    p.add_argument("--limit", type=int, default=3)
    p.set_defaults(func=cmd_brief)

    p = sub.add_parser("respond", help="answer a decision item")
    p.add_argument("item_id")
    p.add_argument("response", choices=["approve", "reject", "defer", "done"])
    p.add_argument("--note", default="")
    p.set_defaults(func=cmd_respond)

    p = sub.add_parser("policy", help="refusal policy")
    p.add_argument("--set", action="append", default=[])
    p.set_defaults(func=cmd_policy)

    p = sub.add_parser("domains", help="list specialist domain packs or print one pack's playbook")
    p.add_argument("name", nargs="?", default="")
    p.set_defaults(func=cmd_domains)

    p = sub.add_parser("model-tier", help="show auto-detected model optimization tier and active tool set")
    p.add_argument("model", nargs="?", default="")
    p.add_argument("--domain", default="", help="optional domain pack id to preview domain tools")
    p.add_argument("--model-tier", default="auto", choices=["auto", "strong", "medium", "weak", "off"])
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_model_tier)


    p = sub.add_parser("doctor", help="check the local environment, optional tools and the model endpoint")
    p.add_argument("--model", default="", help="model id to classify (default: auto-detected)")
    p.add_argument("--base-url", default="", help="endpoint to probe with --probe")
    p.add_argument("--api-key", default="", help="API key for the probe (value is never printed)")
    p.add_argument("--protocol", default="openai", choices=["openai", "anthropic"], help="probe wire protocol")
    p.add_argument("--probe", action="store_true", help="send one lightweight request to confirm the endpoint answers")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("code", help="run the programming kernel on a task")
    p.add_argument("task", nargs="?", default="", help="what you want done (optional when --resume is given)")
    p.add_argument("--cwd", default=".", help="project directory")
    from .core.domains import DOMAINS

    p.add_argument("--domain", default="", choices=sorted(DOMAINS) + ["none"], help="specialist domain pack: inject its playbook and verification contract")
    p.add_argument("--model", default="", help="model id, e.g. qwen2.5:3b")
    p.add_argument("--base-url", default="", help="OpenAI-compatible base URL (defaults to local ollama or AGORA_LLM_BASE_URL)")
    p.add_argument("--api-key", default="", help="API key for --base-url (defaults to AGORA_LLM_API_KEY)")
    p.add_argument("--num-ctx", type=int, default=0, help="Ollama native context window size (default 16384 for local Ollama)")
    p.add_argument("--context-tokens", type=int, default=0, help="token budget for compaction (defaults to num_ctx)")
    p.add_argument("--protocol", default="openai", choices=["openai", "anthropic"], help="chat wire protocol for --base-url")
    p.add_argument("--think-budget", type=int, default=0, help="thinking budget_tokens per turn (Anthropic protocol; 0 disables thinking)")
    p.add_argument("--llm-timeout", type=float, default=0, help="per-request LLM timeout in seconds (default 300 OpenAI / 600 Anthropic)")
    p.add_argument("--max-tokens", type=int, default=4096, help="max output tokens per LLM response")
    p.add_argument("--forge-model", default="", help="optional model used when Forge writes a new tool (defaults to --model)")
    p.add_argument("--share", action="store_true", help="offer tools forged in this session to the community market")
    p.add_argument("--max-iterations", type=int, default=None, help="hard iteration cap (default comes from model tier profile)")
    p.add_argument("--model-tier", default="auto", choices=["auto", "strong", "medium", "weak", "off"], help="model optimization profile: auto-detect (default) or force strong/medium/weak, or off for legacy behaviour")
    p.add_argument("--probe-model", action="store_true", help="run a cached 2-question live micro-probe to refine auto model tier detection")
    p.add_argument("--vision", default="auto", choices=["auto", "on", "off"], help="image attachment via ViewImage: auto follows the model tier profile (strong/medium on, weak off), on/off forces it")
    p.add_argument("--prices", default="", help="token prices in CNY per 1M tokens as input,cache_read,output; enables the end-of-run cost estimate")
    p.add_argument("--max-cost", type=float, default=0.0, help="stop before new tool work once the estimated session cost reaches this CNY amount (requires --prices)")
    p.add_argument("--sandbox", default="", choices=["docker", "podman"], help="run Bash/TestRun inside a disposable container; fails closed if the runtime or its daemon is unavailable")
    p.add_argument("--sandbox-image", default="", help="container image for --sandbox (default: python:3.12-slim)")
    p.add_argument("--sandbox-network", action="store_true", help="allow network access inside the sandbox container (default: none)")
    p.add_argument("--temperature", type=float, default=None, help="sampling temperature override (default comes from model tier profile, or 0.2 when off)")
    p.add_argument("--no-parallel", action="store_true")
    p.add_argument("--resume", default="", help="resume an existing session id or path to its sessions/<id>.jsonl file")
    p.add_argument("--no-snapshot", action="store_true", help="disable pre-run workspace snapshot and rollback safety")
    p.add_argument("--skip-preflight", action="store_true", help="skip checking model availability before running")
    p.add_argument("--verbose", action="store_true", help="print every tool step")
    p.set_defaults(func=cmd_code)

    p = sub.add_parser("rollback", help="restore workspace to before a code session's snapshot")
    p.add_argument("session_id", help="session id printed by agora code")
    p.add_argument("--cwd", default=".", help="project directory that was modified")
    p.set_defaults(func=cmd_rollback)

    p = sub.add_parser("lexicon", help="Greek-mythic UI vocabulary and design tokens")
    p.add_argument("topic", choices=["terms", "palette", "tokens", "labels"], nargs="?", default="labels")
    p.set_defaults(func=cmd_lexicon)

    p = sub.add_parser("goals", help="long-horizon goals")
    p.add_argument("action", choices=["add", "list", "advance"])
    p.add_argument("--title", default="")
    p.add_argument("--intent", default="")
    p.add_argument("--milestone", action="append", default=[])
    p.add_argument("--autonomy", type=int, default=2)
    p.add_argument("--budget", type=float, default=5.0)
    p.add_argument("goal_id", nargs="?", default="")
    p.set_defaults(func=cmd_goals)

    p = sub.add_parser("channel", help="pick work up from a chat channel")
    p.add_argument("action", choices=["poll", "serve"])
    p.add_argument("--inbox", required=True)
    p.add_argument("--outbox", required=True)
    p.add_argument("--name", default="file")
    p.add_argument("--interval", type=float, default=5.0)
    p.add_argument("--once", action="store_true")
    p.set_defaults(func=cmd_channel)

    p = sub.add_parser("ui", help="open the terminal interface (full-screen TUI, or --plain line mode)", add_help=False)
    p.set_defaults(func=cmd_ui)

    p = sub.add_parser("fs", help="the agent's hands, invoked directly")
    p.add_argument("action", choices=["read", "write", "edit", "list", "search", "delete", "move", "shell", "git"])
    p.add_argument("--path", default="")
    p.add_argument("--dst", default="")
    p.add_argument("--content", default="")
    p.add_argument("--old", default="")
    p.add_argument("--new", default="")
    p.add_argument("--pattern", default="")
    p.add_argument("--command", default="")
    p.add_argument("--replace-all", action="store_true")
    p.set_defaults(func=cmd_fs)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    # Console-script entry point (`agora`) calls main() with no arguments.
    argv = list(sys.argv[1:] if argv is None else argv)
    # Pass `ui` arguments straight through so --model/--base-url/etc. never collide
    # with top-level argparse options.
    if argv and "ui" in argv[:4]:
        idx = argv.index("ui")
        ns = argparse.Namespace(ui_args=argv[idx + 1 :])
        return cmd_ui(ns)
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
