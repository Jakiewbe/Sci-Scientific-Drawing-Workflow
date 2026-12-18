# sci-fig — Agent-Native Scientific Illustration Infrastructure

**Agent-native, scientific-semantics-driven, reproducible, and editable scientific illustration infrastructure** designed to run cleanly even on CPU-only laptops.

Rather than wrapping a text-to-image generator or locking into a single 3D engine, `sci-fig` separates:
1. **Scientific Semantics & Visual Direction** (AI Agent + modular Design Skills in [`skills/`](skills/))
2. **Backend-Agnostic Figure IR v1** ([`sci_fig/ir/schema_v1.json`](sci_fig/ir/schema_v1.json)) with 3-tier scientific evidence tracking (`data_derived` / `schematic` / `hypothetical`)
3. **Decoupled Geometry & Render Backends** (`Python Mesh`, `ASE` CIF crystallography, `Blender Cycles CPU + OIDN`, `Jolteon CPU`, and native `2D Vector`)
4. **Deterministic Hybrid Compositor** producing layered editable `SVG`, native editable `PPTX` (real text, sub/superscripts, bound connectors, vector shapes), and persistent `figure.project/` bundles.

---

## Materials close-ups

**LiF at a solid electrolyte interface** · [Source](examples/foil_interface.figure.json) · [PowerPoint](examples/out_foil_interface.project/figure_editable.pptx) · [SVG](examples/out_foil_interface.project/figure_editable.svg)

![Direct Li contact, an LiF interlayer and a crop of the same interface](examples/out_foil_interface.project/preview.jpg)

Panel c uses a 662 × 585 pixel region of panel b. Both formats embed the same unscaled crop. The strip light and directional texture on the Li foil are illustrative. Moving the selection in the source IR and rebuilding updates the crop and its labels. Moving a box in PowerPoint only moves that shape.

**Irregular Fe₃O₄ aggregate** · [Source](examples/aggregate_carbon.figure.json) · [PowerPoint](examples/out_aggregate_carbon.project/figure_editable.pptx) · [SVG](examples/out_aggregate_carbon.project/figure_editable.svg)

![Common magnetite core with a conformal carbon shell and an opening in the same shell](examples/out_aggregate_carbon.project/preview.jpg)

The [aggregate extension](examples/extensions/aggregate_shell.py) shares the core and the surviving shell vertices across panels. Texture, thickness and color are schematic. Use microscopy or a calibrated model for quantitative dimensions.

Review the [interface extension](examples/extensions/granular_section.py) before building. To reproduce the aggregate example substitute `aggregate_carbon` for `foil_interface` and use 24 samples.

```sh
sci-fig plan examples/foil_interface.figure.json --out examples/foil_interface.draft.json
sci-fig build examples/foil_interface.draft.json --out-dir build/foil_interface.project --backend blender --samples 20 --allow-extensions
sci-fig audit build/foil_interface.project --journal nature_double --base-dir examples --strict
sci-fig export build/foil_interface.project --formats pdf,png --dpi 300
```

## Two materials questions, two layouts

**Where is the LiF layer?** [Source](examples/lif_contact.figure.json) · [Editable PPTX](examples/out_lif_contact.project/figure_editable.pptx) · [SVG](examples/out_lif_contact.project/figure_editable.svg)

![Identical electrolyte grains above Li metal, with a contrasting LiF interlayer on the right](examples/out_lif_contact.project/preview.jpg)

**What does the carbon shell enclose?** [Source](examples/magnetite_carbon.figure.json) · [Editable PPTX](examples/out_magnetite_carbon.project/figure_editable.pptx) · [SVG](examples/out_magnetite_carbon.project/figure_editable.svg)

![Magnetite before and after carbon coating, followed by an enlarged shell cutaway](examples/out_magnetite_carbon.project/preview.jpg)

Both are idealized 3D schematics. Thickness, grain texture and color are illustrative. No measured dimensions, transport rates or activation barriers are implied. Labels and leaders remain editable over rendered images.

Run from the repository root after reviewing [the mesh extension](examples/extensions/granular_section.py). Use a fresh sibling draft name each time.

