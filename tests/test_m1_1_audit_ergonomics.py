"""M1.1 Track 1 red-green tests: contrast stratum, text-free draw2d paths, color roles, and draw2d DX."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
import xml.etree.ElementTree as ET

from PIL import Image, ImageDraw
import pytest

from sci_fig.backends.external_svg import (
    ExternalSvgError,
    inspect_and_sanitize_external_svg,
)
from sci_fig.draw2d import Canvas, IsoProjection, shade_hex
from sci_fig.validation.color_audit import audit_color_semantics
from sci_fig.validation.external_review import review_external_figure


def _audit_external_svg(tmp_path: Path, svg_path: Path) -> tuple[list[dict], dict]:
    params = {
        "svg_file": svg_path.name,
        "plotting_tool": "sci_fig.draw2d",
        "svg_sha256": hashlib.sha256(svg_path.read_bytes()).hexdigest(),
    }
    node = {"object_id": "panel_a", "generator": "external_svg", "params": params}
    return audit_color_semantics({"geometry_nodes": [node]}, tmp_path)


def _save_300dpi_rgb(path: Path, im: Image.Image) -> Path:
    im.save(path, format="PNG", dpi=(300, 300))
    return path


# ---------------------------------------------------------------------------
# 1. LOW_CONTRAST raster contrast stratum (external_review.py)
# ---------------------------------------------------------------------------


def test_review_pastel_zone_fill_with_dark_ink_passes_without_low_contrast(tmp_path: Path):
    """White canvas with large pastel #EAF7F2 zone fill (~55%) + crisp #192E43 dark ink (~4%) must PASS."""
    # 2200 x 1200 px at 300 DPI >= 183 mm nature_double 300 PPI floor
    w, h = 2200, 1200
    im = Image.new("RGB", (w, h), "#FFFFFF")
    draw = ImageDraw.Draw(im)
    # Large subtle pastel zone fill covering ~56% of frame with generous white margins
    draw.rectangle((160, 140, 1980, 1020), fill="#EAF7F2")
    # Crisp dark ink borders & vector bars (~4% of total pixels, no text residue)
    draw.rectangle((160, 140, 1980, 1020), outline="#192E43", width=10)
    draw.rectangle((300, 260, 560, 460), fill="#192E43")
    draw.rectangle((700, 520, 960, 700), fill="#192E43")

    png = _save_300dpi_rgb(tmp_path / "pastel_with_ink.png", im)
    report = review_external_figure(png, journal="nature_double")
    codes = {f["code"] for f in report["findings"]}
    assert "LOW_CONTRAST" not in codes, report["findings"]
    assert report["status"] == "PASS", report["findings"]
    # Overall median contrast stays accurate (< 1.5), while ink stratum captures crisp ink (>= 3.0)
    assert report["metrics"]["foreground_background_contrast"] < 1.5
    assert report["metrics"]["foreground_ink_contrast"] >= 3.0


def test_review_pastel_gradient_and_pdms_cutaway_with_dark_ink_passes(tmp_path: Path):
    """Smooth pastel/PDMS gradient dominating the frame + >=0.5% dark ink must PASS cleanly."""
    w, h = 2200, 1200
    im = Image.new("RGB", (w, h), "#FFFFFF")
    draw = ImageDraw.Draw(im)
    # Draw subtle horizontal pastel/PDMS gradient across ~55% of canvas (#DFE8EE -> #F1F6F9)
    x0, x1 = 180, 1960
    for x in range(x0, x1):
        t = (x - x0) / float(x1 - x0 - 1)
        r = int(round(223 + (241 - 223) * t))
        g = int(round(232 + (246 - 232) * t))
        b = int(round(238 + (249 - 238) * t))
        draw.line([(x, 150), (x, 1020)], fill=(r, g, b))
    # Crisp dark ink bars covering ~2.5% of total canvas
    draw.rectangle((260, 240, 460, 400), fill="#192E43")
    draw.rectangle((1400, 700, 1620, 860), fill="#192E43")

    png = _save_300dpi_rgb(tmp_path / "pastel_gradient_with_ink.png", im)
    report = review_external_figure(png, journal="nature_double")
    codes = {f["code"] for f in report["findings"]}
    assert "LOW_CONTRAST" not in codes, report["findings"]
    assert report["status"] == "PASS", report["findings"]
    assert report["metrics"]["foreground_background_contrast"] < 1.5
    assert report["metrics"]["foreground_ink_contrast"] >= 3.0


