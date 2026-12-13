---
name: publication-compliance
description: Check journal column dimensions, DPI floors, CVD accessibility, honest editable deliverable boundaries, and AI-assisted figure disclosure policies before manuscript submission.
---

# Publication Compliance Skill (L5 QA)

## Journal Width Presets (`sci-fig audit --journal <preset>`)
| Preset | Max Width (mm) | Max Height (mm) | Min DPI | Recommended Min Font |
|---|---:|---:|---:|---:|
| `nature_single` / `nature_double` | 89.0 / 183.0 | 247.0 | 300 | 7.0 pt (hard floor 5.0 pt) |
| `science_single` / `science_double` | 55.0 / 175.0 | 230.0 | 300 | 7.0 pt |
| `acs_single` / `acs_double` | 82.5 / 178.0 | 240.0 | 300 | 7.0 pt |
| `ieee_single` / `ieee_double` | 88.9 / 181.9 | 240.0 | 300 | 8.0 pt |

## Mandatory Submission Gate (`sci-fig audit`)
1. Run `sci-fig audit <figure.project> --journal <preset>` and resolve **all `severity: "error"`** findings by routing each finding back to its owning layer (`L1_SEMANTICS` / `L2_COLOR_CVD` / `L3_RENDER` / `L4_LAYOUT` / `L5_PUBLICATION`).
2. Confirm **Color-Vision Deficiency (CVD)** safety: zero red-green Deuteranopia/Protanopia collisions (`ΔE_cvd >= 9.5`).
3. Confirm **Scientific Provenance & AI Disclosure**:
   - Every `data_derived` structure binds an immutable input file + SHA-256 (`examples/data/*.cif`, etc.).
   - `provenance.journal_ai_policy_notice` is populated; authors MUST verify the target journal's current policy on AI-assisted procedural illustrations (e.g., Nature Portfolio explicitly restricts generative AI imagery and requires transparent methods disclosure).
4. **Honest Editable Format Claims**:
   - `figure_editable.pptx` = native 2D layout, text, connectors, and shapes.
   - `figure_editable.svg` = layered hybrid SVG (`<g id="...">`), NOT equivalent to Adobe Illustrator native `.ai` engineering files.
   - `figure.project/` + `.blend`/`.glb` = complete reproducible source engineering archive.
