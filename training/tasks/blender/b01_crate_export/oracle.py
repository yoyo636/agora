"""Oracle b01: the crate exists, is measured, is red, and survived a GLB round-trip.

Runs inside Blender:
  blender --background --factory-startup --python oracle.py -- <workdir>
"""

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


def world_bbox(obj):
    xs, ys, zs = [], [], []
    for vertex in obj.data.vertices:
        point = obj.matrix_world @ vertex.co
        xs.append(point.x)
        ys.append(point.y)
        zs.append(point.z)
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def principled(material):
    if material is None or not material.use_nodes or material.node_tree is None:
        return None
    for node in material.node_tree.nodes:
        if node.type == "BSDF_PRINCIPLED":
            return node
    return None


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

    blend = root / "out" / "crate.blend"
    glb = root / "out" / "crate.glb"
    checks["blend_exists"] = blend.exists()
    checks["glb_exists"] = glb.exists()
    if not blend.exists():
        errors.append("out/crate.blend was not written")
    if not glb.exists():
        errors.append("out/crate.glb was not written")
    if errors:
        emit(checks, errors)

    # --- inspect the .blend -------------------------------------------------
    bpy.ops.wm.open_mainfile(filepath=str(blend))
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    others = [o for o in bpy.data.objects if o.type != "MESH"]
    checks["blend_objects"] = sorted(o.name for o in bpy.data.objects)
    if len(meshes) != 1 or meshes[0].name != "Crate" or others:
        errors.append("scene must contain exactly one mesh named Crate, found %s" % checks["blend_objects"])
    obj = meshes[0] if meshes else None

    if obj is not None:
        lo, hi = world_bbox(obj)
        checks["bbox"] = {"min": [round(v, 3) for v in lo], "max": [round(v, 3) for v in hi]}
        for axis, (min_v, max_v) in enumerate(zip(lo, hi)):
            if abs(min_v + 1.0) > 0.02 or abs(max_v - 1.0) > 0.02:
                errors.append("axis %s bbox must be -1..1, got %.3f..%.3f" % ("XYZ"[axis], min_v, max_v))
        dims = tuple(obj.dimensions)
        checks["dimensions"] = [round(v, 3) for v in dims]
        if any(abs(d - 2.0) > 0.02 for d in dims):
            errors.append("dimensions must be about 2.0 m on every axis, got %s" % checks["dimensions"])
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        non_manifold = sum(1 for edge in bm.edges if not edge.is_manifold)
        bm.free()
        checks["non_manifold_edges"] = non_manifold
        if non_manifold:
            errors.append("Crate mesh is not closed: %d non-manifold edge(s)" % non_manifold)

        slots = [slot.material for slot in obj.material_slots if slot.material]
        checks["blend_materials"] = [m.name for m in slots]
        mat = next((m for m in slots if m.name == "CrateRed"), None)
        if mat is None:
            errors.append("Crate must use a material named CrateRed, got %s" % checks["blend_materials"])
        else:
            bsdf = principled(mat)
            if bsdf is None:
                errors.append("CrateRed is not a Principled BSDF node material")
            else:
                color = tuple(bsdf.inputs["Base Color"].default_value)[:3]
                rough = float(bsdf.inputs["Roughness"].default_value)
                checks["base_color"] = [round(c, 3) for c in color]
                checks["roughness"] = round(rough, 3)
                for got, want in zip(color, (0.8, 0.05, 0.03)):
                    if abs(got - want) > 0.08:
                        errors.append("CrateRed base colour %s is not close to (0.8, 0.05, 0.03)" % checks["base_color"])
                        break
                if abs(rough - 0.8) > 0.08:
                    errors.append("CrateRed roughness %.2f is not close to 0.8" % rough)

    # --- inspect the GLB in a fresh scene ----------------------------------
    bpy.ops.wm.read_factory_settings(use_empty=True)
    try:
        bpy.ops.import_scene.gltf(filepath=str(glb))
    except RuntimeError as exc:
        errors.append("glb failed to import: %s" % exc)
        emit(checks, errors)
    glb_meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    checks["glb_objects"] = sorted(o.name for o in bpy.data.objects)
    if len(glb_meshes) != 1:
        errors.append("glb must contain exactly one mesh object, got %s" % checks["glb_objects"])
    else:
        imported = glb_meshes[0]
        lo, hi = world_bbox(imported)
        dims = [round(hi[i] - lo[i], 3) for i in range(3)]
        checks["glb_dimensions"] = dims
        if any(abs(d - 2.0) > 0.03 for d in dims):
            errors.append("glb mesh dimensions changed on round-trip: %s" % dims)
        glb_mats = [slot.material for slot in imported.material_slots if slot.material]
        checks["glb_materials"] = [m.name for m in glb_mats]
        if not glb_mats:
            errors.append("glb lost the material")
        else:
            bsdf = principled(glb_mats[0])
            if bsdf is None:
                errors.append("glb material has no Principled BSDF")
            else:
                color = tuple(bsdf.inputs["Base Color"].default_value)[:3]
                checks["glb_color"] = [round(c, 3) for c in color]
                if abs(color[0] - 0.8) > 0.1 or abs(color[1] - 0.05) > 0.08:
                    errors.append("glb material colour did not survive export: %s" % checks["glb_color"])

    emit(checks, errors)


main()
