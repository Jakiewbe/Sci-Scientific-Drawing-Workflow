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
from sci_fig.validation.color_audit import audit_color_semantics, wcag_contrast_ratio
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

    # Case E: pale #E7E7E7 body + equal pixels of #FF8C00 (2.33:1), #00B900 (2.64:1), #00A0FF (2.81:1)
    # Per-channel RGB median would synthesize #00A000 (3.5:1), but every actual pixel is <3.0:1 -> MUST trigger LOW_CONTRAST!
    im_synth = Image.new("RGB", (w, h), "#FFFFFF")
    d_synth = ImageDraw.Draw(im_synth)
    d_synth.rectangle((180, 150, 1960, 1020), fill="#E7E7E7")
    d_synth.rectangle((260, 260, 560, 560), fill="#FF8C00")
    d_synth.rectangle((660, 260, 960, 560), fill="#00B900")
    d_synth.rectangle((1060, 260, 1360, 560), fill="#00A0FF")
    rep_synth = review_external_figure(_save_300dpi_rgb(tmp_path / "pale_tri_bright.png", im_synth), journal="nature_double")
    assert "LOW_CONTRAST" in {f["code"] for f in rep_synth["findings"]}, rep_synth
    assert rep_synth["metrics"]["foreground_ink_contrast"] < 3.0

    # Case F: white bg + 3 colors all with real WCAG < 1.5 (#FFD800, #00EEFF, #00F500)
    # whose per-channel RGB median (#00EE00) would synthesize WCAG >= 1.5 -> MUST trigger LOW_CONTRAST!
    tri_low = ("#FFD800", "#00EEFF", "#00F500")
    assert all(wcag_contrast_ratio(c, "#FFFFFF") < 1.5 for c in tri_low)
    assert wcag_contrast_ratio("#00EE00", "#FFFFFF") >= 1.5
    im_tri_low = Image.new("RGB", (w, h), "#FFFFFF")
    d_tri_low = ImageDraw.Draw(im_tri_low)
    d_tri_low.rectangle((180, 200, 680, 900), fill=tri_low[0])
    d_tri_low.rectangle((820, 200, 1320, 900), fill=tri_low[1])
    d_tri_low.rectangle((1460, 200, 1960, 900), fill=tri_low[2])
    rep_tri_low = review_external_figure(
        _save_300dpi_rgb(tmp_path / "tri_low_rgb_median_trap.png", im_tri_low), journal="nature_double"
    )
    assert "LOW_CONTRAST" in {f["code"] for f in rep_tri_low["findings"]}, rep_tri_low
    assert rep_tri_low["metrics"]["foreground_background_contrast"] < 1.5

    # Case G: pastel bg + 0.45% black dots + 0.25% pale-gray patch (borrowing pale pixels cannot clear 0.5%!)
    # Actual px_contrast >= 3.0 fraction is 0.45% < 0.5% -> MUST STILL trigger LOW_CONTRAST!
    im_045 = Image.new("RGB", (w, h), "#FFFFFF")
    d_045 = ImageDraw.Draw(im_045)
    d_045.rectangle((180, 150, 1960, 1020), fill="#EAF7F2")
    d_045.rectangle((260, 240, 367, 347), fill="#000000")  # 108*108 = 11664 / 2592000 = 0.45%
    d_045.rectangle((460, 240, 539, 319), fill="#D8D8D8")  # 80*80 = 6400 / 2592000 = 0.25% (< 1.5 contrast)
    rep_045 = review_external_figure(
        _save_300dpi_rgb(tmp_path / "pastel_045pct_dots.png", im_045), journal="nature_double"
    )
    assert "LOW_CONTRAST" in {f["code"] for f in rep_045["findings"]}, rep_045

    # Case H: pastel bg + >= 1.5% crisp #192E43 ink -> PASS without LOW_CONTRAST
    im_18pct = Image.new("RGB", (2200, 1200), "#FFFFFF")
    d_18pct = ImageDraw.Draw(im_18pct)
    d_18pct.rectangle((180, 150, 2000, 1020), fill="#EAF7F2")
    d_18pct.rectangle((300, 280, 520, 495), fill="#192E43")  # ~1.81% of frame
    rep_18pct = review_external_figure(
        _save_300dpi_rgb(tmp_path / "pastel_18pct_ink.png", im_18pct), journal="nature_double"
    )
    assert "LOW_CONTRAST" not in {f["code"] for f in rep_18pct["findings"]}, rep_18pct
    assert rep_18pct["status"] == "PASS", rep_18pct
    assert rep_18pct["metrics"]["foreground_ink_contrast"] >= 3.0


