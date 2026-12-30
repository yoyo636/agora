"""Oracle b02: topology, budget, footprint, material and GLB round-trip."""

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


def connected_components(bm):
    seen = set()
    count = 0
    for start in bm.verts:
        if start in seen:
            continue
        count += 1
        stack = [start]
        seen.add(start)
        while stack:
            current = stack.pop()
            for edge in current.link_edges:
                other = edge.other_vert(current)
                if other not in seen:
                    seen.add(other)
                    stack.append(other)
    return count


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

    blend = root / "out" / "cup.blend"
    glb = root / "out" / "cup.glb"
    checks["blend_exists"] = blend.exists()
    checks["glb_exists"] = glb.exists()
    if not blend.exists():
        errors.append("out/cup.blend was not written")
    if not glb.exists():
        errors.append("out/cup.glb was not written")
    if errors:
        emit(checks, errors)

    bpy.ops.wm.open_mainfile(filepath=str(blend))
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    checks["objects"] = sorted(o.name for o in bpy.data.objects)
    if len(meshes) != 1 or meshes[0].name != "Cup" or len(bpy.data.objects) != 1:
        errors.append("scene must contain exactly one mesh object named Cup, got %s" % checks["objects"])
        emit(checks, errors)
    obj = meshes[0]

    # transforms
    loc = tuple(round(v, 4) for v in obj.location)
    scale = tuple(round(v, 4) for v in obj.scale)
    rot = tuple(round(v, 4) for v in obj.rotation_euler)
    checks["location"], checks["scale"], checks["rotation"] = loc, scale, rot
    if any(abs(v - 1.0) > 1e-3 for v in scale):
        errors.append("scale must be applied (1,1,1), got %s" % (scale,))
    if any(abs(v) > 1e-3 for v in rot):
        errors.append("rotation must be 0, got %s" % (rot,))
    if any(abs(v) > 1e-3 for v in loc):
        errors.append("object location must be the world origin, got %s" % (loc,))

    lo, hi = world_bbox(obj)
    dims = [hi[i] - lo[i] for i in range(3)]
    checks["bbox"] = {"min": [round(v, 4) for v in lo], "max": [round(v, 4) for v in hi]}
    if abs(lo[2]) > 0.003:
        errors.append("cup must stand on Z=0, min Z is %.4f" % lo[2])
    if not 0.10 <= dims[2] <= 0.14:
        errors.append("height must be 0.10..0.14 m, got %.4f" % dims[2])
    for axis in (0, 1):
        if not 0.06 <= dims[axis] <= 0.14:
            errors.append("%s extent must be 0.06..0.14 m, got %.4f" % ("XY"[axis], dims[axis]))
    if abs(dims[0] - dims[1]) > 0.02:
        errors.append("footprint should be roughly round, got %.3f x %.3f" % (dims[0], dims[1]))
    if abs((lo[0] + hi[0]) / 2.0) > 0.01 or abs((lo[1] + hi[1]) / 2.0) > 0.01:
        errors.append("cup must be centred on the Z axis in X and Y")

    # topology
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    non_manifold = sum(1 for edge in bm.edges if not edge.is_manifold)
    boundary = sum(1 for edge in bm.edges if edge.is_boundary)
    loose = sum(1 for vert in bm.verts if not vert.link_edges)
    components = connected_components(bm)
    ngons = sum(1 for face in bm.faces if len(face.verts) not in (3, 4))
    tris = sum(len(face.verts) - 2 for face in bm.faces)
    volume = bm.calc_volume(signed=True)
    bm.free()
    checks.update(
        {
            "non_manifold_edges": non_manifold,
            "boundary_edges": boundary,
            "loose_verts": loose,
            "components": components,
            "ngons": ngons,
            "triangles": tris,
            "signed_volume": round(volume, 8),
        }
    )
    if non_manifold or boundary:
        errors.append("mesh is not watertight: %d non-manifold, %d boundary edge(s)" % (non_manifold, boundary))
    if loose:
        errors.append("mesh has %d loose vertex/vertices" % loose)
    if components != 1:
        errors.append("mesh must be a single connected component, got %d" % components)
    if ngons:
        errors.append("faces must be triangles or quads, found %d n-gon(s)" % ngons)
    if tris > 600:
        errors.append("triangle budget exceeded: %d > 600" % tris)
    if volume <= 0:
        errors.append("normals point inward (signed volume %.6f)" % volume)

    slots = [slot.material for slot in obj.material_slots if slot.material]
    checks["materials"] = [m.name for m in slots]
    mat = next((m for m in slots if m.name == "Glaze"), None)
    if mat is None:
        errors.append("cup must use a material named Glaze, got %s" % checks["materials"])
    else:
        bsdf = principled(mat)
        if bsdf is None:
            errors.append("Glaze must be a Principled BSDF material")
        else:
            color = tuple(bsdf.inputs["Base Color"].default_value)[:3]
            rough = float(bsdf.inputs["Roughness"].default_value)
            checks["base_color"] = [round(c, 3) for c in color]
            checks["roughness"] = round(rough, 3)
            for got, want in zip(color, (0.55, 0.75, 0.68)):
                if abs(got - want) > 0.1:
                    errors.append("Glaze base colour %s is not close to (0.55, 0.75, 0.68)" % checks["base_color"])
                    break
            if rough > 0.35:
                errors.append("Glaze roughness %.2f must be <= 0.35" % rough)

    # GLB round-trip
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
        odims = [ohi[i] - olo[i] for i in range(3)]
        checks["glb_dimensions"] = [round(v, 4) for v in odims]
        for axis in range(3):
            if abs(odims[axis] - dims[axis]) > 0.005:
                errors.append("glb dimensions differ from the .blend mesh on %s: %.4f vs %.4f" % ("XYZ"[axis], odims[axis], dims[axis]))
                break
        if not any(slot.material for slot in imported.material_slots):
            errors.append("glb lost its material")

    emit(checks, errors)


main()
