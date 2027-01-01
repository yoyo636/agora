#!/usr/bin/env python3
"""Reproducible paired A/B: Agora vs Claude Code on the SAME model and settings.

What is held equal by construction:
  * task prompt, arena workspace seed, hidden oracle and wall-clock timeout
  * model id, thinking budget_tokens, context window budget, max output tokens
  * fresh working directory and fresh agent state (no carried-over lessons)

Known residual differences (also recorded in the result JSON):
  * Agora's system prompt + tool schemas are smaller than Claude Code's by design
  * Claude Code omits temperature unless configured; Agora's default temperature
    comes from its model-tier profile (--temperature pins Agora only).
  * On non-Anthropic endpoints, point Claude Code at
    benchmarks/anthropic_compat_shim.py so thinking.type=adaptive is accepted.

Prerequisites:
  * pip install claude-code / official Claude Code binary on PATH (`claude`)
  * export AGORA_LLM_API_KEY=sk-...   (shared key for both arms; never committed)

Examples:
    # With the compatibility shim running on 127.0.0.1:18999:
    python3 benchmarks/ab_compare.py --model sensenova-6.9-flash \
        --base-url https://token.sensenova.cn --protocol anthropic \
        --claude-base-url http://127.0.0.1:18999 \
        --think-budget 8000 --context-tokens 200000 --max-out 16384 \
        --model-tier auto --seeds 1,2,3 --prices 1,0.1,4 \
        --tasks k02_atomic_transfers b03_material_render g01_player_controller \
        --out benchmarks/results/my-run

Arms: ``agora``, ``claude`` (Claude Code) and ``kimi`` (Kimi Code CLI, prompt
mode ``-p --output-format stream-json``). ``--arms`` selects any subset. The
``kimi`` arm runs with an isolated ``KIMI_CODE_HOME`` and ``HOME`` so it does not
load the user's local skills or ``~/.agents/AGENTS.md``; its token usage is read
from the session ``wire.jsonl`` ``usage.record`` events.

Multi-seed mode (``--seeds 1,2,3``) runs every task ``seed`` times in isolated
workspaces and isolated ``AGORA_HOME`` / Claude config directories, shuffles the
(task, seed) execution order (deterministic from ``--order-seed``) so slow
endpoint drift is not aligned with one arm, strips ``workdir`` and redacts
``sk-...`` tokens before writing results, and records prices + residual
asymmetries in ``run_metadata.json``. Use ``--arms agora`` for a cheaper
single-arm run.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "training"))
sys.path.insert(0, str(ROOT / "benchmarks"))

import harness  # noqa: E402  (uses repo training harness only, no external deps)
import summarize_results  # noqa: E402  (same-directory summarizer, stdlib only)

_SECRET_RE = re.compile(r"sk-[A-Za-z0-9_\-]{6,}")

RESIDUAL_ASYMMETRIES = [
    "Claude Code does not expose a portable --temperature flag; it runs at endpoint default while Agora uses its model-tier profile temperature (or --temperature when given).",
    "Agora's system prompt and tool schemas are smaller than Claude Code's by design; that is the harness difference under test.",
    "Token accounting differs: Agora sums per-turn input_tokens/cache_read_input_tokens/output_tokens from an in-process wrapper; Claude Code numbers come from its stream-json result event. On third-party gateways Claude Code's cache_read_input_tokens is often 0.",
    "On non-Anthropic endpoints Claude Code traffic goes through benchmarks/anthropic_compat_shim.py (thinking.type=adaptive -> enabled + budget_tokens); the shim's own forwarding overhead is not counted in token usage.",
    "Kimi Code CLI runs in prompt mode (-p --output-format stream-json) with an isolated KIMI_CODE_HOME/HOME, its own system prompt and tool set, and its own default thinking effort; token usage is summed from usage.record events in its session wire.jsonl (inputOther -> input_tokens, inputCacheRead -> cache_read, output -> output_tokens).",
]


_PATH_RES = (
    (re.compile(r"(?:/private)?/var/folders/[^\s\"'\\]+"), "<tmp>"),
    (re.compile(r"/tmp/[^\s\"'\\]+"), "<tmp>"),
    (re.compile(r"/Users/[^/\s\"'\\]+"), "/Users/<user>"),
)


def sanitize(obj):
    """Strip workdir/api keys and redact sk-... tokens and local machine paths before persisting."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if k in ("workdir", "api_key", "key", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"):
                continue
            out[k] = sanitize(v)
        return out
    if isinstance(obj, list):
        return [sanitize(x) for x in obj]
    if isinstance(obj, str):
        cleaned = _SECRET_RE.sub("sk-***", obj)
        for pattern, repl in _PATH_RES:
            cleaned = pattern.sub(repl, cleaned)
        return cleaned
    return obj


