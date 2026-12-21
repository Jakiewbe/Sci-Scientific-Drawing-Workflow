"""Blender 4.3 Cycles. Original schematic model for Jankowski et al., Fig. 1.
No reference image, text, incoming vector arrows or measurements are read.
"""
import sys
from pathlib import Path
from math import sin, cos, pi, exp, sqrt
import bpy
from mathutils import Vector

folder = Path(__file__).resolve().parent
draft = '--draft' in sys.argv
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = 'CYCLES'
scene.cycles.samples = 6 if draft else 56
scene.cycles.use_denoising = True
scene.cycles.max_bounces = 7
scene.cycles.transparent_max_bounces = 10
scene.cycles.seed = 45
scene.cycles.adaptive_threshold = .025
prefs = bpy.context.preferences.addons['cycles'].preferences
for api in ('OPTIX','CUDA','HIP','METAL'):
    try:
        prefs.compute_device_type = api
        prefs.get_devices()
        if any(d.type == api for d in prefs.devices):
            for d in prefs.devices:
                d.use = d.type == api
            scene.cycles.device = 'GPU'
            print('Cycles device:', api)
            break
    except TypeError:
        pass
scene.world = bpy.data.worlds.new('Studio')
scene.world.color = (.14,.19,.24)
scene.view_settings.view_transform = 'AgX'
scene.view_settings.look = 'AgX - Medium High Contrast'
scene.render.image_settings.file_format = 'PNG'
scene.render.image_settings.color_mode = 'RGB'

def mat(name, c, metallic=0, rough=.25, light=0, alpha=1, trans=0):
    m=bpy.data.materials.new(name)
    m.use_nodes=True
    p=m.node_tree.nodes.get('Principled BSDF')
    for k,v in [('Base Color',(*c,1)),('Metallic',metallic),('Roughness',rough),
                ('Coat Weight',.28),('Emission Color',(*c,1)),('Emission Strength',light),
                ('Alpha',alpha),('Transmission Weight',trans),('IOR',1.42)]:
        p.inputs[k].default_value=v
    return m

carbon=mat('Polished graphite',(.018,.024,.039),.68,.22)
bond=mat('Satin carbon',(.04,.052,.074),.51,.31)
hydrogen=mat('Porcelain',(.72,.86,.96),.15,.23)
purple=mat('Violet glass envelope',(.40,.085,.75),.12,.29,.09,.22,.23)
edge=mat('Envelope rim',(.59,.33,.98),.06,.28,.65,.66)
blue=mat('Electron',(.05,.26,1),.23,.17,.82)
red=mat('Hole',(1,.125,.075),.18,.18,.94)
green=mat('Photon',(.09,1,.22),0,.19,6)
ice=mat('Bloch winding',(.17,.61,1),.22,.18,1.65)
white=mat('Interaction',(.92,.95,1),.1,.18,3.2)
stage=mat('Frosted teal',(.018,.17,.182),.16,.61)
stage.node_tree.nodes.get('Principled BSDF').inputs['Coat Weight'].default_value=0
bpy.ops.mesh.primitive_cube_add(location=(0,0,-.37),scale=(32,30,.37))
slab=bpy.context.object
bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
slab.data.materials.append(stage)
bevel=slab.modifiers.new('Ground bevel','BEVEL')
bevel.width=.19
bevel.segments=6

def smooth(obj, material):
    obj.data.materials.append(material)
    for f in obj.data.polygons:
        f.use_smooth=True
    return obj

prototypes={}
def atom(p,r,m):
    if m not in prototypes:
        bpy.ops.mesh.primitive_uv_sphere_add(segments=36,ring_count=20,radius=1)
        prototypes[m]=smooth(bpy.context.object,m)
        o=prototypes[m]
    else:
        o=prototypes[m].copy()
        scene.collection.objects.link(o)
    o.name=m.name
    o.location=p
    o.scale=(r,)*3
    return o

def tube(points,r,m):
    curve=bpy.data.curves.new(m.name,'CURVE')
    curve.dimensions='3D'
    curve.bevel_depth=r
    curve.bevel_resolution=4
    curve.use_fill_caps=True
    s=curve.splines.new('POLY')
    s.points.add(len(points)-1)
    for pt,v in zip(s.points,points):
        pt.co=(*v,1)
    o=bpy.data.objects.new(m.name,curve)
    scene.collection.objects.link(o)
    curve.materials.append(m)

