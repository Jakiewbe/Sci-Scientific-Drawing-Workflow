---
name: sci-fig-workflow
description: Cross-agent entry skill for sci-fig — orchestrate the deterministic Figure IR v1 loop (probe -> analyze-ref -> validate -> build -> audit -> lock -> edit) via MCP (sci-fig-mcp) or CLI (sci-fig) alongside the 9 modular Design Skills.
---

# `sci-fig` Cross-Agent Workflow Skill

## Tool Parity (MCP `sci-fig-mcp` ↔ CLI `sci-fig`)
Use MCP tools when connected to `sci-fig-mcp`, or the identical `sci-fig <command>` CLI subcommands in shell workflows:
1. `probe`: Discover available local backends (`blender_cpu`, `bpy_module`, `ospray_cpu`, `jolteon_cpu`, `vector2d`, `rdkit`, QA viewers). MCP redacts host binary paths.
2. `analyze-ref`: Extract quantitative design grammar (`reference_style_brief.json`) from a reference figure without copying pixels or science.
3. `validate`: Verify `Figure IR v1` schema (`sci-fig://schema/v1`), 3-tier evidence monotonicity, `data_file` SHA-256, and zero hypothetical overclaims.
4. `build`: Compile `Figure IR v1` deterministically into `figure_editable.svg`, `figure_editable.pptx`, and `figure.project/` (`--backend auto|vector2d|blender|ospray|jolteon`, `--modality vector_2d|2.5d|hybrid_3d|full_3d`, `--quality publication|draft`).
5. `audit`: Run L1–L5 scientific, CVD color, WCAG 2.2 AA contrast, pixel framing, residual-noise/edge-sharpness render QA, and journal compliance checks (`nature_*`, `science_*`, `acs_*`, `ieee_*`, `custom`).
6. `lock` / `unlock`: Protect verified objects in out-of-band `.locks.json` and `edit_state.locked_objects`.
7. `edit`: Apply atomic, lock-preserving incremental edits (`set_param`, `set_color`, `set_camera`, `move_node`, `set_text`, `replace_geometry`, `set_modality`) with `dry_run` preview and automatic rollback on error.
8. `export`: Deterministically export compiled `figure.project/` to vector `figure.pdf` and exact-DPI `300/600 DPI` `PNG`/`TIFF` (`exports/export_manifest.json`).
9. CLI-only helpers: `sci-fig install-runtime bpy|ospray` (explicit isolated `bpy==4.5.18` / fail-closed SHA-256-verified `ospray` installer), `sci-fig layout --preset flow_row|grid_2x2|hero_left_zoom|vertical_multiscale|horizontal_mechanism|hero_loupe_band|cycle_plus_profile|science_infographic`, and `sci-fig ext check|approve` for controlled Python Mesh Extension Mode (`ir_version: "1.1.0"`).

## Authoring Rules
- For an interface close-up, use `examples/foil_interface.figure.json` and `comparison_detail`. For an irregular coated particle use `examples/aggregate_carbon.figure.json` and `section_series`. Check the final SVG and PowerPoint, including effective crop resolution and label placement. Run `python tests/run_regression.py --only phase15,phase16` for the reference cases.
- For a materials comparison or coating cutaway, start from `examples/lif_contact.figure.json` or `examples/magnetite_carbon.figure.json` in the source checkout. Apply the relation and view checks in `visual-narrative-composition`. Use CLI `sci-fig plan <source.json> --out <new-sibling.json>` before building a fresh draft. Keep manually edited projects on the existing edit path. Direct builds and MCP retain explicit coordinates.
- Read `sci-fig://schema/v1` (or `sci_fig/ir/schema_v1.json`) and load the relevant modular Design Skills (`scientific-semantics`, `visual-narrative-composition`, `semantic-color-lookdev`, `reference-analysis`, `typography-chem-notation`, `publication-compliance`, `figure-critique-compliance`, `optoelectronic-device-figures`, `biomedical-delivery-figures`) before drafting IR.
- In MCP mode, keep all IRs, `data_file` inputs (`.cif`, `.pdb`, etc.), `out_dir`, and `project_dir` paths strictly inside the configured `--workspace` directory.
- Lock typography to `Arial` (default) or `Times New Roman` via `meta.font_family` / `node.style.font_family`; use `layout.modality_overrides` and `sci-fig layout --preset ... --modality ...` so 2D/2.5D and 3D each get aspect-matched compositions instead of reusing a single 3D layout verbatim.
- Match the visual register to the scientific story rather than defaulting to a 3-column template or heavy photorealism: use `style_profile: "nature"` for restrained editorial figures, `style_profile: "science"` (`science_infographic`) for sharp high-contrast multi-panel mechanistic infographics, `style_profile: "advanced_materials"` (panel-letter only, `evidence_display: "none"`, zero auto-title banner, `chrome: "loupe"` + exact tangent `zoom_inset`) with `lookdev.preset: "calibrated_materials"` for tactile 3D devices/crystals, `"molecular_satin"` for sculpted 3D ball-and-stick molecular/catalytic models, `"stylized_matte"` or clean `vector_2d` (`catalytic_cycle`, `band_alignment`, `energy_profile`) for conceptual clarity, and `preferred_geometry_backend: "sculta"` (or `.sculta` extensions) for fast razor-sharp CAD boolean cutaways.
- Keep figure text terse (species, layer names, units, key numbers only); omit explanatory prose sentences inside the figure canvas (they belong in the manuscript caption).
- Never claim completion from `build` success alone; always run `audit` and visually inspect rendered SVG/PPTX outputs.
