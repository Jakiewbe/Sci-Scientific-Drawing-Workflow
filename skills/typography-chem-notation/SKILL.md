---
name: typography-chem-notation
description: Enforce publication-grade typography, font floors, chemical formula sub/superscripts, crystallographic Miller indices, and SI unit spacing in Figure IR text fields.
---

# Typography & Chemical Notation Skill (L2/L4)

## Hard Rules (Enforced by Engine)
- **Font size floor**: Never go below `6.0 pt` (recommended `7.0 pt` for callouts/sublabels, `7.5 pt` bold for panel titles, `9.5–10.0 pt` bold for figure titles).
- **Zero overlap**: Keep panel titles concise (<= 22 characters) so PowerPoint and SVG stay single-line with zero wrapping collisions.

## Chemical & Scientific Markup Syntax (`sci_fig/compositor/chem_text.py`)
Use explicit markup in `scientific_entities[].formula` and `layout.annotations[].text` so BOTH SVG (`baseline-shift`) and PPTX (`a:rPr baseline`) render true typographic sub/superscripts:
- **Stoichiometric subscripts**: `Fe_3O_4@C`, `H_2O`, `Li_{1-x}FePO_4`, `FeCl_3·6H_2O`
- **Ionic charges & oxidation states**: `Li^+`, `Fe^{3+}`, `SO_4^{2-}`, `e^-`
- **Hydrates & adducts**: use middle dot `·` (`FeCl_3·6H_2O`), never `*` or `.`
- **Physical units & ranges**: insert a space before units (`180 °C, 12 h`, `4.027 Å`, `10 mA cm^{-2}`); use en-dash `–` for numeric ranges (`10–50 nm`).
- **Crystallography**: space groups with minus (`Fm-3m`), planes in parentheses `(111)`, directions in brackets `[110]`, families in braces `{100}`.

## Contrast & Legibility
- Callout text on white `#FFFFFF` background must maintain WCAG contrast `>= 3.0:1` (never use pale yellow or sky-blue text without darkening the text tone).
- Verify all text shapes remain native editable text in PPTX (never rasterized).