def test_review_truly_washed_out_pale_rasters_still_trigger_low_contrast(tmp_path: Path):
    """Washed-out pale-only figures, pale+tiny dust (<0.5%), and pale+yellow still trigger LOW_CONTRAST."""
    w, h = 2160, 1200

    # Case A: pure pale #EAF7F2 on white (zero dark ink)
    im_pale = Image.new("RGB", (w, h), "#FFFFFF")
    ImageDraw.Draw(im_pale).rectangle((180, 150, 1960, 1020), fill="#EAF7F2")
    rep_pale = review_external_figure(_save_300dpi_rgb(tmp_path / "pale_only.png", im_pale), journal="nature_double")
    assert "LOW_CONTRAST" in {f["code"] for f in rep_pale["findings"]}, rep_pale

    # Case B: pale PDMS #E5E5E5 + slightly darker washed-out #C8C8C8 (contrast 1.67 < 3.0)
    im_wash = Image.new("RGB", (w, h), "#FFFFFF")
    d_wash = ImageDraw.Draw(im_wash)
    d_wash.rectangle((180, 150, 1960, 1020), fill="#E5E5E5")
    d_wash.rectangle((300, 260, 1000, 760), fill="#C8C8C8")
    rep_wash = review_external_figure(_save_300dpi_rgb(tmp_path / "washed_gray.png", im_wash), journal="nature_double")
    assert "LOW_CONTRAST" in {f["code"] for f in rep_wash["findings"]}, rep_wash

    # Case C: pale #E5E5E5 + negligible dark speck (< 0.5% of total pixels -> ~0.15%)
    im_speck = Image.new("RGB", (w, h), "#FFFFFF")
    d_speck = ImageDraw.Draw(im_speck)
    d_speck.rectangle((180, 150, 1960, 1020), fill="#E5E5E5")
    d_speck.rectangle((300, 300, 360, 360), fill="#192E43")  # 3600 / 2592000 = 0.14%
    rep_speck = review_external_figure(_save_300dpi_rgb(tmp_path / "pale_speck.png", im_speck), journal="nature_double")
    assert "LOW_CONTRAST" in {f["code"] for f in rep_speck["findings"]}, rep_speck

    # Case D: pale #E5E5E5 + low-luminance-contrast bright yellow #FFFF00 (WCAG ~1.07:1)
    im_yel = Image.new("RGB", (w, h), "#FFFFFF")
    d_yel = ImageDraw.Draw(im_yel)
    d_yel.rectangle((180, 150, 1960, 1020), fill="#E5E5E5")
    d_yel.rectangle((300, 300, 700, 620), fill="#FFFF00")
    rep_yel = review_external_figure(_save_300dpi_rgb(tmp_path / "pale_yellow.png", im_yel), journal="nature_double")
    assert "LOW_CONTRAST" in {f["code"] for f in rep_yel["findings"]}, rep_yel


# ---------------------------------------------------------------------------
# 2. EXTERNAL_SVG_OUTLINED_TEXT vs text-free draw2d curved <path>s
# ---------------------------------------------------------------------------


def test_draw2d_120_curved_stroke_only_paths_classify_as_no_text(tmp_path: Path):
    """A text-free draw2d SVG with 120 curved fill='none' <path> tails must be text_mode=='no_text'."""
    c = Canvas(120.0, 60.0, title="Bilayer tails")
    for i in range(120):
        x = 4.0 + (i % 60) * 1.85
        y0 = 18.0 if i < 60 else 42.0
        dy = 10.0 if i < 60 else -10.0
        d = f"M {x:.2f} {y0:.2f} Q {x + 0.6:.2f} {y0 + dy * 0.5:.2f} {x:.2f} {y0 + dy:.2f}"
        c.path(d, fill="none", stroke="#192E43", stroke_width=0.22)

    svg_path = tmp_path / "bilayer_tails.svg"
    c.save(svg_path)
    raw = svg_path.read_text(encoding="utf-8")
    assert 'data-scidrawing-source="draw2d"' in raw
    assert 'data-scidrawing-text-free="true"' in raw

    insp = inspect_and_sanitize_external_svg(svg_path, "tails")
    assert not insp.outlined_text_detected
    assert insp.text_mode == "no_text"
    assert insp.root.get("data-scidrawing-source") == "draw2d"
    assert insp.root.get("data-scidrawing-text-free") == "true"


def test_stroke_only_paths_inherited_or_zero_fill_opacity_are_never_outlined_text(tmp_path: Path):
    """Even non-draw2d SVGs with >=20 stroke-only paths (inherited fill='none' or fill-opacity='0') are no_text."""
    curves_inherited = "".join(
        f'<path d="M {i} 10 Q {i + 2} 15 {i} 20"/>' for i in range(40)
    )
    svg_a = tmp_path / "inherited_none.svg"
    svg_a.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40">'
        f'<g fill="none" stroke="#192E43" stroke-width="0.5">{curves_inherited}</g>'
        "</svg>",
        encoding="utf-8",
    )
    insp_a = inspect_and_sanitize_external_svg(svg_a, "inh")
    assert not insp_a.outlined_text_detected
    assert insp_a.text_mode == "no_text"

    curves_zero_op = "".join(
        f'<path d="M {i} 10 Q {i + 2} 15 {i} 20" fill="#192E43" fill-opacity="0" stroke="#192E43"/>'
        for i in range(40)
    )
    svg_b = tmp_path / "zero_fill_opacity.svg"
    svg_b.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40">{curves_zero_op}</svg>',
        encoding="utf-8",
    )
    insp_b = inspect_and_sanitize_external_svg(svg_b, "zop")
    assert not insp_b.outlined_text_detected
    assert insp_b.text_mode == "no_text"


