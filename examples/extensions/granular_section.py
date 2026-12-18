"""Idealised solid electrolyte and core-shell sections. All lengths are drawing units."""
import numpy as np
import trimesh



def _clip(faces, normal, point):
    """Keep the seed side of a bisector and close the cut polygon."""
    kept, ring = [], []
    for face in faces:
        d = (face - point) @ normal
        if d.max() <= 0:
            kept.append(face)
        elif d.min() < 0:
            clipped = []
            for i, v in enumerate(face):
                if (d[i-1] > 0) != (d[i] > 0):
                    q = v + (face[i-1] - v) * (d[i] / (d[i] - d[i-1]))
                    q = np.round(q, 10)
                    ring.append(q)
                    clipped.append(q)
                if d[i] <= 0:
                    clipped.append(v)
            kept.append(np.array(clipped))
    if ring:
        rim = np.unique(ring, axis=0)
        delta = rim - rim.mean(axis=0)
        u = delta[0] / np.linalg.norm(delta[0])
        v = np.cross(normal, u)
        kept.append(rim[np.argsort(np.arctan2(delta @ v, delta @ u))])
    return kept


def _aggregate(rng, bounds, count):
    lower, upper = np.array(bounds)
    seeds = rng.uniform(lower, upper, (count, 3))
    box = trimesh.creation.box(extents=upper - lower)
    box.apply_translation((upper + lower) / 2)
    sides = []
    for loop in box.facets_boundary:
        # Boundary edges are unordered. Sort the four corners around their centre.
        face = box.vertices[np.unique(loop)]
        a, b = np.flatnonzero(np.ptp(face, axis=0))
        delta = face - face.mean(axis=0)
        sides.append(face[np.argsort(np.arctan2(delta[:, b], delta[:, a]))])
    for seed in seeds:
        faces = sides
        distances = np.linalg.norm(seeds - seed, axis=1)
        for idx in np.argsort(distances)[1:]:
            # A more distant bisector cannot reach this convex cell.
            if distances[idx] > 2 * np.linalg.norm(np.vstack(faces) - seed, axis=1).max():
                break
            faces = _clip(faces, seeds[idx] - seed, (seeds[idx] + seed) / 2)
        vertices = np.vstack(faces)
        centre = vertices.mean(axis=0)
        triangles = []
        offset = 0
        for face in faces:
            triangles.extend((offset, offset+k, offset+k+1) for k in range(1, len(face)-1))
            offset += len(face)
        cell = trimesh.Trimesh(vertices=centre + .972*(vertices-centre), faces=triangles)
        cell.fix_normals()
        if not cell.is_watertight:
            raise ValueError('Open grain boundary')
        yield cell


def _part(key, mesh, roughness=.57, metallic=.02):
    return dict(name=key, mesh=mesh, color_key=key, roughness=roughness, metallic=metallic)


def _stack(rng, film):
    width, depth = 3.2, 1.82
    grains = list(_aggregate(rng, [[-1.6, -.91, 0], [1.6, .91, .91]], 154))
    parts = [_part("argyrodite", trimesh.util.concatenate(grains))]
    base = trimesh.creation.box(extents=[width, depth, .60])
    base.apply_translation([0, 0, -.30 - film])
    parts.append(_part("lithium", base, .34, .76))
    if film:
        coating = trimesh.creation.box(extents=[width, depth, film])
        coating.apply_translation([0, 0, -film / 2])
        parts.append(_part("lif", coating, .42))
    return parts


def _particle(rng, state):
    # Sample a shell with a longitudinal window. Interior and exterior share the
    # same angles and the opening reveals the same core.
    n, m = 72, 40
    opening = state == "section"
    lo = .10 if opening else 0.
    hi = 4.60 if opening else 2 * np.pi
    az, el = np.meshgrid(np.linspace(lo, hi, n + 1), np.linspace(0, np.pi, m + 1))
    directions = np.stack([np.cos(az)*np.sin(el), np.sin(az)*np.sin(el), np.cos(el)], axis=-1)
    core = trimesh.creation.icosphere(subdivisions=3, radius=.869)
    grains = []
    for normal in trimesh.creation.icosphere(subdivisions=2).vertices:
        grain = trimesh.creation.icosphere(subdivisions=1, radius=.151)
        grain.vertices *= rng.uniform(.86, 1.06, (len(grain.vertices), 1))
        grain.apply_translation(.836 * normal)
        grains.append(grain)
    parts = [_part("magnetite", trimesh.util.concatenate([core, *grains]), .51, .18)]
    if state == "bare":
        return parts
    # Stitched poles and seam, two radial cut faces. Surface ripples are schematic.
    outer = 1.11 + .018 * np.sin(14*az + 7*el) * np.sin(19*el) * np.sin(el)
    vertices = np.vstack([(directions*outer[:, :, None]).reshape(-1, 3),
                          (directions*1.005).reshape(-1, 3)])
    size = (n + 1) * (m + 1)
    faces = []
    for j in range(m):
        for i in range(n):
            a = j*(n+1) + i
            b = a + n + 1
            faces.extend([[a,b,b+1],[a,b+1,a+1],
                          [a+size,b+1+size,b+size],[a+size,a+1+size,b+1+size]])
        if opening:
            for edge in (0,n):
                a = j*(n+1) + edge
                b = a + n + 1
                faces.extend([[a,b,a+size],[b,b+size,a+size]])
    shell = trimesh.Trimesh(vertices=vertices, faces=faces)
    shell.update_faces(shell.nondegenerate_faces())
    shell.fix_normals()
    parts.append(_part("carbon", shell, .48, .16))
    return parts


def build(params, rng):
    state = params.get("state", "direct")
    if set(params) - {"state"}:
        raise ValueError("Only state is supported")
    if state in ("direct", "interlayer"):
        return {"parts": _stack(rng, .126 if state == "interlayer" else 0.)}
    if state in ("bare", "coated", "section"):
        return {"parts": _particle(rng, state)}
    raise ValueError("Unknown section state")