```sh
sci-fig plan examples/lif_contact.figure.json --out examples/contact.draft.json
sci-fig build examples/contact.draft.json --out-dir build/contact.project --backend blender --samples 24 --allow-extensions
sci-fig audit build/contact.project --journal nature_double --base-dir examples --strict
sci-fig export build/contact.project --formats pdf,png --dpi 300
```

`plan` reads a valid 3D source IR with one object per panel in reading order. It checks relations, camera, lighting, seed and transforms, then recalculates panel rectangles. It preserves the annotations and their offsets. Use `visual_direction.narrative_flow` = `matched_comparison` or `section_series` and `abstraction_level` = `detail` or `overview`. The first layout varies the central gap. The second gives the cutaway more space in detail mode and equal panel widths in overview mode. See the [authoring rules](skills/visual-narrative-composition/SKILL.md).

Planning is explicit. Ordinary builds continue to use authored coordinates. Start with an unedited source without locks, overrides or render caches. Text bounds are estimates. Check the exported slide and SVG at final size, especially after external edits or font substitution.

## Real Verified Outputs (Phase 1 Multiscale Example)

Same scientific `Figure IR v1` ([`examples/fe3o4_lif_multiscale.figure.json`](examples/fe3o4_lif_multiscale.figure.json)) compiled deterministically into **3D Hybrid** (PowerPoint COM export top, Chrome SVG render bottom) and **2D Native Vector** (PowerPoint COM export):

### Hybrid 3D (`--backend auto --samples 20`, CPU-only, 33.15 s fresh / 0.33 s cached)
![Hybrid 3D PowerPoint and Chrome SVG Preview](examples/out_multiscale_3d.project/qa_phase1_ppt_and_chrome.jpg)

### Native 2D Vector with True ASE CIF Projection (`--backend vector2d`, 0.35 s)
![Native 2D Vector PowerPoint Preview](examples/out_multiscale_2d.project/qa_phase1_2d_ppt.jpg)

### Cross-Discipline Electrocatalysis Example (Phase 3: Nature Double-Column 183 mm, `--strict PASS`)
Same scientific `Figure IR v1` ([`examples/electrocatalysis_nanosheet.figure.json`](examples/electrocatalysis_nanosheet.figure.json)) showcasing L1 procedural generators (`hierarchical_porous`, `nanosheet_wrinkled`, `particle_array`, `molecule_2d`) in **Hybrid 3D** and **2.5D Native Vector**:

![Electrocatalysis Hybrid 3D Preview](examples/out_electrocatalysis_3d.project/qa_phase3_3d_ppt_and_chrome.jpg)

![Electrocatalysis 2.5D Vector Preview](examples/out_electrocatalysis_25d.project/qa_phase3_25d_ppt_and_chrome.jpg)

### Cross-Discipline Examples (Phase 5: Optoelectronics & Biomedical Delivery, Nature Double-Column 183 mm, `--strict PASS`)
**Optoelectronic process schematic** — [`examples/perovskite_qd_solar_cell.figure.json`](examples/perovskite_qd_solar_cell.figure.json) maps QD ink → spin-coated QD film → core-shell QD cutaway → LiF crystal interface (`crystal_cif` anchored to a real CIF with SHA-256). Compiled into **Hybrid 3D** and **2.5D Native Vector**:

![Perovskite QD Solar Cell Hybrid 3D Preview](examples/out_perovskite_qd_3d.project/qa_phase5_opto_3d_ppt_and_chrome.jpg)

![Perovskite QD Solar Cell 2.5D Vector Preview](examples/out_perovskite_qd_25d.project/qa_phase5_opto_25d_ppt_and_chrome.jpg)

**Biomedical delivery schematic** — [`examples/mrna_lnp_delivery.figure.json`](examples/mrna_lnp_delivery.figure.json) maps lipid/mRNA mixing → LNP batch → loaded-LNP cutaway → endosomal membrane via the new `membrane_bilayer` generator, with an explicitly hypothetical escape relation:

