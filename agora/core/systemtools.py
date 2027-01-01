"""System tools: the agent's hands.

Forged capabilities (CSV aggregation, log analysis, ...) are the agent's
*knowledge*. These are its *hands*: reading and changing files, searching,
running commands, driving git. Without them the agent can compute but cannot
act, and every task still needs a human to perform the actual edit.

Every hand declares what it does to the world:

    read        - observes only
    write       - changes files (recoverable)
    destructive - deletes, commits, or runs arbitrary commands

The agent checks the authorization contract against that declaration before
running anything, so "write" and "destructive" are different permissions.
"""

from __future__ import annotations

from typing import Any, Dict, List

from .tools import _wrap

READ = "read"
WRITE = "write"
DESTRUCTIVE = "destructive"

TPL_FS_READ = _wrap('''
    import hashlib
    path = args.get("path")
    if not path:
        raise ValueError("missing path")
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = fh.readlines()
    total = len(lines)
    start = max(1, int(args.get("start_line") or 1))
    end = args.get("end_line")
    if end:
        chunk = lines[start - 1:int(end)]
    else:
        chunk = lines[start - 1:start - 1 + int(args.get("max_lines") or 200)]
    content = "".join(chunk)
    return {"content": content, "lines": len(chunk), "total_lines": total, "path": path,
            "digest": hashlib.sha256(content.encode("utf-8")).hexdigest()}
''')

TPL_FS_WRITE = _wrap('''
    import hashlib, os
    path = args.get("path")
    if not path:
        raise ValueError("missing path")
    content = args.get("content")
    if content is None:
        raise ValueError("missing content")
    existed = os.path.exists(path)
    previous = ""
    if existed:
        previous = open(path, encoding="utf-8", errors="replace").read()
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(content)
    return {"path": path, "bytes": len(content.encode("utf-8")), "created": not existed,
            "previous_digest": hashlib.sha256(previous.encode("utf-8")).hexdigest(),
            "digest": hashlib.sha256(content.encode("utf-8")).hexdigest()}
''')

TPL_FS_EDIT = _wrap('''
    import hashlib
    path = args.get("path")
    old = args.get("old")
    new = args.get("new")
    if not path or old is None or new is None:
        raise ValueError("path, old and new are required")
    text = open(path, encoding="utf-8", errors="replace").read()
    count = text.count(old)
    if count == 0:
        raise ValueError("target text not found in %s" % path)
    if count > 1 and not args.get("replace_all"):
        raise ValueError("target text is ambiguous: %d occurrences, pass replace_all" % count)
    updated = text.replace(old, new) if args.get("replace_all") else text.replace(old, new, 1)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(updated)
    return {"path": path, "replacements": count if args.get("replace_all") else 1,
            "previous_digest": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "digest": hashlib.sha256(updated.encode("utf-8")).hexdigest()}
''')

TPL_FS_LIST = _wrap('''
    import fnmatch, os
    path = args.get("path") or "."
    pattern = args.get("pattern")
    entries = []
    for name in sorted(os.listdir(path)):
        if pattern and not fnmatch.fnmatch(name, pattern):
            continue
        full = os.path.join(path, name)
        entries.append({"name": name, "is_dir": os.path.isdir(full), "size": os.path.getsize(full) if os.path.isfile(full) else 0})
    return {"path": path, "entries": entries, "count": len(entries)}
''')

TPL_FS_SEARCH = _wrap('''
    import os, re
    root = args.get("path") or "."
    pattern = args.get("pattern")
    if not pattern:
        raise ValueError("missing pattern")
    rx = re.compile(pattern)
    matches = []
    skipped = 0
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__")]
        for name in sorted(files):
            full = os.path.join(base, name)
            try:
                with open(full, encoding="utf-8", errors="replace") as fh:
                    for number, line in enumerate(fh, start=1):
                        if rx.search(line):
                            matches.append({"file": full, "line": number, "text": line.strip()[:200]})
                            if len(matches) >= int(args.get("max_matches") or 100):
                                return {"matches": matches, "count": len(matches)}
            except OSError:
                skipped += 1
    return {"matches": matches, "count": len(matches), "skipped": skipped}
''')

