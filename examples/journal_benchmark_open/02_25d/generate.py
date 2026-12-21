"""Original axonometric projection and schematic plots for Noh et al., Fig. 1."""
import sys
from pathlib import Path
from math import pi, cos, sin, exp, sqrt
from PIL import Image, ImageDraw
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from drawing import Plate, INK, RULE, MUTED

p=Plate(__file__,150,'10.1126/sciadv.adr1531')
violet='#632A86'
gold='#E79614'
amber='#A45004'
blue='#32689A'
rose='#DD8490'
pale='#E5EDF6'
a=p.svg('interface',(0,0,113,144))
k=a.gradient('potassium',['#FFFFFF','#AD78CC',violet,'#141518'],True)
na=a.gradient('sodium',['#FFFFFF','#FFDA65',gold,'#743706'],True)
syn=a.gradient('synapse',['#F9FAFB','#E5EDF6'])
a.path_d('M 5 16 C 29 18 31 16 39 10 C 51 1 54 14 53 22 C 52 36 49 39 40 33 C 32 27 25 25 5 26',MUTED,.5,syn)
a.path_d('M 108 14 C 85 16 83 12 75 9 C 57 1 57 8 59 18 C 61 26 53 37 66 37 C 83 36 74 22 108 23',MUTED,.5,pale)
for i in range(6):
    y=12+i*3.95
    for x in (52.4-.11*abs(y-20),59.4-.12*abs(y-21)):
        a.add('rect',x=x-1.25,y=y-1.05,width=2.5,height=2.1,rx=.46,fill=INK)
        a.line([(x-1.4,y),(x+1.4,y)],'#FFFFFF',.55)
    a.dot(55.6,y,.84,na if i%2==0 else k)
for i,(x,y) in enumerate([(47,14),(48,23),(45,27),(63,12),(66,18),(64,26)]):
    a.dot(x,y,1.05,k if i%2 else na)
p.text('A',6,6,'A',12,INK,True)
p.text('synapse',30,6,'Electrical synapse',10,INK,True)
p.text('pre',23,21,'Presynaptic neuron',8)
p.text('post',89,18.5,'Postsynaptic neuron',8)
p.line('gap_current',48,19,65,16,violet,1,True,bidirectional=True)
p.line('channel_line',34,36,51,29,MUTED)
p.text('channels',24,37,'Ion channels',8)
p.text('junction',56,40.7,'Gap junction',8)
p.line('junction_line',56,38.4,56,33,MUTED)
p.text('ionflow',89,31,'Ion transport',8)
p.line('ion_line',79,30,66,20,MUTED)
p.line('sep',5,45,108,45)
p.line('columns',113,5,113,140)
p.text('B',6,51,'B',12,INK,True)
p.text('material',53,50,'Monolayer hBN',10,INK,True)
p.text('pre_site',22,60,'Presynaptic site',8.5)
p.text('post_site',93,60,'Postsynaptic site',8.5)

# Honeycomb topology with two alternating atom species; deduplicate shared edges.
def lattice(n,m,r,project,atoms=True):
    pts={}
    edges=set()
    for i in range(n):
        for j in range(m):
            ring=[]
            for h in range(6):
                x=r*(i*1.5+cos(h*pi/3))
                y=r*(sqrt(3)*(j+.5*(i%2))+sin(h*pi/3))
                key=(round(x,4),round(y,4))
                pts[key]=h%2
                ring.append(key)
            for v,w in zip(ring,ring[1:]+ring[:1]):
                edges.add(tuple(sorted((v,w))))
    for v,w in sorted(edges):
        a.line([project(*v),project(*w)],'#8896A4',.19 if atoms else .13)
    if atoms:
        for xy,typ in pts.items():
            a.dot(*project(*xy),.31,blue if typ else rose)

def project(x,y):
    return 43+.645*x,56+.43*x+y*(1-.006*x)
lattice(14,12,2.15,project)
for i,(x,y) in enumerate([(2,8),(9,16),(22,12),(34,9),(6,32),(19,29),(35,26),(13,40)]):
    X,Y=project(x,y)
    a.dot(X+.27,Y+.4,2.03,'#414141',opacity=.19)
    a.dot(X,Y,2.05-.012*x,na)
for i,(x,y,X,Y) in enumerate([(32,68,73,73),(35,73,82,66),(30,78,74,80)]):
    a.dot(x,y,1.53,k,opacity=.37)
    a.dot(X,Y,1.7,k)
    p.line('flux'+str(i),x+1.9,y,X-2.4,Y,violet,.85,True,bend_mm=(5,-3,-9)[i],dashed=i==2)
a.dot(82,75,1.7,na)
p.line('escape',63,88,81,77.6,amber,1.1,True,bend_mm=9)
p.text('K',89,67,'K^{+}',10,violet,True,halo=True)
p.text('Na',90,75,'Na^{+}',10,amber,True,halo=True)
p.text('voltage',21,85,'Voltage spikes',8.6,'#AF3C3C',True)
p.text('current',92,85,'Ion current',8.6,INK,True)
for i,x in enumerate((7,78)):
    p.line('timeaxis'+str(i),x,99,x+29,99,INK,.7,True)
    p.text('time'+str(i),x+14.5,102.6,'Time',7.5)
    for j in range(4):
        X=x+2+j*6.7
        if i==0:
            a.line([(X,99),(X,89),(X+1.6,89),(X+1.6,99)],'#AF3C3C',.45)
        else:
            a.line([(X+t/10,99-(2.6+j*2.7)*exp(-((t-29)/8)**2)) for t in range(60)],INK,.42)