![mRNA-LNP Delivery Hybrid 3D Preview](examples/out_mrna_lnp_3d.project/qa_phase5_bio_3d_ppt_and_chrome.jpg)

![mRNA-LNP Delivery 2.5D Vector Preview](examples/out_mrna_lnp_25d.project/qa_phase5_bio_25d_ppt_and_chrome.jpg)

### Flagship Nature Editorial Showcase (Phase 7–8: IR v1.1.0, Dual-Modality Layout Decoupling, Strict Arial/Times New Roman, Non-Square 3D Framing & PDF/300–600 DPI Export)
[`examples/targeted_lnp_mechanism.figure.json`](examples/targeted_lnp_mechanism.figure.json) breaks out of fixed 4-card templates using `style_profile: "nature"` (frameless hero panel `a` top-aligned with single-hairline zoomed inset `b`, clean vertical mechanistic arrows through `formula_box` to `c`, frameless capitalized legend, strict `Arial` / `Times New Roman` typography whitelist), non-square aspect-matched 3D cameras (`[960, 384]`, `[960, 352]`), dedicated 2.5D/2D composition via `layout.modality_overrides.vector`, sandboxed **Extension Mode** ([`examples/extensions/lnp_receptor_docking.py`](examples/extensions/lnp_receptor_docking.py)), `bio_translucent` Blender lookdev + `rim_dominant` lighting, organic curved `membrane_bilayer`, and deterministic `sci-fig export` (`figure.pdf` + 300/600 DPI `PNG`/`TIFF`):

![Targeted LNP Mechanism Hybrid 3D Preview](examples/out_targeted_lnp_3d.project/qa_phase7_flagship_3d.jpg)

![Targeted LNP Mechanism 2.5D Vector Preview](examples/out_targeted_lnp_25d.project/qa_phase7_flagship_25d.jpg)

### Multi-Register Materials Science Flagship (Phase 9: `advanced_materials` Profile, Procedural Studio Dome, Flat-Normal Wafer Craft, Circular Loupe & Native Hybrid 3D + 2D Band Alignment)
[`examples/perovskite_materials_v3.figure.json`](examples/perovskite_materials_v3.figure.json) demonstrates breaking out of 3-column + bottom-legend templates using `style_profile: "advanced_materials"` (panel letters `a`/`b`/`c` only, `evidence_display: "none"` with `data-evidence-tier` preserved, zero auto-title banner, zero explanatory prose), `lookdev.preset: "calibrated_materials"` (procedural vertical studio gradient dome + off-mirror-axis lighting + dihedral `flat_angle_deg: 32` normal preservation + quantitative luminance/overexposure QA gates), frameless circular crystallographic `loupe` with exact mathematical tangent `zoom_inset`, and native editable `band_alignment` 2D open-continuum plot compiled side-by-side with 3D Blender Cycles panels (`sci-fig audit --journal nature_double --strict` PASS, 0 errors, 0 warnings):

![Materials v3 Native SVG 300-DPI Export](examples/out_perovskite_materials_v3.project/qa_phase9_svg_thumb.jpg)

![Materials v3 Native Editable PowerPoint COM Export](examples/out_perovskite_materials_v3.project/qa_phase9_ppt_thumb.jpg)

### Nature Minimalist Restrained Catalysis Flagships (Phase 10: Native `catalytic_cycle`, Upgraded `energy_profile`, `molecular_satin` 3D & Formal `Sculta` CAD Adapter)
[`examples/catalysis_nature_3d_v3.figure.json`](examples/catalysis_nature_3d_v3.figure.json) and [`examples/catalysis_nature_v3.figure.json`](examples/catalysis_nature_v3.figure.json) showcase the **Nature / Nature Catalysis** restrained editorial register in both **3D (`molecular_satin` Blender Cycles porcelain specular/shadow sculpting)** and **pure 2D vector (`catalytic_cycle`, 77 KB infinite-zoom PDF)** paired with native editable `energy_profile` (`ΔG` step plot with auto-derived `ΔΔG = −0.84 eV` and full SVG/PPTX y-axis parity), alongside the formal sandboxed `Sculta` pure-Rust CAD adapter (`sci_fig/backends/geometry_sculta.py` supporting `preferred_geometry_backend: "sculta"` and `.sculta` extensions):

