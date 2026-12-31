"""Additional meshes for the short-form materials models, in Z-up scene units."""
from __future__ import annotations

import math
import numpy as np

from sci_fig._optional_deps import require_optional


def section_mesh(field, extent):
    marching_cubes = require_optional("skimage.measure", extra="mesh", feature="3D section mesh generation").marching_cubes
    trimesh = require_optional("trimesh", extra="mesh", feature="3D section mesh generation")
    verts, faces, _, _ = marching_cubes(field, level=0, allow_degenerate=False)
    mesh = trimesh.Trimesh(verts*(2*extent/(len(field)-1))-extent,faces,process=True)
    if mesh.volume < 0:
        mesh.invert()
    # A single conservative Taubin pass removes voxel stair-steps while
    # preserving the capped, watertight section.  Keep the marching-cubes
    # result if a backend version cannot preserve the topology invariant.
    original = mesh.copy()
    try:
        trimesh.smoothing.filter_taubin(mesh, lamb=0.32, nu=-0.34, iterations=1)
        if not mesh.is_watertight or not mesh.is_winding_consistent:
            mesh = original
    except Exception:
        mesh = original
    if not mesh.is_watertight or not mesh.is_winding_consistent:
        raise ValueError("Open or inconsistent section mesh")
    return mesh


