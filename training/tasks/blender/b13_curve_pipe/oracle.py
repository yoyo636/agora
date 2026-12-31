"""Oracle b13: single watertight Pipe mesh with capped tube bounds, volume and GLB export."""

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


def mesh_report(mesh, matrix, weld=False):
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bm.transform(matrix)
    if weld:
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1e-5)
    bm.normal_update()
    points = [tuple(v.co) for v in bm.verts]
    non_manifold = sum(1 for e in bm.edges if not e.is_manifold)
    boundary = sum(1 for e in bm.edges if e.is_boundary)
    volume = abs(bm.calc_volume(signed=True))
    report = {
        "volume": round(volume, 5),
        "non_manifold_edges": non_manifold,
        "boundary_edges": boundary,
        "bounds": bounds(points),
        "verts": len(points),
        "faces": len(bm.faces),
        "smooth_faces": sum(1 for f in bm.faces if f.smooth),
    }
    bm.free()
    return report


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

    blend = root / "out" / "pipe.blend"
    glb = root / "out" / "pipe.glb"
    checks["blend_exists"] = blend.exists()
    checks["glb_exists"] = glb.exists()
    if not blend.exists():
        errors.append("out/pipe.blend was not written")
    if not glb.exists():
        errors.append("out/pipe.glb was not written")
    if errors:
        emit(checks, errors)

    bpy.ops.wm.open_mainfile(filepath=str(blend))
    objects = sorted(o.name for o in bpy.data.objects)
    checks["objects"] = objects
    checks["curve_datablocks"] = sorted(c.name for c in bpy.data.curves)
    if objects != ["Pipe"]:
        emit(checks, errors + ["scene must contain exactly one object named Pipe, got %s" % objects])
    if bpy.data.curves:
        errors.append("converted scene must not keep curve datablocks, got %s" % checks["curve_datablocks"])
    pipe = bpy.data.objects["Pipe"]
    if pipe.type != "MESH":
        emit(checks, ["Pipe must be a mesh object, got %s" % pipe.type])
    if pipe.modifiers:
        errors.append("Pipe must be a converted mesh with no modifiers, got %s" % [m.type for m in pipe.modifiers])

    report = mesh_report(pipe.data, pipe.matrix_world)
    checks["pipe"] = report
    if report["non_manifold_edges"] or report["boundary_edges"]:
        errors.append(
            "Pipe must be watertight, found %d non-manifold and %d boundary edges (missing caps?)"
            % (report["non_manifold_edges"], report["boundary_edges"])
        )
    if not (0.012 <= report["volume"] <= 0.024):
        errors.append("Pipe volume must be about 0.017 m3 for a 0.10 m tube, got %.5f" % report["volume"])
    box = report["bounds"]
    for axis, low, high in ((0, 2.02, 2.14), (1, 0.085, 0.12), (2, 1.02, 1.13)):
        if not (low <= box["dims"][axis] <= high):
            errors.append("Pipe extent on %s must be within %.3f..%.3f m, got %.4f" % ("XYZ"[axis], low, high, box["dims"][axis]))
    if box["min"][2] < -0.10 or box["max"][2] > 1.15:
        errors.append("Pipe bevel must stay near the control points, got Z range %.3f..%.3f" % (box["min"][2], box["max"][2]))
    if report["verts"] < 24 or report["faces"] < 20:
        errors.append("Pipe looks too coarse for a beveled curve: %d verts, %d faces" % (report["verts"], report["faces"]))
    if report["smooth_faces"] != report["faces"]:
        errors.append("every face of Pipe must use smooth shading, got %d of %d smooth" % (report["smooth_faces"], report["faces"]))

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    checks["glb_meshes"] = sorted(o.name for o in meshes)
    if len(meshes) != 1:
        errors.append("pipe.glb must contain exactly one mesh, got %s" % sorted(o.name for o in meshes))
    if not meshes:
        emit(checks, errors)
    glb_report = mesh_report(meshes[0].data, meshes[0].matrix_world, weld=True)
    checks["glb"] = glb_report
    if glb_report["non_manifold_edges"] or glb_report["boundary_edges"]:
        errors.append(
            "pipe.glb must be watertight, found %d non-manifold and %d boundary edges"
            % (glb_report["non_manifold_edges"], glb_report["boundary_edges"])
        )
    if abs(glb_report["volume"] - report["volume"]) > 1e-3:
        errors.append("pipe.glb volume %.5f does not match the .blend volume %.5f" % (glb_report["volume"], report["volume"]))
    for axis, want, tol in ((0, box["dims"][0], 0.02), (1, box["dims"][1], 0.02), (2, box["dims"][2], 0.02)):
        if abs(glb_report["bounds"]["dims"][axis] - want) > tol:
            errors.append("pipe.glb extent on %s does not match the .blend" % "XYZ"[axis])

    emit(checks, errors)


main()
