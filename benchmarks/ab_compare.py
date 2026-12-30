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
        --model-tier auto \
        --tasks k02_atomic_transfers b03_material_render g01_player_controller \
        --out benchmarks/results/my-run
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "training"))

import harness  # noqa: E402  (uses repo training harness only, no external deps)


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        pass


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


def run_agora(args, task, wd: Path, key: str) -> dict:
    home = Path(args.home_base) / ("%s-agora-%d" % (task.id, int(time.time() * 1000)))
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
    t0 = time.time()
    timed_out = False
    proc = subprocess.Popen(argv, cwd=str(ROOT), env=os.environ, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    try:
        out, err = proc.communicate(timeout=task.timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_group(proc)
        out, err = proc.communicate(timeout=30)
    secs = time.time() - t0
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
        "workdir": str(wd),
    }


def run_claude(args, task, wd: Path, key: str) -> dict:
    cfg = Path(args.home_base) / ("claude-cfg-%s-%d" % (task.id, int(time.time() * 1000)))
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
    t0 = time.time()
    timed_out = False
    proc = subprocess.Popen(argv, cwd=str(wd), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    try:
        out, err = proc.communicate(timeout=task.timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_group(proc)
        out, err = proc.communicate(timeout=30)
    secs = time.time() - t0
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
        "workdir": str(wd),
    }


def evaluate(args, tid: str, key: str) -> None:
    task = harness.load_tasks(task_id=tid)[0]
    wd_a = harness.prepare_workspace(task)
    wd_c = harness.prepare_workspace(task)
    print("[%s] paired run start (timeout=%ds)" % (tid, task.timeout_s), flush=True)
    with ThreadPoolExecutor(max_workers=2) as ex:
        fa = ex.submit(run_agora, args, task, wd_a, key)
        fc = ex.submit(run_claude, args, task, wd_c, key)
        ra, rc = fa.result(), fc.result()
    ra["oracle"] = harness.run_oracle(task, wd_a)
    rc["oracle"] = harness.run_oracle(task, wd_c)
    ra["task"] = rc["task"] = tid
    ra["temperature_applied"] = args.temperature if args.temperature is not None else "profile-default"
    rc["temperature_applied"] = "claude-code-default"
    ra.pop("workdir", None)
    rc.pop("workdir", None)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / (tid + ".json")).write_text(json.dumps({"agora": ra, "claude": rc}, ensure_ascii=False, indent=2), encoding="utf-8")
    print("[%s] AGORA oracle=%s wall=%.1fs tools=%d | CLAUDE oracle=%s wall=%.1fs tools=%d"
          % (tid, ra["oracle"]["ok"], ra["wall_s"], ra["n_tool_calls"], rc["oracle"]["ok"], rc["wall_s"], rc["n_tool_calls"]), flush=True)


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
    args = ap.parse_args()
    key = os.environ.get("AGORA_LLM_API_KEY") or os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise SystemExit("set AGORA_LLM_API_KEY in the environment (do not hardcode keys)")
    for tid in args.tasks:
        evaluate(args, tid, key)


if __name__ == "__main__":
    main()
