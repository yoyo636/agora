"""First-class tools for the specialist domains.

A general agent drives Blender and Godot through Bash and squints at the raw
output. That is where scripted 3D work quietly goes wrong: the build script
prints success, the mesh is non-manifold, the render is black, the engine
scene never loads. These tools close the loop inside the kernel:

* ``BlenderRun``      run a build script headless and surface the real traceback
* ``BlenderInspect``  re-open a .blend or import a .glb/.obj/.fbx in a fresh
                      process and report measured geometry, topology, materials
* ``BlenderRender``   render a .blend with Cycles and report pixels (coverage,
                      mean colour, dominant palette) so the result can be judged
* ``GodotRun``        run a project headless and extract engine/script errors
* ``GodotCheck``      static project health plus a short headless boot

Every tool is read-only with respect to the agent's workspace except for the
artefacts the script or render writes, and every measurement happens in a
separate process so a crashed script cannot poison the report.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from .devtools import DevTool, ToolContext
from .domains import resolve_domain
from .runtime import run_argv

BLENDER_CANDIDATES = [
    "/opt/homebrew/bin/blender",
    "/usr/local/bin/blender",
    "/Applications/Blender.app/Contents/MacOS/Blender",
    "blender",
]
# Windows installs Blender under a versioned folder, e.g.
# C:\Program Files\Blender Foundation\Blender 4.2\blender.exe
BLENDER_WINDOWS_ROOT = r"C:\Program Files\Blender Foundation"
BLENDER_WINDOWS_FALLBACK = r"C:\Program Files\Blender Foundation\Blender\blender.exe"
GODOT_CANDIDATES = [
    "/opt/homebrew/bin/godot",
    "/usr/local/bin/godot",
    "/Applications/Godot.app/Contents/MacOS/Godot",
    "godot",
]
GODOT_WINDOWS_FALLBACK = r"C:\Program Files\Godot\Godot.exe"


def _windows_versioned_binaries(root: str, exe_name: str) -> List[str]:
    """Versioned install folders, newest first (Windows only)."""
    if os.name != "nt":
        return []
    try:
        hits = sorted(Path(root).glob("*/%s" % exe_name), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return []
    return [str(p) for p in hits]


def find_blender() -> Optional[str]:
    override = os.environ.get("AGORA_BLENDER_BIN")
    extra = _windows_versioned_binaries(BLENDER_WINDOWS_ROOT, "blender.exe")
    for candidate in ([override] if override else []) + BLENDER_CANDIDATES + extra + [BLENDER_WINDOWS_FALLBACK]:
        if os.path.isabs(candidate):
            if Path(candidate).exists():
                return candidate
        else:
            found = shutil.which(candidate)
            if found:
                return found
    return None


def find_godot() -> Optional[str]:
    override = os.environ.get("AGORA_GODOT_BIN")
    extra = _windows_versioned_binaries(r"C:\Program Files", "godot.exe")
    for candidate in ([override] if override else []) + GODOT_CANDIDATES + extra + [GODOT_WINDOWS_FALLBACK]:
        if os.path.isabs(candidate):
            if Path(candidate).exists():
                return candidate
        else:
            found = shutil.which(candidate)
            if found:
                return found
    return None


def _blender_script(src: str) -> Path:
    handle = tempfile.NamedTemporaryFile("w", suffix=".py", prefix="agora-bl-", delete=False, encoding="utf-8")
    handle.write(src)
    handle.close()
    return Path(handle.name)


# --------------------------------------------------------------------------
# Blender
# --------------------------------------------------------------------------

BLENDER_RUN_DESCRIPTION = (
    "Run a Python script inside headless Blender (blender --background --factory-startup --python <script> -- <args>). "
    "Use this for every bpy build script; on failure it returns the traceback instead of a bare exit code."
)


def tool_blender_run(args: Dict[str, Any], ctx: ToolContext) -> str:
    binary = find_blender()
    if binary is None:
        return "Error: Blender binary not found. Install Blender or set AGORA_BLENDER_BIN."
    raw = str(args.get("script") or "").strip()
    if not raw:
        return "Error: script is required (path to the .py file)"
    script = ctx.resolve(raw)
    if not script.exists():
        return "Error: script does not exist: %s" % script
    extra = args.get("args") or []
    if not isinstance(extra, list):
        return "Error: args must be a JSON array of strings"
    timeout = max(5.0, min(600.0, float(args.get("timeout_s") or 180)))
    argv = [binary, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script)]
    if extra:
        argv += ["--"] + [str(a) for a in extra]
    run = run_argv(argv, ctx.working_dir, timeout)
    out = (run["stdout"] or "").strip()
    err = (run["stderr"] or "").strip()
    if run.get("spawn_error"):
        return "Error: could not start Blender: %s" % err
    if run["timed_out"]:
        return "Error: Blender timed out after %.0fs. Output tail:\n%s" % (timeout, (out or err)[-1500:])
    combined = "\n".join(part for part in (out, err) if part)
    lines = combined.splitlines()
    if run["returncode"] != 0:
        tb_start = next((i for i, line in enumerate(lines) if line.startswith("Traceback (most recent call last)")), -1)
        if tb_start >= 0:
            excerpt = "\n".join(lines[tb_start:])[-3000:]
        else:
            excerpt = "\n".join(lines[-25:])[-3000:]
        return "Error: Blender script failed (exit %d) after %.1fs:\n%s" % (run["returncode"], run["seconds"], excerpt)
    tail = "\n".join(lines[-20:])[-2500:]
    header = "Blender script finished (exit 0) in %.1fs" % run["seconds"]
    return header + ("\n" + tail if tail else "\n(no output)")


BLENDER_INSPECT_SRC = r'''
import bpy, bmesh, json, os, sys
import mathutils

args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
path = os.path.abspath(args[0])
ext = os.path.splitext(path)[1].lower()
bpy.ops.wm.read_factory_settings(use_empty=True)
if ext == ".blend":
    bpy.ops.wm.open_mainfile(filepath=path)
    source = "blend"
elif ext in (".glb", ".gltf"):
    bpy.ops.import_scene.gltf(filepath=path)
    source = "gltf"
elif ext == ".obj":
    bpy.ops.wm.obj_import(filepath=path)
    source = "obj"
elif ext == ".fbx":
    bpy.ops.import_scene.fbx(filepath=path)
    source = "fbx"
elif ext == ".stl":
    bpy.ops.wm.stl_import(filepath=path)
    source = "stl"
else:
    raise SystemExit("unsupported file extension: %s" % ext)

def r(v, n=4):
    return round(float(v), n)

report = {"source": source, "objects": [], "materials": [], "collections": [c.name for c in bpy.data.collections]}
scene = bpy.context.scene
bmin = [float("inf")] * 3
bmax = [float("-inf")] * 3
have_bbox = False

for obj in sorted(bpy.data.objects, key=lambda o: o.name):
    entry = {
        "name": obj.name,
        "type": obj.type,
        "location": [r(x) for x in obj.location],
        "rotation": [r(x) for x in obj.rotation_euler],
        "scale": [r(x) for x in obj.scale],
        "dimensions": [r(x) for x in obj.dimensions],
        "parent": obj.parent.name if obj.parent else None,
        "hidden": bool(obj.hide_render or obj.hide_viewport),
    }
    try:
        colls = [c.name for c in obj.users_collection]
    except Exception:
        colls = []
    entry["collections"] = colls
    if obj.type == "MESH" and obj.data is not None:
        mesh = obj.data
        bm = bmesh.new()
        bm.from_mesh(mesh)
        tris = sum(len(f.verts) - 2 for f in bm.faces)
        entry["topology"] = {
            "verts": len(bm.verts),
            "edges": len(bm.edges),
            "faces": len(bm.faces),
            "tris": tris,
            "ngons": sum(1 for f in bm.faces if len(f.verts) > 4),
            "non_manifold_edges": sum(1 for e in bm.edges if not e.is_manifold),
            "loose_verts": sum(1 for v in bm.verts if not v.link_faces),
            "loose_edges": sum(1 for e in bm.edges if not e.link_faces),
        }
        bm.free()
        entry["uv_layers"] = [layer.name for layer in mesh.uv_layers]
        entry["vertex_groups"] = len(obj.vertex_groups)
        entry["modifiers"] = [(m.name, m.type) for m in obj.modifiers]
        entry["materials"] = [slot.material.name if slot.material else None for slot in obj.material_slots]
        if obj.dimensions.length > 0:
            for corner in obj.bound_box:
                world = obj.matrix_world @ mathutils.Vector(corner)
                for i in range(3):
                    bmin[i] = min(bmin[i], world[i])
                    bmax[i] = max(bmax[i], world[i])
                have_bbox = True
    elif obj.type == "CAMERA" and obj.data is not None:
        entry["camera"] = {"type": obj.data.type, "lens": r(getattr(obj.data, "lens", 0)), "active": scene.camera == obj}
    elif obj.type == "LIGHT" and obj.data is not None:
        entry["light"] = {"type": obj.data.type, "energy": r(getattr(obj.data, "energy", 0), 2)}
    report["objects"].append(entry)

for mat in sorted(bpy.data.materials, key=lambda m: m.name):
    m = {"name": mat.name, "users": mat.users, "use_nodes": bool(mat.use_nodes)}
    bsdf = None
    if mat.use_nodes and mat.node_tree is not None:
        for node in mat.node_tree.nodes:
            if node.type == "BSDF_PRINCIPLED":
                bsdf = node
                break
    if bsdf is not None:
        def socket(names):
            for nm in names:
                sock = bsdf.inputs.get(nm)
                if sock is not None:
                    return sock
            return None
        color = socket(["Base Color", "Base Colour"])
        if color is not None and hasattr(color.default_value, "__len__"):
            m["base_color"] = [r(x, 3) for x in list(color.default_value)[:3]]
        for key, names in (("metallic", ["Metallic"]), ("roughness", ["Roughness"]), ("emission_strength", ["Emission Strength"]), ("alpha", ["Alpha"])):
            sock = socket(names)
            if sock is not None:
                try:
                    m[key] = r(sock.default_value, 3)
                except TypeError:
                    pass
    report["materials"].append(m)

report["scene"] = {
    "name": scene.name,
    "engine": scene.render.engine,
    "frame_start": scene.frame_start,
    "frame_end": scene.frame_end,
    "frame_current": scene.frame_current,
    "cameras": [o.name for o in bpy.data.objects if o.type == "CAMERA"],
    "lights": [o.name for o in bpy.data.objects if o.type == "LIGHT"],
    "active_camera": scene.camera.name if scene.camera else None,
    "world": scene.world.name if scene.world else None,
}
report["actions"] = [{"name": a.name, "frame_range": [r(x, 2) for x in a.frame_range]} for a in bpy.data.actions]
if have_bbox:
    report["world_bbox"] = {"min": [r(x) for x in bmin], "max": [r(x) for x in bmax], "size": [r(bmax[i] - bmin[i]) for i in range(3)]}
report["images"] = sorted(i.name for i in bpy.data.images if i.name not in ("Render Result", "Viewer Node"))
print("AGORA_INSPECT " + json.dumps(report))
'''


def _format_inspect(report: Dict[str, Any], path: Path) -> str:
    objects = report.get("objects") or []
    meshes = [o for o in objects if o.get("type") == "MESH"]
    mats = report.get("materials") or []
    scene = report.get("scene") or {}
    lines: List[str] = []
    source = report.get("source", "?")
    lines.append("INSPECT %s (loaded as %s)" % (path, source))
    if source != "blend":
        lines.append("Note: %s import splits vertices at hard edges, so non-manifold counts only mean something on the .blend mesh." % source)
    tris = sum((o.get("topology") or {}).get("tris", 0) for o in meshes)
    lines.append(
        "Objects: %d total (%d mesh) | %d triangles | cameras=%s lights=%s | engine=%s | materials=%d"
        % (
            len(objects),
            len(meshes),
            tris,
            scene.get("cameras") or "none",
            scene.get("lights") or "none",
            scene.get("engine"),
            len(mats),
        )
    )
    if report.get("collections"):
        lines.append("Collections: %s" % ", ".join(report["collections"]))
    if report.get("world_bbox"):
        bb = report["world_bbox"]
        lines.append(
            "World bbox: min=%s max=%s size=%s" % (bb.get("min"), bb.get("max"), bb.get("size"))
        )
    for obj in objects:
        head = "%s [%s]" % (obj["name"], obj["type"])
        if obj.get("type") == "MESH":
            topo = obj.get("topology") or {}
            lines.append(
                "%s: dims=%s loc=%s rot=%s scale=%s parent=%s hidden=%s"
                % (head, obj.get("dimensions"), obj.get("location"), obj.get("rotation"), obj.get("scale"), obj.get("parent"), obj.get("hidden"))
            )
            lines.append(
                "  verts=%s faces=%s tris=%s ngons=%s non_manifold_edges=%s loose_verts=%s loose_edges=%s uv=%s modifiers=%s"
                % (
                    topo.get("verts"),
                    topo.get("faces"),
                    topo.get("tris"),
                    topo.get("ngons"),
                    topo.get("non_manifold_edges"),
                    topo.get("loose_verts"),
                    topo.get("loose_edges"),
                    obj.get("uv_layers") or [],
                    obj.get("modifiers") or [],
                )
            )
            lines.append("  collections=%s materials=%s" % (obj.get("collections"), obj.get("materials")))
        elif obj.get("type") == "CAMERA":
            lines.append("%s: %s active=%s" % (head, obj.get("camera"), obj.get("collections")))
        elif obj.get("type") == "LIGHT":
            lines.append("%s: %s loc=%s" % (head, obj.get("light"), obj.get("location")))
        else:
            lines.append("%s: loc=%s collections=%s" % (head, obj.get("location"), obj.get("collections")))
    if mats:
        lines.append("Materials:")
        for mat in mats:
            bits = []
            if "base_color" in mat:
                bits.append("base_color=%s" % (mat["base_color"],))
            if "metallic" in mat:
                bits.append("metallic=%s" % mat["metallic"])
            if "roughness" in mat:
                bits.append("roughness=%s" % mat["roughness"])
            if mat.get("emission_strength"):
                bits.append("emission_strength=%s" % mat["emission_strength"])
            lines.append("  %s: %s (users=%s, principled=%s)" % (mat["name"], " ".join(bits) or "no principled inputs", mat.get("users"), "base_color" in mat))
    if report.get("actions"):
        lines.append("Animations: %s" % report["actions"])
    if report.get("images"):
        lines.append("Images: %s" % ", ".join(report["images"]))
    return "\n".join(lines)


def tool_blender_inspect(args: Dict[str, Any], ctx: ToolContext) -> str:
    binary = find_blender()
    if binary is None:
        return "Error: Blender binary not found. Install Blender or set AGORA_BLENDER_BIN."
    raw = str(args.get("path") or "").strip()
    if not raw:
        return "Error: path is required (a .blend, .glb, .gltf, .obj, .fbx or .stl file)"
    target = ctx.resolve(raw)
    if not target.exists():
        return "Error: file does not exist: %s" % target
    script = _blender_script(BLENDER_INSPECT_SRC)
    timeout = max(10.0, min(300.0, float(args.get("timeout_s") or 120)))
    try:
        run = run_argv([binary, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script), "--", str(target)], ctx.working_dir, timeout)
    finally:
        try:
            script.unlink()
        except OSError:
            pass
    if run["timed_out"]:
        return "Error: Blender inspection timed out after %.0fs" % timeout
    payload = None
    for line in (run["stdout"] or "").splitlines():
        if line.startswith("AGORA_INSPECT "):
            try:
                payload = json.loads(line[len("AGORA_INSPECT "):])
            except ValueError:
                payload = None
            break
    if payload is None:
        tail = ((run["stderr"] or "") + "\n" + (run["stdout"] or "")).strip().splitlines()[-12:]
        return "Error: could not inspect %s (exit %d):\n%s" % (target, run["returncode"], "\n".join(tail)[-1500:])
    return _format_inspect(payload, target)


BLENDER_RENDER_SRC = r'''
import bpy, json, os, sys, time
import numpy as np
import mathutils

args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
blend, out, samples, width, height, auto_cam = args[0], args[1], int(args[2]), int(args[3]), int(args[4]), args[5] == "1"
bpy.ops.wm.open_mainfile(filepath=blend)
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = samples
scene.render.resolution_x = width
scene.render.resolution_y = height
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.filepath = out

if auto_cam or scene.camera is None:
    meshes = [o for o in scene.objects if o.type == "MESH"]
    if not meshes:
        raise SystemExit("no mesh object in the scene to frame")
    pts = []
    for obj in meshes:
        for corner in obj.bound_box:
            pts.append(obj.matrix_world @ mathutils.Vector(corner))
    lo = mathutils.Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = mathutils.Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    center = (lo + hi) / 2.0
    radius = max((hi - lo).length / 2.0, 0.25)
    cam_data = bpy.data.cameras.new("AgoraCam")
    cam = bpy.data.objects.new("AgoraCam", cam_data)
    scene.collection.objects.link(cam)
    direction = mathutils.Vector((1.0, -1.0, 0.75)).normalized()
    dist = radius / max(0.1, min(1.0, cam_data.angle / 2.0)) * 1.25
    cam.location = center + direction * dist
    cam.rotation_euler = (center - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = cam
if auto_cam and not any(o.type == "LIGHT" for o in scene.objects):
    key = bpy.data.lights.new("AgoraKey", "AREA")
    key.energy = 800
    key.size = 6
    ko = bpy.data.objects.new("AgoraKey", key)
    scene.collection.objects.link(ko)
    ko.location = (4.0, -4.0, 6.0)
    ko.rotation_euler = (mathutils.Vector((0, 0, 0)) - ko.location).to_track_quat("-Z", "Y").to_euler()

started = time.time()
bpy.ops.render.render(write_still=True)
seconds = time.time() - started
if not os.path.exists(out):
    raise SystemExit("render did not write %s" % out)

img = bpy.data.images.load(out)
w, h = img.size
arr = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)[:, :, :3]
mean = arr.reshape(-1, 3).mean(axis=0)
corners = np.concatenate([arr[:4, :4].reshape(-1, 3), arr[:4, -4:].reshape(-1, 3), arr[-4:, :4].reshape(-1, 3), arr[-4:, -4:].reshape(-1, 3)])
bg = np.median(corners, axis=0)
diff = np.abs(arr - bg).max(axis=2)
nonbg = float((diff > 0.06).mean())
step = max(1, int((w * h) / 40000))
flat = arr.reshape(-1, 3)[::step]
q = np.clip(np.round(flat * 15.0), 0, 15).astype(np.int32)
codes = q[:, 0] * 256 + q[:, 1] * 16 + q[:, 2]
values, counts = np.unique(codes, return_counts=True)
order = np.argsort(-counts)[:6]
palette = []
for idx in order:
    code = int(values[idx])
    rgb8 = [int(round(((code >> shift) & 15) / 15.0 * 255)) for shift in (8, 4, 0)]
    palette.append({"hex": "#%02x%02x%02x" % tuple(rgb8), "fraction": round(float(counts[idx]) / float(counts.sum()), 3)})
print("AGORA_RENDER " + json.dumps({
    "path": out, "width": w, "height": h, "seconds": round(seconds, 2),
    "mean_rgb": [round(float(x), 3) for x in mean],
    "bg_rgb": [round(float(x), 3) for x in bg],
    "nonbg_fraction": round(nonbg, 3),
    "palette": palette,
    "min": [round(float(x), 3) for x in arr.reshape(-1, 3).min(axis=0)],
    "max": [round(float(x), 3) for x in arr.reshape(-1, 3).max(axis=0)],
}))
'''


def tool_blender_render(args: Dict[str, Any], ctx: ToolContext) -> str:
    binary = find_blender()
    if binary is None:
        return "Error: Blender binary not found. Install Blender or set AGORA_BLENDER_BIN."
    raw = str(args.get("blend") or "").strip()
    if not raw:
        return "Error: blend is required (path to the .blend file to render)"
    blend = ctx.resolve(raw)
    if not blend.exists():
        return "Error: .blend file does not exist: %s" % blend
    out = ctx.resolve(str(args.get("out") or "render.png"))
    if out.suffix.lower() != ".png":
        return "Error: out must end with .png"
    out.parent.mkdir(parents=True, exist_ok=True)
    samples = max(1, min(128, int(args.get("samples") or 16)))
    width = max(64, min(1600, int(args.get("width") or 480)))
    height = max(64, min(1600, int(args.get("height") or 360)))
    auto_cam = "1" if args.get("auto_camera") else "0"
    timeout = max(10.0, min(600.0, float(args.get("timeout_s") or 180)))
    script = _blender_script(BLENDER_RENDER_SRC)
    try:
        run = run_argv(
            [binary, "--background", "--factory-startup", "--python-exit-code", "1", "--python", str(script), "--", str(blend), str(out), str(samples), str(width), str(height), auto_cam],
            ctx.working_dir,
            timeout,
        )
    finally:
        try:
            script.unlink()
        except OSError:
            pass
    if run["timed_out"]:
        return "Error: render timed out after %.0fs" % timeout
    payload = None
    for line in (run["stdout"] or "").splitlines():
        if line.startswith("AGORA_RENDER "):
            try:
                payload = json.loads(line[len("AGORA_RENDER "):])
            except ValueError:
                payload = None
            break
    if payload is None:
        tail = ((run["stderr"] or "") + "\n" + (run["stdout"] or "")).strip().splitlines()[-12:]
        return "Error: render failed (exit %d):\n%s" % (run["returncode"], "\n".join(tail)[-1500:])
    palette = ", ".join("%s %.1f%%" % (p["hex"], p["fraction"] * 100.0) for p in payload.get("palette") or [])
    return (
        "Rendered %dx%d PNG in %.1fs -> %s (%.1f KB)\n"
        "Coverage: %.1f%% of pixels differ from the corner background colour\n"
        "Mean RGB: %s | background: %s\n"
        "Dominant colours: %s"
        % (
            payload["width"],
            payload["height"],
            payload["seconds"],
            payload["path"],
            Path(payload["path"]).stat().st_size / 1024.0,
            payload["nonbg_fraction"] * 100.0,
            payload["mean_rgb"],
            payload["bg_rgb"],
            palette or "(none)",
        )
    )


# --------------------------------------------------------------------------
# Godot
# --------------------------------------------------------------------------

GODOT_ERROR_RE = re.compile(r"(SCRIPT ERROR|Parse Error|Failed loading resource|ERROR:|E 0:\d+|USER ERROR|USER SCRIPT ERROR)", re.IGNORECASE)


def _godot_error_lines(text: str) -> List[str]:
    out = []
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if GODOT_ERROR_RE.search(line):
            chunk = line.strip()
            if index + 1 < len(lines) and ("at:" in lines[index + 1] or lines[index + 1].strip().startswith("res://")):
                chunk += " | " + lines[index + 1].strip()
            out.append(chunk[:400])
    return out[:20]


def _run_godot(args: List[str], cwd: Path, timeout: float) -> Dict[str, Any]:
    binary = find_godot()
    if binary is None:
        return {"missing": True}
    return run_argv([binary] + args, cwd, timeout)


def tool_godot_run(args: Dict[str, Any], ctx: ToolContext) -> str:
    if find_godot() is None:
        return (
            "Error: Godot binary not found. Install Godot 4 (e.g. `brew install --cask godot`) or set AGORA_GODOT_BIN. "
            "Scenes and scripts can still be edited by hand, but nothing can be executed until the engine exists."
        )
    extra = args.get("args")
    if not isinstance(extra, list) or not extra:
        extra = ["--headless", "--path", ".", "--quit-after", "2"]
    project = ctx.resolve(str(args.get("project") or "."))
    if not (project / "project.godot").exists():
        return "Error: no project.godot under %s" % project
    timeout = max(5.0, min(300.0, float(args.get("timeout_s") or 60)))
    run = _run_godot([str(x) for x in extra], project, timeout)
    combined = "\n".join(part for part in (run.get("stdout"), run.get("stderr")) if part)
    errors = _godot_error_lines(combined)
    tail = "\n".join(combined.strip().splitlines()[-25:])[-2500:]
    if run["timed_out"]:
        return "Error: Godot timed out after %.0fs. Output tail:\n%s" % (timeout, tail)
    if run["returncode"] != 0 or errors:
        detail = ("\n".join(errors) + "\n" if errors else "") + tail
        return "Error: Godot run reported problems (exit %d) in %.1fs:\n%s" % (run["returncode"], run["seconds"], detail[-3000:])
    header = "Godot run finished cleanly (exit 0) in %.1fs, no engine or script errors detected" % run["seconds"]
    return header + ("\n" + tail if tail else "")


def tool_godot_check(args: Dict[str, Any], ctx: ToolContext) -> str:
    project = ctx.resolve(str(args.get("project") or "."))
    spec = project / "project.godot"
    if not spec.exists():
        return "Error: no project.godot under %s" % project
    text = spec.read_text(encoding="utf-8", errors="replace")
    findings: List[str] = []
    problems: List[str] = []
    main = ""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("run/main_scene="):
            main = stripped.split("=", 1)[1].strip().strip('"')
        if stripped.startswith("config/features="):
            findings.append("features: %s" % stripped.split("=", 1)[1].strip())
    if main:
        rel = main[len("res://"):] if main.startswith("res://") else main
        scene_path = project / rel
        findings.append("main scene: %s (%s)" % (main, "exists" if scene_path.exists() else "MISSING"))
        if not scene_path.exists():
            problems.append("main scene %s declared in project.godot does not exist" % main)
        else:
            scene_text = scene_path.read_text(encoding="utf-8", errors="replace")
            refs = re.findall(r'path="(res://[^"]+)"', scene_text)
            missing = []
            for ref in sorted(set(refs)):
                ref_rel = ref[len("res://"):]
                if not (project / ref_rel).exists() and not spec.name == ref_rel:
                    if ref_rel.endswith((".gd", ".tscn", ".tres", ".glb", ".gltf", ".obj", ".png", ".svg")):
                        missing.append(ref)
            findings.append("scene references: %d, missing: %s" % (len(set(refs)), missing or "none"))
            for ref in missing:
                problems.append("scene %s references missing resource %s" % (main, ref))
            roots = re.findall(r'^\[node name="([^"]+)" type="([^"]+)"', scene_text, re.MULTILINE)
            if roots:
                findings.append("node tree: %s" % ", ".join("%s(%s)" % (n, t) for n, t in roots[:12]))
    else:
        findings.append("no run/main_scene configured")
    scripts = sorted(project.rglob("*.gd"))
    for script in scripts:
        try:
            body = script.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not body.strip():
            problems.append("script %s is empty" % script.relative_to(project))
    findings.append("scripts: %d (%s)" % (len(scripts), ", ".join(str(s.relative_to(project)) for s in scripts[:10]) or "none"))
    lines = ["GodotCheck %s" % project, "  " + "\n  ".join(findings)]
    if find_godot() is None:
        lines.append("Godot binary not found: static checks only; runtime errors cannot be detected.")
    else:
        run = _run_godot(["--headless", "--path", ".", "--quit-after", "3"], project, max(10.0, min(180.0, float(args.get("timeout_s") or 60))))
        combined = "\n".join(part for part in (run.get("stdout"), run.get("stderr")) if part)
        errors = _godot_error_lines(combined)
        if run.get("timed_out"):
            problems.append("headless boot timed out")
        elif run.get("returncode") != 0:
            problems.append("headless boot exited %d" % run.get("returncode"))
        for err in errors:
            problems.append("runtime: %s" % err)
        if any("No loader found" in err or "non-existent resource" in err for err in errors):
            problems.append(
                "hint: Godot needs an import pass before loading GLB/PNG resources; run GodotRun with "
                "args [\"--headless\", \"--path\", \".\", \"--import\"] once, then re-check"
            )
        if not problems:
            lines.append("Headless boot: exit 0, no engine or script errors.")
    if problems:
        return "Error: GodotCheck found %d problem(s):\n- %s\n\n%s" % (len(problems), "\n- ".join(problems), "\n".join(lines))
    return "\n".join(lines)


# --------------------------------------------------------------------------
# registry
# --------------------------------------------------------------------------

def blender_tools() -> List[DevTool]:
    return [
        DevTool(
            name="BlenderRun",
            description=BLENDER_RUN_DESCRIPTION,
            schema={
                "type": "object",
                "properties": {
                    "script": {"type": "string", "description": "Path to the Python script, e.g. build.py"},
                    "args": {"type": "array", "items": {"type": "string"}, "description": "Arguments after -- for the script"},
                    "timeout_s": {"type": "number", "description": "Seconds before the process group is killed (default 180)"},
                },
                "required": ["script"],
            },
            handler=tool_blender_run,
        ),
        DevTool(
            name="BlenderInspect",
            description=(
                "Re-open a .blend or import a .glb/.gltf/.obj/.fbx/.stl in a fresh headless Blender and report measured "
                "geometry (dimensions, world bbox), topology (verts, tris, non-manifold edges, loose verts), modifiers, "
                "materials with Principled values, cameras, lights and animations. Use it after every export."
            ),
            schema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Artefact to load, e.g. out/crate.blend or out/crate.glb"},
                    "timeout_s": {"type": "number"},
                },
                "required": ["path"],
            },
            handler=tool_blender_inspect,
        ),
        DevTool(
            name="BlenderRender",
            description=(
                "Render a .blend with Cycles (CPU, low samples) to a PNG and report measured pixels: coverage, mean and "
                "background colour, dominant palette. auto_camera frames all meshes and adds a key light when the scene "
                "has no camera/lights. Use it to prove a material or composition actually renders."
            ),
            schema={
                "type": "object",
                "properties": {
                    "blend": {"type": "string", "description": "Path to the .blend to render"},
                    "out": {"type": "string", "description": "PNG output path (default render.png)"},
                    "samples": {"type": "integer", "description": "Cycles samples (default 16)"},
                    "width": {"type": "integer", "description": "Default 480"},
                    "height": {"type": "integer", "description": "Default 360"},
                    "auto_camera": {"type": "boolean", "description": "Frame meshes and add a key light if missing"},
                    "timeout_s": {"type": "number"},
                },
                "required": ["blend"],
            },
            handler=tool_blender_render,
        ),
    ]


def godot_tools() -> List[DevTool]:
    return [
        DevTool(
            name="GodotRun",
            description=(
                "Run the Godot engine headless in the project directory and surface engine/script errors. "
                "Defaults to `--headless --path . --quit-after 2`; pass args to run a specific scene or script."
            ),
            schema={
                "type": "object",
                "properties": {
                    "project": {"type": "string", "description": "Project directory (default the workspace root)"},
                    "args": {"type": "array", "items": {"type": "string"}, "description": "Full argv after the godot binary"},
                    "timeout_s": {"type": "number", "description": "Default 60"},
                },
            },
            handler=tool_godot_run,
        ),
        DevTool(
            name="GodotCheck",
            description=(
                "Check a Godot project: project.godot main scene exists, scene references resolve, scripts are non-empty, "
                "then boot headless briefly and report parse/runtime errors."
            ),
            schema={
                "type": "object",
                "properties": {
                    "project": {"type": "string", "description": "Project directory (default the workspace root)"},
                    "timeout_s": {"type": "number", "description": "Default 60"},
                },
            },
            handler=tool_godot_check,
        ),
    ]


def domain_tools(domain: str) -> List[DevTool]:
    """Tools for a domain pack id or alias; empty for none/unknown."""
    pack = resolve_domain(domain)
    if pack is None:
        return []
    if pack.id == "blender":
        return blender_tools()
    if pack.id == "game":
        return godot_tools()
    return []
