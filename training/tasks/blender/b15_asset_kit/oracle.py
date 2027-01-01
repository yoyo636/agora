"""Oracle b15: four-object kit with applied transforms, three exact materials,
Ground kept out of the GLB, round-trip dimensions/positions/materials."""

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
    "Ground": {"dims": [20.0, 20.0, 0.0], "centre": [0.0, 0.0, 0.0], "material": None},
    "Crate_01": {"dims": [1.2, 1.2, 1.2], "centre": [-2.0, 0.0, 0.6], "material": ("Crate_Wood", (0.52, 0.32, 0.12))},
    "Barrel_01": {"dims": [1.0, 1.0, 1.2], "centre": [2.0, 0.6, 0.6], "material": ("Barrel_Blue", (0.10, 0.35, 0.65))},
    "Barrel_02": {"dims": [1.0, 1.0, 1.2], "centre": [2.0, -0.6, 0.6], "material": ("Barrel_Rust", (0.55, 0.15, 0.08))},
}


def inspect_scene(objects_expected, errors, checks, prefix):
    names = sorted(o.name for o in bpy.data.objects if o.type == "MESH")
    checks[prefix + "objects"] = names
    if names != sorted(objects_expected):
        errors.append("%s mesh objects must be exactly %s, got %s" % (prefix, sorted(objects_expected), names))
        return
    for name in objects_expected:
        spec = EXPECT[name]
        obj = bpy.data.objects.get(name)
        if obj is None or obj.type != "MESH":
            errors.append("%s is missing from the %s" % (name, prefix))
            continue
        transform = (
            tuple(round(float(v), 3) for v in obj.location),
            tuple(round(float(v), 3) for v in obj.rotation_euler),
            tuple(round(float(v), 3) for v in obj.scale),
        )
        loc, rot, scl = transform
        checks[prefix + name + "_transform"] = transform
        if any(abs(loc[i]) > 0.002 for i in range(3)) or any(abs(rot[i]) > 0.002 for i in range(3)) or any(abs(scl[i] - 1.0) > 0.002 for i in range(3)):
            errors.append("%s transforms must be fully applied (identity), got %s" % (name, transform))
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
        if want is None:
            if mat_name is not None:
                errors.append("%s must have no material, got %s" % (name, mat_name))
        elif mat_name != want[0]:
            errors.append("%s must carry material %s, got %s" % (name, want[0], mat_name))
        elif color is None:
            errors.append("%s material must use a Principled BSDF with a Base Color" % name)
        else:
            for i in range(3):
                if abs(color[i] - want[1][i]) > 0.02:
                    errors.append("%s Base Color must be %s, got %s" % (mat_name, want[1], tuple(round(c, 3) for c in color)))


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

    blend = root / "out" / "kit.blend"
    glb = root / "out" / "kit.glb"
    checks["blend_exists"] = blend.exists()
    checks["glb_exists"] = glb.exists()
    if not blend.exists():
        errors.append("out/kit.blend was not written")
    if not glb.exists():
        errors.append("out/kit.glb was not written")
    if errors:
        emit(checks, errors)

    bpy.ops.wm.open_mainfile(filepath=str(blend))
    inspect_scene(["Ground", "Crate_01", "Barrel_01", "Barrel_02"], errors, checks, "blend_")
    if errors:
        emit(checks, errors)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(glb))
    inspect_scene(["Crate_01", "Barrel_01", "Barrel_02"], errors, checks, "glb_")
    if any(o.name == "Ground" for o in bpy.data.objects):
        errors.append("Ground must not appear in the GLB")
    emit(checks, errors)


main()
