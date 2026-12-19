"""Model diagrams shared by SVG paths and editable PowerPoint shapes."""
import math
import random


def _shade(hex_color, factor):
    return "#"+"".join(f"{min(255,round(int(hex_color[i:i+2],16)*factor)):02X}" for i in (1,3,5))


def uses_diagram_shapes(gen, params):
    return (
        gen in ("tube_furnace", "interface_section", "separation_membrane")
        or (gen == "beaker_liquid" and "vortex" in params)
        or (gen in ("core_shell_cutaway", "hierarchical_porous") and "mesh_grid" in params)
        or (gen == "nanosheet_wrinkled" and "loading" in params)
    )


def _carrier_cargo(p, colors, cx, cy, radius, relief):
    tint = colors.get(p.get("cargo_color_key"), "#C84B7A")
    if p["cargo"] == "drug_beads":
        for row in range(-2, 3):
            count = 5 - abs(row)
            for i in range(count):
                x = cx + (i - (count-1)/2)*radius*.38
                y = cy + row*radius*.33
                yield "circle", (x, y, radius*.155), tint
                if relief:
                    yield "circle", (x-radius*.045, y-radius*.05, radius*.065), _shade(tint, 1.32)
    elif p["cargo"] == "rna_helix":
        # Two continuous ribbons with cross-links. Keep each strand editable as one shape.
        def strand(t, sign):
            return cx + sign*radius*.4*math.cos(4*math.pi*t), cy + radius*1.58*(t-.5)

        for i in range(1, 16, 2):
            x, y = strand(i/16, 1)
            u, _ = strand(i/16, -1)
            dy = radius*.021
            yield "polygon", [(x,y-dy), (u,y-dy), (u,y+dy), (x,y+dy)], _shade(tint, .75)
        for sign in (-1, 1):
            points = [strand(i/64, sign) for i in range(65)]
            dx = radius*.061
            ribbon = [(x-dx,y) for x,y in points] + [(x+dx,y) for x,y in reversed(points)]
            yield "polygon", ribbon, tint if sign == 1 else _shade(tint, .82)


def section_shapes(node, colors, cx, cy, side, relief):
    """Concentric section bands with a schematic population of open pores."""
    p = node["params"]
    rng = random.Random(node["seed"])
    carrier = "cargo" in p
    outer = (.35 if carrier else .396)*side
    coated = "shell_thickness" in p
    core = colors[p["core_color_key" if coated else "matrix_color_key"]]
    shell = colors[p["shell_color_key"]] if coated else core
    frac = p["core_radius"]/(p["core_radius"]+p["shell_thickness"]) if coated else 1.
    phase = rng.random()*math.tau

    def point(a,r):
        if p["morphology"]=="irregular_sphere":
            r *= 1+.039*math.sin(4*a+phase)+.023*math.sin(9*a)+.013*math.cos(17*a+phase)
        return (cx+outer*r*math.cos(a),cy+outer*r*math.sin(a))

    def arc(r,lo=0,hi=math.tau):
        return [point(lo+(hi-lo)*i/128,r) for i in range(129)]

    yield "polygon",arc(1),shell
    if relief:
        for i in range(1,7):
            curve = [(x-outer*i*.031,y-outer*i*.039) for x,y in arc(1-i*.055)]
            yield "polygon",curve,_shade(shell,1+.082*i)
    if carrier:
        ligand = colors.get(p.get("ligand_color_key"), "#2A9D8F")
        for i in range(p["ligands"]):
            a = math.tau*i/p["ligands"]
            x, y = point(a, 1)
            u, v = x + .06*side*math.cos(a), y + .06*side*math.sin(a)
            dx, dy = .006*side*math.sin(a), -.006*side*math.cos(a)
            yield "polygon", [(x-dx,y-dy), (x+dx,y+dy), (u+dx,v+dy), (u-dx,v-dy)], ligand
            yield "circle", (u, v, .014*side), ligand
        if p["cut_degrees"]:
            yield "polygon", arc(frac), core
            radius = outer*frac*.84
            yield "circle", (cx, cy, radius), "#F0F7FA"
            yield from _carrier_cargo(p, colors, cx, cy, radius, relief)
        return
    if coated and not p["cut_degrees"]:
        return
    half = math.radians(p["cut_degrees"]/2) if coated else math.pi
    mid = -1.1
    if coated:
        yield "polygon",[(cx,cy)]+arc(1,mid-half,mid+half),_shade(shell,1.65)
    yield "polygon",[(cx,cy)]+arc(frac,mid-half,mid+half),core
    if relief and coated:
        yield "polygon",[(cx,cy)]+arc(frac,mid-half,mid),_shade(core,.77)
    centers = []
    for i in range(300):
        if len(centers)>=round(180*p["porosity"]*half/math.pi):
            break
        a = mid+rng.uniform(-half,half)
        r = rng.uniform(.025,.112)
        d = math.sqrt(rng.random())*.89
        if d-r<.04 or d+r>.91 or (coated and (half-abs(a-mid))*d<r+.01):
            continue
        x,y = point(a,d*frac)
        radius = outer*r*frac
        if any(math.hypot(x-u,y-v)<radius+t+.006*side for u,v,t in centers):
            continue
        centers.append((x,y,radius))
        if relief:
            yield "circle",(x,y+radius*.17,radius*1.06),_shade(core,1.24)
        yield "circle",(x,y,radius),_shade(core,.54 if relief else .68)
    if p.get("hollow"):
        yield "circle",(cx,cy,outer*.5),"#FFFFFF"


