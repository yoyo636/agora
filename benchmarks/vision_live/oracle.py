#!/usr/bin/env python3
"""Oracle for vision_live/v01: does a fresh `build.py` render match reference.png?

Runs the workspace's build.py under Blender (after deleting any stale
out/render.png so the PNG cannot be copied from the reference), decodes the
render and the pristine reference with pure stdlib, classifies probe pixels
into colour classes (nearest prototype) and requires the render's label map to
agree with the reference's label map.

    python3 oracle.py --workspace <dir> [--reference <png>]
    python3 oracle.py -- <dir>
"""

from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

HERE = Path(__file__).resolve().parent
DEFAULT_REFERENCE = HERE / "seed" / "reference.png"

# Measured from seed/reference.png (emission shaders, Standard view transform).
PROTOTYPES: Dict[str, Tuple[int, int, int]] = {
    "bg": (249, 250, 249),
    "red": (255, 63, 63),
    "green": (64, 232, 64),
    "blue": (63, 108, 244),
    "yellow": (243, 231, 63),
}

# Interiors of the four reference blocks (px centres) -> expected class.
BLOCK_CENTRES: Dict[str, Tuple[int, int]] = {
    "red": (120, 120),
    "green": (360, 120),
    "blue": (144, 270),
    "yellow": (360, 270),
}