![Nature 3D Catalysis Flagship (molecular_satin SVG 300-DPI)](examples/out_catalysis_nature_3d_v3.project/qa_nature_3d_v3_svg_thumb.jpg)

![Nature 2D Vector Catalysis Flagship (SVG 300-DPI)](examples/out_catalysis_nature_v3.project/qa_nature_v3_svg_thumb.jpg)

### Science Sharp Clean Infographic Flagship (Phase 12: `science` Style Profile, Quantitative Render Gates)
[`examples/solid_state_battery_science_v1.figure.json`](examples/solid_state_battery_science_v1.figure.json) shows a Li | Li₆PS₅Cl | NCM811 cell with an LiF interlayer. Only the bulk LiF crystal is based on COD 9008667. The energy profile uses illustrative barrier values. The `science_double` audit checks publication formatting and cannot establish a transport mechanism.

![Science Solid-State Battery Flagship (SVG 300-DPI)](examples/out_solid_state_battery_science_v1.project/qa_science_v1_svg_thumb.jpg)

![Science Solid-State Battery Flagship (Native Editable PowerPoint COM)](examples/out_solid_state_battery_science_v1.project/qa_science_v1_ppt_thumb.jpg)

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
        ├── Geometry Backends: Python Mesh / ASE CIF (SSOT) / Sculta / Extension Mode (.py)
        ├── Render Scene IR:   Backend-agnostic scene + native analytic spheres (retains .glb interchange)
        └── Render Backends:   Cycles CPU (`bpy` module or Blender, OIDN) | Intel OSPRay 3.2 CPU (isolated worker + OIDN) | Jolteon CPU | Native 2D Vector
        │
        ▼
[L4] Hybrid Compositor & Hard Layout Guards  (T_object 3D->2D anchors, leader/badge/overlap guards)
        │
        ▼
