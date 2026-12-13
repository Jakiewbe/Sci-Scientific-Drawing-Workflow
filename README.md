# sci-fig — Agent-Native Scientific Illustration Infrastructure

**Agent-native, scientific-semantics-driven, reproducible, and editable scientific illustration infrastructure** designed to run cleanly even on CPU-only laptops.

Rather than wrapping a text-to-image generator or locking into a single 3D engine, `sci-fig` separates:
1. **Scientific Semantics & Visual Direction** (AI Agent + modular Design Skills in [`skills/`](skills/))
2. **Backend-Agnostic Figure IR v1** ([`sci_fig/ir/schema_v1.json`](sci_fig/ir/schema_v1.json)) with 3-tier scientific evidence tracking (`data_derived` / `schematic` / `hypothetical`)
3. **Decoupled Geometry & Render Backends** (`Python Mesh`, `ASE` CIF crystallography, `Blender Cycles CPU + OIDN`, `Jolteon CPU`, and native `2D Vector`)
4. **Deterministic Hybrid Compositor** producing layered editable `SVG`, native editable `PPTX` (real text, sub/superscripts, bound connectors, vector shapes), and persistent `figure.project/` bundles.

---

## Real Verified Outputs (Phase 1 Multiscale Example)

Same scientific `Figure IR v1` ([`examples/fe3o4_lif_multiscale.figure.json`](examples/fe3o4_lif_multiscale.figure.json)) compiled deterministically into **3D Hybrid** (PowerPoint COM export top, Chrome SVG render bottom) and **2D Native Vector** (PowerPoint COM export):

### Hybrid 3D (`--backend auto --samples 20`, CPU-only, 33.15 s fresh / 0.33 s cached)
![Hybrid 3D PowerPoint and Chrome SVG Preview](examples/out_multiscale_3d.project/qa_phase1_ppt_and_chrome.jpg)

### Native 2D Vector (`--backend vector2d`, 0.09 s)
![Native 2D Vector PowerPoint Preview](examples/out_multiscale_2d.project/qa_phase1_2d_ppt.jpg)

---

## Core Architecture

```text
User Prompt / Methods / CIF Data
        │
        ▼
[L1] Scientific Semantics + [L2] Visual Direction  (Agent + modular skills/)
        │
        ▼
[L3] Figure IR v1  (Entities, Relations, 3-Tier Evidence + SHA-256, Scene Graph, Anchors, Locks)
        │
        ├── Geometry Backends: Python Mesh / ASE CIF / Sculta / Blender
        ├── Render Backends:   Blender Cycles CPU (OIDN) / Jolteon CPU (opaque) / Native 2D Vector
        │
        ▼
[L4] Hybrid Compositor & Hard Layout Guards  (T_object 3D->2D anchors, leader/badge/overlap guards)
        │
        ▼
[L5] Reproducible Delivery: figure_editable.svg + figure_editable.pptx + figure.project/
```

### Key Safeguards Implemented in Phase 1
- **3-Tier Scientific Evidence SSOT**: Enforces monotonic evidence bounds (`data_derived > schematic > hypothetical`), SHA-256 checksum verification on scientific data files (`.cif`, etc.), automatic dashed arrows on `hypothetical` links, consistent SVG/PPTX badges (`Data` / `Schematic` / `Proposed`), and certainty-overclaim phrasing rejection.
- **Exact 3D-to-2D Anchor Projection**: True `T_object` (`translate` / `rotate_deg` / `scale`) + Z-up camera projection verified against Blender's `world_to_camera_view` Oracle (`max_err = 0.000000` across all 4 anchors).
- **Tamper-Resistant Incremental Builds**: Content-addressed asset cache (`assets/{group_id}_{hash}.png`), out-of-band `.locks.json` lock enforcement (`sci-fig unlock`), PNG `tEXt` host-path/timestamp stripping, and hard fail-fast layout checks (text overlap, leader-vs-badge & leader-vs-leader crossings, minimum font size).
- **Modular Design Skills (7 modules)**:
  - [`skills/scientific-semantics/SKILL.md`](skills/scientific-semantics/SKILL.md)
  - [`skills/visual-narrative-composition/SKILL.md`](skills/visual-narrative-composition/SKILL.md)
  - [`skills/semantic-color-lookdev/SKILL.md`](skills/semantic-color-lookdev/SKILL.md)
  - [`skills/reference-analysis/SKILL.md`](skills/reference-analysis/SKILL.md)
  - [`skills/typography-chem-notation/SKILL.md`](skills/typography-chem-notation/SKILL.md)
  - [`skills/publication-compliance/SKILL.md`](skills/publication-compliance/SKILL.md)
  - [`skills/figure-critique-compliance/SKILL.md`](skills/figure-critique-compliance/SKILL.md)
