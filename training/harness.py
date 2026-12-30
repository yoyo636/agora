"""Specialist training arena: tasks, deterministic oracles, and agent runners.

This is the training ground behind the three domain packs (Blender, 3D games,
backend). Every task is a directory under ``training/tasks/<domain>/<task>``:

    task.json    id, domain, difficulty, prompt, requires, timeout, oracle argv
    seed/        starter files copied into a throwaway workspace for the agent
    oracle.py    hidden verifier; runs against the workspace, never inside it
    golden/      reference solution overlay (used only by ``selftest``)

The oracle runs *outside* the workspace and sees only its path, so an agent
cannot read the hidden checks. ``selftest`` proves two things for every task:
the starter state fails the oracle and the golden solution passes it.

Usage
-----
    python3 training/harness.py list [--domain blender]
    python3 training/harness.py selftest [--domain blender]
    python3 training/harness.py run --agent scripted --domain blender
    python3 training/harness.py run --agent agora --domain blender --model qwen2.5:3b
    python3 training/harness.py run --agent claude --domain backend
    python3 training/harness.py report training/results/<stamp>.jsonl
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
TASKS_DIR = ROOT / "tasks"
RESULTS_DIR = ROOT / "results"

ORACLE_PREFIX = "ORACLE_RESULT "

# Binary lookups per requirement name. AGORA_<NAME>_BIN overrides discovery.
BINARIES: Dict[str, List[str]] = {
    "blender": ["blender", "/opt/homebrew/bin/blender", "/Applications/Blender.app/Contents/MacOS/Blender"],
    "godot": ["godot", "/opt/homebrew/bin/godot", "/Applications/Godot.app/Contents/MacOS/Godot"],
    "docker": ["docker"],
}


def find_binary(name: str) -> Optional[str]:
    override = os.environ.get("AGORA_%s_BIN" % name.upper())
    candidates = ([override] if override else []) + BINARIES.get(name, [name])
    for candidate in candidates:
        path = shutil.which(candidate) if not os.path.isabs(candidate) else (candidate if Path(candidate).exists() else None)
        if path:
            return path
    return None


def _substitute(tokens: List[str], mapping: Dict[str, str]) -> List[str]:
    return [token.format(**mapping) for token in tokens]


def _run_process(argv: List[str], cwd: Path, timeout: float, env: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Run argv in its own process group and kill the whole group on timeout."""
    started = time.time()
    proc = subprocess.Popen(
        argv,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
        return {
            "returncode": proc.returncode,
            "stdout": stdout or "",
            "stderr": stderr or "",
            "seconds": round(time.time() - started, 2),
            "timed_out": False,
        }
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        stdout, stderr = proc.communicate()
        return {
            "returncode": 124,
            "stdout": stdout or "",
            "stderr": stderr or "",
            "seconds": round(time.time() - started, 2),
            "timed_out": True,
        }


@dataclass
class Task:
    id: str
    domain: str
    title: str
    difficulty: str
    prompt: str
    requires: List[str] = field(default_factory=list)
    timeout_s: int = 600
    oracle: List[str] = field(default_factory=lambda: ["{python}", "{taskdir}/oracle.py", "{workdir}"])
    oracle_timeout_s: int = 180
    tags: List[str] = field(default_factory=list)
    notes: str = ""
    draft: bool = False
    path: Path = field(default_factory=Path)

    @property
    def seed_dir(self) -> Path:
        return self.path / "seed"

    @property
    def golden_dir(self) -> Path:
        return self.path / "golden"

    @property
    def oracle_script(self) -> Path:
        return self.path / "oracle.py"

    def has_golden(self) -> bool:
        return any(p.is_file() for p in self.golden_dir.rglob("*")) if self.golden_dir.exists() else False

    def missing_requirements(self) -> List[str]:
        return [name for name in self.requires if find_binary(name) is None]


def load_tasks(domain: str = "", task_id: str = "") -> List[Task]:
    tasks: List[Task] = []
    if not TASKS_DIR.exists():
        return tasks
    for spec_path in sorted(TASKS_DIR.glob("*/*/task.json")):
        data = json.loads(spec_path.read_text(encoding="utf-8"))
        if domain and data.get("domain") != domain:
            continue
        if task_id and data.get("id") != task_id and spec_path.parent.name != task_id:
            continue
        tasks.append(
            Task(
                id=data["id"],
                domain=data["domain"],
                title=data.get("title", data["id"]),
                difficulty=data.get("difficulty", "core"),
                prompt=data["prompt"],
                requires=list(data.get("requires", [])),
                timeout_s=int(data.get("timeout_s", 600)),
                oracle=list(data.get("oracle", ["{python}", "{taskdir}/oracle.py", "{workdir}"])),
                oracle_timeout_s=int(data.get("oracle_timeout_s", 180)),
                tags=list(data.get("tags", [])),
                notes=data.get("notes", ""),
                draft=bool(data.get("draft", False)),
                path=spec_path.parent,
            )
        )
    return tasks


def prepare_workspace(task: Task) -> Path:
    workdir = Path(tempfile.mkdtemp(prefix="agora-arena-%s-" % task.id))
    if task.seed_dir.exists():
        shutil.copytree(task.seed_dir, workdir, dirs_exist_ok=True)
    return workdir


def apply_overlay(source: Path, workdir: Path) -> None:
    if not source.exists():
        return
    for item in source.rglob("*"):
        if item.is_file():
            target = workdir / item.relative_to(source)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)


