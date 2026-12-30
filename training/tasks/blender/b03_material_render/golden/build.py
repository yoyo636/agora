"""Golden solution b03: sphere + floor + three-point rig, rendered with Cycles CPU."""

import math
from pathlib import Path

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene


def aim(obj, target):
    direction = Vector(target) - obj.location
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def principled(name, color, roughness):
    material = bpy.data.materials.new(name)
    material.use_nodes = True
    bsdf = material.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*color, 1.0)
    bsdf.inputs["Roughness"].default_value = roughness
    return material


# orb
bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=0.5, location=(0.0, 0.0, 0.5))
orb = bpy.context.active_object
orb.name = "Orb"
orb.data.name = "OrbMesh"
for polygon in orb.data.polygons:
    polygon.use_smooth = True
orb.data.materials.append(principled("Azure", (0.05, 0.25, 0.8), 0.2))

# floor
bpy.ops.mesh.primitive_plane_add(size=6.0, location=(0.0, 0.0, 0.0))
floor = bpy.context.active_object
floor.name = "Floor"
floor.data.name = "FloorMesh"
floor.data.materials.append(principled("Slate", (0.5, 0.5, 0.5), 0.9))

# three-point light rig
for index, (location, energy, size) in enumerate(
    [
        ((2.4, -2.2, 3.0), 500.0, 2.5),
        ((-2.8, -1.4, 1.8), 160.0, 3.0),
        ((0.6, 3.0, 2.6), 320.0, 2.0),
    ]
):
    bpy.ops.object.light_add(type="AREA", location=location)
    light = bpy.context.active_object
    light.name = "Light_%d" % (index + 1)
    light.data.energy = energy
    light.data.size = size
    aim(light, (0.0, 0.0, 0.5))

# camera
bpy.ops.object.camera_add(location=(2.1, -2.7, 1.85))
camera = bpy.context.active_object
camera.name = "Camera"
camera.data.lens = 45.0
aim(camera, (0.0, 0.0, 0.45))
scene.camera = camera

# render settings
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 24
scene.render.resolution_x = 480
scene.render.resolution_y = 360
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.filepath = str(OUT / "orb.png")
scene.world = bpy.data.worlds.new("World")
scene.world.use_nodes = True
scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.25

bpy.ops.render.render(write_still=True)
bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "orb.blend"))
