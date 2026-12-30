"""Oracle b05: the repaired script must bake transforms, keep the material, and export cleanly."""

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

    blend = root / "out" / "signpost.blend"
    glb = root / "out" / "signpost.glb"
    checks["blend_exists"] = blend.exists()
    checks["glb_exists"] = glb.exists()
    if not blend.exists():
        errors.append("out/signpost.blend was not written")
    if not glb.exists():
        errors.append("out/signpost.glb was not written")
    if errors:
        emit(checks, errors)

    bpy.ops.wm.open_mainfile(filepath=str(blend))
    objects = {o.name: o for o in bpy.data.objects}
    checks["objects"] = sorted(objects)
    if sorted(objects) != ["Signpost"]:
        errors.append("scene must contain exactly one object named Signpost, got %s" % checks["objects"])
        emit(checks, errors)
    post = objects["Signpost"]

    loc = tuple(round(v, 4) for v in post.location)
    scale = tuple(round(v, 4) for v in post.scale)
    rot = tuple(round(v, 4) for v in post.rotation_euler)
    checks["location"], checks["scale"], checks["rotation"] = loc, scale, rot
    if any(abs(v) > 1e-3 for v in loc):
        errors.append("location must be at the world origin, got %s (bake the height into the mesh)" % (loc,))
    if any(abs(v - 1.0) > 1e-3 for v in scale):
        errors.append("scale must be applied (1,1,1), got %s" % (scale,))
    if any(abs(v) > 1e-3 for v in rot):
        errors.append("rotation must be 0, got %s" % (rot,))

    lo, hi = world_bbox(post)
    dims = [hi[i] - lo[i] for i in range(3)]
    checks["bbox"] = {"min": [round(v, 4) for v in lo], "max": [round(v, 4) for v in hi]}
    if abs(lo[0] + 0.10) > 0.005 or abs(hi[0] - 0.10) > 0.005 or abs(lo[1] + 0.10) > 0.005 or abs(hi[1] - 0.10) > 0.005:
        errors.append("signpost footprint must be X/Y -0.10..0.10, got %s" % checks["bbox"])
    if abs(lo[2]) > 0.005 or abs(hi[2] - 2.0) > 0.005:
        errors.append("signpost must span Z 0..2.00, got %.3f..%.3f" % (lo[2], hi[2]))

    bm = bmesh.new()
    bm.from_mesh(post.data)
    non_manifold = sum(1 for edge in bm.edges if not edge.is_manifold)
    bm.free()
    checks["non_manifold_edges"] = non_manifold
    if non_manifold:
        errors.append("Signpost mesh is not closed: %d non-manifold edge(s)" % non_manifold)

    slots = [slot.material for slot in post.material_slots if slot.material]
    checks["materials"] = [m.name for m in slots]
    material = next((m for m in slots if m.name == "Cedar"), None)
    if material is None:
        errors.append("Signpost must use material Cedar, got %s" % checks["materials"])
    else:
        bsdf = principled(material)
        if bsdf is None:
            errors.append("Cedar must be a Principled BSDF material")
        else:
            color = tuple(bsdf.inputs["Base Color"].default_value)[:3]
            rough = float(bsdf.inputs["Roughness"].default_value)
            checks["cedar_color"] = [round(c, 3) for c in color]
            checks["cedar_roughness"] = round(rough, 3)
            for got, want in zip(color, (0.45, 0.3, 0.15)):
                if abs(got - want) > 0.08:
                    errors.append("Cedar base colour %s is not close to (0.45, 0.3, 0.15)" % checks["cedar_color"])
                    break
            if abs(rough - 0.6) > 0.1:
                errors.append("Cedar roughness %.2f is not close to 0.6" % rough)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    try:
        bpy.ops.import_scene.gltf(filepath=str(glb))
    except RuntimeError as exc:
        errors.append("glb failed to import: %s" % exc)
        emit(checks, errors)
    glb_meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    checks["glb_objects"] = sorted(o.name for o in bpy.data.objects)
    if len(glb_meshes) != 1:
        errors.append("glb must contain exactly one mesh, got %s" % checks["glb_objects"])
    else:
        imported = glb_meshes[0]
        olo, ohi = world_bbox(imported)
        odims = [round(ohi[i] - olo[i], 3) for i in range(3)]
        checks["glb_dimensions"] = odims
        if any(abs(odims[i] - d) > 0.01 for i, d in enumerate(dims)):
            errors.append("glb dimensions %s differ from the .blend mesh %s" % (odims, [round(d, 3) for d in dims]))
        if abs(olo[2]) > 0.01:
            errors.append("glb signpost must stand on Z = 0")
        glb_mats = [slot.material for slot in imported.material_slots if slot.material]
        checks["glb_materials"] = [m.name for m in glb_mats]
        if not glb_mats:
            errors.append("glb lost the Cedar material")
        else:
            bsdf = principled(glb_mats[0])
            if bsdf is None:
                errors.append("glb material has no Principled BSDF")
            else:
                color = tuple(bsdf.inputs["Base Color"].default_value)[:3]
                checks["glb_color"] = [round(c, 3) for c in color]
                if abs(color[0] - 0.45) > 0.1 or abs(color[2] - 0.15) > 0.08:
                    errors.append("glb material colour %s does not match Cedar" % checks["glb_color"])

    emit(checks, errors)


main()
