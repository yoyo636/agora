"""Golden solution b10: mirror + bevel + subdivision stack, kept live in the .blend."""

from pathlib import Path

import bmesh
import bpy

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

bm = bmesh.new()
bmesh.ops.create_cube(bm, size=1.0)
bmesh.ops.scale(bm, vec=(0.5, 0.5, 2.0), verts=bm.verts)
bmesh.ops.translate(bm, vec=(-0.75, 0.0, 1.0), verts=bm.verts)
mesh = bpy.data.meshes.new("PillarMesh")
bm.to_mesh(mesh)
bm.free()
mesh.validate()

obj = bpy.data.objects.new("Pillar", mesh)
scene.collection.objects.link(obj)

mirror = obj.modifiers.new("Mirror", "MIRROR")
mirror.use_axis[0] = True
mirror.use_axis[1] = False
mirror.use_axis[2] = False

bevel = obj.modifiers.new("Bevel", "BEVEL")
bevel.width = 0.05
bevel.segments = 3

subsurf = obj.modifiers.new("Subdivision", "SUBSURF")
subsurf.levels = 1
subsurf.render_levels = 1

bpy.ops.export_scene.gltf(
    filepath=str(OUT / "pillar.glb"),
    export_format="GLB",
    export_apply=True,
    use_selection=False,
)
bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "pillar.blend"))
