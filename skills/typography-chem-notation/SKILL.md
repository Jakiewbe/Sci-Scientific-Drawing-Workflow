---
name: typography-chem-notation
description: Enforce publication-grade typography, font floors, chemical formula sub/superscripts, crystallographic Miller indices, SI unit spacing, and W3C WCAG 2.2 AA contrast in Figure IR text fields.
---

# Typography & Chemical Notation Skill (L2/L4)

## Hard Rules (Enforced by Engine)
- **Strict 2-font whitelist (`DISALLOWED_FONT_FAMILY`)**: Only `"Arial"` (default) and `"Times New Roman"` are permitted across SVG, PPTX, and PDF outputs. Set `meta.font_family` (figure-wide) or `layout.nodes[].style.font_family` (per-node override, e.g. `Times New Roman` on `formula_box` inside an `Arial` figure) in IR `1.1.0`. Never emit fallback stacks such as `"Arial, Helvetica, sans-serif"`.
- **Font size floor**: Engine hard floor is `6.0 pt` (`constraints.hard.min_font_pt >= 6.0`); recommended `7.0 pt` for callouts/sublabels, `7.5 pt` bold for panel titles, `9.5–10.0 pt` bold for figure titles. (Some journals like Nature permit down to `5.0 pt`, but `sci-fig` keeps `6.0 pt` as its stricter legibility floor.)
- **Zero overlap**: Keep panel titles concise (<= 22 characters) so PowerPoint and SVG stay single-line with zero wrapping collisions.

## Chemical & Scientific Markup Syntax (`sci_fig/compositor/chem_text.py`)
Use explicit markup in `scientific_entities[].formula` and `layout.annotations[].text` so BOTH SVG (`baseline-shift`) and PPTX (`a:rPr baseline`) render true typographic sub/superscripts:
- **Stoichiometric subscripts**: `Fe_3O_4@C`, `H_2O`, `Li_{1-x}FePO_4`, `FeCl_3·6H_2O`
- **Ionic charges & oxidation states**: `Li^+`, `Fe^{3+}`, `SO_4^{2-}`, `e^-`
- **Hydrates & adducts**: use middle dot `·` (`FeCl_3·6H_2O`), never `*` or `.`
- **Physical units & ranges**: insert a space before units (`180 °C, 12 h`, `4.027 Å`, `10 mA cm^{-2}`); use en-dash `–` for numeric ranges (`10–50 nm`).
- **Crystallography**: space groups with minus (`Fm-3m`), planes in parentheses `(111)`, directions in brackets `[110]`, families in braces `{100}`.

## Contrast & Legibility (W3C WCAG 2.2 AA)
- 7 pt bold callout text is normal-size text (not large text >= 14 pt bold): maintain **WCAG 2.2 AA `>= 4.5:1`** contrast against white `#FFFFFF` background (contrast `< 2.0:1` is rejected as an error; `2.0–4.5:1` raises a contrast warning).
- Keep object and text colours separate when needed: `annotation.semantic_color_key` colours the leader/dot and object identity, while optional `annotation.text_color` (`#RRGGBB`) darkens only the label text so the same scientific object can stay light while its callout passes `>= 4.5:1`.
- Verify all text shapes remain native editable text in PPTX (never rasterized).
