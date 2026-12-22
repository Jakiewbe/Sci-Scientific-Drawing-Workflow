"""Cycles studio shared by the two text-free journal illustrations. Run inside Blender."""
from math import pi, cos, sin
from mathutils import Vector
import bpy

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = 'CYCLES'
scene.render.image_settings.file_format = 'PNG'
scene.render.image_settings.color_mode = 'RGBA'
scene.render.film_transparent = True
scene.cycles.samples = 36
scene.cycles.use_denoising = True
scene.cycles.max_bounces = 7
scene.cycles.adaptive_threshold = .027
prefs = bpy.context.preferences.addons['cycles'].preferences
for api in ('OPTIX', 'CUDA', 'HIP', 'METAL'):
    try:
        prefs.compute_device_type = api
        prefs.get_devices()
        if any(d.type == api for d in prefs.devices):
            for d in prefs.devices:
                d.use = d.type == api
            scene.cycles.device = 'GPU'
            print('Cycles device', api)
            break
    except TypeError:
        continue

scene.world = bpy.data.worlds.new('Soft white studio')
scene.world.color = (.61, .67, .76)
scene.view_settings.view_transform = 'AgX'
scene.view_settings.look = 'AgX - Medium High Contrast'


def material(name, color, metal=0, rough=.32, transmission=0, glow=0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bs = mat.node_tree.nodes.get('Principled BSDF')
    bs.inputs['Base Color'].default_value = (*color, 1)
    bs.inputs['Metallic'].default_value = metal
    bs.inputs['Roughness'].default_value = rough
    bs.inputs['Coat Weight'].default_value = .21
    bs.inputs['Transmission Weight'].default_value = transmission
    bs.inputs['Emission Color'].default_value = (*color, 1)
    bs.inputs['Emission Strength'].default_value = glow
    return mat


def aim(obj, target):
    obj.rotation_euler = (Vector(target)-obj.location).to_track_quat('-Z', 'Y').to_euler()


for xyz, size, power, rgb in [((-4,-5,9), 6, 970, (1,.93,.86)), ((5,2,5), 4, 650, (.72,.86,1)),
                              ((-3,6,3), 3, 560, (.94,.98,1))]:
    bpy.ops.object.light_add(type='AREA', location=xyz)
    light = bpy.context.object
    light.data.energy, light.data.size, light.data.color = power, size, rgb
    aim(light, (0,0,0))
bpy.ops.object.camera_add()
camera = scene.camera = bpy.context.object
camera.data.type = 'ORTHO'


def clear():
    for obj in list(scene.objects):
        if obj.type in ('MESH','CURVE'):
            bpy.data.objects.remove(obj, do_unlink=True)


def finish(obj, mat, bevel=0):
    obj.data.materials.append(mat)
    if bevel:
        edge = obj.modifiers.new('Soft edge', 'BEVEL')
        edge.width, edge.segments = bevel, 4
        edge.harden_normals = True
        obj.modifiers.new('Normals', 'WEIGHTED_NORMAL')
    return obj


def mesh(name, vertices, faces, mat, bevel=0):
    data = bpy.data.meshes.new(name)
    data.from_pydata(vertices, [], faces)
    data.update()
    obj = bpy.data.objects.new(name, data)
    scene.collection.objects.link(obj)
    return finish(obj, mat, bevel)


def tube(points, r, mat):
    data = bpy.data.curves.new('Filament', 'CURVE')
    data.dimensions = '3D'
    data.bevel_depth = r
    data.bevel_resolution = 4
    curve = data.splines.new('POLY')
    curve.points.add(len(points)-1)
    for p, xyz in zip(curve.points, points):
        p.co = (*xyz, 1)
    obj = bpy.data.objects.new('Filament', data)
    scene.collection.objects.link(obj)
    return finish(obj, mat)


balls = {}


def ball(xyz, size, mat, angle=0):
    if mat not in balls:
        bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=18)
        obj = finish(bpy.context.object, mat)
        for f in obj.data.polygons:
            f.use_smooth = True
        balls[mat] = obj.data
        obj.data.use_fake_user = True
    else:
        obj = bpy.data.objects.new(mat.name, balls[mat])
        scene.collection.objects.link(obj)
    obj.location = xyz
    obj.scale = size if isinstance(size, tuple) else (size,)*3
    obj.rotation_euler.z = angle
    return obj


def render(path, size, span, pos, focus=(0,0,0)):
    camera.location = pos
    aim(camera, focus)
    camera.data.ortho_scale = span
    scene.render.resolution_x, scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    scene.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)

