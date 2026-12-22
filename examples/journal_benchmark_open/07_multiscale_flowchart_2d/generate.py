"""Original vector interpretation of the changing protein corona, Miao et al. Fig. 1."""
from pathlib import Path
import sys
from math import sin, cos, pi, atan2
from random import Random
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from drawing import Plate, INK

rng = Random(45254)
p = Plate(__file__, 158, '10.1038/s41467-024-45254-7')
teal, red, gold, violet, blue = '#237F82','#C54F44','#E3A342','#655198','#5198C9'
ice, rose, gray = '#9FC6DA','#F5DED5','#535961'


def module(name,rect):
    a=p.svg(name,rect)
    a.gradient('head',['#FFFFFF',gold,INK],True)
    a.gradient('core',['#FFFFFF',ice],True)
    a.gradient('nucleus',['#FFFFFF',violet],True)
    a.gradient('corpuscle',[red,rose,red],True)
    return a


def ellipse(a,x,y,rx,ry,color,deg=0,**kw):
    a.add('ellipse',cx=x,cy=y,rx=rx,ry=ry,fill=color,transform=f'rotate({deg:.2f} {x:.3f} {y:.3f})',**kw)


def protein(a,x,y,r,c):
    angle=rng.random()*6
    for k in range(3):
        pts=[]
        for i in range(34):
            t=2*pi*i/33
            rad=r*(.7+.24*sin(3*t+k)+.13*cos(5*t+angle))
            pts.append((x+rad*cos(t+angle+k),y+rad*sin(t+angle+k)))
        a.line(pts,c,max(.11,r*.115),opacity=.93)


def antibody(a,x,y,t,r):
    def pt(u,v):
        return x+r*(u*cos(t)-v*sin(t)),y+r*(u*sin(t)+v*cos(t))
    for k in (-1,1):
        a.line([pt(.09*k,1),pt(.09*k,0),pt(.72*k,-.85)],INK,r*.18)
        a.line([pt(.38*k,-.08),pt(.93*k,-.73)],blue,r*.22)


def vesicle(a,x,y,r,ratio=1,corona=False):
    # Paired headgroups with branched tails and hydrated surface chains.
    n=int(5.6*r)
    a.dot(x,y,r,'url(#core)',stroke=teal,stroke_width=.22)
    a.dot(x,y,.84*r,'white',opacity=.66)
    for j in range(n):
        t=j*2*pi/n
        def uv(rad,cross=0):
            return x+r*(rad*cos(t)-cross*sin(t)),y+r*(rad*sin(t)+cross*cos(t))
        for k in (-1,1):
            a.line([uv(.985),uv(.895,.016*k),uv(.83,.013*k),uv(.78,.024*k)],gold,.135)
        for d in (1,.76):
            a.dot(*uv(d),r*.053,'url(#head)')
        if j%3==0:
            a.line([uv(1+.036*i,.026*sin(i*1.6+j)) for i in range(7)],teal,.185)
            a.dot(*uv(1.23,.026*sin(9.6+j)),.255,red if j%12<ratio*3 else teal)
    for i in range(9):
        t=i*2.4
        a.dot(x+.51*r*cos(t),y+.5*r*sin(t),r*.068,ice,opacity=.68)
    if corona:
        for i in range(8):
            t=2*pi*i/8+.15
            protein(a,x+1.34*r*cos(t),y+1.34*r*sin(t),r*.18,[red,violet][i%2])


def small(a,x,y,r):
    a.dot(x,y,r,'url(#head)',stroke=INK,stroke_width=.13)
    for j in range(11):
        t=j*2*pi/11
        a.line([(x+r*cos(t),y+r*sin(t)),(x+1.34*r*cos(t),y+1.34*r*sin(t))],teal,.18)