# Four fused rings per planar repeat. Shared vertices and edges are deduplicated.
def ribbon(y0, slope, shift):
    d=.515
    def world(x,y):
        return Vector((x-slope*y, y0+slope*x+y, .55+.058*sin(x*1.1)+.04*y*cos(1.8*x)+.26*sin((x-shift)*2*pi/(3*d))))
    positions={}
    edges=set()
    for i in range(-6,7):
        x=i*3*d+shift
        for j in range(4):
            y=(j-1)*sqrt(3)*d
            ring=[]
            for k in range(6):
                p=(round(x+d*cos(k*pi/3),5),round(y+d*sin(k*pi/3),5))
                positions[p]=world(*p)
                ring.append(p)
            for a,b in zip(ring,ring[1:]+ring[:1]):
                edges.add(tuple(sorted((a,b))))
        if i>-6:
            edges.add(((round(x-2*d,5),0),(round(x-d,5),0)))
    neighbors={p:[] for p in positions}
    for a,b in sorted(edges):
        tube([positions[a],positions[b]],.072,bond)
        neighbors[a].append(b)
        neighbors[b].append(a)
    for p,v in positions.items():
        atom(v,.188,carbon)
        if len(neighbors[p])==2:
            a,b=neighbors[p]
            h=v+(2*v-positions[a]-positions[b]).normalized()*.39
            tube([v,h],.049,bond)
            atom(h,.112,hydrogen)

ribbon(-2.5,.46,.26)
ribbon(5.25,.29,-.33)

# Smooth two-lobe schematic amplitude sheet, with a polished rounded edge.
def surf(u,v):
    x=-3.8+10.9*u
    height=(3.45*exp(-((u-.365)/.20)**2)+4.4*exp(-((u-.823)/.113)**2))
    return (x-.47*v,-2.35+.46*x+v, .81+height*exp(-.54*v*v))
nu,nv=160,66
verts=[surf(i/nu,4.8*(j/nv-.5)) for i in range(nu+1) for j in range(nv+1)]
faces=[(a,a+nv+1,a+nv+2,a+1) for i in range(nu) for j in range(nv) for a in [i*(nv+1)+j]]
mesh=bpy.data.meshes.new('Schematic envelope')
mesh.from_pydata(verts,[],faces)
obj=bpy.data.objects.new('Two lobes',mesh)
scene.collection.objects.link(obj)
smooth(obj,purple)
wall=obj.modifiers.new('Glass thickness','SOLIDIFY')
wall.thickness=.035
bevel=obj.modifiers.new('Polished bevel','BEVEL')
bevel.width=.015
bevel.segments=3
tube([surf(i/nu,0) for i in range(nu+1)],.016,edge)
for j in range(1,14):
    tube([surf(j/14,4.8*(i/100-.5)) for i in range(101)],.005,edge)
atom((-.52,-3.75,3.58),.37,red)
atom((.92,-3.16,3.56),.37,blue)
tube([(-.2+.8*t,-3.59+.35*t,3.56+.105*sin(t*pi*7)) for t in [i/96 for i in range(97)]],.024,white)
tube([(-9+5.5*t,1.5-2.3*t,3.9+.33*sin(6*pi*t)) for t in [i/220 for i in range(221)]],.054,green)
tube([(-2.9+5.8*t+.64*cos(8*pi*t),2.1+.72*cos(8*pi*t),4.27+.99*sin(8*pi*t)) for t in [i/340 for i in range(341)]],.035,ice)
def aim(o,p):
    o.rotation_euler=(Vector(p)-o.location).to_track_quat('-Z','Y').to_euler()
def light(p,target,size,power,c):
    bpy.ops.object.light_add(type='AREA',location=p)
    o=bpy.context.object
    o.data.energy=power
    o.data.shape='DISK'
    o.data.size=size
    o.data.color=c
    aim(o,target)
light((-6,-6,13),(0,0,0),7,1450,(.8,.93,1))
light((4,7,10),(3,0,0),6,1750,(.48,.8,1))
light((8,-3,6),(2,0,1),4,720,(1,.65,.54))
light((-8,4,6),(-6,0,1),3,550,(.27,1,.82))
bpy.ops.object.camera_add()
camera=scene.camera=bpy.context.object
camera.data.type='ORTHO'
camera.data.dof.use_dof=True
camera.data.dof.aperture_fstop=4.8
# Subtle optical glow from emissive curves.
scene.use_nodes=True
nodes=scene.node_tree.nodes
nodes.clear()
glow=nodes.new('CompositorNodeGlare')
glow.glare_type='FOG_GLOW'
glow.threshold=1.65
glow.size=7
scene.node_tree.links.new(nodes.new('CompositorNodeRLayers').outputs[0],glow.inputs[0])
scene.node_tree.links.new(glow.outputs[0],nodes.new('CompositorNodeComposite').inputs[0])
def render(name,target,offset,span,w,h):
    camera.location=Vector(target)+Vector(offset)
    aim(camera,target)
    camera.data.ortho_scale=span
    camera.data.dof.focus_distance=Vector(offset).length
    scene.render.resolution_x=w
    scene.render.resolution_y=h
    scene.render.resolution_percentage=35 if draft else 100
    scene.render.filepath=str(folder/(name+('_draft' if draft else '')+'.png'))
    bpy.ops.render.render(write_still=True)
render('polymer',(0,0,.8),(0,-22,17),19,2800,2048)
render('detail',(-6.05,-5.27,.43),(-3,-5,16),3.85,1000,1000)
