"""Golden solution b14: keyframed turntable, two rendered frames, saved scene."""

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


# Gem on the turntable axis
bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=2, radius=0.5, location=(0.0, 0.0, 0.5))
gem = bpy.context.active_object
gem.name = "Gem"
gem.data.name = "GemMesh"
gem.data.materials.append(principled("Jade", (0.12, 0.55, 0.38), 0.35))

# Floor
bpy.ops.mesh.primitive_plane_add(size=6.0, location=(0.0, 0.0, 0.0))
stage = bpy.context.active_object
stage.name = "Stage"
stage.data.name = "StageMesh"
stage.data.materials.append(principled("Slate", (0.42, 0.42, 0.44), 0.85))

# Key light
bpy.ops.object.light_add(type="AREA", location=(2.2, -2.0, 3.0))
light = bpy.context.active_object
light.name = "Key"
light.data.energy = 600.0
light.data.size = 2.5
aim(light, (0.0, 0.0, 0.5))

# Camera
bpy.ops.object.camera_add(location=(2.4, -2.6, 1.6))
camera = bpy.context.active_object
camera.name = "Camera"
camera.data.lens = 50.0
aim(camera, (0.0, 0.0, 0.5))
scene.camera = camera

# Turntable action: 0 -> 2*pi over frames 1..48, linear
gem.rotation_mode = "XYZ"
gem.rotation_euler = (0.0, 0.0, 0.0)
gem.keyframe_insert(data_path="rotation_euler", index=2, frame=1)
gem.rotation_euler = (0.0, 0.0, math.tau)
gem.keyframe_insert(data_path="rotation_euler", index=2, frame=48)
for layer in gem.animation_data.action.layers:
    for strip in layer.strips:
        for bag in strip.channelbags:
            for fcurve in bag.fcurves:
                for key in fcurve.keyframe_points:
                    key.interpolation = "LINEAR"
                fcurve.update()

scene.frame_start = 1
scene.frame_end = 48

# Render settings
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 16
scene.render.resolution_x = 320
scene.render.resolution_y = 240
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.world = bpy.data.worlds.new("World")
scene.world.use_nodes = True
scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.25

for frame, filename in ((1, "frame_001.png"), (13, "frame_013.png")):
    scene.frame_set(frame)
    scene.render.filepath = str(OUT / filename)
    bpy.ops.render.render(write_still=True)

scene.frame_set(1)
bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "turntable.blend"))
