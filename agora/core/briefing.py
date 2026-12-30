"""Decision brief and refusal engine.

Two halves of the same idea: the agent's job is not to do as much as possible,
it is to spend the human's attention on the few things that actually need a
human. So the agent must be able to *refuse* work, and it must hand the human
a short list of decisions instead of a long list of finished chores.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .util import append_jsonl, ensure_dir, now, read_json, read_jsonl, write_json

DEFAULT_POLICY: Dict[str, Any] = {
    "max_auto_cost": 1.0,
    "decline_patterns": [],
    "defer_patterns": [],
    "high_risk_keywords": ["删除", "发邮件", "发送邮件", "付款", "转账", "publish", "deploy", "外发", "退款"],
    "min_auto_value": 0.1,
    "lookahead_days": 7.0,
}

RESPONSES = ("approve", "reject", "defer", "done")


@dataclass
class Refusal:
    action: str
    decision: str  # act | defer | decline
    reason: str = ""
    rule: str = ""
    cost: float = 0.0
    alternatives: List[str] = field(default_factory=list)

    @property
    def allowed(self) -> bool:
        return self.decision == "act"

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


class RefusalEngine:
    """Decides whether an action is done, handed to the human, or refused."""

    def __init__(self, policy: Optional[Dict[str, Any]] = None):
        self.policy = dict(DEFAULT_POLICY)
        if policy:
            self.policy.update(policy)

    @classmethod
    def load(cls, path: Path) -> "RefusalEngine":
        return cls(read_json(Path(path), {}) or {})

    def save(self, path: Path) -> None:
        write_json(Path(path), self.policy)

    def evaluate(
        self,
        action: str,
        cost: float = 0.0,
        value: float = 1.0,
        reversible: bool = True,
        capability_available: bool = True,
        duplicate_of: Optional[str] = None,
    ) -> Refusal:
        text = (action or "").lower()

        for pattern in self.policy.get("decline_patterns", []):
            if re.search(pattern, text):
                return Refusal(
                    action,
                    "decline",
                    reason="策略禁止：命中拒绝规则 %s" % pattern,
                    rule="policy.decline",
                    cost=cost,
                    alternatives=["缩小范围后重提", "改成只读的分析动作"],
                )

        for pattern in self.policy.get("defer_patterns", []):
            if re.search(pattern, text):
                return Refusal(
                    action,
                    "defer",
                    reason="策略要求人工确认：命中 %s" % pattern,
                    rule="policy.defer",
                    cost=cost,
                    alternatives=["我先准备好材料，你点确认后我再执行"],
                )

        for keyword in self.policy.get("high_risk_keywords", []):
            if keyword.lower() in text:
                return Refusal(
                    action,
                    "defer",
                    reason="不可逆或对外动作（%s），需要你确认" % keyword,
                    rule="policy.high_risk",
                    cost=cost,
                    alternatives=["我起草，你亲自发送", "先在沙箱里跑一遍给你看结果"],
                )

        max_cost = float(self.policy.get("max_auto_cost", 1.0))
        if cost > max_cost:
            return Refusal(
                action,
                "defer",
                reason="代价 %.2f 超出自动执行额度 %.2f" % (cost, max_cost),
                rule="policy.cost",
                cost=cost,
                alternatives=["降到额度内我再自动做", "只做其中最省的一步"],
            )

        if not capability_available:
            return Refusal(
                action,
                "defer",
                reason="缺能力且不允许当场锻造",
                rule="policy.capability",
                cost=cost,
                alternatives=["允许我先造一个工具", "由你手动提供数据"],
            )

        if value < float(self.policy.get("min_auto_value", 0.1)):
            return Refusal(
                action,
                "decline",
                reason="这件事对你的价值低于阈值，不值得占用你的注意力",
                rule="policy.value",
                cost=cost,
                alternatives=["放进周报，我攒着一起给你看"],
            )

        note = "，复用已有能力 %s" % duplicate_of if duplicate_of else ""
        return Refusal(action, "act", reason="在授权与价值阈值内"+note, rule="policy.act", cost=cost)


class RefusalLedger:
    """Remembers the actions the agent declined or escalated, until answered."""

    def __init__(self, path: Path):
        self.path = Path(path)
        ensure_dir(self.path.parent)

    def _rows(self) -> List[Dict[str, Any]]:
        return read_jsonl(self.path)

    def record(self, refusal: Refusal) -> Refusal:
        append_jsonl(self.path, {"kind": "refusal", "refusal": refusal.as_dict(), "ts": now()})
        return refusal

    def resolve(self, action: str) -> bool:
        append_jsonl(self.path, {"kind": "resolved", "action": action, "ts": now()})
        return True

    def pending(self) -> List[Refusal]:
        resolved = {row.get("action") for row in self._rows() if row.get("kind") == "resolved"}
        latest: Dict[str, Refusal] = {}
        order: List[str] = []
        for row in self._rows():
            if row.get("kind") != "refusal":
                continue
            data = row["refusal"]
            if data["action"] not in latest:
                order.append(data["action"])
            latest[data["action"]] = Refusal(**{k: v for k, v in data.items() if k in Refusal.__dataclass_fields__})
        return [latest[a] for a in order if a not in resolved]


@dataclass
class DecisionItem:
    id: str
    title: str
    why: str = ""
    options: List[str] = field(default_factory=lambda: ["approve", "reject", "defer"])
    source: str = ""
    deadline: Optional[float] = None
    priority: float = 0.5
    payload: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


class DecisionLedger:
    """Tracks the items put in front of the human and what they answered."""

    def __init__(self, path: Path):
        self.path = Path(path)
        ensure_dir(self.path.parent)

    def _rows(self) -> List[Dict[str, Any]]:
        return read_jsonl(self.path)

    def add_item(self, item: DecisionItem) -> DecisionItem:
        append_jsonl(self.path, {"kind": "item", "item": item.as_dict(), "ts": now()})
        return item

    def respond(self, item_id: str, response: str, note: str = "") -> Dict[str, Any]:
        if response not in RESPONSES:
            raise ValueError("unknown response: %s" % response)
        record = {"kind": "response", "item_id": item_id, "response": response, "note": note, "ts": now()}
        append_jsonl(self.path, record)
        return record

    def items(self) -> List[DecisionItem]:
        latest: Dict[str, DecisionItem] = {}
        order: List[str] = []
        for row in self._rows():
            if row.get("kind") != "item":
                continue
            item = row["item"]
            if item["id"] not in latest:
                order.append(item["id"])
            latest[item["id"]] = DecisionItem(**{k: v for k, v in item.items() if k in DecisionItem.__dataclass_fields__})
        return [latest[i] for i in order]

    def responses(self) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for row in self._rows():
            if row.get("kind") == "response":
                out[row["item_id"]] = row
        return out

    def pending(self) -> List[DecisionItem]:
        answered = set(self.responses().keys())
        return [item for item in self.items() if item.id not in answered]

    def rejected(self) -> List[Dict[str, Any]]:
        return [r for r in self.responses().values() if r.get("response") == "reject"]


def _stable_id(prefix: str, key: str) -> str:
    return "%s:%s" % (prefix, hashlib.sha256(key.encode("utf-8")).hexdigest()[:10])


class Briefing:
    """Builds the short list of things that actually need the human."""

    def __init__(self, agent: Any):
        self.agent = agent

    def build(self, limit: int = 3) -> List[DecisionItem]:
        agent = self.agent
        items: List[DecisionItem] = []
        answered = set(agent.decisions.responses().keys())

        # 1. Promises coming due.
        lookahead = float(agent.policy.policy.get("lookahead_days", 7.0))
        for obligation in agent.obligations.due_within(lookahead):
            item_id = _stable_id("obl", obligation.id)
            if item_id in answered:
                continue
            items.append(
                DecisionItem(
                    id=item_id,
                    title="承诺到期：%s 欠 %s 的「%s」" % (obligation.promisor, obligation.promisee, obligation.deliverable),
                    why="承诺账本显示它即将到期；违约会被记在账上",
                    source="obligation",
                    deadline=obligation.due,
                    priority=0.9,
                    payload={"obligation_id": obligation.id},
                )
            )

        # 2. Capabilities the agent hit but could not supply.
        for capability in sorted(agent.unsupported_capabilities()):
            item_id = _stable_id("gap", capability)
            if item_id in answered:
                continue
            items.append(
                DecisionItem(
                    id=item_id,
                    title="能力缺口：%s" % capability,
                    why="这件事我还没有对应能力，锻不出来",
                    source="capability_gap",
                    priority=0.7,
                    payload={"capability": capability},
                )
            )

        # 3. Actions the agent refused to take on its own.
        for refusal in agent.refusals.pending():
            item_id = _stable_id("defer", refusal.action)
            if item_id in answered:
                continue
            items.append(
                DecisionItem(
                    id=item_id,
                    title="待你拍板：%s" % refusal.action,
                    why=refusal.reason,
                    source="deferral",
                    priority=0.8,
                    payload={"action": refusal.action, "rule": refusal.rule, "alternatives": refusal.alternatives},
                )
            )

        # 4. Obligations already breached need an apology, not a decision.
        for obligation in agent.obligations.obligations("breached"):
            item_id = _stable_id("breach", obligation.id)
            if item_id in answered:
                continue
            items.append(
                DecisionItem(
                    id=item_id,
                    title="已违约：%s 的「%s」" % (obligation.promisor, obligation.deliverable),
                    why="已经错过承诺时间，需要你决定补救方式",
                    source="breach",
                    priority=0.95,
                    payload={"obligation_id": obligation.id},
                )
            )

        items.sort(key=lambda item: (-item.priority, item.deadline or float("inf")))
        return items[:limit]

    def remember_rejections(self) -> List[str]:
        """Turn rejections into memory so the agent stops asking."""
        notes = []
        known = {item.id: item for item in self.agent.decisions.items()}
        for record in self.agent.decisions.rejected():
            note = record.get("note") or "你否决过这件事"
            target = known.get(record["item_id"])
            title = target.title if target else record["item_id"]
            self.agent.memory.add(_memory_item(title, note))
            notes.append("%s：%s" % (title, note))
        return notes


def _memory_item(title: str, note: str) -> Any:
    from .memory import MemoryItem

    return MemoryItem(
        id="mem_" + hashlib.sha256(("%s|%s" % (title, note)).encode("utf-8")).hexdigest()[:12],
        kind="rejection",
        text="不要再主动提议：%s（%s）" % (title, note),
        source="decision.reject",
        importance=0.9,
    )
