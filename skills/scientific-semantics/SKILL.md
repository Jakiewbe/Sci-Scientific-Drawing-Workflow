---
name: scientific-semantics
description: L1 Scientific Semantics Skill — extract scientific entities, causal/process relations, 3-tier evidence classifications (data_derived / schematic / hypothetical), and hard scientific constraints from papers, Methods sections, or raw experimental data before any visual rendering.
---

# L1 · Scientific Semantics Skill

## Role & Boundary
- **Agent owns** scientific interpretation and abstraction boundaries.
- **Engine (`sci-fig`) enforces** schema, monotonic evidence hierarchy, file SHA-256 checks, and overclaim guards.
- Never start drafting 3D geometry or colors until the scientific entities, relations, and evidence tiers are locked in `Figure IR v1`.

## Procedure
1. **Decompose Scientific Entities (`scientific_entities`)**:
   - Identify every distinct material, phase, chemical species, device layer, or crystallographic structure.
   - Store canonical formula strings using explicit subscript/superscript syntax (`Fe_3O_4@C`, `Li^+`, `SO_4^2-`). Layout labels inherit from entities via SSOT — do not hand-duplicate conflicting text.
2. **Assign Mandatory 3-Tier Evidence (`evidence_type` + `evidence`)**:
   - `data_derived`: Generated strictly from real structural/experimental files (`.cif`, `.pdb`, `.xyz`, `.csv`, etc.). **Must** bind `evidence_ref` -> `data_file` + verified `sha256`. Never alter lattice parameters or topology for aesthetics.
   - `schematic`: Illustrative morphology, apparatus, or process step. Explicitly state in `evidence.disclaimer` that pore distributions or particle sizes are illustrative, not tomographic reconstructions.
   - `hypothetical`: Proposed mechanism, unverified ion transport pathway, or theoretical model. Forbidden certainty words (`confirmed`, `proven`, `validated`, `experimentally verified`) are blocked across entities, relations, and rendered captions.
3. **Define Scientific Relations (`scientific_relations`)**:
   - Bind semantic connectors via `layout.connectors[].relation_id`. In free-canvas illustrations, describe what overlay arrows mean and distinguish hypothetical paths with dashes.
   - Relation evidence tier cannot exceed its weakest endpoint. Hypothetical relations automatically render as dashed arrows (`style: "auto"` -> `dashed_arrow`).
4. **Prevent Silent Evidence Upgrades**:
   - Remember: a card's rendered evidence badge reflects `min(entity_tier, member_node_tiers)`. If a `data_derived` crystal lattice is combined with a `schematic` defect overlay in the same `scene_group`, split them or accept the weaker effective badge honestly.
