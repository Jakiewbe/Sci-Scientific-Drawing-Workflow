"""External CLI Subprocess Geometry Adapter for Sculta (pure-Rust polyhedral CAD engine).

License boundary:
- Sculta is GPL-3.0; `sci_fig` invokes `sculta.exe` strictly across an isolated external CLI
  subprocess (`sculta eval --scene --no-fs --strict --out <tmp.glb> -`) with stdin piping
  (no static linking, zero filesystem access via `--no-fs`, zero TOCTOU).

Coordinate-system parity:
- Sculta models natively in Z-up and exports glTF 2.0 in Y-up (`R_x(-90°)`).
- This adapter applies the exact orthogonal inverse `_YUP_TO_ZUP = R_x(+90°)` on load so all
  parts return in `sci_fig` Z-up local space and project with 0.000000 error under `projection.py`.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from sci_fig._optional_deps import require_optional
from sci_fig.backends.capabilities import find_sculta_bin
from sci_fig.backends.generator_constraints import (
    assert_generator_valid,
    beaker_effective_params,
    core_shell_effective_params,
    hierarchical_porous_effective_params,
    porous_sphere_effective_params,
)

SCULTA_SUPPORTED_GENERATORS = frozenset(
    {
        "core_shell_cutaway",
        "porous_sphere",
        "hierarchical_porous",
        "beaker_liquid",
        "substrate_slab",
    }
)

# Exact orthogonal inverse of geometry_python.py's z_to_y
_YUP_TO_ZUP = np.array(
    [[1.0, 0.0, 0.0, 0.0], [0.0, 0.0, -1.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 0.0, 1.0]],
    dtype=np.float64,
)


def _hex_to_rgb01(hex_color: str) -> Tuple[float, float, float]:
    h = hex_color.lstrip("#")
    return (
        round(int(h[0:2], 16) / 255.0, 4),
        round(int(h[2:4], 16) / 255.0, 4),
        round(int(h[4:6], 16) / 255.0, 4),
    )


def _rgb_tuple_str(hex_color: str) -> str:
    r, g, b = _hex_to_rgb01(hex_color)
    return f"({r:.4f}, {g:.4f}, {b:.4f})"


def eval_sculta_source(
    script_source: str,
    *,
    smooth_deg: float = 32.0,
    timeout_s: float = 15.0,
    strict: bool = True,
    transparent_part_alphas: Optional[Dict[str, float]] = None,
) -> List[Tuple[str, Any, bool]]:
    """Run Sculta CLI on a Sculta-Pipe source string via stdin and return Z-up (name, mesh, is_transparent) parts."""
    sculta = find_sculta_bin()
    if sculta is None:
        raise RuntimeError(
            "SCULTA_NOT_FOUND Sculta binary not found; set SCULTA_BIN or compile vendor/sculta"
        )
    trimesh = require_optional("trimesh", extra="mesh", feature="Sculta CAD mesh loading")

    alpha_overrides = transparent_part_alphas or {}
    with tempfile.TemporaryDirectory(prefix="scifig_sculta_") as td:
        out_glb = Path(td) / "sculta_scene.glb"
        cmd = [
            str(sculta),
            "eval",
            "--scene",
            "--no-fs",
            "--strict" if strict else "--no-strict",
            "--smooth",
            f"{float(smooth_deg):.1f}",
            "--out",
            str(out_glb),
            "-",
        ]
        try:
            proc = subprocess.run(
                cmd,
                input=script_source,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                encoding="utf-8",
                errors="replace",
            )
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(f"SCULTA_TIMEOUT Sculta evaluation exceeded {timeout_s:.1f}s") from exc

        if proc.returncode != 0 or not out_glb.is_file():
            detail = (proc.stderr or proc.stdout or "").strip()[-800:]
            raise RuntimeError(f"SCULTA_EVAL_FAILED exit={proc.returncode}: {detail}")

        loaded = trimesh.load(str(out_glb), force="scene")
        parts: List[Tuple[str, Any, bool]] = []
        for gname, geom in loaded.geometry.items():
            if not isinstance(geom, trimesh.Trimesh) or len(geom.faces) == 0:
                continue
            nodes = loaded.graph.geometry_nodes.get(gname, [])
            node_mat = np.eye(4, dtype=np.float64)
            part_label = str(gname)
            if nodes:
                node_mat, _ = loaded.graph.get(nodes[0])
                part_label = str(nodes[0])
            m = geom.copy()
            # Transform from glTF node-local -> Y-up world -> sci_fig Z-up local space
            m.apply_transform(_YUP_TO_ZUP @ np.asarray(node_mat, dtype=np.float64))

            is_trans = False
            if hasattr(m.visual, "material") and m.visual.material is not None:
                mat = m.visual.material.copy()
                # Check explicit transparency override for optical glass/liquid/coating parts
                ov_alpha = None
                for k, a_val in alpha_overrides.items():
                    if k in part_label.lower() or (mat.name and k in mat.name.lower()):
                        ov_alpha = float(a_val)
                        break
                if ov_alpha is not None and ov_alpha < 0.999:
                    bcf = list(getattr(mat, "baseColorFactor", [1.0, 1.0, 1.0, 1.0]) or [1.0, 1.0, 1.0, 1.0])
                    if len(bcf) == 4:
                        # Normalize 0..255 uint8 if trimesh stored bytes
                        if max(bcf[:3]) > 1.0:
                            bcf = [c / 255.0 for c in bcf]
                        bcf[3] = ov_alpha
                        mat.baseColorFactor = bcf
                    mat.alphaMode = "BLEND"
                    is_trans = True
                else:
                    am = getattr(mat, "alphaMode", None)
                    bcf = getattr(mat, "baseColorFactor", None)
                    if am == "BLEND":
                        is_trans = True
                    elif bcf is not None and len(bcf) == 4:
                        a_raw = float(bcf[3])
                        if (a_raw <= 1.0 and a_raw < 0.99) or (a_raw > 1.0 and a_raw < 253.0):
                            is_trans = True
                m.visual.material = mat
            parts.append((part_label, m, is_trans))

        if not parts:
            raise RuntimeError("SCULTA_EMPTY_SCENE Sculta produced zero triangle meshes")
        return parts


def build_sculta_node_parts(
    node: Dict[str, Any],
    colors: Dict[str, str],
) -> List[Tuple[str, Any, bool]]:
    """Compile a built-in CAD-friendly geometry_node via Sculta pure-Rust CSG."""
    gen = node["generator"]
    p = node.get("params", {})
    seed = int(node.get("seed", 42))
    assert_generator_valid(gen, p)

    if gen not in SCULTA_SUPPORTED_GENERATORS:
        raise ValueError(
            f"SCULTA_UNSUPPORTED_GENERATOR generator '{gen}' cannot use preferred_geometry_backend='sculta'; "
            f"supported built-in CAD generators: {sorted(SCULTA_SUPPORTED_GENERATORS)} (or use a .sculta extension)"
        )

    if gen == "core_shell_cutaway":
        eff = core_shell_effective_params(p)
        r_core = float(eff["core_radius"])
        t_shell = float(eff["shell_thickness"])
        t_outer = float(eff["outer_coating"])
        r_mid = r_core + t_shell
        r_out = r_mid + t_outer
        cut_oct = bool(p.get("cut_octant", True))
        c_core = _rgb_tuple_str(colors.get(p.get("core_color_key", "core_material"), "#C95B3C"))
        c_shell = _rgb_tuple_str(colors.get(p.get("shell_color_key", "carbon_shell"), "#3D5A80"))
        c_coat = _rgb_tuple_str(colors.get(p.get("coating_color_key", "outer_coating"), "#A7D3F5"))

        c_box = round(max(r_core, r_mid, r_out) + 0.5, 4)
        half = round(c_box * 0.5, 4)
        lines = []
        if cut_oct:
            lines.append(f"_cutter = box({c_box}, {c_box}, {c_box}) | move({half}, -{half}, {half})")
        lines.append(f'core = sphere({r_core:.4f}) | mat("core_material", color={c_core}, metallic=0.22, roughness=0.36)')
        if t_shell > 1e-4:
            cut_stmt = " | cut(_cutter)" if cut_oct else ""
            lines.append(
                f'carbon_shell = sphere({r_mid:.4f}) | cut(sphere({r_core + 0.008:.4f})){cut_stmt} '
                f'| mat("carbon_shell", color={c_shell}, metallic=0.10, roughness=0.50)'
            )
        if t_outer > 1e-4:
            inner_r = r_mid + 0.008
            cut_stmt = " | cut(_cutter)" if cut_oct else ""
            lines.append(
                f'outer_coating = sphere({r_out:.4f}) | cut(sphere({inner_r:.4f})){cut_stmt} '
                f'| mat("outer_coating", color={c_coat}, metallic=0.0, roughness=0.12)'
            )
        return eval_sculta_source("\n".join(lines), transparent_part_alphas={"outer_coating": 0.48})

    if gen == "porous_sphere":
        eff = porous_sphere_effective_params(p)
        radius = float(eff["radius"])
        pore_r = float(eff["pore_radius"])
        pore_n = int(eff["pore_count"])
        c_mat = _rgb_tuple_str(colors.get(p.get("color_key", "porous_matrix"), "#2A7B88"))
        rng = np.random.default_rng(seed)
        pts = []
        for _ in range(pore_n):
            v = rng.normal(size=3)
            v /= float(np.linalg.norm(v)) + 1e-12
            d = radius * (0.58 + 0.36 * float(rng.random()))
            pts.append(f"({v[0] * d:.3f}, {v[1] * d:.3f}, {v[2] * d:.3f})")
        script = (
            f"porous_matrix = sphere({radius:.4f})\n"
            f"  | cut(sphere({pore_r:.4f}), at=[{', '.join(pts)}])\n"
            f'  | mat("porous_matrix", color={c_mat}, metallic=0.12, roughness=0.55)\n'
        )
        return eval_sculta_source(script)

    if gen == "hierarchical_porous":
        eff = hierarchical_porous_effective_params(p)
        radius = float(eff["radius"])
        macro_r = float(eff["macro_radius"])
        meso_r = float(eff["meso_radius"])
        macro_n = int(eff["macro_pores"])
        meso_n = int(eff["meso_pores"])
        c_mat = _rgb_tuple_str(colors.get(p.get("color_key", "porous_matrix"), "#2A7B88"))
        rng = np.random.default_rng(seed)
        macro_pts, meso_pts = [], []
        for _ in range(macro_n):
            v = rng.normal(size=3)
            v /= float(np.linalg.norm(v)) + 1e-12
            d = radius * (0.62 + 0.32 * float(rng.random()))
            macro_pts.append(f"({v[0] * d:.3f}, {v[1] * d:.3f}, {v[2] * d:.3f})")
        for _ in range(meso_n):
            v = rng.normal(size=3)
            v /= float(np.linalg.norm(v)) + 1e-12
            d = radius * (0.76 + 0.22 * float(rng.random()))
            meso_pts.append(f"({v[0] * d:.3f}, {v[1] * d:.3f}, {v[2] * d:.3f})")
        script = (
            f"porous_matrix = sphere({radius:.4f})\n"
            f"  | cut(sphere({macro_r:.4f}), at=[{', '.join(macro_pts)}])\n"
            f"  | cut(sphere({meso_r:.4f}), at=[{', '.join(meso_pts)}])\n"
            f'  | mat("porous_matrix", color={c_mat}, metallic=0.12, roughness=0.55)\n'
        )
        return eval_sculta_source(script)

    if gen == "beaker_liquid":
        eff = beaker_effective_params(p)
        r = eff["radius"]
        h = eff["height"]
        wall = eff["wall_thickness"]
        r_in = round(max(0.05, r - wall), 4)
        fill = eff["liquid_fill"]
        liq_h = round(max(0.0, fill * (h - wall - 0.12)), 4)
        c_liq = _rgb_tuple_str(colors.get(p.get("liquid_color_key", "precursor_liquid"), "#4C9BE8"))
        lines = [
            f"beaker_glass = cyl({r:.4f}, {h:.4f}, segs=64)",
            f"  | cut(cyl({r_in:.4f}, {h:.4f}, segs=64), at=(0, 0, {wall:.4f}))",
            '  | mat("beaker_glass", color=(0.88, 0.94, 1.0), metallic=0.0, roughness=0.05)',
        ]
        if liq_h > 0.03:
            lines.extend([
                f"precursor_liquid = cyl({round(max(0.03, r_in - 0.012), 4):.4f}, {liq_h:.4f}, segs=64)",
                f"  | move(0, 0, {round(wall + 0.01, 4):.4f})",
                f'  | mat("precursor_liquid", color={c_liq}, metallic=0.0, roughness=0.10)',
            ])
        lines.extend([
            "stir_bar = cyl(0.052, 0.40, segs=24)",
            "  | rot(0, 90, 0)",
            f"  | move(0, 0, {round(wall + 0.065, 4):.4f})",
            '  | mat("stir_bar", color=(0.95, 0.96, 0.98), metallic=0.0, roughness=0.28)',
        ])
        return eval_sculta_source(
            "\n".join(lines),
            transparent_part_alphas={"beaker_glass": 0.28, "precursor_liquid": 0.72},
        )

    if gen == "substrate_slab":
        sz = p.get("size", [2.2, 2.2, 0.24])
        c_sub = _rgb_tuple_str(colors.get(p.get("color_key", "substrate"), "#5C677D"))
        script = (
            f"substrate = box({float(sz[0]):.4f}, {float(sz[1]):.4f}, {float(sz[2]):.4f})\n"
            f'  | mat("substrate", color={c_sub}, metallic=0.18, roughness=0.45)\n'
        )
        return eval_sculta_source(script, smooth_deg=0.0)

    raise ValueError(f"SCULTA_UNSUPPORTED_GENERATOR {gen}")
