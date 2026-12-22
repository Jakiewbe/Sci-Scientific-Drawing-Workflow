"""Text-free Matplotlib SVG panels. Serialize simple paths as editable SVG geometry."""
from io import BytesIO
import re
from xml.etree import ElementTree as ET
import matplotlib as mpl
from matplotlib.figure import Figure
import numpy as np

mpl.rcParams['svg.hashsalt']='scidrawing-phase40'
mpl.rcParams['path.simplify']=False


def panel(p,name,rect):
    w,h=rect[2:]
    fig=Figure(figsize=(w/25.4,h/25.4),dpi=72)
    ax=fig.add_axes([0,0,1,1],xlim=(0,w),ylim=(h,0))
    ax.axis('off')
    p.layer(name,rect,dict(model='plot_svg',svg_file=name+'.svg',plotting_tool='Matplotlib · schematic reproduction'))
    return fig,ax


def save(p,name,fig):
    buf=BytesIO()
    fig.savefig(buf,format='svg',transparent=True,metadata={'Date':None})
    root=ET.fromstring(buf.getvalue())
    ns='{http://www.w3.org/2000/svg}'
    root.remove(root.find(ns+'metadata'))
    ET.SubElement(root,ns+'desc').text=p.title
    for el in root.iter(ns+'path'):
        # Matplotlib line plots and bar patches contain a single M followed by L vertices.
        d=el.get('d','').strip()
        if d.count('M')==1 and re.fullmatch(r'M[0-9eE.,+\- L\s]+[zZ]?',d) and 'L' in d:
            el.tag=ns+('polygon' if d[-1] in 'zZ' else 'polyline')
            el.set('points',' '.join(d[1:].rstrip('zZ').replace('L',' ').split()))
            del el.attrib['d']
    assert root.find('.//'+ns+'image') is None and root.find('.//'+ns+'text') is None
    ET.register_namespace('',ns[1:-1])
    ET.register_namespace('xlink','http://www.w3.org/1999/xlink')
    ET.ElementTree(root).write(p.folder/(name+'.svg'),encoding='utf-8')
    fig.clear()


def dots(ax,x,y,r,colors,alpha=1):
    # Matplotlib polygon collections with explicit vertices keep each point vector-editable.
    from matplotlib.collections import PolyCollection
    x,y,r=np.broadcast_arrays(x,y,r)
    t=np.arange(16)*np.pi/8
    vertices=np.stack((x[:,None]+r[:,None]*np.cos(t),y[:,None]+r[:,None]*np.sin(t)),axis=-1)
    ax.add_collection(PolyCollection(vertices,facecolors=colors,edgecolors='none',alpha=alpha))
