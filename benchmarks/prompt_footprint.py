#!/usr/bin/env python3
"""Fixed per-turn prompt footprint: how many tokens each agent ships before it does anything.

Runs every selected arm once against a local stub that records the very first model
request and immediately answers with an HTTP 400. No real model is called, so the
measurement is free, deterministic and safe to run offline:

  * Agora      -> ``python3 -m agora.cli code ... --protocol anthropic`` against the stub
  * Claude Code-> ``claude -p ...`` with ``ANTHROPIC_BASE_URL`` pointed at the stub
  * Kimi Code  -> skipped unless ``--kimi`` and an endpoint layout that answers /v1/messages

The task text is identical across arms and is recorded separately so the fixed
overhead (system prompt + tool schemas + any cache markers) can be compared on its
own. Token figures are character-based estimates (``ceil(chars/4)``); raw byte/char
counts are exact and reported alongside, so the comparison can be re-derived with any
tokenizer.

Example:
    python3 benchmarks/prompt_footprint.py \
        --out benchmarks/results/prompt-footprint
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_TASK = (
    "Add a retry with exponential backoff to the HTTP client in src/client.py, "
    "and add a unit test covering a 503 then 200 sequence."
)

_SECRET_RE = re.compile(r"sk-[A-Za-z0-9_\-]{6,}")
_PATH_RES = (
    (re.compile(r"(?:/private)?/var/folders/[^\s\"'\\]+"), "<tmp>"),
    (re.compile(r"/tmp/[^\s\"'\\]+"), "<tmp>"),
    (re.compile(r"/Users/[^/\s\"'\\]+"), "/Users/<user>"),
)


def sanitize(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: sanitize(v) for k, v in value.items() if k.lower() not in ("authorization", "x-api-key")}
    if isinstance(value, list):
        return [sanitize(item) for item in value]
    if isinstance(value, str):
        cleaned = _SECRET_RE.sub("sk-***", value)
        for pattern, repl in _PATH_RES:
            cleaned = pattern.sub(repl, cleaned)
        return cleaned
    return value


class Capture:
    """Thread-safe list of the requests the stub has seen."""

    def __init__(self) -> None:
        self.requests: List[Dict[str, Any]] = []
        self.lock = threading.Lock()

    def add(self, path: str, raw: bytes) -> None:
        with self.lock:
            self.requests.append({"path": path, "raw": raw, "t": time.time()})


class StubHandler(BaseHTTPRequestHandler):
    capture: Capture

    def log_message(self, fmt: str, *args: Any) -> None:  # silence the default stderr noise
        return

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        self.capture.add(self.path, raw)
        payload = {
            "type": "error",
            "error": {"type": "invalid_request_error", "message": "prompt-footprint stub: request captured"},
        }
        body = json.dumps(payload).encode("utf-8")
        self.send_response(400)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        body = json.dumps({"data": []}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def token_estimate(text: str) -> int:
    """Conservative character-based estimate; exact counts are reported separately."""
    return (len(text) + 3) // 4


def text_of(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(text_of(block) for block in value)
    if isinstance(value, dict):
        if isinstance(value.get("text"), str):
            return value["text"]
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def summarize_request(body: Dict[str, Any], raw_len: int) -> Dict[str, Any]:
    """Split one captured request into system / tools / conversation and count them."""
    protocol = "anthropic" if "system" in body and "tools" in body else "openai"
    if "system" in body:
        protocol = "anthropic"

    system_text = text_of(body.get("system"))
    tools = body.get("tools") or []
    messages = body.get("messages") or []
    conversation = [
        text_of(message.get("content"))
        for message in messages
        if isinstance(message, dict) and str(message.get("role")) != "system"
    ]

    tool_bytes = len(json.dumps(tools, ensure_ascii=False))
    conversation_text = "".join(conversation)
    tools_text = json.dumps(tools, ensure_ascii=False)

    # Count cache_control markers anywhere in the payload (prompt caching hints).
    cache_markers = json.dumps(body, ensure_ascii=False).count('"cache_control"')
    system_blocks = body.get("system") if isinstance(body.get("system"), list) else []

    return {
        "protocol": protocol,
        "request_bytes": raw_len,
        "system_chars": len(system_text),
        "system_blocks": len(system_blocks),
        "tools_count": len(tools),
        "tools_bytes": tool_bytes,
        "tool_names": [t.get("name", "") for t in tools if isinstance(t, dict)],
        "conversation_messages": len(conversation),
        "conversation_chars": len(conversation_text),
        "cache_control_markers": cache_markers,
        "est_system_tokens": token_estimate(system_text),
        "est_tools_tokens": token_estimate(tools_text),
        "est_conversation_tokens": token_estimate(conversation_text),
        "est_fixed_tokens": token_estimate(system_text) + token_estimate(tools_text),
        "est_total_tokens": token_estimate(text_of(body.get("system")) + tools_text + conversation_text),
    }


def parse_request(raw: bytes) -> Dict[str, Any]:
    try:
        body = json.loads(raw.decode("utf-8"))
    except Exception:
        return {"protocol": "unparsed", "request_bytes": len(raw)}
    if not isinstance(body, dict):
        return {"protocol": "unparsed", "request_bytes": len(raw)}
    summary = summarize_request(body, len(raw))
    summary["model"] = body.get("model", "")
    return summary


def run_agora(url: str, task: str, model: str, workspace: Path, home: Path) -> subprocess.CompletedProcess:
    cmd = [
        sys.executable,
        "-m",
        "agora.cli",
        "--home",
        str(home),
        "code",
        task,
        "--cwd",
        str(workspace),
        "--model",
        model,
        "--base-url",
        url,
        "--api-key",
        "probe",
        "--protocol",
        "anthropic",
        "--skip-preflight",
        "--no-snapshot",
        "--max-iterations",
        "1",
        "--model-tier",
        "auto",
    ]
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("AGORA_", "ANTHROPIC_", "OPENAI_"))
    }
    env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
    return subprocess.run(cmd, cwd=str(workspace), env=env, capture_output=True, text=True, timeout=180)


def run_claude(url: str, task: str, model: str, workspace: Path, home: Path) -> subprocess.CompletedProcess:
    binary = shutil.which("claude")
    if not binary:
        raise SystemExit("claude CLI not found on PATH; skipping the claude arm")
    cmd = [binary, "-p", task, "--output-format", "json", "--model", model]
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("AGORA_", "ANTHROPIC_", "OPENAI_", "CLAUDE_", "KIMI_"))
    }
    env["ANTHROPIC_BASE_URL"] = url
    env["ANTHROPIC_API_KEY"] = "probe"
    env["ANTHROPIC_AUTH_TOKEN"] = "probe"
    env["HOME"] = str(home)
    env["CLAUDE_CONFIG_DIR"] = str(home / ".claude")
    return subprocess.run(cmd, cwd=str(workspace), env=env, capture_output=True, text=True, timeout=180)


def run_arm(arm: str, url: str, task: str, model: str, root: Path, capture: Capture) -> Dict[str, Any]:
    workspace = root / ("ws-" + arm)
    home = root / ("home-" + arm)
    workspace.mkdir(parents=True, exist_ok=True)
    home.mkdir(parents=True, exist_ok=True)
    before = len(capture.requests)
    started = time.time()
    if arm == "agora":
        proc = run_agora(url, task, model, workspace, home)
    elif arm == "claude":
        proc = run_claude(url, task, model, workspace, home)
    else:
        raise SystemExit("unknown arm: %s" % arm)
    finished = time.time()
    seen = capture.requests[before:]
    summaries = [parse_request(item["raw"]) for item in seen]
    for summary, item in zip(summaries, seen):
        summary["t_after_start_s"] = round(item["t"] - started, 3)
    main = max(summaries, key=lambda s: s.get("request_bytes", 0)) if summaries else {}
    return {
        "arm": arm,
        "exit_code": proc.returncode,
        "elapsed_s": round(finished - started, 3),
        "time_to_first_request_s": round(seen[0]["t"] - started, 3) if seen else None,
        "requests_seen": len(seen),
        "requests": summaries,
        "first_request": main,
        "stderr_tail": sanitize((proc.stderr or "")[-400:]),
        "stdout_tail": sanitize((proc.stdout or "")[-400:]),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task", default=DEFAULT_TASK)
    parser.add_argument("--model", default="claude-sonnet-4-5-20250929")
    parser.add_argument("--arms", default="agora,claude")
    parser.add_argument("--out", default="benchmarks/results/prompt-footprint")
    args = parser.parse_args()

    capture = Capture()
    StubHandler.capture = capture
    server = ThreadingHTTPServer(("127.0.0.1", 0), StubHandler)
    port = server.server_address[1]
    url = "http://127.0.0.1:%d" % port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    root = Path(tempfile.mkdtemp(prefix="agora-footprint-"))
    report: Dict[str, Any] = {
        "schema": "agora-prompt-footprint-v1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "task": args.task,
        "model": args.model,
        "stub_url": "http://127.0.0.1:<port>",
        "token_estimator": "ceil(chars/4); exact char/byte counts reported per component",
        "arms": {},
    }
    try:
        for arm in [a.strip() for a in args.arms.split(",") if a.strip()]:
            arm_report = run_arm(arm, url, args.task, args.model, root, capture)
            report["arms"][arm] = arm_report
            main = arm_report["first_request"]
            print(
                "%-7s requests=%d fixed_est=%s tools=%s system_chars=%s bytes=%s ttfr=%ss"
                % (
                    arm,
                    arm_report["requests_seen"],
                    main.get("est_fixed_tokens", "n/a"),
                    main.get("tools_count", "n/a"),
                    main.get("system_chars", "n/a"),
                    main.get("request_bytes", "n/a"),
                    arm_report["time_to_first_request_s"],
                )
            )
    finally:
        server.shutdown()
        server.server_close()
        shutil.rmtree(root, ignore_errors=True)

    out_dir = Path(args.out)
    if not out_dir.is_absolute():
        out_dir = ROOT / out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "footprint.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print("wrote %s" % (out_dir / "footprint.json"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
