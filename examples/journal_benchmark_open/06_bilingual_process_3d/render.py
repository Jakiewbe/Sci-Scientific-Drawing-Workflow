"""Blender 4.3 Cycles. Two custom electrolyser stacks and two macro photographs (simulated)."""
import bpy, math, sys
from mathutils import Vector
from pathlib import Path
from math import pi,cos,sin

out=Path(__file__).resolve().parent
bpy.ops.wm.read_factory_settings(use_empty=True)
s=bpy.context.scene
s.render.engine='CYCLES'
s.cycles.samples=48
s.cycles.use_denoising=True
s.cycles.max_bounces=9
s.cycles.transmission_bounces=7
s.cycles.volume_bounces=1
s.cycles.adaptive_threshold=.035
prefs=bpy.context.preferences.addons['cycles'].preferences
for api in ('OPTIX','CUDA','HIP','METAL'):
    try:
        prefs.compute_device_type=api
        prefs.get_devices()
        if any(d.type==api for d in prefs.devices):
            for d in prefs.devices:
                d.use=d.type==api
            s.cycles.device='GPU'
            print('Cycles device',api)
            break
    except TypeError:
        pass
s.world=bpy.data.worlds.new('Softbox')
s.world.color=(.46,.51,.56)
s.view_settings.view_transform='AgX'
s.view_settings.look='AgX - Medium High Contrast'
s.render.image_settings.color_mode='RGB'
s.render.image_settings.file_format='PNG'


def material(name,rgb,metal=0,rough=.3,glass=0):
    m=bpy.data.materials.new(name)
    m.use_nodes=True
    bs=m.node_tree.nodes.get('Principled BSDF')
    for k,v in [('Base Color',(*rgb,1)),('Metallic',metal),('Roughness',rough),
                ('Transmission Weight',glass),('IOR',1.46),('Coat Weight',.19)]:
        bs.inputs[k].default_value=v
    return m


steel=material('Brushed 316',(.52,.59,.65),.92,.28)
bright=material('Machined rim',(.77,.82,.88),.96,.17)
dark=material('Graphite',(.028,.046,.061),.42,.33)
copper=material('Copper',(.75,.279,.095),.85,.25)
gold=material('Brass fittings',(.81,.51,.17),.9,.21)
glass=material('Glass',(.87,.96,1),0,.075,1)
fluid=material('Liquid',(.24,.72,.84),0,.16,.7)
blue=material('Feed',(.024,.24,.56),.18,.29)
red=material('Gas',(.67,.075,.034),.16,.28)
cream=material('PTFE',(.94,.95,.91),0,.42)
floor=material('Studio',(.72,.78,.83),0,.66)
# Weak volumetric absorption and scattering confined to the fluid reservoirs.
volume=fluid.node_tree.nodes.new('ShaderNodeVolumeScatter')
volume.inputs['Density'].default_value=.14
volume.inputs['Color'].default_value=(.33,.72,.91,1)
fluid.node_tree.links.new(volume.outputs[0],fluid.node_tree.nodes.get('Material Output').inputs['Volume'])


def finish(m,bevel=.015):
    o=bpy.context.object
    o.data.materials.append(m)
    if bevel:
        b=o.modifiers.new('Milled bevel','BEVEL')
        b.width=bevel
        b.segments=4
        b.harden_normals=True
        o.modifiers.new('Weighted normals','WEIGHTED_NORMAL')
    return o


def box(center,dims,m,bevel=.025):
    bpy.ops.mesh.primitive_cube_add(location=center,scale=[d/2 for d in dims])
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
    return finish(m,bevel)


def rod(a,b,r,m,n=48,bevel=.009):
    d=Vector(b)-Vector(a)
    bpy.ops.mesh.primitive_cylinder_add(vertices=n,radius=r,depth=d.length,location=(Vector(a)+Vector(b))/2)
    o=finish(m,bevel)
    o.rotation_euler=d.to_track_quat('Z','Y').to_euler()
    return o


def hose(pts,r,m):
    c=bpy.data.curves.new('Formed tube','CURVE')
    c.dimensions='3D'
    c.bevel_depth=r
    c.bevel_resolution=5
    c.resolution_u=20
    sp=c.splines.new('BEZIER')
    sp.bezier_points.add(len(pts)-1)
    for pt,xyz in zip(sp.bezier_points,pts):
        pt.co=xyz
        pt.handle_left_type=pt.handle_right_type='AUTO'
    o=bpy.data.objects.new('Tubing',c)
    s.collection.objects.link(o)
    c.materials.append(m)


