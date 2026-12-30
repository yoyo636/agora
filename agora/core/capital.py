"""The capital book.

Capitalization is the name for one round of the loop: friction is distilled
into a candidate capability, the candidate is proven against the regression
suite, and either it is promoted or it is rejected. Capital is the stock of
proven, reusable capability; the point of repeating the cycle is that this
stock compounds rather than merely grows.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .util import append_jsonl, ensure_dir, now, read_json, read_jsonl


@dataclass
class Asset:
    """A promoted capability that earned its place."""

    name: str
    kind: str
    capability: str
    version: int
    uses: int = 0
    successes: int = 0
    failures: int = 0
    created_at: float = field(default_factory=now)
    last_used: float = field(default_factory=now)

    @property
    def success_rate(self) -> float:
        total = self.uses
        return self.successes / total if total else 0.0

    def as_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["success_rate"] = round(self.success_rate, 4)
        data["value"] = round(self.value, 4)
        return data

    @property
    def value(self) -> float:
        """Value of an asset: reuse multiplied by proven reliability."""
        return self.uses * (0.5 + 0.5 * self.success_rate)


@dataclass
class CycleReport:
    round: int
    gaps_found: int = 0
    gap: str = ""
    action: str = "noop"  # promoted | rejected | rollback | noop
    detail: Dict[str, Any] = field(default_factory=dict)
    capital_before: float = 0.0
    capital_after: float = 0.0
    capability_index: float = 0.0
    ts: float = field(default_factory=now)

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


class CapitalBook:
    def __init__(self, root: Path):
        self.root = Path(root)
        ensure_dir(self.root)
        self._assets_path = self.root / "assets.json"
        self._rounds_path = self.root / "rounds.jsonl"

    # assets -------------------------------------------------------------
    def _assets(self) -> Dict[str, Asset]:
        raw = read_json(self._assets_path, {}) or {}
        return {k: Asset(**{kk: vv for kk, vv in v.items() if kk in Asset.__dataclass_fields__}) for k, v in raw.items()}

    def _save_assets(self, assets: Dict[str, Asset]) -> None:
        write_json_safe(self._assets_path, {k: v.as_dict() for k, v in assets.items()})

    def assets(self) -> Dict[str, Asset]:
        return self._assets()

    def register(self, asset: Asset) -> Asset:
        assets = self._assets()
        assets["%s@%d" % (asset.name, asset.version)] = asset
        self._save_assets(assets)
        return asset

    def record_use(self, name: str, version: int, ok: bool) -> Optional[Asset]:
        assets = self._assets()
        key = "%s@%d" % (name, version)
        asset = assets.get(key)
        if asset is None:
            return None
        asset.uses += 1
        if ok:
            asset.successes += 1
        else:
            asset.failures += 1
        asset.last_used = now()
        self._save_assets(assets)
        return asset

    # metrics ------------------------------------------------------------
    def capital(self) -> float:
        return sum(asset.value for asset in self._assets().values())

    def capability_index(self, tasks_total: int, tasks_solved: int) -> float:
        if tasks_total <= 0:
            return 0.0
        return tasks_solved / tasks_total

    # rounds -------------------------------------------------------------
    def rounds(self) -> List[Dict[str, Any]]:
        return read_jsonl(self._rounds_path)

    def next_round(self) -> int:
        return len(self.rounds()) + 1

    def record_round(self, report: CycleReport) -> CycleReport:
        append_jsonl(self._rounds_path, report.as_dict())
        return report


def write_json_safe(path: Path, obj: Any) -> None:
    from .util import write_json

    write_json(path, obj)
