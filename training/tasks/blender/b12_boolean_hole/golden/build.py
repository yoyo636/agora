"""Golden solution b12: box plus exact Boolean DIFFERENCE, live modifier, applied GLB."""

from pathlib import Path

import bmesh
import bpy

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

# Block plate, base on Z = 0
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=1.0)
bmesh.ops.scale(bm, vec=(2.0, 2.0, 0.40), verts=bm.verts)
bmesh.ops.translate(bm, vec=(0.0, 0.0, 0.20), verts=bm.verts)
mesh = bpy.data.meshes.new("BlockMesh")
bm.to_mesh(mesh)
bm.free()
mesh.validate()
block = bpy.data.objects.new("Block", mesh)
scene.collection.objects.link(block)

# Bore cylinder through the plate
bpy.ops.mesh.primitive_cylinder_add(vertices=32, radius=0.40, depth=2.0, location=(0.0, 0.0, 0.2))
bore = bpy.context.active_object
bore.name = "Bore"
bore.data.name = "BoreMesh"
bore.hide_render = True

# Live Boolean modifier
modifier = block.modifiers.new(name="Hole", type="BOOLEAN")
modifier.operation = "DIFFERENCE"
modifier.object = bore
modifier.solver = "EXACT"

bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "plate.blend"))

# Export only Block, modifiers applied
bpy.ops.object.select_all(action="DESELECT")
block.select_set(True)
bpy.context.view_layer.objects.active = block
bpy.ops.export_scene.gltf(
    filepath=str(OUT / "plate.glb"),
    export_format="GLB",
    export_apply=True,
    use_selection=True,
)
