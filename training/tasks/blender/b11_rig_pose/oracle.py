"""Oracle b11: bone hierarchy, weights, armature modifier, posed evaluation, skinned GLB."""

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

    blend = root / "out" / "rig.blend"
    glb = root / "out" / "rig.glb"
    checks["blend_exists"] = blend.exists()
    checks["glb_exists"] = glb.exists()
    if not blend.exists():
        errors.append("out/rig.blend was not written")
    if not glb.exists():
        errors.append("out/rig.glb was not written")
    if errors:
        emit(checks, errors)

    bpy.ops.wm.open_mainfile(filepath=str(blend))
    objects = sorted(o.name for o in bpy.data.objects)
    checks["objects"] = objects
    if objects != ["Beam", "Rig"]:
        emit(checks, errors + ["scene must contain exactly Beam and Rig, got %s" % objects])
    beam = bpy.data.objects["Beam"]
    rig = bpy.data.objects["Rig"]
    if beam.type != "MESH":
        emit(checks, ["Beam must be a mesh object, got %s" % beam.type])
    if rig.type != "ARMATURE":
        emit(checks, ["Rig must be an armature object, got %s" % rig.type])

    # Rest geometry and transforms
    rest = [tuple(beam.matrix_world @ v.co) for v in beam.data.vertices]
    rest_box = bounds(rest)
    checks["rest_bounds"] = rest_box
    for axis, want, tol in ((0, 0.20, 0.02), (1, 0.20, 0.02), (2, 2.00, 0.02)):
        if abs(rest_box["dims"][axis] - want) > tol:
            errors.append("Beam rest size on %s must be about %.2f, got %.4f" % ("XYZ"[axis], want, rest_box["dims"][axis]))
    if abs(rest_box["min"][2]) > 0.02:
        errors.append("Beam rest base must sit on Z = 0, got min Z %.4f" % rest_box["min"][2])
    if abs(rest_box["min"][0] + 0.10) > 0.02 or abs(rest_box["min"][1] + 0.10) > 0.02:
        errors.append("Beam rest box must be centred on X = Y = 0, got min %s" % rest_box["min"])
    for prop, value in (("location", (0.0, 0.0, 0.0)), ("rotation_euler", (0.0, 0.0, 0.0)), ("scale", (1.0, 1.0, 1.0))):
        got = tuple(round(float(v), 4) for v in getattr(beam, prop))
        checks["beam_" + prop] = got
        if any(abs(got[i] - value[i]) > 0.002 for i in range(3)):
            errors.append("Beam %s must be %s, got %s" % (prop, value, got))

    # Bones
    bones = {b.name: b for b in rig.data.bones}
    checks["bones"] = sorted(bones)
    if sorted(bones) != ["Base", "Upper"]:
        errors.append("Rig must have exactly the bones Base and Upper, got %s" % sorted(bones))
    else:
        base = bones["Base"]
        upper = bones["Upper"]
        for label, bone, head, tail in (
            ("Base", base, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
            ("Upper", upper, (0.0, 0.0, 1.0), (0.0, 0.0, 2.0)),
        ):
            got_head = tuple(round(float(v), 3) for v in bone.head_local)
            got_tail = tuple(round(float(v), 3) for v in bone.tail_local)
            checks[label + "_head_tail"] = [got_head, got_tail]
            if max(abs(got_head[i] - head[i]) for i in range(3)) > 0.02:
                errors.append("%s bone head must be %s, got %s" % (label, head, got_head))
            if max(abs(got_tail[i] - tail[i]) for i in range(3)) > 0.02:
                errors.append("%s bone head must be %s, got %s" % (label, tail, got_tail))
        checks["upper_parent"] = upper.parent.name if upper.parent else None
        if upper.parent is None or upper.parent.name != "Base":
            errors.append("Upper bone must be parented to Base, got %s" % checks["upper_parent"])

    # Vertex groups
    groups = {g.name: g for g in beam.vertex_groups}
    checks["vertex_groups"] = sorted(groups)
    if sorted(groups) != ["Base", "Upper"]:
        errors.append("Beam must have exactly the vertex groups Base and Upper, got %s" % sorted(groups))
    else:
        upper_index = groups["Upper"].index
        base_index = groups["Base"].index
        weights = {}
        for vertex in beam.data.vertices:
            upper_weight = 0.0
            base_weight = 0.0
            for assignment in vertex.groups:
                if assignment.group == upper_index:
                    upper_weight = assignment.weight
                if assignment.group == base_index:
                    base_weight = assignment.weight
            weights[vertex.index] = (round(float(vertex.co.z), 3), round(upper_weight, 3), round(base_weight, 3))
        checks["weights"] = sorted(weights.values())
        top_ok = all(abs(u - 1.0) <= 0.02 and b <= 0.02 for z, u, b in weights.values() if z >= 1.0)
        bottom_ok = all(abs(b - 1.0) <= 0.02 and u <= 0.02 for z, u, b in weights.values() if z <= 1.0)
        if not top_ok:
            errors.append("vertices at rest Z = 2.0 must have weight 1.0 in Upper and 0 in Base")
        if not bottom_ok:
            errors.append("vertices at rest Z = 0 must have weight 1.0 in Base and 0 in Upper")

    # Armature modifier
    modifiers = [(m.type, m.object.name if getattr(m, "object", None) else None) for m in beam.modifiers]
    checks["modifiers"] = modifiers
    if ("ARMATURE", "Rig") not in modifiers:
        errors.append("Beam needs an Armature modifier pointing at Rig, got %s" % modifiers)

    # Pose persisted
    pose = rig.pose.bones.get("Upper")
    pose_angle = None
    if pose is not None:
        pose_angle = round(math.degrees(pose.matrix_basis.to_quaternion().angle), 2)
        checks["pose_angle_deg"] = pose_angle
        if not (40.0 <= pose_angle <= 50.0):
            errors.append("Upper bone must be posed about 45 degrees in the saved .blend, got %.2f degrees" % pose_angle)
    else:
        errors.append("posed bone Upper missing")

    # Evaluated deformation
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    evaluated = beam.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    try:
        points = [tuple(evaluated.matrix_world @ v.co) for v in mesh.vertices]
        box = bounds(points)
        checks["evaluated"] = box
        checks["evaluated_verts"] = len(mesh.vertices)
        if len(mesh.vertices) != 8:
            errors.append("Beam should stay a box of 8 vertices, got %d" % len(mesh.vertices))
        if abs(box["dims"][0] - 0.20) > 0.03:
            errors.append("posed mesh must stay 0.20 wide on X, got %.4f" % box["dims"][0])
        swing_y = max(abs(box["min"][1]), abs(box["max"][1]))
        checks["swing_y"] = round(swing_y, 4)
        if not (0.70 <= swing_y <= 0.84):
            errors.append("posed top corners must swing out to about |Y| = 0.78, got %.4f" % swing_y)
        if not (1.70 <= box["max"][2] <= 1.82):
            errors.append("posed mesh top must sit at about Z = 1.78, got %.4f" % box["max"][2])
        if abs(box["min"][2]) > 0.02:
            errors.append("the base must stay on Z = 0, got min Z %.4f" % box["min"][2])
    finally:
        evaluated.to_mesh_clear()

    # GLB re-import: skinned mesh + armature
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    # The importer may add a helper mesh for bone display; only skinned meshes count.
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and any(m.type == "ARMATURE" for m in o.modifiers)]
    helper_meshes = [o.name for o in bpy.data.objects if o.type == "MESH" and o not in meshes]
    armatures = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    checks["glb_meshes"] = sorted(o.name for o in meshes)
    checks["glb_importer_helpers"] = sorted(helper_meshes)
    checks["glb_armatures"] = sorted(o.name for o in armatures)
    if len(meshes) != 1:
        errors.append("rig.glb must contain exactly one skinned mesh, got %s" % sorted(o.name for o in meshes))
    if len(armatures) != 1:
        errors.append("rig.glb must contain exactly one armature, got %d" % len(armatures))
    if meshes and armatures:
        imported = meshes[0]
        armature = armatures[0]
        imported_bones = sorted(b.name for b in armature.data.bones)
        checks["glb_bones"] = imported_bones
        if "Base" not in imported_bones or "Upper" not in imported_bones:
            errors.append("rig.glb armature must keep the Base and Upper bones, got %s" % imported_bones)
        groups = sorted(g.name for g in imported.vertex_groups)
        checks["glb_vertex_groups"] = groups
        if not any("Upper" in name for name in groups):
            errors.append("rig.glb mesh lost its Upper vertex group, got %s" % groups)
        if not any("Base" in name for name in groups):
            errors.append("rig.glb mesh lost its Base vertex group, got %s" % groups)
        skinned_modifier = any(m.type == "ARMATURE" for m in imported.modifiers)
        checks["glb_armature_modifier"] = skinned_modifier
        if not skinned_modifier:
            errors.append("rig.glb mesh is not bound to the armature (no armature modifier after import)")
        glb_points = [tuple(imported.matrix_world @ v.co) for v in imported.data.vertices]
        glb_box = bounds(glb_points)
        checks["glb_bounds"] = glb_box
        for axis, want, tol in ((0, 0.20, 0.03), (1, 0.20, 0.03), (2, 2.00, 0.03)):
            if abs(glb_box["dims"][axis] - want) > tol:
                errors.append(
                    "rig.glb mesh must export at rest (dims %.2f on %s), got %.4f"
                    % (want, "XYZ"[axis], glb_box["dims"][axis])
                )
        weighted = 0
        for vertex in imported.data.vertices:
            if any(g.weight >= 0.9 for g in vertex.groups):
                weighted += 1
        checks["glb_weighted_vertices"] = weighted
        if weighted < 24:
            errors.append("rig.glb mesh has only %d fully weighted vertices expected 24" % weighted)

    emit(checks, errors)


main()
