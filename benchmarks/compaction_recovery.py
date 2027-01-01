#!/usr/bin/env python3
"""Live compaction + cross-session recovery on a multi-step task (ROADMAP M2).

Two phases, Agora arm only (Claude Code's compaction threshold cannot be pinned
to the same budget, so a paired A/B here would not hold one variable):

Phase A — live compaction: run the task with a deliberately tight
``--context-tokens`` so the kernel must compact mid-task. Checks that the
oracle still passes with ``compactions >= 1`` and reports the cost of
compacting versus the full-context baseline in the paired A/B results.

Phase B — cross-session recovery: start a run, kill the process group
mid-task, then ``--resume`` the session file and let it finish. Checks that
the interrupted session actually completes the task (oracle pass).

Usage:
  export AGORA_LLM_API_KEY=sk-...
  python3 benchmarks/compaction_recovery.py --out benchmarks/results/2027-01-02-compaction-recovery \
      --task k20_multi_api_project --seeds 1,2,3 --context-tokens 12000 --kill-after 45
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from benchmarks.ab_compare import _AGORA_USAGE_RUNNER, _kill_group  # noqa: E402
from training.harness import load_tasks, prepare_workspace, run_oracle  # noqa: E402


def agora_argv(task, wd: Path, home: Path, key: str, args) -> list:
    return [
        sys.executable, "-c", _AGORA_USAGE_RUNNER, str(ROOT), str(home / "usage.jsonl"),
        "--home", str(home), "code", task.prompt,
        "--cwd", str(wd), "--domain", task.domain or "none", "--model", args.model,
        "--base-url", args.base_url, "--api-key", key,
        "--protocol", args.protocol, "--think-budget", str(args.think_budget),
        "--max-tokens", str(args.max_out), "--context-tokens", str(args.context_tokens),
        "--model-tier", args.model_tier, "--max-iterations", str(args.max_iterations),
        "--no-snapshot", "--llm-timeout", "600",
    ]


def parse_session_line(text: str) -> dict:
    """Parse the final ``session=... iterations=.. compactions=.. ok=.. reason=..`` line."""
    info = {"session": "", "iterations": 0, "compactions": 0, "ok": False, "reason": ""}
    for line in text.splitlines():
        if not line.startswith("session="):
            continue
        m = re.search(r"session=(\S+)", line)
        if m:
            info["session"] = m.group(1)
        for key, pat in (("iterations", r"iterations=(\d+)"), ("compactions", r"compactions=(\d+)"),
                         ("ok", r"ok=(True|False)"), ("reason", r"reason=(.*)$")):
            m = re.search(pat, line)
            if not m:
                continue
            if key == "ok":
                info[key] = m.group(1) == "True"
            elif key == "iterations" or key == "compactions":
                info[key] = int(m.group(1))
            else:
                info[key] = m.group(1).strip()
    return info


def run_until(proc_args, timeout_s: float, env: dict):
    """Run a process up to timeout; kill the whole group on expiry.

    Returns (killed, wall_seconds, stdout, stderr).
    """
    t0 = time.time()
    proc = subprocess.Popen(proc_args, cwd=str(ROOT), env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, start_new_session=True)
    try:
        out, err = proc.communicate(timeout=timeout_s)
        return False, time.time() - t0, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        out, err = proc.communicate(timeout=30)
        return True, time.time() - t0, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def usage_total(home: Path) -> dict:
    total = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
    up = home / "usage.jsonl"
    if up.exists():
        for line in up.read_text(encoding="utf-8").splitlines():
            try:
                u = json.loads(line)
            except ValueError:
                continue
            if isinstance(u, dict):
                for k in total:
                    total[k] += int(u.get(k) or 0)
    return total


def tool_calls(home: Path) -> dict:
    tools = {}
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
    return tools


def est_cost(usage: dict, prices) -> float:
    pin, pcr, pout = prices
    return round(usage["input_tokens"] / 1e6 * pin
                 + usage["cache_read_input_tokens"] / 1e6 * pcr
                 + usage["output_tokens"] / 1e6 * pout, 4)


def latest_session(home: Path):
    sessions = sorted((home / "sessions").glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
    return sessions[-1] if sessions else None


def run_phase_a(args, key: str, task, env: dict, records: list) -> None:
    print("=== Phase A: live compaction (--context-tokens %d) ===" % args.context_tokens, flush=True)
    for seed in args.seeds:
        wd = prepare_workspace(task)
        home = args.home_base / ("compaction-%s-s%d-%d" % (task.id, seed, int(time.time() * 1000)))
        home.mkdir(parents=True)
        argv = agora_argv(task, wd, home, key, args)
        killed, wall, out, err = run_until(argv, task.timeout_s, env)
        info = parse_session_line(out + "\n" + err)
        usage = usage_total(home)
        oracle = run_oracle(task, wd)
        records.append({
            "phase": "compaction", "task": task.id, "seed": seed, "arm": "agora",
            "context_tokens": args.context_tokens, "oracle_ok": bool(oracle.get("ok")),
            "clean_finish": not killed, "compactions": info["compactions"],
            "iterations": info["iterations"], "wall_s": round(wall, 1), "timed_out": killed,
            "reason": info["reason"], "usage_sum": usage,
            "est_cost_cny": est_cost(usage, args.prices), "tools": tool_calls(home),
            "workdir": str(wd),
        })
        print("[%s s%d] compactions=%d oracle=%s wall=%.1fs ok=%s" % (
            task.id, seed, info["compactions"], oracle.get("ok"), wall, info["ok"]), flush=True)


def run_phase_b(args, key: str, task, env: dict, records: list) -> None:
    print("=== Phase B: cross-session recovery (kill after %ds, then --resume) ===" % args.kill_after, flush=True)
    for seed in args.seeds:
        wd = prepare_workspace(task)
        home = args.home_base / ("recovery-%s-s%d-%d" % (task.id, seed, int(time.time() * 1000)))
        home.mkdir(parents=True)
        argv = agora_argv(task, wd, home, key, args)
        killed, wall1, out1, err1 = run_until(argv, args.kill_after, env)
        seg1_usage = usage_total(home)
        if not killed:
            records.append({
                "phase": "recovery", "task": task.id, "seed": seed, "arm": "agora",
                "interrupted": False, "interrupted_at_s": round(wall1, 1), "oracle_ok": None,
                "note": "finished before kill point; skip resume", "wall_s": round(wall1, 1),
                "est_cost_cny": est_cost(seg1_usage, args.prices), "workdir": str(wd),
            })
            print("[%s s%d] finished before kill (%.1fs); no resume needed" % (task.id, seed, wall1), flush=True)
            continue
        session_file = latest_session(home)
        if session_file is None:
            records.append({"phase": "recovery", "task": task.id, "seed": seed, "arm": "agora",
                            "interrupted": True, "interrupted_at_s": round(wall1, 1), "oracle_ok": False,
                            "note": "no session file after kill",
                            "est_cost_cny": est_cost(seg1_usage, args.prices), "workdir": str(wd)})
            continue
        resume_argv = agora_argv(task, wd, home, key, args) + ["--resume", str(session_file)]
        killed2, wall2, out2, err2 = run_until(resume_argv, task.timeout_s, env)
        info = parse_session_line(out2 + "\n" + err2)
        usage2 = usage_total(home)
        resume_usage = {k: usage2[k] - seg1_usage[k] for k in usage2}
        oracle = run_oracle(task, wd)
        records.append({
            "phase": "recovery", "task": task.id, "seed": seed, "arm": "agora",
            "interrupted": True, "interrupted_at_s": round(wall1, 1),
            "resume_wall_s": round(wall2, 1), "total_wall_s": round(wall1 + wall2, 1),
            "resume_timed_out": killed2, "oracle_ok": bool(oracle.get("ok")),
            "clean_finish": not killed2, "compactions": info["compactions"],
            "iterations": info["iterations"], "reason": info["reason"],
            "usage_sum": usage2, "resume_usage": resume_usage,
            "est_cost_cny": est_cost(usage2, args.prices), "session": session_file.name,
            "workdir": str(wd),
        })
        print("[%s s%d] killed@%.0fs -> resume %.1fs oracle=%s ok=%s" % (
            task.id, seed, wall1, wall2, oracle.get("ok"), info["ok"]), flush=True)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True)
    ap.add_argument("--task", default="k20_multi_api_project")
    ap.add_argument("--domain", default="")
    ap.add_argument("--seeds", default="1,2,3")
    ap.add_argument("--home-base", default="/tmp/agora-compaction-homes")
    ap.add_argument("--model", default="sensenova-6.9-flash")
    ap.add_argument("--base-url", default="https://token.sensenova.cn")
    ap.add_argument("--protocol", default="anthropic")
    ap.add_argument("--think-budget", type=int, default=8000)
    ap.add_argument("--max-out", type=int, default=16384)
    ap.add_argument("--context-tokens", type=int, default=12000,
                    help="tight context budget to force mid-task compaction (Phase A)")
    ap.add_argument("--max-iterations", type=int, default=60)
    ap.add_argument("--model-tier", default="auto")
    ap.add_argument("--kill-after", type=float, default=45.0,
                    help="seconds before killing the first segment in Phase B")
    ap.add_argument("--prices", default="1,0.1,4")
    ap.add_argument("--phase", default="a,b", help="phases to run: a, b or a,b")
    args = ap.parse_args()
    args.prices = [float(x) for x in args.prices.split(",")]
    args.seeds = [int(s) for s in args.seeds.split(",")]
    args.home_base = Path(args.home_base)
    args.home_base.mkdir(parents=True, exist_ok=True)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    key = os.environ.get("AGORA_LLM_API_KEY") or ""
    if not key:
        print("export AGORA_LLM_API_KEY first", file=sys.stderr)
        return 2

    matches = load_tasks(args.domain, args.task)
    if not matches:
        print("task not found: %s" % args.task, file=sys.stderr)
        return 2
    task = matches[0]
    env = dict(os.environ)

    records: list = []
    phases = [p.strip().lower() for p in args.phase.split(",") if p.strip()]
    if "a" in phases:
        run_phase_a(args, key, task, env, records)
    if "b" in phases:
        run_phase_b(args, key, task, env, records)

    (out_dir / "records.json").write_text(json.dumps(records, indent=2, ensure_ascii=False))
    print("wrote", out_dir / "records.json", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
