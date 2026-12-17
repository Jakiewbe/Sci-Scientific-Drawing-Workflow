# `sci-fig` 6-Scene Ray-Tracing Benchmark

`benchmarks/cycles_vs_ospray_6scenes.py` reproduces the canonical 6 scientific benchmark scenes directly from tracked `examples/*.figure.json` definitions using formal `sci_fig` APIs:

1. `01_crystal` — Perovskite alpha-CsPbI3 crystal (repeating geometry & gaps)
2. `02_layered` — Wrinkled N-Graphene nanosheets (thin layers & contours)
3. `03_catalysis` — Ni-N4/C catalytic site ball-and-stick (specular & shadow)
4. `04_transparent` — Glass beaker & precursor liquid (refractive transparency)
5. `05_porous` — Hierarchical porous sphere cutaway (complex internal occlusion)
6. `06_device_stack` — Exploded perovskite solar cell stack (glass + dielectric + metal)

## Usage

```bash
# Run all 6 scenes across both Cycles (bpy/Blender) and Intel OSPRay 3.2 CPU:
.venv/Scripts/python.exe benchmarks/cycles_vs_ospray_6scenes.py

# Quick single-scene check:
.venv/Scripts/python.exe benchmarks/cycles_vs_ospray_6scenes.py --scenes 01_crystal --samples 8 --skip-missing
```

Outputs are written under `benchmarks/out/` (gitignored) with `benchmark_summary.json` recording wall latency, RSS memory, `smooth_noise_mad`, `edge_hf_ratio`, `silhouette_iou`, `edge_f1`, and foreground PSNR.
