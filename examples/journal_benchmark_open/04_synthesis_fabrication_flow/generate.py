"""Clockwise photopolymerization, template extraction and guest exchange."""
from pathlib import Path
from math import sin, cos, pi
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from drawing import Plate, INK, MUTED, RULE

p = Plate(__file__, 138, '10.1038/s41467-023-41884-5')
blue, red = '#166785', '#AC462B'
for i,x,y,title in [(1,6,6,'Precursor mixture'),(2,107,6,'UV photopolymerization'),
                    (3,107,75,'Template extraction'),(4,6,75,'Dye loading and emission')]:
    p.text('number'+str(i),x,y,'0'+str(i),11,red,True,align='left')
    p.text('title'+str(i),x+8,y,title,10,INK,True,align='left')

# Draw a two-component precursor plate with resin, rod-like mesogens and a twisted director.
a=p.svg('recipe',(5,13,68,44))
glass=a.gradient('glass',['#E4EDF0','#FFFFFF','#E4EDF0','#FFFFFF'])
amber=a.gradient('acrylate',['#B66B34','#FADE9C','#B66B34'])
lc=a.gradient('mesogen',['#166785','#8ED2D2','#166785'])
a.add('rect',x=.5,y=.5,width=67,height=43,rx=2,fill='#F5F8FA',stroke='#B9BFC5',stroke_width=.27)
for j,(x,fill) in enumerate([(12,amber),(34,lc)]):
    a.add('ellipse',cx=x,cy=31.8,rx=8.3,ry=1.25,fill='#D8DFE3')
    a.path_d(f'M{x-4} 8 V13 Q{x-7} 15 {x-7} 17 V29 Q{x-7} 33 {x} 32 Q{x+7} 32 {x+7} 29 V17 Q{x+7} 15 {x+4} 13 V8 Z','#495058',.26,glass)
    a.add('rect',x=x-6.45,y=19,width=12.9,height=12,rx=1.5,fill=fill,opacity=.8)
    a.add('ellipse',cx=x,cy=19,rx=6.45,ry=1.35,fill=fill,stroke='white',stroke_width=.23)
    a.add('rect',x=x-5.1,y=5,width=10.2,height=5.6,rx=.9,fill=INK)
    for t in range(13):
        a.line([(x-4.4+t*.72,5.7),(x-4.4+t*.72,10.1)],'white',.16,opacity=.62)
    a.line([(x-5.4,17.4),(x-5.4,29)],'white',.6)
    for k in range(4):
        a.line([(x+3,21+2*k),(x+5.7,21+2*k)],'white',.23)
    if j:
        for k in range(7):
            a.add('ellipse',cx=x-2.1+(k%3)*1.8,cy=22+k*1.12,rx=1.3,ry=.42,fill=blue,
                  transform=f'rotate({26*k} {x-2.1+(k%3)*1.8} {22+k*1.12})')
for i in range(14):
    t=i*pi/7
    a.add('ellipse',cx=55,cy=31-i*1.8,rx=7.1,ry=1.59,fill=lc,stroke=INK,stroke_width=.14,
          transform=f'rotate({27*sin(t)} 55 {31-i*1.8}) scale(1 1)')
a.save()
for i,(x,text) in enumerate([(17,'C6M'),(39,'HTG135200'),(60,'N*LC')]):
    p.text('bottle'+str(i),x,51,text,7.5,INK,True)
p.text('mix',39,61,'TMPTA + I-651   /   S5011 or R5011',8,MUTED)
p.line('expose',76,35,102,35,red,1.7,True)
p.text('uv',89,30,'365 nm',8.5,red,True)
p.text('process',89,40,'UV cure',8,INK)
for key,x,y,w in [('cured',104,11,74),('washed',105,80,73),('loaded',3,81,65)]:
    p.image(key,(x,y,w,w*1000/1560),key+'.png')
p.text('cured_name',139,59,'N*LC polymer film',8.5,INK,True)
p.mark('elbow_callout','director',target=dict(ref='cured',at=[.64,.28]),end=[157,15.5],
       text='N*LC',color=blue,side='right',dot=True,font_size_pt=8,width_pt=.84,halo=True)
p.line('wash',140,63,140,71,red,1.45,True)
p.text('solvent',146,66.7,'Hexane  C_{6}H_{14}',8.2,red,True,align='left')
p.mark('elbow_callout','cavity',target=dict(ref='washed',at=[.65,.28]),end=[156,84],
       text='Pore',color=INK,side='right',dot=True,font_size_pt=8,halo=True)
p.text('porous_name',141,128,'Chiral porous film  /  SPC',8.5,INK,True)
p.image('pore',(69,88,29,29),'pore.png',10,clip='circle',border_color=blue,border_width_pt=.9)
p.mark('zoom_connector','detail',from_box=dict(ref='loaded',uv=[.522,.355,.632,.527]),to_ref='pore',
       color=INK,box_color=red,dashed=True,width_pt=.7)
p.text('pore_name',83.5,121,'Guest dye',7.8,blue,True)
p.mark('legend','guests',pos=[7,123.5],font_size_pt=7.6,entries=[
    dict(kind='circle',label='Perylene',color=red),dict(kind='circle',label='TPE',color='#26905A'),
    dict(kind='circle',label='DPA',color='#283890')])
p.line('load',117,81.5,71,81.5,red,1.12,True,bend_mm=3,bidirectional=True)
p.text('exchange',84,76,'Dye exchange',7.7,red,True)
p.line('footer',5,131.5,178,131.5,RULE,.55)
p.text('credit',91.5,135,'Schematic reproduction  •  Circularly polarized luminescence in chiral films  •  Illustrative pore geometry',7.5,MUTED)
p.save()