def particle_parts(p, seed, colors, coated, paint):
    ndimage = require_optional("scipy.ndimage", extra="mesh", feature="3D porous particle mesh generation")
    trimesh = require_optional("trimesh", extra="mesh", feature="3D porous particle mesh generation")
    # A common implicit surface for both sides of the shell. Intersect solids
    # with the same two half-planes BEFORE meshing, so the cut faces are capped.
    r = p["core_radius" if coated else "radius"]
    t = p["shell_thickness"] if coated else 0
    extent = (r+t)*1.16
    n = p["mesh_grid"]
    coords = np.linspace(-extent,extent,n,dtype=np.float32)
    x,y,z = np.ix_(coords,coords,coords)
    distance = np.sqrt(x*x+y*y+z*z)
    rng = np.random.default_rng(seed)
    def noise(m):
        a = ndimage.zoom(rng.standard_normal((m,m,m)).astype("f"),n/m,order=3)
        return a/max(a.std(),.01)
    surface = distance-r
    if p["morphology"]=="irregular_sphere":
        surface += r*(.068*np.tanh(noise(5))+.026*np.tanh(noise(10))+.012*np.tanh(noise(23)))
    field = surface.copy()
    if p["porosity"]:
        # Threshold a correlated two-scale random field by *volume*, then
        # retain channels accessible from the exterior. Not a measured BET value.
        scale = max(5, min(22,round(2.5*r/p["pore_radius"])))
        pores = noise(scale) + .44*noise(2*scale+1)
        inside = surface < 0
        threshold = np.quantile(pores[inside],p["porosity"])
        channels = pores < threshold
        open_mask = ndimage.binary_propagation(~inside, mask=channels | ~inside)
        field = np.maximum(field,np.where(open_mask,(threshold-pores)*r/scale,-r))
    if p.get("hollow",False):
        field = np.maximum(field,.51*r-distance)
    angle = p.get("cut_degrees",0)
    if angle:
        a = math.radians(angle/2)
        # Offset by a fraction of a voxel so a 90-degree cut does not
        # pass exactly through a whole diagonal of voxel vertices.
        cut = -y*math.sin(a)-np.abs(x)*math.cos(a)+.13*extent/n
        field = np.maximum(field,cut)
    # Remove disconnected flecks of solid left by intersecting the pores.
    labels, count = ndimage.label(field<0)
    if count>1:
        keep = 1+np.argmax(np.bincount(labels.ravel())[1:])
        field[(labels!=0)&(labels!=keep)] *= -1
    if p.get("cargo"):
        # Smooth hollow inner vesicle chamber so internal mRNA helix or drug
        # beads are cleanly framed inside the 1/4 cutaway without a noisy blob.
        hollow_r = r * 0.84
        inner_wall = np.maximum(surface, hollow_r - distance)
        if angle:
            inner_wall = np.maximum(inner_wall, cut)
        core = section_mesh(inner_wall, extent)
    else:
        core = section_mesh(field, extent)
    col = colors[p["core_color_key" if coated else "matrix_color_key"]]
    parts = [("matrix",paint(core,"matrix",col,.08,.48 if p.get("cargo") else .6),False)]
    if coated:
        shell = np.maximum(surface-t,.004*r-surface)
        if angle:
            shell = np.maximum(shell,cut)
        band = section_mesh(shell,extent)
        alpha = p["shell_opacity"]
        parts.append(("cladding",paint(band,"cladding",colors[p["shell_color_key"]],.12 if p.get("cargo") else .24,.32 if p.get("cargo") else .36,alpha),alpha<1))
        if p.get("cargo"):
            cargo_col = colors.get(p.get("cargo_color_key", p["core_color_key"]), "#C84B7A")
            cargo_parts = []
            if p.get("cargo") == "rna_helix":
                for strand, phase in enumerate((0.0, math.pi)):
                    pts = []
                    for i in range(44):
                        frac = i / 43.0
                        ang = 4.6 * math.pi * frac + phase
                        rad = r * (0.44 - 0.08 * abs(2.0 * frac - 1.0))
                        pts.append(np.array([rad * math.cos(ang), rad * math.sin(ang), r * (-0.56 + 1.12 * frac)]))
                    for pa, pb in zip(pts, pts[1:]):
                        vec = pb - pa
                        dist = float(np.linalg.norm(vec))
                        if dist <= 1e-5:
                            continue
                        seg = trimesh.creation.cylinder(radius=r * 0.058, height=dist * 1.12, sections=10)
                        seg.apply_transform(trimesh.geometry.align_vectors([0, 0, 1], vec / dist))
                        seg.apply_translation((pa + pb) * 0.5)
                        cargo_parts.append(seg)
            else:
                rng = np.random.default_rng(seed + 17)
                beads = []
                for _ in range(18):
                    for _try in range(25):
                        q = rng.normal(size=3)
                        q = q / (np.linalg.norm(q) + 1e-9) * rng.uniform(0.10, r * 0.58)
                        if all(np.linalg.norm(q - prev) > r * 0.24 for prev in beads):
                            beads.append(q)
                            cargo_parts.append(trimesh.creation.icosphere(subdivisions=2, radius=r * 0.145).apply_translation(q))
                            break
            if cargo_parts:
                if p.get("release"):
                    # Show 5 cargo beads actively diffusing outward through the open cutaway
                    for rx, ry, rz in [(-0.08, -r - 0.14, 0.16), (0.14, -r - 0.22, -0.06), (-0.22, -r - 0.24, -0.14), (0.04, -r - 0.34, 0.05), (0.24, -r - 0.12, 0.22)]:
                        cargo_parts.append(trimesh.creation.icosphere(subdivisions=2, radius=r * 0.125).apply_translation([rx, ry, rz]))
                parts.append(("cargo", paint(trimesh.util.concatenate(cargo_parts), "cargo", cargo_col, .04, .34, 1.0), False))
            n_lig = int(p.get("ligands", 0))
            if n_lig:
                ligand = []
                cut_rad = math.radians(angle / 2) if angle else 0.0
                for i in range(n_lig):
                    z = 1.0 - 2.0 * (i + 0.5) / n_lig
                    phi = i * math.pi * (3.0 - math.sqrt(5.0))
                    xy = math.sqrt(max(0.0, 1.0 - z * z))
                    q = np.array([math.cos(phi) * xy, math.sin(phi) * xy, z])
                    # Omit ligands that would float in the removed cutaway wedge.
                    if angle and (-q[1] * math.sin(cut_rad) - abs(q[0]) * math.cos(cut_rad) > -0.06):
                        continue
                    r_outer = r + t
                    start = q * (r_outer - 0.03)
                    end = q * (r_outer + 0.13)
                    vec = end - start
                    dist = float(np.linalg.norm(vec))
                    stem = trimesh.creation.cylinder(radius=0.017, height=dist, sections=8)
                    stem.apply_transform(trimesh.geometry.align_vectors([0, 0, 1], vec / (dist + 1e-9)))
                    stem.apply_translation((start + end) * 0.5)
                    tip = trimesh.creation.icosphere(subdivisions=2, radius=0.048).apply_translation(end)
                    ligand.extend([stem, tip])
                if ligand:
                    lig_col = colors.get(p.get("ligand_color_key", ""), "#2A9D8F")
                    parts.append(("ligands", paint(trimesh.util.concatenate(ligand), "ligands", lig_col, .04, .28, 1.0), False))
    return parts


