#!/usr/bin/env python3
"""Harness overhead benchmark: the numbers behind Agora's "light harness" claim.

The initial design bets on a minimal harness — small fixed prompt, zero third-party
dependencies, fast startup — plus an on-the-fly forge -> selftest -> regression ->
skill pipeline, tier-based tool mounting and endpoint-agnostic model access. This
script measures those invariants directly, offline (no model call, no network):

  footprint   fixed tokens per turn (system + tool schemas) for every tier and domain
  registry    ToolRegistry lookup cost, warm vs cold (disk re-read isolation)
  cycle       one capitalization cycle with a small forged-tool regression suite
  startup     cold interpreter import of the CLI entry point
  ollama      local model autodetect latency when the server is reachable (skipped otherwise)

Example:
    python3 benchmarks/harness_perf.py --out benchmarks/results/harness-perf
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TIERS = ("strong", "medium", "weak")
DOMAINS = ("", "backend", "blender", "game")
CSV_TASKS = (
    "统计 %s 各地区销售额",
    "统计 %s 日志里的 ERROR",
    "统计 %s 的词数",
    "计算 %s 的 sha256 哈希",
)


def tokens_of(text: str) -> int:
    return (len(text) + 3) // 4


def measure_footprint() -> List[Dict[str, Any]]:
    from agora.core.domains import domain_prompt
    from agora.core.kernel import SYSTEM_PROMPT, Kernel, KernelConfig

    rows = []
    wd = Path(tempfile.mkdtemp(prefix="agora-perf-ws-"))
    for tier in TIERS:
        for domain in DOMAINS:
            system = SYSTEM_PROMPT + (("\n\n" + domain_prompt(domain)) if domain else "")
            cfg = KernelConfig(system=system, model="sensenova-6.9-flash", model_tier=tier, domain=domain, working_dir=str(wd))
            kernel = Kernel(agent=None, config=cfg)
            schemas = json.dumps(kernel.schemas, ensure_ascii=False)
            rows.append({
                "tier": tier,
                "domain": domain or "default",
                "tools": len(kernel.tools),
                "deferred": len(kernel._deferred),
                "system_tokens": tokens_of(kernel.system),
                "schema_tokens": tokens_of(schemas),
                "fixed_tokens": tokens_of(kernel.system) + tokens_of(schemas),
            })
    return rows


def measure_registry(iterations: int = 200) -> Dict[str, Any]:
    from agora.core.agent import Agent

    home = Path(tempfile.mkdtemp(prefix="agora-perf-reg-"))
    agent = Agent(home, name="perf", community_home=Path(tempfile.mkdtemp(prefix="agora-perf-shared-")))
    csv_path = ROOT / "demo" / "sales.csv"
    for template in CSV_TASKS:
        agent.run_task(template % csv_path)

    registry = agent.tools
    started = time.perf_counter()
    for _ in range(iterations):
        registry.capability_map()
    warm_ms = (time.perf_counter() - started) * 1000 / iterations

    started = time.perf_counter()
    for _ in range(iterations):
        registry._versions.clear()
        registry._names = None
        registry.capability_map()
    cold_ms = (time.perf_counter() - started) * 1000 / iterations

    return {
        "tools": len(registry.names()),
        "capability_map_warm_ms": round(warm_ms, 3),
        "capability_map_cold_ms": round(cold_ms, 3),
        "speedup": round(cold_ms / warm_ms, 1) if warm_ms else None,
    }


def measure_cycle(rounds: int = 5) -> Dict[str, Any]:
    from agora.core.agent import Agent

    home = Path(tempfile.mkdtemp(prefix="agora-perf-cycle-"))
    agent = Agent(home, name="perf", community_home=Path(tempfile.mkdtemp(prefix="agora-perf-shared-")))
    csv_path = ROOT / "demo" / "sales.csv"
    for template in CSV_TASKS:
        agent.run_task(template % csv_path)
    agent.cycle()
    samples = []
    for _ in range(rounds):
        started = time.perf_counter()
        agent.cycle()
        samples.append((time.perf_counter() - started) * 1000)
    samples.sort()
    return {
        "cases": len(agent.suite.cases()),
        "cycle_ms": round(samples[len(samples) // 2], 1),
        "rounds": rounds,
    }


def measure_startup(runs: int = 3) -> Dict[str, Any]:
    samples = []
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    for _ in range(runs):
        started = time.perf_counter()
        subprocess.run([sys.executable, "-c", "import agora.cli"], cwd=str(ROOT), env=env, check=True, capture_output=True, timeout=60)
        samples.append((time.perf_counter() - started) * 1000)
    samples.sort()
    return {"import_cli_ms": round(samples[len(samples) // 2], 1), "runs": runs}


def measure_ollama() -> Dict[str, Any]:
    from agora.core import models

    models._OLLAMA_MODEL_CACHE = None
    started = time.perf_counter()
    picked = models.detect_ollama_model()
    elapsed = (time.perf_counter() - started) * 1000
    return {"reachable": bool(picked), "model": picked or None, "detect_ms": round(elapsed, 1) if picked else None}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="benchmarks/results/harness-perf")
    parser.add_argument("--iterations", type=int, default=200)
    args = parser.parse_args()

    report: Dict[str, Any] = {
        "schema": "agora-harness-perf-v1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "python": sys.version.split()[0],
        "footprint": measure_footprint(),
        "registry": measure_registry(args.iterations),
        "cycle": measure_cycle(),
        "startup": measure_startup(),
        "ollama": measure_ollama(),
    }

    print("%-8s %-8s %5s %7s %8s %8s %8s" % ("tier", "domain", "tools", "defer", "sys_tok", "sch_tok", "total"))
    for row in report["footprint"]:
        print("%-8s %-8s %5d %7d %8d %8d %8d" % (
            row["tier"], row["domain"], row["tools"], row["deferred"],
            row["system_tokens"], row["schema_tokens"], row["fixed_tokens"],
        ))
    reg = report["registry"]
    print("registry: %d tools, capability_map cold %.3f ms -> warm %.3f ms (%.1fx)"
          % (reg["tools"], reg["capability_map_cold_ms"], reg["capability_map_warm_ms"], reg["speedup"]))
    cyc = report["cycle"]
    print("cycle: %d cases, %.1f ms/round" % (cyc["cases"], cyc["cycle_ms"]))
    print("startup: import agora.cli %.1f ms (median of %d)" % (report["startup"]["import_cli_ms"], report["startup"]["runs"]))
    ol = report["ollama"]
    print("ollama: %s" % (("%s in %.1f ms" % (ol["model"], ol["detect_ms"])) if ol["reachable"] else "not reachable (skipped)"))

    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "perf.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("wrote %s" % (out_dir / "perf.json"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
