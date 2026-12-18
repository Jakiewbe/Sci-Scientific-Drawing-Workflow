---
name: visual-narrative-composition
description: L2 Visual Narrative & Composition Skill — choose the optimal visual modality (vector_2d, 2.5d, hybrid_3d, or full_3d), reading flow, information hierarchy, canvas proportions, and callout geometry tailored to the scientific question.
---

# L2 · Visual Narrative & Composition Skill

## Core Principle: Modality Serves Science
**Never default to photorealistic 3D.** Select the modality that maximizes scientific clarity:
- **`vector_2d`**: Best for reaction fronts, phase boundaries, ion migration pathways, energy band diagrams, and high-density quantitative callouts where 3D refraction or perspective would obscure meaning.
- **`hybrid_3d`** (3D assets/scene_groups + native 2D vector annotations/arrows): Best for synthesis protocols, core-shell/porous morphology evolution, and multiscale macro-to-atomic narratives.
- **`full_3d`**: Reserved for strongly coupled 3D spatial assemblies (e.g., microfluidic channels, multi-layer optical setups).

## Materials comparisons and shell cutaways

Decide what a reader should locate first. For matched 3D scenes use a single object per panel, identical cameras, lights, object transforms and explicit seeds. Inspect the result for accidental differences in texture or framing. Keep evidence tags, layer thicknesses and colors separate from measured values.

- To isolate a material change, set `visual_direction.narrative_flow` to `matched_comparison`. Use two entities with one directed `comparison` relation in reading order and no process arrow. Preserve shared boundaries and move only the layers displaced by the insertion.
- For a close-up of the second scene, choose `comparison_detail`. The third node must reference the second scene and entity. Connect panels 2 and 3 with `style: "zoom_inset"`, `crop_source: true` and `zoom_box_uv: [left, top, right, bottom]` in normalized image coordinates from the upper left. Set `crop_node_id` on anchors for the close-up. Remaining anchors stay on the parent. Use an explicit 3D camera resolution and verify effective PPI at print size. Raise the source resolution if the selected region contains too few pixels. A different scale of representation, such as an atomic model, requires independent evidence and a conventional inset without `crop_source`.
- In Blender, use `lighting.rig: "studio_dome"` with `strip_ratio` between 0 and 1 for a low reflection on vertical foil faces oriented toward −Y. With nonzero bump strength, `lookdev.materials.<slot>.brush_ratio` from 1 to 64 stretches the noise along local X. Keep both settings identical across controls. Do not interpret the simulated finish as a measured surface.
- For coating followed by inspection, use `section_series`. Bind a single connector from panel 1 to panel 2 to the `coating` relation. Link panel 2 to panel 3 by `cutaway_view` without an arrow. Open the shell while preserving the core. Mark an enlarged view as schematic when scale is unknown.
- Choose `visual_direction.abstraction_level` = `detail` to emphasize the opening or `overview` for equal widths and more separation in a pair. Plan a new draft, inspect a small preview, then check both exported formats at publication size. Revise offsets when text covers the feature it names. The static annotation guard estimates widths for generated labels and cannot assess occlusion or externally transformed text.

Composition references only. [Science Advances Fig. 1](https://doi.org/10.1126/sciadv.adw9590) aligns structures by stage. [Nature Communications Fig. 7](https://doi.org/10.1038/s41467-021-27311-7) preserves the electrolyte outline across conditions. [Nature Communications Fig. 5](https://doi.org/10.1038/s41467-025-63959-1) locates particle details relative to a device. These figures supply no evidence for the materials or conclusions of a new illustration.

## Composition & Clearance Checklist
1. **Narrative Reading Flow**: Establish one unambiguous visual scan path (L→R process, top→bottom multiscale zoom, or left-vs-right control comparison).
2. **Inter-Card Clearance**: Keep gap width strictly wider than the widest connector label (`gap_mm >= est_label_width_mm + 3.0 mm`). For 7 pt Arial labels like `"Hydrothermal"` (~16 mm), use `>= 19 mm` gaps.
3. **Callout & Badge Hygiene**:
   - Place callout text in open headroom above/outside dense 3D silhouettes.
   - **Never** route a leader line through a step badge (`1..N`) or evidence badge (`Data` / `Schematic` / `Proposed`) — `layout_guard.py` will hard-fail leader-vs-badge intersections.
4. **Multi-Member `scene_group` Granularity**:
   - Use `asset` granularity for independent steps (beaker, furnace, isolated sphere).
   - Use multi-member `scene_group` with explicit `T_object` transforms whenever objects share contact shadows, occlusion, or optical refraction (e.g., substrate + active particle + SEI + translucent electrolyte + ions).
5. **Physical Publication Widths**: Plan for journal column widths (`85–90 mm` single-column, `175–196 mm` double-column) with base font size `>= 7.0 pt` (hard floor `>= 6.0 pt`).
