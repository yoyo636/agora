"""Golden solution b02: a lathed, watertight, 20-segment ceramic cup."""

import math
from pathlib import Path

import bmesh
import bpy

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)

SEGMENTS = 20
# Closed profile from bottom pole up the wall and back to the top pole.
PROFILE = [
    (0.0, 0.0),
    (0.044, 0.0),
    (0.050, 0.006),
    (0.052, 0.108),
    (0.056, 0.118),
    (0.048, 0.125),
    (0.0, 0.125),
]


def lathe(profile, segments):
    bm = bmesh.new()
    rings = []
    for radius, z in profile:
        if radius <= 1e-9:
            rings.append([bm.verts.new((0.0, 0.0, z))])
        else:
            ring = []
            for index in range(segments):
                angle = 2.0 * math.pi * index / segments
                ring.append(bm.verts.new((radius * math.cos(angle), radius * math.sin(angle), z)))
            rings.append(ring)
    for lower, upper in zip(rings, rings[1:]):
        if len(lower) == 1 and len(upper) > 1:
            for index in range(segments):
                bm.faces.new((lower[0], upper[index], upper[(index + 1) % segments]))
        elif len(lower) > 1 and len(upper) == 1:
            for index in range(segments):
                bm.faces.new((lower[index], lower[(index + 1) % segments], upper[0]))
        elif len(lower) > 1 and len(upper) > 1:
            for index in range(segments):
                bm.faces.new(
                    (
                        lower[index],
                        lower[(index + 1) % segments],
                        upper[(index + 1) % segments],
                        upper[index],
                    )
                )
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    return bm


bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

bm = lathe(PROFILE, SEGMENTS)
mesh = bpy.data.meshes.new("CupMesh")
bm.to_mesh(mesh)
bm.free()
mesh.validate()

obj = bpy.data.objects.new("Cup", mesh)
scene.collection.objects.link(obj)

material = bpy.data.materials.new("Glaze")
material.use_nodes = True
bsdf = material.node_tree.nodes.get("Principled BSDF")
bsdf.inputs["Base Color"].default_value = (0.55, 0.75, 0.68, 1.0)
bsdf.inputs["Roughness"].default_value = 0.25
mesh.materials.append(material)

bpy.ops.export_scene.gltf(
    filepath=str(OUT / "cup.glb"),
    export_format="GLB",
    export_apply=True,
    use_selection=False,
)
bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "cup.blend"))
