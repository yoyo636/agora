"""Environment diagnostics behind `agora doctor`.

Every check is a plain dict ``{"name", "status", "detail"}`` with status one of
``ok`` / ``warn`` / ``fail`` so the CLI can print a readable table or JSON and
return a non-zero exit code when something essential is broken.
"""

from __future__ import annotations

import os
import shutil
import sys
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

MIN_PYTHON = (3, 9)
KEY_ENVS = ("AGORA_LLM_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY")
LOCAL_URL_PREFIXES = ("http://localhost", "http://127.0.0.1", "http://0.0.0.0")

# (binary name, env override, what it unlocks)
OPTIONAL_BINARIES = (
    ("git", "", "GitDiff and session rollback work in git repos"),
    ("ollama", "", "local models through Ollama"),
    ("blender", "AGORA_BLENDER_BIN", "the blender domain pack"),
    ("godot", "AGORA_GODOT_BIN", "the game domain pack"),
)


def _item(name: str, status: str, detail: str) -> Dict[str, str]:
    return {"name": name, "status": status, "detail": detail}


def _home_writable(home: Path) -> Tuple[bool, str]:
    try:
        home.mkdir(parents=True, exist_ok=True)
        probe = home / ".doctor-probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        return False, str(exc)
    return True, "writable"


def _binary(name: str, env: Dict[str, str], override: str = "") -> str:
    if override and env.get(override):
        path = env[override]
        return path if Path(path).exists() else ""
    return shutil.which(name) or ""


def run_checks(
    home: Path,
    model: str,
    env: Optional[Dict[str, str]] = None,
    base_url: str = "",
    api_key: str = "",
    probe: Optional[Callable[[], Tuple[bool, str]]] = None,
) -> List[Dict[str, str]]:
    env = dict(os.environ) if env is None else dict(env)
    checks: List[Dict[str, str]] = []

    version = "%d.%d.%d" % sys.version_info[:3]
    py_ok = (sys.version_info[0], sys.version_info[1]) >= MIN_PYTHON
    checks.append(_item("python", "ok" if py_ok else "fail", "%s (need >= %d.%d)" % (version, MIN_PYTHON[0], MIN_PYTHON[1])))

    home_path = Path(home).expanduser()
    home_ok, home_detail = _home_writable(home_path)
    checks.append(_item("home", "ok" if home_ok else "fail", "%s — %s" % (home_path, home_detail)))

    try:
        from .modeltuning import resolve_profile

        profile = resolve_profile(model or "", tier="auto")
        checks.append(_item("model", "ok", "%s -> tier %s (%s)" % (model or "(unset)", profile.tier, profile.source)))
    except Exception as exc:  # pragma: no cover - defensive against odd model ids
        checks.append(_item("model", "warn", "%s (could not classify: %s)" % (model or "(unset)", exc)))

    key_name = next((name for name in KEY_ENVS if env.get(name)), "")
    endpoint = base_url or env.get("AGORA_LLM_BASE_URL", "")
    is_local = not endpoint or endpoint.startswith(LOCAL_URL_PREFIXES)
    if api_key:
        checks.append(_item("credentials", "ok", "--api-key given (value not shown)"))
    elif key_name:
        checks.append(_item("credentials", "ok", "%s is set (value not shown)" % key_name))
    elif is_local:
        checks.append(_item("credentials", "ok", "local endpoint (%s) — no API key needed" % (endpoint or "http://localhost:11434/v1")))
    else:
        checks.append(_item("credentials", "warn", "no API key for %s: set AGORA_LLM_API_KEY or pass --api-key" % endpoint))

    for name, override, unlocks in OPTIONAL_BINARIES:
        found = _binary(name, env, override)
        if found:
            checks.append(_item(name, "ok", found))
        else:
            hint = "set %s" % override if override else "not on PATH"
            checks.append(_item(name, "warn", "not found (%s) — optional: unlocks %s" % (hint, unlocks)))

    try:
        from .domains import domain_catalog

        domain_ids = sorted(str(d.get("id", "")) for d in domain_catalog() if d.get("id"))
    except Exception:  # pragma: no cover - defensive
        domain_ids = []
    checks.append(_item("domains", "ok" if domain_ids else "warn", ", ".join(domain_ids) if domain_ids else "(none found)"))

    if probe is not None:
        started = time.monotonic()
        try:
            probe_ok, detail = probe()
        except Exception as exc:
            probe_ok, detail = False, str(exc)
        checks.append(_item("probe", "ok" if probe_ok else "fail", "%s (%.2fs)" % (detail, time.monotonic() - started)))

    return checks


def probe_endpoint(model: str, base_url: str, api_key: str, protocol: str = "openai", timeout: float = 20.0) -> Tuple[bool, str]:
    """One lightweight request to confirm the endpoint accepts the model."""
    from .chat import AnthropicChatClient, OpenAIChatClient

    common = dict(model=model, base_url=base_url or "", api_key=api_key or "", timeout=timeout)
    client = AnthropicChatClient(**common) if protocol == "anthropic" else OpenAIChatClient(**common)
    result = client.check_model(timeout=timeout)
    if not result.get("ok"):
        if result.get("unchecked"):
            return True, "endpoint answered, but it cannot list models (preflight skipped)"
        return False, str(result.get("error") or "preflight failed")[:200]
    models = result.get("models") or []
    suffix = " (%d models visible)" % len(models) if models else ""
    return True, "%r reachable%s" % (model, suffix)


def format_checks(checks: List[Dict[str, str]]) -> str:
    width = max((len(c["name"]) for c in checks), default=0)
    lines = ["agora doctor"]
    for c in checks:
        lines.append("  %-4s %-*s  %s" % (c["status"], width, c["name"], c["detail"]))
    counts = {status: sum(1 for c in checks if c["status"] == status) for status in ("ok", "warn", "fail")}
    lines.append("%d ok · %d warn · %d fail" % (counts["ok"], counts["warn"], counts["fail"]))
    return "\n".join(lines)