def test_draw2d_filled_schematic_paths_no_text_while_real_outlined_glyphs_still_fail(tmp_path: Path):
    """Verified text-free draw2d geometry passes as no_text, while real filled glyph paths STILL trigger outlined_paths."""
    # 1. Legitimate draw2d filled curved vesicles/droplets (scattered, stroked, zero text)
    c = Canvas(120.0, 80.0)
    for idx in range(30):
        cx = 10.0 + (idx % 6) * 18.0
        cy = 10.0 + (idx // 6) * 14.0
        d = f"M {cx - 4:.2f} {cy:.2f} Q {cx:.2f} {cy - 5:.2f} {cx + 4:.2f} {cy:.2f} Q {cx:.2f} {cy + 4:.2f} {cx - 4:.2f} {cy:.2f} Z"
        c.path(d, fill="#0072B2", stroke="#192E43", stroke_width=0.25)
    svg_geom = tmp_path / "draw2d_vesicles.svg"
    c.save(svg_geom)
    insp_geom = inspect_and_sanitize_external_svg(svg_geom, "ves")
    assert not insp_geom.outlined_text_detected
    assert insp_geom.text_mode == "no_text"

    # 2. External non-draw2d SVG with 25 filled short paths (no text) -> MUST STILL trigger outlined_paths!
    glyphs = "".join(
        f'<path d="M {4 + i * 3} 10 L {5 + i * 3} 14 L {3 + i * 3} 14 Z" fill="#111111"/>'
        for i in range(25)
    )
    svg_out = tmp_path / "outlined_generic.svg"
    svg_out.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 30">{glyphs}</svg>',
        encoding="utf-8",
    )
    insp_out = inspect_and_sanitize_external_svg(svg_out, "out")
    assert insp_out.outlined_text_detected
    assert insp_out.text_mode == "outlined_paths"

    # 3. Real Matplotlib/Illustrator glyph IDs MUST STILL trigger even if draw2d tags are spoofed!
    svg_spoof_id = tmp_path / "spoof_id.svg"
    svg_spoof_id.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 30" '
        'data-scidrawing-source="draw2d" data-scidrawing-text-free="true">'
        '<path id="DejaVuSans-41" d="M 4 10 L 6 14 L 2 14 Z" fill="#000"/>'
        "</svg>",
        encoding="utf-8",
    )
    insp_spoof_id = inspect_and_sanitize_external_svg(svg_spoof_id, "sid")
    assert insp_spoof_id.outlined_text_detected
    assert insp_spoof_id.text_mode == "outlined_paths"

    # 4. Baseline-aligned varied unstroked closed glyph cluster MUST STILL trigger even with spoofed draw2d tags!
    cluster = []
    for i in range(22):
        x = 5.0 + i * 3.2
        variant = i % 5
        if variant == 0:
            d = f"M {x:.1f} 12 L {x + 1.2:.1f} 12 L {x + 1.6:.1f} 16 L {x:.1f} 16 Z"
        elif variant == 1:
            d = f"M {x:.1f} 12.2 C {x + 1.5:.1f} 12.2 {x + 1.8:.1f} 15.8 {x:.1f} 16 Z"
        elif variant == 2:
            d = f"M {x:.1f} 12.5 L {x + 2.0:.1f} 12.5 L {x + 1.0:.1f} 16 Z"
        elif variant == 3:
            d = f"M {x:.1f} 11.8 L {x + 0.9:.1f} 11.8 L {x + 0.9:.1f} 16 L {x:.1f} 16 Z"
        else:
            d = f"M {x:.1f} 12.1 Q {x + 1.9:.1f} 14.0 {x + 0.2:.1f} 16 L {x + 1.8:.1f} 16 Z"
        cluster.append(f'<path d="{d}" fill="#111111"/>')
    svg_spoof_cluster = tmp_path / "spoof_cluster.svg"
    svg_spoof_cluster.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40" '
        'data-scidrawing-source="draw2d" data-scidrawing-text-free="true">'
        + "".join(cluster)
        + "</svg>",
        encoding="utf-8",
    )
    insp_cluster = inspect_and_sanitize_external_svg(svg_spoof_cluster, "cl")
    assert insp_cluster.outlined_text_detected
    assert insp_cluster.text_mode == "outlined_paths"

    # 4b. Invisible-stroke bypass attempts (stroke-width="0" and stroke-opacity="0") MUST STILL trigger!
    for suffix, extra_attr in (
        ("sw0", 'stroke="#111111" stroke-width="0"'),
        ("sw0px", 'stroke="#111111" stroke-width="0px"'),
        ("so0", 'stroke="#111111" stroke-opacity="0"'),
    ):
        svg_inv_stroke = tmp_path / f"spoof_inv_stroke_{suffix}.svg"
        svg_inv_stroke.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40" '
            'data-scidrawing-source="draw2d" data-scidrawing-text-free="true">'
            + "".join(p.replace('fill="#111111"/>', f'fill="#111111" {extra_attr}/>') for p in cluster)
            + "</svg>",
            encoding="utf-8",
        )
        insp_inv = inspect_and_sanitize_external_svg(svg_inv_stroke, f"inv_{suffix}")
        assert insp_inv.outlined_text_detected, f"Invisible stroke ({extra_attr}) bypassed outlined_paths detection"
        assert insp_inv.text_mode == "outlined_paths"

    # 4c. Fill-alias bypass attempt (#000, #000000, black, rgb(0,0,0)) MUST bucket identically and trigger!
    fill_aliases = ("#000", "#000000", "black", "rgb(0,0,0)")
    aliased_cluster = [
        p.replace('fill="#111111"', f'fill="{fill_aliases[idx % len(fill_aliases)]}"')
        for idx, p in enumerate(cluster)
    ]
    svg_alias_cluster = tmp_path / "spoof_fill_aliases.svg"
    svg_alias_cluster.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40" '
        'data-scidrawing-source="draw2d" data-scidrawing-text-free="true">'
        + "".join(aliased_cluster)
        + "</svg>",
        encoding="utf-8",
    )
    insp_alias = inspect_and_sanitize_external_svg(svg_alias_cluster, "alias")
    assert insp_alias.outlined_text_detected, "Fill alias alternation bypassed outlined_paths detection"
    assert insp_alias.text_mode == "outlined_paths"

    # 4d. Zero-alpha gradient stroke & rgba(...,0) / #00000000 MUST still trigger outlined_paths,
    # while visible fractional rgba(0,0,0,0.5) stroke on valid stroked draw2d shapes MUST pass as no_text!
    svg_zero_grad = tmp_path / "spoof_zero_alpha_grad.svg"
    svg_zero_grad.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40" '
        'data-scidrawing-source="draw2d" data-scidrawing-text-free="true">'
        "<defs>"
        '<linearGradient id="zero_alpha_grad">'
        '<stop offset="0" stop-color="#111111" stop-opacity="0"/>'
        '<stop offset="1" stop-color="#000000" stop-opacity="0"/>'
        "</linearGradient>"
        '<linearGradient id="zero_chain_grad" href="#zero_alpha_grad"/>'
        "</defs>"
        + "".join(
            p.replace('fill="#111111"/>', 'fill="#111111" stroke="url(#zero_chain_grad)" stroke-width="0.5"/>')
            for p in cluster
        )
        + "</svg>",
        encoding="utf-8",
    )
    insp_zgrad = inspect_and_sanitize_external_svg(svg_zero_grad, "zgrad")
    assert insp_zgrad.outlined_text_detected, "Zero-alpha gradient stroke bypassed outlined_paths detection"
    assert insp_zgrad.text_mode == "outlined_paths"

    for suffix, inv_stroke in (
        ("rgba0", 'stroke="rgba(0,0,0,0)" stroke-width="0.5"'),
        ("hex8_0", 'stroke="#11111100" stroke-width="0.5"'),
    ):
        svg_rgba0 = tmp_path / f"spoof_{suffix}.svg"
        svg_rgba0.write_text(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40" '
            'data-scidrawing-source="draw2d" data-scidrawing-text-free="true">'
            + "".join(p.replace('fill="#111111"/>', f'fill="#111111" {inv_stroke}/>') for p in cluster)
            + "</svg>",
            encoding="utf-8",
        )
        insp_r0 = inspect_and_sanitize_external_svg(svg_rgba0, suffix)
        assert insp_r0.outlined_text_detected, f"Invisible {inv_stroke} bypassed outlined_paths detection"
        assert insp_r0.text_mode == "outlined_paths"

    # Genuine outlined text cluster even WITH visible stroke="rgba(0,0,0,0.5)" MUST STILL be caught as outlined_paths!
    svg_stroked_word = tmp_path / "spoof_stroked_word_rgba.svg"
    svg_stroked_word.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40" '
        'data-scidrawing-source="draw2d" data-scidrawing-text-free="true">'
        + "".join(
            p.replace('fill="#111111"/>', 'fill="#0072B2" stroke="rgba(0,0,0,0.5)" stroke-width="0.35"/>')
            for p in cluster[:10]
        )
        + "</svg>",
        encoding="utf-8",
    )
    insp_sword = inspect_and_sanitize_external_svg(svg_stroked_word, "sword")
    assert insp_sword.outlined_text_detected, "Genuine stroked outlined word bypassed outlined_paths detection"
    assert insp_sword.text_mode == "outlined_paths"

    # Non-text stroked shapes: 24 identical repeated stroked icons along a baseline (< 5 distinct shapes)
    # + 120 curved fill="none" paths with stroke="rgba(0,0,0,0.5)" MUST pass cleanly as no_text!
    repeated_icons = "".join(
        f'<path d="M {4.0 + i * 3.8:.1f} 12 Q {5.2 + i * 3.8:.1f} 9 {6.4 + i * 3.8:.1f} 12 '
        f'Q {5.2 + i * 3.8:.1f} 15 {4.0 + i * 3.8:.1f} 12 Z" '
        'fill="#0072B2" stroke="rgba(0,0,0,0.5)" stroke-width="0.35"/>'
        for i in range(24)
    )
    svg_rep_icons = tmp_path / "valid_repeated_stroked_icons.svg"
    svg_rep_icons.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40" '
        'data-scidrawing-source="draw2d" data-scidrawing-text-free="true">'
        + repeated_icons
        + "</svg>",
        encoding="utf-8",
    )
    insp_rep = inspect_and_sanitize_external_svg(svg_rep_icons, "rep")
    assert not insp_rep.outlined_text_detected, "Repeated non-text stroked icons falsely triggered outlined_paths"
    assert insp_rep.text_mode == "no_text"

    curved_rgba_tails = "".join(
        f'<path d="M {2.0 + (i % 60) * 1.6:.1f} {10 if i < 60 else 28} '
        f'Q {2.6 + (i % 60) * 1.6:.1f} {14 if i < 60 else 24} '
        f'{2.0 + (i % 60) * 1.6:.1f} {18 if i < 60 else 20}" '
        'fill="none" stroke="rgba(0,0,0,0.5)" stroke-width="0.25"/>'
        for i in range(120)
    )
    svg_rgba_curves = tmp_path / "valid_rgba_curves.svg"
    svg_rgba_curves.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40" '
        'data-scidrawing-source="draw2d" data-scidrawing-text-free="true">'
        + curved_rgba_tails
        + "</svg>",
        encoding="utf-8",
    )
    insp_rcurves = inspect_and_sanitize_external_svg(svg_rgba_curves, "rcurves")
    assert not insp_rcurves.outlined_text_detected, "Curved fill='none' rgba-stroked paths falsely triggered outlined_paths"
    assert insp_rcurves.text_mode == "no_text"

    # 5. Canvas with a <text> element must NOT tag data-scidrawing-text-free="true"
    c_txt = Canvas(60.0, 30.0)
    t = c_txt.add("text", x=10, y=15, font_family="Arial", font_size=4)
    t.text = "Hello"
    assert 'data-scidrawing-text-free="true"' not in c_txt.to_svg()


