#!/usr/bin/env python3
"""Summarize paired A/B result JSONs into Markdown tables (stdlib only).

Usage:
    python3 benchmarks/summarize_results.py benchmarks/results/2026-12-30-baseline
    python3 benchmarks/summarize_results.py benchmarks/results/2026-12-30-tier-profile --prices 1,0.1,4
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys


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


def collect(res_dir):
    rows = []
    for path in sorted(glob.glob(os.path.join(res_dir, "*.json"))):
        name = os.path.basename(path)
        if name == "run_metadata.json":
            continue
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict) or "agora" not in data or "claude" not in data:
            continue
        rows.append((data.get("agora", {}).get("task") or name[:-5], data))
    return rows


def render(res_dir, prices=None):
    rows = collect(res_dir)
    out = []
    out.append("| Task | Arm | Oracle pass | Clean finish | Wall (s) | Turns/iters | Tool calls | Input / Cache-read / Output tokens | Stop reason |")
    out.append("|---|---|---|---|---|---:|---:|---|---|")
    agg = {
        "agora": {"oracle": 0, "clean": 0, "wall": 0.0, "tools": 0, "in": 0, "cache": 0, "out": 0, "cost": 0.0, "cost_n": 0},
        "claude": {"oracle": 0, "clean": 0, "wall": 0.0, "tools": 0, "in": 0, "cache": 0, "out": 0, "cost": 0.0, "cost_n": 0},
    }
    for tid, data in rows:
        for arm_name in ("agora", "claude"):
            a = data[arm_name]
            oracle_ok = bool((a.get("oracle") or {}).get("ok"))
            clean = _agora_clean(a) if arm_name == "agora" else _claude_clean(a)
            iters = a.get("iterations", a.get("num_turns"))
            tools = a.get("n_tool_calls")
            if tools is None:
                tools = sum((a.get("tools") or {}).values())
            wall = a.get("wall_s")
            tok = _tokens(a)
            reason = a.get("reason") or a.get("subtype") or ("timed_out" if a.get("timed_out") else "")
            cost = _cost(a, prices)
            cost_str = (" (¥%.4f)" % cost) if cost is not None else ""
            out.append("| %s | %s | %s | %s | %s | %s | %s | %s%s | %s |" % (
                tid if arm_name == "agora" else "",
                "Agora" if arm_name == "agora" else "Claude Code",
                "PASS" if oracle_ok else "FAIL",
                "yes" if clean else "no",
                wall, iters, tools, _tok_str(tok), cost_str,
                str(reason).replace("|", "/").replace("\n", " ")[:80],
            ))
            g = agg[arm_name]
            g["oracle"] += 1 if oracle_ok else 0
            g["clean"] += 1 if clean else 0
            g["wall"] += float(wall or 0)
            g["tools"] += int(tools or 0)
            if tok[0] is not None or tok[2] is not None:
                g["in"] += tok[0] or 0
                g["cache"] += tok[1] or 0
                g["out"] += tok[2] or 0
            if cost is not None:
                g["cost"] += cost
                g["cost_n"] += 1
    out.append("")
    out.append("Summary over %d paired tasks:" % len(rows))
    for arm_name, label in (("agora", "Agora"), ("claude", "Claude Code")):
        g = agg[arm_name]
        tok_note = "%d input + %d cache-read + %d output tokens" % (g["in"], g["cache"], g["out"])
        cost_note = (", ¥%.4f at specified prices (%d tasks with usage)" % (g["cost"], g["cost_n"])) if prices else ""
        out.append("- **%s**: oracle pass %d/%d, clean finish %d/%d, total wall %.1fs, tool calls %d, tokens %s%s" % (
            label, g["oracle"], len(rows), g["clean"], len(rows), g["wall"], g["tools"], tok_note, cost_note))
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("results_dir")
    ap.add_argument("--prices", default="", help="CNY per 1M tokens as input,cache_read,output (e.g. 1,0.1,4)")
    args = ap.parse_args()
    prices = None
    if args.prices:
        parts = [float(x) for x in args.prices.split(",")]
        if len(parts) != 3:
            raise SystemExit("--prices expects input,cache_read,output")
        prices = tuple(parts)
    print(render(args.results_dir, prices))


if __name__ == "__main__":
    main()
