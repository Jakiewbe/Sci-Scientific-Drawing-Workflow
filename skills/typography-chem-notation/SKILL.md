---
name: typography-chem-notation
description: Enforce publication-grade typography, font floors, chemical formula sub/superscripts, crystallographic Miller indices, SI unit spacing, and W3C WCAG 2.2 AA contrast in Figure IR text fields.
---

# Typography & Chemical Notation Skill (L2/L4)

## Hard Rules (Enforced by Engine)
- **Publication font whitelist (`DISALLOWED_FONT_FAMILY`)**: Use a supported publication font from the configured whitelist. Pair `meta.font_family: Times New Roman` with `meta.cjk_font_family: SimSun` for Chinese thesis typography. The SVG font stack and PPTX `<a:latin>` plus `<a:ea>` remain editable. Illegal fonts are rejected without silent fallback.
- **Font size floor**: Engine hard floor is `6.0 pt` (`constraints.hard.min_font_pt >= 6.0`); recommended `7.0 pt` for callouts/sublabels, `7.5 pt` bold for panel titles, `9.5–10.0 pt` bold for figure titles. (Some journals like Nature permit down to `5.0 pt`, but `sci-fig` keeps `6.0 pt` as its stricter legibility floor.)
- **Zero overlap**: Keep panel titles concise (<= 22 characters) so PowerPoint and SVG stay single-line with zero wrapping collisions.

## Chemical & Scientific Markup Syntax (`sci_fig/compositor/chem_text.py`)
Use explicit markup in `scientific_entities[].formula` and `layout.annotations[].text` so BOTH SVG (SVG 1.1 numeric `dy` with exact baseline reset and `data-script="sub"|"super"`, never `baseline-shift`) and PPTX (`a:rPr baseline`) render true typographic sub/superscripts; use true Unicode minus `−` (`U+2212`) rather than ASCII hyphen `-` for negative ionic charges and exponents:
- **Stoichiometric subscripts**: `Fe_3O_4@C`, `H_2O`, `Li_{1−x}FePO_4`, `FeCl_3·6H_2O`
- **Ionic charges & oxidation states**: `Li^+`, `Fe^{3+}`, `SO_4^{2−}`, `e^{−}`
- **Hydrates & adducts**: use middle dot `·` (`FeCl_3·6H_2O`), never `*` or `.`
- **Physical units & ranges**: insert a space before units (`180 °C, 12 h`, `4.027 Å`, `10 mA cm^{−2}`); use en-dash `–` for numeric ranges (`10–50 nm`).
- **Crystallography**: space groups with minus (`Fm-3m`), planes in parentheses `(111)`, directions in brackets `[110]`, families in braces `{100}`.

## Contrast & Legibility (W3C WCAG 2.2 AA)
- 7 pt bold callout text is normal-size text (not large text >= 14 pt bold): maintain **WCAG 2.2 AA `>= 4.5:1`** contrast against white `#FFFFFF` background (contrast `< 2.0:1` is rejected as an error; `2.0–4.5:1` raises a contrast warning).
- Keep object and text colours separate when needed: `annotation.semantic_color_key` colours the leader/dot and object identity, while optional `annotation.text_color` (`#RRGGBB`) darkens only the label text so the same scientific object can stay light while its callout passes `>= 4.5:1`.
- Verify all text shapes remain native editable text in PPTX (never rasterized).

## Open route compatibility
Reference coordinates and built-in primitives are optional. Prefer the author's real assets and open routes, including `free_canvas`, external images or meshes, CJK font pairing, and `review_external_figure`.
