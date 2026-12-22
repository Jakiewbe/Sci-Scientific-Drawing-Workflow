---
name: semantic-color-lookdev
description: Semantic color and scientific lookdev rules.
---

# L2 · Semantic Color & Scientific Lookdev Skill

## Hard vs Soft Constraints
- **Hard**: Every color in `visual_direction.color_semantics` must keep one
  physical or chemical identity across panels and legend swatches.
  Text-on-background contrast must remain legible (`>= 4.5:1`).
  When an object color is too light for 7 pt text, use a darker annotation
  color instead of changing the semantic object color.
- **Soft (Agent-decided per paper)**: Hue family, saturation level and material sheen.
  Background tone is agent-decided. **Do not** enforce one fixed palette.

## Color Semantics Rules
1. **One Substance, One Color**: Keep one semantic color for a material across
   every step, interface and legend. Editing `color_semantics` propagates to
   both 3D materials and 2D swatches.
2. **CVD (Colorblind) Safety**: Avoid pure red and pure green as the only
   distinction. Add luminance, shape or solid-versus-dashed line style.
3. **Evidence Distinction**: Use neutral or cool hues for `Schematic`, teal
   for `Data`, and warm amber for `Proposed` badges.

## Lookdev & Backend Routing Guidance
- **Transparent or liquid scenes**: Route to `blender_cpu` with Cycles CPU
  and OpenImageDenoise. Use a circular shadow catcher on white cards.
  Do not route transparent glTF scenes to `jolteon_cpu`.
- **Opaque solids and crystal lattices**: Use `blender_cpu` or `jolteon_cpu`.
  Use the fast route for framing checks and the path tracer for opaque renders.
- **Lighting**: Favor soft studio three-point lighting and gentle contact shadows.
  Avoid neon rim glare and excessive glossy oiliness.

## Palette checks

- Keep a continuous colorbar separate from categorical legend entries. Check the ramp visually and inspect discrete color boundaries.
- Keep one semantic hue per material or state across hero, inset, legend and curve.
  Use line style and luminance for color-vision deficiency safety.
- Use pale fills for 2D zones and medium-value structural strokes.
  Keep one saturated accent for the measured or selected state.
  Simulated gloss or translucency is not evidence.
