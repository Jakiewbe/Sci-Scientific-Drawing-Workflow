"""Shared example helpers. Coordinates in print millimetres, type in points."""
from pathlib import Path
from xml.etree import ElementTree as ET
import yaml

INK = '#192E43'
MUTED = '#476077'
RULE = '#AEC0CF'


class Plate:
    def __init__(self, script, height, doi):
        self.folder = Path(script).resolve().parent
        self.title = f'Visual layout benchmark inspired by DOI {doi} (CC BY 4.0); schematic reproduction'
        self.flow = dict(title=self.title, layout='free_canvas', canvas=[183, height],
                         style='flat', font_family='Arial', steps=[], overlays=[])

    def layer(self, name, rect, asset, z=0):
        x,y,w,h = rect
        self.flow['steps'].append(dict(id=name, unit='mm', x=x,y=y,w=w,h=h,z_index=z,
                                       chrome='none', label_position='none', asset=asset))

    def svg(self, name, rect, z=0):
        self.layer(name, rect, dict(model='plot_svg', svg_file=name+'.svg',
                                    plotting_tool='Python · original schematic vectors'), z)
        return Art(self.folder/(name+'.svg'), *rect[2:], self.title)

    def image(self, name, rect, file, z=0, **style):
        self.layer(name, rect, dict(model='image', image_file=file, source_kind='render_3d',
                                    source=self.title, evidence_type='schematic', fit='cover', **style), z)

    def mark(self, kind, name, **kw):
        self.flow['overlays'].append(dict(type=kind, id=name, unit=kw.pop('unit','mm'), z_index=kw.pop('z_index',20), **kw))

    def text(self, name, x, y, value, pt=8.5, color=INK, bold=False, **kw):
        self.mark('text', name, pos=[x,y], text=value, font_size_pt=pt, color=color, bold=bold, **kw)

    def line(self, name, x,y,u,v, color=RULE, width=.65, arrow=False, **kw):
        self.mark('arrow' if arrow else 'divider', name, **{'from':[x,y], 'to':[u,v]},
                  color=color, width_pt=width, **kw)

    def ring(self, name, x,y,r,color=INK, **kw):
        self.mark('ring', name, pos=[x,y], r=r, color=color, width_pt=.9, dashed=True, **kw)

    def save(self):
        ids = [s['id'] for s in self.flow['overlays']+self.flow['steps']]
        assert len(set(ids)) == len(ids)
        (self.folder/'flow.yaml').write_text(yaml.safe_dump(self.flow, allow_unicode=True,
                                                sort_keys=False, width=120), encoding='utf8')


class Art:
    """Text-free SVG module. No paper pixels or traced paths."""
    def __init__(self, path, w, h, title):
        self.path = path
        self.root = ET.Element('svg', xmlns='http://www.w3.org/2000/svg', viewBox=f'0 0 {w} {h}')
        ET.SubElement(self.root,'desc').text = title
        self.defs = ET.SubElement(self.root,'defs')

    def add(self, tag, **kw):
        return ET.SubElement(self.root, tag, {k.replace('_','-'):str(round(v,4) if isinstance(v,float) else v)
                                              for k,v in kw.items()})

    def dot(self,x,y,r,c,**attrs):
        self.add('circle',cx=x,cy=y,r=r,fill=c,**attrs)

    def line(self, pts, c, w=.32, **attrs):
        self.add('polyline',points=' '.join(f'{x:.3f},{y:.3f}' for x,y in pts),stroke=c,
                 fill='none',stroke_width=w,stroke_linejoin='round',stroke_linecap='round', **attrs)

    def path_d(self,d,c,w=.32,fill='none',**attrs):
        self.add('path',d=d,fill=fill,stroke=c,stroke_width=w,stroke_linejoin='round',**attrs)

    def gradient(self, name, colors, radial=False):
        g=ET.SubElement(self.defs, 'radialGradient' if radial else 'linearGradient', id=name,
                        **(dict(cx='.32',cy='.25',r='.78') if radial else {}))
        for i,c in enumerate(colors):
            ET.SubElement(g,'stop',{'offset':str(i/(len(colors)-1)),'stop-color':c})
        return 'url(#'+name+')'

    def save(self):
        ET.indent(self.root)
        ET.ElementTree(self.root).write(self.path,encoding='utf-8')
