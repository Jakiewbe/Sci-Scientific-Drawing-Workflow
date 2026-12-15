---
name: semantic-color-lookdev
description: L2 Semantic Color & Scientific Lookdev Skill — establish meaning-driven color mappings, colorblind-safe contrast, and physically grounded lighting/material choices without locking every paper into one fixed palette or style.
---

# L2 · Semantic Color & Scientific Lookdev Skill

## Hard vs Soft Constraints
- **Hard**: Every color in `visual_direction.color_semantics` must represent a consistent physical/chemical identity across all panels and legend swatches; text-on-background contrast must remain legible (`>= 4.5:1` for annotations). When a semantic object colour is too light for 7 pt text, keep the object colour and set a darker `annotation.text_color` instead of distorting the palette.
- **Soft (Agent-decided per paper)**: Hue family, saturation level, material sheen, and background tone. Do **not** blindly enforce one fixed palette (e.g., NPG or Morandi) as if it were a universal journal rule.

## Color Semantics Rules
1. **One Substance, One Color**: If `core_material` (`Fe_3O_4`) is terracotta `#C95B3C` in Step 2, keep it `#C95B3C` inside Step 4's solid-liquid interface and in the semantic legend. Editing `color_semantics` in `Figure IR v1` propagates automatically to both 3D materials and 2D swatches.
2. **CVD (Colorblind) Safety**: Avoid pairing pure red and pure green for opposing states without luminance or shape/line-style distinction (use solid vs dashed arrows and luminance contrast).
3. **Evidence Distinction**: Reserve soft neutral/cool hues for `Schematic`, crisp teal for `Data`, and warm amber for `Proposed` badges.

## Lookdev & Backend Routing Guidance
- **Transparent / Glass / Liquid / Translucent Coating Scenes**: Always route to `blender_cpu` (`Cycles CPU + OpenImageDenoise`, `16–24 spp`, circular shadow catcher on pure white cards). Never route transparent glTF scenes to `jolteon_cpu` (`render_engines.py` actively blocks this due to upstream Issue #29).
- **Opaque Solids / Crystal Lattices / Fast Framing Previews**: Either `blender_cpu` or `jolteon_cpu` (`fast` for `< 0.35 s` framing checks, `pt` for opaque renders).
- **Lighting**: Favor soft studio three-point lighting with gentle contact shadows; avoid neon rim glare, excessive glossy oiliness, or dark theatrical backgrounds unless fluorescence/dark-field microscopy context requires it.
