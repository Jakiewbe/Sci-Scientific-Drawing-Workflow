"""Synthetic single-cell atlas. All positions, fractions and expression scores are invented."""
import sys
from pathlib import Path

import numpy as np
from matplotlib.colors import to_rgb
from matplotlib.patches import Rectangle
from scipy.spatial import ConvexHull

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from drawing import Plate, INK, RULE

MUTED = "#535961"
from plots import panel, save, dots

p = Plate(__file__, 170, '10.1038/s41467-022-32283-3')
rng = np.random.default_rng(407)
types = ['Hepatocyte', 'T/NK', 'Myeloid', 'B cells', 'Endothelial', 'Fibroblast']
colors = ['#BC433B', '#176E70', '#D79D28', '#605198', '#5198C9', '#BF7796']
# Score is a single ink with continuous coverage on white. Legend uses the same endpoints.
ramp = ['#E8EAEC', INK]


def expression(values):
    return np.column_stack((np.tile(to_rgb(ramp[1]), (values.size, 1)), .1+.9*values))


for tag, x, y, title in [('a', 6, 5, 'Cell atlas'), ('b', 87, 5, 'Marker expression'),
                         ('c', 6, 95, 'Gene signatures'), ('d', 87, 95, 'Tissue composition (%)   /   Immune cells')]:
    p.text('panel_'+tag, x, y, tag, 12, INK, True)
    p.text('title_'+tag, x+5, y, title, 9.5, INK, True, align='left')

# Six asymmetric islands. Each contains distinct microclusters, shared by panels a and c.
fig, ax = panel(p, 'atlas', (5, 11, 74, 68))
centres = [(46, 16), (39, 42), (15, 20), (11, 35), (60, 36), (65, 12)]
counts = [15, 14, 12, 5, 4, 3]
clouds = []
for i, ((x, y), count) in enumerate(zip(centres, counts)):
    angle = np.linspace(0, 2*np.pi, count, endpoint=False)
    radius = np.sqrt(rng.uniform(.08, 1, count))
    cx = x + np.cos(angle)*radius*[13, 15, 11, 6, 9, 5][i]
    cy = y + np.sin(angle)*radius*[10, 9, 10, 5, 6, 5][i]
    points = []
    for j, (a, b) in enumerate(zip(cx, cy)):
        u, v = rng.normal(0, 1, (2, 46))
        points.extend(zip(a+1.85*u, b+1.35*v+.45*u))
    q = np.asarray(points)
    q = q[((q > 1) & (q < [73, 54])).all(axis=1)]
    clouds.append(q)
    dots(ax, q[:, 0], q[:, 1]*1.22, rng.uniform(.19, .43, len(q)), colors[i], alpha=.86)
    hull = ConvexHull(q)
    outline = q[np.r_[hull.vertices, hull.vertices[0]]]
    ax.plot(outline[:, 0], outline[:, 1]*1.22, lw=.68, color=colors[i], ls=(0, (4, 3)))
save(p, 'atlas', fig)
p.mark('elbow_callout', 'focus', target=dict(ref='atlas', at=[.555, .255]), end=[36, 13],
       side='left', text='Hepatocyte', color=INK, dot=True, halo=True, font_size_pt=7.8)
p.line('axis1', 7, 76, 16, 76, MUTED, .6, True)
p.line('axis2', 7, 76, 7, 67, MUTED, .6, True)
p.text('embedding', 23, 76, 't-SNE', 7.5, MUTED)
p.mark('legend', 'classes', pos=[7, 83], font_size_pt=7.8,
       entries=[dict(kind='circle', label=n, color=c) for n, c in zip(types, colors)])

# The three non-immune and three immune lineages have separate denominators in panel d.
genes = ['ALB', 'SERPINA1', 'HNF4A', 'EPCAM', 'CD3D', 'CD3E', 'NKG7', 'CD68', 'CD14',
         'CD163', 'CLEC4C', 'KIT', 'IGHG1', 'JCHAIN', 'CD79A', 'VWF', 'PECAM1', 'FCGR2B',
         'ACTA2', 'COL1A1', 'COL1A2']
