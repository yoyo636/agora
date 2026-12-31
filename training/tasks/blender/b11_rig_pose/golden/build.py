"""Golden solution b11: weight-painted beam, two-bone armature, posed save, rest export."""

import math
from pathlib import Path

import bmesh
import bpy

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

# Beam mesh
bm = bmesh.new()
bmesh.ops.create_cube(bm, size=1.0)
bmesh.ops.scale(bm, vec=(0.20, 0.20, 2.00), verts=bm.verts)
bmesh.ops.translate(bm, vec=(0.0, 0.0, 1.00), verts=bm.verts)
mesh = bpy.data.meshes.new("BeamMesh")
bm.to_mesh(mesh)
bm.free()
mesh.validate()
beam = bpy.data.objects.new("Beam", mesh)
scene.collection.objects.link(beam)

# Vertex groups: every vertex rigidly bound to one bone
upper_group = beam.vertex_groups.new(name="Upper")
base_group = beam.vertex_groups.new(name="Base")
for vertex in mesh.vertices:
    if vertex.co.z >= 1.0 - 1e-4:
        upper_group.add([vertex.index], 1.0, "REPLACE")
    else:
        base_group.add([vertex.index], 1.0, "REPLACE")

# Armature with two bones
armature = bpy.data.armatures.new("RigData")
rig = bpy.data.objects.new("Rig", armature)
scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
base = armature.edit_bones.new("Base")
base.head = (0.0, 0.0, 0.0)
base.tail = (0.0, 0.0, 1.0)
upper = armature.edit_bones.new("Upper")
upper.head = (0.0, 0.0, 1.0)
upper.tail = (0.0, 0.0, 2.0)
upper.parent = base
upper.use_connect = True
bpy.ops.object.mode_set(mode="OBJECT")

# Bind
modifier = beam.modifiers.new(name="Armature", type="ARMATURE")
modifier.object = rig

# Pose Upper 45 degrees about its local X axis
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="POSE")
pose_bone = rig.pose.bones["Upper"]
pose_bone.rotation_mode = "XYZ"
pose_bone.rotation_euler = (math.radians(45.0), 0.0, 0.0)
bpy.context.view_layer.update()
bpy.ops.object.mode_set(mode="OBJECT")

bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "rig.blend"))

# Export with the rig at rest so the GLB stores the clean skin
bpy.ops.object.mode_set(mode="POSE")
pose_bone.rotation_euler = (0.0, 0.0, 0.0)
bpy.context.view_layer.update()
bpy.ops.object.mode_set(mode="OBJECT")

bpy.ops.export_scene.gltf(
    filepath=str(OUT / "rig.glb"),
    export_format="GLB",
    export_apply=True,
)
