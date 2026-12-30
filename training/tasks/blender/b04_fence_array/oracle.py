"""Oracle b04: collection membership, measured post positions, shared material."""

import json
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


EXPECTED_NAMES = ["Post_1", "Post_2", "Post_3", "Post_4", "Post_5"]
EXPECTED_X = [0.0, 0.8, 1.6, 2.4, 3.2]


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

    blend = root / "out" / "fence.blend"
    glb = root / "out" / "fence.glb"
    checks["blend_exists"] = blend.exists()
    checks["glb_exists"] = glb.exists()
    if not blend.exists():
        errors.append("out/fence.blend was not written")
    if not glb.exists():
        errors.append("out/fence.glb was not written")
    if errors:
        emit(checks, errors)

    bpy.ops.wm.open_mainfile(filepath=str(blend))
    objects = {o.name: o for o in bpy.data.objects}
    checks["objects"] = sorted(objects)
    if sorted(objects) != EXPECTED_NAMES:
        errors.append("scene must contain exactly Post_1..Post_5, got %s" % checks["objects"])
        emit(checks, errors)

    collection = bpy.data.collections.get("Fence")
    checks["collections"] = sorted(c.name for c in bpy.data.collections)
    if collection is None:
        errors.append("no collection named Fence")
    else:
        members = sorted(o.name for o in collection.objects)
        checks["fence_members"] = members
        if members != EXPECTED_NAMES:
            errors.append("collection Fence must hold Post_1..Post_5, got %s" % members)
        # nothing else in the scene: only the Fence collection and its objects
        root_names = sorted(o.name for o in bpy.context.scene.collection.objects)
        if root_names:
            errors.append("posts must live only in the Fence collection; scene root also links %s" % root_names)
        if len(bpy.data.collections) != 1:
            errors.append("expected exactly one collection, got %s" % checks["collections"])

    materials = []
    for name, want_x in zip(EXPECTED_NAMES, EXPECTED_X):
        obj = objects[name]
        if obj.type != "MESH":
            errors.append("%s is not a mesh object" % name)
            continue
        lo, hi = world_bbox(obj)
        center = [(lo[i] + hi[i]) / 2.0 for i in range(3)]
        dims = [hi[i] - lo[i] for i in range(3)]
        checks[name] = {
            "center": [round(v, 3) for v in center],
            "dims": [round(v, 3) for v in dims],
        }
        if abs(center[0] - want_x) > 0.01:
            errors.append("%s centre x must be %.2f, got %.3f" % (name, want_x, center[0]))
        if abs(center[1]) > 0.01:
            errors.append("%s centre y must be 0, got %.3f" % (name, center[1]))
        if abs(lo[2]) > 0.003:
            errors.append("%s must stand on Z = 0, min Z is %.4f" % (name, lo[2]))
        for axis, want in enumerate((0.12, 0.12, 1.20)):
            if abs(dims[axis] - want) > 0.005:
                errors.append("%s %s size must be %.2f, got %.3f" % (name, "XYZ"[axis], want, dims[axis]))
        scale = tuple(obj.scale)
        if any(abs(v - 1.0) > 1e-3 for v in scale):
            errors.append("%s scale must be applied (1,1,1), got %s" % (name, tuple(round(v, 3) for v in scale)))
        if any(abs(v) > 1e-3 for v in obj.rotation_euler):
            errors.append("%s rotation must be 0" % name)
        slots = [slot.material for slot in obj.material_slots if slot.material]
        if not slots:
            errors.append("%s has no material" % name)
        else:
            materials.append(slots[0])

    if materials:
        names = {m.name for m in materials}
        checks["materials"] = sorted(names)
        if names != {"Timber"}:
            errors.append("all posts must use the single material Timber, got %s" % checks["materials"])
        unique = {m.name_full for m in materials}
        if len(unique) != 1:
            errors.append("posts must share one material datablock, found %d distinct ones" % len(unique))
        bsdf = principled(materials[0])
        if bsdf is None:
            errors.append("Timber must be a Principled BSDF material")
        else:
            color = tuple(bsdf.inputs["Base Color"].default_value)[:3]
            rough = float(bsdf.inputs["Roughness"].default_value)
            checks["timber_color"] = [round(c, 3) for c in color]
            checks["timber_roughness"] = round(rough, 3)
            for got, want in zip(color, (0.35, 0.2, 0.1)):
                if abs(got - want) > 0.08:
                    errors.append("Timber base colour %s is not close to (0.35, 0.2, 0.1)" % checks["timber_color"])
                    break
            if abs(rough - 0.7) > 0.1:
                errors.append("Timber roughness %.2f is not close to 0.7" % rough)

    # GLB round-trip
    bpy.ops.wm.read_factory_settings(use_empty=True)
    try:
        bpy.ops.import_scene.gltf(filepath=str(glb))
    except RuntimeError as exc:
        errors.append("glb failed to import: %s" % exc)
        emit(checks, errors)
    glb_meshes = {o.name: o for o in bpy.data.objects if o.type == "MESH"}
    others = [o.name for o in bpy.data.objects if o.type != "MESH"]
    checks["glb_objects"] = sorted(o.name for o in bpy.data.objects)
    if sorted(glb_meshes) != EXPECTED_NAMES or others:
        errors.append("glb must contain exactly the five posts, got %s" % checks["glb_objects"])
    else:
        for name, want_x in zip(EXPECTED_NAMES, EXPECTED_X):
            imported = glb_meshes[name]
            lo, hi = world_bbox(imported)
            center_x = (lo[0] + hi[0]) / 2.0
            dims = [hi[i] - lo[i] for i in range(3)]
            if abs(center_x - want_x) > 0.02:
                errors.append("glb %s centre x must be %.2f, got %.3f" % (name, want_x, center_x))
            if any(abs(dims[i] - want) > 0.01 for i, want in enumerate((0.12, 0.12, 1.20))):
                errors.append("glb %s dimensions changed on round-trip: %s" % (name, [round(v, 3) for v in dims]))
                break
            if abs(lo[2]) > 0.01:
                errors.append("glb %s does not stand on Z = 0" % name)

    emit(checks, errors)


main()
