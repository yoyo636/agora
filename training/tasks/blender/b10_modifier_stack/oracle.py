"""Oracle b10: modifier stack order/params, evaluated geometry, applied GLB."""

import json
import subprocess
import sys
from pathlib import Path

import bmesh
import bpy


def workdir() -> Path:
    tail = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not tail:
        raise SystemExit("usage: oracle.py -- <workdir>")
    return Path(tail[0]).resolve()


def emit(checks, errors):
    print("ORACLE_RESULT " + json.dumps({"ok": not errors, "checks": checks, "errors": errors}))
    sys.exit(0 if not errors else 1)


def bounds(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    zs = [p[2] for p in points]
    return {
        "dims": [round(max(xs) - min(xs), 4), round(max(ys) - min(ys), 4), round(max(zs) - min(zs), 4)],
        "min": [round(min(xs), 4), round(min(ys), 4), round(min(zs), 4)],
        "max": [round(max(xs), 4), round(max(ys), 4), round(max(zs), 4)],
    }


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
        timeout=150,
    )
    checks["build_rc"] = proc.returncode
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
        emit(checks, ["build.py exited %d: %s" % (proc.returncode, " | ".join(tail))])

    blend = root / "out" / "pillar.blend"
    glb = root / "out" / "pillar.glb"
    checks["blend_exists"] = blend.exists()
    checks["glb_exists"] = glb.exists()
    if not blend.exists():
        errors.append("out/pillar.blend was not written")
    if not glb.exists():
        errors.append("out/pillar.glb was not written")
    if errors:
        emit(checks, errors)

    bpy.ops.wm.open_mainfile(filepath=str(blend))
    objects = sorted(o.name for o in bpy.data.objects)
    checks["objects"] = objects
    if objects != ["Pillar"]:
        errors.append("scene must contain exactly one object named Pillar, got %s" % objects)
        emit(checks, errors)
    obj = bpy.data.objects["Pillar"]
    if obj.type != "MESH":
        emit(checks, ["Pillar must be a mesh object, got %s" % obj.type])

    mods = list(obj.modifiers)
    kinds = [m.type for m in mods]
    checks["modifiers"] = kinds
    if kinds != ["MIRROR", "BEVEL", "SUBSURF"]:
        errors.append("modifier stack must be exactly MIRROR, BEVEL, SUBSURF in that order, got %s" % kinds)
    if kinds == ["MIRROR", "BEVEL", "SUBSURF"]:
        mirror, bevel, subsurf = mods
        axes = [bool(mirror.use_axis[i]) for i in range(3)]
        checks["mirror_axes"] = axes
        if axes != [True, False, False]:
            errors.append("Mirror must use the X axis only, got axes %s" % axes)
        checks["bevel"] = {"width": round(float(bevel.width), 4), "segments": int(bevel.segments)}
        if abs(bevel.width - 0.05) > 0.002:
            errors.append("Bevel width must be 0.05, got %.4f" % bevel.width)
        if int(bevel.segments) != 3:
            errors.append("Bevel must have 3 segments, got %d" % bevel.segments)
        checks["subsurf"] = {"levels": int(subsurf.levels), "render_levels": int(subsurf.render_levels)}
        if int(subsurf.levels) != 1 or int(subsurf.render_levels) != 1:
            errors.append("Subdivision levels and render levels must both be 1, got %s" % checks["subsurf"])

    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    try:
        points = [tuple(evaluated.matrix_world @ v.co) for v in mesh.vertices]
        box = bounds(points)
        checks["evaluated"] = box
        checks["evaluated_verts"] = len(mesh.vertices)
        checks["evaluated_polys"] = len(mesh.polygons)
        if len(mesh.vertices) < 100:
            errors.append("evaluated mesh has only %d vertices; the modifier stack does not seem to be active" % len(mesh.vertices))
        for axis, want, tol in ((0, 2.0, 0.06), (1, 0.5, 0.03), (2, 2.0, 0.06)):
            got = box["dims"][axis]
            if abs(got - want) > tol:
                errors.append("evaluated %s size must be about %.2f (+/-%.2f), got %.4f" % ("XYZ"[axis], want, tol, got))
        if abs((box["min"][0] + box["max"][0]) / 2.0) > 0.02:
            errors.append("evaluated mesh must be symmetric about X = 0, got x range %.3f..%.3f" % (box["min"][0], box["max"][0]))
        if box["min"][2] < -0.01 or box["min"][2] > 0.05:
            errors.append("evaluated mesh base must sit on Z = 0, got min Z %.4f" % box["min"][2])
        bm = bmesh.new()
        bm.from_mesh(mesh)
        non_manifold = sum(1 for e in bm.edges if not e.is_manifold)
        checks["evaluated_non_manifold_edges"] = non_manifold
        bm.free()
        if non_manifold:
            errors.append("evaluated mesh must be manifold, found %d non-manifold edges" % non_manifold)
    finally:
        evaluated.to_mesh_clear()

    eval_dims = checks["evaluated"]["dims"]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    checks["glb_meshes"] = sorted(o.name for o in meshes)
    if len(meshes) != 1:
        errors.append("pillar.glb must contain exactly one mesh, got %d" % len(meshes))
    elif "Pillar" not in meshes[0].name:
        errors.append("pillar.glb mesh must be named Pillar, got %s" % meshes[0].name)
    if meshes:
        imported = meshes[0]
        ipoints = [tuple(imported.matrix_world @ v.co) for v in imported.data.vertices]
        ibox = bounds(ipoints)
        checks["glb"] = ibox
        checks["glb_polys"] = len(imported.data.polygons)
        for axis in range(3):
            if abs(ibox["dims"][axis] - eval_dims[axis]) > 0.08:
                errors.append(
                    "glb %s size %.4f does not match the evaluated .blend size %.4f (modifiers must be applied on export)"
                    % ("XYZ"[axis], ibox["dims"][axis], eval_dims[axis])
                )
        if len(imported.data.polygons) < 200:
            errors.append("glb has only %d polygons; the modifiers were probably not applied on export" % len(imported.data.polygons))

    emit(checks, errors)


main()
