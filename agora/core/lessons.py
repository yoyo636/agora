"""Lessons: the mistakes of a coding session become next session's discipline.

A coding agent fails in a small number of recognisable ways: it edits
without reading, it replaces a string that appears twice, it runs a command
that was never authorised, it assumes a path exists. Each of those failures
carries a lesson.

Here the failures are mined out of the trace and turned into *procedure
skills* - short rules that are injected into the next session's system
prompt. This is the capitalisation loop applied to real engineering work: the
session gets sharper because of what it got wrong, not merely because it got
stronger.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence

from .domains import classify_task, domain_lesson_rules
from .skills import SkillStore, SkillVersion

# Each rule: a signature to recognise the failure, and the discipline that
# prevents it next time.
LESSON_RULES: List[Dict[str, Any]] = [
    {
        "id": "read-before-edit",
        "match": r"old_string (not found|is ambiguous)|File does not exist",
        "title": "Read before editing",
        "body": (
            "Before editing, read the file first: Edit's old_string must match the file text verbatim "
            "and be unique in the file. If you see 'ambiguous' or 'not found', Grep for the text first, "
            "then retry with enough surrounding context; never reconstruct it from memory."
        ),
    },
    {
        "id": "verify-after-change",
        "match": r"Traceback|AssertionError|FAILED|test_.*failed",
        "title": "Prove changes with a check",
        "body": (
            "Verify every change: re-read the edited section, or run the project's test/build command, "
            "and confirm the output matches expectations before declaring success. When something fails, "
            "read the actual error before changing code; do not retry the same spot blindly."
        ),
    },
    {
        "id": "destructive-needs-seal",
        "match": r"destructive and was not authorised|Talos refuses",
        "title": "Seal before destroying",
        "body": (
            "Destructive actions (deleting, hard reset, pushing to a remote) require Talos's bronze seal "
            "from the Archon first, or use a read-only, reversible alternative "
            "(for example list read-only first and let the owner decide)."
        ),
    },
    {
        "id": "paths-exist",
        "match": r"No such file or directory|Path does not exist|not found in path",
        "title": "Confirm paths exist",
        "body": (
            "Confirm paths before acting: use Glob to find files and Grep to find content; never assume "
            "the directory layout. The working directory is the project root; relative paths resolve against it."
        ),
    },
    {
        "id": "command-shape",
        "match": r"command not found|No such file or directory: .*: not found|exit 127",
        "title": "Confirm commands exist",
        "body": (
            "Confirm a command exists in the project before running it: use Glob to find scripts, Read for "
            "shebangs and usage, and avoid guessing flags; in a non-interactive environment do not call "
            "commands that require a TTY."
        ),
    },
    {
        "id": "verify-tool-output",
        "match": r"timeout|timed out|ETIMEDOUT",
        "title": "Narrow scope on timeout",
        "body": (
            "When a command times out, narrow the scope first: cap output with flags, batch the work, "
            "or raise the timeout and rerun; do not repeat the same command that times out."
        ),
    },
]

# Domain packs (Blender, 3D games, backend) add their own failure signatures:
# a domain-specific mistake made once is carried into the next session too.
LESSON_RULES.extend(domain_lesson_rules())


@dataclass
class Lesson:
    id: str
    title: str
    body: str
    occurrences: int = 1
    signature: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "body": self.body,
            "occurrences": self.occurrences,
            "signature": self.signature,
        }


class LessonMiner:
    """Turns repeated failures in a session into durable procedure skills."""

    def __init__(self, skills: SkillStore):
        self.skills = skills

    def mine(self, events: List[Any], min_occurrences: int = 1) -> List[Lesson]:
        buckets: Dict[str, List[str]] = {}
        # Domain signatures are more specific than the general rules (e.g. a Godot
        # "Failed loading resource" line also matches the generic FAILED rule), so
        # they get first refusal on each failure.
        ordered_rules = sorted(LESSON_RULES, key=lambda rule: 0 if rule.get("domain") else 1)
        for event in events:
            if event.kind != "kernel.step":
                continue
            payload = event.payload or {}
            if payload.get("ok"):
                continue
            text = " ".join(str(payload.get(k) or "") for k in ("error", "output"))
            if not text.strip():
                continue
            for rule in ordered_rules:
                if re.search(rule["match"], text, re.IGNORECASE):
                    buckets.setdefault(rule["id"], []).append(text[:200])
                    break

        lessons: List[Lesson] = []
        for rule in LESSON_RULES:
            hits = buckets.get(rule["id"], [])
            if len(hits) < min_occurrences:
                continue
            lessons.append(
                Lesson(
                    id=rule["id"],
                    title=str(rule.get("title") or rule["id"]),
                    body=rule["body"],
                    occurrences=len(hits),
                    signature=hits[0],
                )
            )
        return lessons

    def promote(self, lessons: List[Lesson], source: str = "kernel") -> List[SkillVersion]:
        """Store lessons as procedure skills that later sessions will carry."""
        out: List[SkillVersion] = []
        for lesson in lessons:
            name = "lesson_%s" % lesson.id
            existing = self.skills.versions(name)
            version = (max(v.version for v in existing) + 1) if existing else 1
            skill = SkillVersion(
                name=name,
                version=version,
                kind="procedure",
                entry={"text": lesson.body, "title": lesson.title, "source": source},
                tests=[{"occurrences": lesson.occurrences}],
                notes="distilled from %d failure(s)" % lesson.occurrences,
            )
            self.skills.promote(skill)
            out.append(skill)
        return out

    def promote_task_procedure(self, procedure: Dict[str, Any], source: str = "kernel") -> Optional[SkillVersion]:
        """Store a task-class procedure as a versioned procedure skill.

        Returns None when the active version already carries the identical
        body, so running the same task twice does not churn versions.
        """
        task_class = str(procedure.get("task_class") or "")
        if not task_class:
            return None
        name = task_procedure_name(task_class)
        existing = self.skills.versions(name)
        if existing and str((existing[-1].entry or {}).get("text") or "") == str(procedure.get("body") or ""):
            return None
        version = (max(v.version for v in existing) + 1) if existing else 1
        skill = SkillVersion(
            name=name,
            version=version,
            kind="procedure",
            entry={
                "text": procedure.get("body", ""),
                "title": procedure.get("title", name),
                "task_class": task_class,
                "source": source,
                "files": list(procedure.get("files") or []),
                "tool_order": list(procedure.get("tool_order") or []),
            },
            tests=[{"steps": int(procedure.get("steps") or 0)}],
            notes="distilled from a passing %s session" % task_class,
        )
        self.skills.promote(skill)
        return skill


CHANGE_TOOLS = ("Write", "Edit", "MultiEdit")
_LOCAL_PATH_RE = re.compile(
    r"(?:/Users|/private/Users|/private/var|/var/folders|/tmp|/home)/[^\s\'\"`,;]+"
)
_MAX_FILE_NAMES = 6
_MAX_RECOVERY_NOTES = 3


def _safe_snippet(text: Any, limit: int = 110) -> str:
    """One-line, path-free excerpt suitable for a procedure body."""
    cleaned = _LOCAL_PATH_RE.sub("<path>", str(text or ""))
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > limit:
        cleaned = cleaned[: limit - 1].rstrip() + "…"
    return cleaned


def _base_name(args: Any) -> str:
    if not isinstance(args, dict):
        return ""
    raw = str(args.get("file_path") or args.get("path") or "")
    return raw.replace("\\", "/").rsplit("/", 1)[-1]


def procedure_from_steps(
    task: str, domain: str, steps: Sequence[Any], ok: bool
) -> Optional[Dict[str, Any]]:
    """Distill a task-class working procedure from a session that finished green.

    Only *successful* sessions teach a procedure: a failed trace would turn a
    dead end into advice. The procedure records the shape that actually worked
    in this class — files touched, the order tools were used in, which checks
    ran after the last edit, and which failures were recovered from — without
    copying task-specific values (measurements, names of the hidden oracle).
    """
    if not ok or not steps:
        return None
    task_class = classify_task(task, domain)

    successful = [step for step in steps if bool(getattr(step, "ok", False))]
    if not successful:
        return None

    files: List[str] = []
    for step in successful:
        if getattr(step, "tool", "") not in CHANGE_TOOLS:
            continue
        name = _base_name(getattr(step, "args", None))
        if name and name not in files:
            files.append(name)
    files = files[:_MAX_FILE_NAMES]

    order: List[str] = []
    for step in successful:
        tool = str(getattr(step, "tool", ""))
        if tool and tool not in order:
            order.append(tool)

    last_edit = -1
    for index, step in enumerate(steps):
        if bool(getattr(step, "ok", False)) and getattr(step, "tool", "") in CHANGE_TOOLS:
            last_edit = index
    verified: Dict[str, int] = {}
    if last_edit >= 0:
        for step in steps[last_edit + 1 :]:
            if bool(getattr(step, "ok", False)):
                tool = str(getattr(step, "tool", ""))
                if tool:
                    verified[tool] = verified.get(tool, 0) + 1

    notes: List[str] = []
    seen_tools: List[str] = []
    failure_samples: Dict[str, str] = {}
    failed_counts: Dict[str, int] = {}
    recovered_tools: List[str] = []
    for step in steps:
        tool = str(getattr(step, "tool", ""))
        if not tool:
            continue
        if tool not in seen_tools:
            seen_tools.append(tool)
        if bool(getattr(step, "ok", False)):
            if failure_samples.get(tool) is not None and tool not in recovered_tools:
                recovered_tools.append(tool)
            continue
        failed_counts[tool] = failed_counts.get(tool, 0) + 1
        if tool not in failure_samples:
            detail = _safe_snippet(getattr(step, "error", "") or getattr(step, "output", ""))
            failure_samples[tool] = detail
    for tool in seen_tools:
        if tool not in recovered_tools:
            continue
        sample = failure_samples.get(tool) or ""
        note = "%s failed %d time(s) then succeeded" % (tool, failed_counts.get(tool, 1))
        if sample:
            note += " (first error: %s)" % sample
        notes.append(note)
    notes = notes[:_MAX_RECOVERY_NOTES]

    parts: List[str] = []
    if files:
        parts.append("Files changed: %s." % ", ".join(files))
    if order:
        parts.append("Working order: %s." % " -> ".join(order))
    if verified:
        parts.append(
            "After the last edit the run verified with %s before declaring done."
            % ", ".join("%s x%d" % (tool, count) for tool, count in verified.items())
        )
    if notes:
        parts.append("Recovered mid-run: %s." % "; ".join(notes))
    parts.append(
        "Follow that order: make the change, run the verification check, and only declare done once it passes."
    )
    body = " ".join(parts)
    return {
        "task_class": task_class,
        "title": "Working procedure for %s" % task_class,
        "body": body,
        "files": files,
        "tool_order": order,
        "verified_with": verified,
        "steps": len(successful),
    }


def task_procedure_name(task_class: str) -> str:
    return "taskclass_%s" % re.sub(r"[^A-Za-z0-9]+", "_", task_class).strip("_")


def procedures_text(skills: SkillStore, limit: int = 12, task_class: str = "") -> str:
    """Render active procedure skills as instructions for the next session."""
    lines: List[str] = []
    for name, skill in sorted(skills.all_active().items()):
        if skill.kind != "procedure":
            continue
        entry = skill.entry or {}
        body = str(entry.get("text") or "").strip()
        if not body:
            continue
        # A task-class procedure only makes sense in a session of that class;
        # generic discipline lessons (no task_class) apply everywhere.
        wanted = str(entry.get("task_class") or "")
        if wanted and wanted != task_class:
            continue
        lines.append("- %s: %s" % (entry.get("title") or name, body))
        if len(lines) >= limit:
            break
    return "\n".join(lines)

def skill_fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
