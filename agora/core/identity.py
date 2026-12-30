"""Agent identity, credentials and receipts.

The agent is not the user. It signs what it does, and every outbound action
gets a receipt that a third party can check: who did it, under which grant,
with what input and output, at what time.

Two signing backends:

* ``ed25519``   - used when ``cryptography`` is importable. A third party only
                  needs the public key to verify, which is the point.
* ``hmac-sha256`` - the stdlib fallback. Verification needs the shared secret,
                  so trust stays local. The credential says so explicitly.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .util import append_jsonl, digest, ensure_dir, now, read_json, read_jsonl, write_json


class Signer:
    kind = "none"

    def sign(self, data: bytes) -> bytes:
        raise NotImplementedError

    def verify(self, data: bytes, signature: bytes) -> bool:
        raise NotImplementedError

    @property
    def public_key(self) -> str:
        raise NotImplementedError

    def verification_material(self) -> Dict[str, Any]:
        """What a third party needs in order to check a signature."""
        raise NotImplementedError

    @property
    def fingerprint(self) -> str:
        return hashlib.sha256(self.public_key.encode("utf-8")).hexdigest()[:16]


class HmacSigner(Signer):
    kind = "hmac-sha256"

    def __init__(self, key: bytes):
        self.key = key

    def sign(self, data: bytes) -> bytes:
        return hmac.new(self.key, data, hashlib.sha256).digest()

    def verify(self, data: bytes, signature: bytes) -> bool:
        return hmac.compare_digest(self.sign(data), signature)

    @property
    def public_key(self) -> str:
        return hashlib.sha256(self.key).hexdigest()

    def verification_material(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "verifiable_by": "shared_secret",
            "note": "对称签名：验证方需要同一把密钥，信任范围限于本机",
            "public_key": self.public_key,
        }


class Ed25519Signer(Signer):
    kind = "ed25519"

    def __init__(self, private_bytes: bytes):
        from cryptography.hazmat.primitives.asymmetric import ed25519

        self._key = ed25519.Ed25519PrivateKey.from_private_bytes(private_bytes)

    @staticmethod
    def generate() -> "Ed25519Signer":
        from cryptography.hazmat.primitives.asymmetric import ed25519

        return Ed25519Signer(ed25519.Ed25519PrivateKey.generate().private_bytes_raw())

    def sign(self, data: bytes) -> bytes:
        return self._key.sign(data)

    def verify(self, data: bytes, signature: bytes) -> bool:
        from cryptography.exceptions import InvalidSignature

        try:
            self._key.public_key().verify(signature, data)
            return True
        except InvalidSignature:
            return False

    @property
    def public_key(self) -> str:
        from cryptography.hazmat.primitives import serialization as s

        try:
            raw = self._key.public_key().public_bytes_raw()
        except AttributeError:
            raw = self._key.public_key().public_bytes(s.Encoding.Raw, s.PublicFormat.Raw)
        return raw.hex()

    def verification_material(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "verifiable_by": "public_key",
            "note": "非对称签名：任何持有公钥的第三方都能独立验证",
            "public_key": self.public_key,
        }


def _ed25519_available() -> bool:
    try:
        from cryptography.hazmat.primitives.asymmetric import ed25519  # noqa: F401

        return True
    except Exception:
        return False


def verify_receipt_offline(receipt: Dict[str, Any], public_key_hex: str) -> bool:
    """Verify a receipt with nothing but the public key.

    This is what a third party can do: no shared state, no access to the
    agent's files, just the published key and the receipt.
    """
    try:
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except Exception:
        return False
    body = {k: v for k, v in receipt.items() if k not in ("hash", "signature")}
    payload = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    try:
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key_hex))
        key.verify(base64.b64decode(receipt.get("signature", "")), payload)
        return True
    except Exception:
        return False


@dataclass
class Receipt:
    id: str
    agent_id: str
    action: str
    capability: str = ""
    grant_id: str = ""
    input_digest: str = ""
    output_digest: str = ""
    credential_id: str = ""
    ts: float = field(default_factory=now)
    prev_hash: str = ""
    hash: str = ""
    signature: str = ""

    def body(self) -> Dict[str, Any]:
        data = asdict(self)
        data.pop("hash", None)
        data.pop("signature", None)
        return data

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


class ReceiptBook:
    """Hash-chained, signed log of everything the agent did on someone's behalf."""

    GENESIS = "0" * 64

    def __init__(self, path: Path):
        self.path = Path(path)
        ensure_dir(self.path.parent)

    def _rows(self) -> List[Dict[str, Any]]:
        return read_jsonl(self.path)

    def append(self, receipt: Receipt, signer: Optional[Any] = None) -> Receipt:
        rows = self._rows()
        receipt.prev_hash = rows[-1]["hash"] if rows else self.GENESIS
        receipt.hash = digest(receipt.body())
        if signer is not None:
            receipt.signature = signer(receipt.body())
        append_jsonl(self.path, receipt.as_dict())
        return receipt

    def receipts(self) -> List[Receipt]:
        out = []
        for row in self._rows():
            out.append(Receipt(**{k: v for k, v in row.items() if k in Receipt.__dataclass_fields__}))
        return out

    def verify_chain(self) -> bool:
        prev = self.GENESIS
        for row in self._rows():
            body = {k: v for k, v in row.items() if k not in ("hash", "signature")}
            if row.get("prev_hash") != prev or digest(body) != row.get("hash"):
                return False
            prev = row.get("hash", "")
        return True


