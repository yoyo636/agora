"""Optional container sandbox for model-generated shell commands.

`agora code --sandbox docker|podman` wraps every Bash (and TestRun, which goes
through Bash) command in a disposable container: the workspace is bind-mounted
at `/work`, capabilities are dropped, the network is disabled by default and the
container is removed after the command. Nothing here ever falls back to running
the command on the host: if the runtime or its daemon is unavailable, startup
fails closed with a clear error.

What is intentionally NOT inside this boundary (see SECURITY.md):
`ProcessStart` is refused in sandbox mode, but HTTP/SQLite/image tools and
forged Python tools still execute in the host process.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Union

from .proc import text_run

DEFAULT_IMAGE = "python:3.12-slim"
RUNTIMES = ("docker", "podman")
WORKDIR = "/work"


class SandboxUnavailable(RuntimeError):
    """Raised when the requested container runtime cannot be used."""


@dataclass
class ContainerResult:
    returncode: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False


class ContainerSandbox:
    """Builds and runs the runtime CLI for one workspace."""

    def __init__(
        self,
        runtime: str,
        workspace: Path,
        image: str = DEFAULT_IMAGE,
        network: bool = False,
        memory: str = "1g",
        pids_limit: int = 256,
        cpus: str = "2",
        binary: str = "",
        user: Optional[Union[str, bool]] = None,
    ):
        if runtime not in RUNTIMES:
            raise SandboxUnavailable("unknown sandbox runtime %r (expected one of: %s)" % (runtime, ", ".join(RUNTIMES)))
        self.runtime = runtime
        self.workspace = Path(workspace).expanduser().resolve()
        self.image = image or DEFAULT_IMAGE
        self.network = bool(network)
        self.memory = str(memory)
        self.pids_limit = int(pids_limit)
        self.cpus = str(cpus)
        self.binary = binary or shutil.which(runtime) or ""
        if not self.binary:
            raise SandboxUnavailable(
                "sandbox runtime %r was not found on PATH; refusing to run model commands unsandboxed. "
                "Install %s or drop --sandbox." % (runtime, runtime)
            )
        if user is None:
            self.user = ("%d:%d" % (os.getuid(), os.getgid())) if hasattr(os, "getuid") else ""
        elif user is False:
            self.user = ""
        else:
            self.user = str(user)

    def preflight(self, timeout: float = 20.0) -> str:
        """Confirm the daemon answers; raise SandboxUnavailable otherwise."""
        try:
            proc = text_run(
                [self.binary, "info", "--format", "{{.ServerVersion}}"],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            raise SandboxUnavailable(
                "`%s info` timed out after %.0fs; refusing to run model commands unsandboxed." % (self.runtime, timeout)
            )
        except OSError as exc:
            raise SandboxUnavailable(
                "could not execute %s (%s); refusing to run model commands unsandboxed." % (self.binary, exc)
            )
        if proc.returncode != 0:
            detail = ((proc.stderr or proc.stdout or "").strip().splitlines() or ["(no output)"])[-1][:240]
            raise SandboxUnavailable(
                "`%s info` failed (exit %d): %s — start %s or drop --sandbox; refusing to run model commands unsandboxed."
                % (self.runtime, proc.returncode, detail, self.runtime)
            )
        version = (proc.stdout or "").strip()
        return version or "ready"

    def build_command(self, command: str, name: str = "") -> List[str]:
        argv: List[str] = [
            self.binary,
            "run",
            "--rm",
            "-i",
            "--name",
            name or self._container_name(),
            "--workdir",
            WORKDIR,
            "--volume",
            "%s:%s" % (self.workspace, WORKDIR),
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--pids-limit",
            str(self.pids_limit),
            "--memory",
            self.memory,
            "--cpus",
            self.cpus,
            "--env",
            "HOME=/tmp",
            "--env",
            "TMPDIR=/tmp",
        ]
        if self.user:
            argv += ["--user", self.user]
        if not self.network:
            argv += ["--network", "none"]
        argv += [self.image, "sh", "-c", command]
        return argv

    def run(self, command: str, cwd: str = "", timeout: float = 120.0) -> ContainerResult:
        """Run one command in a fresh container; never executes on the host."""
        name = self._container_name()
        argv = self.build_command(command, name)
        try:
            proc = text_run(
                argv,
                cwd=cwd or str(self.workspace),
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            self._remove(name)
            return ContainerResult(returncode=124, stderr="Command timed out after %ds" % timeout, timed_out=True)
        return ContainerResult(returncode=proc.returncode, stdout=proc.stdout or "", stderr=proc.stderr or "")

    def _remove(self, name: str) -> None:
        try:
            text_run([self.binary, "rm", "-f", name], capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.SubprocessError):
            pass

    @staticmethod
    def _container_name() -> str:
        return "agora-sbx-" + uuid.uuid4().hex[:12]