def cell(a,x,y,r,fill,border,phase):
    pts=[]
    for j in range(101):
        t=2*pi*j/100
        d=r*(1+.085*cos(5*t+phase)+.054*sin(8*t))
        pts.append((x+1.16*d*cos(t),y+.88*d*sin(t)))
    a.add('polygon',points=' '.join(f'{u:.3f},{v:.3f}' for u,v in pts),fill=fill,
          fill_opacity=.72,stroke=border,stroke_width=.26)
    ellipse(a,x+r*.23,y+.05*r,r*.45,r*.31,'url(#nucleus)',-25,opacity=.76)
    for i in range(11):
        t=i*2.4
        a.dot(x+.78*r*cos(t),y+.54*r*sin(t),r*.034,border,opacity=.58)


# Native partitions lie below the vector illustrations.
for name,x,y,w,h,fill in [('variants',3,3,37,133,'#F7F9FA'),('serum',43,3,137,43,'#FFFAF5'),
                           ('tissue',43,49,137,41,'#FFFFFF'),('tumor',43,93,137,43,'#F5FAFF')]:
    p.mark('box','bg_'+name,pos=[x,y],w=w,h=h,corner_radius_mm=1.6,fill=fill,fill_opacity=1,
           color='#C0C6CB',width_pt=.58,z_index=-1)
a=module('vesicles',(6,13,31,113))
for j,k in enumerate([4,2,1]):
    vesicle(a,15.5,16+j*36,10.4,k)
    p.text('variant'+str(k),21.5,46+j*36,'CP_{'+str(k)+'}-LVs',8.6,INK,True)
a.save()
p.text('title_variants',21.5,8,'Surface chemistry',8.9,INK,True)
p.text('ratio',21.5,128,'–NH_{2}  /  –OH',8.2,teal,True)
p.line('ratio_axis',6,21,6,113,teal,.76,True)
p.text('title_blood',47,8,'Blood and liver',9.6,INK,True,align='left')
p.text('effect_blood',176,8,'Reduced phagocytosis',8.6,teal,True,align='right')
a=module('blood',(46,11,131,34))
vesicle(a,21,16,10.3)
for x,y,t in [(4,10,-.8),(37,6,.4),(33,28,-.6),(46,18,.6)]:
    antibody(a,x,y,t,2.3)
for x,y in [(9,26),(31,4),(40,25),(8,4),(52,5)]:
    protein(a,x,y,1.6,teal)
cell(a,106,16,15.3,ice,teal,.4)
for x,y in [(88,17),(82,10),(80,24)]:
    small(a,x,y,1.55)
for x,y in [(99,11),(101,22)]:
    a.dot(x,y,2.8,'white',stroke=teal,stroke_width=.18)
    small(a,x,y,1.65)
a.save()
p.mark('elbow_callout','ig',target=dict(ref='blood',at=[46/131,18/34]),end=[100,22],
       text='IgG',side='right',dot=True,color=INK,font_size_pt=7.6)
p.text('adsorption',67,43.2,'Sparse protein corona',7.5,INK)
p.text('macrophage',153,42.8,'Macrophage',7.5,INK)
p.line('uptake',106,28,122,28,teal,1.1,True,dashed=True,bend_mm=-3)

a=module('circulation',(45,51,132,37))
# Winding capillary with a branching bed next to the tissue.
a.path_d('M4 26 C33 27 43 0 78 8 S111 15 131 4 L131 14 Q118 27 95 20 C47 4 46 37 4 35 Z',
         red,.35,rose)
a.path_d('M5 31 C32 32 49 5 77 12 S113 21 130 9',red,1.15,opacity=.36)
for i,(x,y,t) in enumerate([(12,30,-5),(24,28,-28),(39,20,-34),(55,13,-12),(69,11,16),
                           (82,14,15),(97,16,4),(108,17,-5),(125,12,-27)]):
    ellipse(a,x,y,2.4,1.1,'url(#corpuscle)',t)
for x,y in [(17,32),(31,24),(47,16),(63,11),(74,13),(87,16),(115,14),(103,22)]:
    small(a,x,y,1.08)
for row in range(2):
    for j in range(7):
        x=82+6.5*j+row*2
        y=25.3+row*6.7+.9*sin(j)
        cell(a,x,y,3.48,ice,blue,j)
for x,y in [(86,23),(91,26),(101,29),(112,25),(117,31)]:
    small(a,x,y,1.18)