def parse_oracle(stdout: str) -> Dict[str, Any]:
    for line in reversed(stdout.splitlines()):
        if line.startswith(ORACLE_PREFIX):
            try:
                return json.loads(line[len(ORACLE_PREFIX):].strip())
            except ValueError:
                return {"ok": False, "error": "unparseable ORACLE_RESULT line"}
    return {}


def run_oracle(task: Task, workdir: Path) -> Dict[str, Any]:
    mapping = {
        "python": sys.executable,
        "workdir": str(workdir),
        "taskdir": str(task.path),
        "blender": find_binary("blender") or "blender",
        "godot": find_binary("godot") or "godot",
    }
    argv = _substitute(task.oracle, mapping)
    proc = _run_process(argv, cwd=task.path, timeout=task.oracle_timeout_s)
    payload = parse_oracle(proc["stdout"])
    ok = bool(payload.get("ok")) if "ok" in payload else proc["returncode"] == 0 and not proc["timed_out"]
    return {
        "ok": ok,
        "returncode": proc["returncode"],
        "timed_out": proc["timed_out"],
        "seconds": proc["seconds"],
        "detail": payload.get("checks", payload.get("error", "")),
        "stdout": proc["stdout"][-4000:],
        "stderr": proc["stderr"][-4000:],
    }


class Runner:
    name = "runner"

    def run(self, task: Task, prompt: str, workdir: Path) -> Dict[str, Any]:
        raise NotImplementedError


class ScriptedRunner(Runner):
    """Ideal-agent stand-in: overlays the golden solution. Proves the pipeline."""

    name = "scripted"

    def run(self, task: Task, prompt: str, workdir: Path) -> Dict[str, Any]:
        if not task.has_golden():
            return {"ok": False, "error": "no golden solution for this task", "seconds": 0.0}
        apply_overlay(task.golden_dir, workdir)
        return {"ok": True, "seconds": 0.0, "stdout": "golden overlay applied", "stderr": ""}


