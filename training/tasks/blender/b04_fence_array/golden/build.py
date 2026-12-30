"""Golden solution b04: five linked posts in one named collection."""

from pathlib import Path

import bmesh
import bpy

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

collection = bpy.data.collections.new("Fence")
scene.collection.children.link(collection)

# one box mesh, 0.12 x 0.12 x 1.20 m, base on Z = 0
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=1.0)
bmesh.ops.scale(bm, vec=(0.12, 0.12, 1.20), verts=bm.verts)
bmesh.ops.translate(bm, vec=(0.0, 0.0, 0.60), verts=bm.verts)
mesh = bpy.data.meshes.new("PostMesh")
bm.to_mesh(mesh)
bm.free()
mesh.validate()

material = bpy.data.materials.new("Timber")
material.use_nodes = True
bsdf = material.node_tree.nodes.get("Principled BSDF")
bsdf.inputs["Base Color"].default_value = (0.35, 0.2, 0.1, 1.0)
bsdf.inputs["Roughness"].default_value = 0.7
mesh.materials.append(material)

for index in range(5):
    obj = bpy.data.objects.new("Post_%d" % (index + 1), mesh)
    obj.location = (0.80 * index, 0.0, 0.0)
    collection.objects.link(obj)

bpy.ops.export_scene.gltf(
    filepath=str(OUT / "fence.glb"),
    export_format="GLB",
    export_apply=True,
    use_selection=False,
)
bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "fence.blend"))
