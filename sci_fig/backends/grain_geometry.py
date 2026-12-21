"""Disc-clipped Lloyd cells and routes on their shared edges (unit radius)."""
from collections import Counter, defaultdict
from functools import lru_cache
from heapq import heappop, heappush
from math import cos, dist, hypot, sin, tau
from random import Random


def centroid(poly):
    weighted = [(x*u-y*t, x+t, y+u) for (x,y),(t,u) in zip(poly, poly[1:]+poly[:1])]
    area = 3 * sum(a for a, _, _ in weighted)
    return tuple(sum(v[0]*v[i] for v in weighted)/area for i in (1, 2))


def _cell(site, sites):
    # Inscribe the disc for native DrawingML freeforms (sagitta < .006 mm at 18 mm).
    poly = [(cos(i*tau/128), sin(i*tau/128)) for i in range(128)]
    x, y = site
    for a, b in sites:
        if (x,y) == (a,b):
            continue
        def side(p):
            return (p[0]-(a+x)/2)*(a-x) + (p[1]-(y+b)/2)*(b-y)
        clipped = []
        for p, q in zip(poly, poly[1:]+poly[:1]):
            u, v = side(p), side(q)
            if u <= 0:
                clipped.append(p)
            if (u < 0 < v) or (v < 0 < u):
                clipped.append(tuple(i + (j-i)*u/(u-v) for i,j in zip(p,q)))
        poly = clipped
    return tuple((round(a, 9), round(b, 9)) for a,b in poly)


def _shortest(graph, start, blocked=None):
    queue = [(0., (start,))]
    seen = set()
    while queue:
        length, path = heappop(queue)
        p = path[-1]
        if p in seen:
            continue
        seen.add(p)
        if len(path) > 1 and len(graph[p]) == 1:
            yield length, path
        for q in graph[p]:
            if q not in seen and {p, q} != blocked:
                heappush(queue, (length+dist(p,q), (*path,q)))


def _routes(cells):
    edges = Counter(tuple(sorted((p,q))) for cell in cells for p,q in zip(cell,cell[1:]+cell[:1]))
    graph = defaultdict(list)
    for (p,q), count in edges.items():
        if count == 2:
            graph[p].append(q)
            graph[q].append(p)
    paths = []
    for start in graph:
        if len(graph[start]) == 1 and start[1] < -.35:
            for length, path in _shortest(graph, start):
                end = path[-1]
                if end[1] > .35 and (len(cells) < 5 or end[0] < 0):
                    paths.append((length, path))
    if not paths:
        raise ValueError("No suitable boundary route")
    fast = min(paths)
    # Divert each edge in turn, retaining connected simple detours only.
    for p, q in zip(fast[1], fast[1][1:]):
        for length, path in _shortest(graph, fast[1][0], {p,q}):
            if path[-1] == fast[1][-1]:
                paths.append((length,path))
    slow = [p for p in paths if p[0] > fast[0]+.03 and (len(cells)<5 or 6 <= len(p[1]) <= 7)]
    if not slow or (len(cells)>=5 and not 4 <= len(fast[1]) <= 5):
        raise ValueError("No suitable boundary route")
    return fast[1], max(slow)[1]


def _cells(n, seed):
    rng = Random(seed)
    sites = []
    while len(sites)<n:
        p = rng.uniform(-1,1), rng.uniform(-1,1)
        if hypot(*p)<1:
            sites.append(p)
    for _ in range(2):
        sites = [centroid(_cell(p,sites)) for p in sites]
    return tuple(_cell(p,sites) for p in sites)



@lru_cache(maxsize=10)
def mosaic(n):
    # Art-directed seeds keep labels clear, with a short path and a tortuous alternative.
    seed = (25, 80, 92, 78, 4, 130, 130, 136, 136, 130)[n-3]
    cells = _cells(n, seed)
    fast, slow = _routes(cells)
    return cells, {"fast": fast, "slow": slow, "none": ()}
