"""Oracle b03: scene composition, material values, render settings and pixels."""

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


def principled(material):
    if material is None or not material.use_nodes or material.node_tree is None:
        return None
    for node in material.node_tree.nodes:
        if node.type == "BSDF_PRINCIPLED":
            return node
    return None


def check_material(obj, name, color, roughness, checks, errors, tol=0.1):
    slots = [slot.material for slot in obj.material_slots if slot.material]
    material = next((m for m in slots if m.name == name), None)
    if material is None:
        errors.append("%s must use material %s, got %s" % (obj.name, name, [m.name for m in slots]))
        return
    bsdf = principled(material)
    if bsdf is None:
        errors.append("%s material %s is not a Principled BSDF" % (obj.name, name))
        return
    got = tuple(bsdf.inputs["Base Color"].default_value)[:3]
    rough = float(bsdf.inputs["Roughness"].default_value)
    checks["%s_color" % name] = [round(c, 3) for c in got]
    checks["%s_roughness" % name] = round(rough, 3)
    for value, want in zip(got, color):
        if abs(value - want) > tol:
            errors.append("%s base colour %s is not close to %s" % (name, checks["%s_color" % name], list(color)))
            break
    if abs(rough - roughness) > 0.12:
        errors.append("%s roughness %.2f is not close to %.2f" % (name, rough, roughness))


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
        timeout=240,
    )
    checks["build_rc"] = proc.returncode
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
        emit(checks, ["build.py exited %d: %s" % (proc.returncode, " | ".join(tail))])

    png = root / "out" / "orb.png"
    blend = root / "out" / "orb.blend"
    checks["png_exists"] = png.exists()
    checks["blend_exists"] = blend.exists()
    if not png.exists():
        errors.append("out/orb.png was not written")
    if not blend.exists():
        errors.append("out/orb.blend was not written")
    if errors:
        emit(checks, errors)

    bpy.ops.wm.open_mainfile(filepath=str(blend))
    scene = bpy.context.scene
    objects = {o.name: o for o in bpy.data.objects}
    orb = objects.get("Orb")
    floor = objects.get("Floor")
    checks["objects"] = sorted(objects)
    if orb is None or orb.type != "MESH":
        errors.append("no mesh object named Orb")
    if floor is None or floor.type != "MESH":
        errors.append("no mesh object named Floor")
    lights = [o for o in bpy.data.objects if o.type == "LIGHT"]
    checks["lights"] = len(lights)
    if len(lights) < 3:
        errors.append("need at least three light objects, found %d" % len(lights))
    if scene.camera is None or scene.camera.type != "CAMERA":
        errors.append("scene.camera is not set")

    if orb is not None:
        center = orb.matrix_world.translation
        radius = max(orb.dimensions) / 2.0
        checks["orb_center"] = [round(v, 3) for v in center]
        checks["orb_radius"] = round(radius, 3)
        if abs(radius - 0.5) > 0.03:
            errors.append("Orb radius must be about 0.5 m, got %.3f" % radius)
        if any(abs(center[i] - want) > 0.03 for i, want in enumerate((0.0, 0.0, 0.5))):
            errors.append("Orb must be centred at (0, 0, 0.5), got %s" % (checks["orb_center"],))
        check_material(orb, "Azure", (0.05, 0.25, 0.8), 0.2, checks, errors)
    if floor is not None:
        dims = tuple(floor.dimensions)
        checks["floor_dimensions"] = [round(v, 2) for v in dims]
        if abs(dims[0] - 6.0) > 0.05 or abs(dims[1] - 6.0) > 0.05:
            errors.append("Floor must be 6 x 6 m, got %s" % (checks["floor_dimensions"],))
        if abs(floor.matrix_world.translation.z) > 0.01:
            errors.append("Floor must sit at Z = 0")
        check_material(floor, "Slate", (0.5, 0.5, 0.5), 0.9, checks, errors)

    # render settings still in place
    engine = scene.render.engine
    samples = 0
    if engine == "CYCLES":
        samples = int(scene.cycles.samples)
        if scene.cycles.device != "CPU":
            errors.append("Cycles must render on CPU in headless mode, device is %s" % scene.cycles.device)
    else:
        errors.append("scene.render.engine must be CYCLES, got %s" % engine)
    checks["engine"] = engine
    checks["samples"] = samples
    if samples > 32:
        errors.append("Cycles samples must be <= 32, got %d" % samples)
    res = (scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage)
    checks["resolution"] = list(res)
    if res[0] != 480 or res[1] != 360 or res[2] != 100:
        errors.append("render resolution must be 480 x 360 at 100%%, got %s" % (res,))

    # pixels of the rendered PNG
    image = bpy.data.images.load(str(png), check_existing=False)
    width, height = image.size[0], image.size[1]
    checks["png_size"] = [width, height]
    if (width, height) != (480, 360):
        errors.append("out/orb.png must be 480 x 360, got %dx%d" % (width, height))
    pixels = list(image.pixels)
    count = width * height
    if len(pixels) < count * 4:
        errors.append("could not read PNG pixels")
        emit(checks, errors)
    lums = []
    blue = 0
    for index in range(count):
        r = pixels[index * 4]
        g = pixels[index * 4 + 1]
        b = pixels[index * 4 + 2]
        lums.append(0.2126 * r + 0.7152 * g + 0.0722 * b)
        if b - r > 0.08 and b > 0.15:
            blue += 1
    mean = sum(lums) / count
    variance = sum((v - mean) ** 2 for v in lums) / count
    blue_fraction = blue / count
    checks["mean_luminance"] = round(mean, 4)
    checks["luminance_std"] = round(variance ** 0.5, 4)
    checks["blue_fraction"] = round(blue_fraction, 4)
    if not 0.02 <= mean <= 0.95:
        errors.append("render looks blank or blown out: mean luminance %.3f" % mean)
    if variance ** 0.5 < 0.01:
        errors.append("render is a flat colour (std %.4f)" % (variance ** 0.5))
    if blue_fraction < 0.03:
        errors.append("the blue orb covers only %.2f%% of the frame (need >= 3%%)" % (100 * blue_fraction))
    if blue_fraction > 0.85:
        errors.append("the frame is almost all blue (%.0f%%), the orb is not framed with floor" % (100 * blue_fraction))

    emit(checks, errors)


main()
