"""Regression suite.

Every successful task leaves a case behind. A candidate capability is only
promoted if it keeps the whole suite green, which is the difference between
an agent that learns and an agent that erodes.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .util import append_jsonl, ensure_dir, now, read_jsonl


@dataclass
class Case:
    id: str
    task: str
    expect: Dict[str, Any] = field(default_factory=dict)
    source: str = ""
    created_at: float = field(default_factory=now)

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Report:
    total: int = 0
    passed: int = 0
    failed: int = 0
    failures: List[Dict[str, Any]] = field(default_factory=list)
    cases: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.failed == 0

    def as_dict(self) -> Dict[str, Any]:
        return {
            "total": self.total,
            "passed": self.passed,
            "failed": self.failed,
            "failures": self.failures,
        }


class RegressionSuite:
    def __init__(self, path: Path):
        self.path = Path(path)
        ensure_dir(self.path.parent)

    def add(self, case: Case) -> Case:
        append_jsonl(self.path, case.as_dict())
        return case

    def cases(self) -> List[Case]:
        out = []
        for row in read_jsonl(self.path):
            out.append(Case(**{k: v for k, v in row.items() if k in Case.__dataclass_fields__}))
        return out

    def run(self, executor: Callable[[Case], Dict[str, Any]]) -> Report:
        report = Report()
        for case in self.cases():
            report.total += 1
            try:
                outcome = executor(case)
            except Exception as exc:  # a broken executor is a failure, not a crash
                outcome = {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}
            ok = bool(outcome.get("ok"))
            report.cases.append({"id": case.id, "ok": ok, "outcome": outcome})
            if ok:
                report.passed += 1
            else:
                report.failed += 1
                report.failures.append({"id": case.id, "task": case.task, "outcome": outcome})
        return report

    def snapshot(self) -> List[Dict[str, Any]]:
        return [c.as_dict() for c in self.cases()]