rows = [4, 3, 5, 3, 3, 3]
fig, ax = panel(p, 'matrix', (100, 11, 62, 68))
w, h = 61/53, 67/len(genes)
gx, gy = np.meshgrid(np.arange(53), np.arange(len(genes)))
specific = np.repeat(np.arange(6), rows)[:, None] == np.repeat(np.arange(6), counts)
score = np.where(specific, rng.uniform(.2, 1, gx.shape), rng.beta(.48, 10, gx.shape)*.65)
freq = np.where(specific, rng.uniform(.13, 1, gx.shape), .06)
dots(ax, .5+(gx.ravel()+.5)*w, .5+(gy.ravel()+.5)*h, .53*np.sqrt(freq.ravel()), expression(score.ravel()), alpha=None)
for i, col in enumerate(colors):
    x, y = sum(counts[:i])*w+.5, sum(rows[:i])*h+.5
    ax.add_patch(Rectangle((x, y), counts[i]*w, rows[i]*h, fc='none', ec=col, lw=.75, ls='--'))
    ax.plot([x, x+counts[i]*w], [67.8]*2, lw=1, color=col)
save(p, 'matrix', fig)
for i, gene in enumerate(genes):
    p.text('marker'+str(i), 99, 11.5+(i+.5)*h, gene, 7.1, INK, align='right')
p.text('clusters', 131, 82, '53 cell clusters', 7.6)
p.mark('colorbar', 'expression', pos=[166, 19], w_mm=3.3, h_mm=20, stops=ramp, title='Score',
       ticks=[dict(value=t, label=str(t)) for t in (0, .5, 1)], font_size_pt=7.5)
p.text('fraction', 171, 44, 'Cells (%)', 7.5)
for i, percent in enumerate((25, 50, 100)):
    p.mark('ring', 'size'+str(i), pos=[167.7, 49+5*i], r=.53*np.sqrt(percent/100).item(),
           fill=INK, fill_opacity=1, width_pt=.2, color=INK)
    p.text('percent'+str(i), 173.5, 49+5*i, str(percent), 7.4)

fig, ax = panel(p, 'signatures', (5, 101, 75, 53))
for i, gene in enumerate(['ALB', 'CD3D', 'CD68', 'IGHG1', 'VWF', 'ACTA2']):
    x, y = i%3*25, i//3*27
    p.text('gene'+str(i), 17.5+x, 102.8+y, gene, 8.1, INK, True)
    for j, cloud in enumerate(clouds):
        q = cloud[::4]
        level = rng.uniform(.38, 1, len(q)) if i==j else rng.uniform(.02, .17, len(q))
        dots(ax, x+.6+q[:, 0]*.32, y+4.8+q[:, 1]*.36, .29, expression(level), alpha=None)
save(p, 'signatures', fig)
p.mark('colorbar', 'score', pos=[25, 154.5], w_mm=40, h_mm=1.7, orientation='horizontal',
       stops=ramp, ticks=[dict(value=t, label=s) for t, s in [(0, 'Low'), (.5, 'Mid'), (1, 'High')]],
       font_size_pt=7.4)

fig, ax = panel(p, 'fractions', (93, 104, 85, 53))
groups = [('NTL', 7), ('PT', 9), ('PVTT', 3), ('MLN', 2)]
for y, order in [(1, [3, 2, 1]), (30, [5, 4, 0])]:
    for frac in (0, .5, 1):
        yy = y+22*(1-frac)
        ax.plot([0, 85], [yy, yy], lw=.46, color=RULE, zorder=-1)
        p.text(f'axis_{y}_{int(frac*100)}', 91.5, 104+yy, str(int(frac*100)), 7.2, align='right')
    x = .5
    for g, (name, count) in enumerate(groups):
        if y==1:
            p.text('group'+str(g), 93+x+count*1.83, 101, name, 7.6, INK, True)
        for j in range(count):
            base = y+22
            rates = rng.dirichlet([1.1, 1.4+g*.65, 3.8 if y==1 else 2.3])
            for share, idx in zip(rates, order):
                base -= share*22
                ax.add_patch(Rectangle((x, base), 3.32, share*22, fc=colors[idx], ec='none'))
            x += 3.66
        x += 2.25
save(p, 'fractions', fig)
p.text('immune', 135, 130.5, 'Non-immune compartment', 7.6, MUTED)
p.text('samples', 135, 159.5, 'One bar per synthetic sample', 7.6, MUTED)
p.line('rule', 5, 163, 178, 163)
p.text('note', 91.5, 166.5, 'Schematic reproduction   •   Simulated coordinates, marker scores and cell fractions. No patient data.', 8, MUTED)
p.save()