def test_external_svg_sanitizer_enforces_strict_data_attribute_allowlist(tmp_path: Path):
    """Only strictly validated data-color-role / data-scidrawing-* values are permitted."""
    bad_cases = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" data-color-role="zone_tint"><rect width="5" height="5" fill="#D62728"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="5" height="5" data-color-role="bypass"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" data-scidrawing-source="illustrator"><rect width="5" height="5"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" data-scidrawing-text-free="yes"><rect width="5" height="5"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><g data-scidrawing-source="draw2d"/></svg>',
    ]
    for idx, xml in enumerate(bad_cases):
        p = tmp_path / f"bad_{idx}.svg"
        p.write_text(xml, encoding="utf-8")
        with pytest.raises(ExternalSvgError) as exc_info:
            inspect_and_sanitize_external_svg(p, f"bad{idx}")
        assert exc_info.value.code == "EXTERNAL_SVG_SECURITY_VIOLATION"


# ---------------------------------------------------------------------------
# 3. L2_COLOR_CVD + data-color-role="shading" | "zone_tint"
# ---------------------------------------------------------------------------


def test_color_role_zone_tint_and_shading_pass_audit_while_untagged_collisions_fail(tmp_path: Path):
    """color_role='zone_tint'/'shading' shapes pass CVD audit, while untagged collisions STILL fail hard."""
    # Case A: Pastel zone washes + tonal shading layers + clean Okabe-Ito untagged semantics -> PASS
    c_good = Canvas(100.0, 60.0)
    with c_good.layer(id="bg_zones", color_role="zone_tint"):
        c_good.rect(2.0, 2.0, 46.0, 56.0, fill="#EAF7F2", stroke="#C6E8DC", stroke_width=0.3)
        c_good.rect(52.0, 2.0, 46.0, 56.0, fill="#FCEEEB", stroke="#F3CFC7", stroke_width=0.3)
    with c_good.layer(id="soft_shading", color_role="shading"):
        c_good.rect(10.0, 10.0, 20.0, 10.0, fill="#475569")
        c_good.rect(12.0, 12.0, 16.0, 6.0, fill="#4A586C")
    # Direct per-primitive color_role
    c_good.circle(75.0, 30.0, 12.0, fill="#DCECF7", color_role="zone_tint")
    # Untagged primary semantic entities (Okabe-Ito blue & vermilion — CVD-safe)
    c_good.rect(15.0, 30.0, 18.0, 14.0, fill="#0072B2", stroke="#192E43", stroke_width=0.3)
    c_good.circle(75.0, 30.0, 6.0, fill="#D55E00", stroke="#192E43", stroke_width=0.3)

    svg_good = tmp_path / "good_roles.svg"
    save_good = c_good.save(svg_good, check_palette=True)
    assert save_good["palette_audit"]["ok"], save_good["palette_audit"]

    issues_good, metrics_good = _audit_external_svg(tmp_path, svg_good)
    assert not issues_good, issues_good
    assert metrics_good["external_svg_colors"]["panel_a"]["chromatic"] == ["#0072B2", "#192E43", "#D55E00"]
    assert metrics_good["external_svg_colors"]["panel_a"]["role_excluded_count"] >= 4

    # Also verify standalone review_external_figure skips data-color-role="zone_tint"|"shading"
    # while still flagging untagged red/green pairs in SVG palette review.
    svg_rev = tmp_path / "review_roles.svg"
    svg_rev.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="60mm" viewBox="0 0 100 60">'
        '<g data-color-role="zone_tint">'
        '<rect x="2" y="2" width="45" height="56" fill="#D62728"/>'
        '<rect x="52" y="2" width="45" height="56" fill="#2CA02C"/>'
        "</g>"
        '<rect x="10" y="10" width="20" height="20" fill="#0072B2"/>'
        '<text x="10" y="50" font-family="Arial" font-size="4">Label</text>'
        "</svg>",
        encoding="utf-8",
    )
    rep_rev = review_external_figure(svg_rev, journal="nature_double")
    assert "CVD_LOW_SEPARATION" not in {f["code"] for f in rep_rev["findings"]}, rep_rev["findings"]

    # Case B: Same zone_tint + untagged red (#D62728) vs green (#2CA02C) -> MUST STILL trigger CVD_*!
    c_cvd = Canvas(100.0, 60.0)
    c_cvd.rect(2.0, 2.0, 96.0, 56.0, fill="#EAF7F2", color_role="zone_tint")
    c_cvd.rect(12.0, 20.0, 24.0, 20.0, fill="#D62728")
    c_cvd.rect(60.0, 20.0, 24.0, 20.0, fill="#2CA02C")
    svg_cvd = tmp_path / "bad_cvd_untagged.svg"
    c_cvd.save(svg_cvd)
    issues_cvd, _ = _audit_external_svg(tmp_path, svg_cvd)
    assert any(i["code"].startswith("CVD_") for i in issues_cvd), issues_cvd

    # Case B2: Same zone_tint + severely colliding red (#CC3333) vs green (#339933) -> hard CVD error!
    c_cvd_err = Canvas(100.0, 60.0)
    c_cvd_err.rect(2.0, 2.0, 96.0, 56.0, fill="#EAF7F2", color_role="zone_tint")
    c_cvd_err.rect(12.0, 20.0, 24.0, 20.0, fill="#CC3333")
    c_cvd_err.rect(60.0, 20.0, 24.0, 20.0, fill="#339933")
    svg_cvd_err = tmp_path / "bad_cvd_err_untagged.svg"
    c_cvd_err.save(svg_cvd_err)
    issues_cvd_err, _ = _audit_external_svg(tmp_path, svg_cvd_err)
    assert any(i["code"].startswith("CVD_") and i["severity"] == "error" for i in issues_cvd_err), issues_cvd_err

    # Case C: Same zone_tint + untagged near-duplicate #504090 vs #514090 -> MUST STILL trigger hard error!
    c_dup = Canvas(100.0, 60.0)
    c_dup.rect(2.0, 2.0, 96.0, 56.0, fill="#EAF7F2", color_role="zone_tint")
    c_dup.circle(30.0, 30.0, 8.0, fill="#504090")
    c_dup.circle(70.0, 30.0, 8.0, fill="#514090")
    svg_dup = tmp_path / "bad_dup_untagged.svg"
    c_dup.save(svg_dup)
    issues_dup, _ = _audit_external_svg(tmp_path, svg_dup)
    assert any(i["code"] == "COLOR_NEAR_DUPLICATE" and i["severity"] == "error" for i in issues_dup), issues_dup


