"""Original multi-material photonic unit cell and illustrative dispersion, Pan et al. Fig. 1."""
import sys
from pathlib import Path
from itertools import product
import numpy as np
import trimesh
from trimesh.visual.material import PBRMaterial
from matplotlib.patches import Rectangle
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from drawing import Plate,INK,MUTED,RULE
from plots import panel,save,dots

p=Plate(__file__,158,'10.1038/s41467-023-42457-2')
p.flow['style']='realistic_3d'
colors=['#BA553D','#338577','#D49A1E','#394956']
scene=trimesh.Scene()


def beam(a,b,r,material,wire=False):
    a,b=np.array(a),np.array(b)
    if wire:
        mesh=trimesh.creation.cylinder(radius=r,segment=[a,b],sections=12)
    else:
        mesh=trimesh.creation.box(extents=(r,r,np.linalg.norm(b-a)))
        mesh.apply_transform(trimesh.geometry.align_vectors([0,0,1],b-a))
        mesh.apply_translation((a+b)/2)
    rgba=bytes.fromhex(colors[material][1:]+'FF')
    mesh.visual=trimesh.visual.TextureVisuals(material=PBRMaterial(name='alloy'+str(material),
        baseColorFactor=list(rgba),metallicFactor=.46,roughnessFactor=.31))
    scene.add_geometry(mesh)


for dim in range(3):
    for a,b in product([-1,1],repeat=2):
        beam(np.roll([-1,a,b],dim),np.roll([1,a,b],dim),.012,3,True)
for i in range(4):
    angle=i*np.pi/2
    R=np.array([[np.cos(angle),-np.sin(angle),0],[np.sin(angle),np.cos(angle),0],[0,0,1]])
    for z in (-.48,.48):
        beam(R@[-.73,-.65,z-.22],R@[.58,-.65,z+.22],.24,0)
        beam(R@[.68,-.55,z+.24],R@[.68,.51,z-.19],.171,1)
    beam(R@[.65,-.67,-.69],R@[.65,-.67,.69],.13,2)
scene.export(p.folder/'cell.glb')
p.layer('cell',(3,9,48,48),dict(model='mesh',mesh_file='cell.glb',source=p.title,
         preserve_materials=True,azimuth=33,elevation=27,zoom=1.03))
p.mark('elbow_callout','rod',target=dict(ref='cell',at=[.48,.31]),end=[21,12],side='left',
       dot=True,text='PEC',color=INK,halo=True,font_size_pt=8,width_pt=.8)
for tag,x,y,title in [('a',6,5,'Unit cell'),('b',54,5,'Brillouin zone'),('c',97,5,'Band structure (GHz)'),
        ('d',6,63,'Weyl point'),('e',52,63,'Dirac point'),('f',98,63,'Projected phases'),
        ('g',6,108,'Dispersion along the projected path')]:
    p.text('panel_'+tag,x,y,tag,12,INK,True)
    p.text('title_'+tag,x+5,y,title,9,INK,True,align='left')
a=p.svg('zone',(51,10,40,45))
points={(x,y,z):(4+21*x+10*y,14+4*x-10*y+23*z) for x,y,z in product([0,1],repeat=3)}
for k,xy in points.items():
    for j in range(3):
        if k[j]==0:
            v=list(k)
            v[j]=1
            a.line([xy,points[tuple(v)]],MUTED,.32,**({'stroke_dasharray':'1 1'} if k[1] and j!=1 else {}))
    a.dot(*xy,1.05,colors[0])
a.line([(19.5,22.5),(19.5,11),(30,13),(30,24.5),(19.5,22.5)],colors[1],.38)
for y in (11,22.5):
    a.dot(19.5,y,1.1,colors[2])
a.save()
for i,(x,y,t) in enumerate([(69,36,'Γ'),(68,18,'Z'),(87,21,'U'),(83,36,'X'),(57,50,'R')]):
    p.text('zone'+str(i),x,y,t,8)
fig,ax=panel(p,'bands',(96,10,82,45))


