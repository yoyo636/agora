"""Long-horizon goals.

A goal is not a task. It outlives sessions, has a budget, and is advanced by
the agent itself over weeks or months. This is where autonomy stops being a
single command and becomes a standing mandate with limits.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .util import append_jsonl, ensure_dir, now, read_jsonl


@dataclass
class Goal:
    id: str
    title: str
    intent: str = ""
    milestones: List[str] = field(default_factory=list)
    done: List[str] = field(default_factory=list)
    status: str = "active"  # active | paused | achieved | abandoned
    autonomy: int = 1  # L0..L4, see SPEC section 3
    budget: float = 0.0
    spent: float = 0.0
    grant_id: str = ""
    progress: float = 0.0
    notes: List[str] = field(default_factory=list)
    created_at: float = field(default_factory=now)
    updated_at: float = field(default_factory=now)

    @property
    def remaining(self) -> List[str]:
        return [m for m in self.milestones if m not in self.done]

    def as_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["remaining"] = self.remaining
        return data


@dataclass
class StepOutcome:
    goal_id: str
    milestone: str
    ok: bool
    detail: str = ""
    deferred: bool = False
    refused: bool = False
    cost: float = 0.0
    ts: float = field(default_factory=now)

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


class GoalBook:
    """Append-only store of goals and the steps taken on them."""

    def __init__(self, path: Path):
        self.path = Path(path)
        ensure_dir(self.path.parent)

    def _rows(self) -> List[Dict[str, Any]]:
        return read_jsonl(self.path)

    def _append(self, row: Dict[str, Any]) -> None:
        append_jsonl(self.path, row)

    def add(self, goal: Goal) -> Goal:
        self._append({"kind": "goal", "goal": goal.as_dict(), "ts": now()})
        return goal

    def _fold(self) -> Dict[str, Goal]:
        latest: Dict[str, Goal] = {}
        order: List[str] = []
        for row in self._rows():
            if row.get("kind") != "goal":
                continue
            data = row["goal"]
            if data["id"] not in latest:
                order.append(data["id"])
            latest[data["id"]] = Goal(**{k: v for k, v in data.items() if k in Goal.__dataclass_fields__})
        return {key: latest[key] for key in order}

    def goals(self, status: Optional[str] = None) -> List[Goal]:
        goals = list(self._fold().values())
        if status:
            goals = [g for g in goals if g.status == status]
        return goals

    def get(self, goal_id: str) -> Optional[Goal]:
        return self._fold().get(goal_id)

    def save(self, goal: Goal) -> Goal:
        goal.updated_at = now()
        total = len(goal.milestones) or 1
        goal.progress = round(len(goal.done) / total, 4)
        self._append({"kind": "goal", "goal": goal.as_dict(), "ts": goal.updated_at})
        return goal

    def complete_milestone(self, goal: Goal, milestone: str, cost: float = 0.0) -> Goal:
        if milestone not in goal.done:
            goal.done.append(milestone)
        goal.spent = round(goal.spent + cost, 4)
        return self.save(goal)

    def pause(self, goal: Goal, reason: str) -> Goal:
        goal.status = "paused"
        goal.notes.append(reason)
        return self.save(goal)

    def close(self, goal: Goal, status: str, note: str = "") -> Goal:
        goal.status = status
        if note:
            goal.notes.append(note)
        return self.save(goal)

    def record_step(self, outcome: StepOutcome) -> None:
        self._append({"kind": "step", "step": outcome.as_dict(), "ts": outcome.ts})
