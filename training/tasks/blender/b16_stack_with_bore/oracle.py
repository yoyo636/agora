"""Oracle b16: exact stack dims/centres, applied boolean through-bore (ray parity),
three exact materials, GLB round-trip with the bore included."""

import json
import math
import subprocess
import sys
from pathlib import Path

import bpy


def workdir() -> Path:
    tail = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not tail:
        raise SystemExit("usage: oracle.py -- <workdir>")
    return Path(tail[0]).resolve()


def emit(checks, errors):
    print("ORACLE_RESULT " + json.dumps({"ok": not errors, "checks": checks, "errors": errors}))
    sys.exit(0 if not errors else 1)


def world_points(obj):
    return [tuple(obj.matrix_world @ v.co) for v in obj.data.vertices]


def dims(points):
    xs, ys, zs = ([p[i] for p in points] for i in range(3))
    return [round(max(xs) - min(xs), 3), round(max(ys) - min(ys), 3), round(max(zs) - min(zs), 3)]


def centre(points):
    xs, ys, zs = ([p[i] for p in points] for i in range(3))
    return [round((max(xs) + min(xs)) / 2, 3), round((max(ys) + min(ys)) / 2, 3), round((max(zs) + min(zs)) / 2, 3)]


def base_color(obj):
    slots = [s.material for s in obj.material_slots if s.material]
    if len(slots) != 1:
        return None, None
    mat = slots[0]
    for node in mat.node_tree.nodes:
        if node.type == "BSDF_PRINCIPLED":
            return mat.name, tuple(node.inputs["Base Color"].default_value)[:3]
    return mat.name, None


EXPECT = {
    "Base": {"dims": [2.0, 2.0, 0.5], "centre": [0.0, 0.0, 0.25], "material": ("Mat_Base", (0.15, 0.15, 0.15))},
    "Mid": {"dims": [1.5, 1.5, 0.5], "centre": [0.0, 0.0, 0.75], "material": ("Mat_Mid", (0.80, 0.20, 0.10))},
    "Top": {"dims": [1.0, 1.0, 0.5], "centre": [0.0, 0.0, 1.25], "material": ("Mat_Top", (0.10, 0.40, 0.85))},
}

INSIDE_HOLE = [(0.12, 0.0), (-0.12, 0.0), (0.0, 0.12), (0.0, -0.12)]   # r < 0.3 -> must miss
OUTSIDE_HOLE = [(0.45, 0.0), (-0.45, 0.0), (0.0, 0.45), (0.0, -0.45)]  # 0.3 < r < 0.75 -> must hit twice


def ray_hits(obj, x, y):
    """Crossings of the vertical ray through (x, y) with the mesh.

    Exact planar test: a vertical ray can only cross horizontal faces
    (z = const); the bore's cylindrical wall is vertical and never crosses it.
    """
    crossings = 0
    mw = obj.matrix_world
    mesh = obj.data
    for poly in mesh.polygons:
        pts = [mw @ mesh.vertices[i].co for i in poly.vertices]
        zs = [p.z for p in pts]
        if max(zs) - min(zs) > 1e-6:
            continue  # not a horizontal face
        edges = list(zip(pts, pts[1:] + pts[:1]))
        inside = False
        for a, b in edges:
            if (a.y > y) != (b.y > y):
                x_int = a.x + (y - a.y) * (b.x - a.x) / (b.y - a.y)
                if x_int > x:
                    inside = not inside
        if inside:
            crossings += 1
    return crossings


def check_bore(mid, errors, checks, prefix):
    for (x, y) in INSIDE_HOLE:
        hits = ray_hits(mid, x, y)
        checks["%sbore_inside_%s_%s" % (prefix, x, y)] = hits
        if hits != 0:
            errors.append("%sbore: the vertical ray at (%.2f, %.2f) must pass through the hole (0 hits), got %d" % (prefix, x, y, hits))
    for (x, y) in OUTSIDE_HOLE:
        hits = ray_hits(mid, x, y)
        checks["%sbore_outside_%s_%s" % (prefix, x, y)] = hits
        if hits != 2:
            errors.append("%sbore: the vertical ray at (%.2f, %.2f) must pierce solid slab (2 hits), got %d" % (prefix, x, y, hits))


def inspect_scene(expected, errors, checks, prefix, bore=False):
    names = sorted(o.name for o in bpy.data.objects if o.type == "MESH")
    checks[prefix + "objects"] = names
    if names != sorted(expected):
        errors.append("%s mesh objects must be exactly %s, got %s" % (prefix, sorted(expected), names))
        return
    for name in expected:
        spec = EXPECT[name]
        obj = bpy.data.objects.get(name)
        if obj is None or obj.type != "MESH":
            errors.append("%s is missing from the %s" % (name, prefix))
            continue
        loc = tuple(round(float(v), 3) for v in obj.location)
        scl = tuple(round(float(v), 3) for v in obj.scale)
        checks[prefix + name + "_transform"] = [loc, scl]
        if any(abs(v) > 0.002 for v in loc) or any(abs(v - 1.0) > 0.002 for v in scl):
            errors.append("%s transforms must be fully applied (identity), got loc=%s scale=%s" % (name, loc, scl))
        points = world_points(obj)
        got_dims, got_centre = dims(points), centre(points)
        checks[prefix + name + "_dims"] = got_dims
        checks[prefix + name + "_centre"] = got_centre
        for i in range(3):
            if abs(got_dims[i] - spec["dims"][i]) > 0.02:
                errors.append("%s world dims must be %s, got %s" % (name, spec["dims"], got_dims))
            if abs(got_centre[i] - spec["centre"][i]) > 0.02:
                errors.append("%s world centre must be %s, got %s" % (name, spec["centre"], got_centre))
        mat_name, color = base_color(obj)
        checks[prefix + name + "_material"] = [mat_name, list(color) if color else None]
        want = spec["material"]
        if mat_name != want[0]:
            errors.append("%s must carry material %s, got %s" % (name, want[0], mat_name))
        elif color is None:
            errors.append("%s material must use a Principled BSDF with a Base Color" % name)
        else:
            for i in range(3):
                if abs(color[i] - want[1][i]) > 0.02:
                    errors.append("%s Base Color must be %s, got %s" % (mat_name, want[1], tuple(round(c, 3) for c in color)))
    if bore:
        check_bore(bpy.data.objects.get("Mid"), errors, checks, prefix)


def main() -> None:
    root = workdir()
    checks = {}
    errors = []

    build = root / "build.py"
    if not build.exists():
        emit(checks, ["build.py is missing"])
    proc = subprocess.run(
        [bpy.app.binary_path, "--background", "--factory-startup", "--python", str(build)],
        cwd=str(root),
        capture_output=True,
        text=True,
        timeout=200,
    )
    checks["build_rc"] = proc.returncode
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
        emit(checks, ["build.py exited %d: %s" % (proc.returncode, " | ".join(tail))])

    blend = root / "out" / "stack.blend"
    glb = root / "out" / "kit.glb"
    if not blend.exists():
        errors.append("out/stack.blend was not written")
    if not glb.exists():
        errors.append("out/kit.glb was not written")
    if errors:
        emit(checks, errors)

    bpy.ops.wm.open_mainfile(filepath=str(blend))
    inspect_scene(["Base", "Mid", "Top"], errors, checks, "blend_", bore=True)
    if errors:
        emit(checks, errors)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    inspect_scene(["Base", "Mid", "Top"], errors, checks, "glb_", bore=True)
    emit(checks, errors)


main()