def bands(ax,x0,y0,w,h,phase,main=False):
    x=np.linspace(0,1,280)
    for i in range(7 if main else 5):
        a=x0+i*w/(6 if main else 4)
        ax.plot([a,a],[y0,y0+h],color='#A9ACB0',lw=.5,ls='--')
    ax.add_patch(Rectangle((x0,y0),w,h,fc='none',ec=INK,lw=.65))
    mid=.52+.105*np.sin(2*np.pi*x+phase)-.048*np.sin(6*np.pi*x)
    gap=.235*np.abs(np.sin((x-.42)*np.pi*2+phase))
    for j,y in enumerate([mid-gap,mid+gap,.16+.12*np.cos(4*np.pi*x+phase),.82+.11*np.sin(3*np.pi*x-phase)]):
        ax.plot(x0+x*w,y0+h*y,color=INK,lw=.93)
    t=np.linspace(0,1,5)
    dots(ax,x0+w*t,y0+h*np.interp(t,x,mid-gap),.66,[colors[0],colors[0],colors[2],colors[0],colors[0]])


bands(ax,5,1,75,37,.34,True)
save(p,'bands',fig)
for i,num in enumerate((14,12,10,8)):
    p.text('freq'+str(i),98,11+i*37/3,str(num),7.5)
for i,t in enumerate('RSΓZXΓY'):
    p.text('sym'+str(i),101+12.5*i,51.5,t,7.8)
# Exact line and quadratic sections, shaded by continuous vector gradients.
surface = p.svg('cones', (4, 67, 89, 35))
cool = surface.gradient('upper', ['#224F72', '#66BFC4', '#35808F', '#15234B'])
inside = surface.gradient('rim', ['#35808F', '#15234B', '#224F72'])
warm = surface.gradient('lower', ['#9E3A43', '#EF9C6A', '#BA553D', '#702338'])
for k, x in enumerate((22, 67)):
    surface.line([(x-19, 17.5), (x+19, 17.5)], '#808080', .18, stroke_dasharray='1 .8')
    for sign, fill in ((-1, cool), (1, warm)):
        y = 17.5+sign*12
        edge = (f'Q{x} {35-y} {x+19} {y}' if k else f'L{x} 17.5 L{x+19} {y}')
        surface.path_d(f'M{x-19} {y} {edge} A19 3.8 0 0 1 {x-19} {y} Z', 'none', 0, fill)
    surface.add('ellipse', cx=x, cy=5.5, rx=19, ry=3.8, fill=inside)
    surface.dot(x, 17.5, .97, colors[2 if not k else 0], stroke='#FFFFFF', stroke_width=.18)
surface.save()
fig,ax=panel(p,'invariants',(96,69,82,32))
for i in range(2):
    x=i*43+.5
    for y,h,col in [(0,8,'#F9EBC2'),(8,16,'#C9ECE5'),(24,8,'#F9EBC2')]:
        ax.add_patch(Rectangle((x,y),38,h,facecolor=col,edgecolor='#909090',lw=.38))
    for y,a,b in [(0,1,8),(8,19,24),(24,1,32)]:
        ax.plot([x+a,x+a],[y,b],color='#2060A1',lw=1.5)
    for j,txt in enumerate(['Chern','Real Chern','Chern']):
        p.text(f'inv{i}_{j}',115.5+i*43,[73,85,97][j],txt,7.7,INK,True,halo=True)
save(p,'invariants',fig)
p.mark('legend','points',pos=[112,104],font_size_pt=8,entries=[
    dict(kind='circle',label='Weyl',color=colors[2]),dict(kind='circle',label='Dirac',color=colors[0])])
fig,ax=panel(p,'slices',(5,116,173,31))
for i,phase in enumerate([0,.5,.75,1]):
    bands(ax,1+44*i,1,39,25,phase*1.55)
    p.text('slice'+str(i),25.5+44*i,113.8,'k_{z} = '+['0','0.5π/a','0.75π/a','π/a'][i],7.7)
    for j,t in enumerate('ΓYSXΓ'):
        p.text(f'path{i}_{j}',6+44*i+9.75*j,145.8,t,7.3)
save(p,'slices',fig)
p.line('progress',7,150,176,150,MUTED,.8,True)
p.text('note',91.5,154.5,'Schematic reproduction   •   Synthetic bands and phase regions. No eigenmode calculation.',8,MUTED)
p.save()