def parse_seeds(spec):
    seeds = []
    for part in str(spec).replace(" ", "").split(","):
        if not part:
            continue
        try:
            n = int(part)
        except ValueError:
            raise SystemExit("--seeds expects comma-separated integers, e.g. 1,2,3")
        if n < 1:
            raise SystemExit("--seeds values must be >= 1")
        if n not in seeds:
            seeds.append(n)
    if not seeds:
        raise SystemExit("--seeds must contain at least one integer")
    return seeds


def build_jobs(tasks, seeds, order_seed=0):
    """Deterministic shuffled (task, seed) job list; pair both arms within each job."""
    jobs = [(tid, seed) for tid in tasks for seed in seeds]
    random.Random(order_seed).shuffle(jobs)
    return jobs


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        pass


def _run_capped(argv, cwd, env, timeout_s, grace_s=15.0):
    """Run a child capped at ``timeout_s`` without ever wedging the batch.

    The drain runs on its own daemon thread: if the deadline passes, the
    child's process group is SIGKILLed and the reader is abandoned after
    ``grace_s``, so a hung gateway socket or a grandchild that outlives its
    parent cannot block the caller past the deadline. Elapsed seconds and the
    deadline both use the monotonic clock, so a host clock step (NTP catch-up
    after suspend) can neither inflate ``wall_s`` nor move the deadline.
    """
    t0 = time.monotonic()
    proc = subprocess.Popen(
        argv, cwd=str(cwd), env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
    )
    captured = {"out": b"", "err": b""}

    def drain():
        try:
            captured["out"], captured["err"] = proc.communicate()
        except Exception as exc:
            captured["err"] = ("%s: %s" % (type(exc).__name__, exc)).encode()

    reader = threading.Thread(target=drain, name="ab-capture", daemon=True)
    reader.start()
    reader.join(timeout_s)
    timed_out = reader.is_alive()
    if timed_out:
        _kill_group(proc)
        try:
            proc.kill()
        except OSError:
            pass
        reader.join(grace_s)
    secs = time.monotonic() - t0
    return proc, captured["out"], captured["err"], timed_out, secs


_AGORA_USAGE_RUNNER = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
out_path = sys.argv[2]
cli_argv = sys.argv[3:]
from agora.core import chat
_orig = chat.AnthropicChatClient.complete

def _wrapped(self, messages, tools=None, system="", max_tokens=4096, temperature=0.2, stream=True):
    turn = _orig(self, messages, tools=tools, system=system, max_tokens=max_tokens, temperature=temperature, stream=stream)
    try:
        with open(out_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(turn.usage or {}) + "\n")
    except Exception:
        pass
    return turn

