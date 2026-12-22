---
name: figure-critique-compliance
description: L5 Figure Critique & Publication Compliance Skill — audit rendered scientific figures for scientific honesty, visual readability, SVG/PPTX editability parity, and journal AI-assistance disclosure requirements.
---

# L5 · Figure Critique & Publication Compliance Skill

## Four review axes
For standalone artwork, use `scidrawing review` or `review_external_figure` and inspect the supplied file without requiring a project. For compiled projects run the L1–L5 auditor:
`sci-fig audit <figure.project> --journal <nature_double|acs_double|custom>` (or MCP tool `audit`).
Inspect available outputs on the four axes below. Record unavailable host checks separately.

1. **Scientific Fidelity & Integrity**:
   - Verify every `data_derived` panel links a real data file with matching `sha256` and displays `Data` only when all member nodes are `data_derived`.
   - Verify `hypothetical` mechanisms show `Proposed` badges, dashed arrows, and zero certainty overclaims.
   - Remind the author to check the target journal's current policy on AI-assisted programmatic illustrations (e.g., Nature Portfolio guidelines distinguish generative image synthesis from deterministic modeling scripts, but disclosure policies vary by publisher).
2. **Visual & Typographic Audit**:
   - Check every chemical formula in **both** PowerPoint and Chromium SVG: subscripts must contain only stoichiometric digits/charges (e.g., `O` in `Fe_3O_4` and `H_2O` must remain on the baseline!).
   - Confirm zero text overlap, zero connector-vs-card border collision, zero leader-vs-badge intersection, and consistent z-order (badges strictly above 3D assets).
3. **Editability & Reproducibility Audit**:
   - Verify `.pptx` contains native editable text frames, shape-bound connectors (`stCxn`/`endCxn`), dashed styles (`prstDash`), and independent transparent 3D PNG assets.
   - Verify `figure.project/` preserves `figure_ir.json` (portable relative paths, no host drive or home directory leaks), `.locks.json` (out-of-band lock digests), and content-hashed asset cache.
4. **Targeted Revision Loop**:
   - When an audit fails, route the fix back to the exact responsible layer (`L1` semantics, `L2` layout/offsets, `L3` IR params, or `L4` lookdev) so unchanged 3D panels hit cache instead of blindly regenerating the entire figure.
