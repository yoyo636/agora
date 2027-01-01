"""High-value coding tools beyond the core nine.

Design rule: **more capability, not more context bloat.**
Every description is kept short, outputs are compact digests (HTTP load tests
return a status histogram instead of 40 verbose responses, JSON queries project
fields instead of dumping whole documents), and under a model-tier profile most
of these tools live behind ``ToolLoad`` until actually needed.
"""

from __future__ import annotations

import ast
import base64
import json
import os
import re
import shutil
import struct
import subprocess
import urllib.error
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .devtools import DevTool, ToolContext, _test_file_protected, tool_bash
from .proc import PYTHON_CMD, shell_env_prefix, text_run
from .runtime import detect_checks


# --------------------------------------------------------------------------
# MultiEdit
# --------------------------------------------------------------------------

def tool_multi_edit(args: Dict[str, Any], ctx: ToolContext) -> str:
    path = ctx.resolve(str(args.get("file_path") or ""))
    edits = args.get("edits")
    if not isinstance(edits, list) or not edits:
        return "Error: edits must be a non-empty array of {old_string, new_string}"
    if not path.exists():
        return "Error: file does not exist: %s" % path
    if _test_file_protected(path, ctx):
        return (
            "Error: Refused: %s is a protected test file in a make-the-tests-pass task. "
            "Fix the code under test instead." % path
        )
    text = path.read_text(encoding="utf-8", errors="replace")
    # Validate and apply on an in-memory copy so a bad Nth edit never leaves partial writes.
    for i, item in enumerate(edits):
        if not isinstance(item, dict):
            return "Error: edits[%d] must be an object" % i
        old = item.get("old_string")
        new = item.get("new_string")
        if not isinstance(old, str) or not old or not isinstance(new, str):
            return "Error: edits[%d] requires non-empty string old_string and string new_string" % i
        count = text.count(old)
        if count == 0:
            return "Error: edits[%d] old_string not found in %s (no changes were written; nothing applied)" % (i, path)
        if count > 1 and not item.get("replace_all"):
            return "Error: edits[%d] old_string appears %d times in %s; add context to make it unique (no changes written)" % (i, count, path)
        text = text.replace(old, new) if item.get("replace_all") else text.replace(old, new, 1)
    path.write_text(text, encoding="utf-8")
    return "Applied %d edit(s) atomically to %s (%d lines now)" % (len(edits), path, len(text.splitlines()))


# --------------------------------------------------------------------------
# TestRun / SyntaxCheck
# --------------------------------------------------------------------------

_FAIL_LINE_RE = re.compile(r"^(?:FAILED |FAIL: |ERROR: |E\s{2,}|.*AssertionError: ).+", re.MULTILINE)


def _summarize_test_output(raw: str) -> str:
    lines = raw.splitlines()
    exit_line = lines[-1] if lines and lines[-1].startswith("[exit ") else ""
    code_m = re.search(r"\[exit (\d+)\]", exit_line)
    code = int(code_m.group(1)) if code_m else (124 if "timed out" in raw.lower() else 1)
    failures = _FAIL_LINE_RE.findall(raw)
    # deduplicate while preserving order
    seen = set()
    uniq_fails = []
    for f in failures:
        f = f.strip()[:200]
        if f not in seen:
            seen.add(f)
            uniq_fails.append(f)
    summary = "Ran test suite: %s\n" % (("PASS [exit 0]" if code == 0 else "FAIL [exit %d]" % code))
    if uniq_fails:
        summary += "Failing checks (%d):\n%s\n" % (len(uniq_fails), "\n".join("  " + f for f in uniq_fails[:15]))
    # Compact body: pass keeps last 300 chars, fail keeps failing lines + last 1800 chars.
    if code == 0:
        tail = "\n".join(lines[:-1]).strip()[-300:]
        return summary + (("Summary tail:\n" + tail + "\n") if tail else "") + exit_line
    body_tail = "\n".join(lines[:-1]).strip()[-1800:]
    return summary + "Output tail:\n%s\n%s" % (body_tail, exit_line or "[exit %d]" % code)