def test_isoprojection_tags_shaded_walls_and_preserves_inter_solid_cvd_audit(tmp_path: Path):
    """IsoProjection tags auto-derived walls as shading while keeping explicit wall & top faces strictly CVD-audited."""
    c_auto = Canvas(90.0, 60.0)
    iso = IsoProjection(origin=(45.0, 40.0), scale=4.0)
    # Auto-derived side walls (no explicit left_fill/right_fill/side_fill) get automatic color_role="shading"
    iso.iso_box(c_auto, -3.0, -2.0, 0.0, 3.0, 2.5, 1.5, fill="#0072B2", stroke="#192E43")
    hex_fp = [(2.0 + 1.1 * math.cos(i * math.pi / 3), 1.1 * math.sin(i * math.pi / 3)) for i in range(6)]
    iso.iso_prism(c_auto, hex_fp, 0.0, 1.4, fill="#D55E00", stroke="#192E43")
    iso.iso_cylinder(c_auto, 0.0, 2.5, 0.0, 0.8, 1.2, fill="#009E73", stroke="#192E43")
    svg_auto = tmp_path / "iso_auto_walls.svg"
    save_auto = c_auto.save(svg_auto, check_palette=True)
    assert save_auto["palette_audit"]["ok"], save_auto["palette_audit"]
    issues_auto, _ = _audit_external_svg(tmp_path, svg_auto)
    assert not issues_auto, issues_auto

    # Verify XML has data-color-role="shading" on auto-derived side walls and NOT on top faces
    tree = ET.parse(svg_auto).getroot()
    polys = [el for el in tree.iter() if el.tag.rsplit("}", 1)[-1] == "polygon"]
    shaded_polys = [p for p in polys if p.get("data-color-role") == "shading"]
    untagged_polys = [p for p in polys if p.get("data-color-role") is None]
    assert len(shaded_polys) >= 5
    assert len(untagged_polys) == 3  # 1 top face per solid (box, prism, cylinder)

    # Explicit caller-chosen distinct wall colors WITHOUT color_role MUST remain untagged and CVD-audited!
    c_explicit = Canvas(90.0, 60.0)
    iso_exp = IsoProjection(origin=(45.0, 40.0), scale=4.0)
    iso_exp.iso_box(
        c_explicit, -2.5, -1.5, 0.0, 2.5, 2.0, 1.5,
        fill="#0072B2", left_fill="#CC3333", right_fill="#339933", stroke="#192E43",
    )
    svg_exp = tmp_path / "iso_explicit_cvd_walls.svg"
    c_explicit.save(svg_exp)
    exp_polys = [el for el in ET.parse(svg_exp).getroot().iter() if el.tag.rsplit("}", 1)[-1] == "polygon"]
    assert all(p.get("data-color-role") is None for p in exp_polys)
    issues_exp, _ = _audit_external_svg(tmp_path, svg_exp)
    assert any(i["code"].startswith("CVD_") and i["severity"] == "error" for i in issues_exp), issues_exp

    # Explicit walls on iso_prism / iso_cylinder also stay untagged when color_role is omitted
    c_exp2 = Canvas(90.0, 60.0)
    iso_exp2 = IsoProjection(origin=(45.0, 40.0), scale=4.0)
    iso_exp2.iso_prism(
        c_exp2, hex_fp, 0.0, 1.4,
        fill="#0072B2", left_fill="#CC3333", right_fill="#339933", stroke="#192E43",
    )
    iso_exp2.iso_cylinder(
        c_exp2, 0.0, 2.5, 0.0, 0.8, 1.2,
        fill="#0072B2", side_fill="#339933", stroke="#192E43",
    )
    svg_exp2 = tmp_path / "iso_explicit_prism_cyl.svg"
    c_exp2.save(svg_exp2)
    exp2_polys = [el for el in ET.parse(svg_exp2).getroot().iter() if el.tag.rsplit("}", 1)[-1] == "polygon"]
    assert all(p.get("data-color-role") is None for p in exp2_polys)

    # Explicit caller-chosen wall colors WITH explicit color_role="shading" ARE tagged and excluded cleanly
    c_optin = Canvas(90.0, 60.0)
    iso_optin = IsoProjection(origin=(45.0, 40.0), scale=4.0)
    iso_optin.iso_box(
        c_optin, -2.5, -1.5, 0.0, 2.5, 2.0, 1.5,
        fill="#0072B2", left_fill="#00649D", right_fill="#005282", stroke="#192E43",
        color_role="shading",
    )
    iso_optin.iso_cylinder(
        c_optin, 2.0, 0.0, 0.0, 0.8, 1.2,
        fill="#009E73", side_fill="#007E5C", stroke="#192E43",
        color_role="shading",
    )
    svg_optin = tmp_path / "iso_explicit_optin.svg"
    c_optin.save(svg_optin)
    optin_polys = [el for el in ET.parse(svg_optin).getroot().iter() if el.tag.rsplit("}", 1)[-1] == "polygon"]
    assert all(p.get("data-color-role") == "shading" for p in optin_polys)
    issues_optin, _ = _audit_external_svg(tmp_path, svg_optin)
    assert not issues_optin, issues_optin

    # Inter-solid red/green collision on top faces MUST still trigger hard CVD error
    c_bad = Canvas(70.0, 50.0)
    iso_bad = IsoProjection(origin=(35.0, 32.0), scale=3.5)
    iso_bad.iso_box(c_bad, -2.5, -1.0, 0.0, 2.0, 2.0, 1.5, fill="#D62728", stroke="#192E43")
    iso_bad.iso_box(c_bad, 0.5, -1.0, 0.0, 2.0, 2.0, 1.5, fill="#2CA02C", stroke="#192E43")
    svg_bad = tmp_path / "iso_bad_cvd.svg"
    c_bad.save(svg_bad)
    issues_bad, _ = _audit_external_svg(tmp_path, svg_bad)
    assert any(i["code"].startswith("CVD_") and i["severity"] == "error" for i in issues_bad), issues_bad


