"""Bilingual schematic adaptation of Möller et al., Fig. 1. No measured settings."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from drawing import Plate,INK,MUTED,RULE

p=Plate(__file__,155,'10.1038/s41467-023-41278-7')
p.flow.update(canvas_preset='nature_double',font_family='Times New Roman',cjk_font_family='SimSun')
blue,red='#164F82','#9E3926'
p.image('rig',(5,24,173,78.69),'rig.png')
p.image('supply',(8,106,34,34),'inlet.png',10,clip='circle',border_color=blue,border_width_pt=.9)
p.image('face',(141,106,34,34),'cathode.png',10,clip='circle',border_color=red,border_width_pt=.9)
p.text('panel_a',6,6,'a',13,INK,True)
p.text('title_main',13,6,'串联电解系统   /   Tandem CO_{2} electrolysis',11,INK,True,align='left')
p.line('divider',5,10.8,178,10.8,RULE)
p.text('input',14,17,'CO_{2}',10,red,True)
p.line('feed',21,17,31,17,red,1.1,True)
p.text('first',49,17,'一级电解槽  /  Cell 1',9.5,INK,True)
p.text('intermediate',90,15,'CO + CO_{2} + H_{2}',8.5,red,True)
p.line('mix',68,19,112,19,red,1.1,True)
p.text('second',131,17,'二级电解槽  /  Cell 2',9.5,INK,True)
p.line('out',151,17,161,17,red,1.1,True)
p.text('product',170,17,'C_{2+}',10,red,True)
p.mark('elbow_callout','gas',target=dict(ref='rig',at=[.505,.393]),end=[92,34],side='top',elbow=[92,39],
       text='气路  /  Gas',dot=True,color=red,width_pt=1,font_size_pt=8.7,bold=True,halo=True)
p.mark('elbow_callout','water',target=dict(ref='rig',at=[.105,.69]),end=[27,96],side='right',elbow=[23,96],
       text='电解液  /  Anolyte',color=blue,dot=True,width_pt=.9,font_size_pt=8.3,bold=True,halo=True)
p.line('stage_flow',81,71,101,71,red,1.2,True,bend_mm=6,dashed=True)
p.text('panel_b',6,28,'b',12,INK,True,halo=True)
p.text('panel_c',6,107,'c',12,INK,True)
for i,(x,c,name,feed,product) in enumerate([(68,blue,'Ni–N–C','CO_{2}','CO'),(115,red,'Cu','CO + CO_{2}','C_{2+}')]):
    p.text('stage'+str(i),x,114,'阴极  /  Cathode   '+name+'\n进料  /  Feed   '+feed+'\n产物  /  Product   '+product,
           8.6,c,True,line_spacing=1.55,bg_color='#F5F7F9',border_color=RULE,border_width_pt=.55,
           bg_opacity=.94,pad_mm=2.1,w_mm=38,corner_radius_mm=1.4)
p.text('fitting',25,144,'进液口  /  Inlet',8.6,blue,True)
p.text('channels',158,144,'流道  /  Flow field',8.6,red,True)
p.text('legend_gas',72,137,'气路  Gas',8.6,red,True)
p.text('legend_liq',117,137,'液路  Liquid',8.6,blue,True)
p.line('red_rule',51,137,61,137,red,1.25,True)
p.line('blue_rule',95,137,105,137,blue,1.25,True)
p.text('note',91.5,151,'示意重绘   /   Schematic reproduction. Both detail views are simulated renders.',8.3,MUTED)
p.save()
