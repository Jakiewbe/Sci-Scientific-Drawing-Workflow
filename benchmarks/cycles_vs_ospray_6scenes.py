"""Canonical 6-scene quantitative benchmark comparing Cycles (bpy/Blender) vs Intel OSPRay 3.2 CPU.

Builds all 6 representative scientific scenes directly from tracked `examples/*.figure.json` specs
using `sci_fig` formal APIs, renders each available backend, and computes single-image noise/sharpness
gates plus cross-backend silhouette IoU, edge F1, PSNR, and Laplacian high-frequency ratios.
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sci_fig.backends.capabilities import probe_capabilities
from sci_fig.backends.geometry_python import build_scene_group_glb
from sci_fig.backends.lookdev import resolve_lookdev
from sci_fig.backends.render_engines import render_with_blender_cpu, shutdown_persistent_workers
from sci_fig.backends.render_ospray import render_scene_ir_with_ospray, shutdown_ospray_runtimes
from sci_fig.backends.render_scene_ir import build_render_scene_ir
from sci_fig.validation.render_audit import audit_single_render_png, compare_render_fidelity

SCENE_DEFS: List[Dict[str, Any]] = [
    {
        "scene_id": "01_crystal",
        "title": "Perovskite alpha-CsPbI3 Crystal (Repeating Geometry & Gaps)",
        "ir_file": "perovskite_materials_v3.figure.json",
        "group_id": "grp_crystal",
        "resolution": [768, 768],
        "allow_extensions": True,
        "lookdev_override": None,
    },
    {
        "scene_id": "02_layered",
        "title": "Wrinkled N-Graphene Nanosheets (Thin Layers & Contours)",
        "ir_file": "electrocatalysis_nanosheet.figure.json",
        "group_id": "grp_ng",
        "resolution": [768, 768],
        "allow_extensions": False,
        "lookdev_override": {"preset": "calibrated_materials", "exposure": 0.22, "world_strength": 0.88},
    },
    {
        "scene_id": "03_catalysis",
        "title": "Ni-N4/C Catalytic Site Ball-and-Stick (Specular & Shadow)",
        "ir_file": "catalysis_nature_3d_v3.figure.json",
        "group_id": "grp_site_3d",
        "resolution": [800, 720],
        "allow_extensions": True,
        "lookdev_override": None,
    },
    {
        "scene_id": "04_transparent",
        "title": "Glass Beaker & Liquid (Refractive Transparency)",
        "ir_file": "fe3o4_lif_multiscale.figure.json",
        "generator_hint": "beaker_liquid",
        "resolution": [768, 768],
        "allow_extensions": False,
        "lookdev_override": {"preset": "calibrated_materials", "exposure": 0.20, "world_strength": 0.90},
    },
    {
        "scene_id": "05_porous",
        "title": "Hierarchical Porous Sphere Cutaway (Complex Occlusion)",
        "ir_file": "electrocatalysis_nanosheet.figure.json",
        "group_id": "grp_hpc",
        "resolution": [768, 768],
        "allow_extensions": False,
        "lookdev_override": {"preset": "calibrated_materials", "exposure": 0.22, "world_strength": 0.88},
    },
    {
        "scene_id": "06_device_stack",
        "title": "Exploded Perovskite Solar Cell Stack (Glass + Dielectric + Metal)",
        "ir_file": "perovskite_materials_v3.figure.json",
        "group_id": "grp_device",
        "resolution": [720, 784],
        "allow_extensions": True,
        "lookdev_override": None,
    },
]


def _resolve_scene(defn: Dict[str, Any]) -> Dict[str, Any]:
    ir = json.loads((EXAMPLES / defn["ir_file"]).read_text(encoding="utf-8"))
    obj_map = {o["object_id"]: o for o in ir["geometry_nodes"]}
    ent_map = {e["id"]: e for e in ir["scientific_entities"]}
    ev_map = {e["id"]: e for e in ir["evidence"]}
    ext_map = {e["ext_id"]: e for e in ir.get("extensions", [])} if ir.get("extensions") else None
    colors = dict(ir["visual_direction"]["color_semantics"])

    if "group_id" in defn:
        grp = copy.deepcopy(next(g for g in ir["scene_groups"] if g["group_id"] == defn["group_id"]))
    else:
        hint = defn["generator_hint"]
        oid = next(o["object_id"] for o in ir["geometry_nodes"] if o["generator"] == hint)
        grp = copy.deepcopy(next(g for g in ir["scene_groups"] if oid in g["member_object_ids"]))

    grp["camera"]["resolution"] = list(defn["resolution"])
    vd_ld = defn["lookdev_override"] if defn["lookdev_override"] is not None else ir.get("visual_direction", {}).get("lookdev")
    resolved_ld = resolve_lookdev(vd_ld, grp.get("lighting"))
    return {
        "defn": defn,
        "group": grp,
        "obj_map": obj_map,
        "ent_map": ent_map,
        "ev_map": ev_map,
        "ext_map": ext_map,
        "colors": colors,
        "lookdev": resolved_ld,
    }


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="6-scene Cycles vs Intel OSPRay quantitative benchmark")
    ap.add_argument("--scenes", default="all", help="Comma-separated scene IDs or 'all'")
    ap.add_argument("--backends", default="cycles,ospray", help="Comma-separated backends: cycles,ospray")
    ap.add_argument("--quality", default="publication", choices=["publication", "draft"])
    ap.add_argument("--samples", type=int, default=None, help="Optional SPP override")
    ap.add_argument("--out-dir", type=Path, default=ROOT / "benchmarks" / "out")
    ap.add_argument("--skip-missing", action="store_true", help="Skip missing backend instead of failing")
    args = ap.parse_args(argv)

    want_scenes = {s.strip() for s in args.scenes.split(",") if s.strip()} if args.scenes != "all" else {d["scene_id"] for d in SCENE_DEFS}
    want_backends = [b.strip().lower() for b in args.backends.split(",") if b.strip()]
    caps = probe_capabilities()

    avail_map = {
        "cycles": bool(caps["render"]["blender_cpu"]["available"]),
        "ospray": bool(caps["render"]["ospray_cpu"]["available"]),
    }
    active_backends: List[str] = []
    for bk in want_backends:
        if bk not in avail_map:
            raise SystemExit(f"Unknown backend {bk!r}; expected cycles|ospray")
        if not avail_map[bk]:
            if args.skip_missing:
                print(f"SKIP backend '{bk}' (not installed)")
                continue
            raise SystemExit(f"Backend '{bk}' is unavailable. Run `sci-fig install-runtime {'bpy' if bk == 'cycles' else 'ospray'}` or pass --skip-missing.")
        active_backends.append(bk)

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    summary: Dict[str, Any] = {
        "quality": args.quality,
        "samples_override": args.samples,
        "backends": active_backends,
        "scenes": {},
    }

    try:
        for defn in SCENE_DEFS:
            sid = defn["scene_id"]
            if sid not in want_scenes:
                continue
            sc = _resolve_scene(defn)
            s_dir = out_dir / sid
            s_dir.mkdir(parents=True, exist_ok=True)
            glb_p = s_dir / "scene.glb"
            mesh_meta = build_scene_group_glb(
                sc["group"],
                sc["obj_map"],
                sc["ent_map"],
                sc["ev_map"],
                sc["colors"],
                glb_p,
                base_dir=EXAMPLES,
                ext_map=sc["ext_map"],
                allow_extensions=bool(defn["allow_extensions"]),
                trust_mode="cli",
            )

            sc_res: Dict[str, Any] = {
                "title": defn["title"],
                "resolution": defn["resolution"],
                "mesh_meta": mesh_meta,
                "renders": {},
                "fidelity_vs_cycles": {},
            }

            rgba_by_bk: Dict[str, np.ndarray] = {}
            for bk in active_backends:
                out_png = s_dir / f"{bk}.png"
                t0 = time.perf_counter()
                if bk == "cycles":
                    rmeta = render_with_blender_cpu(
                        glb_p,
                        sc["group"]["camera"],
                        out_png,
                        samples=args.samples,
                        shadow_catcher_z=sc["group"].get("shadow_catcher_z"),
                        lookdev=sc["lookdev"],
                        quality=args.quality,
                    )
                else:
                    sir = build_render_scene_ir(
                        sc["group"],
                        sc["obj_map"],
                        sc["ent_map"],
                        sc["ev_map"],
                        sc["colors"],
                        lookdev=sc["lookdev"],
                        glb_path=glb_p,
                        base_dir=EXAMPLES,
                        quality=args.quality,
                        samples=args.samples,
                        prefer_analytic=True,
                        ext_map=sc["ext_map"],
                        allow_extensions=bool(defn["allow_extensions"]),
                        trust_mode="cli",
                    )
                    rmeta = render_scene_ir_with_ospray(sir, out_png)
                wall_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                issues, stats = audit_single_render_png(out_png, f"{sid}_{bk}")
                rgba = np.asarray(Image.open(out_png).convert("RGBA"), dtype=np.uint8)
                rgba_by_bk[bk] = rgba
                sc_res["renders"][bk] = {
                    "wall_ms": wall_ms,
                    "render_meta": rmeta,
                    "audit_stats": stats,
                    "audit_issue_codes": [i["code"] for i in issues],
                }
                print(
                    f"[{sid}] {bk:7s} wall={wall_ms:7.1f}ms mad={stats.get('smooth_noise_mad')} "
                    f"hf={stats.get('edge_hf_ratio')} issues={[i['code'] for i in issues]}"
                )

            if "cycles" in rgba_by_bk and "ospray" in rgba_by_bk:
                fid = compare_render_fidelity(rgba_by_bk["cycles"], rgba_by_bk["ospray"])
                sc_res["fidelity_vs_cycles"]["ospray"] = fid
                print(
                    f"[{sid}] fidelity ospray vs cycles: iou={fid['silhouette_iou']} edge_f1={fid['edge_f1']} "
                    f"psnr={fid['fg_psnr_db']}dB"
                )
            summary["scenes"][sid] = sc_res
    finally:
        shutdown_persistent_workers()
        shutdown_ospray_runtimes()

    sum_path = out_dir / "benchmark_summary.json"
    sum_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved benchmark summary to {sum_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
