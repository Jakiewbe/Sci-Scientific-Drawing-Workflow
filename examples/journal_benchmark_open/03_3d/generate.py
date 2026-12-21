"""Compose the two text-free Cycles views. All symbols and callouts are native."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from drawing import Plate

p=Plate(__file__,141,'10.1038/s41467-025-59257-5')
p.image('polymer',(4,4,175,128),'polymer.png')
p.image('zoom',(132,86,42,42),'detail.png',10,clip='circle',border_color='#FFFFFF',border_width_pt=1.6)
white='#FFFFFF'
p.text('phase',94,13,'ϕ_{exc}   ·   Bloch winding',12,'#FFFFFF',True)
p.text('photon',27,26,'Photon   ℏω',12,'#BCFFBC',True)
p.line('excitation',59,49.7,72,57,'#BCFFBC',1.75,True,bend_mm=-5,head_size=1.25)
p.text('hole',86.7,68.9,'+',12,'#481D29',True)
p.text('electron',100,66.2,'−',12,'#162C5A',True)
p.text('pair',91.5,84,'e^{−} / h^{+} pair',10.5,'#29214D',True,halo=True,
       bg_color=white,bg_opacity=.91,pad_mm=1,corner_radius_mm=1.7)
p.line('binding',91.7,79.8,93,70.8,white,1,True,bend_mm=1.3,dashed=True)
p.ring('site',36,99,9.4,white)
p.line('magnify',43.5,105,132,112,white,.9,True,bend_mm=17,dashed=True)
p.text('carbon',78,123,'Conjugated sp^{2} backbone',10,white,True)
p.mark('scale_bar','scale',pos=[148,121.5],length_mm=10,label='0.3 nm',color=white,
       bar_height_mm=.8,font_size_pt=8.5,position='above',bg_color='#122436',bg_opacity=.82,corner_radius_mm=1)
p.text('caption',91.5,136.2,'Schematic   •   Exciton envelope, molecular geometry and inset scale are illustrative.',8.2)
p.save()