class AgoraRunner(Runner):
    name = "agora"

    def __init__(self, model: str, base_url: str = "", api_key: str = "", max_iterations: int = 60, home: str = "", extra_args: Optional[List[str]] = None):
        self.model = model
        self.base_url = base_url
        self.api_key = api_key
        self.max_iterations = max_iterations
        self.home = home
        self.extra_args = extra_args or []

    def run(self, task: Task, prompt: str, workdir: Path) -> Dict[str, Any]:
        home = self.home or tempfile.mkdtemp(prefix="agora-arena-home-")
        env = dict(os.environ)
        if self.base_url:
            env["AGORA_LLM_BASE_URL"] = self.base_url
        if self.api_key:
            env["AGORA_LLM_API_KEY"] = self.api_key
        argv = [
            sys.executable,
            "-m",
            "agora.cli",
            "--home",
            home,
            "code",
            prompt,
            "--cwd",
            str(workdir),
            "--domain",
            task.domain,
            "--max-iterations",
            str(self.max_iterations),
            "--no-snapshot",
        ]
        if self.model:
            argv += ["--model", self.model]
        if self.base_url:
            argv += ["--base-url", self.base_url]
        argv += self.extra_args
        proc = _run_process(argv, cwd=REPO, timeout=task.timeout_s, env=env)
        return {
            "ok": proc["returncode"] == 0,
            "returncode": proc["returncode"],
            "timed_out": proc["timed_out"],
            "seconds": proc["seconds"],
            "stdout": proc["stdout"][-4000:],
            "stderr": proc["stderr"][-2000:],
        }


class ClaudeRunner(Runner):
    """Claude Code CLI adapter: same prompt, same workspace, same oracle."""

    name = "claude"

    def __init__(self, binary: str = "claude", permission_mode: str = "bypassPermissions", model: str = "", extra_args: Optional[List[str]] = None):
        self.binary = binary
        self.permission_mode = permission_mode
        self.model = model
        self.extra_args = extra_args or []

    def run(self, task: Task, prompt: str, workdir: Path) -> Dict[str, Any]:
        argv = [self.binary, "-p", prompt, "--permission-mode", self.permission_mode]
        if self.model:
            argv += ["--model", self.model]
        argv += self.extra_args
        proc = _run_process(argv, cwd=workdir, timeout=task.timeout_s)
        return {
            "ok": proc["returncode"] == 0,
            "returncode": proc["returncode"],
            "timed_out": proc["timed_out"],
            "seconds": proc["seconds"],
            "stdout": proc["stdout"][-4000:],
            "stderr": proc["stderr"][-2000:],
        }


def evaluate_task(task: Task, runner: Runner, keep_workdir: bool = False) -> Dict[str, Any]:
    record: Dict[str, Any] = {
        "task": task.id,
        "domain": task.domain,
        "title": task.title,
        "difficulty": task.difficulty,
        "agent": runner.name,
        "status": "error",
        "oracle_ok": False,
        "oracle_seconds": 0.0,
        "agent_seconds": 0.0,
        "workdir": "",
    }
    missing = task.missing_requirements()
    if missing:
        record["status"] = "skipped"
        record["error"] = "missing requirement(s): %s" % ", ".join(missing)
        return record
    workdir = prepare_workspace(task)
    record["workdir"] = str(workdir)
    try:
        run = runner.run(task, task.prompt, workdir)
        record["agent_seconds"] = run.get("seconds", 0.0)
        record["agent_ok"] = bool(run.get("ok"))
        if run.get("error"):
            record["agent_error"] = run["error"]
        if run.get("timed_out"):
            record["agent_timed_out"] = True
        oracle = run_oracle(task, workdir)
        record["oracle_ok"] = oracle["ok"]
        record["oracle_seconds"] = oracle["seconds"]
        record["oracle_detail"] = oracle["detail"]
        record["oracle_returncode"] = oracle["returncode"]
        if not oracle["ok"] and oracle.get("stderr"):
            record["oracle_stderr"] = oracle["stderr"][-800:]
        record["status"] = "pass" if oracle["ok"] else "fail"
    except Exception as exc:  # a harness bug is recorded, never crashes the suite
        record["status"] = "error"
        record["error"] = "%s: %s" % (type(exc).__name__, exc)
    finally:
        if not keep_workdir:
            shutil.rmtree(workdir, ignore_errors=True)
    return record