- **Deterministic L1–L5 Visual & Publication QA**: Machado 2009 Deuteranopia/Protanopia CVD collision checks, WCAG contrast, pixel-level border-clip/exposure/alpha auditing, journal column presets (`nature_*`, `science_*`, `acs_*`, `ieee_*`), and quantitative reference figure grammar extraction (`sci-fig audit` / `sci-fig analyze-ref`).

---

## Quickstart

```bash
# 1. Install in editable mode (Python >= 3.10)
pip install -e .

# 2. Probe local render & geometry capabilities
sci-fig probe

# 3. Validate a Figure IR v1 specification
sci-fig validate examples/fe3o4_lif_multiscale.figure.json

# 4. Build Hybrid 3D (SVG + native PPTX + figure.project/)
sci-fig build examples/fe3o4_lif_multiscale.figure.json \
  --out-dir examples/out_multiscale_3d.project \
  --backend auto --samples 20

# 5. Switch the exact same Figure IR to Native 2D Vector
sci-fig build examples/fe3o4_lif_multiscale.figure.json \
  --out-dir examples/out_multiscale_2d.project \
  --backend vector2d

# 6. Audit L1-L5 scientific, CVD color, render framing & journal compliance
#    (Run step 4 `sci-fig build` first on a fresh clone since heavy assets/*.png are gitignored)
sci-fig audit examples/out_multiscale_3d.project --journal custom --base-dir .

# 7. Extract quantitative design grammar from a reference figure image
sci-fig analyze-ref examples/out_multiscale_2d.project/qa_phase1_2d_ppt.jpg

# 8. Run unit, guard, and Phase 2 QA regression suites
python tests/test_phase1_suite.py
python tests/test_phase2_suite.py
```

---

## Documentation & Roadmap

- Architecture Blueprint: [`docs/architecture_v2.md`](docs/architecture_v2.md)
- Phase 0 Windows CPU Benchmark Report (Sculta / Jolteon / Blender / Python Mesh): [`docs/poc_report.md`](docs/poc_report.md)
- Upstream Capability Matrix: [`docs/upstream_capability_matrix.md`](docs/upstream_capability_matrix.md)

| Phase | Milestone | Status |
|---|---|---|
| Phase 0 | Windows x64 CPU controlled PoC (T01–T07, E1–E8, Routes A–D) | Completed & Verified |
| Phase 1 | Formal `sci_fig` package, Figure IR v1, multi-member `scene_group`, 4 Design Skills, CLI | Completed & Verified |
| Phase 2 | L1–L5 Visual/CVD/Render/Publication QA engine, Reference Analyzer, 7 Design Skills, `sci-fig audit` | Completed & Verified |
| Phase 3 | Incremental editing, expanded L1 procedural generators, real-world multi-discipline packs | Up Next |

---

## License

- Core `sci_fig` package and documentation: **MIT License** ([`LICENSE`](LICENSE)).
- Optional Blender subprocess script ([`sci_fig/backends/_blender_worker.py`](sci_fig/backends/_blender_worker.py)) imports `bpy` and is invoked strictly across an isolated CLI + JSON process boundary; treat `_blender_worker.py` as **GPL-3.0-or-later** compatible when distributed with Blender.