def test_canvas_add_deduplicates_color_role_attribute_keys():
    """Canvas.add() pops both 'data-color-role' and 'data_color_role' before setting canonical 'data-color-role'."""
    c = Canvas(40.0, 30.0)
    el1 = c.add(
        "rect",
        x=1,
        y=1,
        width=10,
        height=10,
        fill="#EAF7F2",
        color_role="zone_tint",
        data_color_role="shading",
        **{"data-color-role": "shading"},
    )
    assert el1.get("data-color-role") == "zone_tint"
    assert "data_color_role" not in el1.attrib
    assert list(el1.attrib.keys()).count("data-color-role") == 1

    el2 = c.add("rect", x=12, y=1, width=10, height=10, fill="#475569", **{"data-color-role": "shading"})
    assert el2.get("data-color-role") == "shading"
    assert "data_color_role" not in el2.attrib
    # Verify neither decorative role color leaked into categorical recorded colors
    assert "#EAF7F2" not in c._recorded_colors
    assert "#475569" not in c._recorded_colors


def test_draw2d_invalid_color_role_raises():
    c = Canvas(40.0, 30.0)
    with pytest.raises(ValueError, match="color_role"):
        c.rect(0, 0, 10, 10, fill="#0072B2", color_role="background")
    with pytest.raises(ValueError, match="color_role"):
        with c.layer(color_role="invalid_role"):
            pass


