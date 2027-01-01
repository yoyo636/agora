"""Golden solution b15: four-object kit, applied transforms, three materials, selective GLB."""

from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene


def material(name, rgb):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (rgb[0], rgb[1], rgb[2], 1.0)
    return mat


def apply(obj):
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)


bpy.ops.mesh.primitive_plane_add(size=20.0, location=(0.0, 0.0, 0.0))
ground = bpy.context.active_object
ground.name = "Ground"
apply(ground)

bpy.ops.mesh.primitive_cube_add(size=1.2, location=(-2.0, 0.0, 0.6))
crate = bpy.context.active_object
crate.name = "Crate_01"
crate.data.materials.append(material("Crate_Wood", (0.52, 0.32, 0.12)))
apply(crate)

bpy.ops.mesh.primitive_cylinder_add(vertices=32, radius=0.5, depth=1.2, location=(2.0, 0.6, 0.6))
barrel1 = bpy.context.active_object
barrel1.name = "Barrel_01"
barrel1.data.materials.append(material("Barrel_Blue", (0.10, 0.35, 0.65)))
apply(barrel1)

bpy.ops.mesh.primitive_cylinder_add(vertices=32, radius=0.5, depth=1.2, location=(2.0, -0.6, 0.6))
barrel2 = bpy.context.active_object
barrel2.name = "Barrel_02"
barrel2.data.materials.append(material("Barrel_Rust", (0.55, 0.15, 0.08)))
apply(barrel2)

bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "kit.blend"))

bpy.ops.object.select_all(action="DESELECT")
for name in ("Crate_01", "Barrel_01", "Barrel_02"):
    bpy.data.objects[name].select_set(True)
bpy.context.view_layer.objects.active = bpy.data.objects["Crate_01"]
bpy.ops.export_scene.gltf(
    filepath=str(OUT / "kit.glb"),
    export_format="GLB",
    export_apply=True,
    use_selection=True,
)
