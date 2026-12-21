"""Deterministic illustrative assets in millimetres. No experimental data."""
from pathlib import Path
from math import cos, sin, pi, sqrt

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

OUT = Path(__file__).parent
S = 14
rng = np.random.default_rng(38)


def ball(radius, rgb):
    r = round(radius*S)
    y, x = np.mgrid[-r:r+1, -r:r+1]/r
    z = np.sqrt(np.maximum(0, 1-x*x-y*y))
    diffuse = np.clip(-.38*x-.68*y+.62*z, 0, 1)
    rim = (1-z)**3
    shine = np.exp(-((x+.30)**2+(y+.46)**2)/.057)
    color = np.array(rgb) * (.45+.64*diffuse[..., None])
    color += (22*rim+98*shine+12*z)[..., None]
    return Image.fromarray(np.dstack((np.clip(color, 0, 255), (z > 0)*255)).astype("uint8"))


def plate():
    base = Image.new("RGB", (180*S, 96*S), "white")
    shadow = Image.new("L", base.size)
    ImageDraw.Draw(shadow).ellipse((55*S, 66*S, 128*S, 76*S), fill=87)
    base.paste("#52677C", mask=shadow.filter(ImageFilter.GaussianBlur(4*S)))
    carbon, fluorine = ball(1.54, (58, 73, 90)), ball(1.95, (10, 170, 158))
    for layer in range(2):
        points = set()
        for j in range(-2, 3):
            for i in range(-3, 4):
                if abs(i)+abs(j) > 4:
                    continue
                for k in range(6):
                    x = sqrt(3)*(i+(j % 2)/2)+cos((k+.5)*pi/3)
                    y = 1.5*j+sin((k+.5)*pi/3)
                    points.add((round(x, 4), round(y, 4)))
        def project(p):
            x, y = p[0]*5.55, p[1]*5.55
            a = -.48
            return (round(S*(89+x*cos(a)-y*sin(a)+layer*2)),
                    round(S*(58-15*layer+.47*(x*sin(a)+y*cos(a))+1.1*sin(x/11))))
        draw = ImageDraw.Draw(base)
        pts = sorted(points, key=lambda p: (project(p)[1], p[0]))
        for i, p in enumerate(pts):
            for q in pts[:i]:
                if (p[0]-q[0])**2+(p[1]-q[1])**2 < 1.01:
                    draw.line((project(p), project(q)), fill="#425568", width=15)
                    draw.line((project(p), project(q)), fill="#8593A1", width=6)
        for i, p in enumerate(pts):
            x, y = project(p)
            base.paste(carbon, (x-carbon.width//2, y-carbon.height//2), carbon)
            if layer and (i % 7 == 1 or i % 13 == 6):
                tip = (x+11, y-84)
                draw.line((x, y-4, *tip), "#577484", 14)
                draw.line((x, y-5, *tip), "#ADCFCD", 5)
                base.paste(fluorine, (tip[0]-fluorine.width//2, tip[1]-fluorine.height//2), fluorine)
    base.save(OUT/"base.png", dpi=(355.6, 355.6))


def sample(name, granular):
    """Macro texture made from a shaded multiscale random relief."""
    n = 800
    z = np.zeros((n, n))
    for size in (6, 14, 32, 75, 175, 430):
        a = Image.fromarray(rng.normal(size=(size, size)).astype("float32"))
        z += np.array(a.resize((n, n), Image.Resampling.BICUBIC)) / size**.55
    y, x = np.mgrid[-1:1:complex(n), -1:1:complex(n)]
    radius = np.hypot(x, y)
    if granular:
        z += .9*np.maximum(0, 1-radius**2)
    else:
        z = np.floor(z*6)*.17+.034*z+np.sin((x+.2*y)*300)*.001
    dy, dx = np.gradient(z)
    light = np.clip((.03+dx*.36+dy*.74)/np.sqrt(dx**2+dy**2+.001), 0, 1)
    surface = (17+57*light+50*light**8 if granular else 47+82*light+64*light**15)
    surface *= np.clip(1-.42*radius**2-.18*y, .25, 1)
    surface += rng.normal(0, 5, (n, n))
    if granular:
        rim = 130+45*np.sin(radius*270)+22*np.cos(y*6)
        surface = np.where(radius+.04*z > .84, rim, surface)
    rgb = surface[..., None]*np.array([.94, 1, 1.07])
    Image.fromarray(np.clip(rgb, 0, 255).astype("uint8")).save(OUT/name, quality=96)


if __name__ == "__main__":
    plate()
    sample("powder.jpg", True)
    sample("flake.jpg", False)