[L5] Reproducible Delivery & Noise/Sharpness QA: figure_editable.svg + figure_editable.pptx + figure.project/
```

### Key Safeguards Implemented in Phase 1
- **3-Tier Scientific Evidence SSOT**: Enforces monotonic evidence bounds (`data_derived > schematic > hypothetical`), SHA-256 checksum verification on scientific data files (`.cif`, etc.), automatic dashed arrows on `hypothetical` links, consistent SVG/PPTX badges (`Data` / `Schematic` / `Proposed`), and certainty-overclaim phrasing rejection.
- **Exact 3D-to-2D Anchor Projection**: True `T_object` (`translate` / `rotate_deg` / `scale`) + Z-up camera projection verified against Blender's `world_to_camera_view` Oracle (`max_err = 0.000000` across all 4 anchors).
- **Tamper-Resistant Incremental Builds**: Content-addressed asset cache (`assets/{group_id}_{hash}.png`), out-of-band `.locks.json` lock enforcement (`sci-fig unlock`), PNG `tEXt` host-path/timestamp stripping, and hard fail-fast layout checks (text overlap, leader-vs-badge & leader-vs-leader crossings, minimum font size).
- **Modular Design Skills (9 Design Skills + workflow entry)**:
  - [`skills/sci-fig-workflow/SKILL.md`](skills/sci-fig-workflow/SKILL.md) (cross-agent MCP/CLI entry workflow)
  - [`skills/scientific-semantics/SKILL.md`](skills/scientific-semantics/SKILL.md)
  - [`skills/visual-narrative-composition/SKILL.md`](skills/visual-narrative-composition/SKILL.md)
  - [`skills/semantic-color-lookdev/SKILL.md`](skills/semantic-color-lookdev/SKILL.md)
  - [`skills/reference-analysis/SKILL.md`](skills/reference-analysis/SKILL.md)
  - [`skills/typography-chem-notation/SKILL.md`](skills/typography-chem-notation/SKILL.md)
  - [`skills/publication-compliance/SKILL.md`](skills/publication-compliance/SKILL.md)
  - [`skills/figure-critique-compliance/SKILL.md`](skills/figure-critique-compliance/SKILL.md)
  - [`skills/optoelectronic-device-figures/SKILL.md`](skills/optoelectronic-device-figures/SKILL.md)
  - [`skills/biomedical-delivery-figures/SKILL.md`](skills/biomedical-delivery-figures/SKILL.md)
- **Deterministic L1–L5 Visual & Publication QA**: Machado 2009 Deuteranopia/Protanopia CVD collision checks, WCAG 2.2 AA contrast, pixel-level border-clip/exposure/alpha auditing, journal column presets (`nature_*`, `science_*`, `acs_*`, `ieee_*`), and quantitative reference figure grammar extraction (`sci-fig audit` / `sci-fig analyze-ref`).
- **Atomic Incremental Editing & Expanded L1 Generators (Phase 3)**: Transactional `sci-fig edit` & `sci-fig lock` preserving `.locks.json`, non-destructive nested `user_overrides`, and `revision_log` rollback on error; expanded procedural L1 generators (`nanosheet_wrinkled`, `hierarchical_porous`, `particle_array`, `molecule_2d` with optional RDKit support), true ASE CIF 2D/2.5D crystal projection, and native `2.5d` depth-cued vector modality.
- **Agent Ecosystem, MCP Server & Cross-Device Packaging (Phase 4)**: Zero-dependency stdio MCP server (`sci-fig-mcp` / `sci-fig mcp` / `python -m sci_fig.mcp`) exposing all 8 tools (`probe`, `validate`, `build`, `edit`, `lock`, `unlock`, `audit`, `analyze-ref`) + `sci-fig://schema/v1` and `sci-fig://skills/*` resources, strict `--workspace` & `data_file` path sandboxing, cross-process `project_exclusive_lock`, zero host absolute path leakage, and unified CLI/MCP contract ([`docs/agent_contract.md`](docs/agent_contract.md)).
- **Interdisciplinary Expansion & Membrane Bilayer (Phase 5)**: Two cross-discipline Nature double-column examples (optoelectronics and mRNA-LNP delivery), a new procedural `membrane_bilayer` generator with 3D geometry and native SVG/PPTX 2.5D rendering, two domain Design Skills, and MCP stdio `-32603` fault isolation that keeps a failing request from terminating the session.
- **Quality Reliability & Engineering Close-out (Phase 6)**: Single-source generator constraint module (`sci_fig/backends/generator_constraints.py`) shared by validator, 3D geometry and 2D/2.5D renderers; `membrane_bilayer` and `particle_array` 2D/2.5D layouts are drawn as true-scale projections of the 3D parameters so validated spacing invariants guarantee non-overlapping SVG/PPTX shapes at any panel size (the `n_lipids=40, width=10` overlap repro is regression-locked); stroke widths live in the shared layout and are painted strictly inside each physical envelope (head/particle strokes inside the validated radius, tail strokes = 2×tail_radius), unified in mm and converted to pt for PPTX so final painted outer edges satisfy the spacing constraints — regression tests parse the final SVG/PPTX geometry including stroke; 2.5D `particle_array` substrates are oblique prisms whose top-face depth vector is shared by slab polygons (SVG + PPTX freeform) and depth-row particle positions/anchors (perovskite film and electrocatalysis nanorod examples tested for slab containment and anchor alignment); dense `crystal_cif` supercells shrink atom radii perspective-correctly and an explicit `CRYSTAL_TOO_LARGE` atom budget fails fast (also in direct render calls); boundary matrix covers every generator in validator + 2D + 3D (core–shell bands must be 0 or meshable `>= max(0.02, 10% of outer radius)`, empty/low-fill beakers render safely, membrane tail-vs-head and tail-vs-tail spacing, `nanosheet_wrinkled` layer gap against the clamped thickness and `grid_n` aligned to `[12, 64]`, `hierarchical_porous` pore-count floors `[4, 6]`); annotations support an optional darker `text_color` so object colours stay unchanged while all 4 examples pass strict WCAG 2.2 AA callout contrast; `.gitattributes` pins CIF bytes against Windows CRLF checkout drift; an independent formal `.venv` + `requirements-lock.txt` replaces borrowing `poc/.venv`; `tests/run_regression.py` runs Phase 1–6 plus real-machine PowerPoint COM + Chrome QA over all 8 example projects in one command.
- **Official `bpy` Runtime, Persistent Cycles Worker, `draft`/`publication` Split & Decoupled Geometry Cache (Phase 11)**: `sci_fig/backends/capabilities.py` auto-discovers official PyPI `bpy` Python modules (`SCI_FIG_BPY_PYTHON` / current interpreter / `~/.sci-fig/bpy-venv/`, verified at PSNR `> 50 dB` and silhouette IoU `1.00000` vs. Blender 4.3.2 at 41.5% smaller unpacked disk footprint, zero GUI install), while `_blender_worker.py --serve` + `_PersistentCyclesWorker` reuses a live Cycles process across groups and MCP calls with zero-orphan `atexit` cleanup; `--quality draft|publication` decouples fast Agent preview (`0.5x` res, 8 spp, ~2.8–3.3 s) from publication output (`1.0x`, 20 spp, `.blend` preserved) with hard anti-silent-downgrade gates (`DRAFT_QUALITY_NOT_FOR_PUBLICATION` in `audit`, `EXPORT_DRAFT_FORBIDDEN` in `export`); decoupled `compute_geometry_hash` caches `.glb` meshes separately so camera, lookdev, or `draft → publication` upgrades skip mesh regeneration.
- **Quantitative Noise/Sharpness Render Audit & Science Flagship (Phase 12)**: `sci_fig/validation/render_audit.py` adds calibrated smooth-region `smooth_noise_mad` (`RENDER_RESIDUAL_NOISE` / `RENDER_EXCESSIVE_NOISE`) and foreground edge sharpness (`edge_sharpness_p99`, `edge_hf_ratio`, `RENDER_OVERBLURRED`) plus `compare_render_fidelity`, paired with `examples/solid_state_battery_science_v1.figure.json`.
- **Render Scene IR, Analytic Spheres & Isolated Intel OSPRay 3.2 Worker (Phase 13–14)**: Backend-agnostic `Render Scene IR` (`sci_fig/backends/render_scene_ir.py`, `.scene.json` + `.scene.npz`, retaining `.glb` interchange) drives zero-triangle native analytic spheres for `crystal_cif` (unified SSOT `sci_fig/backends/crystal_layout.py`) and `ion_cluster` via optional Intel OSPRay 3.2 CPU path-tracer + bundled `OpenImageDenoise.dll` 2.x inside an isolated persistent subprocess (`_ospray_worker.py`), with conservative auto-routing (`>2000` analytic spheres without `shadow_catcher_z` or SSS lookdev skip `.glb` tessellation), explicit CLI `sci-fig install-runtime bpy|ospray` (isolated `bpy==4.5.18` HTTPS pip install; fail-closed SHA-256 verification on `ospray` archives), formal `benchmarks/cycles_vs_ospray_6scenes.py`, and 12-project real-machine QA.
- **Visual Freedom, 3D Lookdev, Extension Mode & Publication Export (Phase 7)**: Figure IR `1.1.0` (100% backwards-compatible with `1.0.0`) unlocks frameless `nature` / `science` / `minimal` editorial profiles via single-source `sci_fig/compositor/chrome.py`, renders `panel` / `title` / `formula_box` nodes and `elbow_arrow` / `curved_arrow` / `zoom_inset` connectors in both SVG & PPTX, and adds `sci-fig layout` presets (`flow_row`, `grid_2x2`, `hero_left_zoom`, `vertical_multiscale`); `sci_fig/backends/lookdev.py` wires `visual_direction.lookdev` and `scene_groups[].lighting` into `_blender_worker.py` (procedural micro-bump, Fresnel rim sheen, subsurface scattering, lighting rigs) plus optional `organic_style` undulating curved-tail membranes; controlled **Extension Mode** (`sci_fig/backends/extension_runner.py`, `ext:<id>`) runs deterministic Python Mesh scripts in isolated `python -I` subprocesses with AST import/call/dunder guards, audit hooks, `sci-fig ext check` dual-run determinism verification, and explicit CLI `--allow-extensions` / MCP out-of-workspace SHA-256 human approval (`sci-fig ext approve`); `sci-fig export` and MCP `export` generate vector `figure.pdf` and exact-DPI `300/600 DPI` `PNG`/`TIFF` (LZW + sRGB ICC + `pHYs` DPI) with physical ruler verification.

