"""Channels: how work arrives from the outside.

An agent that only answers a CLI is a tool. Channels let the same agent pick
up work from a chat window, a queue file, or anything that can be polled.

Channel input is untrusted. It becomes a request, not an instruction: it goes
through the same refusal policy and authorization checks as a task typed at
the terminal, and the reply is written back through the same channel.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .util import append_jsonl, ensure_dir, now


@dataclass
class Message:
    id: str
    text: str
    sender: str = "unknown"
    channel: str = "base"
    received_at: float = field(default_factory=now)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


class Channel:
    name = "base"

    def poll(self) -> List[Message]:
        raise NotImplementedError

    def send(self, text: str, to: str = "") -> bool:
        raise NotImplementedError


class FileChannel(Channel):
    """Inbox and outbox as JSON lines.

    Any chat system that can read and write files can drive the agent this
    way, and the format is trivial to bridge to a webhook or a bot.
    """

    name = "file"

    def __init__(self, inbox: Path, outbox: Path, name: str = "file"):
        self.inbox = Path(inbox)
        self.outbox = Path(outbox)
        self.name = name
        ensure_dir(self.inbox.parent)
        ensure_dir(self.outbox.parent)
        self._offset_path = self.outbox.with_suffix(".offset")

    def _offset(self) -> int:
        try:
            return int(self._offset_path.read_text(encoding="utf-8").strip() or 0)
        except (OSError, ValueError):
            return 0

    def _set_offset(self, value: int) -> None:
        self._offset_path.write_text(str(value), encoding="utf-8")

    def poll(self) -> List[Message]:
        if not self.inbox.exists():
            return []
        raw = self.inbox.read_text(encoding="utf-8")
        lines = raw.splitlines()
        start = min(self._offset(), len(lines))
        out: List[Message] = []
        for index, line in enumerate(lines[start:], start=start):
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except ValueError:
                continue
            out.append(
                Message(
                    id=str(data.get("id") or "msg_%d" % index),
                    text=str(data.get("text") or data.get("content") or ""),
                    sender=str(data.get("from") or data.get("sender") or "unknown"),
                    channel=self.name,
                    metadata=data.get("meta") or {},
                )
            )
        self._set_offset(len(lines))
        return out

    def send(self, text: str, to: str = "") -> bool:
        append_jsonl(
            self.outbox,
            {"to": to or "human", "text": text, "ts": now(), "channel": self.name},
        )
        return True


class CommandChannel(Channel):
    """Poll with a command, reply with a command.

    The fetch command must print one JSON object per line with at least
    ``text``; the send command receives the reply as JSON on stdin.
    """

    name = "command"

    def __init__(self, fetch_cmd: str, send_cmd: Optional[str] = None, name: str = "command", timeout: float = 30.0):
        self.fetch_cmd = fetch_cmd
        self.send_cmd = send_cmd
        self.name = name
        self.timeout = timeout

    def poll(self) -> List[Message]:
        try:
            proc = subprocess.run(
                self.fetch_cmd,
                shell=True,
                capture_output=True,
                text=True,
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired:
            return []
        out: List[Message] = []
        for index, line in enumerate((proc.stdout or "").splitlines()):
            line = line.strip()
            if not line:
                continue
            try:
                data = json.loads(line)
            except ValueError:
                continue
            out.append(
                Message(
                    id=str(data.get("id") or "cmd_%d" % index),
                    text=str(data.get("text") or data.get("content") or ""),
                    sender=str(data.get("from") or "unknown"),
                    channel=self.name,
                    metadata=data.get("meta") or {},
                )
            )
        return out

    def send(self, text: str, to: str = "") -> bool:
        if not self.send_cmd:
            return False
        payload = {"to": to or "human", "text": text, "ts": now(), "channel": self.name}
        try:
            proc = subprocess.run(
                self.send_cmd,
                shell=True,
                input=json.dumps(payload, ensure_ascii=False),
                capture_output=True,
                text=True,
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired:
            return False
        return proc.returncode == 0
