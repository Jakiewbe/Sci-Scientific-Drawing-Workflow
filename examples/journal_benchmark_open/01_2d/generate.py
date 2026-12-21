"""Ren et al. Fig. 1 layout study. Synthetic signals and pictograms only."""
from pathlib import Path
import sys
from math import sin,cos,pi,exp,hypot
from random import Random
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from drawing import Plate,INK,MUTED,RULE

p=Plate(__file__,158,'10.1038/s41467-023-43004-9')
rng=Random(43004)
blue='#45669D'
light='#91ADD8'
ochre='#B47813'
red='#B73F57'
teal='#197868'
gray='#92969C'
a=p.svg('collection',(0,0,52,150))
def helix(a,x,y,u,v,turns,amp=1.1):
    dx,dy=u-x,v-y
    length=hypot(dx,dy)
    def point(t,side):
        r=side*amp*sin(2*pi*turns*t)
        return x+t*dx-r*dy/length, y+t*dy+r*dx/length
    for i in range(turns*8):
        a.line([point(i/(turns*8),s) for s in (-1,1)],light,.24)
    for s,c in zip([-1,1],[light,blue]):
        a.line([point(i/(turns*32),s) for i in range(turns*32+1)],c,.43)

def bead(a,x,y,c,r=2.4):
    for j in range(33):
        ang=j*2.4
        dist=r*(j/34)**.58
        a.dot(x+cos(ang)*dist,y+sin(ang)*dist,r*rng.uniform(.24,.42),c,stroke='#FFFFFF',stroke_width=.08)
    for j in range(8):
        a.dot(x+rng.uniform(-.6,.35)*r,y+rng.uniform(-.7,.28)*r,r*.13,'#FFFFFF',opacity=.42)

def virus(x,y,r):
    a.dot(x,y,r,'#F9FAFC',stroke=blue,stroke_width=.34)
    for j in range(14):
        angle=j*pi/7
        X,Y=cos(angle),sin(angle)
        a.line([(x+X*r,y+Y*r),(x+X*(r+1.3),y+Y*(r+1.3))],red,.3)
        a.dot(x+X*(r+1.3),y+Y*(r+1.3),.5,ochre)
        a.dot(x+X*r*.78,y+Y*r*.78,.27,red)
    a.line([(x+.52*r*cos(i*.21),y+.42*r*sin(i*.33)) for i in range(62)],blue,.24)

# Profile and specimen icons.
a.path_d('M 29 23 L 29 20 Q 24 21 24 18 L 23 16 L 21 15 L 24 11 C 24 3 38 2 39 11 C 40 16 35 17 35 23',INK,.35,'#F4F5F6')
a.path_d('M 24 9 Q 24 3 33 4 Q 43 6 38 16 L 35 19 Q 33 15 32 13 L 30 14 L 30 10 Q 27 12 24 9 Z',INK,.3,MUTED)
for j in range(7):
    a.line([(27+j*.84+t*3.2,5.5+t*(3+j)+.53*sin(8*t+j)) for t in [i/24 for i in range(25)]],light,.16)
a.line([(25,12),(26,12)],INK,.34)
a.line([(24,16),(26,16)],INK,.26)
for i,y in enumerate([10,18]):
    a.line([(9,y),(22,14+i*2)],gray,.28)
    a.line([(8,y),(11,y+(1 if i==0 else -.5))],red,1)
tube=a.gradient('glass',['#FFFFFF','#DDE1E5','#FFFFFF'])
a.path_d('M 8 42 L 13 42 L 13 62 Q 10.5 66 8 62 Z',gray,.3,tube)
a.add('rect',x=7.4,y=39,width=6.2,height=4,rx=.6,fill=red)
a.add('rect',x=8.6,y=54,width=3.8,height=8,rx=1.5,fill=light)
a.add('polygon',points='12,59 24,42 34,63',fill=light,opacity=.16)
for args in [(27,47,3.7),(37,53,4.8),(27,57,2.1)]:
    virus(*args)
p.text('a',6,6,'a',13,INK,True)
p.text('sample',26,27,'Sample collection\nSwab or saliva',8.5,INK,True,line_spacing=1.35)
p.line('collect',18,34.5,12,38,INK,.9,True,bend_mm=-1)
p.ring('zoom',32,52,13.6,MUTED)
p.text('sample_name',28,69,'SARS-CoV-2',8.6,red,True)
p.line('release',31,72,28,78,INK,1,True,bend_mm=1)
p.text('carrier',27,81,'Encoded dsDNA',9,INK,True)
p.text('n_label',10,89,'N protein',7.8,red)
p.text('s_label',42,89,'S protein',7.8,ochre)
helix(a,6,94,24,110,6,.84)
helix(a,43,96,30,114,6,.84)
bead(a,14,99,red,1.85)
bead(a,43,94,ochre,2.1)
p.line('entry_n',20,108,26,115,ochre,1.25,True,bend_mm=-1)
p.line('entry_s',35,111,31,116,ochre,1.25,True,bend_mm=1)
p.text('rna',42,106,'RNA',8,teal,True)
a.line([(39+i*.23,110+sin(i*.58)) for i in range(34)],teal,.55)
glass=a.gradient('pore',['#A8BACC','#FFFFFF','#EFF2F5','#A8BACC'])
a.path_d('M 4 139 Q 7 127 24 117 L 35 122 Q 34 139 23 149',MUTED,.35,glass)
a.add('ellipse',cx=29.5,cy=119.7,rx=6.4,ry=2.55,transform='rotate(24 29.5 119.7)',fill=light,stroke=MUTED,stroke_width=.38)
helix(a,30,114,18,136,6,.72)
bead(a,28,119,teal,1.35)
a.line([(8,145),(15,134)],INK,1.12)
p.text('voltage',6,147,'V',9,INK,True)
p.text('pore',41.5,142,'Nanopore',8.25,INK,True)
p.line('pore_tip',42,139,34,123,MUTED,.7,dashed=True)
p.line('divide',52,4,52,149,RULE,.75,dashed=True)
a.save()