def tube_furnace(p, seed, colors, paint):
    """Open cutaway on the viewer side, with a quartz through-tube and a ceramic boat."""
    trimesh = require_optional("trimesh", extra="mesh", feature="3D tube furnace mesh generation")
    parts = []
    def add(name,mesh,color,metal=.12,rough=.39,alpha=1):
        parts.append((name,paint(mesh,name,color,metal,rough,alpha),alpha<1))
    def box(size,xyz):
        return trimesh.creation.box(extents=size).apply_translation(xyz)
    def sleeve(a,b,ri,ro,opened=False):
        # Local radius angles measured from +Y toward +Z.
        if not opened:
            ring = trimesh.creation.annulus(r_min=ri,r_max=ro,height=b-a,sections=80)
            ring.apply_transform(trimesh.transformations.rotation_matrix(math.pi/2,[0,1,0]))
            return ring.apply_translation([(a+b)/2,0,0])
        verts,faces=[],[]
        for i,u in enumerate(np.linspace(math.pi*1.15,math.pi*2.27,73)):
            for xx,rr in [(a,ri),(a,ro),(b,ro),(b,ri)]:
                verts.append((xx,rr*math.cos(u),rr*math.sin(u)))
            if i:
                for j in range(4):
                    v,w=4*i+j,4*i+(j+1)%4
                    faces.extend([(v-4,w-4,w),(v-4,w,v)])
        k=len(verts)-4
        faces.extend([(0,1,2),(0,2,3),(k,k+2,k+1),(k,k+3,k+2)])
        mesh=trimesh.Trimesh(verts,faces)
        mesh.fix_normals()
        return mesh
    add("base",box([2.64,1.35,.15],[0,0,-.82]),"#334A60",.43)
    add("insulation",sleeve(-1.18,1.18,.51,.74,True),"#EBDCC3")
    add("jacket",sleeve(-1.19,1.19,.743,.79,True),colors[p["body_color_key"]],.44)
    for i,sgn in enumerate((-1,1)):
        x=sgn*1.255
        add(f"end_{i}",sleeve(x-.065,x+.065,.422,.79),"#38546D",.48)
        add(f"seal_{i}",sleeve(x-.07,x+.07,.408,.551),"#C1CCD3",.68)
        add(f"flange_{i}",sleeve(sgn*1.91-.055,sgn*1.91+.055,.35,.455),"#426076",.61)
    add("quartz",sleeve(-1.98,1.98,.368,.401),"#A2D8E9",.02,.14,.24)
    for j,x in enumerate(np.linspace(-1.10,1.10,p["coils"])):
        add(f"heater_{j}",sleeve(x-.025,x+.025,.445,.495,True),"#E87032",.46)
    boat = [box([1.38,.43,.045],[0,0,-.247])]
    for sign in (-1,1):
        boat.extend([box([1.38,.035,.125],[0,sign*.198,-.163]),
                     box([.035,.36,.125],[sign*.667,0,-.163])])
    add("boat",trimesh.util.concatenate(boat),"#FFF7DA")
    rng=np.random.default_rng(seed)
    sample=[]
    for x in np.linspace(-.57,.57,19):
        for y in np.linspace(-.125,.125,5):
            sample.append(trimesh.creation.icosphere(subdivisions=1,radius=.048).apply_translation(
                [x,y,-.117+.072*(1-(x/.63)**2)+rng.uniform(-.02,.02)]))
    add("powder",trimesh.util.concatenate(sample),colors[p["sample_color_key"]],.09,.72)
    add("bed",box([1.25,.345,.108],[0,0,-.17]),colors[p["sample_color_key"]])
    return parts
