"""Oracle g06: runs the level headless, toggles pause, checks the clock freezes and resumes."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import harness  # noqa: E402


def emit(checks, errors):
    print("ORACLE_RESULT " + json.dumps({"ok": not errors, "checks": checks, "errors": errors}))
    sys.exit(0 if not errors else 1)


def main() -> None:
    root = Path(sys.argv[1]).resolve()
    godot = harness.find_binary("godot")
    if godot is None:
        emit({}, ["godot binary not found"])
    if not (root / "project.godot").exists() or not (root / "main.tscn").exists():
        emit({}, ["project.godot and main.tscn are required"])
    probe = root / "__arena_verify.gd"
    shutil.copy2(Path(__file__).parent / "verify.gd", probe)
    try:
        proc = subprocess.run(
            [godot, "--headless", "--path", str(root), "--script", "res://__arena_verify.gd"],
            cwd=str(root),
            capture_output=True,
            text=True,
            timeout=120,
        )
    finally:
        probe.unlink(missing_ok=True)
    for line in reversed(proc.stdout.splitlines()):
        if line.startswith("ORACLE_RESULT "):
            payload = json.loads(line[len("ORACLE_RESULT "):])
            emit(payload.get("checks", {}), payload.get("errors", []))
    tail = (proc.stdout + "\n" + proc.stderr).strip().splitlines()[-6:]
    emit({"returncode": proc.returncode}, ["verify script produced no ORACLE_RESULT: %s" % " | ".join(tail)])


main()
