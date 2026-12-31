"""Oracle b14: animated action on Gem, rotation at frame 13, two rendered frames compared."""

import json
import math
import subprocess
import sys
from pathlib import Path

import bpy
import numpy


def workdir() -> Path:
    tail = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not tail:
        raise SystemExit("usage: oracle.py -- <workdir>")
    return Path(tail[0]).resolve()


def emit(checks, errors):
    print("ORACLE_RESULT " + json.dumps({"ok": not errors, "checks": checks, "errors": errors}))
    sys.exit(0 if not errors else 1)


def action_fcurves(action):
    curves = []
    for layer in getattr(action, "layers", []):
        for strip in layer.strips:
            for bag in strip.channelbags:
                curves.extend(list(bag.fcurves))
    return curves


def image_stats(path):
    image = bpy.data.images.load(str(path), check_existing=False)
    try:
        width, height = image.size[0], image.size[1]
        channels = image.channels
        pixels = numpy.empty(width * height * channels, dtype=numpy.float32)
        image.pixels.foreach_get(pixels)
        rgb = pixels.reshape(height, width, channels)[:, :, :3]
        return {
            "size": [int(width), int(height)],
            "mean": float(rgb.mean()),
            "std": float(rgb.std()),
            "rgb": rgb.copy(),
        }
    finally:
        bpy.data.images.remove(image)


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

    blend = root / "out" / "turntable.blend"
    frame1 = root / "out" / "frame_001.png"
    frame13 = root / "out" / "frame_013.png"
    for label, path in (("blend", blend), ("frame_001", frame1), ("frame_013", frame13)):
        checks[label + "_exists"] = path.exists()
        if not path.exists():
            errors.append("%s was not written" % path.relative_to(root))
    if errors:
        emit(checks, errors)

    bpy.ops.wm.open_mainfile(filepath=str(blend))
    scene = bpy.context.scene
    meshes = {o.name: o for o in bpy.data.objects if o.type == "MESH"}
    cameras = [o for o in bpy.data.objects if o.type == "CAMERA"]
    lights = [o for o in bpy.data.objects if o.type == "LIGHT"]
    checks["meshes"] = sorted(meshes)
    checks["cameras"] = sorted(o.name for o in cameras)
    checks["lights"] = sorted(o.name for o in lights)
    if sorted(meshes) != ["Gem", "Stage"]:
        errors.append("scene must contain exactly the meshes Gem and Stage, got %s" % sorted(meshes))
    if len(cameras) != 1:
        errors.append("scene must contain exactly one camera, got %d" % len(cameras))
    elif scene.camera is None or scene.camera.name != cameras[0].name:
        errors.append("the scene camera must be the active render camera")
    if not lights:
        errors.append("scene must contain at least one light")
    if errors:
        emit(checks, errors)

    gem = meshes["Gem"]
    stage = meshes["Stage"]
    gem_box = [round(float(v), 4) for v in gem.dimensions]
    checks["gem_dimensions"] = gem_box
    stage_box = [round(float(v), 4) for v in stage.dimensions]
    checks["stage_dimensions"] = stage_box
    if len(gem.data.vertices) < 40:
        errors.append("Gem must be an icosphere with 2 subdivisions, got %d vertices" % len(gem.data.vertices))
    for axis in range(3):
        if not (0.90 <= gem_box[axis] <= 1.02):
            errors.append("Gem must be a radius 0.5 icosphere (about 0.95..1.0 m across), got %.3f on %s" % (gem_box[axis], "XYZ"[axis]))
    if abs(max(gem_box) - 1.0) > 0.03:
        errors.append("Gem widest diameter must be 1.0 m (radius 0.5), got %.3f" % max(gem_box))
    if abs(gem.location.z - 0.5) > 0.02 or abs(gem.location.x) > 0.02 or abs(gem.location.y) > 0.02:
        errors.append("Gem must sit at (0, 0, 0.5), got %s" % [round(float(v), 3) for v in gem.location])
    for axis in range(3):
        if abs(stage_box[axis] - (6.0 if axis < 2 else 0.0)) > 0.05:
            errors.append("Stage must be a flat 6 m x 6 m plane at Z = 0, got dims %s" % stage_box)

    checks["frame_range"] = [scene.frame_start, scene.frame_end]
    if (scene.frame_start, scene.frame_end) != (1, 48):
        errors.append("scene frame range must be 1..48, got %d..%d" % (scene.frame_start, scene.frame_end))

    # Action / fcurve on rotation_euler[2]
    animation = gem.animation_data
    action = animation.action if animation else None
    checks["action"] = action.name if action else None
    curve = None
    if action is None:
        errors.append("Gem has no action (missing animation)")
    else:
        for candidate in action_fcurves(action):
            if candidate.data_path in ("rotation_euler", "delta_rotation_euler") and candidate.array_index == 2:
                curve = candidate
                break
        if curve is None:
            errors.append("Gem action has no fcurve on rotation_euler[2]")
    if curve is not None:
        keys = [(round(float(k.co[0]), 3), round(float(k.co[1]), 4)) for k in curve.keyframe_points]
        checks["keyframes"] = keys
        checks["interpolation"] = sorted({k.interpolation for k in curve.keyframe_points})
        at_one = [v for f, v in keys if abs(f - 1.0) < 0.01]
        at_end = [v for f, v in keys if abs(f - 48.0) < 0.01]
        if not at_one or abs(at_one[0]) > 0.01:
            errors.append("fcurve must key rotation_euler[2] = 0.0 at frame 1, got keys %s" % keys)
        if not at_end or abs(at_end[0] - math.tau) > 0.01:
            errors.append("fcurve must key rotation_euler[2] = 2*pi at frame 48, got keys %s" % keys)
        if set(checks["interpolation"]) != {"LINEAR"}:
            errors.append("keyframes must use LINEAR interpolation, got %s" % checks["interpolation"])

    # Evaluate the animated rotation at frame 13
    scene.frame_set(13)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    depsgraph.update()
    evaluated = gem.evaluated_get(depsgraph)
    yaw = evaluated.matrix_world.to_euler().z
    expected = (12.0 / 47.0) * math.tau
    checks["yaw_frame_13"] = round(float(yaw), 4)
    checks["yaw_expected"] = round(expected, 4)
    if abs(yaw - expected) > 0.12:
        errors.append(
            "rotation at frame 13 must be about %.3f rad under linear interpolation, got %.3f" % (expected, yaw)
        )
    offset = evaluated.matrix_world.translation
    if abs(offset.x) > 0.02 or abs(offset.y) > 0.02 or abs(offset.z - 0.5) > 0.03:
        errors.append("Gem must spin about its own vertical axis without drifting, frame 13 at %s" % [round(float(v), 3) for v in offset])

    # Render settings
    checks["engine"] = scene.render.engine
    checks["samples"] = scene.cycles.samples
    checks["device"] = scene.cycles.device
    checks["resolution"] = [scene.render.resolution_x, scene.render.resolution_y]
    if scene.render.engine != "CYCLES":
        errors.append("render engine must be CYCLES, got %s" % scene.render.engine)
    if scene.cycles.device != "CPU":
        errors.append("Cycles must run on CPU, got %s" % scene.cycles.device)
    if scene.cycles.samples > 16:
        errors.append("Cycles samples must be at most 16, got %d" % scene.cycles.samples)
    if list(checks["resolution"]) != [320, 240]:
        errors.append("render resolution must be 320 x 240, got %s" % checks["resolution"])

    # Compare the two renders
    first = image_stats(frame1)
    second = image_stats(frame13)
    checks["frame_001"] = {"size": first["size"], "mean": round(first["mean"], 4), "std": round(first["std"], 4)}
    checks["frame_013"] = {"size": second["size"], "mean": round(second["mean"], 4), "std": round(second["std"], 4)}
    for label, stats in (("frame_001", first), ("frame_013", second)):
        if stats["size"] != [320, 240]:
            errors.append("%s must be 320 x 240, got %s" % (label, stats["size"]))
        if stats["std"] < 0.02 or stats["mean"] < 0.01:
            errors.append("%s looks blank (mean %.4f, std %.4f)" % (label, stats["mean"], stats["std"]))
    if first["size"] == second["size"]:
        delta = numpy.abs(first["rgb"] - second["rgb"]).max(axis=2)
        changed = float((delta > 0.02).mean())
        checks["changed_pixel_fraction"] = round(changed, 4)
        if changed < 0.03:
            errors.append(
                "frame_001.png and frame_013.png are nearly identical (%.2f%% pixels changed); the rotation is not visible"
                % (changed * 100.0)
            )

    emit(checks, errors)


main()
