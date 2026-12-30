"""Memory the user owns.

Items are reviewable, editable and forgettable. Forgetting keeps a tombstone
so the ledger stays auditable without keeping the content.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .util import append_jsonl, ensure_dir, now, read_jsonl


@dataclass
class MemoryItem:
    id: str
    kind: str = "note"
    text: str = ""
    source: str = ""
    importance: float = 0.5
    ttl: Optional[float] = None
    pinned: bool = False
    deleted: bool = False
    created_at: float = field(default_factory=now)
    last_used: float = field(default_factory=now)

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


class MemoryStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        ensure_dir(self.path.parent)
        self._log_path = self.path.with_suffix(".log.jsonl")

    def _items(self) -> List[MemoryItem]:
        """Latest record per id wins: the log is append-only, state is folded."""
        latest: Dict[str, MemoryItem] = {}
        order: List[str] = []
        for row in read_jsonl(self._log_path):
            item = MemoryItem(**{k: v for k, v in row.items() if k in MemoryItem.__dataclass_fields__})
            if item.id not in latest:
                order.append(item.id)
            latest[item.id] = item
        return [latest[i] for i in order]

    def _append(self, item: MemoryItem) -> None:
        append_jsonl(self._log_path, item.as_dict())

    def add(self, item: MemoryItem) -> MemoryItem:
        self._append(item)
        return item

    def list(self, include_deleted: bool = False) -> List[MemoryItem]:
        items = self._items()
        if not include_deleted:
            items = [i for i in items if not i.deleted]
        return items

    def get(self, item_id: str) -> Optional[MemoryItem]:
        for item in self._items():
            if item.id == item_id:
                return item
        return None

    def edit(self, item_id: str, text: str) -> Optional[MemoryItem]:
        item = self.get(item_id)
        if item is None or item.deleted:
            return None
        item.text = text
        item.last_used = now()
        self._append(item)
        return item

    def forget(self, item_id: str) -> Optional[MemoryItem]:
        item = self.get(item_id)
        if item is None:
            return None
        item.deleted = True
        item.text = ""
        item.last_used = now()
        self._append(item)
        return item

    def pin(self, item_id: str, pinned: bool = True) -> Optional[MemoryItem]:
        item = self.get(item_id)
        if item is None:
            return None
        item.pinned = pinned
        self._append(item)
        return item

    def search(self, query: str, limit: int = 5) -> List[MemoryItem]:
        terms = [t for t in query.lower().split() if t]
        scored = []
        for item in self.list():
            if item.pinned:
                score = 10.0
            else:
                text = item.text.lower()
                score = sum(1.0 for t in terms if t in text) + item.importance
            if score > 0:
                scored.append((score, item))
        scored.sort(key=lambda pair: -pair[0])
        return [item for _, item in scored[:limit]]