---

## Quickstart

Create an independent formal environment first (Python >= 3.10; verified on CPython 3.12; `requirements-lock.txt` pins the verified dependency versions), then activate it (`.venv\Scripts\activate` on Windows, `source .venv/bin/activate` on Linux/macOS) or prefix the remaining commands with `.venv/Scripts/python.exe -m sci_fig.cli`:

```bash
# 1. Create the venv and install exact locked deps, then the package itself without re-resolving
py -3.12 -m venv .venv            # Linux/macOS: python3.12 -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements-lock.txt
.venv/Scripts/python.exe -m pip install -e . --no-deps

# Activate it for the short `sci-fig` commands below:
#   Windows:    .venv\Scripts\activate
#   Linux/macOS: source .venv/bin/activate
# (or replace `sci-fig` with `.venv/Scripts/python.exe -m sci_fig.cli`)

# 2. Optional: install isolated Cycles (`bpy==4.5.18`) or Intel OSPRay 3.2 CPU runtime (no Blender GUI required)
sci-fig install-runtime bpy --mirror tsinghua --dry-run
sci-fig install-runtime ospray --dry-run

# 3. Probe local render & geometry capabilities
.venv/Scripts/python.exe -m sci_fig.cli probe

# 4. Validate & build (Cycles default, or `--backend ospray`, or `--quality draft` fast preview)
sci-fig validate examples/fe3o4_lif_multiscale.figure.json
sci-fig build examples/fe3o4_lif_multiscale.figure.json \
  --out-dir examples/out_multiscale_3d.project \
  --backend auto --samples 20
sci-fig build examples/fe3o4_lif_multiscale.figure.json \
  --out-dir examples/out_multiscale_ospray.project \
  --backend ospray --quality publication

# 5. Switch the exact same Figure IR to Native 2D Vector
sci-fig build examples/fe3o4_lif_multiscale.figure.json \
  --out-dir examples/out_multiscale_2d.project \
  --backend vector2d

# 6. Audit L1-L5 scientific, CVD color, render framing & journal compliance
#    NOTE: Heavy raster cache PNGs (`examples/out_*/assets/*.png`) are gitignored.
#    On a fresh clone, run `sci-fig build` first before running `sci-fig audit` on 3D projects.
sci-fig audit examples/out_multiscale_3d.project --journal custom --base-dir .
sci-fig audit examples/out_electrocatalysis_3d.project --journal nature_double --strict --base-dir examples

# 7. Extract quantitative design grammar from a reference figure image
sci-fig analyze-ref examples/out_multiscale_2d.project/qa_phase1_2d_ppt.jpg

# 8. Incrementally edit an existing project (re-renders only affected groups, preserves locks)
sci-fig edit examples/out_multiscale_3d.project \
  --scale-param obj_coreshell:shell_thickness=1.3 \
  --set-color core_material=#9A3412 \
  --base-dir examples

# 9. Lock / unlock specific objects and switch modality (`vector_2d` | `2.5d` | `hybrid_3d`)
sci-fig lock examples/out_electrocatalysis_25d.project obj_ng --base-dir examples
sci-fig edit examples/out_electrocatalysis_25d.project --set-modality 2.5d --backend vector2d --base-dir examples

# 10. Start the lightweight MCP stdio server confined to the repository workspace
sci-fig-mcp --workspace .
# (equivalent: `sci-fig mcp --workspace .` or `python -m sci_fig.mcp --workspace .`; example IRs use examples/data/... paths)

# 11. Build and strictly audit the Phase 5 optoelectronics example (2.5D native vector)
sci-fig build examples/perovskite_qd_solar_cell.figure.json \
  --out-dir examples/out_perovskite_qd_25d.project --modality 2.5d --backend vector2d
sci-fig audit examples/out_perovskite_qd_25d.project --journal nature_double --strict --base-dir examples

# 12. Unified regression entry (one command = Phase 1-6 suites + real-machine PowerPoint COM + Chrome QA)
.venv/Scripts/python.exe tests/run_regression.py            # full run incl. real-machine QA
.venv/Scripts/python.exe tests/run_regression.py --skip-qa  # skip PowerPoint/Chrome QA
.venv/Scripts/python.exe tests/run_regression.py --only phase6 --list
```

---

## Documentation & Roadmap

- Cross-Agent Calling Contract (CLI + MCP + Skills): [`docs/agent_contract.md`](docs/agent_contract.md)
- Architecture Blueprint: [`docs/architecture_v2.md`](docs/architecture_v2.md)
- Phase 0 Windows CPU Benchmark Report (Sculta / Jolteon / Blender / Python Mesh): [`docs/poc_report.md`](docs/poc_report.md)
- Upstream Capability Matrix: [`docs/upstream_capability_matrix.md`](docs/upstream_capability_matrix.md)

| Phase | Milestone | Status |
|---|---|---|
| Phase 0 | Windows x64 CPU controlled PoC (T01–T07, E1–E8, Routes A–D) | Completed & Verified |
| Phase 1 | Formal `sci_fig` package, Figure IR v1, multi-member `scene_group`, 4 Design Skills, CLI | Completed & Verified |
| Phase 2 | L1–L5 Visual/CVD/Render/Publication QA engine, Reference Analyzer, 7 initial Design Skills, `sci-fig audit` | Completed & Verified |
| Phase 3 | Atomic incremental editing (`sci-fig edit`/`lock`, E1–E8), expanded L1 generators, true CIF 2D/2.5D projection, cross-discipline example | Completed & Verified |
| Phase 4 | Agent ecosystem (zero-dep MCP server `sci-fig-mcp`, CLI/MCP/skills contract, cross-device wheel packaging) | Completed & Verified |
| Phase 5 | Cross-discipline optoelectronics & biomedical delivery examples, `membrane_bilayer` generator, 2 domain Design Skills, MCP `-32603` guard | Completed & Verified |
| Phase 6 | Generator constraint SSOT, 2D/2.5D true-scale overlap-free layouts, annotation `text_color` contrast, CIF `.gitattributes` pinning, formal `.venv` + lock, real-machine QA for all 8 examples, unified `tests/run_regression.py` | Completed & Verified |
| Phase 7 | IR v1.1.0 layout freedom (`chrome.py`, `nature`/`science`/`minimal`, `panel`/`title`/`formula_box`, `zoom_inset`), Blender Lookdev/Lighting + organic curved membranes, controlled Extension Mode (`ext check`/`approve`), deterministic PDF + 300/600 DPI PNG/TIFF export (`sci-fig export` + MCP `export`), flagship Nature-style showcase | Completed & Verified |
| Phase 8–10 | Strict `Arial`/`Times New Roman`, non-square framing, `advanced_materials` flagship (`perovskite_materials_v3`), Nature 2D/3D catalysis flagships (`catalytic_cycle`, `energy_profile`, `molecular_satin`), Sculta CSG adapter | Completed & Verified |
| Phase 11–14 | Official `bpy`, persistent Cycles & isolated OSPRay 3.2 workers, `draft`/`publication` split, noise/sharpness render gates, Science flagship, `Render Scene IR` + analytic spheres, `crystal_cif` SSOT, `install-runtime`, `benchmarks/`, 12-project real-machine QA | Completed & Verified |

---

## License

- Core `sci_fig` package and documentation: **MIT License** ([`LICENSE`](LICENSE)).
- Optional Blender subprocess script ([`sci_fig/backends/_blender_worker.py`](sci_fig/backends/_blender_worker.py)) imports `bpy` and is invoked strictly across an isolated CLI + JSON process boundary; treat `_blender_worker.py` as **GPL-3.0-or-later** compatible when distributed with Blender.
