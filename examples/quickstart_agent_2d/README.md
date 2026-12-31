# 60-Second Direction A Quickstart (2.5D Vector + Native Overlays)

<p align="center">
  <img src="preview.jpg" alt="60-Second Direction A Quickstart Preview" width="100%" />
</p>

This minimal example demonstrates the full Direction A workflow with zero Blender and zero built-in discipline templates:

1. `generate.py` draws an original 2.5D isometric solid-state interphase stack using `sci_fig.draw2d.Canvas` + `IsoProjection` + `data_color_role="shading"` and writes `panel_25d.svg` plus SHA-256-bound `panel_25d.anchors.json`.
2. `flow.yaml` composes the vector panel on `layout: free_canvas`, binds native Tier-1 overlays via `{ref: stack_25d, anchor: ...}`, renders chemical sub/superscripts (`Li_7La_3Zr_2O_{12}`, `Li^+`, `e^-`), and uses an inhibition T-bar arrow (`head_style: tbar`).
3. `scidrawing deliver` builds, audits under `nature_double --strict`, exports 600 DPI publication files, and verifies all five formats atomically.

## Run in 60 Seconds

```powershell
python examples/quickstart_agent_2d/generate.py
scidrawing deliver examples/quickstart_agent_2d/flow.yaml --out build/quickstart --journal nature_double --strict
```

Inspect `build/quickstart/figure_editable.pptx` (every text box, chemical formula, callout, T-bar arrow, and legend entry is native PowerPoint editable while the 2.5D vector baseplate moves as a whole panel) and `build/quickstart/figure_editable.svg`.
