"""Seeded aggregate and conformal shell. Coordinates are schematic drawing units."""
import numpy as np
import trimesh


def _directions(n, m):
    a, b = np.meshgrid(np.linspace(0., 2*np.pi, n+1), np.linspace(0., np.pi, m+1))
    return np.column_stack([(np.cos(a)*np.sin(b)).ravel(),
                            (np.sin(a)*np.sin(b)).ravel(), np.cos(b).ravel()])


def _surface(n, m):
    rows, cols = np.indices((m, n))
    a = (rows*(n+1) + cols).ravel()
    b = a+n+1
    return np.vstack([np.column_stack([a, b, b+1]), np.column_stack([a, b+1, a+1])])


def _part(key, points, faces):
    mesh = trimesh.Trimesh(vertices=points, faces=faces)
    mesh.update_faces(mesh.nondegenerate_faces())
    if not mesh.is_volume:
        raise ValueError("Invalid aggregate or shell winding")
    return dict(name=key, color_key=key, mesh=mesh, metallic=.12, roughness=.54)


def _relief(d, phases, sites, widths):
    x, y, z = d.T
    # Long-wavelength distortion is shared by the core and both shell walls.
    radius = (.85 + .044*np.sin(4*x + 3*z + phases[0])*np.cos(5*y + phases[1])
              + .038*np.sin(5*y - 3*z + phases[2]) + .028*(x*x - z*z))
    # Upper envelope of differently sized, overlapping crystallites.
    relief = np.zeros(len(d))
    for site, width in zip(sites, widths):
        dist2 = 2*(1 - d @ site)
        relief = np.maximum(relief, .57*width - .66*dist2/width)
    return radius, relief


def build(params, rng):
    state = params.get("state", "section")
    if set(params) - {"state"} or state not in ("bare", "coated", "section"):
        raise ValueError("Expected bare, coated or section")
    phases = rng.uniform(0, 2*np.pi, 3)
    sites = rng.normal(size=(345, 3))
    sites /= np.linalg.norm(sites, axis=1)[:, None]
    widths = rng.uniform(.082, .206, len(sites))
    n, m = 176, 96
    d = _directions(n, m)
    radius, relief = _relief(d, phases, sites, widths)
    x, y, z = d.T
    roughness = .013*np.sin(48*x+11*y)*np.sin(37*y-29*z)*np.cos(21*x+39*z)
    points = d * (radius + relief + roughness)[:, None]
    parts = [_part("magnetite", points, _surface(n, m))]
    if state == "bare":
        return {"parts": parts}

    n, m = 96, 62
    window = state == "section"
    d = _directions(n, m)
    radius, relief = _relief(d, phases, sites, widths)
    # Follow grain peaks more closely on the inner wall. Vary the outer
    # relief independently of the opening.
    x, y, z = d.T
    inner = radius + .059 + .77*relief
    outer = radius + .182 + .39*relief + .012*np.cos(7*x+3*y)*np.sin(8*z+phases[1])
    walls = np.stack([d*outer[:, None], d*inner[:, None]]).reshape(2, m+1, n+1, 3)
    if window:
        # Keep the original longitudes and wall vertices outside the opening.
        walls = walls[:, :, 2:73, :]
        n = walls.shape[2]-1
    points = walls.reshape(-1, 3)
    faces = _surface(n, m)
    offset = (n+1)*(m+1)
    faces = np.vstack([faces, faces[:, ::-1]+offset])
    if window:
        for edge in (0, n):
            a = np.arange(m)*(n+1)+edge
            b = a+n+1
            wall = np.vstack([np.column_stack([a, a+offset, b]),
                              np.column_stack([b, a+offset, b+offset])])
            faces = np.vstack([faces, wall if edge == 0 else wall[:, ::-1]])
    parts.append(_part("carbon", points, faces))
    return {"parts": parts}
