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
