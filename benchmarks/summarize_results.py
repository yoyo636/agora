#!/usr/bin/env python3
"""Summarize paired A/B result JSONs into Markdown tables (stdlib only).

Supports both the legacy single-run layout (``{"agora": {...}, "claude": {...}}``)
and the multi-seed layout written by ``ab_compare.py --seeds 1,2,3``
(``{"task": id, "runs": [{"seed": 1, "agora": {...}, "claude": {...}}, ...]}``).

Usage:
    python3 benchmarks/summarize_results.py benchmarks/results/2026-12-30-baseline
    python3 benchmarks/summarize_results.py benchmarks/results/2026-12-30-tier-profile --prices 1,0.1,4
    python3 benchmarks/summarize_results.py benchmarks/results/2027-01-02-multiseed
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import sys


def parse_prices(spec):
    """Parse 'input,cache_read,output' CNY per 1M tokens into a 3-tuple or None."""
    if not spec:
        return None
    if isinstance(spec, (tuple, list)):
        parts = list(spec)
    else:
        parts = [x for x in str(spec).replace(" ", "").split(",") if x]
    if not parts:
        return None
    if len(parts) != 3:
        raise SystemExit("--prices expects input,cache_read,output")
    return tuple(float(x) for x in parts)


def wilson_interval(passes, n, z=1.96):
    """95% Wilson score interval for a binomial proportion (returns bounds in [0, 1])."""
    if n <= 0:
        return (0.0, 0.0)
    p = float(passes) / float(n)
    z2 = z * z
    denom = 1.0 + z2 / n
    centre = (p + z2 / (2.0 * n)) / denom
    half = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * n)) / n) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


ARM_ORDER = ("agora", "claude", "kimi")
ARM_LABELS = {"agora": "Agora", "claude": "Claude Code", "kimi": "Kimi Code"}


def _agora_clean(arm):
    if arm.get("timed_out"):
        return False
    if "ok_flag" in arm:
        return bool(arm.get("ok_flag"))
    if "kernel_ok" in arm:
        return bool(arm.get("kernel_ok"))
    # Baseline runs before kernel_ok was recorded: clean finish iff reason starts with 'model'
    r = str(arm.get("reason") or "")
    return r.startswith("model")


def _claude_clean(arm):
    return (not arm.get("timed_out")) and (not arm.get("is_error")) and (arm.get("subtype") in (None, "success")) and bool(arm.get("result_text_tail") or arm.get("num_turns"))


def _is_clean(arm_name, arm):
    if arm_name == "claude":
        return _claude_clean(arm)
    # agora and kimi both record ok_flag
    return _agora_clean(arm)


def _tokens(arm):
    u = arm.get("usage_sum") or arm.get("usage") or {}
    return (u.get("input_tokens"), u.get("cache_read_input_tokens"), u.get("output_tokens"))


def _tok_str(t):
    i, c, o = t
    if i is None and o is None:
        return "n/a"
    return "%s / %s / %s" % (i or 0, c or 0, o or 0)


def _cost(arm, prices):
    if prices is None:
        return None
    pin, pcache, pout = prices
    u = arm.get("usage_sum") or arm.get("usage") or {}
    it = u.get("input_tokens")
    ot = u.get("output_tokens")
    if it is None and ot is None:
        return None
    ct = u.get("cache_read_input_tokens") or 0
    # Note: Anthropic-style usage reports input_tokens excluding cache_read_input_tokens
    # on Claude Code; some OpenAI-style gateways include cached tokens in input_tokens.
    # We conservatively treat reported input_tokens as billable at full input rate.
    return (it or 0) * pin / 1e6 + ct * pcache / 1e6 + (ot or 0) * pout / 1e6


def _is_task_payload(name, data):
    if name in ("run_metadata.json", "summary.json"):
        return False
    if not isinstance(data, dict):
        return False
    if isinstance(data.get("runs"), list):
        return True
    return "agora" in data or "claude" in data


def collect(res_dir):
    """Legacy helper: list of (task_id, {'agora': ..., 'claude': ...}) for single-run dirs."""
    rows = []
    for path in sorted(glob.glob(os.path.join(res_dir, "*.json"))):
        name = os.path.basename(path)
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if not _is_task_payload(name, data):
            continue
        if isinstance(data.get("runs"), list):
            for run in data["runs"]:
                rows.append((data.get("task") or name[:-5], {"agora": run.get("agora"), "claude": run.get("claude")}))
        else:
            rows.append((data.get("agora", {}).get("task") or name[:-5], data))
    return rows


def collect_runs(res_dir):
    """Return (task_id, [run_dict...]) where each run has 'seed' and arm payloads."""
    tasks = []
    for path in sorted(glob.glob(os.path.join(res_dir, "*.json"))):
        name = os.path.basename(path)
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if not _is_task_payload(name, data):
            continue
        tid = data.get("task") or name[:-5]
        if isinstance(data.get("runs"), list):
            runs = [r for r in data["runs"] if isinstance(r, dict)]
        else:
            runs = [{"seed": 1, "agora": data.get("agora"), "claude": data.get("claude")}]
        for idx, run in enumerate(runs, start=1):
            if run.get("seed") is None:
                run = dict(run)
                run["seed"] = idx
            tasks.append((tid, run))
    return tasks


def _metadata_prices(res_dir):
    meta_path = os.path.join(res_dir, "run_metadata.json")
    if not os.path.exists(meta_path):
        return None
    try:
        with open(meta_path, encoding="utf-8") as fh:
            meta = json.load(fh)
    except ValueError:
        return None
    pr = meta.get("prices_cny_per_1m_tokens")
    if isinstance(pr, dict):
        try:
            return (float(pr["input"]), float(pr["cache_read"]), float(pr["output"]))
        except (KeyError, TypeError, ValueError):
            return None
    return None


def _arm_record(arm_name, a, tid, seed, prices):
    oracle_ok = bool((a.get("oracle") or {}).get("ok"))
    clean = _is_clean(arm_name, a)
    iters = a.get("iterations", a.get("num_turns"))
    tools = a.get("n_tool_calls")
    if tools is None:
        tools = sum((a.get("tools") or {}).values())
    wall = a.get("wall_s")
    tok = _tokens(a)
    reason = a.get("reason") or a.get("subtype") or ("timed_out" if a.get("timed_out") else "")
    cost = _cost(a, prices)
    return {
        "task": tid, "seed": seed, "arm": arm_name,
        "oracle": oracle_ok, "clean": clean, "iters": iters, "tools": tools,
        "wall": wall, "tokens": tok, "reason": reason, "cost": cost,
    }


def summarize(res_dir, prices=None):
    """Aggregate all runs into a JSON-serializable summary dict."""
    if prices is None:
        prices = _metadata_prices(res_dir)
    entries = collect_runs(res_dir)
    arms = {}
    paired = {}
    task_seeds = []
    records = []
    for tid, run in entries:
        seed = run.get("seed", 1)
        task_seeds.append((tid, seed))
        pair = {}
        for arm_name in ARM_ORDER:
            label = ARM_LABELS[arm_name]
            a = run.get(arm_name)
            if not isinstance(a, dict):
                continue
            rec = _arm_record(arm_name, a, tid, seed, prices)
            records.append(rec)
            pair[arm_name] = rec
            g = arms.setdefault(arm_name, {
                "label": label, "n": 0, "oracle": 0, "clean": 0, "wall": 0.0, "tools": 0,
                "input": 0, "cache": 0, "output": 0, "cost": 0.0, "cost_n": 0, "tasks": set(),
            })
            g["n"] += 1
            g["oracle"] += 1 if rec["oracle"] else 0
            g["clean"] += 1 if rec["clean"] else 0
            g["wall"] += float(rec["wall"] or 0)
            g["tools"] += int(rec["tools"] or 0)
            g["tasks"].add(tid)
            ti, tc, to = rec["tokens"]
            if ti is not None or to is not None:
                g["input"] += ti or 0
                g["cache"] += tc or 0
                g["output"] += to or 0
            if rec["cost"] is not None:
                g["cost"] += rec["cost"]
                g["cost_n"] += 1
        present = [x for x in ARM_ORDER if x in pair]
        for i, x in enumerate(present):
            for y in present[i + 1:]:
                pk = "%s_vs_%s" % (x, y)
                pg = paired.setdefault(pk, {
                    "both_pass": 0, ("only_" + x): 0, ("only_" + y): 0, "neither": 0, "n": 0,
                })
                xo, yo = pair[x]["oracle"], pair[y]["oracle"]
                if xo and yo:
                    pg["both_pass"] += 1
                elif xo:
                    pg["only_" + x] += 1
                elif yo:
                    pg["only_" + y] += 1
                else:
                    pg["neither"] += 1
                pg["n"] += 1
    out_arms = {}
    for name in ARM_ORDER:
        g = arms.get(name)
        if not g:
            continue
        lo, hi = wilson_interval(g["oracle"], g["n"])
        cpp = (g["cost"] / g["oracle"]) if (g["cost_n"] and g["oracle"] > 0) else None
        out_arms[name] = {
            "label": g["label"], "runs": g["n"], "tasks": len(g["tasks"]),
            "oracle_pass": g["oracle"], "pass_rate": (g["oracle"] / g["n"]) if g["n"] else 0.0,
            "wilson_95": [round(lo, 4), round(hi, 4)],
            "clean_finish": g["clean"],
            "clean_rate": (g["clean"] / g["n"]) if g["n"] else 0.0,
            "mean_wall_s": round(g["wall"] / g["n"], 1) if g["n"] else 0.0,
            "tool_calls": g["tools"],
            "input_tokens": g["input"], "cache_read_tokens": g["cache"], "output_tokens": g["output"],
            "cost_cny": round(g["cost"], 4), "cost_runs": g["cost_n"],
            "cost_per_passing_task_cny": round(cpp, 4) if cpp is not None else None,
        }
    for rec in records:
        rec["cost"] = round(rec["cost"], 4) if rec["cost"] is not None else None
        rec["tokens"] = list(rec["tokens"])
    return {
        "schema": "agora-ab-summary-v1",
        "runs": len(task_seeds),
        "tasks": sorted({t for t, _ in task_seeds}),
        "prices_cny_per_1m_tokens": list(prices) if prices else None,
        "arms": out_arms,
        "paired": paired,
        "records": records,
    }


def _fmt_pct(x):
    return "%.1f%%" % (100.0 * x)


def _fmt_ci(arm_sum):
    lo, hi = arm_sum["wilson_95"]
    return "%d/%d (%s, 95%% CI %s–%s)" % (
        arm_sum["oracle_pass"], arm_sum["runs"], _fmt_pct(arm_sum["pass_rate"]), _fmt_pct(lo), _fmt_pct(hi))


def _render_legacy(rows, prices):
    out = []
    out.append("| Task | Arm | Oracle pass | Clean finish | Wall (s) | Turns/iters | Tool calls | Input / Cache-read / Output tokens | Stop reason |")
    out.append("|---|---|---|---|---|---:|---:|---|---|")
    agg = {name: {"oracle": 0, "clean": 0, "wall": 0.0, "tools": 0, "in": 0, "cache": 0, "out": 0, "cost": 0.0, "cost_n": 0} for name in ARM_ORDER}
    seen_arms = [name for name in ARM_ORDER if any(isinstance(data.get(name), dict) for _, data in rows)]
    for tid, data in rows:
        first_arm = None
        for arm_name in ARM_ORDER:
            a = data.get(arm_name)
            if not isinstance(a, dict):
                continue
            rec = _arm_record(arm_name, a, tid, 1, prices)
            cost_str = (" (¥%.4f)" % rec["cost"]) if rec["cost"] is not None else ""
            out.append("| %s | %s | %s | %s | %s | %s | %s | %s%s | %s |" % (
                tid if first_arm is None else "",
                ARM_LABELS[arm_name],
                "PASS" if rec["oracle"] else "FAIL",
                "yes" if rec["clean"] else "no",
                rec["wall"], rec["iters"], rec["tools"], _tok_str(rec["tokens"]), cost_str,
                str(rec["reason"]).replace("|", "/").replace("\n", " ")[:80],
            ))
            first_arm = arm_name
            g = agg[arm_name]
            g["oracle"] += 1 if rec["oracle"] else 0
            g["clean"] += 1 if rec["clean"] else 0
            g["wall"] += float(rec["wall"] or 0)
            g["tools"] += int(rec["tools"] or 0)
            ti, tc, to = rec["tokens"]
            if ti is not None or to is not None:
                g["in"] += ti or 0
                g["cache"] += tc or 0
                g["out"] += to or 0
            if rec["cost"] is not None:
                g["cost"] += rec["cost"]
                g["cost_n"] += 1
    out.append("")
    out.append("Summary over %d paired tasks:" % len(rows))
    for arm_name in seen_arms:
        label = ARM_LABELS[arm_name]
        g = agg[arm_name]
        tok_note = "%d input + %d cache-read + %d output tokens" % (g["in"], g["cache"], g["out"])
        cost_note = (", ¥%.4f at specified prices (%d tasks with usage)" % (g["cost"], g["cost_n"])) if prices else ""
        out.append("- **%s**: oracle pass %d/%d, clean finish %d/%d, total wall %.1fs, tool calls %d, tokens %s%s" % (
            label, g["oracle"], len(rows), g["clean"], len(rows), g["wall"], g["tools"], tok_note, cost_note))
    return "\n".join(out)


def _render_multiseed(summary):
    out = []
    recs = summary["records"]
    out.append("| Task | Seed | Arm | Oracle pass | Clean finish | Wall (s) | Turns/iters | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Stop reason |")
    out.append("|---|---|---:|---|---|---:|---:|---:|---|---:|---|")
    for rec in recs:
        cost_str = ("%.4f" % rec["cost"]) if rec["cost"] is not None else "n/a"
        out.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |" % (
            rec["task"], rec["seed"], ARM_LABELS.get(rec["arm"], rec["arm"]),
            "PASS" if rec["oracle"] else "FAIL", "yes" if rec["clean"] else "no",
            rec["wall"], rec["iters"], rec["tools"], _tok_str(rec["tokens"]), cost_str,
            str(rec["reason"]).replace("|", "/").replace("\n", " ")[:60],
        ))
    out.append("")
    out.append("## Aggregate over %d runs (%d tasks)" % (summary["runs"], len(summary["tasks"])))
    out.append("")
    out.append("| Arm | Runs | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Tool calls | Input / Cache-read / Output tokens | Est. cost (CNY) | Cost per passing task (CNY) |")
    out.append("|---|---:|---|---:|---:|---:|---|---:|---:|")
    for arm_name in ARM_ORDER:
        s = summary["arms"].get(arm_name)
        if not s:
            continue
        cpp = ("%.4f" % s["cost_per_passing_task_cny"]) if s["cost_per_passing_task_cny"] is not None else "n/a"
        out.append("| %s | %d | %s | %d/%d (%s) | %.1f | %d | %d / %d / %d | %s | %s |" % (
            s["label"], s["runs"], _fmt_ci(s), s["clean_finish"], s["runs"], _fmt_pct(s["clean_rate"]),
            s["mean_wall_s"], s["tool_calls"], s["input_tokens"], s["cache_read_tokens"], s["output_tokens"],
            ("%.4f" % s["cost_cny"]) if s["cost_runs"] else "n/a", cpp,
        ))
    paired = summary.get("paired") or {}
    for pk in sorted(paired):
        pg = paired[pk]
        if not pg.get("n"):
            continue
        x, y = pk.split("_vs_", 1)
        out.append("")
        out.append("Paired outcomes %s vs %s over %d same-seed pairs: both pass %d, only %s %d, only %s %d, neither %d." % (
            ARM_LABELS.get(x, x), ARM_LABELS.get(y, y), pg["n"], pg["both_pass"],
            ARM_LABELS.get(x, x), pg.get("only_" + x, 0), ARM_LABELS.get(y, y), pg.get("only_" + y, 0), pg["neither"]))
    if summary.get("prices_cny_per_1m_tokens"):
        pr = summary["prices_cny_per_1m_tokens"]
        out.append("")
        out.append("Cost model: input %.4g / cache-read %.4g / output %.4g CNY per 1M tokens (from result metadata)." % tuple(pr))
    return "\n".join(out)


def render(res_dir, prices=None):
    if prices is None:
        prices = _metadata_prices(res_dir)
    entries = collect_runs(res_dir)
    # Legacy layout when every task has exactly one run without an explicit seed field.
    has_explicit_seed = False
    for path in sorted(glob.glob(os.path.join(res_dir, "*.json"))):
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except ValueError:
            continue
        if _is_task_payload(os.path.basename(path), data) and isinstance(data.get("runs"), list):
            if any(isinstance(r, dict) and r.get("seed") is not None for r in data["runs"]):
                has_explicit_seed = True
            if len(data.get("runs") or []) > 1:
                has_explicit_seed = True
    if not has_explicit_seed:
        rows = []
        for path in sorted(glob.glob(os.path.join(res_dir, "*.json"))):
            name = os.path.basename(path)
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            if not _is_task_payload(name, data):
                continue
            rows.append((data.get("agora", {}).get("task") or name[:-5], data))
        return _render_legacy(rows, prices)
    return _render_multiseed(summarize(res_dir, prices))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("results_dir")
    ap.add_argument("--prices", default="", help="CNY per 1M tokens as input,cache_read,output (e.g. 1,0.1,4); defaults to run_metadata.json")
    ap.add_argument("--json-out", default="", help="also write the machine-readable summary to this path")
    ap.add_argument("--format", choices=["markdown", "json"], default="markdown")
    args = ap.parse_args()
    prices = parse_prices(args.prices) if args.prices else None
    if args.format == "json":
        summary = summarize(args.results_dir, prices)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        if args.json_out:
            with open(args.json_out, "w", encoding="utf-8") as fh:
                json.dump(summary, fh, ensure_ascii=False, indent=2)
        return
    if args.json_out:
        summary = summarize(args.results_dir, prices)
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, ensure_ascii=False, indent=2)
    print(render(args.results_dir, prices))


if __name__ == "__main__":
    main()
