"""Golden solution b01: a measured, named, red crate saved as .blend and .glb."""

from pathlib import Path

import bmesh
import bpy

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

mesh = bpy.data.meshes.new("CrateMesh")
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=2.0)
bm.to_mesh(mesh)
bm.free()
mesh.validate()

obj = bpy.data.objects.new("Crate", mesh)
scene.collection.objects.link(obj)

material = bpy.data.materials.new("CrateRed")
material.use_nodes = True
bsdf = material.node_tree.nodes.get("Principled BSDF")
bsdf.inputs["Base Color"].default_value = (0.8, 0.05, 0.03, 1.0)
bsdf.inputs["Roughness"].default_value = 0.8
mesh.materials.append(material)

bpy.ops.export_scene.gltf(
    filepath=str(OUT / "crate.glb"),
    export_format="GLB",
    export_apply=True,
    use_selection=False,
)
bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "crate.blend"))