chat.AnthropicChatClient.complete = _wrapped
from agora.cli import main
sys.exit(main(cli_argv))
"""


def run_agora(args, task, wd: Path, key: str, seed: int = 1) -> dict:
    home = Path(args.home_base) / ("%s-s%d-agora-%d" % (task.id, seed, int(time.time() * 1000)))
    shutil.rmtree(home, ignore_errors=True)
    usage_path = home / "usage.jsonl"
    home.mkdir(parents=True, exist_ok=True)
    argv = [
        sys.executable, "-c", _AGORA_USAGE_RUNNER, str(ROOT), str(usage_path),
        "--home", str(home), "code", task.prompt,
        "--cwd", str(wd), "--domain", task.domain or "none", "--model", args.model,
        "--base-url", args.base_url, "--api-key", key,
        "--protocol", args.protocol, "--think-budget", str(args.think_budget),
        "--max-tokens", str(args.max_out), "--context-tokens", str(args.context_tokens),
        "--model-tier", args.model_tier, "--max-iterations", str(args.max_iterations),
        "--no-snapshot", "--llm-timeout", "600",
    ]
    if args.temperature is not None:
        argv += ["--temperature", str(args.temperature)]
    proc, out, err, timed_out, secs = _run_capped(argv, ROOT, os.environ, task.timeout_s)
    tools: dict = {}
    for jf in (home / "sessions").glob("*.jsonl"):
        for line in jf.read_text(encoding="utf-8").splitlines():
            try:
                msg = (json.loads(line).get("message") or {})
            except ValueError:
                continue
            if msg.get("role") == "assistant":
                for tc in (msg.get("tool_calls") or []):
                    n = (tc.get("function") or {}).get("name")
                    if n:
                        tools[n] = tools.get(n, 0) + 1
    tail = out.decode("utf-8", "replace")
    err_txt = err.decode("utf-8", "replace")
    iters = compactions = 0
    ok_flag = False
    reason = ""
    for line in tail.splitlines():
        if line.startswith("session="):
            m_it = re.search(r"iterations=(\d+)", line)
            m_cp = re.search(r"compactions=(\d+)", line)
            m_ok = re.search(r"ok=(True|False)", line)
            m_rs = re.search(r"reason=(.+)$", line)
            if m_it:
                iters = int(m_it.group(1))
            if m_cp:
                compactions = int(m_cp.group(1))
            if m_ok:
                ok_flag = m_ok.group(1) == "True"
            if m_rs:
                reason = m_rs.group(1).strip()
    tier_m = re.search(r"\[model-tier\] (.*)", err_txt)
    usage_sum: dict = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
    usage_turns = 0
    if usage_path.exists():
        for uline in usage_path.read_text(encoding="utf-8").splitlines():
            try:
                u = json.loads(uline)
            except ValueError:
                continue
            if isinstance(u, dict) and u:
                usage_turns += 1
                for uk in usage_sum:
                    usage_sum[uk] += int(u.get(uk) or 0)
    return {
        "arm": "agora", "wall_s": round(secs, 1), "timed_out": timed_out, "iterations": iters,
        "compactions": compactions, "ok_flag": ok_flag, "reason": reason,
        "usage_sum": usage_sum, "usage_turns": usage_turns,
        "retries": err_txt.count("[retry"), "tier_line": tier_m.group(1) if tier_m else "",
        "tools": tools, "n_tool_calls": sum(tools.values()),
        "workdir": str(wd), "seed": seed,
    }


def run_claude(args, task, wd: Path, key: str, seed: int = 1) -> dict:
    cfg = Path(args.home_base) / ("claude-cfg-%s-s%d-%d" % (task.id, seed, int(time.time() * 1000)))
    shutil.rmtree(cfg, ignore_errors=True)
    cfg.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    env.update({
        "ANTHROPIC_BASE_URL": args.claude_base_url or args.base_url,
        "ANTHROPIC_AUTH_TOKEN": key, "ANTHROPIC_API_KEY": key,
        "ANTHROPIC_MODEL": args.model, "ANTHROPIC_SMALL_FAST_MODEL": args.model,
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "CLAUDE_CONFIG_DIR": str(cfg),
        "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(args.max_out),
        "CLAUDE_CODE_AUTO_COMPACT_WINDOW": str(args.context_tokens),
        "API_TIMEOUT_MS": "600000",
    })
    if args.think_budget:
        env["ANTHROPIC_CUSTOM_HEADERS"] = "x-think-budget: %d" % args.think_budget
    argv = ["claude", "--model", args.model, "--effort", args.effort, "--permission-mode", "bypassPermissions",
            "-p", task.prompt, "--output-format", "stream-json", "--verbose"]
    # Note: Claude Code does not expose a stable --temperature CLI flag on every version;
    # --temperature applies to Agora only and is recorded in the output metadata.
    proc, out, err, timed_out, secs = _run_capped(argv, wd, env, task.timeout_s)
    tools: dict = {}
    result: dict = {}
    for line in out.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "assistant":
            for blk in (ev.get("message") or {}).get("content") or []:
                if isinstance(blk, dict) and blk.get("type") == "tool_use":
                    n = blk.get("name") or ""
                    tools[n] = tools.get(n, 0) + 1
        elif ev.get("type") == "result":
            result = ev
    mu = (result.get("modelUsage") or {}).get(args.model) or {}
    return {
        "arm": "claude", "wall_s": round(secs, 1), "timed_out": timed_out, "is_error": result.get("is_error"),
        "subtype": result.get("subtype"), "num_turns": result.get("num_turns"),
        "usage": {k: (result.get("usage") or {}).get(k) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens")},
        "context_window": mu.get("contextWindow"), "tools": tools, "n_tool_calls": sum(tools.values()),
        "workdir": str(wd), "seed": seed,
    }


def run_kimi(args, task, wd: Path, key: str, seed: int = 1) -> dict:
    """Run Kimi Code CLI headlessly in prompt mode with an isolated home."""
    base = Path(args.home_base) / ("%s-s%d-kimi-%d" % (task.id, seed, int(time.time() * 1000)))
    kimi_home = base / "home"
    fake_home = base / "fakehome"
    skills_dir = base / "empty-skills"
    for d in (kimi_home, fake_home, skills_dir):
        d.mkdir(parents=True, exist_ok=True)
    cfg_src = Path(os.path.expanduser(args.kimi_config))
    if cfg_src.exists():
        shutil.copy2(cfg_src, kimi_home / "config.toml")
    env = dict(os.environ)
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        env.pop(k, None)
    env["HOME"] = str(fake_home)
    env["KIMI_CODE_HOME"] = str(kimi_home)
    argv = [
        args.kimi_bin, "--skills-dir", str(skills_dir),
        "-p", task.prompt, "--model", args.kimi_model,
        "--output-format", "stream-json",
    ]
    proc, out, err, timed_out, secs = _run_capped(argv, wd, env, task.timeout_s)
    tools: dict = {}
    usage_sum = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
    steps = 0
    tool_events = 0
    turn_reason = ""
    prompt_completed = False
    err_line = ""
    for line in out.decode("utf-8", "replace").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            if line:
                err_line = line
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        role = ev.get("role")
        if role == "assistant":
            for tc in (ev.get("tool_calls") or []):
                n = ((tc.get("function") or {}).get("name")) or ""
                if n:
                    tools[n] = tools.get(n, 0) + 1
        elif role == "tool":
            tool_events += 1
        elif role == "meta":
            et = ev.get("type")
            if et == "prompt.completed":
                prompt_completed = True
            elif et == "error":
                err_line = str(ev.get("message") or ev.get("error") or "")[:300]
    for wire in kimi_home.glob("sessions/*/*/agents/main/wire.jsonl"):
        for wline in wire.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                ev = json.loads(wline)
            except ValueError:
                continue
            et = ev.get("type")
            if et == "usage.record":
                u = ev.get("usage") or {}
                usage_sum["input_tokens"] += int(u.get("inputOther") or 0) + int(u.get("inputCacheCreation") or 0)
                usage_sum["cache_read_input_tokens"] += int(u.get("inputCacheRead") or 0)
                usage_sum["output_tokens"] += int(u.get("output") or 0)
                steps += 1
            elif et == "turn.ended":
                turn_reason = str(ev.get("reason") or turn_reason)
            elif et == "prompt.completed":
                prompt_completed = True
    ok_flag = (not timed_out) and proc.returncode == 0 and (prompt_completed or turn_reason == "completed")
    return {
        "arm": "kimi", "wall_s": round(secs, 1), "timed_out": timed_out, "iterations": steps,
        "ok_flag": ok_flag, "reason": turn_reason or (err_line if not prompt_completed else ""),
        "usage_sum": usage_sum, "usage_turns": steps, "retries": 0, "tier_line": "",
        "tools": tools, "n_tool_calls": sum(tools.values()), "workdir": str(wd), "seed": seed,
        "exit_code": proc.returncode, "stderr_tail": err.decode("utf-8", "replace")[-400:],
    }


def evaluate(args, tid: str, seed: int, key: str) -> dict:
    task = harness.load_tasks(task_id=tid)[0]
    arms = [a for a in args.arms if a in ("agora", "claude", "kimi")]
    workspaces = {}
    for arm in arms:
        workspaces[arm] = harness.prepare_workspace(task)
    print("[%s seed=%d] paired run start (timeout=%ds)" % (tid, seed, task.timeout_s), flush=True)
    results = {}
    with ThreadPoolExecutor(max_workers=len(arms)) as ex:
        futs = {}
        if "agora" in arms:
            futs["agora"] = ex.submit(run_agora, args, task, workspaces["agora"], key, seed)
        if "claude" in arms:
            futs["claude"] = ex.submit(run_claude, args, task, workspaces["claude"], key, seed)
        if "kimi" in arms:
            futs["kimi"] = ex.submit(run_kimi, args, task, workspaces["kimi"], key, seed)
        for arm, fut in futs.items():
            results[arm] = fut.result()
            print("[%s seed=%d] arm %s returned wall=%.1fs timed_out=%s" % (
                tid, seed, arm, results[arm]["wall_s"], results[arm]["timed_out"]), flush=True)
    run = {"seed": seed}
    for arm in arms:
        r = results[arm]
        r["oracle"] = harness.run_oracle(task, workspaces[arm])
        r["task"] = tid
        r["temperature_applied"] = (
            args.temperature if args.temperature is not None else "profile-default"
        ) if arm == "agora" else "claude-code-default"
        run[arm] = r
    parts = []
    for arm in arms:
        parts.append("%s oracle=%s wall=%.1fs tools=%d" % (
            arm.upper(), run[arm]["oracle"]["ok"], run[arm]["wall_s"], run[arm]["n_tool_calls"]))
    print("[%s seed=%d] %s" % (tid, seed, " | ".join(parts)), flush=True)
    return run


def write_task_result(out_dir: Path, tid: str, runs: list) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = sanitize({"task": tid, "runs": sorted(runs, key=lambda r: r.get("seed", 0))})
    (out_dir / (tid + ".json")).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def write_metadata(out_dir: Path, args, seeds, prices) -> None:
    meta = {
        "schema": "agora-ab-multiseed-v1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "tasks": list(args.tasks),
        "seeds": list(seeds),
        "arms": [a for a in args.arms if a in ("agora", "claude", "kimi")],
        "model": args.model,
        "base_url": args.base_url,
        "protocol": args.protocol,
        "claude_base_url": args.claude_base_url,
        "think_budget": args.think_budget,
        "context_tokens": args.context_tokens,
        "max_out": args.max_out,
        "max_iterations": args.max_iterations,
        "model_tier": args.model_tier,
        "temperature": args.temperature,
        "effort": args.effort,
        "order_seed": args.order_seed,
        "prices_cny_per_1m_tokens": (
            {"input": prices[0], "cache_read": prices[1], "output": prices[2]} if prices else None
        ),
        "residual_asymmetries": RESIDUAL_ASYMMETRIES,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "run_metadata.json").write_text(json.dumps(sanitize(meta), ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--tasks", nargs="+", required=True, help="arena task ids from training/tasks/")
    ap.add_argument("--out", required=True, help="output directory for result JSONs")
    ap.add_argument("--home-base", default="/tmp/agora-ab-homes", help="base dir for isolated per-run homes")
    ap.add_argument("--model", default="sensenova-6.9-flash")
    ap.add_argument("--base-url", default="https://token.sensenova.cn")
    ap.add_argument("--protocol", default="anthropic", choices=["openai", "anthropic"])
    ap.add_argument("--claude-base-url", default="", help="where Claude Code sends requests (use shim URL for third-party gateways)")
    ap.add_argument("--think-budget", type=int, default=8000)
    ap.add_argument("--context-tokens", type=int, default=200000)
    ap.add_argument("--max-out", type=int, default=16384)
    ap.add_argument("--max-iterations", type=int, default=60)
    ap.add_argument("--model-tier", default="auto")
    ap.add_argument("--temperature", type=float, default=None, help="pass temperature explicitly to Agora (Claude Code uses its default)")
    ap.add_argument("--effort", default="medium")
    ap.add_argument("--seeds", default="1,2,3", help="comma-separated seed/run indices, e.g. 1,2,3")
    ap.add_argument("--order-seed", type=int, default=0, help="seed for deterministically shuffling (task, seed) job order")
    ap.add_argument("--arms", default="agora,claude", help="comma-separated arms to run: agora,claude")
    ap.add_argument("--prices", default="", help="CNY per 1M tokens as input,cache_read,output, recorded in run_metadata.json")
    ap.add_argument("--kimi-bin", default="kimi", help="Kimi Code CLI binary (prompt mode: -p --output-format stream-json)")
    ap.add_argument("--kimi-model", default="sensenova/sensenova-6.9-flash", help="Kimi Code model alias (provider/model)")
    ap.add_argument("--kimi-config", default="~/.kimi-code/config.toml", help="Kimi Code config.toml copied into each isolated home")
    args = ap.parse_args()
    seeds = parse_seeds(args.seeds)
    args.arms = [a.strip() for a in args.arms.split(",") if a.strip()]
    bad = [a for a in args.arms if a not in ("agora", "claude", "kimi")]
    if bad:
        raise SystemExit("unknown arm(s): %s (expected agora,claude,kimi)" % ", ".join(bad))
    prices = summarize_results.parse_prices(args.prices) if args.prices else None
    key = os.environ.get("AGORA_LLM_API_KEY") or os.environ.get("ANTHROPIC_API_KEY") or ""
    needs_key = any(a in ("agora", "claude") for a in args.arms)
    if needs_key and not key:
        raise SystemExit("set AGORA_LLM_API_KEY in the environment (do not hardcode keys)")
    if "kimi" in args.arms and not shutil.which(args.kimi_bin):
        raise SystemExit("kimi arm requested but %r was not found on PATH" % args.kimi_bin)
    out_dir = Path(args.out)
    jobs = build_jobs(args.tasks, seeds, args.order_seed)
    print("multi-seed plan: %d tasks x %d seeds = %d jobs (arms=%s, order-seed=%d)" % (
        len(args.tasks), len(seeds), len(jobs), ",".join(args.arms), args.order_seed), flush=True)
    collected = {}
    for idx, (tid, seed) in enumerate(jobs, start=1):
        print("--- job %d/%d: %s seed=%d ---" % (idx, len(jobs), tid, seed), flush=True)
        run = evaluate(args, tid, seed, key)
        collected.setdefault(tid, []).append(run)
        write_task_result(out_dir, tid, collected[tid])
    write_metadata(out_dir, args, seeds, prices)
    summary = summarize_results.summarize(str(out_dir), prices)
    (out_dir / "summary.json").write_text(json.dumps(sanitize(summary), ensure_ascii=False, indent=2), encoding="utf-8")
    md = summarize_results.render(str(out_dir), prices)
    (out_dir / "SUMMARY.md").write_text(md + "\n", encoding="utf-8")
    print("wrote %s (%d task files, summary.json, SUMMARY.md)" % (out_dir, len(collected)), flush=True)


if __name__ == "__main__":
    main()