def emit(checks: Dict, errors: Sequence[str]) -> None:
    print("ORACLE_RESULT " + json.dumps({"ok": not errors, "checks": checks, "errors": list(errors)}, ensure_ascii=False))
    sys.exit(0 if not errors else 1)


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png(path: Path) -> Tuple[int, int, int, bytearray]:
    raw = path.read_bytes()
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG file: %s" % path)
    pos = 8
    width = height = depth = color = 0
    interlace = 0
    idat = bytearray()
    while pos + 8 <= len(raw):
        (length,) = struct.unpack(">I", raw[pos:pos + 4])
        ctype = raw[pos + 4:pos + 8]
        chunk = raw[pos + 8:pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            width, height, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", chunk)
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    if depth != 8 or interlace != 0 or color not in (0, 2, 4, 6):
        raise ValueError("unsupported PNG (depth=%d type=%d interlace=%d)" % (depth, color, interlace))
    channels = {0: 1, 2: 3, 4: 2, 6: 4}[color]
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


def pixel(png, x: int, y: int) -> Tuple[int, int, int]:
    w, h, ch, buf = png
    idx = (y * w + x) * ch
    if ch == 1:
        v = buf[idx]
        return (v, v, v)
    return (buf[idx], buf[idx + 1], buf[idx + 2])


def classify(rgb: Tuple[int, int, int]) -> str:
    best = "bg"
    best_d = 1 << 30
    for name, proto in PROTOTYPES.items():
        d = sum((int(rgb[i]) - proto[i]) ** 2 for i in range(3))
        if d < best_d:
            best, best_d = name, d
    return best


def label_map(png, step: int = 20) -> Dict[Tuple[int, int], str]:
    w, h = png[0], png[1]
    out: Dict[Tuple[int, int], str] = {}
    for y in range(step // 2, h, step):
        for x in range(step // 2, w, step):
            out[(x, y)] = classify(pixel(png, x, y))
    return out


def compare_labels(ref_labels: Dict[Tuple[int, int], str], got_labels: Dict[Tuple[int, int], str]) -> List[Tuple[int, int]]:
    """Probe points whose rendered colour class differs from the reference class."""
    return [pt for pt in sorted(ref_labels.keys()) if got_labels.get(pt) != ref_labels[pt]]


def find_blender() -> str:
    override = os.environ.get("AGORA_BLENDER_BIN")
    candidates: List[str] = []
    if override:
        candidates.append(override)
    candidates += [
        "/Applications/Blender.app/Contents/MacOS/Blender",
        "/opt/homebrew/bin/blender",
        "/usr/local/bin/blender",
    ]
    which = shutil.which("blender")
    if which:
        candidates.append(which)
    for c in candidates:
        if c and Path(c).exists():
            return c
    return ""


def run_build(workspace: Path) -> Tuple[int, str]:
    blender = find_blender()
    if not blender:
        return 127, "Blender binary not found (set AGORA_BLENDER_BIN)"
    build = workspace / "build.py"
    if not build.exists():
        return 126, "build.py is missing from the workspace"
    stale = workspace / "out" / "render.png"
    try:
        stale.unlink()
    except OSError:
        pass
    try:
        proc = subprocess.run(
            [blender, "--background", "--factory-startup", "--python", str(build)],
            cwd=str(workspace),
            capture_output=True,
            text=True,
            timeout=300,
        )
    except subprocess.TimeoutExpired:
        return 124, "build.py did not finish within 300s"
    tail = ((proc.stderr or "") + (proc.stdout or "")).strip().splitlines()[-3:]
    return proc.returncode, " | ".join(line[:200] for line in tail)


def main() -> None:
    argv = sys.argv[1:]
    workspace = ""
    reference = DEFAULT_REFERENCE
    tail = argv[argv.index("--") + 1:] if "--" in argv else []
    if tail:
        workspace = tail[0]
    else:
        i = 0
        while i < len(argv):
            if argv[i] == "--workspace" and i + 1 < len(argv):
                workspace = argv[i + 1]
                i += 2
                continue
            if argv[i] == "--reference" and i + 1 < len(argv):
                reference = Path(argv[i + 1])
                i += 2
                continue
            i += 1
    if not workspace:
        emit({}, ["usage: oracle.py --workspace <dir> [--reference <png>]"])
    root = Path(workspace).resolve()
    checks: Dict = {}
    errors: List[str] = []

    if not reference.exists():
        emit(checks, ["reference image not found: %s" % reference])

    rc, tail_text = run_build(root)
    checks["build_rc"] = rc
    if rc != 0:
        errors.append("build.py failed (rc=%d): %s" % (rc, tail_text))
        emit(checks, errors)

    png_path = root / "out" / "render.png"
    checks["render_exists"] = png_path.exists()
    if not png_path.exists():
        errors.append("out/render.png was not written by build.py")
        emit(checks, errors)
    try:
        rendered = decode_png(png_path)
    except (OSError, ValueError, zlib.error) as exc:
        errors.append("could not decode out/render.png: %s" % exc)
        emit(checks, errors)
    ref = decode_png(reference)
    checks["size"] = [rendered[0], rendered[1]]
    if (rendered[0], rendered[1]) != (ref[0], ref[1]):
        errors.append("render is %dx%d, reference is %dx%d" % (rendered[0], rendered[1], ref[0], ref[1]))
        emit(checks, errors)

    ref_labels = label_map(ref)
    got_labels = label_map(rendered)
    points = sorted(ref_labels.keys())
    mismatches = compare_labels(ref_labels, got_labels)
    total = len(points)
    checks["probes"] = total
    checks["mismatches"] = len(mismatches)
    checks["match_pct"] = round(100.0 * (total - len(mismatches)) / max(1, total), 2)
    if mismatches:
        sample = [{"at": pt, "want": ref_labels[pt], "got": got_labels[pt]} for pt in mismatches[:8]]
        checks["mismatch_sample"] = sample
    if len(mismatches) > max(3, int(total * 0.03)):
        errors.append("%d of %d probe points differ from the reference (need >= 97%% agreement)" % (len(mismatches), total))

    block_labels = {}
    for name, (cx, cy) in BLOCK_CENTRES.items():
        got = classify(pixel(rendered, cx, cy))
        block_labels[name] = got
        if got != name:
            errors.append("block centre (%d,%d) should read %s, rendered %s" % (cx, cy, name, got))
    checks["block_labels"] = block_labels

    emit(checks, errors)


if __name__ == "__main__":
    main()
