---
name: visual-narrative-composition
description: Visual narrative and composition rules for scientific figures.
---

# L2 · Visual Narrative & Composition Skill

## Core Principle: Modality Serves Science
**Never default to photorealistic 3D.** Select the modality that maximizes scientific clarity:
- **`vector_2d`**: Best for reaction fronts, phase boundaries, ion migration
  pathways, energy band diagrams, and dense quantitative callouts where 3D
  perspective would obscure meaning.
- **`hybrid_3d`** uses 3D assets with native 2D annotations and arrows.
  It suits synthesis protocols, core-shell morphology and multiscale narratives.
- **`full_3d`**: Reserved for strongly coupled 3D spatial assemblies.
  Examples include microfluidic channels and multi-layer optical setups.

## Materials comparisons and shell cutaways

Decide what a reader should locate first. For matched 3D scenes use one object
per panel with identical cameras, lights, transforms and explicit seeds.
Inspect for accidental differences in texture or framing. Keep evidence tags,
layer thicknesses and colors separate from measured values.

- To isolate a material change, use `matched_comparison` with two entities and
  one directed comparison relation. Preserve shared boundaries and move only
  layers displaced by the insertion.
- For a close-up, choose `comparison_detail` and reference the parent scene.
  Use `zoom_inset`, `crop_source` and normalized `zoom_box_uv` coordinates.
  Set `crop_node_id` on close-up anchors and verify effective PPI.
  A different representation scale needs independent evidence.
- In Blender, use `lighting.rig: "studio_dome"` with `strip_ratio` from 0 to 1
  for low reflection on vertical foil faces. Keep matched controls identical.
  Do not interpret the simulated finish as a measured surface.
- For coating followed by inspection, use `section_series`.
  Link the coating panel to a cutaway view without an arrow.
  Preserve the core and mark an enlarged view schematic when scale is unknown.
- Choose `detail` to emphasize an opening, or `overview` for equal widths.
  Inspect a small preview and both exported formats at publication size.
  Revise offsets when text covers the feature it names.

Composition references only. Science Advances DOI `10.1126/sciadv.adw9590`
aligns structures by stage. Nature Communications DOI `10.1038/s41467-021-27311-7`
preserves an electrolyte outline. These figures supply no evidence for a new claim.

## Composition & Clearance Checklist
1. **Narrative Reading Flow**: Establish one scan path.
   Use left-to-right process, top-to-bottom zoom or a control comparison.
2. **Inter-Card Clearance**: Keep the gap wider than its connector label.
   For 7 pt labels, add at least 3 mm of clearance.
3. **Callout & Badge Hygiene**:
   - Place callout text in open headroom above/outside dense 3D silhouettes.
   - **Never** route a leader line through a step or evidence badge.
     `layout_guard.py` rejects leader-versus-badge intersections.
4. **Multi-Member `scene_group` Granularity**:
   - Use `asset` granularity for independent steps (beaker, furnace, isolated sphere).
   - Use a multi-member `scene_group` with explicit transforms when objects
     share contact shadows, occlusion or optical refraction.
5. **Physical Publication Widths**: Plan for 85–90 mm single-column and
   175–196 mm double-column figures. Keep text at 7 pt or larger.

## Phase 36 Cross-disciplinary templates

- Use distinct masters for reaction cycles, layered devices, membranes, cell
  uptake, energy levels, closed-loop laboratories and review matrices.
  Reuse color meanings across the 2D inset and 3D hero.
- For 3D cutaways, keep camera and contact shadows stable across matched states.
  Treat pore, lattice and shell details as schematic without measured scale.
- A plot panel is evidence-bearing only when its source SVG is traceable.
  Layout-test curves remain illustrative and must be labeled as such.

## Open route compatibility
Reference coordinates and built-in primitives are optional. Prefer the author's real assets and open routes, including `free_canvas`, external images or meshes, CJK font pairing, and `review_external_figure`.