def tool_test_run(args: Dict[str, Any], ctx: ToolContext) -> str:
    cmd = str(args.get("command") or "").strip()
    used = [cmd] if cmd else detect_checks(ctx.working_dir)
    if not used or not used[0]:
        return "Error: could not detect a project test command; pass command explicitly (e.g. '%s -m unittest discover -v')." % PYTHON_CMD
    timeout = max(5.0, min(600.0, float(args.get("timeout_s") or 180)))
    # Never serve stale same-second/same-size .pyc files after rapid edits: point Python's
    # bytecode cache prefix at an uncreatable path under os.devnull and disable .pyc writes.
    # Env prefix keeps tool_bash's timeout/[exit N] contract and avoids creating temp files.
    pyc_prefix = os.path.join(os.devnull, "agora-test-run-pyc")
    wrapped = shell_env_prefix({"PYTHONDONTWRITEBYTECODE": "1", "PYTHONPYCACHEPREFIX": pyc_prefix}) + used[0]
    raw = tool_bash({"command": wrapped, "timeout": int(timeout * 1000)}, ctx)
    if raw.startswith("Error:"):
        return raw
    return "[cmd] %s\n%s" % (used[0], _summarize_test_output(raw))


def tool_syntax_check(args: Dict[str, Any], ctx: ToolContext) -> str:
    paths = args.get("paths")
    if isinstance(paths, str):
        paths = [paths]
    if not isinstance(paths, list) or not paths:
        return "Error: paths must be a list of files to syntax-check"
    problems: List[str] = []
    checked = 0
    for raw in paths[:40]:
        p = ctx.resolve(str(raw))
        if not p.exists():
            problems.append("%s: file not found" % p)
            continue
        checked += 1
        if p.suffix == ".py":
            try:
                ast.parse(p.read_text(encoding="utf-8", errors="replace"), filename=str(p))
            except SyntaxError as exc:
                problems.append("%s:%s:%s %s" % (p, exc.lineno, exc.offset, exc.msg))
        elif p.suffix in (".js", ".mjs", ".cjs"):
            node = shutil.which("node")
            if node:
                proc = text_run([node, "--check", str(p)], capture_output=True, text=True, timeout=20)
                if proc.returncode != 0:
                    problems.append("%s: %s" % (p, (proc.stderr or "").strip()[:200]))
            else:
                problems.append("%s: node not installed; skipped JS check" % p)
    if problems:
        return "Syntax errors found (%d):\n%s\n[exit 1]" % (len(problems), "\n".join(problems))
    return "Syntax OK for %d file(s)\n[exit 0]" % checked


# --------------------------------------------------------------------------
# HttpBatch
# --------------------------------------------------------------------------

def _one_http(item: Dict[str, Any], base_url: str, timeout: float) -> Dict[str, Any]:
    url = str(item.get("url") or "")
    if base_url and url.startswith("/"):
        url = base_url.rstrip("/") + url
    method = str(item.get("method") or "GET").upper()
    headers = dict(item.get("headers") or {})
    data: Optional[bytes] = None
    if "json" in item and item["json"] is not None:
        data = json.dumps(item["json"]).encode("utf-8")
        headers.setdefault("Content-Type", "application/json")
    elif isinstance(item.get("data"), str):
        data = item["data"].encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read(65536).decode("utf-8", errors="replace")
            return {"status": resp.status, "body": body}
    except urllib.error.HTTPError as exc:
        return {"status": exc.code, "body": exc.read(32768).decode("utf-8", errors="replace")}
    except Exception as exc:
        return {"status": 0, "body": "%s: %s" % (type(exc).__name__, exc)}


def tool_http_batch(args: Dict[str, Any], ctx: ToolContext) -> str:
    requests = args.get("requests")
    if not isinstance(requests, list) or not requests:
        return "Error: requests must be a non-empty array of {url, method?, json?, headers?}"
    requests = requests[:400]
    base_url = str(args.get("base_url") or "")
    timeout = max(1.0, min(60.0, float(args.get("timeout_s") or 10)))
    workers = max(1, min(32, int(args.get("workers") or 8)))
    results = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_one_http, it if isinstance(it, dict) else {}, base_url, timeout) for it in requests]
        for fut in futures:
            results.append(fut.result())
    statuses: Dict[str, int] = {}
    for r in results:
        key = str(r["status"]) if r["status"] else "conn_error"
        statuses[key] = statuses.get(key, 0) + 1
    samples = [r for r in results if not (200 <= r["status"] < 300)][:5]
    for s in samples:
        s["body"] = s["body"][:400]
    compact = {"total": len(results), "statuses": statuses, "error_samples": samples}
    return json.dumps(compact, ensure_ascii=False)


