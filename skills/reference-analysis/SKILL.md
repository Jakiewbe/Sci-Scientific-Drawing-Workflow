---
name: reference-analysis
description: Deconstruct a user-provided reference scientific figure into reusable visual grammar (layout rhythm, abstraction level, whitespace ratio, and CVD-safe palette cues) without copying scientific content or pixels.
---

# Reference Analysis Skill (L2 Visual Direction)

## Core Principle
Extract **design grammar only** — never trace, copy, or hallucinate scientific structures from a reference figure.

## Workflow
1. Run `sci-fig analyze-ref <reference_image>` (or MCP tool `analyze-ref`) to obtain a quantitative `reference_style_brief.json`:
   - `estimated_layout_class` (`single_column_vertical` | `square_balanced` | `double_column_horizontal`)
   - `background.whitespace_ratio` (target `0.45–0.75` for clean journal breathing room)
   - `dominant_palette` and `palette_cvd_check.cvd_safe_recommended`
   - `visual_rhythm` (`estimated_horizontal_bands`, `estimated_vertical_bands`, `edge_density`)
2. Combine quantitative metrics with visual inspection to extract **4 transferable rules**:
   - **Narrative flow**: L→R process, macro→micro zoom, or 2×2 comparison grid.
   - **Abstraction budget**: Which panels stay crisp 2D cross-sections vs 3D renders.
   - **Color hierarchy**: 1–2 primary focal hues + 2–3 muted supporting hues + neutral slate substrate/text. If `palette_cvd_check.cvd_safe_recommended` is `false`, **upgrade** the palette to a CVD-safe equivalent instead of imitating a red-green trap.
   - **Annotation style**: Straight callout leaders, compact pill badges, single-line panel titles.
3. Map extracted rules into `Figure IR.visual_direction` (`narrative_flow`, `modality`, `abstraction_level`, `color_semantics`, `lookdev`) strictly driven by the user's OWN `scientific_entities` and `evidence`.