class Identity:
    """A durable identity for one agent, with its own key material."""

    def __init__(self, root: Path, name: str = "agora"):
        self.root = ensure_dir(Path(root))
        self.name = name
        self.key_path = self.root / "key.json"
        self.credential_path = self.root / "credential.json"
        self.signer = self._load_or_create()

    def _load_or_create(self) -> Signer:
        data = read_json(self.key_path, None)
        if data:
            material = base64.b64decode(data["material"])
            if data["kind"] == "ed25519":
                return Ed25519Signer(material)
            return HmacSigner(material)
        if _ed25519_available():
            signer = Ed25519Signer.generate()
            material = base64.b64encode(signer._key.private_bytes_raw()).decode("ascii")
            kind = "ed25519"
        else:
            secret = os.urandom(32)
            signer = HmacSigner(secret)
            material = base64.b64encode(secret).decode("ascii")
            kind = "hmac-sha256"
        write_json(self.key_path, {"kind": kind, "material": material, "name": self.name})
        try:
            os.chmod(str(self.key_path), 0o600)
        except OSError:
            pass
        return signer

    @property
    def agent_id(self) -> str:
        return "agt_" + hashlib.sha256(self.signer.public_key.encode("utf-8")).hexdigest()[:12]

    def sign_bytes(self, data: bytes) -> str:
        return base64.b64encode(self.signer.sign(data)).decode("ascii")

    def sign_doc(self, doc: Dict[str, Any]) -> str:
        body = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        return self.sign_bytes(body)

    def verify_doc(self, doc: Dict[str, Any], signature: str) -> bool:
        body = json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        try:
            return self.signer.verify(body, base64.b64decode(signature))
        except Exception:
            return False

    def credential(self, scopes: Optional[List[str]] = None, expiry: Optional[float] = None) -> Dict[str, Any]:
        """A signed attestation that can be handed to a third party."""
        doc = {
            "agent_id": self.agent_id,
            "name": self.name,
            "scopes": scopes or ["*"],
            "issued_at": now(),
            "expires_at": expiry,
            "key": self.signer.verification_material(),
        }
        doc["signature"] = self.sign_doc(doc)
        write_json(self.credential_path, doc)
        return doc

    def verify_credential(self, doc: Dict[str, Any]) -> bool:
        body = {k: v for k, v in doc.items() if k != "signature"}
        return self.verify_doc(body, doc.get("signature", ""))

    def receipt_for(
        self,
        action: str,
        capability: str = "",
        grant_id: str = "",
        payload: Any = None,
        result: Any = None,
        credential_id: str = "",
    ) -> Receipt:
        return Receipt(
            id="rcpt_" + hashlib.sha256(("%s|%s|%f" % (action, capability, now())).encode("utf-8")).hexdigest()[:12],
            agent_id=self.agent_id,
            action=action,
            capability=capability,
            grant_id=grant_id,
            input_digest=digest(payload) if payload is not None else "",
            output_digest=digest(result) if result is not None else "",
            credential_id=credential_id,
        )