# --------------------------------------------------------------------------
# GitDiff / WebFetch / JsonQuery / FindSymbol
# --------------------------------------------------------------------------

def tool_git_diff(args: Dict[str, Any], ctx: ToolContext) -> str:
    mode = str(args.get("mode") or "diff")
    argv = ["git", "--no-pager"]
    if mode == "status":
        argv += ["status", "--short"]
    elif mode == "log":
        argv += ["log", "--oneline", "-n", str(min(30, max(1, int(args.get("count") or 10))))]
    elif mode == "stat":
        argv += ["diff", "--stat"]
    else:
        argv += ["diff"]
        if mode == "staged":
            argv.append("--cached")
        target = args.get("path")
        if target:
            argv += ["--", str(target)]
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        proc = text_run(argv, cwd=str(ctx.working_dir), env=env, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "Error: git failed to run: %s" % exc
    out = (proc.stdout or "").strip()
    err = (proc.stderr or "").strip()
    if proc.returncode != 0:
        return "Error: git %s failed: %s" % (mode, (err or out)[:500])
    max_chars = max(500, min(20000, int(args.get("max_chars") or 6000)))
    if len(out) > max_chars:
        out = out[:max_chars] + "\n...[truncated; %d chars total]" % len(out)
    return out or "(empty git %s output)" % mode


_TAG_RE = re.compile(r"<[^>]+>")


def _html_to_text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript|svg)\b.*?</\1>", " ", html)
    html = re.sub(r"(?i)</?(?:p|div|br|li|h[1-6]|tr|section|article)\b[^>]*>", "\n", html)
    text = _TAG_RE.sub(" ", html)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text)
    for entity, ch in (("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&nbsp;", " "), ("&#39;", "'")):
        text = text.replace(entity, ch)
    return text.strip()


