"""Conceptual comparison of polysulfide retention in Li–S interlayers."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from drawing import Plate, INK, MUTED, RULE

p=Plate(__file__,126,'10.1038/s41467-022-31943-8')
blue,red,green='#195C9D','#B04422','#19775A'
for i,(key,title,outcome,detail) in enumerate([
    ('conductive','Conductive layer','Polysulfide shuttle','Weak binding  /  Li corrosion'),
    ('polar','Polar layer','Polysulfide retention','Strong binding  /  Redox inactive'),
    ('redox','S-containing polar layer','Interfacial conversion','Strong binding  /  Extra active S')]):
    x=3.5+i*59
    p.text('panel_'+key,x+2,5,'abc'[i],12,INK,True)
    p.text('title_'+key,x+6,5,title,9.3,INK,True,align='left')
    p.line('rule'+str(i),x,9,x+57,9,RULE,.65)
    p.image(key,(x,11,57,78.85),key+'.png')
    p.text('result'+str(i),x+28.5,94,outcome,9.1,[red,blue,green][i],True)
    p.text('description'+str(i),x+28.5,99.5,detail,7.65,INK)
    p.mark('arrow','lithium'+str(i),**{'from':dict(ref=key,at=[.81,.72]),'to':dict(ref=key,at=[.83,.326])},
           bend_mm=-6,color=blue,dashed=True,width_pt=1.18)
    p.text('ion'+str(i),x+51.4,58.6,'Li^{+}',8.1,blue,True,halo=True)
    if i:
        p.line('retention'+str(i),x+6,35,x+14,43,red,1.3,True,bend_mm=4)
        p.line('bound'+str(i),x+9,44,x+16,44,red,1.25)
    if i<2:
        p.line('separator'+str(i),x+58,12,x+58,102,RULE,.5,dashed=True)

p.mark('elbow_callout','cathode',target=dict(ref='conductive',at=[.42,.223]),end=[25,13.6],side='left',
       text='S cathode',dot=True,color=INK,width_pt=.85,font_size_pt=8.1,halo=True)
p.mark('elbow_callout','separator_label',target=dict(ref='polar',at=[.31,.56]),end=[80,62.5],side='left',
       text='Separator',color=INK,dot=True,width_pt=.85,font_size_pt=7.5,halo=True)
p.mark('elbow_callout','anode',target=dict(ref='redox',at=[.61,.823]),end=[157,87.8],side='right',
       text='Li metal',dot=True,color=INK,width_pt=.82,font_size_pt=8,halo=True)
p.line('leak',16,38,16,72,red,1.6,True,bend_mm=8,dashed=True)
p.line('return',24,70,23,37,red,1.2,True,bend_mm=-6)
p.mark('elbow_callout','trapped',target=dict(ref='polar',at=[.655,.39]),end=[103,14],side='right',
       text='Li_{2}S_{n}',color=red,dot=True,font_size_pt=8,halo=True,bold=True)
p.line('conversion',142,35,152,41,green,1.4,True,bend_mm=-3)
p.mark('elbow_callout','conversion_label',target=dict(ref='redox',at=[.32,.31]),end=[137,13.8],
       text='Li_{2}S_{n}',side='left',color=red,dot=True,font_size_pt=8.1,halo=True,bold=True)
p.mark('elbow_callout','deposit',target=dict(ref='redox',at=[.63,.413]),end=[162,13.8],
       text='Li_{2}S',side='right',color=green,dot=True,font_size_pt=8.2,halo=True,bold=True)
p.line('divider',4,104,179,104,RULE,.68)
p.mark('legend','species',pos=[20,106],font_size_pt=8.15,entries=[
    dict(kind='circle',label='Li^{+}',color=blue),dict(kind='circle',label='Li_{2}S_{n}  (3 ≤ n ≤ 8)',color=red),
    dict(kind='circle',label='Li_{2}S_{2} / Li_{2}S',color=green),dict(kind='circle',label='Carbon',color=INK),
    dict(kind='dashed',label='Ion transport',color=blue),dict(kind='arrow',label='Conversion',color=green)])
p.text('reaction',91.5,116,'Sulfur reduction     S_{8}   →   Li_{2}S_{n}   →   Li_{2}S_{2}   →   Li_{2}S',9,INK,True)
p.text('note',91.5,122.4,'Schematic reproduction  •  Exploded Li–S cells  •  Particle counts, layer thicknesses and separations are illustrative.',7.4,MUTED)
p.save()