# Right column is drawn in local coordinates and placed 53 mm from the left.
a=p.svg('signals',(53,0,129,151))
p.line('split_bc',56,45,178,45)
p.line('split_cd',56,87,178,87)
def signal(x,y,w,c,peaks):
    pts=[]
    for i in range(420):
        t=i/419
        h=5.8*(.5+.5*min(1,max(-1,min(t-.12,.88-t)*80)))
        extra=sum(6.7*exp(-((t-pk)/.014)**2) for pk in peaks)
        pts.append((x+w*t,y-h-extra+rng.gauss(0,.39)))
    a.line(pts,c,.235)
    for pk in peaks:
        a.line([pts[j] for j in range(round(pk*419)-10,round(pk*419)+11)],accent,.33)

for j,(tag,name,accent,offset) in enumerate([('b','Spike protein',ochre,1),('c','Nucleocapsid protein',red,.5)]):
    y=j*42
    p.text(tag,57,6+y,tag,13,INK,True)
    p.text(tag+'_title',63,6.4+y,name,9.8,INK,True,align='left')
    p.text(tag+'_free',111,6.6+y,'Unbound',8,MUTED,True)
    p.text(tag+'_bound',154,6.6+y,'Bound',8,accent,True)
    p.line('transition'+tag,111,20+y,126,20+y,INK,1,True)
    for i,x in enumerate((10,77)):
        helix(a,x,20+y,x+40,20+y,10)
        sx=x+40*offset
        if offset==1:
            a.line([(sx,20+y),(sx+2.4,20+y)],accent,.48)
            sx+=3.3
            a.dot(sx,20+y,1.15,'#FFFFFF',stroke=accent,stroke_width=.55)
            ty=20+y
        else:
            a.line([(sx-.52,20+y),(sx-.52,16+y),(sx+.52,16+y),(sx+.52,20+y)],accent,.36)
            a.dot(sx,15.4+y,1.1,'#FFFFFF',stroke=accent,stroke_width=.49)
            ty=15.4+y
        if i:
            bead(a,sx+(.4 if j else 2.4),ty-2.3,accent,2.45)
        else:
            bead(a,sx-10,ty-(3.7 if j else 6.2),accent,2.05)
            p.line('capture'+tag,53+sx-7,ty-(3.7 if j else 6.1),53+sx-1.2,ty-1.8,accent,.85,True,bend_mm=-2.8,dashed=True)
        signal(x+1,40+y,39,blue,([.854 if not j else .50] if i else []))
    p.text('peak'+tag,151,25.8+y,'End peak' if not j else 'Central peak',7.5,accent,True)
    p.text('aptamer'+tag,77,26.2+y,'S aptamer' if not j else 'N aptamer',7.5,accent)
    p.line('locator'+tag,86,25+y,105 if not j else 83,21.6+y,accent,.55,dashed=True)

p.text('d',57,92,'d',13,INK,True)
p.text('genome',63,92.5,'RNA fragments',9.8,INK,True,align='left')
p.text('marker',153,92.5,'Streptavidin markers',8,teal,True)
p.text('start',58,102,'5′',8)
p.text('end',177,102,'3′',8)
a.line([(9,102),(120,102)],MUTED,.35)
for i,(x,w,name) in enumerate([(10,35,'ORF1a'),(46,30,'ORF1b'),(77,16,'S'),(94,8,'E'),(103,15,'N')]):
    a.add('rect',x=x,y=100.4,width=w,height=3.2,fill=teal if i%2==0 else '#8EAC9D')
    p.text('gene'+str(i),53+x+w/2,97.5,name,7.5)
for i,x in enumerate([58,84,110]):
    a.add('rect',x=x,y=100,width=1.2,height=4,fill=ochre)
    p.line('fragment'+str(i),53+x+.6,105,53+x+.6,109,teal,.65,True,dashed=True)
p.text('carrier2',84,112.6,'9.1 kbp dsDNA probe',8,INK,True)
p.text('sites',150,112.6,'Three binding sites',8,teal,True)
p.line('rna_capture',111,123,126,123,INK,1,True,bidirectional=True)
accent=teal
for i,x in enumerate((10,77)):
    helix(a,x,124,x+40,124,10,.94)
    for t in (.26,.50,.74):
        sx=x+40*t
        a.line([(sx,124),(sx+2.1,119.3)],teal,.5)
        if i:
            a.line([(sx+1,124),(sx+3.1,119.3)],ochre,.5)
            bead(a,sx+3.4,118,teal,1.64)
    signal(x+1,146,39,MUTED,([.26,.50,.74] if i else []))
p.mark('box','axes_box',pos=[109,130],w=18,h=18,color=RULE,corner_radius_mm=1.8,
       width_pt=.55,fill='#EFF4F8',fill_opacity=.66)
p.line('current_axis',112,142,112,134,INK,.65,True)
p.line('time_axis',112,142,124,142,INK,.65,True)
p.text('current',119,134,'I_{ion}',8.5)
p.text('time',118,145,'Time',7.5)
p.text('note',91.5,153.5,'Schematic   •   All current traces and molecular illustrations are synthetic. No patient data.',8,MUTED,
       bg_color='#EEF3F7',bg_opacity=.74,corner_radius_mm=1.5,pad_mm=.8)
a.save()
p.save()