# ---------------------------------------------------------------------------
# 2. EXTERNAL_SVG_OUTLINED_TEXT vs text-free draw2d curved <path>s
# ---------------------------------------------------------------------------


def test_draw2d_120_curved_stroke_only_paths_classify_as_no_text(tmp_path: Path):
    """Text-free draw2d SVGs with 120 curved fill='none' <path> tails (hex or rgba stroke) classify as no_text."""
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
    assert "data-scidrawing-" not in raw

    insp = inspect_and_sanitize_external_svg(svg_path, "tails")
    assert not insp.outlined_text_detected
    assert insp.text_mode == "no_text"

    # Also verify 120 curved fill="none" paths with CSS rgba(0,0,0,0.5) stroke classify as no_text
    c_rgba = Canvas(120.0, 60.0, title="Bilayer tails rgba")
    for i in range(120):
        x = 4.0 + (i % 60) * 1.85
        y0 = 18.0 if i < 60 else 42.0
        dy = 10.0 if i < 60 else -10.0
        d = f"M {x:.2f} {y0:.2f} Q {x + 0.6:.2f} {y0 + dy * 0.5:.2f} {x:.2f} {y0 + dy:.2f}"
        c_rgba.path(d, fill="none", stroke="rgba(0,0,0,0.5)", stroke_width=0.22)

    svg_rgba = tmp_path / "bilayer_tails_rgba.svg"
    c_rgba.save(svg_rgba)
    insp_rgba = inspect_and_sanitize_external_svg(svg_rgba, "tails_rgba")
    assert not insp_rgba.outlined_text_detected
    assert insp_rgba.text_mode == "no_text"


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