box((0,0,-.18),(65,65,.35),floor)
for i,x in enumerate((-3.05,3.05)):
    metal=(steel,copper)[i]
    box((x,0,.16),(3.8,2.55,.26),dark,.09)
    box((x,0,.32),(3.62,2.4,.10),bright)
    for side in (-1,1):
        box((x+side*1.1,0,.65),(.32,1.95,.64),steel,.06)
    for j,(y,t,m,dim) in enumerate([(.7,.28,steel,3.05),(.475,.16,dark,2.82),(.35,.08,cream,2.96),
          (.21,.19,metal,2.76),(.05,.12,dark,2.82),(-.055,.08,cream,2.9),(-.195,.18,metal,2.78),
          (-.37,.15,dark,2.8),(-.62,.33,steel,3.05)]):
        box((x,y,2.39),(dim,t,dim),m,.036)
    box((x,-.81,2.39),(1.96,.06,1.97),dark,.095)
    box((x,-.855,2.39),(1.73,.048,1.75),metal,.068)
    for j in range(15):
        xx=x-.71+j*.102
        box((xx,-.888,2.39),(.043,.026,1.43),dark,.012)
    for a,b in [(-1.24,k) for k in (-1.24,0,1.24)]+[(1.24,k) for k in (-1.24,0,1.24)]+[(0,-1.24),(0,1.24)]:
        X,Z=x+a,2.39+b
        rod((X,-1.07,Z),(X,1.02,Z),.081,dark)
        for side in (-1,1):
            rod((X,.79*side,Z),(X,.85*side,Z),.192,bright)
            rod((X,.85*side,Z),(X,1.01*side,Z),.15,steel,6)
            rod((X,1.01*side,Z),(X,1.02*side,Z),.069,dark,6)
    for side in (-1,1):
        X=x+side*.86
        for z,r,m,n in [(3.87,.19,steel,36),(4.03,.16,gold,6),(4.19,.119,bright,40),(4.35,.145,red if side==1 else blue,40)]:
            rod((X,.1,z),(X,.1,z+.16),r,m,n)
        hose([(X,.1,4.48),(X,.1,4.89),(X+.32*side,.12,5.12),(X+.85*side,.74,5.06),
              (X+side*1.04,1.22,3.28),(X+side*1.03,1.25,.52)],.061,red if side==1 else blue)
    for side in (-1,1):
        X=x+side*1.5
        for j,r in enumerate((.19,.14,.17,.108)):
            rod((X+side*.13*j,-.31,2.5),(X+side*.13*(j+1),-.31,2.5),r,[gold,steel,bright,blue][j],6 if j==0 else 36)
    # Glass receiver with visible headspace and immersed dip tube.
    X=x+(-2.48 if not i else 2.48)
    Y=-.68
    rod((X,Y,.06),(X,Y,.18),.61,dark)
    rod((X,Y,.18),(X,Y,2.11),.535,glass)
    rod((X,Y,.21),(X,Y,1.29),.495,fluid)
    rod((X,Y,2.1),(X,Y,2.39),.56,blue if not i else red)
    for j in range(32):
        a=2*pi*j/32
        rod((X+.56*cos(a),Y+.56*sin(a),2.13),(X+.56*cos(a),Y+.56*sin(a),2.36),.015,dark,12,.002)
    rod((X,Y,.27),(X,Y,2.64),.048,cream)
    rod((X,Y,2.38),(X,Y,2.58),.108,bright,6)
    direction=1 if i else -1
    hose([(X,Y,2.6),(X,Y,3.04),(X-.38*direction,Y,3.16),(x+direction*2.13,-.31,2.5),
          (x+direction*2,-.31,2.5)],.055,blue)
    for j in range(10):
        z=.38+j*.14
        rod((X-.13,Y-.536,z),(X+(.12 if j%2 else .03),Y-.536,z),.01,cream,12,.002)
hose([(-1.04,-.31,2.5),(-.68,-.31,2.5),(-.52,-.5,3.08),(0,-.67,3.32),
      (.52,-.5,3.08),(.68,-.31,2.5),(1.04,-.31,2.5)],.064,red)


def aim(o,target):
    o.rotation_euler=(Vector(target)-o.location).to_track_quat('-Z','Y').to_euler()


for xyz,power,size,col in [((-5,-6,10),1550,6,(1,.89,.77)),((6,-2,8),1450,5,(.76,.88,1)),
                           ((-1,5,8),1900,5,(.9,.96,1)),((0,-10,3),530,5,(1,1,1))]:
    bpy.ops.object.light_add(type='AREA',location=xyz)
    o=bpy.context.object
    o.data.energy=power
    o.data.size=size
    o.data.color=col
    aim(o,(0,0,2))
bpy.ops.object.camera_add()
cam=s.camera=bpy.context.object
cam.data.type='ORTHO'
cam.data.dof.use_dof=True
cam.data.dof.aperture_fstop=5


def render(name,target,offset,span,w,h):
    cam.location=Vector(target)+Vector(offset)
    aim(cam,target)
    cam.data.dof.focus_distance=Vector(offset).length
    cam.data.ortho_scale=span
    s.render.resolution_x=w
    s.render.resolution_y=h
    s.render.filepath=str(out/(name+'.png'))
    bpy.ops.render.render(write_still=True)


render('rig',(0,0,2.33),(4,-23,8.4),14.5,3100,1410)
render('inlet',(-3.87,.1,4.05),(-5,-13,6),2.02,850,850)
render('cathode',(3.65,-.86,2.61),(5,-11,4),2.25,850,850)
