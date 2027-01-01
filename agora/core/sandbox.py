"""Execution sandbox for generated code.

Generated tools are untrusted code that the agent wrote for itself, so they
never run in-process. Each run gets its own workspace, a scrubbed environment,
a wall-clock timeout and an optional network kill switch.
"""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

from .util import ensure_dir, new_id

RESULT_MARKER = "AGORA_RESULT "

BOOTSTRAP = (
    "import sys, os\n"
    "sys.path.insert(0, '.')\n"
    "if os.environ.get('AGORA_NO_NETWORK') == '1':\n"
    "    import sitecustomize\n"
    "import runpy\n"
    "_tool, _args = sys.argv[1], sys.argv[2]\n"
    "sys.argv = [_tool, _args]\n"
    "runpy.run_path(_tool, run_name='__main__')\n"
)

NETWORK_BLOCK = """
import os
import socket

if os.environ.get("AGORA_NO_NETWORK") == "1":
    class _BlockedSocket(socket.socket):
        def __init__(self, *a, **k):
            raise OSError("network disabled by sandbox")

    def _blocked(*a, **k):
        raise OSError("network disabled by sandbox")

    socket.socket = _BlockedSocket
    socket.create_connection = _blocked
    socket.getaddrinfo = _blocked
"""


@dataclass
class SandboxResult:
    ok: bool
    value: Any = None
    stdout: str = ""
    stderr: str = ""
    returncode: int = 0
    timed_out: bool = False

    def as_dict(self) -> Dict[str, Any]:
        return {
            "ok": self.ok,
            "value": self.value,
            "stderr": self.stderr[-4000:],
            "returncode": self.returncode,
            "timed_out": self.timed_out,
        }


class Sandbox:
    def __init__(self, root: Path):
        self.root = Path(root)
        ensure_dir(self.root)

    def _workspace(self) -> Path:
        ws = self.root / ("ws_" + new_id("w"))
        ensure_dir(ws)
        return ws

    def run_python(
        self,
        source: str,
        args: Optional[Dict[str, Any]] = None,
        timeout: float = 20.0,
        allow_network: bool = True,
        files: Optional[Dict[str, str]] = None,
    ) -> SandboxResult:
        import json

        ws = self._workspace()
        (ws / "tool.py").write_text(source, encoding="utf-8")
        (ws / "args.json").write_text(json.dumps(args or {}), encoding="utf-8")
        (ws / "sitecustomize.py").write_text(NETWORK_BLOCK, encoding="utf-8")
        for name, content in (files or {}).items():
            target = ws / name
            ensure_dir(target.parent)
            target.write_text(content, encoding="utf-8")

        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin" if os.name != "nt" else r"C:\Windows\System32"),
            "HOME": str(ws),
            "USERPROFILE": str(ws),
            "LANG": "C.UTF-8",
            "PYTHONHASHSEED": "0",
            "PYTHONDONTWRITEBYTECODE": "1",
            "AGORA_NO_NETWORK": "0" if allow_network else "1",
        }
        try:
            proc = subprocess.run(
                [sys.executable, "-c", BOOTSTRAP, "tool.py", "args.json"],
                cwd=str(ws),
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            return SandboxResult(False, None, (exc.stdout or "")[-4000:], "timeout", -1, True)

        value = None
        ok = False
        for line in (proc.stdout or "").splitlines():
            if line.startswith(RESULT_MARKER):
                ok = True
                try:
                    value = json.loads(line[len(RESULT_MARKER):])
                except ValueError:
                    value = None
        if ok and isinstance(value, dict) and value.get("error"):
            ok = False
        return SandboxResult(ok, value, proc.stdout or "", proc.stderr or "", proc.returncode, False)