def tool_web_fetch(args: Dict[str, Any], ctx: ToolContext) -> str:
    url = str(args.get("url") or "").strip()
    if not url.startswith(("http://", "https://")):
        return "Error: url must start with http:// or https://"
    max_chars = max(500, min(30000, int(args.get("max_chars") or 5000)))
    req = urllib.request.Request(url, headers={"User-Agent": "AgoraAgent/1.0 (+https://github.com/yoyo636/agora)"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            ctype = str(resp.headers.get("Content-Type") or "")
            raw = resp.read(600000)
            status = resp.status
    except urllib.error.HTTPError as exc:
        return "Error: HTTP %d fetching %s" % (exc.code, url)
    except Exception as exc:
        return "Error: fetch failed: %s" % str(exc)[:200]
    charset = "utf-8"
    m = re.search(r"charset=([\w-]+)", ctype)
    if m:
        charset = m.group(1)
    text = raw.decode(charset, errors="replace")
    if "html" in ctype.lower() or text.lstrip().lower().startswith(("<!doctype", "<html")):
        text = _html_to_text(text)
    if len(text) > max_chars:
        text = text[:max_chars] + "\n...[truncated; %d chars total]" % len(text)
    return "HTTP %d %s (%d chars)\n%s" % (status, ctype.split(";")[0], len(text), text)


def _walk_path(value: Any, path: str) -> Any:
    cur = value
    if not path or path == ".":
        return cur
    for seg in path.strip(".").split("."):
        if isinstance(cur, list):
            if seg == "*":
                return cur
            idx = int(seg)
            cur = cur[idx]
        elif isinstance(cur, dict):
            cur = cur[seg]
        else:
            raise KeyError(seg)
    return cur


def tool_json_query(args: Dict[str, Any], ctx: ToolContext) -> str:
    raw_file = args.get("file_path")
    data: Any
    if raw_file:
        p = ctx.resolve(str(raw_file))
        if not p.exists():
            return "Error: file does not exist: %s" % p
        try:
            data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
        except ValueError as exc:
            return "Error: invalid JSON in %s: %s" % (p, exc)
    elif "data" in args:
        data = args["data"]
    else:
        return "Error: pass file_path or data"
    path = str(args.get("path") or "")
    try:
        cur = _walk_path(data, path)
    except (KeyError, IndexError, ValueError) as exc:
        return "Error: path %r not found at segment %r (top-level keys/type: %s)" % (
            path, str(exc), list(data.keys())[:20] if isinstance(data, dict) else type(data).__name__
        )
    limit = max(1, min(200, int(args.get("limit") or 20)))
    total = None
    if isinstance(cur, list):
        total = len(cur)
        cur = cur[:limit]
    elif isinstance(cur, dict) and args.get("keys_only"):
        cur = list(cur.keys())[:limit]
    max_chars = max(300, min(16000, int(args.get("max_chars") or 4000)))
    rendered = json.dumps(cur, ensure_ascii=False)
    if len(rendered) > max_chars:
        rendered = rendered[:max_chars] + "\n...[truncated]"
    prefix = "type=%s%s" % (type(cur).__name__, (", showing %d of %d" % (len(cur), total)) if total is not None and isinstance(cur, list) else "")
    return "%s\n%s" % (prefix, rendered)


_SYMBOL_RE = r"(?:(?:async\s+)?def|class|function|func|type|interface|struct)\s+%s\b|(?:const|let|var)\s+%s\s*="


def tool_find_symbol(args: Dict[str, Any], ctx: ToolContext) -> str:
    symbol = str(args.get("name") or "").strip()
    if not symbol:
        return "Error: name is required"
    root = ctx.resolve(str(args.get("path") or "."))
    limit = max(1, min(100, int(args.get("limit") or 20)))
    if root.is_file():
        files = [root]
    elif root.is_dir():
        files = [p for p in sorted(root.rglob("*")) if p.is_file() and p.suffix in (".py", ".js", ".ts", ".mjs", ".jsx", ".tsx", ".go", ".rs", ".java", ".c", ".cpp", ".h") and not any(part in ("node_modules", ".git", "venv", ".venv", "__pycache__", "dist") for part in p.parts)]
    else:
        return "Error: path does not exist: %s" % root
    try:
        pat = re.compile(_SYMBOL_RE % (re.escape(symbol), re.escape(symbol)))
    except re.error as exc:
        return "Error: bad name pattern: %s" % exc
    hits: List[str] = []
    for f in files[:2000]:
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines, 1):
            if pat.search(line):
                try:
                    rel = str(f.relative_to(ctx.working_dir))
                except ValueError:
                    rel = str(f)
                hits.append("%s:%d: %s" % (rel, i, line.strip()[:160]))
                if len(hits) >= limit:
                    return "Found %d definition(s) (limit %d):\n%s" % (len(hits), limit, "\n".join(hits))
    return "Found %d definition(s):\n%s" % (len(hits), "\n".join(hits)) if hits else "No definition of %r found under %s" % (symbol, root)


# --------------------------------------------------------------------------
# ImageStats: pure-stdlib PNG measurement (no Pillow, no Blender needed)
# --------------------------------------------------------------------------

def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c


def _decode_png(path: Path) -> Tuple[int, int, int, bytearray]:
    raw = path.read_bytes()
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG file")
    pos = 8
    width = height = bit_depth = color_type = 0
    interlace = 0
    idat = bytearray()
    while pos + 8 <= len(raw):
        (length,) = struct.unpack(">I", raw[pos:pos + 4])
        ctype = raw[pos + 4:pos + 8]
        chunk = raw[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height, bit_depth, color_type, _, _, interlace = struct.unpack(">IIBBBBB", chunk)
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    if bit_depth != 8 or interlace != 0 or color_type not in (0, 2, 4, 6):
        raise ValueError("unsupported PNG format (need 8-bit non-interlaced grayscale/RGB/RGBA, got depth=%d type=%d)" % (bit_depth, color_type))
    channels = {0: 1, 2: 3, 4: 2, 6: 4}[color_type]
    data = zlib.decompress(bytes(idat))
    stride = width * channels
    out = bytearray(height * stride)
    prev = bytearray(stride)
    i = 0
    for y in range(height):
        ftype = data[i]
        i += 1
        row = bytearray(data[i:i + stride])
        i += stride
        if ftype == 1:
            for x in range(channels, stride):
                row[x] = (row[x] + row[x - channels]) & 0xFF
        elif ftype == 2:
            for x in range(stride):
                row[x] = (row[x] + prev[x]) & 0xFF
        elif ftype == 3:
            for x in range(stride):
                left = row[x - channels] if x >= channels else 0
                row[x] = (row[x] + ((left + prev[x]) >> 1)) & 0xFF
        elif ftype == 4:
            for x in range(stride):
                left = row[x - channels] if x >= channels else 0
                up_left = prev[x - channels] if x >= channels else 0
                row[x] = (row[x] + _paeth(left, prev[x], up_left)) & 0xFF
        out[y * stride:(y + 1) * stride] = row
        prev = row
    return width, height, channels, out


def tool_image_stats(args: Dict[str, Any], ctx: ToolContext) -> str:
    p = ctx.resolve(str(args.get("path") or ""))
    if not p.exists():
        return "Error: file does not exist: %s" % p
    try:
        w, h, ch, buf = _decode_png(p)
    except (OSError, ValueError, zlib.error) as exc:
        return "Error: could not decode %s: %s" % (p.name, exc)
    target = args.get("target_rgb")
    tol = float(args.get("tolerance") or 0.2)
    dominance = args.get("channel")  # e.g. "b" means b > r + margin and b > g + margin
    margin = float(args.get("margin") or 0.12)
    step = max(1, int((w * h / 120000)))
    step = max(1, min(step, 20))
    n = 0
    sr = sg = sb = 0.0
    lums: List[float] = []
    matched = 0
    min_x, min_y, max_x, max_y = w, h, -1, -1
    for y in range(0, h, step):
        base = y * w * ch
        for x in range(0, w, step):
            idx = base + x * ch
            if ch == 1:
                r = g = b = buf[idx] / 255.0
            else:
                r, g, b = buf[idx] / 255.0, buf[idx + 1] / 255.0, buf[idx + 2] / 255.0
            n += 1
            sr += r
            sg += g
            sb += b
            lums.append(0.2126 * r + 0.7152 * g + 0.0722 * b)
            ok = False
            if isinstance(target, (list, tuple)) and len(target) >= 3:
                ok = abs(r - float(target[0])) <= tol and abs(g - float(target[1])) <= tol and abs(b - float(target[2])) <= tol
            elif dominance == "b":
                ok = b > r + margin and b > g + margin
            if ok:
                matched += 1
                min_x, max_x = min(min_x, x), max(max_x, x)
                min_y, max_y = min(min_y, y), max(max_y, y)
    mean_lum = sum(lums) / max(1, len(lums))
    std_lum = (sum((v - mean_lum) ** 2 for v in lums) / max(1, len(lums))) ** 0.5
    out: Dict[str, Any] = {
        "size": [w, h],
        "mean_rgb": [round(sr / max(1, n), 3), round(sg / max(1, n), 3), round(sb / max(1, n), 3)],
        "luminance_mean": round(mean_lum, 4),
        "luminance_std": round(std_lum, 4),
    }
    if isinstance(target, (list, tuple)) and len(target) >= 3 or dominance == "b":
        out["coverage_pct"] = round(100.0 * matched / max(1, n), 2)
        out["match_bbox"] = [min_x, min_y, max_x, max_y] if matched else None
    return json.dumps(out, ensure_ascii=False)


# --------------------------------------------------------------------------
# ViewImage: attach an image to the next model request (vision models only)
# --------------------------------------------------------------------------

MAX_VISION_IMAGE_BYTES = 2_000_000
MAX_VISION_IMAGE_DIM = 1568


def _encode_png_chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def _downscale_png(width: int, height: int, channels: int, buf: bytearray, max_dim: int) -> Tuple[bytes, int, int]:
    """Nearest-neighbour pure-stdlib PNG downscale so big renders don't blow the context."""
    scale = max(width, height) / float(max_dim)
    nw = max(1, int(round(width / scale)))
    nh = max(1, int(round(height / scale)))
    out = bytearray(nw * nh * channels)
    for y in range(nh):
        sy = min(height - 1, int((y + 0.5) * height / nh))
        for x in range(nw):
            sx = min(width - 1, int((x + 0.5) * width / nw))
            src = (sy * width + sx) * channels
            dst = (y * nw + x) * channels
            out[dst:dst + channels] = buf[src:src + channels]
    raw = bytearray()
    for y in range(nh):
        raw.append(0)  # filter type 0 (None) per row
        raw += out[y * nw * channels:(y + 1) * nw * channels]
    color_type = {1: 0, 2: 4, 3: 2, 4: 6}[channels]
    ihdr = struct.pack(">IIBBBBB", nw, nh, 8, color_type, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + _encode_png_chunk(b"IHDR", ihdr)
        + _encode_png_chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + _encode_png_chunk(b"IEND", b"")
    )
    return png, nw, nh


def _jpeg_size(raw: bytes) -> Tuple[int, int]:
    i = 2
    n = len(raw)
    while i + 9 < n:
        if raw[i] != 0xFF:
            i += 1
            continue
        marker = raw[i + 1]
        if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7:
            i += 2
            continue
        seg_len = struct.unpack(">H", raw[i + 2:i + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            h, w = struct.unpack(">HH", raw[i + 5:i + 9])
            return w, h
        i += 2 + seg_len
    return 0, 0


def tool_view_image(args: Dict[str, Any], ctx: ToolContext) -> str:
    raw_path = str(args.get("file_path") or args.get("path") or "").strip()
    if not raw_path:
        return "Error: file_path is required"
    p = ctx.resolve(raw_path)
    if not p.exists():
        return "Error: file does not exist: %s" % p
    if not ctx.state.get("vision_enabled"):
        return (
            "Error: ViewImage is disabled because the active model profile has no vision support "
            "(or --vision off was set). Use ImageStats for text-only pixel statistics instead."
        )
    try:
        raw = p.read_bytes()
    except OSError as exc:
        return "Error: cannot read %s: %s" % (p, exc)
    max_bytes = int(args.get("max_bytes") or MAX_VISION_IMAGE_BYTES)
    max_dim = int(args.get("max_dimension") or MAX_VISION_IMAGE_DIM)
    media = ""
    w = h = 0
    note = ""
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        media = "image/png"
        try:
            w, h, ch, buf = _decode_png(p)
        except (ValueError, zlib.error) as exc:
            return "Error: could not decode %s: %s" % (p.name, exc)
        if max(w, h) > max_dim:
            raw, nw, nh = _downscale_png(w, h, ch, buf, max_dim)
            note = " (downscaled from %dx%d to %dx%d to stay under %d px)" % (w, h, nw, nh, max_dim)
            w, h = nw, nh
    elif raw[:3] == b"\xff\xd8\xff":
        media = "image/jpeg"
        w, h = _jpeg_size(raw)
    elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        media = "image/webp"
    else:
        return "Error: unsupported image format for %s (PNG, JPEG or WebP only)" % p.name
    if len(raw) > max_bytes:
        return (
            "Error: %s is %d bytes, over the %d byte vision limit. Render at a lower resolution "
            "(e.g. smaller BlenderRender resolution / resolution_percentage) and call ViewImage again."
            % (p.name, len(raw), max_bytes)
        )
    ctx.state.setdefault("pending_images", []).append(
        {
            "path": str(p),
            "media_type": media,
            "data": base64.b64encode(raw).decode("ascii"),
            "width": w,
            "height": h,
            "bytes": len(raw),
        }
    )
    dims = (" %dx%d" % (w, h)) if w and h else ""
    return "Image attached: %s (%s%s, %d bytes)%s. You will see it directly in the next message." % (
        p.name, media, dims, len(raw), note
    )


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------

def extra_tools() -> List[DevTool]:
    return [
        DevTool(
            name="MultiEdit",
            description="Apply several exact string replacements to one file atomically; all edits are checked before writing, so one bad edit writes nothing. Read the file first.",
            schema={
                "type": "object",
                "properties": {
                    "file_path": {"type": "string"},
                    "edits": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "old_string": {"type": "string"},
                                "new_string": {"type": "string"},
                                "replace_all": {"type": "boolean"},
                            },
                            "required": ["old_string", "new_string"],
                        },
                    },
                },
                "required": ["file_path", "edits"],
            },
            handler=tool_multi_edit,
        ),
        DevTool(
            name="TestRun",
            description="Run the project's test command (auto-detected, or pass command) and return a compact pass/fail digest with failing test names and exit code.",
            schema={
                "type": "object",
                "properties": {
                    "command": {"type": "string", "description": "Optional shell test command; auto-detected when omitted"},
                    "timeout_s": {"type": "number", "description": "Timeout in seconds (default 180)"},
                },
            },
            handler=tool_test_run,
        ),
        DevTool(
            name="SyntaxCheck",
            description="Fast syntax check for .py and .js/.mjs/.cjs files without running the code. Returns line/column of the first error.",
            schema={
                "type": "object",
                "properties": {"paths": {"type": "array", "items": {"type": "string"}}},
                "required": ["paths"],
            },
            handler=tool_syntax_check,
            read_only=True,
        ),
        DevTool(
            name="HttpBatch",
            description="Send many HTTP requests concurrently and return a compact status histogram plus a few non-2xx body samples, instead of many verbose single responses.",
            schema={
                "type": "object",
                "properties": {
                    "requests": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "url": {"type": "string"},
                                "method": {"type": "string"},
                                "json": {},
                                "headers": {"type": "object"},
                            },
                            "required": ["url"],
                        },
                    },
                    "base_url": {"type": "string", "description": "Prefix for relative URLs like /transfer"},
                    "workers": {"type": "integer", "description": "Concurrent workers (default 8, max 32)"},
                    "timeout_s": {"type": "number"},
                },
                "required": ["requests"],
            },
            handler=tool_http_batch,
        ),
        DevTool(
            name="GitDiff",
            description="Inspect git status, diff, staged diff, stat summary or recent commits with a bounded output size.",
            schema={
                "type": "object",
                "properties": {
                    "mode": {"type": "string", "enum": ["status", "diff", "staged", "stat", "log"]},
                    "path": {"type": "string"},
                    "count": {"type": "integer"},
                    "max_chars": {"type": "integer"},
                },
            },
            handler=tool_git_diff,
            read_only=True,
        ),
        DevTool(
            name="WebFetch",
            description="Fetch a URL and return readable text (scripts and HTML tags stripped) capped to max_chars. Good for docs lookup without flooding context.",
            schema={
                "type": "object",
                "properties": {
                    "url": {"type": "string"},
                    "max_chars": {"type": "integer"},
                },
                "required": ["url"],
            },
            handler=tool_web_fetch,
            read_only=True,
        ),
        DevTool(
            name="JsonQuery",
            description="Extract a nested value from a JSON file (or inline data) using a dotted path like data.items.0, with list limit and character cap.",
            schema={
                "type": "object",
                "properties": {
                    "file_path": {"type": "string"},
                    "data": {},
                    "path": {"type": "string"},
                    "limit": {"type": "integer"},
                    "max_chars": {"type": "integer"},
                },
            },
            handler=tool_json_query,
            read_only=True,
        ),
        DevTool(
            name="FindSymbol",
            description="Find function, class, struct or const definitions by name across source files; returns compact file:line: signature lines.",
            schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "path": {"type": "string", "description": "Directory or file (default '.')"},
                    "limit": {"type": "integer"},
                },
                "required": ["name"],
            },
            handler=tool_find_symbol,
            read_only=True,
        ),
        DevTool(
            name="ImageStats",
            description="Measure a PNG directly in Python (no Blender/Pillow): dimensions, mean RGB, luminance stats, and optional colour coverage and bounding box.",
            schema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path to a .png file"},
                    "target_rgb": {"type": "array", "description": "Optional [r,g,b] in 0..1 to measure colour coverage"},
                    "tolerance": {"type": "number"},
                    "channel": {"type": "string", "enum": ["b"], "description": "Alternative: 'b' counts pixels where blue dominates"},
                    "margin": {"type": "number"},
                },
                "required": ["path"],
            },
            handler=tool_image_stats,
            read_only=True,
        ),
        DevTool(
            name="ViewImage",
            description="Attach a PNG/JPEG/WebP image (e.g. a render) to your next message so a vision-capable model can look at it directly. Auto-downscales large PNGs. Disabled without vision support.",
            schema={
                "type": "object",
                "properties": {
                    "file_path": {"type": "string", "description": "Path to the image file"},
                    "max_dimension": {"type": "number", "description": "Optional longest-edge cap (default 1568 px; PNG only)"},
                    "max_bytes": {"type": "number", "description": "Optional byte cap (default 2000000)"},
                },
                "required": ["file_path"],
            },
            handler=tool_view_image,
            read_only=True,
        ),
    ]
