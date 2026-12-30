"""Golden solution b05: dims baked into the mesh, transforms applied, material assigned."""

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
bmesh.ops.scale(bm, vec=(0.20, 0.20, 2.00), verts=bm.verts)
bmesh.ops.translate(bm, vec=(0.0, 0.0, 1.00), verts=bm.verts)
mesh = bpy.data.meshes.new("SignpostMesh")
bm.to_mesh(mesh)
bm.free()
mesh.validate()

post = bpy.data.objects.new("Signpost", mesh)
scene.collection.objects.link(post)

material = bpy.data.materials.new("Cedar")
material.use_nodes = True
bsdf = material.node_tree.nodes["Principled BSDF"]
bsdf.inputs["Base Color"].default_value = (0.45, 0.3, 0.15, 1.0)
bsdf.inputs["Roughness"].default_value = 0.6
mesh.materials.append(material)

bpy.ops.export_scene.gltf(
    filepath=str(OUT / "signpost.glb"),
    export_format="GLB",
    export_apply=True,
    use_selection=False,
)
bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "signpost.blend"))