# ---------------------------------------------------------------------------
# 4. draw2d DX papercuts: Canvas.save() "anchors" key & docstrings
# ---------------------------------------------------------------------------


def test_canvas_save_returns_anchors_key_and_dx_docstrings(tmp_path: Path):
    c = Canvas(60.0, 40.0)
    c.rect(5.0, 5.0, 50.0, 30.0, fill="#0072B2", stroke="#192E43")
    c.mark_anchor("center", 30.0, 20.0)

    # Explicit anchors_path -> returns "anchors" key with written anchors map
    svg_p = tmp_path / "panel.svg"
    anc_p = tmp_path / "custom.anchors.json"
    res = c.save(svg_p, anchors_path=anc_p)
    assert "anchors" in res
    assert res["anchors_path"] == str(anc_p)
    assert res["anchors"] == {"center": {"uv": [0.5, 0.5], "visibility": "visible"}}

    # Explicit anchors_path even with zero anchors -> still includes "anchors" key ({})
    c_empty = Canvas(40.0, 30.0)
    c_empty.rect(2.0, 2.0, 36.0, 26.0, fill="#0072B2")
    res_empty_explicit = c_empty.save(tmp_path / "empty_a.svg", anchors_path=tmp_path / "empty_a.anchors.json")
    assert "anchors" in res_empty_explicit
    assert res_empty_explicit["anchors"] == {}

    # No anchors and no anchors_path -> sidecar not written, "anchors" omitted
    res_no_anc = c_empty.save(tmp_path / "empty_b.svg")
    assert res_no_anc["anchors_path"] is None
    assert "anchors" not in res_no_anc

    # Docstring clarity for shade_hex and clip_rect
    assert "multiplicative" in (shade_hex.__doc__ or "").lower()
    assert ">= 0" in (shade_hex.__doc__ or "")
    assert "url(#" in (Canvas.clip_rect.__doc__ or "")
    clip_val = c.clip_rect(0.0, 0.0, 30.0, 20.0)
    assert clip_val.startswith("url(#") and clip_val.endswith(")")
