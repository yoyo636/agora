"""Starter kit: unapplied transforms, no materials, GLB exports everything."""

from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

bpy.ops.mesh.primitive_plane_add(size=10.0, location=(0.0, 0.0, 0.0))
ground = bpy.context.active_object
ground.name = "Ground"
ground.scale = (2.0, 2.0, 1.0)

bpy.ops.mesh.primitive_cube_add(size=2.0, location=(-2.0, 0.0, 0.0))
crate = bpy.context.active_object
crate.name = "Crate_01"

bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "kit.blend"))

bpy.ops.object.select_all(action="SELECT")
bpy.context.view_layer.objects.active = ground
bpy.ops.export_scene.gltf(
    filepath=str(OUT / "kit.glb"),
    export_format="GLB",
    use_selection=True,
)
