"""Oracle b12: live Boolean modifier, watertight evaluated result, open bore, exported GLB."""

import json
import subprocess
import sys
from pathlib import Path

import bmesh
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree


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
    """Volume, manifoldness, bounds and bore rays for a mesh in world space."""
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bm.transform(matrix)
    if weld:
        bmesh.ops.remove_doubles(bm, verts=list(bm.verts), dist=1e-5)
    bm.normal_update()
    non_manifold = sum(1 for e in bm.edges if not e.is_manifold)
    boundary = sum(1 for e in bm.edges if e.is_boundary)
    volume = abs(bm.calc_volume(signed=True))
    points = [tuple(v.co) for v in bm.verts]
    faces = [[v.index for v in f.verts] for f in bm.faces]
    bm.free()
    return {
        "volume": round(volume, 4),
        "non_manifold_edges": non_manifold,
        "boundary_edges": boundary,
        "bounds": bounds(points),
        "verts": len(points),
        "faces": len(faces),
        "bvh": BVHTree.FromPolygons(points, faces),
    }


def cast(bvh, origin, direction, distance=10.0):
    location, _normal, index, _dist = bvh.ray_cast(Vector(origin), Vector(direction), distance)
    return None if location is None else tuple(round(float(c), 4) for c in location)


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

    blend = root / "out" / "plate.blend"
    glb = root / "out" / "plate.glb"
    checks["blend_exists"] = blend.exists()
    checks["glb_exists"] = glb.exists()
    if not blend.exists():
        errors.append("out/plate.blend was not written")
    if not glb.exists():
        errors.append("out/plate.glb was not written")
    if errors:
        emit(checks, errors)

    bpy.ops.wm.open_mainfile(filepath=str(blend))
    objects = sorted(o.name for o in bpy.data.objects)
    checks["objects"] = objects
    if objects != ["Block", "Bore"]:
        emit(checks, errors + ["scene must contain exactly Block and Bore, got %s" % objects])
    block = bpy.data.objects["Block"]
    bore = bpy.data.objects["Bore"]
    if block.type != "MESH" or bore.type != "MESH":
        emit(checks, ["Block and Bore must both be mesh objects"])

    # Block is untouched low-poly geometry with applied transforms
    block_base_verts = len(block.data.vertices)
    checks["block_base_verts"] = block_base_verts
    if block_base_verts != 8:
        errors.append("Block must stay a plain 8-vertex box mesh (do not apply the modifier), got %d vertices" % block_base_verts)
    for prop, value in (("location", (0.0, 0.0, 0.0)), ("rotation_euler", (0.0, 0.0, 0.0)), ("scale", (1.0, 1.0, 1.0))):
        got = tuple(round(float(v), 4) for v in getattr(block, prop))
        checks["block_" + prop] = got
        if any(abs(got[i] - value[i]) > 0.002 for i in range(3)):
            errors.append("Block %s must be %s, got %s" % (prop, value, got))

    # Bore cylinder dimensions
    bore_points = [tuple(bore.matrix_world @ v.co) for v in bore.data.vertices]
    bore_box = bounds(bore_points)
    checks["bore_bounds"] = bore_box
    for axis, want, tol in ((0, 0.80, 0.03), (1, 0.80, 0.03), (2, 2.00, 0.03)):
        if abs(bore_box["dims"][axis] - want) > tol:
            errors.append("Bore must be a 0.80 m diameter, 2.00 m deep cylinder (check %s), got %.4f" % ("XYZ"[axis], bore_box["dims"][axis]))
    if abs((bore_box["min"][2] + bore_box["max"][2]) / 2.0 - 0.2) > 0.03:
        errors.append("Bore must be centred at Z = 0.2, got centre %.3f" % ((bore_box["min"][2] + bore_box["max"][2]) / 2.0))

    # Live boolean modifier
    modifiers = list(block.modifiers)
    checks["modifiers"] = [
        {
            "type": m.type,
            "operation": getattr(m, "operation", None),
            "object": m.object.name if getattr(m, "object", None) else None,
            "solver": getattr(m, "solver", None),
        }
        for m in modifiers
    ]
    booleans = [m for m in modifiers if m.type == "BOOLEAN"]
    if len(booleans) != 1:
        errors.append("Block needs exactly one live Boolean modifier, got %d" % len(booleans))
    else:
        modifier = booleans[0]
        if modifier.operation != "DIFFERENCE":
            errors.append("Boolean must be a DIFFERENCE, got %s" % modifier.operation)
        if modifier.object is None or modifier.object.name != "Bore":
            errors.append("Boolean must target the Bore object, got %s" % (modifier.object.name if modifier.object else None))
        solver = getattr(modifier, "solver", None)
        if solver != "EXACT":
            errors.append("Boolean must use the EXACT solver, got %s" % solver)
        if getattr(modifier, "show_viewport", True) is False:
            errors.append("Boolean modifier must stay enabled in the viewport")

    # Evaluated plate
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    evaluated = block.evaluated_get(depsgraph)
    evaluated_mesh = evaluated.to_mesh()
    try:
        report = mesh_report(evaluated_mesh, evaluated.matrix_world)
    finally:
        evaluated.to_mesh_clear()
    bvh = report.pop("bvh")
    checks["evaluated"] = report
    if abs(report["volume"] - 1.399) > 0.04:
        errors.append("evaluated plate volume must be about 1.40 m3 (box minus bore), got %.4f" % report["volume"])
    if report["non_manifold_edges"] or report["boundary_edges"]:
        errors.append(
            "evaluated plate must be watertight, found %d non-manifold and %d boundary edges"
            % (report["non_manifold_edges"], report["boundary_edges"])
        )
    for axis, want, tol in ((0, 2.00, 0.03), (1, 2.00, 0.03), (2, 0.40, 0.03)):
        if abs(report["bounds"]["dims"][axis] - want) > tol:
            errors.append("evaluated plate size on %s must be about %.2f, got %.4f" % ("XYZ"[axis], want, report["bounds"]["dims"][axis]))
    if abs(report["bounds"]["min"][2]) > 0.02:
        errors.append("evaluated plate base must sit on Z = 0, got %.4f" % report["bounds"]["min"][2])

    through = cast(bvh, (0.0, 0.0, 0.2), (0.0, 0.0, 1.0))
    checks["ray_up_through_bore"] = through
    if through is not None:
        errors.append("the bore must be open through the plate; ray up the centre hit %s" % (through,))
    wall_x = cast(bvh, (0.0, 0.0, 0.2), (1.0, 0.0, 0.0))
    checks["ray_to_wall"] = wall_x
    if wall_x is None or abs(wall_x[0] - 0.40) > 0.03:
        errors.append("ray from the bore centre along +X must hit the bore wall at X = 0.40, got %s" % (wall_x,))
    wall_back = cast(bvh, (0.0, 0.0, 0.2), (-1.0, 0.0, 0.0))
    checks["ray_to_back_wall"] = wall_back
    if wall_back is None or abs(wall_back[0] + 0.40) > 0.03:
        errors.append("ray from the bore centre along -X must hit the bore wall at X = -0.40, got %s" % (wall_back,))
    top = cast(bvh, (0.70, 0.0, 0.2), (0.0, 0.0, 1.0))
    checks["ray_to_top_ring"] = top
    if top is None or abs(top[2] - 0.40) > 0.02:
        errors.append("the plate ring outside the bore must still have a top face at Z = 0.40, got %s" % (top,))

    # GLB: only Block, modifiers applied
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    checks["glb_meshes"] = sorted(o.name for o in meshes)
    if len(meshes) != 1:
        errors.append("plate.glb must contain exactly one mesh (Block only), got %s" % sorted(o.name for o in meshes))
    if not meshes:
        emit(checks, errors)
    imported = meshes[0]
    glb_report = mesh_report(imported.data, imported.matrix_world, weld=True)
    glb_bvh = glb_report.pop("bvh")
    checks["glb"] = glb_report
    if abs(glb_report["volume"] - 1.399) > 0.04:
        errors.append("plate.glb volume must be about 1.40 m3 (modifiers applied on export), got %.4f" % glb_report["volume"])
    if glb_report["non_manifold_edges"] or glb_report["boundary_edges"]:
        errors.append(
            "plate.glb must be watertight, found %d non-manifold and %d boundary edges"
            % (glb_report["non_manifold_edges"], glb_report["boundary_edges"])
        )
    if glb_report["faces"] < 100:
        errors.append("plate.glb has only %d faces; the Boolean was probably not applied on export" % glb_report["faces"])
    for axis, want, tol in ((0, 2.00, 0.03), (1, 2.00, 0.03), (2, 0.40, 0.03)):
        if abs(glb_report["bounds"]["dims"][axis] - want) > tol:
            errors.append("plate.glb size on %s must be about %.2f, got %.4f" % ("XYZ"[axis], want, glb_report["bounds"]["dims"][axis]))
    glb_through = cast(glb_bvh, (0.0, 0.0, 0.2), (0.0, 0.0, 1.0))
    checks["glb_ray_through_bore"] = glb_through
    if glb_through is not None:
        errors.append("plate.glb lost the bore: ray up the centre hit %s" % (glb_through,))
    glb_wall = cast(glb_bvh, (0.0, 0.0, 0.2), (1.0, 0.0, 0.0))
    checks["glb_ray_to_wall"] = glb_wall
    if glb_wall is None or abs(glb_wall[0] - 0.40) > 0.03:
        errors.append("plate.glb bore wall must be at X = 0.40, got %s" % (glb_wall,))

    emit(checks, errors)


main()