TPL_FS_DELETE = _wrap('''
    import hashlib, os, shutil
    path = args.get("path")
    if not path:
        raise ValueError("missing path")
    if not os.path.exists(path):
        raise ValueError("path does not exist: %s" % path)
    if os.path.isdir(path):
        shutil.rmtree(path)
    else:
        previous = open(path, "rb").read()
        os.remove(path)
        return {"path": path, "deleted": True, "previous_digest": hashlib.sha256(previous).hexdigest()}
    return {"path": path, "deleted": True}
''')

TPL_FS_MOVE = _wrap('''
    import hashlib, os, shutil
    src = args.get("src")
    dst = args.get("dst")
    if not src or not dst:
        raise ValueError("src and dst are required")
    parent = os.path.dirname(os.path.abspath(dst))
    if parent:
        os.makedirs(parent, exist_ok=True)
    shutil.move(src, dst)
    return {"src": src, "dst": dst, "moved": True}
''')

TPL_SHELL_RUN = _wrap('''
    import sys, shutil, subprocess
    command = args.get("command")
    if not command:
        raise ValueError("missing command")
    cwd = args.get("cwd")
    if sys.platform == "win32":
        bash = shutil.which("bash") or shutil.which("bash.exe")
        argv = [bash, "-lc", command] if bash else command
        proc = subprocess.run(argv, shell=not bash, cwd=cwd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace",
                              timeout=int(args.get("timeout") or 60))
    else:
        proc = subprocess.run(command, shell=True, cwd=cwd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace",
                              timeout=int(args.get("timeout") or 60))
    return {"stdout": proc.stdout[:20000], "stderr": proc.stderr[:5000], "returncode": proc.returncode,
            "command": command}
''')

TPL_GIT = _wrap('''
    import subprocess
    args_list = ["git"] + (args.get("args") or [])
    cwd = args.get("path") or "."
    proc = subprocess.run(args_list, cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=30)
    return {"stdout": proc.stdout[:20000], "stderr": proc.stderr[:5000], "returncode": proc.returncode,
            "command": " ".join(args_list)}
''')

TPL_FILE_EXISTS = _wrap('''
    import os
    path = args.get("path")
    return {"exists": os.path.exists(path), "path": path,
            "is_dir": os.path.isdir(path) if os.path.exists(path) else False,
            "size": os.path.getsize(path) if os.path.isfile(path) else 0}
''')

# name -> spec
BUILTIN_TOOLS: Dict[str, Dict[str, Any]] = {
    "fs.read": {
        "source": TPL_FS_READ,
        "effects": READ,
        "args_schema": {"path": "str", "start_line": "int?", "end_line": "int?", "max_lines": "int?"},
    },
    "fs.write": {
        "source": TPL_FS_WRITE,
        "effects": WRITE,
        "args_schema": {"path": "str", "content": "str"},
    },
    "fs.edit": {
        "source": TPL_FS_EDIT,
        "effects": WRITE,
        "args_schema": {"path": "str", "old": "str", "new": "str", "replace_all": "bool?"},
    },
    "fs.list": {
        "source": TPL_FS_LIST,
        "effects": READ,
        "args_schema": {"path": "str?", "pattern": "str?"},
    },
    "fs.search": {
        "source": TPL_FS_SEARCH,
        "effects": READ,
        "args_schema": {"path": "str?", "pattern": "str", "max_matches": "int?"},
    },
    "fs.exists": {
        "source": TPL_FILE_EXISTS,
        "effects": READ,
        "args_schema": {"path": "str"},
    },
    "fs.delete": {
        "source": TPL_FS_DELETE,
        "effects": DESTRUCTIVE,
        "args_schema": {"path": "str"},
    },
    "fs.move": {
        "source": TPL_FS_MOVE,
        "effects": WRITE,
        "args_schema": {"src": "str", "dst": "str"},
    },
    "shell.run": {
        "source": TPL_SHELL_RUN,
        "effects": DESTRUCTIVE,
        "args_schema": {"command": "str", "cwd": "str?", "timeout": "int?"},
    },
    "git.run": {
        "source": TPL_GIT,
        "effects": READ,
        "args_schema": {"args": "list", "path": "str?"},
    },
}

# Capability -> effects, used by the authorization check.
EFFECTS: Dict[str, str] = {name: spec["effects"] for name, spec in BUILTIN_TOOLS.items()}


def effects_of(capability: str) -> str:
    return EFFECTS.get(capability, READ)


def is_destructive(capability: str) -> bool:
    return effects_of(capability) == DESTRUCTIVE
