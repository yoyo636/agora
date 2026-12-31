#!/usr/bin/env python3
"""Cross-session learning transfer A/B (issue #8).

Question: does lesson mining / gilding from task subset A actually help on
**held-out** tasks of the same kind?

Design (matches the issue):

* Phase M (mining): run the mining tasks against ONE persistent ``AGORA_HOME``
  with the real ``agora code`` CLI, so its trace/skills accumulate mined
  procedure lessons and gilded skills.
* Phase E (evaluation): held-out tasks x seeds x 2 arms, each run isolated:
    - ``control``   : fresh empty ``AGORA_HOME``
    - ``treatment`` : fresh ``AGORA_HOME`` carrying ONLY the mined procedure
      skills copied from the mining home
  Same model, thinking budget, temperature, max iterations and prices.
  Job order is shuffled from ``--order-seed`` and arm order alternates.

Recorded per run: hidden-oracle pass, clean finish, wall seconds, iterations,
tool calls, input/cache-read/output tokens, estimated cost, injected lesson
names, and how many times a failure signature that a lesson warns about still
occurred in that run (``lesson_trigger_hits``).

Run e.g.::

    python3 benchmarks/learning_transfer.py --out benchmarks/results/learning-ab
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
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "training"))
sys.path.insert(0, str(ROOT / "benchmarks"))

import harness  # noqa: E402
import summarize_results  # noqa: E402
from ab_compare import parse_seeds, sanitize  # noqa: E402

_LOCAL_PATH_RE = re.compile(r"(?:/private)?/var/folders/\S+|/tmp/\S+|/Users/[^/\s]+")
_LESSON_EXCERPT_RE = re.compile(
    r"\(for example .*?(?:\)\.\s*)?Do not retry the same arguments on a guess\.", re.S
)


def publish_safe(obj: Any) -> Any:
    """sanitize() plus scrubbing local absolute paths (usernames) before persisting."""
    clean = sanitize(obj)
    if isinstance(clean, dict):
        return {k: publish_safe(v) for k, v in clean.items()}
    if isinstance(clean, list):
        return [publish_safe(x) for x in clean]
    if isinstance(clean, str):
        return _LOCAL_PATH_RE.sub("<local-path>", clean)
    return clean


def redact_lesson_body(body: str) -> str:
    """Remove the concrete error excerpt the miner embeds in a lesson body.

    That excerpt is raw tool output and can quote directory listings, local
    paths or the machine's username, so it must not be published in results.
    """
    cleaned = _LESSON_EXCERPT_RE.sub(
        "(for example <excerpt omitted: it may quote local paths and usernames>). "
        "Do not retry the same arguments on a guess.",
        str(body or ""),
    )
    return publish_safe(cleaned)


ARMS = ("control", "treatment")
ARM_LABELS = {"control": "Control (fresh home)", "treatment": "Treatment (mined lessons)"}

MINE_TASKS_DEFAULT = ("k01_idempotent_charges", "b01_crate_export", "g01_player_controller")
# Follow-up selection (#8): held-out tasks from the same task classes that are
# harder than the first evaluation set, where the model is likelier not to sit
# at ceiling (backend/http-service, blender/build-script, game/godot-project).
EVAL_TASKS_DEFAULT = ("k18_job_lease_queue", "b14_turntable", "g12_checkpoint_respawn")

_SESSION_RE = re.compile(
    r"^session=(\S+) iterations=(\d+) tool_calls=(\d+) compactions=(\d+) ok=(True|False) reason=(.*)$",
    re.M,
)
_USAGE_RE = re.compile(r"^usage: input=([\d,]+) cache_read=([\d,]+) output=([\d,]+)(?:  est_cost=¥([\d.]+))?$", re.M)


# ---------------------------------------------------------------------------
# Pure helpers (also covered by tests/test_learning_transfer.py)
# ---------------------------------------------------------------------------
def parse_run_output(stdout: str) -> Dict[str, Any]:
    """Parse the kernel summary + usage lines printed by ``agora code``."""
    info: Dict[str, Any] = {
        "session_id": "",
        "iterations": 0,
        "tool_calls": 0,
        "compactions": 0,
        "ok_flag": False,
        "reason": "",
        "usage": {"input_tokens": 0, "cache_read_input_tokens": 0, "output_tokens": 0},
        "est_cost_cny": None,
    }
    m = _SESSION_RE.search(stdout or "")
    if m:
        info["session_id"] = m.group(1)
        info["iterations"] = int(m.group(2))
        info["tool_calls"] = int(m.group(3))
        info["compactions"] = int(m.group(4))
        info["ok_flag"] = m.group(5) == "True"
        info["reason"] = m.group(6).strip()
    u = _USAGE_RE.search(stdout or "")
    if u:
        info["usage"] = {
            "input_tokens": int(u.group(1).replace(",", "")),
            "cache_read_input_tokens": int(u.group(2).replace(",", "")),
            "output_tokens": int(u.group(3).replace(",", "")),
        }
        info["est_cost_cny"] = float(u.group(4)) if u.group(4) else None
    return info


def active_procedures(home: Path) -> List[Dict[str, str]]:
    """Active ``kind == procedure`` skills stored under ``<home>/skills``."""
    root = Path(home) / "skills"
    try:
        index = json.loads((root / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    active = index.get("active") or {}
    out: List[Dict[str, str]] = []
    for name in sorted(active.keys()):
        version = active[name]
        try:
            data = json.loads((root / name / ("v%s.json" % version)).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if data.get("kind") != "procedure":
            continue
        entry = data.get("entry") or {}
        out.append(
            {
                "name": str(name),
                "id": str(name)[len("lesson_"):] if str(name).startswith("lesson_") else str(name),
                "title": str(entry.get("title") or name),
                "task_class": str(entry.get("task_class") or ""),
                "body": redact_lesson_body(str(entry.get("text") or "")),
            }
        )
    return out


def _lesson_rules() -> Dict[str, str]:
    """Map lesson id -> failure regex from the core lesson rules."""
    from agora.core.lessons import LESSON_RULES

    return {str(rule["id"]): str(rule["match"]) for rule in LESSON_RULES if rule.get("id")}


def scan_lesson_triggers(home: Path, lesson_ids: Sequence[str]) -> Dict[str, int]:
    """Count failures each injected lesson warns about in a run's tool outputs.

    A hit means the run still exhibited the warned failure (the lesson was
    effectively ignored); no hit counts as followed for this coarse proxy.
    Two lesson shapes exist:

    * ``lesson_<rule-id>`` (fixed rules): the tool error text matches the rule regex;
    * ``repair_<Tool>`` (mined repair procedures): a failed call to that tool.
    """
    if not lesson_ids:
        return {}
    rules = _lesson_rules()
    patterns = {lid: re.compile(rules[lid], re.IGNORECASE) for lid in lesson_ids if lid in rules}
    repair_tools = {lid: lid[len("repair_"):] for lid in lesson_ids if lid.startswith("repair_")}
    hits: Dict[str, int] = {lid: 0 for lid in lesson_ids}
    sessions = Path(home) / "sessions"
    if (not patterns and not repair_tools) or not sessions.is_dir():
        return hits
    for path in sorted(sessions.glob("*.jsonl")):
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            msg = ev.get("message") or {}
            if msg.get("role") != "tool":
                continue
            content = str(msg.get("content") or "")
            if not content.startswith("Error"):
                continue
            tool_name = str(msg.get("name") or "")
            for lid, tool in repair_tools.items():
                if tool_name == tool:
                    hits[lid] += 1
            for lid, pat in patterns.items():
                if pat.search(content):
                    hits[lid] += 1
    return hits


def build_jobs(eval_tasks: Sequence[str], seeds: Sequence[int], order_seed: int = 0) -> List[tuple]:
    """Deterministically shuffled (task, seed) list; arms alternate inside a job."""
    jobs = [(tid, int(s)) for tid in eval_tasks for s in seeds]
    random.Random(order_seed).shuffle(jobs)
    return jobs


# ---------------------------------------------------------------------------
# Real execution
# ---------------------------------------------------------------------------
def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except Exception:
        pass


def _call_agora(args: argparse.Namespace, task: Any, workdir: Path, home: Path, key: str) -> Dict[str, Any]:
    env = dict(os.environ)
    env["AGORA_LLM_API_KEY"] = key
    argv = [
        sys.executable,
        "-m",
        "agora.cli",
        "--home",
        str(home),
        "code",
        task.prompt,
        "--cwd",
        str(workdir),
        "--domain",
        getattr(task, "domain", "") or "none",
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
        str(getattr(args, "llm_timeout", 0) or 0),
    ]
    started = time.time()
    proc = subprocess.Popen(argv, cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
    timed_out = False
    timeout = float(args.run_timeout or 0) or float(getattr(task, "timeout_s", 600) or 600)
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_group(proc)
        out, err = proc.communicate(timeout=30)
    return {
        "returncode": proc.returncode,
        "timed_out": timed_out,
        "wall_s": round(time.time() - started, 1),
        "stdout": out.decode("utf-8", "replace"),
        "stderr": err.decode("utf-8", "replace")[-800:],
    }


def _copy_skills(src_home: Path, dst_home: Path) -> None:
    skills = Path(src_home) / "skills"
    if skills.is_dir():
        shutil.copytree(skills, Path(dst_home) / "skills")


def run_single(
    args: argparse.Namespace,
    task: Any,
    seed: int,
    arm: str,
    template_home: Optional[Path],
    key: str,
    home_base: Path,
    executor: Optional[Callable] = None,
    prepare_fn: Optional[Callable] = None,
    oracle_fn: Optional[Callable] = None,
) -> Dict[str, Any]:
    """Run one isolated evaluation arm for (task, seed) and score it."""
    executor = executor or _call_agora
    prepare_fn = prepare_fn or harness.prepare_workspace
    oracle_fn = oracle_fn or harness.run_oracle
    stamp = int(time.time() * 1000)
    home = Path(home_base) / ("eval-%s-s%d-%s-%d" % (task.id, seed, arm, stamp))
    home.mkdir(parents=True, exist_ok=True)
    if arm == "treatment" and template_home is not None:
        _copy_skills(Path(template_home), home)
    injected = [l["id"] for l in active_procedures(home)] if arm == "treatment" else []
    workdir = prepare_fn(task)
    record: Dict[str, Any] = {
        "task": task.id,
        "domain": getattr(task, "domain", ""),
        "seed": int(seed),
        "arm": arm,
        "injected_lessons": injected,
        "timed_out": False,
        "error": "",
    }
    try:
        raw = executor(args, task, workdir, home, key)
        oracle = oracle_fn(task, workdir)
        parsed = parse_run_output(raw.get("stdout") or "")
        hits = scan_lesson_triggers(home, injected) if injected else {}
        record.update(
            {
                "oracle_ok": bool((oracle or {}).get("ok")),
                "oracle_detail": str((oracle or {}).get("detail") or "")[:300],
                "agent_ok": bool(parsed["ok_flag"]) and raw.get("returncode") == 0,
                "timed_out": bool(raw.get("timed_out")),
                "returncode": raw.get("returncode"),
                "wall_s": float(raw.get("wall_s") or 0.0),
                "iterations": int(parsed["iterations"]),
                "tool_calls": int(parsed["tool_calls"]),
                "compactions": int(parsed["compactions"]),
                "reason": parsed["reason"],
                "usage": parsed["usage"],
                "est_cost_cny": parsed["est_cost_cny"],
                "lesson_trigger_hits": hits,
                "lesson_trigger_total": int(sum(hits.values())),
                "stderr_tail": str(raw.get("stderr") or "")[-300:],
            }
        )
    except Exception as exc:  # a harness bug is recorded, never crashes the suite
        record.update({"oracle_ok": False, "agent_ok": False, "error": "%s: %s" % (type(exc).__name__, exc)})
    finally:
        if not getattr(args, "keep_workdirs", False):
            shutil.rmtree(workdir, ignore_errors=True)
        if not getattr(args, "keep_homes", False):
            shutil.rmtree(home, ignore_errors=True)
    return record


# ---------------------------------------------------------------------------
# Aggregation / rendering
# ---------------------------------------------------------------------------
def summarize_arm(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    n = len(records)
    passes = sum(1 for r in records if r.get("oracle_ok"))
    clean = sum(1 for r in records if r.get("agent_ok") and not r.get("timed_out"))
    lo, hi = summarize_results.wilson_interval(passes, n)
    costs = [r.get("est_cost_cny") for r in records if r.get("est_cost_cny") is not None]
    tokens = {"input": 0, "cache_read": 0, "output": 0}
    for r in records:
        u = r.get("usage") or {}
        tokens["input"] += int(u.get("input_tokens") or 0)
        tokens["cache_read"] += int(u.get("cache_read_input_tokens") or 0)
        tokens["output"] += int(u.get("output_tokens") or 0)
    total_cost = round(sum(costs), 6) if costs else None
    return {
        "n": n,
        "oracle_pass": passes,
        "pass_rate": round(float(passes) / n, 4) if n else 0.0,
        "pass_rate_ci95": [round(lo, 4), round(hi, 4)],
        "clean_finish": clean,
        "mean_wall_s": round(sum(float(r.get("wall_s") or 0.0) for r in records) / n, 1) if n else 0.0,
        "mean_iterations": round(sum(int(r.get("iterations") or 0) for r in records) / n, 2) if n else 0.0,
        "mean_tool_calls": round(sum(int(r.get("tool_calls") or 0) for r in records) / n, 2) if n else 0.0,
        "total_tokens": tokens,
        "mean_tokens": {k: round(float(v) / n, 1) if n else 0.0 for k, v in tokens.items()},
        "total_cost_cny": total_cost,
        "cost_per_passing_task_cny": round(total_cost / passes, 4) if (total_cost is not None and passes) else None,
    }


def summarize_experiment(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    arms = {arm: summarize_arm([r for r in records if r.get("arm") == arm]) for arm in ARMS}
    by_job: Dict[tuple, Dict[str, bool]] = {}
    for r in records:
        by_job.setdefault((r["task"], int(r["seed"])), {})[r["arm"]] = bool(r.get("oracle_ok"))
    paired = {"both_pass": 0, "only_control": 0, "only_treatment": 0, "neither": 0, "n": 0}
    for arms_res in by_job.values():
        if len(arms_res) < 2:
            continue
        c = arms_res.get("control", False)
        t = arms_res.get("treatment", False)
        paired["n"] += 1
        if c and t:
            paired["both_pass"] += 1
        elif t:
            paired["only_treatment"] += 1
        elif c:
            paired["only_control"] += 1
        else:
            paired["neither"] += 1
    lesson_stats: Dict[str, Dict[str, int]] = {}
    for r in records:
        if r.get("arm") != "treatment":
            continue
        hits = r.get("lesson_trigger_hits") or {}
        for lid in r.get("injected_lessons") or []:
            st = lesson_stats.setdefault(lid, {"runs": 0, "runs_with_trigger": 0, "hits": 0})
            st["runs"] += 1
            n_hits = int(hits.get(lid) or 0)
            st["hits"] += n_hits
            if n_hits:
                st["runs_with_trigger"] += 1
    for st in lesson_stats.values():
        st["runs_without_trigger"] = st["runs"] - st["runs_with_trigger"]
    return {"arms": arms, "paired": paired, "lessons": dict(sorted(lesson_stats.items()))}


def render_markdown(summary: Dict[str, Any], mined: Dict[str, Any], meta: Dict[str, Any]) -> str:
    lines: List[str] = []
    lines.append("# Cross-session learning transfer A/B (#8)")
    lines.append("")
    lines.append("- Model: `%s` at `%s` (%s protocol, think_budget=%s, context=%s, max_out=%s, temperature=%s)" % (
        meta.get("model"), meta.get("base_url"), meta.get("protocol"), meta.get("think_budget"),
        meta.get("context_tokens"), meta.get("max_out"), meta.get("temperature")))
    lines.append("- Mining tasks (subset A): %s" % ", ".join("`%s`" % t for t in meta.get("mine_tasks", [])))
    lines.append("- Held-out tasks (subset B): %s" % ", ".join("`%s`" % t for t in meta.get("eval_tasks", [])))
    lines.append("- Seeds: %s; interleaved order from `order-seed=%s`; prices CNY/1M tokens = %s" % (
        ",".join(str(s) for s in meta.get("seeds", [])), meta.get("order_seed"), meta.get("prices")))
    lines.append("")
    lines.append("## Mined lessons from subset A")
    lines.append("")
    lessons = mined.get("lessons") or []
    if not lessons:
        lines.append("**No procedure lessons were mined** — treatment and control are identical in this run; the result is a true null by construction.")
    else:
        lines.append("| Lesson | Title | Task class | Mined from |")
        lines.append("|---|---|---|---|")
        for l in lessons:
            lines.append(
                "| `%s` | %s | %s | %s |"
                % (
                    l.get("name"),
                    l.get("title"),
                    ("`%s`" % l.get("task_class")) if l.get("task_class") else "—",
                    l.get("source") or "",
                )
            )
        class_procs = [l for l in lessons if l.get("task_class")]
        lines.append("")
        lines.append(
            "**Task-class procedures:** %d of %d mined lessons are class-scoped and injected only into sessions of the same class; "
            "the rest are generic discipline lessons." % (len(class_procs), len(lessons))
        )
    lines.append("")
    lines.append("## Held-out results (subset B)")
    lines.append("")
    lines.append("| Arm | Oracle pass (95% Wilson CI) | Clean finish | Mean wall (s) | Mean iters | Mean tools | Mean in / cache / out tokens | Est. cost (CNY) | Cost per pass (CNY) |")
    lines.append("|---|---:|---:|---:|---:|---:|---|---:|---:|")
    for arm in ARMS:
        a = summary["arms"][arm]
        ci = a["pass_rate_ci95"]
        mt = a["mean_tokens"]
        cost = a["total_cost_cny"]
        cpp = a["cost_per_passing_task_cny"]
        lines.append("| %s | %d/%d (%.1f%%, %.1f%%–%.1f%%) | %d/%d | %.1f | %.2f | %.2f | %s / %s / %s | %s | %s |" % (
            ARM_LABELS[arm], a["oracle_pass"], a["n"], 100.0 * a["pass_rate"], 100.0 * ci[0], 100.0 * ci[1],
            a["clean_finish"], a["n"], a["mean_wall_s"], a["mean_iterations"], a["mean_tool_calls"],
            "{:,.0f}".format(mt["input"]), "{:,.0f}".format(mt["cache_read"]), "{:,.0f}".format(mt["output"]),
            ("%.4f" % cost) if cost is not None else "—", ("%.4f" % cpp) if cpp is not None else "—"))
    p = summary["paired"]
    lines.append("")
    lines.append("Paired outcomes over %d same-(task, seed) pairs: both pass %d, only treatment %d, only control %d, neither %d." % (
        p["n"], p["both_pass"], p["only_treatment"], p["only_control"], p["neither"]))
    lines.append("")
    lines.append("## Was any injected lesson actually heeded?")
    lines.append("")
    lstat = summary.get("lessons") or {}
    if not lstat:
        lines.append("No lessons were injected in the treatment arm, so nothing to track.")
    else:
        lines.append("`runs_without_trigger` counts treatment runs where the failure signature a lesson warns about never appeared again (coarse proxy for heeded).")
        lines.append("")
        lines.append("| Lesson | Injected runs | Runs still hit warned failure | Trigger hits | Runs without trigger |")
        lines.append("|---|---:|---:|---:|---:|")
        for lid, st in lstat.items():
            lines.append("| `%s` | %d | %d | %d | %d |" % (lid, st["runs"], st["runs_with_trigger"], st["hits"], st["runs_without_trigger"]))
    lines.append("")
    lines.append("## Honest notes")
    lines.append("")
    lines.append("- n=3 seeds per arm is small; Wilson intervals are wide. Treat as directional.")
    lines.append("- Lesson-following is approximated by absence of the warned failure signature in tool error messages; a model can ignore a lesson and still not hit that signature.")
    lines.append("- Residual asymmetry: treatment prompts are longer by the injected lesson text; control has no extra text.")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Experiment phases
# ---------------------------------------------------------------------------
def _already_mined(home: Path, task: Any) -> str:
    """Skill name of the task-class procedure this task would teach, if present."""
    from agora.core.domains import classify_task
    from agora.core.lessons import task_procedure_name

    cls = classify_task(getattr(task, "prompt", "") or "", getattr(task, "domain", "") or "")
    name = task_procedure_name(cls)
    return name if (Path(home) / "skills" / name).is_dir() else ""


def mine_lessons_phase(args: argparse.Namespace, key: str, out_dir: Path) -> Dict[str, Any]:
    """Run mining tasks against one persistent home and report mined artifacts."""
    home = Path(args.home_base) / "mine-home"
    if getattr(args, "resume_mining", False) and home.is_dir():
        print("[M] reusing mining home: %s" % home, flush=True)
    else:
        shutil.rmtree(home, ignore_errors=True)
        home.mkdir(parents=True, exist_ok=True)
    records: List[Dict[str, Any]] = []
    print("[M] mining home: %s" % home, flush=True)
    for i, tid in enumerate(args.mine_tasks, start=1):
        task = harness.load_tasks(task_id=tid)[0]
        if getattr(args, "resume_mining", False):
            existing = _already_mined(home, task)
            if existing:
                print("[M %d/%d] %s skipped: %s already mined" % (i, len(args.mine_tasks), tid, existing), flush=True)
                records.append({"task": tid, "reused": True, "skill": existing})
                continue
        wd = harness.prepare_workspace(task)
        print("[M %d/%d] %s ..." % (i, len(args.mine_tasks), tid), flush=True)
        raw = _call_agora(args, task, wd, home, key)
        oracle = harness.run_oracle(task, wd)
        parsed = parse_run_output(raw.get("stdout") or "")
        rec = {
            "task": tid,
            "oracle_ok": bool(oracle.get("ok")),
            "agent_ok": bool(parsed["ok_flag"]) and raw.get("returncode") == 0,
            "timed_out": bool(raw.get("timed_out")),
            "wall_s": raw.get("wall_s"),
            "iterations": parsed["iterations"],
            "tool_calls": parsed["tool_calls"],
            "usage": parsed["usage"],
            "est_cost_cny": parsed["est_cost_cny"],
            "reason": parsed["reason"],
        }
        records.append(rec)
        print("[M %d/%d] %s oracle=%s ok=%s %.0fs iters=%s tools=%s" % (
            i, len(args.mine_tasks), tid, rec["oracle_ok"], rec["agent_ok"], rec["wall_s"] or 0,
            rec["iterations"], rec["tool_calls"]), flush=True)
        if not getattr(args, "keep_workdirs", False):
            shutil.rmtree(wd, ignore_errors=True)
    lessons = active_procedures(home)
    template = Path(args.home_base) / "treatment-template"
    shutil.rmtree(template, ignore_errors=True)
    template.mkdir(parents=True, exist_ok=True)
    _copy_skills(home, template)
    print("[M] mined %d procedure lesson(s): %s" % (len(lessons), ", ".join(l["name"] for l in lessons) or "(none)"), flush=True)
    return {"home": str(home), "template": str(template), "lessons": lessons, "records": records}


def _job_key(record: Dict[str, Any]) -> tuple:
    return (str(record.get("task") or ""), int(record.get("seed") or 0), str(record.get("arm") or ""))


def evaluate_phase(
    args: argparse.Namespace,
    key: str,
    template_home: Path,
    seeds: Sequence[int],
    out_dir: Path,
    prior: Optional[Sequence[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    jobs = build_jobs(args.eval_tasks, seeds, args.order_seed)
    families = {tid: harness.load_tasks(task_id=tid)[0] for tid in args.eval_tasks}
    records: List[Dict[str, Any]] = list(prior or [])
    already = {_job_key(r) for r in records}
    max_runs = int(getattr(args, "max_runs", 0) or 0)
    print("[E] %d held-out jobs x %d arms = %d runs (%d already done)" % (
        len(jobs), len(ARMS), len(jobs) * len(ARMS), len(already)), flush=True)
    ran = 0
    for idx, (tid, seed) in enumerate(jobs, start=1):
        task = families[tid]
        order = list(ARMS) if idx % 2 else list(reversed(ARMS))
        for arm in order:
            if (tid, int(seed), arm) in already:
                continue
            if max_runs and ran >= max_runs:
                return records
            attempts = 0
            while True:
                rec = run_single(args, task, seed, arm, template_home, key, Path(args.home_base))
                attempts += 1
                infra = bool(rec.get("error")) or str(rec.get("reason") or "").startswith("llm_error")
                if not infra or attempts >= 2:
                    break
                print("[E retry] %s seed=%d %-9s transport failure (%s); re-running once" % (
                    tid, seed, arm, str(rec.get("reason") or rec.get("error"))[:80]), flush=True)
            records.append(rec)
            already.add(_job_key(rec))
            ran += 1
            print("[E run %d] %s seed=%d %-9s oracle=%s clean=%s %.0fs iters=%s tools=%s cost=%s" % (
                ran, tid, seed, arm, rec.get("oracle_ok"),
                bool(rec.get("agent_ok")) and not rec.get("timed_out"), rec.get("wall_s") or 0,
                rec.get("iterations"), rec.get("tool_calls"), rec.get("est_cost_cny")), flush=True)
            write_progress(out_dir, args, records)
    return records


def write_progress(out_dir: Path, args: argparse.Namespace, records: List[Dict[str, Any]]) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = publish_safe({"stage": "running", "records": records})
    (out_dir / "records.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, help="output directory for records/summary")
    ap.add_argument("--home-base", default="/tmp/agora-learning-homes", help="base directory for isolated homes")
    ap.add_argument("--model", default="sensenova-6.9-flash")
    ap.add_argument("--base-url", default="https://token.sensenova.cn")
    ap.add_argument("--protocol", default="anthropic", choices=["openai", "anthropic"])
    ap.add_argument("--think-budget", type=int, default=8000)
    ap.add_argument("--context-tokens", type=int, default=200000)
    ap.add_argument("--max-out", type=int, default=16384)
    ap.add_argument("--max-iterations", type=int, default=60)
    ap.add_argument("--model-tier", default="auto")
    ap.add_argument("--temperature", type=float, default=0.15)
    ap.add_argument("--prices", default="1,0.1,4", help="CNY per 1M tokens: input,cache_read,output")
    ap.add_argument("--mine-tasks", nargs="+", default=list(MINE_TASKS_DEFAULT))
    ap.add_argument("--eval-tasks", nargs="+", default=list(EVAL_TASKS_DEFAULT))
    ap.add_argument("--seeds", default="1,2,3")
    ap.add_argument("--order-seed", type=int, default=0)
    ap.add_argument("--run-timeout", type=float, default=0.0, help="override per-run timeout seconds (0 = task default)")
    ap.add_argument("--llm-timeout", type=float, default=180.0, help="per-request LLM timeout seconds passed to agora code")
    ap.add_argument("--mine-only", action="store_true", help="only run the mining phase and print lessons")
    ap.add_argument(
        "--resume-mining",
        action="store_true",
        help="keep an existing mining home and skip tasks whose task-class skill is already there",
    )
    ap.add_argument("--skip-mining", action="store_true", help="reuse out/mined.json + the existing treatment template instead of re-mining")
    ap.add_argument("--resume-eval", action="store_true", help="keep already-recorded runs in out/records.json and only run the missing ones")
    ap.add_argument("--max-runs", type=int, default=0, help="stop after this many new evaluation runs in one invocation (0 = all)")
    ap.add_argument("--keep-workdirs", action="store_true")
    ap.add_argument("--keep-homes", action="store_true")
    args = ap.parse_args(argv)

    key = os.environ.get("AGORA_LLM_API_KEY") or os.environ.get("ANTHROPIC_API_KEY") or ""
    if not key:
        raise SystemExit("set AGORA_LLM_API_KEY in the environment (do not hardcode keys)")
    seeds = parse_seeds(args.seeds)
    out_dir = Path(args.out)

    if args.skip_mining:
        mined = json.loads((out_dir / "mined.json").read_text(encoding="utf-8"))
        template_path = Path(args.home_base) / "treatment-template"
        if not template_path.is_dir():
            raise SystemExit("--skip-mining: treatment template missing at %r; run mining first" % template_path)
        print("[M] reusing mined lessons: %s" % ", ".join(l.get("name", "") for l in mined.get("lessons") or []), flush=True)
    else:
        mined = mine_lessons_phase(args, key, out_dir)
        template_path = Path(mined["template"])
        out_dir.mkdir(parents=True, exist_ok=True)
        public_mined = publish_safe({"lessons": mined["lessons"], "records": mined["records"]})
        (out_dir / "mined.json").write_text(json.dumps(public_mined, ensure_ascii=False, indent=2), encoding="utf-8")
        if args.mine_only:
            return 0

    prior: List[Dict[str, Any]] = []
    if args.resume_eval:
        try:
            prior = list(json.loads((out_dir / "records.json").read_text(encoding="utf-8")).get("records") or [])
        except (OSError, ValueError):
            prior = []
    records = evaluate_phase(args, key, template_path, seeds, out_dir, prior=prior)
    summary = summarize_experiment(records)
    meta = {
        "schema": "agora-learning-transfer-v1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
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
        "order_seed": args.order_seed,
        "mine_tasks": args.mine_tasks,
        "eval_tasks": args.eval_tasks,
        "residual_asymmetries": [
            "Treatment system prompt carries the injected lesson text (longer than control).",
            "Lesson-following is approximated by absence of the warned failure signature in tool error messages.",
        ],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "records.json").write_text(
        json.dumps(publish_safe({"config": meta, "mined": mined, "records": records}), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    (out_dir / "summary.json").write_text(
        json.dumps(publish_safe({"config": meta, "mined": mined, "summary": summary}), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    md = render_markdown(summary, mined, meta)
    (out_dir / "SUMMARY.md").write_text(md + "\n", encoding="utf-8")
    print(md, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