a.path_d('M13 10 C9 3 22 0 31 3 Q40 4 43 8 Q41 13 29 12 C23 11 20 17 15 16 Q12 16 13 10 Z',
         INK,.23,red)
a.path_d('M31 3 Q30 7 27 12 M28 8 L20 7 M30 7 L36 9',rose,.54)
a.save()
p.text('liver',49,56,'Liver',7.7,INK,True,align='left')
p.text('title_route',110,54.5,'Extended circulation',9,INK,True)
p.text('interstitium',100,85,'Tumor tissue',7.8,INK,True)
p.line('flow',81,81,117,69,red,1.12,True,bend_mm=-5)
p.line('extravasation',141,69,146,77,teal,1.15,True,bend_mm=1.2,dashed=True)
p.line('selection',36.5,99,51,82,teal,.96,True,bend_mm=-6)
p.line('circulate',67,46,67,51,teal,.96,True,bidirectional=True)
p.line('enrich',146,87,146,97,teal,.98,True,dashed=True)

a=module('binding',(46,101,131,34))
vesicle(a,22,15.9,9.45,corona=True)
for i in range(7):
    protein(a,43+i%3*5,6+i*3.3,1.55,red if i%2 else violet)
# Receptor-rich bilayer with an endocytic pit and an internalized particle.
def boundary(u):
    return 11+.00072*(u-99)**2+9.5*pow(2.718,-((u-98)/8.7)**2)
def point(u,v):
    angle=atan2(boundary(u+.05)-boundary(u-.05),.1)
    return u-v*sin(angle),boundary(u)+v*cos(angle)
edge=[point(71+i*.66,1) for i in range(90)]
a.add('polygon',points=' '.join(f'{x:.3f},{y:.3f}' for x,y in edge+[(130,33),(71,33)]),fill=ice,opacity=.63)
for i in range(68):
    u=71.5+i*.86
    a.line([point(u,0),point(u+.15,.9),point(u-.18,1.45),point(u,2.1)],blue,.23)
    for v in (0,2.1):
        a.dot(*point(u,v),.36,teal)
for u in [75,84,92,102,110,123]:
    a.line([point(u,2.7),point(u,-.45),point(u-1.2,-2.1)],violet,.75)
    a.line([point(u,-.45),point(u+1.2,-2.1)],violet,.75)
    protein(a,*point(u,-3.25),1.18,red)
vesicle(a,97,9,4.55,corona=True)
a.dot(116,24,6,'white',stroke=teal,stroke_width=.23)
vesicle(a,116,24,3.24,corona=True)
a.save()
p.text('title_tumor',47,98,'Tumor interstitium',9.6,INK,True,align='left')
p.text('effect_tumor',176,98,'Cell uptake',8.6,teal,True,align='right')
p.text('corona',68,133,'Protein-rich corona',7.5,INK)
p.mark('elbow_callout','receptor',target=dict(ref='binding',at=[84/131,12/34]),end=[124,105],
       side='left',text='Integrin',color=INK,dot=True,font_size_pt=7.7,halo=True)
p.line('bind',102,118,122,118,teal,1.16,True,bend_mm=-4)
p.line('endocytosis',146,112.6,156,124,teal,1.05,True,bend_mm=3.6,dashed=True)
p.text('cell',134,131,'Tumor cell',7.6,INK,True)
p.mark('legend','key',pos=[24,138],font_size_pt=7.9,entries=[
    dict(kind='circle',label='Lipid head',color=gold),dict(kind='circle',label='CD44',color=violet),
    dict(kind='circle',label='Osteopontin',color=red),dict(kind='line',label='Polymer',color=teal),
    dict(kind='dashed',label='Uptake',color=teal),dict(kind='arrow',label='Circulation',color=red)])
p.line('rule',4,148,179,148,'#BEC3C9',.58)
p.text('footer',91.5,153,'Schematic reproduction  •  Environment-dependent protein corona on nanovesicles  •  Molecular and tissue scales differ.',7.6,gray)
p.save()

