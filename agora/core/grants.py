"""Authorization contracts.

The agent is not the user. It acts under explicit, signed, revocable grants,
and every decision it makes on the user's behalf is recorded against a grant
so a third party can check it later.
"""

from __future__ import annotations

import hmac
import os
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Any, Dict, List, Optional

from .util import append_jsonl, ensure_dir, now, read_jsonl


@dataclass
class Grant:
    id: str
    scope: List[str] = field(default_factory=list)
    caps: Dict[str, float] = field(default_factory=dict)
    expiry: Optional[float] = None
    approval_threshold: float = 0.0
    counterparty_trust: str = "standard"
    destructive_ok: bool = False
    notes: str = ""
    created_at: float = field(default_factory=now)
    revoked: bool = False
    signature: str = ""

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Decision:
    action: str
    decision: str  # allow | escalate | deny
    reason: str = ""
    grant_id: str = ""
    amount: float = 0.0

    @property
    def allowed(self) -> bool:
        return self.decision == "allow"

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


class GrantLedger:
    def __init__(self, root: Path):
        self.root = Path(root)
        ensure_dir(self.root)
        self._key_path = self.root / ".signing.key"
        self._grants_path = self.root / "grants.jsonl"
        self._audit_path = self.root / "audit.jsonl"
        self._key = self._load_key()

    def _load_key(self) -> bytes:
        if self._key_path.exists():
            return self._key_path.read_bytes()
        key = os.urandom(32)
        self._key_path.write_bytes(key)
        try:
            os.chmod(str(self._key_path), 0o600)
        except OSError:
            pass
        return key

    def sign(self, payload: Dict[str, Any]) -> str:
        body = "|".join("%s=%s" % (k, payload.get(k)) for k in sorted(payload))
        return hmac.new(self._key, body.encode("utf-8"), sha256).hexdigest()

    def verify(self, grant: Grant) -> bool:
        payload = grant.as_dict()
        signature = payload.pop("signature", "")
        return hmac.compare_digest(self.sign(payload), signature)

    def add(self, grant: Grant) -> Grant:
        payload = grant.as_dict()
        payload.pop("signature", None)
        grant.signature = self.sign(payload)
        append_jsonl(self._grants_path, grant.as_dict())
        return grant

    def grants(self, include_revoked: bool = False) -> List[Grant]:
        out = []
        for row in read_jsonl(self._grants_path):
            grant = Grant(**{k: v for k, v in row.items() if k in Grant.__dataclass_fields__})
            if grant.revoked and not include_revoked:
                continue
            out.append(grant)
        return out

    def revoke(self, grant_id: str) -> Optional[Grant]:
        for grant in self.grants(include_revoked=True):
            if grant.id == grant_id:
                grant.revoked = True
                append_jsonl(self._grants_path, grant.as_dict())
                return grant
        return None

    def check(self, action: str, amount: float = 0.0, capability: str = "", destructive: bool = False) -> Decision:
        best: Optional[Grant] = None
        for grant in self.grants():
            if grant.expiry is not None and grant.expiry < now():
                continue
            scope_allows = (
                "*" in grant.scope
                or action in grant.scope
                or (capability and capability in grant.scope)
            )
            if not scope_allows:
                continue
            if destructive and not grant.destructive_ok:
                continue
            if capability and grant.caps:
                if capability not in grant.caps:
                    continue
                if amount > grant.caps.get(capability, 0.0):
                    continue
            if best is None or len(grant.scope) > len(best.scope):
                best = grant
        if best is None:
            reason = "没有匹配的有效授权"
            if destructive:
                reason = "该动作会破坏环境，需要带 destructive 权限的显式授权"
            return Decision(action, "deny", reason, amount=amount)
        if best.expiry is not None and best.expiry < now():
            return Decision(action, "deny", "授权已过期", grant_id=best.id, amount=amount)
        if amount > 0 and 0 < best.approval_threshold < amount:
            return Decision(action, "escalate", "超出免审批额度 %.2f" % best.approval_threshold, grant_id=best.id, amount=amount)
        return Decision(action, "allow", "在授权范围内", grant_id=best.id, amount=amount)

    def audit(self, decision: Decision, detail: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        entry = {
            "ts": now(),
            "action": decision.action,
            "decision": decision.decision,
            "reason": decision.reason,
            "grant_id": decision.grant_id,
            "amount": decision.amount,
            "detail": detail or {},
        }
        entry["signature"] = self.sign(entry)
        append_jsonl(self._audit_path, entry)
        return entry

    def audit_log(self) -> List[Dict[str, Any]]:
        return read_jsonl(self._audit_path)
