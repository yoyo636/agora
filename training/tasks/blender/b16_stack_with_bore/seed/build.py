"""Starter: stack of three unmodified cubes, no bore, wrong materials, unapplied scale."""
import os

import bpy


def make(name, size, loc):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = size  # NOT applied on purpose
    return obj


bpy.ops.wm.read_factory_settings(use_empty=True)
make("Base", (2.0, 2.0, 0.5), (0, 0, 0.25))
make("Mid", (1.5, 1.5, 0.5), (0, 0, 0.75))
make("Top", (1.0, 1.0, 0.5), (0, 0, 1.25))

grey = bpy.data.materials.new("Mat_Grey")
grey.use_nodes = True
grey.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (0.5, 0.5, 0.5, 1.0)
for obj in bpy.data.objects:
    obj.data.materials.append(grey)

os.makedirs("out", exist_ok=True)
bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath("out/stack.blend"))
bpy.ops.export_scene.gltf(filepath=os.path.abspath("out/kit.glb"), export_format="GLB")
print("starter build done")
