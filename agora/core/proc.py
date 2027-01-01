"""Cross-platform process helpers — the one place that knows about Windows.

Everything here used to be POSIX-only (process groups, ``os.killpg``, bash
flavoured ``shell=True``, locale-default subprocess decoding). Tools import
from this module and stay platform-neutral; on macOS/Linux behaviour is
unchanged, on Windows we pick the best available shell and force UTF-8.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
from typing import Any, Dict, List, Optional, Union

IS_WINDOWS = os.name == "nt"
PYTHON_CMD = "python" if IS_WINDOWS else "python3"


# --------------------------------------------------------------------------
# subprocess.run / Popen with UTF-8 decoding
# --------------------------------------------------------------------------

def text_run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess:
    """``subprocess.run`` that decodes as UTF-8.

    Windows defaults to the locale codepage (gbk/cp936 on Chinese systems),
    which mangles or crashes on UTF-8 tool output. ``errors="replace"`` keeps
    a bad byte from killing a whole tool call.
    """
    kwargs.setdefault("encoding", "utf-8")
    kwargs.setdefault("errors", "replace")
    return subprocess.run(*args, **kwargs)


def popen_text(*args: Any, **kwargs: Any) -> "subprocess.Popen[Any]":
    """``subprocess.Popen`` with the same UTF-8 defaults as :func:`text_run`."""
    kwargs.setdefault("encoding", "utf-8")
    kwargs.setdefault("errors", "replace")
    return subprocess.Popen(*args, **kwargs)


# --------------------------------------------------------------------------
# shell selection
# --------------------------------------------------------------------------

def _windows_bash() -> Optional[str]:
    """Git Bash (or any bash.exe on PATH) if present."""
    for name in ("bash.exe", "bash"):
        found = shutil.which(name)
        if found:
            return found
    return None


def shell_argv(command: str) -> Union[str, List[str]]:
    """Wrap a command string for the current platform's shell.

    POSIX: return the string as-is (``shell=True`` runs it under /bin/sh).
    Windows: return ``[bash, "-lc", command]`` when a bash exists (Git Bash
    ships with Git for Windows), otherwise the string as-is (cmd.exe).
    """
    if not IS_WINDOWS:
        return command
    bash = _windows_bash()
    if bash:
        return [bash, "-lc", command]
    return command


def shell_name() -> str:
    """Human-readable name of the shell the Bash tool will actually use."""
    if not IS_WINDOWS:
        return "bash"
    if _windows_bash():
        return "bash (Git Bash)"
    return "cmd.exe"


def run_shell(
    command: str,
    *,
    cwd: Optional[str] = None,
    timeout: Optional[float] = None,
    env: Optional[Dict[str, str]] = None,
    input_text: Optional[str] = None,
    capture: bool = True,
) -> subprocess.CompletedProcess:
    """Run a command string under the platform shell with UTF-8 decoding."""
    argv = shell_argv(command)
    return text_run(
        argv,
        shell=isinstance(argv, str),
        cwd=cwd,
        timeout=timeout,
        env=env,
        input=input_text,
        capture_output=capture,
        text=True,
    )


def popen_shell(command: str, **kwargs: Any) -> "subprocess.Popen[Any]":
    """``Popen`` a command string under the platform shell (background processes)."""
    argv = shell_argv(command)
    return popen_text(argv, shell=isinstance(argv, str), **kwargs)


def shell_env_prefix(mapping: Dict[str, str]) -> str:
    """Render ``K=V`` assignments as a prefix for the current shell.

    Used by TestRun to keep its PYTHONDONTWRITEBYTECODE wrapper working in
    bash, PowerShell and cmd.exe alike.
    """
    if not mapping:
        return ""
    if not IS_WINDOWS:
        exports = " ".join("%s=%s" % (k, _sh_quote(v)) for k, v in mapping.items())
        return "export %s; " % exports
    if _windows_bash():
        exports = " ".join("%s=%s" % (k, _sh_quote(v)) for k, v in mapping.items())
        return "export %s; " % exports
    if "powershell" in (os.environ.get("ComSpec") or "").lower():
        return "".join("$env:%s='%s'; " % (k, v.replace("'", "''")) for k, v in mapping.items())
    return "".join('set "%s=%s"&& ' % (k, v) for k, v in mapping.items())


def _sh_quote(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


def shell_note() -> str:
    """One-paragraph note for the system prompt about the active shell."""
    name = shell_name()
    if not IS_WINDOWS:
        return (
            "Shell environment: the Bash tool runs commands through %s on macOS/Linux; "
            "Python is available as python3." % name
        )
    if name.startswith("bash"):
        return (
            "Shell environment: the Bash tool runs commands through Git Bash (bash -lc), so "
            "standard Unix commands (rm, grep, sed, export) work; paths accept forward slashes. "
            "Python is available as python (python3 usually does not exist on Windows)."
        )
    return (
        "Shell environment: the Bash tool runs commands through cmd.exe - use Windows command "
        "syntax (dir, type, del, set); Python is available as python (python3 usually does not "
        "exist on Windows)."
    )


# --------------------------------------------------------------------------
# process-tree lifecycle
# --------------------------------------------------------------------------

def _spawn_kwargs() -> Dict[str, Any]:
    """Popen kwargs that give the child its own process group on POSIX."""
    if IS_WINDOWS:
        return {}
    return {"start_new_session": True}


def kill_tree(proc: subprocess.Popen) -> None:
    """Kill a process and (where possible) its whole tree. Never raises."""
    if proc.poll() is not None:
        return
    if IS_WINDOWS:
        try:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True,
                timeout=10,
            )
            return
        except (OSError, subprocess.SubprocessError):
            pass
        try:
            proc.kill()
        except OSError:
            pass
        return
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, AttributeError):
        try:
            proc.kill()
        except OSError:
            pass


def terminate_tree(proc: subprocess.Popen) -> None:
    """Ask a process tree to stop gracefully (SIGTERM on POSIX).

    On Windows ``taskkill /T`` without ``/F`` only closes windowed processes,
    so we terminate the direct child; the caller's escalation to
    :func:`kill_tree` sweeps the rest of the tree.
    """
    if proc.poll() is not None:
        return
    if IS_WINDOWS:
        try:
            proc.terminate()
        except OSError:
            pass
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, AttributeError):
        try:
            proc.terminate()
        except OSError:
            pass
