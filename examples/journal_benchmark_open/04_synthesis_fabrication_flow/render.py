"""Soft photonic crystal film. Parametric square-to-pore cells share a wavy surface."""
from pathlib import Path
import sys
from math import pi, cos, sin
out = Path(__file__).resolve().parent
sys.path.insert(0, str(out.parent))
from studio import clear, mesh, ball, tube, render, material

film = material('Cured resin', (.92,.49,.35), .08, .28, .21)
washed = material('Porous resin', (.92,.64,.39), .08, .32, .13)
director = material('Liquid crystal', (.012,.21,.33), .38, .23)
rims = material('Inner rim', (.56,.25,.11), .36, .29)
dyes = [material('Perylene', (.8,.03,.046), .25,.19, glow=.12),
        material('TPE', (.008,.44,.28), .32,.22, glow=.18),
        material('DPA', (.025,.12,.82), .24,.23, glow=.16)]


def wave(x, y):
    return .19*sin(1.32*x+.6*y) + .075*y


def channel(x, y, stage, index):
    # Two skins plus a grooved helical inner wall, open at both ends.
    n = 64
    rings = []
    for layer in range(19):
        z = .31-.62*layer/18
        ring = []
        for j in range(n):
            a = 2*pi*j/n
            r = .302+.044*sin(3*a+z*13)
            u,v = x+r*cos(a),y+r*sin(a)
            ring.append((u,v,wave(u,v)+z))
        rings.append(ring)
    for upper in (True,False):
        outer = []
        for j in range(n):
            a = 2*pi*j/n
            r = .5/max(abs(cos(a)),abs(sin(a)))
            u,v = x+r*cos(a),y+r*sin(a)
            outer.append((u,v,wave(u,v)+(.31 if upper else -.31)))
        rings.insert(0,outer) if upper else rings.append(outer)
    verts = sum(rings,[])
    faces = []
    for row in range(len(rings)-1):
        for j in range(n):
            a,b = row*n+j,row*n+(j+1)%n
            faces.append((a,b,b+n,a+n))
    # Close the four exposed perimeter edges, leaving internal seams open.
    for row in (0,):
        for j in range(n):
            a,b = j,(j+1)%n
            if any(abs(abs(verts[a][d])-limit)<1e-6 and abs(verts[a][d]-verts[b][d])<1e-6
                   for d,limit in [(0,3),(1,2)]):
                faces.append((b,a,a+20*n,b+20*n))
    obj = mesh('Chiral cavity',verts,faces,film if stage==0 else washed)
    obj.data.materials.append(rims)
    for f in obj.data.polygons:
        f.use_smooth = f.index < 20*n
        if n <= f.index < 19*n:
            f.material_index = 1
    z = wave(x,y)
    if stage==0:
        for i in range(9):
            ball((x,y,z-.2+i*.1),(.30,.099,.057),director,i*.51)
    elif stage==2:
        dye = dyes[index%3]
        for i in range(5):
            a = i*1.25
            ball((x+.12*cos(a),y+.12*sin(a),z+.035+i*.092),(.153,.09,.08),dye,a+.45)
        if index in [7, 10, 15]:
            tube([(x+.19*cos(t*.19),y+.19*sin(t*.19),z+.43+.012*t) for t in range(97)],.026,dye)


for stage, name in enumerate(['cured','washed','loaded']):
    clear()
    for j in range(4):
        for i in range(6):
            channel(i-2.5,j-1.5,stage,i+6*j)
    render(out/(name+'.png'), (1560,1000), 7.88, (4,-10,7.3), (0,0,.15 if stage!=2 else .37))
    if stage==2:
        render(out/'pore.png',(840,840),1.86,(2.3,-4.2,7.2),(.5,.5,wave(.5,.5)+.37))

