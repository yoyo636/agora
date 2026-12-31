"""Provenance: the script that produced seed/reference.png (not given to the agent)."""
import bpy

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = 'CYCLES'
scene.cycles.device = 'CPU'
scene.cycles.samples = 8
scene.render.resolution_x = 480
scene.render.resolution_y = 360
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = 'PNG'
scene.view_settings.view_transform = 'Standard'
scene.render.filepath = 'out/reference.png'

world = bpy.data.worlds.new("World")
scene.world = world
world.use_nodes = True
bg = world.node_tree.nodes["Background"]
bg.inputs[0].default_value = (0.95, 0.95, 0.95, 1.0)
bg.inputs[1].default_value = 1.0

def mat(name, rgb):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs[0].default_value = (rgb[0], rgb[1], rgb[2], 1.0)
    nt.links.new(em.outputs[0], out.inputs[0])
    return m

def block(name, loc, rgb):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc)
    ob = bpy.context.active_object
    ob.name = name
    ob.data.materials.append(mat("M_" + name, rgb))
    return ob

block("Red", (-2.0, 1.0, 0.0), (1.0, 0.05, 0.05))
block("Green", (2.0, 1.0, 0.0), (0.05, 0.8, 0.05))
block("Blue", (-1.6, -1.5, 0.0), (0.05, 0.15, 0.9))
block("Yellow", (2.0, -1.5, 0.0), (0.9, 0.8, 0.05))

cam_data = bpy.data.cameras.new("Cam")
cam_data.type = 'ORTHO'
cam_data.ortho_scale = 8.0
cam = bpy.data.objects.new("Cam", cam_data)
scene.collection.objects.link(cam)
cam.location = (0.0, 0.0, 10.0)
scene.camera = cam

bpy.ops.render.render(write_still=True)
