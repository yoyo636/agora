"""Starter script for b05: runs, exports, and still gets the measurements wrong."""

from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)

bpy.ops.mesh.primitive_cube_add(size=2.0)
post = bpy.context.active_object
post.name = "Signpost"
post.scale = (0.1, 0.1, 1.0)
post.location = (0.0, 0.0, 1.0)

material = bpy.data.materials.new("Cedar")
material.use_nodes = True
bsdf = material.node_tree.nodes["Principled BSDF"]
bsdf.inputs["Base Color"].default_value = (0.45, 0.3, 0.15, 1.0)
bsdf.inputs["Roughness"].default_value = 0.6

bpy.ops.export_scene.gltf(
    filepath=str(OUT / "signpost.glb"),
    export_format="GLB",
    export_apply=True,
)
bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "signpost.blend"))
