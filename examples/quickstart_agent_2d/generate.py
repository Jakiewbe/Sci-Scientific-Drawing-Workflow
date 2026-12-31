"""Generate a 2.5D isometric vector baseplate + v1 named anchors via `sci_fig.draw2d`.

Run from the repository root:
    python examples/quickstart_agent_2d/generate.py
"""
from __future__ import annotations

import math
from pathlib import Path

from sci_fig.draw2d import Canvas, IsoProjection, mix_hex


def build_panel_25d(out_dir: Path) -> dict:
    """Create `panel_25d.svg` and `panel_25d.anchors.json` with zero baked text."""
    canvas = Canvas(
        96.0,
        66.0,
        title="2.5D Isometric Solid-State Interphase Stack",
        desc="Original 2.5D vector baseplate generated with sci_fig.draw2d (no text baked in).",
    )
    iso = IsoProjection(origin=(48.5, 48.0), scale=3.9, angle_deg=30.0)

    # Subtle card backdrop marked as non-categorical zone tint
    with canvas.layer(id="backdrop", color_role="zone_tint"):
        canvas.rect(
            1.2, 1.2, 93.6, 63.6,
            fill="#F8FAFC", stroke="#CBD5E1", stroke_width=0.25, rx=2.2,
        )

    # Soft ground contact shadow marked explicitly with data_color_role="shading"
    with canvas.layer(id="ground_shadow", data_color_role="shading"):
        shadow_poly = iso.project_many([
            (-3.6, -2.8, -0.15), (3.8, -2.8, -0.15),
            (3.8, 3.0, -0.15), (-3.6, 3.0, -0.15),
        ])
        canvas.polygon(shadow_poly, fill="#94A3B8", fill_opacity=0.28, stroke="none")

    # 2.5D stacked functional layers (back-to-front painter order, Okabe-Ito high-contrast palette)
    with canvas.layer(id="device_stack"):
        anode = iso.iso_box(
            canvas, -3.2, -2.5, 0.0, 6.4, 5.0, 1.45,
            fill="#3B4F66", stroke="#1E293B", stroke_width=0.20,
        )
        sei = iso.iso_box(
            canvas, -3.2, -2.5, 1.45, 6.4, 5.0, 0.85,
            fill="#0072B2", stroke="#1E293B", stroke_width=0.20,
        )
        garnet = iso.iso_box(
            canvas, -3.2, -2.5, 2.30, 6.4, 5.0, 1.85,
            fill="#008A68", stroke="#1E293B", stroke_width=0.20,
        )

        # Recessed surface highlight along the LiF interphase edge (non-categorical shading)
        with canvas.layer(id="interphase_highlights", data_color_role="shading"):
            glint = iso.project_many([(-3.0, 2.5, 2.26), (3.0, 2.5, 2.26), (3.0, -2.3, 2.26)])
            canvas.polyline(
                glint, stroke=mix_hex("#0072B2", "#FFFFFF", 0.55),
                stroke_width=0.32, stroke_opacity=0.75,
            )

        # Upper hexagonal composite cathode prism
        hex_fp = [
            (2.05 * math.cos(i * math.pi / 3.0), 2.05 * math.sin(i * math.pi / 3.0))
            for i in range(6)
        ]
        cathode = iso.iso_prism(
            canvas, hex_fp, 4.15, 1.30,
            fill="#D55E00", stroke="#1E293B", stroke_width=0.20,
        )

        # Top cylindrical current collector post (neutral metallic slate, CVD-safe)
        collector = iso.iso_cylinder(
            canvas, 0.0, 0.0, 5.45, 0.92, 1.35,
            fill="#64748B", stroke="#1E293B", stroke_width=0.20,
        )

    # Schematic Li+ transport channel markers embedded cleanly in the vector baseplate
    with canvas.layer(id="ion_beads", data_color_role="shading"):
        for ix, iy, iz in ((-1.1, 1.2, 1.1), (-0.8, 0.9, 2.9), (-0.4, 0.5, 4.6)):
            u, v = iso.project(ix, iy, iz)
            canvas.circle(u, v, 0.95, fill="#E69F00", stroke="#1E293B", stroke_width=0.16)

    # Export exact UV landmarks to panel_25d.anchors.json for native free_canvas overlays
    canvas.mark_anchor("collector_top", *collector["top_center"])
    canvas.mark_anchor("cathode_right", *iso.project(1.9, 0.2, 4.85))
    canvas.mark_anchor("garnet_right", *garnet["right_center"])
    canvas.mark_anchor("sei_right", *sei["right_center"])
    canvas.mark_anchor("anode_right", *anode["right_center"])
    canvas.mark_anchor("sei_left", *sei["left_center"])
    canvas.mark_anchor("anode_left", *anode["left_center"])

    svg_path = out_dir / "panel_25d.svg"
    anchors_path = out_dir / "panel_25d.anchors.json"
    return canvas.save(svg_path, anchors_path=anchors_path, check_palette=True)


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    info = build_panel_25d(here)
    print(f"Wrote {info['svg_path']} ({info['anchor_count']} anchors, palette_ok={info['palette_audit']['ok']})")
