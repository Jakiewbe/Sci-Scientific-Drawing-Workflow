---
name: optoelectronic-device-figures
description: L2 domain Design Skill for optoelectronic and thin-film photovoltaic schematics (perovskite/quantum-dot inks, films, core-shell absorbers, and interfacial layers) with evidence-honest labels, CVD-safe color semantics, and generator/camera guardrails.
---

# L2 · Optoelectronic Device Figure Design Skill

Use alongside `scientific-semantics`, `visual-narrative-composition`, `semantic-color-lookdev`, and `publication-compliance` when building perovskite, quantum-dot, or thin-film solar-cell / LED / photodetector process figures.

## Scientific Decomposition & Evidence
- Model the process as ink/formulation → deposited film → single-particle cutaway (absorber core/shell/ligand) → transport or interfacial layer. Keep one physical stage per `asset` panel.
- Use explicit chemical markup: `CsPbBr_3`, `FA_{0.85}Cs_{0.15}PbI_3`, `TiO_2`, `LiF`. Reserve `@` for core-shell or ligand descriptions (`CsPbBr_3@ligand`), not stoichiometry.
- `schematic` covers ink, film morphology, and cutaway geometry; add a disclaimer when counts/thickness are illustrative. `data_derived` is only for a real structure via `crystal_cif` + CIF + SHA-256. Proposed passivation or transport mechanisms are `hypothetical`: label with `?`/`Proposed`, use a dashed arrow, and never use certainty words (`confirmed`, `proven`, `validated`).
- Do not place device metrics (PCE, J_sc, V_oc, stability) or performance claims in a schematic panel unless a verified `data_derived` source is present.

## Generator Mapping
- **Ink:** `beaker_liquid` (`liquid_color_key`, radius ~0.7, height ~1.6, `liquid_fill` 0.55–0.70).
- **Film:** `particle_array` (`shape: sphere`, 4×4–6×6 grid, `jitter` ~0.02, `base_slab: true`, `base_color_key` = substrate, `color_key` = film/absorber).
- **Single particle:** `core_shell_cutaway` (`core_radius`, `shell_thickness`, `outer_coating`, `cut_octant: true`; `core_color_key`, `shell_color_key`).
- **Crystal/interface:** `crystal_cif` from a verified CIF whose cited record matches its lattice parameters (for example `examples/data/lif_rocksalt_cod9008667.cif`); `supercell` is three ints in 1..12; `cation_color_key` / `anion_color_key` set the species colors. Bind the node to a `data_derived` entity for the crystal structure itself (e.g. `LiF Crystal`), not to a proposed interface; keep the proposed interface relation `hypothetical`/dashed. Never set `params.data_file` (the file lives on the evidence record).
- **Ligands:** use `molecule_2d` only with a valid atom/bond graph (built-in SMILES, RDKit, or explicit `atoms`/`bonds`). Do not invent a ligand graph for a generic ligand shell.
- `substrate_slab` and `electrolyte_slab` render only inside coupled-interface groups; do not use them as standalone 2D panels.

## Color, Composition & Camera
- Validated CVD-safe example mapping (keep entity/color identity consistent across panels and legend; annotation text colors must reach WCAG >= 4.5:1 on white): `qd_ink #0072B2`, `qd_film #009E73`, `qd_core #A35F00`, `qd_shell #CC79A7`, `substrate #595959`, `lif_li #8F3300`, `lif_f #56B4E9`.
- For a 4-stage Nature double-column narrative: 183×96 mm canvas; four 33.5×57 mm panels at x=4/51/98/145, y=15; legend at x=4, y=79, w=174.5, h=11. Keep connector labels short (`Spin-coat` + `2000 rpm`, `Single QD` + `Cutaway`); long labels collide with badges in the 13.5 mm gaps.
- Cameras use Z-up and square `resolution` (512×512), fov 32–35°. Leave >= 15% margin around the largest object extent; set `shadow_catcher_z` just below the lowest object. Pull the camera back if `audit` reports `RENDER_BORDER_CLIPPED` (edge coverage > 2%).
- Use one member per `scene_group` for independent steps. Non-coupled multi-member 2D groups overlay every member across the whole panel.

## QA Gate
- Run `sci-fig validate`, build `2.5d --backend vector2d` and `hybrid_3d --backend auto`, then `sci-fig audit --journal nature_double --strict --base-dir examples`.
- Require zero errors and zero warnings; inspect CVD deltas, `CALLOUT_CONTRAST_LOW`, `RENDER_BORDER_CLIPPED`, `TEXT_OVERLAP`, and evidence badges. Visually check both PowerPoint and Chrome SVG previews before claiming completion.

## Open route compatibility
Reference coordinates and built-in primitives are optional. Prefer the author's real assets and open routes, including `free_canvas`, external images or meshes, CJK font pairing, and `review_external_figure`.