def test_filled_outlined_glyph_paths_are_always_caught(tmp_path: Path):
    """24 filled <path> glyphs (bare, with colored bg rects, stroked, or <use>-expanded) MUST trigger outlined_paths."""
    glyph_paths = [
        f'<path d="M {4 + i * 3.5:.1f} 12 L {6 + i * 3.5:.1f} 12 L {5 + i * 3.5:.1f} 16 Z" fill="#111111"/>'
        for i in range(24)
    ]

    # 1. Bare 24 filled glyph paths
    svg_bare = tmp_path / "outlined_bare.svg"
    svg_bare.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 30">{"".join(glyph_paths)}</svg>',
        encoding="utf-8",
    )
    insp_bare = inspect_and_sanitize_external_svg(svg_bare, "bare")
    assert insp_bare.outlined_text_detected
    assert insp_bare.text_mode == "outlined_paths"

    # 2. Filled glyph paths over colored background rects AND with visible/invisible strokes
    svg_bg_stroked = tmp_path / "outlined_bg_stroked.svg"
    svg_bg_stroked.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 30">'
        '<rect x="0" y="0" width="100" height="30" fill="#EAF7F2" data-color-role="zone_tint"/>'
        + "".join(
            p.replace('fill="#111111"/>', 'fill="#111111" stroke="rgba(0,0,0,0.5)" stroke-width="0.3"/>')
            for p in glyph_paths
        )
        + "</svg>",
        encoding="utf-8",
    )
    insp_bg = inspect_and_sanitize_external_svg(svg_bg_stroked, "bg")
    assert insp_bg.outlined_text_detected
    assert insp_bg.text_mode == "outlined_paths"

    # 3. Matplotlib <use>-expanded filled glyph paths (>= 20)
    uses = "".join(f'<use href="#g_glyph" x="{4 + i * 3.5:.1f}" y="12"/>' for i in range(24))
    svg_use = tmp_path / "outlined_use.svg"
    svg_use.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 30">'
        '<defs><path id="g_glyph" d="M 0 0 L 2 0 L 1 4 Z"/></defs>'
        f'<g fill="#111111">{uses}</g>'
        "</svg>",
        encoding="utf-8",
    )
    insp_use = inspect_and_sanitize_external_svg(svg_use, "use")
    assert insp_use.outlined_text_detected
    assert insp_use.text_mode == "outlined_paths"

    # 4. Real Matplotlib/Illustrator glyph IDs always trigger outlined_paths
    svg_id = tmp_path / "outlined_glyph_id.svg"
    svg_id.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 30">'
        '<path id="DejaVuSans-41" d="M 4 10 L 6 14 L 2 14 Z" fill="#000"/>'
        "</svg>",
        encoding="utf-8",
    )
    insp_id = inspect_and_sanitize_external_svg(svg_id, "gid")
    assert insp_id.outlined_text_detected
    assert insp_id.text_mode == "outlined_paths"

    # 5. 20 short filled glyph <path>s rendered inside a referenced <pattern> MUST trigger outlined_paths
    pat_glyphs = "".join(
        f'<path d="M {2 + i * 4} 5 L {4 + i * 4} 5 L {3 + i * 4} 9 Z" fill="#111111"/>'
        for i in range(20)
    )
    svg_pat = tmp_path / "outlined_in_pattern.svg"
    svg_pat.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 30">'
        f'<defs><pattern id="p_glyphs" width="100" height="30" patternUnits="userSpaceOnUse">{pat_glyphs}</pattern></defs>'
        '<rect x="0" y="0" width="100" height="30" fill="url(#p_glyphs)"/>'
        "</svg>",
        encoding="utf-8",
    )
    insp_pat = inspect_and_sanitize_external_svg(svg_pat, "pat")
    assert insp_pat.outlined_text_detected
    assert insp_pat.text_mode == "outlined_paths"

    # 6. Deduplicated decorative defs: 20 lines (with fill="none") reusing 1 <marker> triangle -> no_text (counted once!)
    lines_with_marker = "".join(
        f'<line x1="5" y1="{2 + i * 2}" x2="90" y2="{2 + i * 2}" fill="none" stroke="#192E43" stroke-width="0.4" marker-end="url(#arr)"/>'
        for i in range(20)
    )
    svg_marker_reuse = tmp_path / "marker_reused_20.svg"
    svg_marker_reuse.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50">'
        '<defs><marker id="arr" markerWidth="6" markerHeight="6" refX="3" refY="3">'
        '<path d="M 0 0 L 6 3 L 0 6 Z" fill="#192E43"/>'
        "</marker></defs>"
        f"{lines_with_marker}"
        "</svg>",
        encoding="utf-8",
    )
    insp_m20 = inspect_and_sanitize_external_svg(svg_marker_reuse, "m20")
    assert not insp_m20.outlined_text_detected
    assert insp_m20.text_mode == "no_text"

    # 7. Deduplicated decorative defs: 20 rects reusing 1 single-path <pattern> -> no_text (counted once!)
    rects_with_pat = "".join(
        f'<rect x="{2 + (i % 5) * 18}" y="{2 + (i // 5) * 10}" width="14" height="8" fill="url(#hatch_1)"/>'
        for i in range(20)
    )
    svg_pat_reuse = tmp_path / "pattern_reused_20.svg"
    svg_pat_reuse.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50">'
        '<defs><pattern id="hatch_1" width="4" height="4" patternUnits="userSpaceOnUse">'
        '<path d="M 0 0 L 4 0 L 2 4 Z" fill="#0072B2"/>'
        "</pattern></defs>"
        f"{rects_with_pat}"
        "</svg>",
        encoding="utf-8",
    )
    insp_p20 = inspect_and_sanitize_external_svg(svg_pat_reuse, "p20")
    assert not insp_p20.outlined_text_detected
    assert insp_p20.text_mode == "no_text"

    # 8. 20 <use> instances of a filled 6-vertex L-shape <polygon> glyph MUST trigger outlined_paths
    poly_uses = "".join(f'<use href="#poly_glyph" x="{2 + i * 4.5:.1f}" y="10"/>' for i in range(20))
    svg_use_poly = tmp_path / "outlined_use_polygon.svg"
    svg_use_poly.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 30">'
        '<defs><polygon id="poly_glyph" points="0,0 1,0 1,3 3,3 3,4 0,4"/></defs>'
        f'<g fill="#111111">{poly_uses}</g>'
        "</svg>",
        encoding="utf-8",
    )
    insp_use_poly = inspect_and_sanitize_external_svg(svg_use_poly, "use_poly")
    assert insp_use_poly.outlined_text_detected
    assert insp_use_poly.text_mode == "outlined_paths"

    # 8b. 5x4 grid (20 <use> instances of a 4-vertex square <polygon>) -> simple shape, MUST stay no_text!
    grid_uses = "".join(
        f'<use href="#sq_tile" x="{4 + (i % 5) * 18}" y="{4 + (i // 5) * 10}"/>'
        for i in range(20)
    )
    svg_grid_poly = tmp_path / "grid_use_squares_20.svg"
    svg_grid_poly.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50">'
        '<defs><polygon id="sq_tile" points="0,0 4,0 4,4 0,4"/></defs>'
        f'<g fill="#0072B2">{grid_uses}</g>'
        "</svg>",
        encoding="utf-8",
    )
    insp_grid_poly = inspect_and_sanitize_external_svg(svg_grid_poly, "grid_poly")
    assert not insp_grid_poly.outlined_text_detected
    assert insp_grid_poly.text_mode == "no_text"

    # 9. <marker> containing 20 short <path> glyphs inheriting fill from <svg>/<g> ancestor
    # referenced by <line fill="none" marker-end="url(#m)"/> MUST trigger outlined_paths!
    marker_glyphs = "".join(
        f'<path d="M {1 + i * 4} 2 L {3 + i * 4} 2 L {2 + i * 4} 6 Z"/>'
        for i in range(20)
    )
    svg_marker_inh = tmp_path / "marker_inherited_fill_20.svg"
    svg_marker_inh.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40" fill="#192E43">'
        '<defs><g fill="#0072B2"><marker id="m_glyphs" markerWidth="100" markerHeight="20" refX="0" refY="10">'
        f"{marker_glyphs}"
        "</marker></g></defs>"
        '<line x1="5" y1="20" x2="95" y2="20" fill="none" stroke="#192E43" stroke-width="0.5" marker-end="url(#m_glyphs)"/>'
        "</svg>",
        encoding="utf-8",
    )
    insp_m_inh = inspect_and_sanitize_external_svg(svg_marker_inh, "m_inh")
    assert insp_m_inh.outlined_text_detected
    assert insp_m_inh.text_mode == "outlined_paths"

    # 10. 1 <marker> containing 20 distinct <use> instances of a 6-vertex filled L-shape <polygon>
    # referenced by <line fill="none" marker-end="url(#m)"/> MUST trigger outlined_paths!
    marker_poly_uses = "".join(
        f'<use href="#l_glyph" x="{1 + i * 4}" y="2"/>'
        for i in range(20)
    )
    svg_marker_use_poly = tmp_path / "marker_use_l_glyphs_20.svg"
    svg_marker_use_poly.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40" fill="#192E43">'
        '<defs>'
        '<polygon id="l_glyph" points="0,0 1,0 1,3 3,3 3,4 0,4"/>'
        f'<marker id="m_use_poly" markerWidth="100" markerHeight="20" refX="0" refY="10">{marker_poly_uses}</marker>'
        "</defs>"
        '<line x1="5" y1="20" x2="95" y2="20" fill="none" stroke="#192E43" stroke-width="0.5" marker-end="url(#m_use_poly)"/>'
        "</svg>",
        encoding="utf-8",
    )
    insp_m_use_poly = inspect_and_sanitize_external_svg(svg_marker_use_poly, "m_use_poly")
    assert insp_m_use_poly.outlined_text_detected
    assert insp_m_use_poly.text_mode == "outlined_paths"

    # 11. 20 <line>s reusing 1 <marker> containing 1 <use> of a triangle <path> -> STILL no_text (deduped)!
    lines_with_use_marker = "".join(
        f'<line x1="5" y1="{2 + i * 2}" x2="90" y2="{2 + i * 2}" fill="none" stroke="#192E43" stroke-width="0.4" marker-end="url(#arr_use)"/>'
        for i in range(20)
    )
    svg_marker_use_reuse = tmp_path / "marker_use_reused_20.svg"
    svg_marker_use_reuse.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50">'
        '<defs>'
        '<path id="tri_head" d="M 0 0 L 6 3 L 0 6 Z" fill="#192E43"/>'
        '<marker id="arr_use" markerWidth="6" markerHeight="6" refX="3" refY="3"><use href="#tri_head"/></marker>'
        "</defs>"
        f"{lines_with_use_marker}"
        "</svg>",
        encoding="utf-8",
    )
    insp_m_use_reuse = inspect_and_sanitize_external_svg(svg_marker_use_reuse, "m_use_reuse")
    assert not insp_m_use_reuse.outlined_text_detected
    assert insp_m_use_reuse.text_mode == "no_text"

    # 12. <marker> containing 20 <use> of a square with consecutive duplicate vertex ("0,0 4,0 4,4 4,4 0,4")
    # deduplicates to 4 vertices (< 5) -> MUST stay no_text!
    dup_sq_uses = "".join(f'<use href="#dup_sq" x="{1 + i * 4}" y="2"/>' for i in range(20))
    svg_dup_sq = tmp_path / "marker_use_dup_square_20.svg"
    svg_dup_sq.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 40" fill="#0072B2">'
        '<defs>'
        '<polygon id="dup_sq" points="0,0 4,0 4,4 4,4 0,4"/>'
        f'<marker id="m_dup_sq" markerWidth="100" markerHeight="20" refX="0" refY="10">{dup_sq_uses}</marker>'
        "</defs>"
        '<line x1="5" y1="20" x2="95" y2="20" fill="none" stroke="#192E43" stroke-width="0.5" marker-end="url(#m_dup_sq)"/>'
        "</svg>",
        encoding="utf-8",
    )
    insp_dup_sq = inspect_and_sanitize_external_svg(svg_dup_sq, "dup_sq")
    assert not insp_dup_sq.outlined_text_detected
    assert insp_dup_sq.text_mode == "no_text"

    # 13. Scale-invariant vertex count: 6-vertex L-shape scaled by 1e-10 with transform="scale(1e10)"
    # reused 20x via <use> MUST STILL count 6 vertices -> outlined_paths!
    tiny_uses = "".join(f'<use href="#tiny_l" x="{2 + i * 4.5:.1f}" y="10"/>' for i in range(20))
    svg_tiny_l = tmp_path / "outlined_use_tiny_l_20.svg"
    svg_tiny_l.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 30">'
        '<defs><polygon id="tiny_l" points="0,0 1e-10,0 1e-10,3e-10 3e-10,3e-10 3e-10,4e-10 0,4e-10" transform="scale(1e10)"/></defs>'
        f'<g fill="#111111">{tiny_uses}</g>'
        "</svg>",
        encoding="utf-8",
    )
    insp_tiny_l = inspect_and_sanitize_external_svg(svg_tiny_l, "tiny_l")
    assert insp_tiny_l.outlined_text_detected
    assert insp_tiny_l.text_mode == "outlined_paths"

    # 14. Fixed-point spike simplification: square with 180-deg collinear spike ("0,0 4,0 5,0 4,0 4,4 0,4")
    # reused 20x via <use> simplifies to 4 vertices (< 5) -> MUST stay no_text!
    spike_uses = "".join(f'<use href="#spike_sq" x="{4 + (i % 5) * 18}" y="{4 + (i // 5) * 10}"/>' for i in range(20))
    svg_spike_sq = tmp_path / "grid_use_spike_squares_20.svg"
    svg_spike_sq.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50">'
        '<defs><polygon id="spike_sq" points="0,0 4,0 5,0 4,0 4,4 0,4"/></defs>'
        f'<g fill="#0072B2">{spike_uses}</g>'
        "</svg>",
        encoding="utf-8",
    )
    insp_spike_sq = inspect_and_sanitize_external_svg(svg_spike_sq, "spike_sq")
    assert not insp_spike_sq.outlined_text_detected
    assert insp_spike_sq.text_mode == "no_text"

    # 15. Anisotropic scaling invariance: 6-vertex L-shape with x*1e10, y*1 and transform="scale(1e-10 1)"
    # reused 20x via <use> MUST STILL count 6 vertices -> outlined_paths!
    aniso_uses = "".join(f'<use href="#aniso_l" x="{2 + i * 4.5:.1f}" y="10"/>' for i in range(20))
    svg_aniso_l = tmp_path / "outlined_use_aniso_l_20.svg"
    svg_aniso_l.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 30">'
        '<defs><polygon id="aniso_l" points="0,0 1e10,0 1e10,3 3e10,3 3e10,4 0,4" transform="scale(1e-10 1)"/></defs>'
        f'<g fill="#111111">{aniso_uses}</g>'
        "</svg>",
        encoding="utf-8",
    )
    insp_aniso_l = inspect_and_sanitize_external_svg(svg_aniso_l, "aniso_l")
    assert insp_aniso_l.outlined_text_detected
    assert insp_aniso_l.text_mode == "outlined_paths"

    # 16. Shear invariance: sheared 6-vertex L-shape (x' = x + 1e6*y, y' = y) with inverse shear matrix
    # reused 20x via <use> MUST STILL count 6 vertices -> outlined_paths!
    shear_uses = "".join(f'<use href="#shear_l" x="{2 + i * 4.5:.1f}" y="10"/>' for i in range(20))
    svg_shear_l = tmp_path / "outlined_use_shear_l_20.svg"
    svg_shear_l.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 30">'
        '<defs><polygon id="shear_l" points="0,0 1,0 3000001,3 3000003,3 4000003,4 4000000,4" transform="matrix(1 0 -1e6 1 0 0)"/></defs>'
        f'<g fill="#111111">{shear_uses}</g>'
        "</svg>",
        encoding="utf-8",
    )
    insp_shear_l = inspect_and_sanitize_external_svg(svg_shear_l, "shear_l")
    assert insp_shear_l.outlined_text_detected
    assert insp_shear_l.text_mode == "outlined_paths"

    # 17. Perpendicular zero-area spike on square ("0,0 4,0 4,-2 4,0 4,4 0,4") reused 20x via <use> -> 4 vertices -> no_text!
    perp_uses = "".join(f'<use href="#perp_sq" x="{4 + (i % 5) * 18}" y="{4 + (i // 5) * 10}"/>' for i in range(20))
    svg_perp_sq = tmp_path / "grid_use_perp_spike_squares_20.svg"
    svg_perp_sq.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50">'
        '<defs><polygon id="perp_sq" points="0,0 4,0 4,-2 4,0 4,4 0,4"/></defs>'
        f'<g fill="#0072B2">{perp_uses}</g>'
        "</svg>",
        encoding="utf-8",
    )
    insp_perp_sq = inspect_and_sanitize_external_svg(svg_perp_sq, "perp_sq")
    assert not insp_perp_sq.outlined_text_detected
    assert insp_perp_sq.text_mode == "no_text"

    # 18. Exact rational collinear point under large integer shear -> 4 vertices -> MUST stay no_text!
    col_shear_uses = "".join(f'<use href="#col_shear_sq" x="{4 + (i % 5) * 18}" y="{4 + (i // 5) * 10}"/>' for i in range(20))
    svg_col_shear = tmp_path / "grid_use_collinear_shear_20.svg"
    svg_col_shear.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50">'
        '<defs><polygon id="col_shear_sq" points="0,0 4,4 1204,1208 1200,1204 900,903" transform="matrix(301 -1 -300 1 0 0)"/></defs>'
        f'<g fill="#0072B2">{col_shear_uses}</g>'
        "</svg>",
        encoding="utf-8",
    )
    insp_col_shear = inspect_and_sanitize_external_svg(svg_col_shear, "col_shear")
    assert not insp_col_shear.outlined_text_detected
    assert insp_col_shear.text_mode == "no_text"

    # 19. Tiny real corner (tri_area=5e-13) preserved by exact rational arithmetic -> 5 vertices -> outlined_paths!
    tiny_corner_uses = "".join(f'<use href="#tiny_corner" x="{2 + i * 4.5:.1f}" y="10"/>' for i in range(20))
    svg_tiny_corner = tmp_path / "outlined_use_tiny_corner_20.svg"
    svg_tiny_corner.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 30">'
        '<defs><polygon id="tiny_corner" points="0,0 4,0 4,4 3.999999,4 3.999998,4.000001"/></defs>'
        f'<g fill="#111111">{tiny_corner_uses}</g>'
        "</svg>",
        encoding="utf-8",
    )
    insp_tiny_corner = inspect_and_sanitize_external_svg(svg_tiny_corner, "tiny_corner")
    assert insp_tiny_corner.outlined_text_detected
    assert insp_tiny_corner.text_mode == "outlined_paths"

    # 20. Extreme exponent DoS guard ("1e-9999999,0 4,0 4,4 0,4") completes immediately -> 4 vertices -> no_text!
    exp_uses = "".join(f'<use href="#exp_sq" x="{4 + (i % 5) * 18}" y="{4 + (i // 5) * 10}"/>' for i in range(20))
    svg_exp_sq = tmp_path / "grid_use_extreme_exp_20.svg"
    svg_exp_sq.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50">'
        '<defs><polygon id="exp_sq" points="1e-9999999,0 4,0 4,4 0,4"/></defs>'
        f'<g fill="#0072B2">{exp_uses}</g>'
        "</svg>",
        encoding="utf-8",
    )
    insp_exp_sq = inspect_and_sanitize_external_svg(svg_exp_sq, "exp_sq")
    assert not insp_exp_sq.outlined_text_detected
    assert insp_exp_sq.text_mode == "no_text"


def test_external_svg_sanitizer_enforces_strict_data_attribute_allowlist(tmp_path: Path):
    """Only strictly validated non-root data-color-role values are permitted; removed data-scidrawing-* are rejected."""
    bad_cases = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" data-color-role="zone_tint"><rect width="5" height="5" fill="#D62728"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><rect width="5" height="5" data-color-role="bypass"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" data-scidrawing-source="draw2d"><rect width="5" height="5"/></svg>',
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10" data-scidrawing-text-free="true"><rect width="5" height="5"/></svg>',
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

    # No anchors and no anchors_path -> sidecar not written, "anchors" still present as {}
    res_no_anc = c_empty.save(tmp_path / "empty_b.svg")
    assert res_no_anc["anchors_path"] is None
    assert "anchors" in res_no_anc and res_no_anc["anchors"] == {}

    # Docstring clarity for shade_hex and clip_rect
    assert "multiplicative" in (shade_hex.__doc__ or "").lower()
    assert ">= 0" in (shade_hex.__doc__ or "")
    assert "url(#" in (Canvas.clip_rect.__doc__ or "")
    clip_val = c.clip_rect(0.0, 0.0, 30.0, 20.0)
    assert clip_val.startswith("url(#") and clip_val.endswith(")")
