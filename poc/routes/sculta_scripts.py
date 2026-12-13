"""Route A: Sculta-Pipe scripts for T01-T04 to empirically test Sculta's modeling boundaries."""
from __future__ import annotations

from typing import Dict


def get_sculta_script(case_id: str, params: Dict | None = None) -> str:
    params = params or {}
    if case_id == "T01":
        r = float(params.get("radius", 0.72))
        h = float(params.get("height", 1.65))
        wall = float(params.get("wall_thickness", 0.06))
        r_in = round(r - wall, 4)
        liq_h = round(wall + float(params.get("liquid_fill", 0.62)) * (h - wall - 0.15), 4)
        # Watertight hollow beaker + inner liquid body + stir bar
        return f"""
beaker = cyl({r}, {h}, segs=64)
  | cut(cyl({r_in}, {h}), at=(0, 0, {wall}))
  | mat("beaker_glass", color=(0.85, 0.93, 1.0), metallic=0.0, roughness=0.06)

liquid = cyl({round(r_in - 0.01, 4)}, {round(liq_h - wall, 4)}, segs=64)
  | move(0, 0, {round(wall + 0.01, 4)})
  | mat("precursor_liquid", color=(0.30, 0.61, 0.91), metallic=0.0, roughness=0.12)

stir = cyl(0.055, 0.42, segs=24)
  | rot(0, 90, 0)
  | move(0, 0, {round(wall + 0.07, 4)})
  | mat("stir_bar", color=(0.95, 0.96, 0.98), metallic=0.0, roughness=0.28)
""".strip()

    if case_id == "T02":
        r_core = float(params.get("core_radius", 0.52))
        t_shell = float(params.get("shell_thickness", 0.24))
        t_outer = float(params.get("outer_coating", 0.12))
        r_mid = round(r_core + t_shell, 4)
        r_out = round(r_mid + t_outer, 4)
        c = round(r_out + 0.4, 4)
        half = round(c / 2.0, 4)
        # Core + octant-cutaway middle carbon shell + outer protective shell (_cutter omitted by --scene)
        return f"""
_cutter = box({c}, {c}, {c}) | move({half}, -{half}, {half})

core = sphere({r_core})
  | mat("core_fe3o4", color=(0.79, 0.36, 0.24), metallic=0.25, roughness=0.38)

shell_mid = sphere({r_mid})
  | cut(sphere({round(r_core + 0.01, 4)}))
  | cut(_cutter)
  | mat("shell_carbon", color=(0.24, 0.35, 0.50), metallic=0.1, roughness=0.52)

shell_out = sphere({r_out})
  | cut(sphere({round(r_mid + 0.01, 4)}))
  | cut(_cutter)
  | mat("outer_coating", color=(0.62, 0.77, 0.91), metallic=0.0, roughness=0.15)
""".strip()

    if case_id == "T03":
        # Test Sculta boundary on multi-hole random porous sphere (14 seeded cuts)
        import numpy as np

        rng = np.random.default_rng(int(params.get("seed", 42)))
        radius = float(params.get("radius", 0.85))
        pore_r = float(params.get("pore_radius", 0.19))
        pore_n = int(params.get("pore_count", 24))
        pts = []
        for _ in range(pore_n):
            v = rng.normal(size=3)
            v /= np.linalg.norm(v) + 1e-12
            d = radius * (0.55 + 0.38 * rng.random())
            pts.append(f"({v[0]*d:.3f}, {v[1]*d:.3f}, {v[2]*d:.3f})")
        pts_str = ", ".join(pts)
        return f"""
porous = sphere({radius})
  | cut(sphere({pore_r}), at=[{pts_str}])
  | mat("porous_sphere", color=(0.16, 0.44, 0.50), metallic=0.12, roughness=0.58)
""".strip()

    if case_id == "T04":
        # Sculta has no freeform heightfield wrinkle op; approximate stacked flat/beveled plates to test boundary
        return """
s0 = box(1.75, 1.75, 0.032) | bevel(0.01) | move(0, 0, -0.36) | mat("sheet0", color=(0.23, 0.43, 0.65), metallic=0.35, roughness=0.32)
s1 = box(1.75, 1.75, 0.032) | bevel(0.01) | rot(3, -2, 12) | move(0.04, -0.03, -0.12) | mat("sheet1", color=(0.30, 0.55, 0.61), metallic=0.35, roughness=0.32)
s2 = box(1.75, 1.75, 0.032) | bevel(0.01) | rot(-2, 4, -9) | move(-0.03, 0.04, 0.12) | mat("sheet2", color=(0.37, 0.61, 0.54), metallic=0.35, roughness=0.32)
s3 = box(1.75, 1.75, 0.032) | bevel(0.01) | rot(2, -3, 7) | move(0.02, 0.02, 0.36) | mat("sheet3", color=(0.17, 0.32, 0.47), metallic=0.35, roughness=0.32)
""".strip()

    raise ValueError(f"Route A Sculta script not applicable for {case_id}")
