#!/usr/bin/env python3
"""Live vision feedback benchmark (issue #7).

Question: when the model can *see* a rendered image (``ViewImage`` attaches
the PNG to the next request) instead of only reading text statistics
(``ImageStats``), does it solve a visual matching task more reliably, faster
and cheaper?

Task (``benchmarks/vision_live/``): a Blender script renders four emission
blocks to ``out/render.png``; ``reference.png`` is the target. The starter
script renders a different layout (wrong colours, a moved block, a missing
block). The prompt never describes the target layout: the only way to know
what to build is to inspect the image. The hidden oracle re-runs ``build.py``
itself (so the PNG cannot be copied), decodes the fresh render and requires
>= 97% of probe pixels to fall in the same colour class as the reference,
with each of the four block centres correct.

Arms (same model, budget, workspace, prompt):
    on  : ``--vision on``  (ViewImage available)
    off : ``--vision off`` (text-only; ImageStats stays available)

Run e.g.::

    export AGORA_LLM_API_KEY=...
    python3 benchmarks/vision_live.py --out benchmarks/results/2027-01-02-vision-live --seeds 1,2,3
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "benchmarks"))

from ab_compare import parse_seeds  # noqa: E402
from learning_transfer import parse_run_output, publish_safe  # noqa: E402

TASK_DIR = ROOT / "benchmarks" / "vision_live"
ORACLE = TASK_DIR / "oracle.py"
ARMS = ("on", "off")


def load_task() -> Dict[str, Any]:
    return json.loads((TASK_DIR / "task.json").read_text(encoding="utf-8"))


def collect_session_stats(home: Path) -> Dict[str, Any]:
    """Count tool calls and attached images from the session log."""
    counts: Dict[str, int] = {}
    attached = 0
    files = sorted((Path(home) / "sessions").glob("*.jsonl")) if (Path(home) / "sessions").is_dir() else []
    for path in files:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            msg = rec.get("message") or {}
            if msg.get("role") == "assistant":
                for call in msg.get("tool_calls") or []:
                    name = str((call.get("function") or {}).get("name") or "")
                    if name:
                        counts[name] = counts.get(name, 0) + 1
            elif msg.get("role") == "tool":
                if str(msg.get("content") or "").startswith("Image attached:"):
                    attached += 1
    return {"tool_counts": counts, "images_attached": attached}


def run_oracle(workspace: Path, reference: Path, timeout: float = 420.0) -> Dict[str, Any]:
    argv = [sys.executable, str(ORACLE), "--workspace", str(workspace), "--reference", str(reference)]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False, "detail": "oracle timed out"}
    for line in (proc.stdout or "").splitlines():
        if line.startswith("ORACLE_RESULT "):
            try:
                return json.loads(line[len("ORACLE_RESULT "):])
            except ValueError:
                break
    return {"ok": False, "detail": ((proc.stderr or "") + (proc.stdout or ""))[-300:]}


def _call_agora(
    args: argparse.Namespace, task: Dict[str, Any], workspace: Path, home: Path, arm: str, key: str
) -> Dict[str, Any]:
    env = dict(os.environ)
    env["AGORA_LLM_API_KEY"] = key
    argv = [
        sys.executable,
        "-m",
        "agora.cli",
        "--home",
        str(home),
        "code",
        task["prompt"],
        "--cwd",
        str(workspace),
        "--domain",
        "blender",
        "--vision",
        arm,
        "--model",
        args.model,
        "--base-url",
        args.base_url,
        "--protocol",
        args.protocol,
        "--think-budget",
        str(args.think_budget),
        "--max-tokens",
        str(args.max_out),
        "--context-tokens",
        str(args.context_tokens),
        "--model-tier",
        args.model_tier,
        "--max-iterations",
        str(args.max_iterations),
        "--temperature",
        str(args.temperature),
        "--prices",
        args.prices,
        "--no-snapshot",
        "--llm-timeout",
        str(args.llm_timeout),
    ]
    started = time.time()
    proc = subprocess.Popen(argv, cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    timed_out = False
    timeout = float(args.run_timeout or 0) or float(task.get("timeout_s") or 600)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            os.killpg(proc.pid, 9)
        except OSError:
            pass
        out, err = proc.communicate(timeout=30)
    return {
        "returncode": proc.returncode,
        "timed_out": timed_out,
        "wall_s": round(time.time() - started, 1),
        "stdout": out.decode("utf-8", "replace"),
        "stderr": err.decode("utf-8", "replace")[-800:],
    }


def run_single(args: argparse.Namespace, task: Dict[str, Any], seed: int, arm: str, key: str, home_base: Path) -> Dict[str, Any]:
    stamp = int(time.time() * 1000)
    workspace = Path(tempfile.mkdtemp(prefix="agora-vision-ws-", dir=str(home_base)))
    home = Path(home_base) / ("vision-s%d-%s-%d" % (seed, arm, stamp))
    shutil.copytree(TASK_DIR / "seed", workspace, dirs_exist_ok=True)
    home.mkdir(parents=True, exist_ok=True)
    record: Dict[str, Any] = {"task": task["id"], "seed": int(seed), "arm": arm, "timed_out": False, "error": ""}
    try:
        raw = _call_agora(args, task, workspace, home, arm, key)
        oracle = run_oracle(workspace, TASK_DIR / "seed" / "reference.png")
        parsed = parse_run_output(raw.get("stdout") or "")
        session = collect_session_stats(home)
        record.update(
            {
                "oracle_ok": bool(oracle.get("ok")),
                "oracle_detail": str(oracle.get("checks") or oracle.get("detail") or "")[:400],
                "agent_ok": bool(parsed["ok_flag"]) and raw.get("returncode") == 0,
                "timed_out": bool(raw.get("timed_out")),
                "returncode": raw.get("returncode"),
                "wall_s": float(raw.get("wall_s") or 0.0),
                "iterations": int(parsed["iterations"]),
                "tool_calls": int(parsed["tool_calls"]),
                "reason": parsed["reason"],
                "usage": parsed["usage"],
                "est_cost_cny": parsed["est_cost_cny"],
                "tool_counts": session["tool_counts"],
                "images_attached": session["images_attached"],
                "stderr_tail": str(raw.get("stderr") or "")[-300:],
            }
        )
    except Exception as exc:  # harness bug: record it, never crash the suite
        record.update({"oracle_ok": False, "agent_ok": False, "error": "%s: %s" % (type(exc).__name__, exc)})
    finally:
        if not args.keep_workdirs:
            shutil.rmtree(workspace, ignore_errors=True)
        if not args.keep_homes:
            shutil.rmtree(home, ignore_errors=True)
    return record


def build_jobs(seeds: Sequence[int], arms: Sequence[str], order_seed: int = 0) -> List[Tuple[int, str]]:
    jobs = [(int(s), a) for s in seeds for a in arms]
    random.Random(order_seed).shuffle(jobs)
    return jobs


def _mean(values: Sequence[float]) -> float:
    return round(sum(values) / len(values), 2) if values else 0.0


def summarize_arm(records: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    rs = list(records)
    n = len(rs)
    tools: Dict[str, int] = {}
    for r in rs:
        for name, count in (r.get("tool_counts") or {}).items():
            tools[name] = tools.get(name, 0) + int(count)
    return {
        "runs": n,
        "oracle_pass": sum(1 for r in rs if r.get("oracle_ok")),
        "clean_finish": sum(1 for r in rs if r.get("agent_ok") and not r.get("timed_out")),
        "timed_out": sum(1 for r in rs if r.get("timed_out")),
        "mean_wall_s": _mean([float(r.get("wall_s") or 0) for r in rs]),
        "mean_iterations": _mean([float(r.get("iterations") or 0) for r in rs]),
        "mean_tool_calls": _mean([float(r.get("tool_calls") or 0) for r in rs]),
        "mean_cost_cny": _mean([float(r.get("est_cost_cny") or 0) for r in rs]),
        "total_cost_cny": round(sum(float(r.get("est_cost_cny") or 0) for r in rs), 4),
        "runs_with_image_attached": sum(1 for r in rs if int(r.get("images_attached") or 0) > 0),
        "total_images_attached": sum(int(r.get("images_attached") or 0) for r in rs),
        "tool_totals": dict(sorted(tools.items())),
    }


def summarize_experiment(records: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    arms = {}
    for arm in sorted({r["arm"] for r in records}):
        arms[arm] = summarize_arm([r for r in records if r["arm"] == arm])
    pairs = {}
    by_seed: Dict[int, Dict[str, Dict[str, Any]]] = {}
    for r in records:
        by_seed.setdefault(int(r["seed"]), {})[r["arm"]] = r
    paired = {"both_pass": 0, "only_on": 0, "only_off": 0, "neither": 0}
    for seed, arms_map in sorted(by_seed.items()):
        on = arms_map.get("on")
        off = arms_map.get("off")
        if on is None or off is None:
            continue
        pairs[str(seed)] = {"on": bool(on.get("oracle_ok")), "off": bool(off.get("oracle_ok"))}
        a, b = bool(on.get("oracle_ok")), bool(off.get("oracle_ok"))
        if a and b:
            paired["both_pass"] += 1
        elif a:
            paired["only_on"] += 1
        elif b:
            paired["only_off"] += 1
        else:
            paired["neither"] += 1
    return {"arms": arms, "paired": paired, "pairs": pairs}


def render_markdown(summary: Dict[str, Any], meta: Dict[str, Any]) -> str:
    arms = summary["arms"]
    lines = [
        "# Live vision feedback A/B (issue #7)",
        "",
        "Task: `%s` — make a Blender render match a reference image that is only shown as a PNG." % meta["task"],
        "Model: `%s` (%s protocol, think budget %d, tier %s, temperature %s). Prices CNY/1M input,cache_read,output: %s."
        % (meta["model"], meta["protocol"], meta["think_budget"], meta["model_tier"], meta["temperature"], meta["prices"]),
        "",
        "| Arm | Oracle pass | Clean finish | Mean wall (s) | Mean iters | Mean tools | Images attached | Mean cost (CNY) | Tools used |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for arm in ("on", "off"):
        a = arms.get(arm)
        if not a:
            continue
        tools = ", ".join("%s:%d" % (k, v) for k, v in a["tool_totals"].items())
        lines.append(
            "| vision-%s | %d/%d | %d/%d | %.1f | %.2f | %.2f | %d | %.4f | %s |"
            % (
                arm,
                a["oracle_pass"],
                a["runs"],
                a["clean_finish"],
                a["runs"],
                a["mean_wall_s"],
                a["mean_iterations"],
                a["mean_tool_calls"],
                a["total_images_attached"],
                a["mean_cost_cny"],
                tools,
            )
        )
    p = summary["paired"]
    lines += [
        "",
        "Paired outcomes over identical seeds: both pass %d, only vision-on %d, only vision-off %d, neither %d."
        % (p["both_pass"], p["only_on"], p["only_off"], p["neither"]),
        "",
    ]
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--home-base", default="/tmp/agora-vision-runs")
    ap.add_argument("--model", default="sensenova-6.9-flash")
    ap.add_argument("--base-url", default="https://token.sensenova.cn")
    ap.add_argument("--protocol", default="anthropic", choices=["openai", "anthropic"])
    ap.add_argument("--think-budget", type=int, default=8000)
    ap.add_argument("--context-tokens", type=int, default=200000)
    ap.add_argument("--max-out", type=int, default=16384)
    ap.add_argument("--max-iterations", type=int, default=40)
    ap.add_argument("--model-tier", default="auto")
    ap.add_argument("--temperature", type=float, default=0.15)
    ap.add_argument("--prices", default="1,0.1,4")
    ap.add_argument("--seeds", default="1,2,3")
    ap.add_argument("--arms", default="on,off")
    ap.add_argument("--order-seed", type=int, default=0)
    ap.add_argument("--run-timeout", type=float, default=600.0)
    ap.add_argument("--llm-timeout", type=float, default=120.0)
    ap.add_argument("--resume", action="store_true", help="reuse out/records.json and run only missing (seed, arm) jobs")
    ap.add_argument("--max-runs", type=int, default=0, help="stop after N new runs in this invocation (0 = all)")
    ap.add_argument("--keep-workdirs", action="store_true")
    ap.add_argument("--keep-homes", action="store_true")
    args = ap.parse_args(argv)

    key = os.environ.get("AGORA_LLM_API_KEY") or os.environ.get("ANTHROPIC_API_KEY") or ""
    if not key:
        raise SystemExit("set AGORA_LLM_API_KEY in the environment (do not hardcode keys)")
    seeds = parse_seeds(args.seeds)
    arms = [a.strip() for a in str(args.arms).split(",") if a.strip()]
    for arm in arms:
        if arm not in ARMS:
            raise SystemExit("unknown arm %r (expected %s)" % (arm, ", ".join(ARMS)))
    task = load_task()
    out_dir = Path(args.out)
    Path(args.home_base).mkdir(parents=True, exist_ok=True)

    prior: List[Dict[str, Any]] = []
    if args.resume:
        try:
            prior = list(json.loads((out_dir / "records.json").read_text(encoding="utf-8")).get("records") or [])
        except (OSError, ValueError):
            prior = []
    done = {(int(r["seed"]), str(r["arm"])) for r in prior}
    records: List[Dict[str, Any]] = list(prior)
    ran = 0
    for seed, arm in build_jobs(seeds, arms, args.order_seed):
        if (seed, arm) in done:
            continue
        if args.max_runs and ran >= args.max_runs:
            break
        rec = run_single(args, task, seed, arm, key, Path(args.home_base))
        ran += 1
        records.append(rec)
        print(
            "[V] seed=%d arm=%-3s oracle=%-4s agent=%-4s wall=%6.1fs iters=%2d tools=%2d images=%d cost=%s"
            % (
                seed,
                arm,
                "pass" if rec.get("oracle_ok") else "fail",
                "ok" if rec.get("agent_ok") else "no",
                float(rec.get("wall_s") or 0),
                int(rec.get("iterations") or 0),
                int(rec.get("tool_calls") or 0),
                int(rec.get("images_attached") or 0),
                rec.get("est_cost_cny"),
            ),
            flush=True,
        )
        out_dir.mkdir(parents=True, exist_ok=True)
        meta_now = {"schema": "agora-vision-live-v1", "task": task["id"], "model": args.model}
        (out_dir / "records.json").write_text(
            json.dumps(publish_safe({"config": meta_now, "records": records}), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    summary = summarize_experiment(records)
    meta = {
        "schema": "agora-vision-live-v1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "task": task["id"],
        "model": args.model,
        "base_url": args.base_url,
        "protocol": args.protocol,
        "think_budget": args.think_budget,
        "context_tokens": args.context_tokens,
        "max_out": args.max_out,
        "max_iterations": args.max_iterations,
        "model_tier": args.model_tier,
        "temperature": args.temperature,
        "prices": args.prices,
        "seeds": seeds,
        "arms": arms,
        "order_seed": args.order_seed,
        "residual_asymmetries": [
            "vision-off still has ImageStats (text pixel statistics) and BlenderRender's pixel summary; the arms differ only in ViewImage.",
            "The prompt does not describe the target layout, so the reference PNG is the only source of truth.",
        ],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "records.json").write_text(
        json.dumps(publish_safe({"config": meta, "records": records}), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "summary.json").write_text(
        json.dumps(publish_safe({"config": meta, "summary": summary}), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    md = render_markdown(summary, meta)
    (out_dir / "SUMMARY.md").write_text(md + "\n", encoding="utf-8")
    print(md, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
