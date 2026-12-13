# REVIEW.md — Phase 0 Scientific Illustration Infrastructure Review Criteria

## Scope & Intent
- Phase 0 technical feasibility PoC only (architecture v2, Figure IR v0, T01–T07 multi-route CPU benchmarks, Hybrid Compositor SVG/PPTX, E1–E8 edit checks, upstream capability matrix).
- Do NOT request full Web UI, large multi-discipline asset packs, or production packaging yet.

## High-Priority Review Focus
1. **Scientific Rigor & Integrity**: Does `Figure IR v0` + validator truly enforce `data_derived / schematic / hypothetical` separation and prevent overclaiming? Any loopholes?
2. **Benchmark Fairness & Statistical Validity**: Are Route A/B/C/D comparisons (Windows x64 CPU) apples-to-apples, reproducible, and honest about failures, licenses (`GPL-3.0` vs `MIT`), and unverified items (e.g., Illustrator GUI)?
3. **Architecture & Decoupling**: Does `Figure IR` cleanly decouple scientific semantics from geometry/render backends? Are there leaky abstractions or hidden coupling to Blender/Jolteon/Sculta?
4. **Hybrid Compositor & Editability**: Inspect `projection.py` 3D→2D math (coordinate conventions, aspect/FOV alignment with Blender/Jolteon), content-addressed caching, `edit_state` lock/override preservation, SVG/PPTX chemical formula & connector integrity.
5. **Visual & UX Honesty**: Check `phase0_visual_comparison.jpg` and `t07_ppt_qa_v4.jpg` (if accessible) for real scientific readability, overlap, clipping, or overstated claims.

## Noise Reduction
- Skip pure code-style nitpicks. Merge findings sharing one root cause.
- Distinguish verified facts from inferences; cite exact file paths and line numbers.
