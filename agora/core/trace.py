"""Append-only, hash-chained event ledger.

Every meaningful thing the agent does lands here first. The chain makes the
history tamper-evident, which is what lets a later round trust its own past
and later lets a third party audit it.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .util import append_jsonl, digest, ensure_dir, now

GENESIS = "0" * 64


@dataclass
class Event:
    seq: int
    ts: float
    kind: str
    payload: Dict[str, Any] = field(default_factory=dict)
    prev: str = GENESIS
    hash: str = ""


class TraceLedger:
    def __init__(self, path: Path):
        self.path = Path(path)
        ensure_dir(self.path.parent)
        self._events: List[Event] = []
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                self._events.append(Event(**json.loads(line)))
            except (ValueError, TypeError):
                continue

    def append(self, kind: str, payload: Optional[Dict[str, Any]] = None) -> Event:
        prev = self._events[-1].hash if self._events else GENESIS
        body = {
            "seq": len(self._events) + 1,
            "ts": now(),
            "kind": kind,
            "payload": payload or {},
            "prev": prev,
        }
        body["hash"] = digest(body)
        event = Event(**body)
        self._events.append(event)
        append_jsonl(self.path, asdict(event))
        return event

    def events(self, kind: Optional[str] = None) -> List[Event]:
        if kind is None:
            return list(self._events)
        return [e for e in self._events if e.kind == kind]

    def count(self, kind: Optional[str] = None) -> int:
        return len(self.events(kind))

    def verify(self) -> bool:
        prev = GENESIS
        for e in self._events:
            body = {"seq": e.seq, "ts": e.ts, "kind": e.kind, "payload": e.payload, "prev": prev}
            if e.prev != prev or digest(body) != e.hash:
                return False
            prev = e.hash
        return True

    def replay(self) -> List[Dict[str, Any]]:
        return [asdict(e) for e in self._events]

    def friction(self) -> List[Dict[str, Any]]:
        """Signals that something was missing, hard, or broken.

        Replays (regression runs) are excluded: re-running a known case and
        failing is the suite's job, not a gap in the agent's capabilities.
        """
        out = []
        for e in self._events:
            if e.payload.get("replay"):
                continue
            if e.kind == "tool.needed":
                out.append({"reason": "missing_capability", "capability": e.payload.get("capability"), "task": e.payload.get("task"), "seq": e.seq})
            elif e.kind == "tool.failed":
                out.append({"reason": "tool_failure", "capability": e.payload.get("capability"), "tool": e.payload.get("tool"), "error": e.payload.get("error"), "task": e.payload.get("task"), "seq": e.seq})
            elif e.kind == "task.failed":
                out.append({"reason": "task_failure", "capability": e.payload.get("capability"), "task": e.payload.get("task"), "error": e.payload.get("error"), "seq": e.seq})
        return out
