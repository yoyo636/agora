"""Skills are code, not prose.

A skill is a versioned, hashed, testable artifact. Versioning is what makes
capitalization possible: a round can propose v2, prove it does not regress
anything, promote it, and later roll back to v1 if the world changes.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .util import digest, ensure_dir, now, read_json, write_json


@dataclass
class SkillVersion:
    name: str
    version: int
    kind: str = "tool"  # tool | procedure | policy
    entry: Dict[str, Any] = field(default_factory=dict)
    tests: List[Dict[str, Any]] = field(default_factory=list)
    notes: str = ""
    author: str = "agora"
    created_at: float = field(default_factory=now)
    hash: str = ""

    def compute_hash(self) -> str:
        return digest(
            {
                "name": self.name,
                "version": self.version,
                "kind": self.kind,
                "entry": self.entry,
                "tests": self.tests,
            }
        )

    def as_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["hash"] = self.hash or self.compute_hash()
        return data


class SkillStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        ensure_dir(self.root)
        self._index_path = self.root / "index.json"
        self._history_path = self.root / "history.jsonl"

    def _index(self) -> Dict[str, Any]:
        return read_json(self._index_path, {"active": {}, "rolled_back": []}) or {"active": {}, "rolled_back": []}

    def _save_index(self, index: Dict[str, Any]) -> None:
        write_json(self._index_path, index)

    def versions(self, name: str) -> List[SkillVersion]:
        out = []
        for meta in sorted((self.root / name).glob("v*.json")):
            data = read_json(meta, {}) or {}
            data.pop("hash", None)
            out.append(SkillVersion(**{k: v for k, v in data.items() if k in SkillVersion.__dataclass_fields__}))
        return out

    def latest(self, name: str) -> Optional[SkillVersion]:
        index = self._index()
        active = index.get("active", {}).get(name)
        if active is None:
            versions = self.versions(name)
            return max(versions, key=lambda v: v.version) if versions else None
        versions = [v for v in self.versions(name) if v.version == active]
        return versions[0] if versions else None

    def all_active(self) -> Dict[str, SkillVersion]:
        out = {}
        for name in self._index().get("active", {}):
            skill = self.latest(name)
            if skill is not None:
                out[name] = skill
        return out

    def promote(self, skill: SkillVersion) -> SkillVersion:
        skill.hash = skill.compute_hash()
        d = ensure_dir(self.root / skill.name)
        write_json(d / ("v%d.json" % skill.version), skill.as_dict())
        index = self._index()
        index.setdefault("active", {})[skill.name] = skill.version
        index.setdefault("rolled_back", [])
        self._save_index(index)
        self._history({"action": "promote", "name": skill.name, "version": skill.version, "hash": skill.hash})
        return skill

    def rollback(self, name: str, to_version: Optional[int] = None) -> Optional[SkillVersion]:
        versions = self.versions(name)
        if not versions:
            return None
        index = self._index()
        current = index.get("active", {}).get(name)
        if to_version is None:
            older = [v for v in versions if current is None or v.version < current]
            if not older:
                return None
            to_version = max(older, key=lambda v: v.version).version
        index.setdefault("active", {})[name] = to_version
        index.setdefault("rolled_back", []).append({"name": name, "from": current, "to": to_version, "ts": now()})
        self._save_index(index)
        self._history({"action": "rollback", "name": name, "from": current, "to": to_version})
        target = [v for v in versions if v.version == to_version]
        return target[0] if target else None

    def deactivate(self, name: str) -> bool:
        index = self._index()
        current = index.get("active", {}).pop(name, None)
        if current is None:
            return False
        index.setdefault("rolled_back", []).append({"name": name, "from": current, "to": None, "ts": now()})
        self._save_index(index)
        self._history({"action": "deactivate", "name": name, "from": current})
        return True

    def _history(self, entry: Dict[str, Any]) -> None:
        from .util import append_jsonl

        append_jsonl(self._history_path, entry)

    def history(self) -> List[Dict[str, Any]]:
        from .util import read_jsonl

        return read_jsonl(self._history_path)