def summarize(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    summary: Dict[str, Any] = {"total": 0, "pass": 0, "fail": 0, "skipped": 0, "error": 0, "by_domain": {}, "by_difficulty": {}}
    for rec in records:
        summary["total"] += 1
        status = rec.get("status", "error")
        summary[status] = summary.get(status, 0) + 1
        dom = summary["by_domain"].setdefault(rec["domain"], {"total": 0, "pass": 0, "fail": 0, "skipped": 0})
        dom["total"] += 1
        dom[status] = dom.get(status, 0) + 1
        diff = summary["by_difficulty"].setdefault(rec["difficulty"], {"total": 0, "pass": 0})
        diff["total"] += 1
        if status == "pass":
            diff["pass"] += 1
    scored = summary["pass"] + summary["fail"]
    summary["pass_rate"] = round(summary["pass"] / scored, 4) if scored else 0.0
    return summary


def render_markdown(records: List[Dict[str, Any]], title: str) -> str:
    summary = summarize(records)
    lines = ["# Arena report — %s" % title, ""]
    lines.append("| domain | passed | failed | skipped | pass rate |")
    lines.append("|---|---|---|---|---|")
    for domain, row in sorted(summary["by_domain"].items()):
        scored = row["pass"] + row["fail"]
        rate = ("%.0f%%" % (100.0 * row["pass"] / scored)) if scored else "n/a"
        lines.append("| %s | %d | %d | %d | %s |" % (domain, row["pass"], row["fail"], row["skipped"], rate))
    lines += ["", "| task | domain | difficulty | status | oracle | agent s |", "|---|---|---|---|---|---|"]
    for rec in records:
        lines.append(
            "| %s | %s | %s | %s | %s | %.1f |"
            % (rec["task"], rec["domain"], rec["difficulty"], rec.get("status"), "ok" if rec.get("oracle_ok") else "fail", rec.get("agent_seconds", 0.0))
        )
    lines.append("")
    return "\n".join(lines)


def write_results(agent: str, records: List[Dict[str, Any]]) -> Path:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = RESULTS_DIR / ("%s-%s.jsonl" % (stamp, agent))
    with path.open("w", encoding="utf-8") as handle:
        for rec in records:
            handle.write(json.dumps(rec, ensure_ascii=False) + "\n")
    path.with_suffix(".md").write_text(render_markdown(records, "%s @ %s" % (agent, stamp)), encoding="utf-8")
    return path


def read_results(path: Path) -> List[Dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def cmd_list(args: argparse.Namespace) -> int:
    tasks = load_tasks(domain=args.domain)
    if not tasks:
        print("no tasks found")
        return 1
    for task in tasks:
        missing = task.missing_requirements()
        golden = "golden" if task.has_golden() else "no-golden"
        note = " [requires %s]" % ",".join(missing) if missing else ""
        if task.draft:
            note += " [draft]"
        print("%-28s %-8s %-6s %-10s %s%s" % (task.id, task.domain, task.difficulty, golden, task.title, note))
    return 0


def cmd_selftest(args: argparse.Namespace) -> int:
    tasks = load_tasks(domain=args.domain, task_id=args.task)
    failures = 0
    tested = 0
    for task in tasks:
        missing = task.missing_requirements()
        if missing:
            print("SKIP %-28s missing %s" % (task.id, ",".join(missing)))
            continue
        if not task.oracle_script.exists():
            print("FAIL %-28s oracle.py missing" % task.id)
            failures += 1
            continue
        tested += 1
        seed_dir = prepare_workspace(task)
        try:
            seed_oracle = run_oracle(task, seed_dir)
        finally:
            shutil.rmtree(seed_dir, ignore_errors=True)
        golden_dir = prepare_workspace(task)
        try:
            if task.has_golden():
                apply_overlay(task.golden_dir, golden_dir)
            golden_oracle = run_oracle(task, golden_dir)
        finally:
            shutil.rmtree(golden_dir, ignore_errors=True)

        seed_ok = not seed_oracle["ok"]
        golden_ok = golden_oracle["ok"] if task.has_golden() else False
        status = "OK  " if (seed_ok and golden_ok) else "FAIL"
        if not (seed_ok and golden_ok):
            failures += 1
        print(
            "%s %-28s seed_fails=%s golden_passes=%s oracle=%.1fs"
            % (status, task.id, seed_ok, golden_ok if task.has_golden() else "n/a", golden_oracle["seconds"])
        )
        if not seed_ok:
            print("     seed unexpectedly passed oracle: %s" % (seed_oracle["detail"],))
        if task.has_golden() and not golden_ok:
            print("     golden failed: rc=%s detail=%s" % (golden_oracle["returncode"], golden_oracle["detail"]))
            if golden_oracle.get("stderr"):
                print("     stderr: %s" % golden_oracle["stderr"].strip().splitlines()[-1][:300])
    print("selftest: %d tasks tested, %d failure(s)" % (tested, failures))
    return 1 if failures or not tested else 0


def cmd_run(args: argparse.Namespace) -> int:
    tasks = load_tasks(domain=args.domain, task_id=args.task)
    if not tasks:
        print("no tasks matched")
        return 1
    if args.agent == "scripted":
        runner: Runner = ScriptedRunner()
    elif args.agent == "agora":
        runner = AgoraRunner(model=args.model, base_url=args.base_url, api_key=args.api_key, max_iterations=args.max_iterations, home=args.home, extra_args=args.agent_arg)
    elif args.agent == "claude":
        runner = ClaudeRunner(binary=args.claude_bin, permission_mode=args.permission_mode, model=args.model, extra_args=args.agent_arg)
    else:
        print("unknown agent: %s" % args.agent)
        return 2

    records: List[Dict[str, Any]] = []
    for task in tasks:
        record = evaluate_task(task, runner, keep_workdir=args.keep_workdir)
        records.append(record)
        print(
            "%-28s %-7s oracle=%-4s agent=%5.1fs"
            % (task.id, record["status"], "ok" if record["oracle_ok"] else "fail", record.get("agent_seconds", 0.0)),
            flush=True,
        )
        if record.get("error"):
            print("    %s" % record["error"][:300])
        elif record["status"] == "fail" and record.get("oracle_detail"):
            print("    %s" % str(record["oracle_detail"])[:300])
    summary = summarize(records)
    path = write_results(args.agent, records)
    print("---")
    print("pass=%d fail=%d skipped=%d error=%d pass_rate=%.2f" % (summary["pass"], summary["fail"], summary["skipped"], summary["error"], summary["pass_rate"]))
    print("results: %s" % path)
    return 0 if summary["fail"] == 0 and summary["error"] == 0 else 1


def learned_skills(home: Path) -> List[str]:
    """Active procedures in an agent home (what the agent carries between rounds)."""
    index_path = home / "skills" / "index.json"
    if not index_path.exists():
        return []
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out: List[str] = []
    for name, version in sorted((index.get("active") or {}).items()):
        meta_path = home / "skills" / name / ("v%s.json" % version)
        title = name
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            title = (meta.get("entry") or {}).get("title") or name
        except (OSError, ValueError):
            pass
        out.append("%s (%s)" % (name, title))
    return out


def cmd_learn(args: argparse.Namespace) -> int:
    """Run the arena for several rounds against one persistent agent home.

    Every round resets the tasks to their starter state; only the agent's home
    (lessons distilled from failed steps) carries over. A rising pass rate
    across rounds is the compounding claim made measurable.
    """
    tasks = load_tasks(domain=args.domain, task_id=args.task)
    if not tasks:
        print("no tasks matched")
        return 1
    home = Path(args.home).expanduser() if args.home else Path(tempfile.mkdtemp(prefix="agora-learn-home-"))
    home.mkdir(parents=True, exist_ok=True)
    runner = AgoraRunner(
        model=args.model,
        base_url=args.base_url,
        api_key=args.api_key,
        max_iterations=args.max_iterations,
        home=str(home),
        extra_args=args.agent_arg,
    )
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    results_path = RESULTS_DIR / ("learn-%s.jsonl" % stamp)
    before = set(learned_skills(home))
    all_records: List[Dict[str, Any]] = []
    print("learning home: %s | rounds=%d | tasks=%d" % (home, args.rounds, len(tasks)), flush=True)
    for round_no in range(1, args.rounds + 1):
        records: List[Dict[str, Any]] = []
        for task in tasks:
            record = evaluate_task(task, runner, keep_workdir=args.keep_workdir)
            record["round"] = round_no
            records.append(record)
            all_records.append(record)
            print(
                "r%d %-28s %-7s oracle=%-4s agent=%5.1fs"
                % (round_no, task.id, record["status"], "ok" if record["oracle_ok"] else "fail", record.get("agent_seconds", 0.0)),
                flush=True,
            )
            if record["status"] == "fail" and record.get("oracle_detail"):
                print("    %s" % str(record["oracle_detail"])[:300], flush=True)
        summary = summarize(records)
        now_skills = set(learned_skills(home))
        new_skills = sorted(now_skills - before)
        print(
            "--- round %d: pass=%d fail=%d skipped=%d pass_rate=%.2f | new lessons: %s"
            % (round_no, summary["pass"], summary["fail"], summary["skipped"], summary["pass_rate"], ", ".join(new_skills) or "(none)"),
            flush=True,
        )
    with results_path.open("w", encoding="utf-8") as handle:
        for rec in all_records:
            handle.write(json.dumps(rec, ensure_ascii=False) + "\n")
    lines = [
        "# Learning report — %s" % stamp,
        "",
        "home: `%s`" % home,
        "",
        "| round | passed | failed | skipped | pass rate |",
        "|---|---|---|---|---|",
    ]
    for round_no in range(1, args.rounds + 1):
        rows = [r for r in all_records if r["round"] == round_no]
        summary = summarize(rows)
        scored = summary["pass"] + summary["fail"]
        rate = ("%.0f%%" % (100.0 * summary["pass"] / scored)) if scored else "n/a"
        lines.append("| %d | %d | %d | %d | %s |" % (round_no, summary["pass"], summary["fail"], summary["skipped"], rate))
    lines += ["", "Lessons carried at the end:", ""]
    lines += ["- %s" % skill for skill in learned_skills(home)] or ["- (none)"]
    lines.append("")
    results_path.with_suffix(".md").write_text("\n".join(lines), encoding="utf-8")
    print("results: %s" % results_path)
    return 0 if all(r["status"] in ("pass", "skipped") for r in all_records) else 1


def cmd_report(args: argparse.Namespace) -> int:
    records = read_results(Path(args.results))
    print(render_markdown(records, Path(args.results).name))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Agora specialist training arena")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("list", help="list tasks")
    p.add_argument("--domain", default="")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("selftest", help="prove every oracle rejects the starter state and accepts the golden solution")
    p.add_argument("--domain", default="")
    p.add_argument("--task", default="")
    p.set_defaults(func=cmd_selftest)

    p = sub.add_parser("run", help="run an agent across tasks and score it")
    p.add_argument("--agent", required=True, choices=["scripted", "agora", "claude"])
    p.add_argument("--domain", default="")
    p.add_argument("--task", default="")
    p.add_argument("--model", default="")
    p.add_argument("--base-url", default="")
    p.add_argument("--api-key", default="")
    p.add_argument("--home", default="")
    p.add_argument("--max-iterations", type=int, default=60)
    p.add_argument("--claude-bin", default="claude")
    p.add_argument("--permission-mode", default="bypassPermissions")
    p.add_argument("--agent-arg", action="append", default=[], help="extra argv forwarded verbatim to the agent")
    p.add_argument("--keep-workdir", action="store_true")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("learn", help="run the arena for several rounds against one persistent agent home")
    p.add_argument("--domain", default="")
    p.add_argument("--task", default="")
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--model", default="")
    p.add_argument("--base-url", default="")
    p.add_argument("--api-key", default="")
    p.add_argument("--home", default="")
    p.add_argument("--max-iterations", type=int, default=60)
    p.add_argument("--agent-arg", action="append", default=[])
    p.add_argument("--keep-workdir", action="store_true")
    p.set_defaults(func=cmd_learn)

    p = sub.add_parser("report", help="render a results file as markdown")
    p.add_argument("results")
    p.set_defaults(func=cmd_report)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