def diagram_shapes(node,colors,cx,cy,side,relief):
    """Normalized schematic paths. SVG and PPTX use identical control points."""
    p=node["params"]
    gen=node["generator"]
    if gen in ("core_shell_cutaway","hierarchical_porous"):
        yield from section_shapes(node,colors,cx,cy,side,relief)
        return

    def polygon(points,tint):
        return "polygon",[(cx+x*side,cy+y*side) for x,y in points],tint

    def rect(x,y,w,h,tint):
        return polygon([(x,y),(x+w,y),(x+w,y+h),(x,y+h)],tint)

    def dot(x,y,r,tint):
        return "circle",(cx+x*side,cy+y*side,r*side),tint

    if gen=="beaker_liquid":
        wall="#486376"
        top=-.232 if p.get("dropper") else -.35
        radius=min(.35, (.35-top)*p["radius"]/p["height"])
        if relief:
            yield rect(-radius+.022,.347,2*radius,.022,"#C8D5E0")
        yield rect(-radius,top,2*radius,.35-top,wall)
        yield rect(-radius+.009,top+.01,2*radius-.018,.327-top,"#EAF3F8")
        yield rect(-radius-.02,top-.006,2*radius+.04,.017,wall)
        r=radius-.016
        fill=p["liquid_fill"]
        if fill>0:
            depth=(.322-top)*fill*.91
            y0=.325-depth
            points=[(r*t/40,y0+p["vortex"]*depth*math.exp(-8*(t/40)**2)) for t in range(-40,41)]
            yield polygon(points+[(r,.325),(-r,.325)],colors[p["liquid_color_key"]])
            rng=random.Random(node["seed"])
            if depth>.075:
                for _ in range(min(p["particles"],70)):
                    yield dot(rng.uniform(-.88*r,.88*r),rng.uniform(y0+p["vortex"]*depth+.013,.31),
                              rng.uniform(.004,.011),"#175175")
        if p["graduations"]:
            for i in range(9):
                yield rect(-r-.008,top+(.34-top)*(.14+.08*i),r*(.24 if i%2 else .37),.006,wall)
        if p["stirrer"]:
            yield rect(-r*.4,.275,r*.8,.035,"#FDFEFE")
        if p["dropper"]:
            yield rect(-.026,-.46,.052,.109,wall)
            yield polygon([(-.026,-.351),(.026,-.351),(0,-.301)],wall)
            yield dot(0,-.27,.014,colors[p["liquid_color_key"]])
    elif gen=="tube_furnace":
        housing=colors[p["body_color_key"]]
        yield rect(-.32,-.207,.64,.42,housing)
        yield rect(-.35,.20,.7,.042,"#294257")
        yield rect(-.29,-.163,.58,.326,"#E8D9C3")
        for i in range(p["coils"]):
            yield rect(-.267+.524*i/(p["coils"]-1),-.148,.012,.296,"#D66F3A")
        yield rect(-.46,-.089,.92,.178,"#93B5C2")
        yield rect(-.46,-.077,.92,.154,"#D8F2F6")
        yield rect(-.15,-.012,.30,.04,colors[p["sample_color_key"]])
        yield polygon([(-.18,0),(-.14,.061),(.14,.061),(.18,0),(.14,.02),(-.14,.02)],"#FFFFFF")
        for sign in (-1,1):
            yield rect(.29*sign-.019,-.2,.038,.4,"#3C5566")
            d = 1 if p["direction"]=="right" else -1
            x = .378*sign
            yield rect(x-.05,-.009,.10,.018,"#007C89")
            yield polygon([(x+.064*d,0),(x+.017*d,-.033),(x+.017*d,.033)],"#007C89")
        if relief:
            yield rect(-.32,-.22,.64,.028,_shade(housing,1.28))
    elif gen == "separation_membrane":
        rows, cols = p.get("pore_rows", 4), p.get("pore_cols", 6)
        layers = p.get("layers") or [{}, {}]
        support = layers[0]
        active = layers[-1] if len(layers) > 1 else {}
        skin = active.get("color", "#67A9B8")
        base = support.get("color", "#617B87")
        thickness = active.get("thickness", .17)
        band = .15*thickness/(thickness + support.get("thickness", .14))
        def surface(x, y):
            return (x*(1 + .85*(y-.04)) if relief else x, y)

        back_width = surface(.84, -.16)[0]
        yield rect(-back_width/2, -.39, back_width, .23, "#DAF0F6")
        yield rect(-.42, .19, .84, .19, "#EAF7FC")
        if len(layers) <= 2:
            yield rect(-.42, .04, .84, band, _shade(skin, .82))
            yield rect(-.42, .04+band, .84, .15-band, base)
        else:
            total_t = sum(max(1e-4, float(lyr.get("thickness", .14))) for lyr in layers)
            y_cur = .04
            for idx_l in range(len(layers) - 1, -1, -1):
                lyr = layers[idx_l]
                h_l = .15 * max(1e-4, float(lyr.get("thickness", .14))) / total_t
                fill_l = _shade(skin, .82) if idx_l == len(layers) - 1 else lyr.get("color", "#617B87")
                yield rect(-.42, y_cur, .84, h_l, fill_l)
                y_cur += h_l

        # Stagger the pore mouths by half a pitch. The nearest row feeds the section.
        yield polygon([surface(x,y) for x,y in [(-.42,-.16),(.42,-.16),(.42,.04),(-.42,.04)]], skin)
        dx, dy = .84/(cols+.5), .2/max(rows, 1)
        rx = min(.35*dx, p.get("pore_radius", .095)*.84/p.get("width", 2.5))
        ry = min(.37*dy, rx*.54)
        water = p.get("water_count", 22)
        for row in range(rows):
            y = .04-(row+.5)*dy
            for col in range(cols):
                x = -.42 + (col+.5+.5*(row%2))*dx
                ring = [surface(x+rx*math.cos(i*math.tau/20), y+ry*math.sin(i*math.tau/20))
                        for i in range(20)]
                yield polygon(ring, _shade(skin, .43))
                if row == 0:
                    u, _ = surface(x, y)
                    yield rect(u-rx, .04, 2*rx, .15, "#B2DFEC")
                    if water and col in (cols//4, cols//2, 3*cols//4):
                        yield rect(u-.003, y, .006, .205-y, "#176889")
                        yield polygon([(u-.014,.2),(u+.014,.2),(u,.226)], "#176889")

        # Larger retained solutes remain above the membrane. Water exits below it.
        for count, width, top, depth, radius, tint in (
            (p.get("contaminants", 9), back_width, -.39, .23, .028, "#C96A4B"),
            (water, .84, .23, .15, .014, colors.get(p.get("liquid_color_key"), "#2BA6D8")),
        ):
            nrows = math.ceil(count/10)
            for row in range(nrows):
                n = (count + nrows-1-row)//nrows
                for i in range(n):
                    x = width*((i+.5)/n - .5)
                    y = top + depth*(row+.5+.12*math.sin(i*4+row))/nrows
                    yield dot(x, y, radius, tint)
                    if relief:
                        yield dot(x-.28*radius, y-.32*radius, .35*radius, _shade(tint, 1.34))
    elif gen=="interface_section":
        if "layers" in p:
            layers = p["layers"]
            total_t = sum(max(0.01, float(l["thickness"])) for l in layers) or 1.0
            span_h = 0.62
            y_cursor = 0.34
            scatter_y = None
            scatter_layer = p.get("scatter_layer")
            for idx, layer in enumerate(layers):
                lh = span_h * (max(0.01, float(layer["thickness"])) / total_t)
                y_top = y_cursor - lh
                yield rect(-.41, y_top, .82, lh, layer["color"])
                if relief and idx == len(layers) - 1:
                    yield polygon([(-.41, y_top), (.41, y_top), (.35, y_top - .065), (-.35, y_top - .065)], _shade(layer["color"], 1.18))
                if scatter_layer and layer.get("id") == scatter_layer:
                    scatter_y = y_top
                y_cursor = y_top
            if p.get("scatter_count") and p.get("scatter_color_key"):
                n_dots = min(int(p["scatter_count"]), 24)
                if scatter_y is None:
                    raise ValueError(f"Unknown scatter.layer {scatter_layer!r}")
                for i in range(n_dots):
                    yield dot(-.36 + .72 * i / max(1, n_dots - 1), scatter_y - .014, .013, colors[p["scatter_color_key"]])
        else:
            yield rect(-.41,-.29,.82,.43,_shade(colors[p["liquid_color_key"]],1.2))
            yield rect(-.41,.14,.82,p["film_height"],p["film"])
            yield rect(-.41,.14+p["film_height"],.82,.13,p["substrate"])
            if relief:
                yield polygon([(-.41,-.29),(.41,-.29),(.35,-.36),(-.35,-.36)],"#D4F1F6")
            for i in range(min(p["grains"],24)):
                yield dot(-.376+.752*i/max(1,min(p["grains"],24)-1),.124,.014,colors[p["grain_color_key"]])
            for i,(x,y) in enumerate([(-.31,-.17),(-.24,.009),(-.08,-.11),(.08,-.2),(.15,-.04),(.31,-.19)]):
                yield dot(x,y,p["ion_radius"]*.31,colors[p["ion_color_key"]])
            for x in (-.18,.23):
                yield rect(x,-.2,.012,.34,"#913F2B")
                yield polygon([(x+.006,.191),(x-.025,.12),(x+.037,.12)],"#913F2B")
    elif gen=="nanosheet_wrinkled":
        for layer in range(p["layers"]):
            def y(t):
                return ((p["layers"]-1)/2-layer)*min(.14,.55/p["layers"])+.37*p.get("wrinkle_amplitude",.14)*math.sin(
                    t*p.get("wrinkle_freq",2.8)*2.4+layer*.9)
            pts=[(-.37+.74*i/60,y(i/60)) for i in range(61)]
            yield polygon(pts+[(x,v+.035) for x,v in reversed(pts)],_shade(colors[p["color_key"]],1+layer*.13))
            if relief:
                yield polygon(pts+[(x+.046,v-.053) for x,v in reversed(pts)],_shade(colors[p["color_key"]],1.45+layer*.13))
        count=min(p["loading"],21)
        for i in range(count):
            t=(i+.5)/count
            yield dot(-.37+.74*t,y(t)-.017,.015,colors[p["metal_color_key"]])

