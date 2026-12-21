---
name: biomedical-delivery-figures
description: L2 domain Design Skill for biomedical delivery schematics (mRNA-LNP mixing, formulation, loaded-particle cutaway, and endosomal membrane) with evidence-honest hypothetical escape, CVD-safe palettes, and membrane_bilayer/layout guardrails.
---

# L2 · Biomedical Delivery Figure Design Skill

Use alongside `scientific-semantics`, `visual-narrative-composition`, `semantic-color-lookdev`, and `publication-compliance` for mRNA/LNP, liposome, or lipid-nanoparticle delivery figures.

## Scientific Decomposition & Evidence
- Separate four stages: lipid/mRNA mixing → formulated LNP batch → single loaded LNP cutaway → target endosomal membrane. Do not merge mixing and endosomal escape into one card.
- Label components honestly: `Lipid / mRNA Mix`, `mRNA-LNP Batch`, `mRNA-Loaded LNP`, `Endosomal Membrane`; `Lipid shell + mRNA` is a composition description, not a measured stoichiometry. Use subscripts only for real chemical formulas (`H_2O`, `NaCl`); mRNA is a polymer — do not fabricate a small-molecule formula or atom graph.
- `schematic` covers mixing, batch, and cutaway geometry. Endosomal escape or cytosolic delivery is typically `hypothetical` until directly observed: mark the relation with `?`/`Hypo`, use a dashed arrow and a `Proposed` badge, and avoid certainty words. Include a not-to-scale disclaimer in the schematic evidence.
- LNP size, entrapment efficiency, dosing, and targeting claims require measured data (for example CSV/JSON evidence bound with SHA-256). Schematic geometry must not imply those numbers.
- Do not use `molecule_2d` for an mRNA sequence or a lipid mixture unless a real, valid atom/bond graph is available (explicit `atoms`/`bonds`, built-in SMILES, or RDKit). Represent a generic ionizable lipid with the particle or membrane shape, not an invented structure.

## Generator Mapping
- **Mixing:** `beaker_liquid` (`liquid_color_key: lipid_mix`; radius ~0.7, height ~1.6, fill 0.55–0.70).
- **Batch:** `particle_array` (`shape: sphere`, 4×4–6×6 grid, `jitter` ~0.02, `base_slab: false`, `color_key` = LNP lipid).
- **Loaded particle cutaway:** `core_shell_cutaway` (`core_radius` ~0.50–0.60, `shell_thickness` ~0.25, `outer_coating` ~0.10–0.15, `cut_octant: true`; `core_color_key: mrna_cargo`, `shell_color_key: lnp_lipid`).
- **Endosomal membrane:** `membrane_bilayer` — `n_lipids` int 2..40 per row, `n_rows` int 1..8 along depth, `width`/`depth`/`thickness`/`head_radius`/`tail_radius` > 0, and the leaflet geometry must not overlap: effective `thickness >= 10/3 * head_radius`, `width/(n_lipids-1) >= 2*head_radius`, `depth/(n_rows-1) >= 2*head_radius`, `2.55*tail_radius <= step - head_radius` and `5.1*tail_radius <= step` (generator defaults: thickness 0.64, head_radius 0.11). The 2D/2.5D bilayer is drawn as a true-scale cross-section of the 3D leaflet geometry, so validated spacing also guarantees non-overlapping drawn head groups. Use non-empty `head_color_key` / `tail_color_key` strings. Anchors are positional: place `local_3d` on a head sphere (`z ≈ ±z_head`) or on a tail/midplane (`z ≈ 0`); the 2D/2.5D projection clamps to the nearest lipid column and leaflet height. Keep anchor IDs descriptive.
  - **Non-overlap guard:** same-layer head centers must also stay disjoint: `width / (n_lipids - 1) >= 2 * head_radius` and, when `n_rows > 1`, `depth / (n_rows - 1) >= 2 * head_radius`. The generator defaults (width 2.4, depth 1.2, n_lipids 7, n_rows 2, thickness 0.64, head_radius 0.11) satisfy all three constraints. In a coupled-interface group shared with `substrate_slab`/`electrolyte_slab`, membrane anchors follow the same active-zone geometry used by the SVG and PPTX renderers.
- `membrane_bilayer` works in `vector_2d`, `2.5d`, and `hybrid_3d`. Keep one member per scene group for independent steps; non-coupled multi-member 2D groups overlay members across the full panel. `substrate_slab`/`electrolyte_slab` are only for coupled-interface groups.

## Color, Composition & Camera
- Validated CVD-aware example palette (keep each identity consistent across panels and legend): `lipid_mix #56B4E9`, `lnp_lipid #CC79A7`, `mrna_cargo #A63A00`, `membrane_head #0072B2`, `membrane_tail #009E73`. Annotation text colors need WCAG >= 4.5:1 on white; orange/brown callout colors can fail `CALLOUT_CONTRAST_LOW` at 7 pt.
- For a 4-stage Nature double-column narrative: 183×96 mm canvas; four 33.5×57 mm panels at x=4/51/98/145, y=15; legend at x=4, y=79, w=174.5, h=11. Use short connector text (`Mix` + `Flow`, `Single` + `Cutaway`, `Escape?` + `Hypo`); put longer protocol conditions in `scientific_relations[].conditions`.
- Cameras use Z-up and square `resolution` (512×512), fov 32–35°. Allow margin for the membrane's full width (bilayer width plus head diameter). Pull the camera back if `audit` reports `RENDER_BORDER_CLIPPED`; keep `shadow_catcher_z` below the lowest object.
- Run `sci-fig validate`, build `2.5d --backend vector2d` and `hybrid_3d --backend auto`, then `sci-fig audit --journal nature_double --strict --base-dir examples`. Require zero errors and zero warnings; visually check bilayer continuity, the mRNA label, the dashed hypothetical arrow, callout contrast, and leader/badge crossings before claiming completion.

## Open route compatibility
Reference coordinates and built-in primitives are optional. Prefer the author's real assets and open routes, including `free_canvas`, external images or meshes, CJK font pairing, and `review_external_figure`.
