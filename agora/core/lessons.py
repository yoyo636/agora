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
from typing import Any, Dict, List, Optional

from .domains import domain_lesson_rules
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


def procedures_text(skills: SkillStore, limit: int = 12) -> str:
    """Render active procedure skills as instructions for the next session."""
    lines: List[str] = []
    for name, skill in sorted(skills.all_active().items()):
        if skill.kind != "procedure":
            continue
        entry = skill.entry or {}
        body = str(entry.get("text") or "").strip()
        if not body:
            continue
        lines.append("- %s: %s" % (entry.get("title") or name, body))
        if len(lines) >= limit:
            break
    return "\n".join(lines)


def skill_fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
