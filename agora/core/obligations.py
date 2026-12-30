"""Obligation ledger.

The atomic unit here is not a task but a promise: who owes what to whom, by
when, and with what evidence. Obligations outlive sessions, which is what
lets the agent carry a thread across weeks.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .util import append_jsonl, ensure_dir, now, read_jsonl


@dataclass
class Obligation:
    id: str
    promisor: str
    promisee: str
    deliverable: str
    due: Optional[float] = None
    status: str = "open"  # open | met | breached | renegotiated | cancelled
    evidence: str = ""
    notes: List[str] = field(default_factory=list)
    created_at: float = field(default_factory=now)
    created_by: str = "human"

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


class ObligationLedger:
    def __init__(self, path: Path):
        self.path = Path(path)
        ensure_dir(self.path.parent)

    def _rows(self) -> List[Dict[str, Any]]:
        """Latest record per id wins: the log is append-only, state is folded."""
        latest: Dict[str, Dict[str, Any]] = {}
        order: List[str] = []
        for row in read_jsonl(self.path):
            key = row.get("id") or str(len(order))
            if key not in latest:
                order.append(key)
            latest[key] = row
        return [latest[k] for k in order]

    def _append(self, row: Dict[str, Any]) -> None:
        append_jsonl(self.path, row)

    def add(self, obligation: Obligation) -> Obligation:
        self._append(obligation.as_dict())
        return obligation

    def obligations(self, status: Optional[str] = None) -> List[Obligation]:
        out = []
        for row in self._rows():
            if status and row.get("status") != status:
                continue
            out.append(Obligation(**{k: v for k, v in row.items() if k in Obligation.__dataclass_fields__}))
        return out

    def get(self, obligation_id: str) -> Optional[Obligation]:
        for obligation in self.obligations():
            if obligation.id == obligation_id:
                return obligation
        return None

    def settle(self, obligation_id: str, evidence: str, status: str = "met") -> Optional[Obligation]:
        obligation = self.get(obligation_id)
        if obligation is None:
            return None
        obligation.status = status
        obligation.evidence = evidence
        self._append(obligation.as_dict())
        return obligation

    def renegotiate(self, obligation_id: str, due: Optional[float], note: str) -> Optional[Obligation]:
        obligation = self.get(obligation_id)
        if obligation is None:
            return None
        obligation.due = due
        obligation.status = "renegotiated"
        obligation.notes.append(note)
        self._append(obligation.as_dict())
        return obligation

    def check_breaches(self, at: Optional[float] = None) -> List[Obligation]:
        at = at if at is not None else now()
        breached = []
        for row in self._rows():
            due = row.get("due")
            if row.get("status") == "open" and due is not None and due < at:
                row["status"] = "breached"
                row.setdefault("notes", []).append("due passed")
                self._append(row)
                breached.append(Obligation(**{k: v for k, v in row.items() if k in Obligation.__dataclass_fields__}))
        return breached

    def due_within(self, days: float, at: Optional[float] = None) -> List[Obligation]:
        at = at if at is not None else now()
        horizon = at + days * 86400
        out = []
        for row in self._rows():
            if row.get("status") != "open":
                continue
            due = row.get("due")
            if due is not None and at <= due <= horizon:
                out.append(Obligation(**{k: v for k, v in row.items() if k in Obligation.__dataclass_fields__}))
        return out
