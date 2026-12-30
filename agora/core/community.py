"""Community layer.

A single agent compounding alone is a productivity story. The same machinery,
once several agents share a capability market and a regression suite, becomes
a community: capabilities are published, verified by other members' traffic,
and reputation follows who actually delivers.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .util import append_jsonl, ensure_dir, now, read_json, read_jsonl, write_json

@dataclass
class Member:
    name: str
    joined_at: float = field(default_factory=now)
    reputation: float = 0.0
    published: List[str] = field(default_factory=list)
    reused: List[str] = field(default_factory=list)
    deliveries: int = 0
    failures: int = 0

    @property
    def reliability(self) -> float:
        total = self.deliveries + self.failures
        return self.deliveries / total if total else 0.0

    def as_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["reliability"] = round(self.reliability, 4)
        return data


@dataclass
class Listing:
    skill: str
    version: int
    owner: str
    capability: str
    published_at: float = field(default_factory=now)
    trust: float = 0.0
    installs: int = 0
    failures: int = 0
    quarantined: bool = False
    quarantine_reason: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


class Community:
    def __init__(self, root: Path):
        self.root = Path(root)
        ensure_dir(self.root)
        self._members_path = self.root / "members.json"
        self._market_path = self.root / "market.json"
        self._shared_path = self.root / "shared_memory.jsonl"
        self._events_path = self.root / "events.jsonl"

    # members ------------------------------------------------------------
    def members(self) -> Dict[str, Member]:
        raw = read_json(self._members_path, {}) or {}
        out = {}
        for name, data in raw.items():
            out[name] = Member(**{k: v for k, v in data.items() if k in Member.__dataclass_fields__})
        return out

    def join(self, name: str) -> Member:
        members = self.members()
        if name not in members:
            members[name] = Member(name=name)
            self._save_members(members)
            self._event("member.join", {"name": name})
        return members[name]

    def _save_members(self, members: Dict[str, Member]) -> None:
        write_json(self._members_path, {k: v.as_dict() for k, v in members.items()})

    def record_delivery(self, name: str, skill: str, ok: bool) -> None:
        members = self.members()
        member = members.get(name)
        if member is None:
            member = self.join(name)
        if ok:
            member.deliveries += 1
            if skill not in member.reused:
                member.reused.append(skill)
            member.reputation += 1.0 + member.reliability
        else:
            member.failures += 1
            member.reputation = max(0.0, member.reputation - 1.5)
        self._save_members(members)
        self._event("member.delivery", {"name": name, "skill": skill, "ok": ok})

    # market -------------------------------------------------------------
    def _market(self) -> Dict[str, Any]:
        return read_json(self._market_path, {}) or {}

    def publish(self, owner: str, skill: str, version: int, capability: str) -> Listing:
        members = self.members()
        member = members.get(owner) or self.join(owner)
        market = self._market()
        listing = Listing(
            skill=skill,
            version=version,
            owner=owner,
            capability=capability,
            trust=min(1.0, member.reliability if member.reliability else 0.5),
        )
        market["%s@%d" % (skill, version)] = listing.as_dict()
        write_json(self._market_path, market)
        if skill not in member.published:
            member.published.append(skill)
        self._save_members(members)
        self._event("market.publish", listing.as_dict())
        return listing

    def listings(self) -> List[Listing]:
        out = []
        for key, data in self._market().items():
            out.append(Listing(**{k: v for k, v in data.items() if k in Listing.__dataclass_fields__}))
        return out

    def withdraw(self, owner: str, skill: str) -> bool:
        market = self._market()
        removed = False
        for key in list(market.keys()):
            if market[key].get("owner") == owner and market[key].get("skill") == skill:
                del market[key]
                removed = True
        write_json(self._market_path, market)
        if removed:
            self._event("market.withdraw", {"owner": owner, "skill": skill})
        return removed

    def install(self, skill: str, version: int) -> Optional[Listing]:
        market = self._market()
        data = market.get("%s@%d" % (skill, version))
        if data is None:
            return None
        listing = Listing(**{k: v for k, v in data.items() if k in Listing.__dataclass_fields__})
        listing.installs += 1
        market["%s@%d" % (skill, version)] = listing.as_dict()
        write_json(self._market_path, market)
        return listing

    # shared artifacts ----------------------------------------------------
    def publish_artifact(self, owner: str, skill: str, version: int, tool: Any) -> Dict[str, Any]:
        """Put the actual code of a capability into the shared market."""
        d = ensure_dir(self.root / "artifacts" / skill)
        (d / ("v%d.py" % version)).write_text(tool.source, encoding="utf-8")
        write_json(d / ("v%d.json" % version), tool.as_dict())
        meta = {
            "skill": skill,
            "version": version,
            "owner": owner,
            "capability": tool.capabilities[0] if getattr(tool, "capabilities", None) else "",
            "published_at": now(),
        }
        write_json(d / ("v%d.meta.json" % version), meta)
        self._event("market.artifact", meta)
        return meta

    def install_artifact(self, skill: str, version: int, registry: Any) -> Any:
        """Pull a capability out of the shared market into a local registry."""
        from .tools import Tool

        d = self.root / "artifacts" / skill
        meta = read_json(d / ("v%d.meta.json" % version), None)
        data = read_json(d / ("v%d.json" % version), None)
        source = d / ("v%d.py" % version)
        if not meta or not data or not source.exists():
            return None
        tool = Tool(
            name=data.get("name", skill),
            version=data.get("version", version),
            source=source.read_text(encoding="utf-8"),
            capabilities=data.get("capabilities", []),
            args_schema=data.get("args_schema", {}),
            origin="community",
        )
        registry.add(tool)
        self._event("market.install", {"skill": skill, "version": version})
        return tool

    def publisher_of(self, skill: str, version: int = 1) -> Optional[str]:
        """Who published this capability."""
        meta = read_json(self.root / "artifacts" / skill / ("v%d.meta.json" % version), None)
        if meta:
            return meta.get("owner")
        for listing in self.listings():
            if listing.skill == skill and listing.version == version:
                return listing.owner
        return None

    def artifacts(self) -> List[Dict[str, Any]]:
        out = []
        base = self.root / "artifacts"
        if not base.exists():
            return out
        for skill_dir in base.iterdir():
            if not skill_dir.is_dir():
                continue
            for meta_file in sorted(skill_dir.glob("*.meta.json")):
                meta = read_json(meta_file, {}) or {}
                if meta:
                    out.append(meta)
        return out

    # shared suite --------------------------------------------------------
    def publish_suite(self, owner: str, capability: str, cases: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Publish the proof cases for a capability so others can check it."""
        d = ensure_dir(self.root / "suite" / capability)
        payload = {"owner": owner, "capability": capability, "cases": cases, "published_at": now()}
        write_json(d / ("%s.json" % owner), payload)
        self._event("suite.publish", {"owner": owner, "capability": capability, "cases": len(cases)})
        return payload

    def shared_suite(self, capability: str = "") -> List[Dict[str, Any]]:
        """All proof cases known to the community."""
        out: List[Dict[str, Any]] = []
        base = self.root / "suite"
        if not base.exists():
            return out
        for cap_dir in sorted(base.iterdir()):
            if not cap_dir.is_dir():
                continue
            if capability and cap_dir.name != capability:
                continue
            for case_file in sorted(cap_dir.glob("*.json")):
                payload = read_json(case_file, {}) or {}
                for case in payload.get("cases", []):
                    entry = dict(case)
                    entry["capability"] = payload.get("capability", cap_dir.name)
                    entry["owner"] = payload.get("owner", case_file.stem)
                    out.append(entry)
        return out

    # quarantine ---------------------------------------------------------
    def quarantine(self, skill: str, version: int, reason: str) -> bool:
        market = self._market()
        key = "%s@%d" % (skill, version)
        listing = market.get(key)
        if listing is None:
            return False
        listing["quarantined"] = True
        listing["quarantine_reason"] = reason
        market[key] = listing
        write_json(self._market_path, market)
        self._event("market.quarantine", {"skill": skill, "version": version, "reason": reason})
        return True

    def is_quarantined(self, skill: str, version: int = 1) -> bool:
        listing = self._market().get("%s@%d" % (skill, version))
        return bool(listing and listing.get("quarantined"))

    def quarantined(self) -> List[Dict[str, Any]]:
        return [l.as_dict() for l in self.listings() if l.quarantined]

    # health -------------------------------------------------------------
    def record_health(self, owner: str, capability: str, passed: int, failed: int) -> None:
        path = self.root / "health.json"
        data = read_json(path, {}) or {}
        key = "%s::%s" % (owner, capability)
        record = data.get(key, {"owner": owner, "capability": capability, "passed": 0, "failed": 0})
        record["passed"] = record.get("passed", 0) + passed
        record["failed"] = record.get("failed", 0) + failed
        record["ts"] = now()
        data[key] = record
        write_json(path, data)

    def health(self) -> Dict[str, Dict[str, Any]]:
        data = read_json(self.root / "health.json", {}) or {}
        for record in data.values():
            total = record.get("passed", 0) + record.get("failed", 0)
            record["rate"] = round(record.get("passed", 0) / total, 4) if total else 0.0
        return data

    def unhealthy_members(self, threshold: float = 0.8) -> List[str]:
        out = []
        for record in self.health().values():
            total = record.get("passed", 0) + record.get("failed", 0)
            if total and record.get("rate", 0.0) < threshold:
                if record.get("owner") not in out:
                    out.append(record.get("owner"))
        return out

    # settlement and governance -------------------------------------------
    def compute_score(self, member: str) -> Dict[str, Any]:
        """What a member has actually contributed to the community."""
        members = self.members()
        profile = members.get(member)
        health = self.health()
        mine = [r for r in health.values() if r.get("owner") == member]
        total = sum(r.get("passed", 0) + r.get("failed", 0) for r in mine)
        passed = sum(r.get("passed", 0) for r in mine)
        rate = (passed / total) if total else 0.0
        shared = len([m for m in self.shared_memories() if m.get("author") == member])
        published = len(profile.published) if profile else 0
        deliveries = profile.deliveries if profile else 0
        failures = profile.failures if profile else 0
        score = (
            deliveries * 2.0
            + published * 3.0
            + shared * 1.0
            + rate * 10.0
            - failures * 3.0
        )
        return {
            "member": member,
            "score": round(score, 4),
            "deliveries": deliveries,
            "failures": failures,
            "published": published,
            "shared_memories": shared,
            "health_rate": round(rate, 4),
        }

    def settle(self, member: str) -> Dict[str, Any]:
        record = self.compute_score(member)
        record["ts"] = now()
        append_jsonl(self.root / "settlements.jsonl", record)
        self._event("community.settle", record)
        return record

    def settlements(self) -> List[Dict[str, Any]]:
        return read_jsonl(self.root / "settlements.jsonl")

    def leaderboard(self) -> List[Dict[str, Any]]:
        scores = [self.compute_score(name) for name in self.members().keys()]
        scores.sort(key=lambda row: -row["score"])
        return scores

    def governance_report(self) -> Dict[str, Any]:
        return {
            "members": len(self.members()),
            "quarantined": self.quarantined(),
            "unhealthy": self.unhealthy_members(),
            "unsettled": sorted(set(self.members().keys()) - {r["member"] for r in self.settlements()}),
            "leaderboard": self.leaderboard(),
        }

    # shared memory ------------------------------------------------------
    def remember(self, author: str, text: str, tags: Optional[List[str]] = None) -> None:
        entry = {"author": author, "text": text, "tags": tags or [], "ts": now()}
        append_jsonl(self._shared_path, entry)
        self._event("memory.share", entry)

    def shared_memories(self) -> List[Dict[str, Any]]:
        return read_jsonl(self._shared_path)

    # events -------------------------------------------------------------
    def _event(self, kind: str, payload: Dict[str, Any]) -> None:
        append_jsonl(self._events_path, {"ts": now(), "kind": kind, "payload": payload})

    def events(self) -> List[Dict[str, Any]]:
        return read_jsonl(self._events_path)
