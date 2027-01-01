"""Golden reference: three-slab stack with an applied boolean through-bore,
exact materials, blend + GLB export with applied transforms."""
import os

import bpy


def make(name, size, loc, mat_name, color):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = size
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    mat = bpy.data.materials.new(mat_name)
    mat.use_nodes = True
    mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (*color, 1.0)
    obj.data.materials.append(mat)
    return obj


bpy.ops.wm.read_factory_settings(use_empty=True)
base = make("Base", (2.0, 2.0, 0.5), (0, 0, 0.25), "Mat_Base", (0.15, 0.15, 0.15))
mid = make("Mid", (1.5, 1.5, 0.5), (0, 0, 0.75), "Mat_Mid", (0.80, 0.20, 0.10))
top = make("Top", (1.0, 1.0, 0.5), (0, 0, 1.25), "Mat_Top", (0.10, 0.40, 0.85))

# through-bore: cylinder radius 0.3 along Z, cut through Mid, modifier applied
bpy.ops.mesh.primitive_cylinder_add(radius=0.3, depth=2.0, location=(0, 0, 0.75))
cutter = bpy.context.active_object
cutter.name = "BoreCutter"
mod = mid.modifiers.new("Bore", "BOOLEAN")
mod.operation = "DIFFERENCE"
mod.object = cutter
bpy.context.view_layer.objects.active = mid
bpy.ops.object.modifier_apply(modifier=mod.name)
bpy.data.objects.remove(cutter, do_unlink=True)

os.makedirs("out", exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath("out/stack.blend"))
bpy.ops.export_scene.gltf(filepath=os.path.abspath("out/kit.glb"), export_format="GLB")
print("golden build done")
