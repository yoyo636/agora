"""Tool registry and the forge.

A *tool* is code the agent wrote for itself. Tools are versioned, hashed and
stored on disk so that a later round can tell whether it is running the same
tool it ran last round.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .sandbox import SandboxResult
from .util import digest, ensure_dir, now, read_json, write_json

TPL_CSV_AGGREGATE = '''import csv, json, sys
from collections import defaultdict


def _num(raw):
    if raw is None:
        return None
    s = str(raw).strip().replace(",", "").replace("\\u00a5", "").replace("$", "").replace("%", "")
    if s == "":
        return None
    try:
        return float(s)
    except ValueError:
        return None


def run(args):
    path = args.get("path")
    if not path:
        raise ValueError("missing path")
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        fields = reader.fieldnames or []
        rows = list(reader)
    if not fields:
        raise ValueError("csv has no header")
    group_by = args.get("group_by")
    value_by = args.get("value_by")
    sample = rows[:50]
    numeric = [f for f in fields if any(_num(r.get(f)) is not None for r in sample)]
    if value_by not in fields:
        value_by = numeric[0] if numeric else fields[-1]
    if group_by not in fields:
        others = [f for f in fields if f != value_by]
        group_by = others[0] if others else fields[0]
    totals = defaultdict(float)
    counted = 0
    for row in rows:
        v = _num(row.get(value_by))
        if v is None:
            continue
        totals[(row.get(group_by) or "").strip()] += v
        counted += 1
    ordered = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))
    return {
        "rows": [{"key": k, "value": round(v, 4)} for k, v in ordered],
        "count": counted,
        "rows_total": len(rows),
        "fields": fields,
        "group_by": group_by,
        "value_by": value_by,
    }


if __name__ == "__main__":
    args = json.load(open(sys.argv[1], encoding="utf-8"))
    try:
        out = run(args)
    except Exception as exc:
        print("AGORA_RESULT " + json.dumps({"error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
    else:
        print("AGORA_RESULT " + json.dumps(out, ensure_ascii=False))
'''

TPL_TEXT_EXTRACT = '''import json, re, sys


def run(args):
    path = args.get("path")
    if not path:
        raise ValueError("missing path")
    pattern = args.get("pattern") or ".*"
    try:
        rx = re.compile(pattern)
    except re.error as exc:
        raise ValueError("bad pattern: %s" % exc)
    with open(path, encoding="utf-8", errors="replace") as fh:
        text = fh.read()
    matches = rx.findall(text)
    if matches and not isinstance(matches[0], str):
        matches = [m[0] if isinstance(m, tuple) and m else str(m) for m in matches]
    out = []
    for m in matches[:200]:
        out.append(m if isinstance(m, str) else str(m))
    return {"matches": out, "count": len(matches), "chars": len(text)}


if __name__ == "__main__":
    args = json.load(open(sys.argv[1], encoding="utf-8"))
    try:
        out = run(args)
    except Exception as exc:
        print("AGORA_RESULT " + json.dumps({"error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
    else:
        print("AGORA_RESULT " + json.dumps(out, ensure_ascii=False))
'''

TPL_HTTP_FETCH = '''import json, sys, urllib.request


def run(args):
    url = args.get("url")
    if not url:
        raise ValueError("missing url")
    method = (args.get("method") or "GET").upper()
    headers = args.get("headers") or {"User-Agent": "agora-agent/0.1"}
    body = args.get("body")
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=args.get("timeout", 15)) as resp:
            raw = resp.read().decode("utf-8", "replace")
            status = resp.getcode()
    except Exception as exc:
        return {"status": "error", "error": str(exc)}
    try:
        parsed = json.loads(raw)
        body_out = json.dumps(parsed, ensure_ascii=False)[:2000]
    except ValueError:
        body_out = raw[:2000]
    return {"status": status, "body": body_out, "bytes": len(raw)}


if __name__ == "__main__":
    args = json.load(open(sys.argv[1], encoding="utf-8"))
    try:
        out = run(args)
    except Exception as exc:
        print("AGORA_RESULT " + json.dumps({"error": "%s: %s" % (type(exc).__name__, exc)}, ensure_ascii=False))
    else:
        print("AGORA_RESULT " + json.dumps(out, ensure_ascii=False))
'''

def _wrap(body: str) -> str:
    import textwrap

    lines = textwrap.dedent(body.strip("\n")).splitlines()
    return (
        "import json, sys\n"
        "def run(args):\n"
        + "".join("    " + line + "\n" for line in lines)
        + "\nif __name__ == '__main__':\n"
        "    args = json.load(open(sys.argv[1], encoding='utf-8'))\n"
        "    try:\n"
        "        out = run(args)\n"
        "    except Exception as exc:\n"
        "        print('AGORA_RESULT ' + json.dumps({'error': '%s: %s' % (type(exc).__name__, exc)}, ensure_ascii=False))\n"
        "    else:\n"
        "        print('AGORA_RESULT ' + json.dumps(out, ensure_ascii=False))\n"
    )


TPL_JSON_QUERY = _wrap('''
    path = args.get("path")
    query = args.get("query") or ""
    data = json.load(open(path, encoding="utf-8"))
    cur = data
    for part in [p for p in query.split(".") if p]:
        if isinstance(cur, list) and part.isdigit():
            cur = cur[int(part)]
        elif isinstance(cur, dict):
            cur = cur.get(part)
        else:
            cur = None
            break
    matches = cur if isinstance(cur, list) else [cur]
    return {"matches": [json.dumps(m, ensure_ascii=False) if isinstance(m, (dict, list)) else m for m in matches[:50]], "count": len(matches)}
''')

TPL_WORDCOUNT = _wrap('''
    path = args.get("path")
    text = open(path, encoding="utf-8", errors="replace").read()
    return {"matches": [str(len(text.split())), str(len(text))], "count": len(text.split()), "chars": len(text), "lines": text.count("\\n")}
''')

TPL_HASH = _wrap('''
    import hashlib
    path = args.get("path")
    raw = open(path, "rb").read()
    h = hashlib.sha256(raw).hexdigest()
    return {"matches": [h], "count": 1}
''')

TPL_NORMALIZE = _wrap('''
    path = args.get("path")
    lines = [line.strip() for line in open(path, encoding="utf-8", errors="replace").read().splitlines()]
    lines = sorted(set(l for l in lines if l))
    return {"matches": lines[:100], "count": len(lines)}
''')

TPL_STATS = _wrap('''
    import statistics
    numbers = [float(x) for x in (args.get("numbers") or [])]
    if not numbers:
        raise ValueError("need numbers")
    mean = sum(numbers) / len(numbers)
    out = {"mean": round(mean, 4), "median": statistics.median(numbers), "min": min(numbers), "max": max(numbers)}
    return {"matches": [str(out["mean"]), str(out["median"])], "count": len(numbers), **out}
''')

TPL_TIME_DIFF = _wrap('''
    import datetime
    fmt = args.get("format") or "%Y-%m-%d"
    a = datetime.datetime.strptime(args.get("start"), fmt)
    b = datetime.datetime.strptime(args.get("end"), fmt)
    days = round((b - a).total_seconds() / 86400, 4)
    return {"matches": [str(days)], "count": 1, "days": days}
''')

TPL_LOG_ERRORS = _wrap('''
    path = args.get("path")
    levels = ("ERROR", "WARN", "INFO")
    counts = {k: 0 for k in levels}
    for line in open(path, encoding="utf-8", errors="replace"):
        upper = line.upper()
        for level in levels:
            if level in upper:
                counts[level] += 1
                break
    return {"matches": ["%s=%d" % (k, counts[k]) for k in levels], "count": sum(counts.values()), "levels": counts}
''')

TPL_TEXT_REVERSE = _wrap('''
    path = args.get("path")
    text = open(path, encoding="utf-8", errors="replace").read().strip()
    rev = text[::-1]
    return {"matches": [rev[:200]], "count": 1, "reversed": rev}
''')


TEMPLATES: Dict[str, Dict[str, Any]] = {
    "csv.aggregate": {
        "source": TPL_CSV_AGGREGATE,
        "args_schema": {"path": "str", "group_by": "str?", "value_by": "str?"},
        "fixture": {
            "filename": "fixture.csv",
            "content": "地区,销售额\n华东,120\n华北,80\n华东,30\n",
            "args": {"path": "fixture.csv"},
            "expect_rows": 2,
        },
    },
    "text.extract": {
        "source": TPL_TEXT_EXTRACT,
        "args_schema": {"path": "str", "pattern": "str?"},
        "fixture": {
            "filename": "fixture.txt",
            "content": "order-1 ok\norder-2 failed\norder-3 ok\n",
            "args": {"path": "fixture.txt", "pattern": "order-\\d+"},
            "expect_rows": 3,
        },
    },
    "json.query": {
        "source": TPL_JSON_QUERY,
        "args_schema": {"path": "str", "query": "str?"},
        "fixture": {
            "filename": "fixture.json",
            "content": '{"user": {"name": "linbo", "tags": ["a", "b"]}}',
            "args": {"path": "fixture.json", "query": "user.name"},
            "expect_rows": 1,
        },
    },
    "text.wordcount": {
        "source": TPL_WORDCOUNT,
        "args_schema": {"path": "str"},
        "fixture": {
            "filename": "fixture.txt",
            "content": "one two three\nfour\n",
            "args": {"path": "fixture.txt"},
            "expect_rows": 2,
        },
    },
    "data.hash": {
        "source": TPL_HASH,
        "args_schema": {"path": "str"},
        "fixture": {
            "filename": "fixture.txt",
            "content": "hello",
            "args": {"path": "fixture.txt"},
            "expect_rows": 1,
        },
    },
    "text.normalize": {
        "source": TPL_NORMALIZE,
        "args_schema": {"path": "str"},
        "fixture": {
            "filename": "fixture.txt",
            "content": "b\na\nb\n",
            "args": {"path": "fixture.txt"},
            "expect_rows": 2,
        },
    },
    "math.stats": {
        "source": TPL_STATS,
        "args_schema": {"numbers": "list"},
        "fixture": None,
        "selftest_args": {"numbers": [1, 2, 3]},
    },
    "time.diff": {
        "source": TPL_TIME_DIFF,
        "args_schema": {"start": "str", "end": "str"},
        "fixture": None,
        "selftest_args": {"start": "2026-01-01", "end": "2026-01-11"},
    },
    "log.errors": {
        "source": TPL_LOG_ERRORS,
        "args_schema": {"path": "str"},
        "fixture": {
            "filename": "fixture.log",
            "content": "INFO start\nERROR boom\nWARN slow\nERROR again\n",
            "args": {"path": "fixture.log"},
            "expect_rows": 3,
        },
    },
    "text.reverse": {
        "source": TPL_TEXT_REVERSE,
        "args_schema": {"path": "str"},
        "fixture": {
            "filename": "fixture.txt",
            "content": "abc",
            "args": {"path": "fixture.txt"},
            "expect_rows": 1,
        },
    },
    "http.fetch": {
        "source": TPL_HTTP_FETCH,
        "args_schema": {"url": "str", "method": "str?", "body": "any?"},
        "fixture": None,
    },
}


@dataclass
class Tool:
    name: str
    version: int
    source: str
    capabilities: List[str] = field(default_factory=list)
    args_schema: Dict[str, Any] = field(default_factory=dict)
    origin: str = "forged"
    effects: str = "read"
    created_at: float = field(default_factory=now)
    hash: str = ""

    def compute_hash(self) -> str:
        return digest(
            {
                "name": self.name,
                "version": self.version,
                "source": self.source,
                "capabilities": sorted(self.capabilities),
            }
        )

    def as_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["hash"] = self.hash or self.compute_hash()
        return data


class ToolRegistry:
    """Durable store of forged tools, one directory per tool.

    Reads are cached against cheap stat fingerprints: ``capability_map`` runs
    several times per task (and on every regression replay), and re-reading and
    parsing every ``v*.json`` plus ``v*.py`` each time dominated a capitalization
    cycle. A directory's own mtime catches versions added or removed by another
    process; the (mtime, size) of each cached version file catches in-place
    rewrites, which never touch the parent directory's mtime.
    """

    def __init__(self, root: Path):
        self.root = Path(root)
        ensure_dir(self.root)
        self._versions: Dict[str, tuple] = {}
        self._names: Optional[tuple] = None

    def _dir(self, name: str) -> Path:
        return ensure_dir(self.root / name)

    @staticmethod
    def _mtime(path: Path) -> Optional[int]:
        try:
            return path.stat().st_mtime_ns
        except OSError:
            return None

    @staticmethod
    def _files_sig(files: List[Path]) -> tuple:
        out = []
        for path in files:
            try:
                stat = path.stat()
            except OSError:
                out.append(None)
                continue
            out.append((stat.st_mtime_ns, stat.st_size))
        return tuple(out)

    def add(self, tool: Tool) -> Tool:
        tool.hash = tool.compute_hash()
        d = self._dir(tool.name)
        (d / ("v%d.py" % tool.version)).write_text(tool.source, encoding="utf-8")
        write_json(d / ("v%d.json" % tool.version), tool.as_dict())
        self._versions.pop(tool.name, None)
        self._names = None
        return tool

    def versions(self, name: str) -> List[Tool]:
        d = self.root / name
        dir_mtime = self._mtime(d)
        if dir_mtime is None:
            self._versions.pop(name, None)
            return []
        cached = self._versions.get(name)
        if cached is not None and cached[0] == dir_mtime and self._files_sig(cached[2]) == cached[1]:
            return list(cached[3])
        out = []
        files: List[Path] = []
        for meta in sorted(d.glob("v*.json")):
            data = read_json(meta, {}) or {}
            src = d / (meta.stem + ".py")
            if src.exists():
                data["source"] = src.read_text(encoding="utf-8")
                out.append(Tool(**{k: v for k, v in data.items() if k in Tool.__dataclass_fields__}))
                files.extend((meta, src))
        self._versions[name] = (dir_mtime, self._files_sig(files), files, out)
        return list(out)

    def get(self, name: str, version: Optional[int] = None) -> Optional[Tool]:
        versions = self.versions(name)
        if not versions:
            return None
        if version is None:
            return max(versions, key=lambda t: t.version)
        for t in versions:
            if t.version == version:
                return t
        return None

    def names(self) -> List[str]:
        sig = self._mtime(self.root)
        if self._names is not None and self._names[0] == sig:
            return list(self._names[1])
        names = sorted(p.name for p in self.root.iterdir() if p.is_dir())
        self._names = (sig, names)
        return list(names)

    def capability_map(self) -> Dict[str, List[str]]:
        out: Dict[str, List[str]] = {}
        for name in self.names():
            tool = self.get(name)
            if tool is None:
                continue
            for cap in tool.capabilities:
                out.setdefault(cap, []).append(tool.name)
        return {k: sorted(v) for k, v in out.items()}

    def capabilities(self) -> List[str]:
        return sorted(self.capability_map().keys())

    def remove(self, name: str, version: int) -> bool:
        d = self.root / name
        meta = d / ("v%d.json" % version)
        if not meta.exists():
            return False
        meta.unlink()
        src = d / ("v%d.py" % version)
        if src.exists():
            src.unlink()
        if d.exists() and not any(d.iterdir()):
            d.rmdir()
        self._versions.pop(name, None)
        self._names = None
        return True


class Toolsmith:
    """Turns a capability gap into working code."""

    def __init__(
        self,
        registry: ToolRegistry,
        sandbox,
        coder: Optional[Callable[[str, str], str]] = None,
    ):
        self.registry = registry
        self.sandbox = sandbox
        self.coder = coder

    def supports(self, capability: str) -> bool:
        return capability in TEMPLATES or self.coder is not None

    def forge(self, capability: str, description: str, selftest_args: Optional[Dict[str, Any]] = None) -> Tool:
        existing = self.registry.versions("cap_%s" % capability.replace(".", "_"))
        version = (max(t.version for t in existing) + 1) if existing else 1
        name = "cap_%s" % capability.replace(".", "_")

        if capability in TEMPLATES:
            spec = TEMPLATES[capability]
            source = spec["source"]
            schema = spec["args_schema"]
        elif self.coder is not None:
            if hasattr(self.coder, "generate"):
                generated = self.coder.generate(capability, description)
                source = generated["source"]
                schema = _infer_schema(source)
                self.example_args = getattr(self, "example_args", {})
                self.example_args[name] = generated.get("example_args") or {}
            else:
                source = self.coder(capability, description)
                schema = _infer_schema(source)
        else:
            raise UnsupportedCapability(capability)

        tool = Tool(
            name=name,
            version=version,
            source=source,
            capabilities=[capability],
            args_schema=schema,
            origin="forged",
        )
        self.registry.add(tool)
        return tool

    def selftest(self, tool: Tool, args: Optional[Dict[str, Any]] = None) -> Any:
        """Run the tool against a fixture and check it produces rows.

        This is the cheapest possible proof that freshly forged code actually
        works, before it is allowed anywhere near the regression suite.
        """
        spec = TEMPLATES.get(tool.capabilities[0]) if tool.capabilities else None
        if spec is None:
            return None
        fixture = spec.get("fixture")
        if not fixture:
            run_args = dict(spec.get("selftest_args") or {})
            if not run_args:
                return None
            for key, value in (args or {}).items():
                if value is not None:
                    run_args[key] = value
            return self.sandbox.run_python(tool.source, run_args, timeout=20.0)
        run_args = dict(fixture["args"])
        for key, value in (args or {}).items():
            if value is not None:
                run_args[key] = value
        result = self.sandbox.run_python(
            tool.source,
            run_args,
            timeout=20.0,
            files={fixture["filename"]: fixture["content"]},
        )
        expect_rows = fixture.get("expect_rows")
        if result.ok and expect_rows is not None:
            value = result.value if isinstance(result.value, dict) else {}
            rows = value.get("rows") or value.get("matches") or []
            if len(rows) < expect_rows:
                return SandboxResult(False, result.value, result.stdout, "selftest produced %d rows" % len(rows), result.returncode, False)
        return result

    def remove(self, name: str, version: int) -> bool:
        return self.registry.remove(name, version)


class UnsupportedCapability(Exception):
    pass


def _infer_schema(source: str) -> Dict[str, Any]:
    """Read parameter names straight out of the generated code.

    A coder-written tool documents itself through args.get("x") calls; that is
    more reliable than asking the model to also write a schema.
    """
    import re

    schema: Dict[str, Any] = {}
    for match in re.finditer(r"args\.get\(\s*['\"]([\w-]+)['\"]|args\[\s*['\"]([\w-]+)['\"]\s*\]", source):
        name = match.group(1) or match.group(2)
        if name and name not in schema:
            schema[name] = "any"
    return schema
