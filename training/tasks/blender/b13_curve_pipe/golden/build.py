"""Golden solution b13: poly curve with round bevel and caps, converted to a pipe mesh."""

from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
OUT.mkdir(exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

curve = bpy.data.curves.new("PipeCurve", type="CURVE")
curve.dimensions = "3D"
curve.bevel_depth = 0.05
curve.bevel_resolution = 2
curve.resolution_u = 1
curve.use_fill_caps = True

spline = curve.splines.new("POLY")
spline.points.add(2)
for point, (x, y, z) in zip(spline.points, [(0.0, 0.0, 0.0), (1.0, 0.0, 1.0), (2.0, 0.0, 0.0)]):
    point.co = (x, y, z, 1.0)

obj = bpy.data.objects.new("PipeCurve", curve)
scene.collection.objects.link(obj)
bpy.context.view_layer.objects.active = obj
obj.select_set(True)

bpy.ops.object.convert(target="MESH")
obj.name = "Pipe"
obj.data.name = "PipeMesh"

# The curve-to-mesh conversion leaves duplicate vertices where the caps meet the
# tube; weld them so the saved mesh itself is watertight.
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.remove_doubles(threshold=0.0001)
bpy.ops.object.mode_set(mode="OBJECT")
bpy.ops.object.shade_smooth()

bpy.ops.wm.save_as_mainfile(filepath=str(OUT / "pipe.blend"))
bpy.ops.export_scene.gltf(filepath=str(OUT / "pipe.glb"), export_format="GLB", export_apply=True)