p.line('growth',81,94,102,87,blue,.9,True,bend_mm=1)
p.ring('pore',46.9,87.5,4.6,INK)
p.line('zoom_link',46.9,92.1,51,107.2,INK,.75,dashed=True)

# Separate high-resolution, face-on view of the schematic vacancy.
S=1000
im=Image.new('RGB',(S,S),'#F3F7FC')
d=ImageDraw.Draw(im)
def disc(x,y,r,col):
    d.ellipse((x-r,y-r,x+r,y+r),fill=col)
def site(i):
    t=(i+.5)*pi/6
    return (500+310*cos(t),500+310*sin(t))
for i in range(12):
    x,y=site(i)
    d.line([site(i),site(i+1)],'#75889D',24)
    if i%3!=1:
        d.line([(x,y),(500+(x-500)*1.65,500+(y-500)*1.65)],'#75889D',20)
for i in range(12):
    x,y=site(i)
    disc(x,y,46,blue if i%2 else rose)
    disc(x-10,y-14,15,'#FFFFFF')
for i in range(201):
    t=i/200
    col=tuple(round(a+(b-a)*t) for a,b in zip((179,93,5),(255,234,138)))
    disc(500-62*t,500-76*t,196*(1-t),col)
im.resize((850,850),Image.Resampling.LANCZOS).save(p.folder/'pore.png')
p.image('zoom',(34,107,35,35),'pore.png',10,clip='circle',border_color=blue,border_width_pt=1)
p.text('sodium',51.5,124.5,'Na^{+}',9,INK,True)
p.line('dimension',44.5,111.9,58.5,111.9,INK,.7,True,bidirectional=True)
p.text('size',21,114,'5.12 Å',8.5,INK,True)
p.line('size_line',27,114,43,112,MUTED)
p.text('defect',19,129,'B_{3}N vacancy',8.2)
p.line('defect_line',29,129,41,126,MUTED)
for i,(label,clr,Y,end) in enumerate([('Trapped Na^{+}',amber,115,(55,119)),('Nitrogen',blue,126,(62,121.7)),('Boron','#9D4056',136,(62,127.3))]):
    p.text('key'+str(i),91,Y,label,8.7,clr,True)
    p.line('keyline'+str(i),80,Y,*end,clr,.7)
a.save()

# Both numerical panels are analytic sketches, not digitized or fitted samples.
b=p.svg('profiles',(115,0,67,142),1)
p.text('C',119,6,'C',12,INK,True)
p.text('energy',148,6,'Energy barrier (k_{B}T)',9.4,INK,True)
for i,tick in enumerate((-3,0,3,6)):
    y=37-tick*3.8
    b.line([(13,y),(62,y)],'#DDDDDD',.18)
    p.text('e'+str(i),124,y,str(tick),7.5)
b.line([(13,11),(13,51),(62,51)],INK,.32)
b.line([(37.5,11),(37.5,51)],RULE,.23,stroke_dasharray='1 1')
for i,v in enumerate(['−1','−0.5','0','0.5','1']):
    p.text('z'+str(i),128+i*12.25,54.4,v,7.5)
p.text('axis_z',152.5,59.2,'z (nm)',8.2)
for i,(c,label) in enumerate([(violet,'K^{+}'),(gold,'Na^{+}')]):
    def barrier(z):
        if i:
            return 5.9*exp(-((abs(z)-.24)/.205)**2)-4.8*exp(-(z/.15)**2)
        return 4.45*exp(-((abs(z)-.31)/.145)**2)-1.5*exp(-((abs(z)-.13)/.09)**2)+1.9*exp(-(z/.065)**2)
    b.line([(13+j*49/300,37-3.8*barrier((j-150)/150)) for j in range(301)],c,.59,
           **({'stroke_dasharray':'1.5 .65'} if i else {}))
    p.line('legend'+str(i),163,13.8+5*i,168,13.8+5*i,c,1.55,dashed=bool(i))
    p.text('ion'+str(i),173.3,13.8+5*i,label,7.8)
p.line('split',118,64,178,64)
p.text('D',119,70,'D',12,INK,True)
p.text('cond',150,70,'Conductance (nS)',9.4,INK,True)
a=b
for i in range(2):
    x=12+i*30
    lattice(10,6,1.24,lambda u,v:(x+u,76+v),False)
    if i==0:
        for row in range(3):
            for col in range(4):
                b.dot(x+1+col*5.2,77+row*4.35,.96,'url(#state)')
    p.text('weight'+str(i),115+x+8,92,'w = '+str(i),8.1)
b.gradient('state',['#FFFFFF','#FFDA65',gold,'#743706'],True)
b.line([(13,99),(13,129),(62,129)],INK,.33)
for i in range(3):
    y=129-i*14
    p.text('g'+str(i),124,y,str(i),7.5)
    p.text('w'+str(i),128+i*24.5,132.5,['0','0.5','1'][i],7.5)
    b.line([(13,y),(62,y)],'#CCCCCC',.18)
b.line([(13,129),(62,101)],INK,.48)
for i,diff in enumerate([0,.45,-.65,.37,-.12,.66,-.6,.2]):
    x=13+i*7
    y=129-i*4+diff
    b.dot(x,y,.89,INK)
    b.line([(x,y-1.5),(x,y+1.5)],INK,.26)
p.text('law',165,121,'G = wG_{0}',9.5,INK,True)
p.text('axis_w',152,138,'Weight, w',8.2)
b.save()
p.text('note',91.5,146,'Schematic   •   Ion trajectories, pulse traces, energy profiles and conductance points are illustrative.',8,MUTED)
p.save()
