"""Three original exploded Li–S half-cell illustrations for Lee et al., Fig. 1."""
import bpy
import sys
from math import sin, cos, pi, sqrt
from pathlib import Path
from random import Random
out = Path(__file__).resolve().parent
sys.path.insert(0, str(out.parent))
from studio import clear, ball, tube, material, finish, render

sulfur = material('Sulfur composite', (.98,.56,.025), .36,.29)
carbon = material('Carbon', (.033,.048,.066), .57,.35)
al = material('Al foil', (.61,.70,.79), .9,.26)
li = material('Lithium metal', (.42,.49,.57), .92,.21)
ion = material('Solvated lithium', (.033,.38,.82), .27,.15)
ps = material('Soluble polysulfide', (.9,.114,.017), .28,.19)
product = material('Solid sulfides', (.11,.54,.27), .24,.27)
ceramic = material('Polar surface', (.21,.54,.58), .41,.31)
active = material('Redox-active polar surface', (.085,.27,.39), .53,.28)
separator = material('Separator', (.83,.83,.8), .03,.43,.18)
oxide = material('Corrosion products', (.14,.084,.06), .4,.49)


def disk(name,z,r,h,mat):
    bpy.ops.mesh.primitive_cylinder_add(vertices=160, radius=r, depth=h, location=(0,0,z))
    ob=finish(bpy.context.object,mat,min(.042,h*.22))
    ob.name=name


def xy(radius):
    a=rng.random()*2*pi
    r=radius*sqrt(rng.random())
    return (r*cos(a),r*sin(a))


def chain(x,y,z,angle,scale=1):
    for i in range(4):
        d=(i-1.5)*.121*scale
        ball((x+d*cos(angle), y+d*sin(angle), z+(-1)**i*.044*scale), .087*scale, ps)


for mode, name in enumerate(['conductive','polar','redox']):
    clear()
    rng=Random(31943+mode)
    disk('Al current collector',2.18,1.96,.095,al)
    disk('Sulfur cathode',2.36,1.96,.28,sulfur)
    # Grain texture on the exposed face and a lining of conductive inclusions.
    for j in range(190):
        x,y=xy(1.89)
        ball((x,y,2.496),(.071,.071,.045),carbon if j%7==0 else sulfur)
    for j in range(64):
        a=j*pi/32
        ball((1.92*cos(a),1.92*sin(a),2.33),(.068,.087,.052),sulfur if j%4 else carbon,a)
    layer=[carbon,ceramic,active][mode]
    disk('Interlayer',.27,1.98,.125,layer)
    # Alternating fibre directions make a porous, laminated interface.
    for row in range(-14,15):
        u=row*.127
        half=sqrt(1.93**2-u*u)
        for axis in range(2):
            pts=[]
            for j in range(29):
                v=half*(j/14-1)
                pts.append((u,v,.35+.021*cos(v*24.7)) if axis else (v,u,.35-.021*cos(v*24.7)))
            tube(pts,.036,layer)
    for j in range(47):
        x,y=xy(1.8)
        r=rng.uniform(.047,.11)
        ball((x,y,.41),(r,r,r*.92),sulfur if mode==2 and j%2 else carbon)
    disk('Porous separator',-.47,1.94,.093,separator)
    for j in range(-22,23):
        v=j*.084
        x=sqrt(1.9**2-v*v)
        tube([(-x,v,-.416),(x,v,-.416)],.012,al)
    disk('Lithium anode',-2.62,1.98,.36,li)
    for j in range(7):
        r=1.91-j*.036
        tube([(r*cos(i*pi/64),r*sin(i*pi/64),-2.438) for i in range(129)],.009,al)
    for j in range(10):
        x,y=xy(1.52)
        chain(x,y,rng.uniform(.74,1.97),j*.79,1.03)
    for j in range(14):
        x,y=xy(1.64)
        ball((x,y,rng.choice([rng.uniform(.8,1.99),rng.uniform(-2.08,-.78)])),.099,ion)
    if mode==0:
        for j in range(8):
            x,y=xy(1.55)
            chain(x,y,rng.uniform(-2.08,-.85),j*.78)
        for j in range(11):
            x,y=xy(1.64)
            for _ in range(11):
                ball((x+rng.uniform(-.17,.17),y+rng.uniform(-.17,.17),-2.42+rng.uniform(0,.09)),
                     rng.uniform(.055,.13),rng.choice([product,oxide,oxide]))
    else:
        for j in range(12):
            x,y=xy(1.6)
            chain(x,y,.53,j*.53,.88)
    if mode==2:
        for j in range(32):
            x,y=xy(1.78)
            ball((x,y,.51),(.115,.125,.15),product)
    render(out/(name+'.png'), (1200,1660), 7.52, (3,-15,4.4), (0,0,-.06))

