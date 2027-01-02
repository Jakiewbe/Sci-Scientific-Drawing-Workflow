"""Tests for SciDrawing integration with the bundled 253-journal SciFigureAtlas SSOT catalog."""
from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from sci_fig.cli import _journal_arg, main as cli_main
from sci_fig.compositor.auto_layout import resolve_declarative_free_canvas
from sci_fig.design.reference_analyzer import extract_layout_skeleton, write_layout_skeleton_yaml
from sci_fig.flow_specs import flow_to_ir, load_flow_spec, resolve_canvas_preset_mm
from sci_fig.mcp.server import McpServer
from sci_fig.pptx_bridge import _journal_dimensions, _resolve_canvas_mm
from sci_fig.validation.external_review import PRESETS, review_external_figure
from sci_fig.validation.publication_audit import (
    JOURNAL_PRESETS,
    audit_publication_compliance,
    canonicalize_journal_preset,
    is_valid_journal_preset,
    resolve_journal_preset,
    scifigure_catalog_summary,
)


def test_builtin_journal_presets_preserved_exactly() -> None:
    for key, expected in JOURNAL_PRESETS.items():
        assert resolve_journal_preset(key) == expected
        assert is_valid_journal_preset(key) is True
    assert "thesis_a4" in PRESETS and "slide_16x9" in PRESETS
    # Case canonicalization works consistently across CLI, PPTX bridge, and review
    assert canonicalize_journal_preset("THESIS_A4", allow_canvas=True) == "thesis_a4"
    assert _journal_dimensions("THESIS_A4")[0] == 150.0


def test_dynamic_253_journal_resolution_dimensions_and_ref_skeleton(tmp_path: Path) -> None:
    meta = scifigure_catalog_summary()
    assert meta["available"] is True
    assert meta["total_journals"] == 253
    assert meta["total_publishers"] == 12

    cell_s = resolve_journal_preset("cell_single")
    assert cell_s["max_width_mm"] == 85.0
    assert cell_s["min_dpi"] == 300
    assert cell_s["panel_tag_case"] == "upper_bold"

    jacs_d = resolve_journal_preset("JACS_double")
    assert jacs_d["max_width_mm"] == 177.8
    assert jacs_d["min_width_mm"] == 105.8
    assert jacs_d["journal_slug"] == "journal-of-the-american-chemical-society"

    sci_2 = resolve_journal_preset("science_2col")
    sci_3 = resolve_journal_preset("science_3col")
    assert sci_2["max_width_mm"] == 121.0 and sci_2["panel_tag_case"] == "upper_bold" and sci_2["panel_label_font_pt"] == 10.0
    assert sci_3["max_width_mm"] == 184.0

    am_s = resolve_journal_preset("AM_single")
    assert am_s["max_width_mm"] == 80.0
    assert _journal_dimensions("AM_single")[0] == 80.0

    # Ref-image layout skeleton uses exact journal width (85 mm for cell_single, <=84.6 mm for acs_single)
    # AND round-trips cleanly back into load_flow_spec(), flow_to_ir(), auto_layout, and pptx_bridge even WITHOUT explicit canvas:
    ref_png = tmp_path / "ref.png"
    img = Image.new("RGB", (600, 420), (255, 255, 255))
    for x in range(60, 260):
        for y in range(60, 360):
            img.putpixel((x, y), (30, 80, 140))
    img.save(ref_png)
    skel = extract_layout_skeleton(ref_png, canvas_preset="cell_single")
    assert skel["canvas_mm"]["width"] == 85.0
    yaml_path = write_layout_skeleton_yaml(skel, tmp_path / "cell_flow.yaml")
    loaded = load_flow_spec(yaml_path)
    assert loaded["canvas_preset"] == "cell_single"
    assert loaded["canvas"][0] == 85.0

    # Removing explicit `canvas:` still resolves exact (85.0, 66.3) across flow_to_ir, auto_layout, and pptx_bridge
    import copy as _copy

    no_canvas_flow = _copy.deepcopy(skel["flow_spec"])
    no_canvas_flow.pop("canvas", None)
    # Create placeholder assets referenced by the generated skeleton so flow_to_ir runs end-to-end
    for st in no_canvas_flow["steps"]:
        for cand_dict in (st, st.get("asset") if isinstance(st.get("asset"), dict) else {}, st.get("set") if isinstance(st.get("set"), dict) else {}):
            for k in ("image_file", "file", "image", "path"):
                v = cand_dict.get(k)
                if isinstance(v, str) and v.lower().endswith(".png"):
                    p_a = tmp_path / v
                    p_a.parent.mkdir(parents=True, exist_ok=True)
                    img.save(p_a)
        if isinstance(st.get("asset"), str) and st["asset"].lower().endswith(".png"):
            p_a = tmp_path / st["asset"]
            p_a.parent.mkdir(parents=True, exist_ok=True)
            img.save(p_a)
    assert _resolve_canvas_mm(no_canvas_flow) == resolve_canvas_preset_mm("cell_single")
    ir_no_canvas = flow_to_ir(no_canvas_flow, tmp_path / "nc.yaml", data_dir=tmp_path)
    assert ir_no_canvas["meta"]["canvas_mm"]["width"] == 85.0
    decl_flow = _copy.deepcopy(no_canvas_flow)
    decl_flow["steps"] = [{**{k: v for k, v in decl_flow["steps"][0].items() if k not in ("x", "y", "w", "h", "unit")}, "row": 0, "col": 0}]
    resolved_auto, _ = resolve_declarative_free_canvas(decl_flow, tmp_path / "nc.yaml", data_dir=tmp_path)
    assert resolved_auto["steps"][0]["x"] + resolved_auto["steps"][0]["w"] <= 85.0 + 1e-6

    # acs_single width (84.6 mm) NEVER rounds up above 84.6 mm in layout skeleton
    skel_acs = extract_layout_skeleton(ref_png, canvas_preset="acs_single")
    assert skel_acs["canvas_mm"]["width"] <= 84.6
    ir_acs = {"meta": {"canvas_mm": skel_acs["canvas_mm"], "dpi": 300}, "provenance": {"journal_ai_policy_notice": "ok"}, "geometry_nodes": [], "scene_groups": [], "layout": {"nodes": []}}
    iss_acs, _ = audit_publication_compliance(ir_acs, tmp_path, "acs_single")
    assert not any(i["code"] == "JOURNAL_WIDTH_EXCEEDED" for i in iss_acs)

    # Direct reference_analyzer and external_review reject raw control characters BEFORE stripping
    with pytest.raises(ValueError):
        extract_layout_skeleton(ref_png, canvas_preset="\tnature_double\n")
    rep_ctrl = review_external_figure(ref_png, journal="\tcell_single\n")
    assert rep_ctrl["status"] == "FAIL" and any(f["code"] == "INVALID_TARGET" for f in rep_ctrl["findings"])


def test_mcp_fail_closed_before_writes_and_unsafe_queries(tmp_path: Path) -> None:
    ref_png = tmp_path / "ref.png"
    Image.new("RGB", (300, 200), (250, 250, 250)).save(ref_png, dpi=(300, 300))
    srv = McpServer(tmp_path)

    for bad_j in (
        "../etc",
        "../jacs_double",
        "bogus_journal",
        "science_single_999mm",
        "elife_single_99.5mm",
        "\tcell_single\n",
        "nature\x80",
        "C:ell_single",
        "Frontiers",
    ):
        assert is_valid_journal_preset(bad_j) is False, f"Expected False for {bad_j!r}"
        pay, is_err = srv._call_tool_payload(
            "figure_init",
            {"out_path": "out_init", "ref_image": "ref.png", "journal": bad_j},
        )
        assert is_err is True and pay["ok"] is False and pay["error_code"] == "INVALID_ARGUMENTS"
        assert not (tmp_path / "out_init").exists()

        pay_r, is_err_r = srv._call_tool_payload(
            "review_external_figure",
            {"figure_file": "ref.png", "journal": bad_j},
        )
        assert is_err_r is True and pay_r["ok"] is False and pay_r["error_code"] == "INVALID_ARGUMENTS"

    # Real &, :, and IEEE/CVF journal names resolve cleanly
    for ok_j in (
        "Energy & Environmental Science",
        "ES&T",
        "Light: Science & Applications",
        "CVPR (IEEE/CVF Computer Vision and Pattern Recognition)",
    ):
        assert is_valid_journal_preset(ok_j) is True, f"Expected True for {ok_j!r}"

    # Canvas-only preset rejected on audit/critique_figure
    pay_c, is_err_c = srv._call_tool_payload(
        "critique_figure",
        {"out_dir": "out_init", "journal": "thesis_a4"},
    )
    assert is_err_c is True and pay_c["error_code"] == "INVALID_ARGUMENTS"

    # Valid dynamic journal works cleanly in figure_init(ref_image) with exact 85 mm width
    pay_ok, is_err_ok = srv._call_tool_payload(
        "figure_init",
        {"out_path": "cell_init", "ref_image": "ref.png", "journal": "cell_single"},
    )
    assert is_err_ok is False and pay_ok["ok"] is True
    assert pay_ok["canvas_mm"]["width"] == 85.0


def test_width_bounds_conditional_height_dpi_and_panel_label_audits(tmp_path: Path) -> None:
    # 1. eLife width_bound_mode="min" (100 mm minimum, NOT maximum)
    elife = resolve_journal_preset("elife_single")
    assert elife["min_width_mm"] == 100.0 and elife["max_width_mm"] is None
    ir_90 = {"meta": {"canvas_mm": {"width": 90.0, "height": 80.0}, "dpi": 300}, "provenance": {"journal_ai_policy_notice": "ok"}, "geometry_nodes": [], "scene_groups": [], "layout": {"nodes": []}}
    ir_120 = {"meta": {"canvas_mm": {"width": 120.0, "height": 80.0}, "dpi": 300}, "provenance": {"journal_ai_policy_notice": "ok"}, "geometry_nodes": [], "scene_groups": [], "layout": {"nodes": []}}
    iss_90, _ = audit_publication_compliance(ir_90, tmp_path, "elife_single")
    iss_120, _ = audit_publication_compliance(ir_120, tmp_path, "elife_single")
    assert any(i["code"] == "JOURNAL_WIDTH_BELOW_MIN" for i in iss_90)
    assert not any(i["code"] in ("JOURNAL_WIDTH_EXCEEDED", "JOURNAL_WIDTH_BELOW_MIN") for i in iss_120)

    # 2. ACS JACS double lower bound (105.8 mm)
    iss_jacs_90, _ = audit_publication_compliance(ir_90, tmp_path, "jacs_double")
    assert any(i["code"] == "JOURNAL_WIDTH_BELOW_MIN" for i in iss_jacs_90)

    # 3. Nature Materials conditional height advisory (210 mm > conservative 185 mm long-caption tier)
    ir_nm = {"meta": {"canvas_mm": {"width": 180.0, "height": 210.0}, "dpi": 300}, "provenance": {"journal_ai_policy_notice": "ok"}, "geometry_nodes": [], "scene_groups": [], "layout": {"nodes": []}}
    iss_nm, _ = audit_publication_compliance(ir_nm, tmp_path, "nature-materials_double")
    assert any(i["code"] == "JOURNAL_HEIGHT_CONDITIONAL" and i["severity"] == "warning" for i in iss_nm)
    assert not any(i["code"] == "JOURNAL_HEIGHT_EXCEEDED" for i in iss_nm)

    # 3b. SciDrawing 6.0 pt font redline (`REVIEW.md`): ALL 253 dynamic presets enforce min_font_pt >= 6.0
    from sci_fig.validation.scifigure_registry import load_catalog

    all_cat = load_catalog()
    assert len(all_cat["journals"]) == 253
    for j_entry in all_cat["journals"]:
        jp_j = resolve_journal_preset(j_entry["slug"])
        assert jp_j["min_font_pt"] >= 6.0, f"{j_entry['slug']} min_font_pt={jp_j['min_font_pt']} < 6.0"

    nm_preset = resolve_journal_preset("nature-materials_double")
    assert nm_preset["min_font_pt"] == 6.0 and nm_preset["official_font_min_pt"] == 5.0
    font_proj = tmp_path / "font55_proj"
    font_proj.mkdir()
    (font_proj / "figure_editable.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="180mm" height="100mm" viewBox="0 0 180 100">'
        '<g id="layer_panels"/><g id="layer_3d_or_2d_assets"/><g id="layer_badges"/>'
        '<g id="layer_labels"><text x="10" y="20" font-family="Arial" font-size="1.94">5.5pt text</text></g>'
        '</svg>',
        encoding="utf-8",
    )
    iss_f55, _ = audit_publication_compliance(
        {"meta": {"canvas_mm": {"width": 180.0, "height": 100.0}, "dpi": 300}, "provenance": {"journal_ai_policy_notice": "ok"}, "geometry_nodes": [], "scene_groups": [], "layout": {"nodes": []}},
        font_proj,
        "nature-materials_double",
    )
    assert any(i["code"] == "FONT_SIZE_BELOW_JOURNAL_FLOOR" and i["severity"] == "error" for i in iss_f55)

    # 4. External review enforces journal min_dpi (PNAS Nexus 350) & rec_dpi (Sensors MDPI 600)
    pnas_png = tmp_path / "pnas_low.png"
    # 2250 px at 178 mm = 321.1 PPI (< 350 required)
    Image.new("RGB", (2250, 1200), (245, 246, 243)).save(pnas_png, dpi=(350, 350))
    rep_pnas = review_external_figure(pnas_png, journal="pnas-nexus_double")
    assert any(f["code"] == "EFFECTIVE_PPI_BELOW_FLOOR" for f in rep_pnas["findings"])

    mdpi_png = tmp_path / "mdpi_343.png"
    # 2300 px at sensors-mdpi_double (170 mm) = 343.65 PPI (>= 300 hard floor, < 600 recommended)
    Image.new("RGB", (2300, 1200), (245, 246, 243)).save(mdpi_png, dpi=(300, 300))
    rep_mdpi = review_external_figure(mdpi_png, journal="sensors-mdpi_double")
    assert any(f["code"] == "EFFECTIVE_PPI_BELOW_RECOMMENDED" for f in rep_mdpi["findings"])
    assert not any(f["code"] == "EFFECTIVE_PPI_BELOW_FLOOR" for f in rep_mdpi["findings"])

    # 4b. High-DPI journal (PNAS Nexus >= 350 DPI): passes at 600 DPI, fails closed when staged export_manifest is 300 DPI
    ir_pnas = {"meta": {"canvas_mm": {"width": 178.0, "height": 110.0}, "dpi": 600}, "provenance": {"journal_ai_policy_notice": "ok"}, "geometry_nodes": [], "scene_groups": [], "layout": {"nodes": []}}
    iss_pnas, _ = audit_publication_compliance(ir_pnas, tmp_path, "pnas-nexus_double")
    assert not any(i["code"] in ("DPI_BELOW_JOURNAL_FLOOR", "EXPORT_DPI_BELOW_JOURNAL_MIN") for i in iss_pnas)

    stage_exp = tmp_path / "custom_stage_exports"
    stage_exp.mkdir()
    (stage_exp / "export_manifest.json").write_text('{"dpi": 300, "outputs": {}}', encoding="utf-8")
    iss_pnas_low_exp, met_pnas_low = audit_publication_compliance(
        ir_pnas, tmp_path, "pnas-nexus_double", export_dir=stage_exp
    )
    assert met_pnas_low["export_manifest_checked"] is True
    assert any(i["code"] == "EXPORT_DPI_BELOW_JOURNAL_MIN" and i["severity"] == "error" for i in iss_pnas_low_exp)

    # 4c. Explicit --target-width-mm 90 still triggers width lower-bound check on elife_single (min 100 mm)
    elife_svg = tmp_path / "elife_90.svg"
    elife_svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="120mm" height="80mm" viewBox="0 0 120 80">'
        '<text id="body" x="15" y="30" font-family="Arial" font-size="2.822">Sample</text>'
        '</svg>',
        encoding="utf-8",
    )
    rep_elife_override = review_external_figure(elife_svg, journal="elife_single", target_width_mm=90.0)
    assert any(f["code"] == "SVG_WIDTH_BELOW_MIN" for f in rep_elife_override["findings"])

    elife_png = tmp_path / "elife_90.png"
    Image.new("RGB", (1200, 800), (245, 246, 243)).save(elife_png, dpi=(300, 300))
    rep_elife_png = review_external_figure(elife_png, journal="elife_single", target_width_mm=90.0)
    assert any(f["code"] == "RASTER_WIDTH_BELOW_MIN" for f in rep_elife_png["findings"])

    # 5. External review catches Science Advances lowercase 9 pt panel label (requires uppercase 10 pt),
    # while allowing uppercase A on dual-case journals like JACS ("Bold lowercase (a, b, c) or (A, B, C)")
    sa_bad_svg = tmp_path / "sa_bad.svg"
    sa_bad_svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="90mm" height="60mm" viewBox="0 0 90 60">'
        '<text id="panel_a" x="5" y="10" font-family="Arial" font-size="3.175">a</text>'
        '<text id="body" x="15" y="30" font-family="Arial" font-size="2.822">Sample curve</text>'
        '</svg>',
        encoding="utf-8",
    )
    rep_sa_bad = review_external_figure(sa_bad_svg, journal="science-advances_single")
    codes_bad = {f["code"] for f in rep_sa_bad["findings"]}
    assert "PANEL_LABEL_CASE_MISMATCH" in codes_bad
    assert "PANEL_LABEL_FONT_TOO_SMALL" in codes_bad

    sa_ok_svg = tmp_path / "sa_ok.svg"
    sa_ok_svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="90mm" height="60mm" viewBox="0 0 90 60">'
        '<text id="panel_A" x="5" y="10" font-family="Arial" font-size="3.528">A</text>'
        '<text id="body" x="15" y="30" font-family="Arial" font-size="2.822">Sample curve</text>'
        '</svg>',
        encoding="utf-8",
    )
    rep_sa_ok = review_external_figure(sa_ok_svg, journal="science-advances_single")
    codes_ok = {f["code"] for f in rep_sa_ok["findings"]}
    assert "PANEL_LABEL_CASE_MISMATCH" not in codes_ok
    assert "PANEL_LABEL_FONT_TOO_SMALL" not in codes_ok

    jacs_upper_svg = tmp_path / "jacs_upper.svg"
    jacs_upper_svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="170mm" height="90mm" viewBox="0 0 170 90">'
        '<text id="panel_A" x="5" y="10" font-family="Arial" font-size="3.528">A</text>'
        '<text id="body" x="15" y="30" font-family="Arial" font-size="2.822">Sample curve</text>'
        '</svg>',
        encoding="utf-8",
    )
    rep_jacs_upper = review_external_figure(jacs_upper_svg, journal="jacs_double")
    assert "PANEL_LABEL_CASE_MISMATCH" not in {f["code"] for f in rep_jacs_upper["findings"]}

    # 6. Directory review fallback handles `{"meta": null}`, detects high-DPI figure_350dpi.png
    #    AND exports/figure_350dpi.tif with matching exports/export_manifest.json without false MISSING_DELIVERABLE
    import hashlib as _hl
    import json as _json

    null_meta_proj = tmp_path / "null_meta_proj"
    null_meta_proj.mkdir()
    (null_meta_proj / "figure_ir.json").write_text('{"meta": null}', encoding="utf-8")
    rep_null_meta = review_external_figure(null_meta_proj, journal="nature_double")
    assert rep_null_meta["status"] == "FAIL"  # Missing deliverables, NEVER uncaught AttributeError

    hi_proj = tmp_path / "hi_dpi_proj"
    hi_proj.mkdir()
    (hi_proj / "figure_ir.json").write_text('{"meta": {"dpi": 350}}', encoding="utf-8")
    svg_bytes = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="178mm" height="100mm" viewBox="0 0 178 100">'
        '<text id="body" x="15" y="30" font-family="Arial" font-size="2.822">Sample</text>'
        '</svg>'
    ).encode("utf-8")
    (hi_proj / "figure_editable.svg").write_bytes(svg_bytes)
    px_w, px_h = round(178 * 350 / 25.4), round(100 * 350 / 25.4)
    Image.new("RGB", (px_w, px_h), (245, 246, 243)).save(hi_proj / "figure_350dpi.png", dpi=(350, 350))
    exp_sub = hi_proj / "exports"
    exp_sub.mkdir()
    tif_path = exp_sub / "figure_350dpi.tif"
    Image.new("RGB", (px_w, px_h), (245, 246, 243)).save(tif_path, dpi=(350, 350))
    (exp_sub / "export_manifest.json").write_text(
        _json.dumps({
            "dpi": 350,
            "source_svg_sha256": _hl.sha256(svg_bytes).hexdigest(),
            "outputs": {"tiff": {"filename": "figure_350dpi.tif", "sha256": _hl.sha256(tif_path.read_bytes()).hexdigest()}},
        }),
        encoding="utf-8",
    )
    rep_dir = review_external_figure(hi_proj, journal="pnas-nexus_double")
    assert "png" in rep_dir["metrics"]["files"] and "tiff" in rep_dir["metrics"]["files"]
    dir_png_tif_findings = [
        f for f in rep_dir["findings"]
        if f.get("file") in ("figure_350dpi.png", "exports/figure_350dpi.tif") or "300dpi" in str(f.get("message", ""))
    ]
    assert not any(
        f["code"] in ("MISSING_DELIVERABLE", "DELIVERY_SIZE_MISMATCH", "EFFECTIVE_PPI_BELOW_FLOOR", "EXPORT_MISMATCH")
        for f in dir_png_tif_findings
    )

    # 7. MCP inspect_render prioritizes figure_{ir_dpi}dpi.png over stale leftover figure_300dpi.png
    #    AND resolves figure_ir.json strictly through sandbox.resolve_path()
    Image.new("RGB", (200, 120), (10, 10, 10)).save(hi_proj / "figure_300dpi.png", dpi=(300, 300))
    srv_inspect = McpServer(tmp_path)
    pay_insp, is_err_insp = srv_inspect._call_tool_payload("inspect_render", {"out_dir": "hi_dpi_proj"})
    assert is_err_insp is False and pay_insp["ok"] is True
    assert pay_insp["source_path"].endswith("figure_350dpi.png")

    # 8. deliver.py imports `re`, preserves verified root PNGs across export_dir=proj & non-strict flows,
    #    never overwrites root manifest DPI when only backfilling PDF, cleans stale exports PNGs,
    #    and preserves exact post-commit 5-format parity hashes.
    import sci_fig.deliver as deliver_mod

    assert hasattr(deliver_mod, "re")
    svg_sha = _hl.sha256(svg_bytes).hexdigest()
    pptx_bytes = b"PK\x03\x04dummy"
    pptx_sha = _hl.sha256(pptx_bytes).hexdigest()
    pdf_bytes = b"%PDF-1.4\n%%EOF\n"
    pdf_sha = _hl.sha256(pdf_bytes).hexdigest()
    png600_bytes = b"png600_verified"
    png600_sha = _hl.sha256(png600_bytes).hexdigest()

    def _make_base_proj(name: str, *, include_pdf: bool = True, png_name: str = "figure_600dpi.png", png_dpi: int = 600) -> Path:
        p = tmp_path / name
        p.mkdir()
        (p / "figure_editable.svg").write_bytes(svg_bytes)
        (p / "figure_editable.pptx").write_bytes(pptx_bytes)
        (p / png_name).write_bytes(png600_bytes)
        outs = {"png": {"filename": png_name, "sha256": png600_sha}}
        fmts = ["png"]
        if include_pdf:
            (p / "figure.pdf").write_bytes(pdf_bytes)
            outs["pdf"] = {"filename": "figure.pdf", "sha256": pdf_sha}
            fmts.append("pdf")
        (p / "export_manifest.json").write_text(
            _json.dumps({"dpi": png_dpi, "source_svg_sha256": svg_sha, "source_pptx_sha256": pptx_sha, "formats": fmts, "outputs": outs}),
            encoding="utf-8",
        )
        return p

    orig_export = deliver_mod.export_figure_project
    orig_verify = deliver_mod.verify_delivery_bundle
    try:
        def _fake_export(p_dir, *, formats, dpi, out_dir, **_kw):
            out_p = Path(out_dir)
            out_p.mkdir(parents=True, exist_ok=True)
            outs = {}
            for fmt in formats:
                if fmt == "tiff":
                    f = out_p / f"figure_{dpi}dpi.tif"
                    f.write_bytes(b"tif600")
                    outs["tiff"] = {"filename": f.name, "sha256": _hl.sha256(b"tif600").hexdigest()}
                elif fmt == "pdf":
                    f = out_p / "figure.pdf"
                    f.write_bytes(pdf_bytes)
                    outs["pdf"] = {"filename": f.name, "sha256": pdf_sha}
                elif fmt == "png":
                    f = out_p / f"figure_{dpi}dpi.png"
                    f.write_bytes(png600_bytes)
                    outs["png"] = {"filename": f.name, "sha256": png600_sha}
            (out_p / "export_manifest.json").write_text(
                _json.dumps({"dpi": dpi, "source_svg_sha256": svg_sha, "source_pptx_sha256": pptx_sha, "formats": list(formats), "outputs": outs}),
                encoding="utf-8",
            )
            return {}

        def _real_parity_verify(p_dir, *, export_dir, journal, dpi, **_kw):
            parity = deliver_mod._verify_five_format_parity(Path(p_dir), Path(export_dir), ignore_project_root_tiffs=True)
            return {
                "ok": True,
                "delivery_ready": bool(parity["ok"]),
                "version_hash": parity["version_hash"],
                "exported_files": dict(parity["paths"]),
                "reviewed_files": dict(parity["paths"]),
                "audit_status": "PASS",
                "review_status": "PASS",
                "svg_geometry_checked": False,
                "svg_geometry_status": "SKIPPED",
                "hash_parity": parity,
                "findings": [],
                "findings_summary": {},
            }

        deliver_mod.export_figure_project = _fake_export
        deliver_mod.verify_delivery_bundle = _real_parity_verify

        # Case A: default exports/ cleans stale figure_300dpi.png, preserves figure_600dpi.png, exact post-commit parity
        proj_a = _make_base_proj("proj_a")
        stale_png = proj_a / "exports" / "figure_300dpi.png"
        stale_png.parent.mkdir()
        stale_png.write_bytes(b"stale300")
        res_a = deliver_mod.deliver_project(proj_a, journal="pnas-nexus_double", formats=("tiff",), dpi=600)
        assert res_a["committed"] is True
        assert (proj_a / "figure_600dpi.png").is_file() and not stale_png.exists()
        post_a = deliver_mod._verify_five_format_parity(proj_a, proj_a / "exports", ignore_project_root_tiffs=True)
        assert post_a["ok"] is True and post_a["version_hash"] == res_a["version_hash"]

        # Case B: export_dir == proj_b preserves verified figure_600dpi.png and keeps exact post-commit parity
        proj_b = _make_base_proj("proj_b")
        res_b = deliver_mod.deliver_project(proj_b, export_dir=proj_b, journal="pnas-nexus_double", formats=("tiff",), dpi=600)
        assert res_b["committed"] is True and (proj_b / "figure_600dpi.png").is_file()
        post_b = deliver_mod._verify_five_format_parity(proj_b, proj_b, ignore_project_root_tiffs=True)
        assert post_b["ok"] is True and post_b["version_hash"] == res_b["version_hash"]

        # Case C: existing 300 DPI root PNG on non-strict flow is NOT replaced post-verify (hash parity stays exact)
        proj_c = _make_base_proj("proj_c", png_name="figure_300dpi.png", png_dpi=300)
        res_c = deliver_mod.deliver_project(proj_c, journal="pnas-nexus_double", formats=("tiff",), dpi=600, strict=False)
        assert res_c["committed"] is True and (proj_c / "figure_300dpi.png").is_file()
        assert not (proj_c / "figure_350dpi.png").exists()
        post_c = deliver_mod._verify_five_format_parity(proj_c, proj_c / "exports", ignore_project_root_tiffs=True)
        assert post_c["ok"] is True and post_c["version_hash"] == res_c["version_hash"]

        # Case D: missing root PDF with existing 600 DPI PNG backfills figure.pdf WITHOUT changing root manifest dpi (stays 600)
        proj_d = _make_base_proj("proj_d", include_pdf=False, png_name="figure_600dpi.png", png_dpi=600)
        res_d = deliver_mod.deliver_project(proj_d, journal="pnas-nexus_double", formats=("pdf", "tiff"), dpi=600)
        assert res_d["committed"] is True and (proj_d / "figure.pdf").is_file()
        root_man_d = _json.loads((proj_d / "export_manifest.json").read_text(encoding="utf-8"))
        assert root_man_d["dpi"] == 600
        post_d = deliver_mod._verify_five_format_parity(proj_d, proj_d / "exports", ignore_project_root_tiffs=True)
        assert post_d["ok"] is True and post_d["version_hash"] == res_d["version_hash"]

        # Case E: export_dir == proj with modified PPTX (same SVG) still merges untouched PDF/PNG into committed manifest
        proj_e = _make_base_proj("proj_e")
        (proj_e / "figure_editable.pptx").write_bytes(b"PK\x03\x04modified_pptx_v2")
        res_e = deliver_mod.deliver_project(proj_e, export_dir=proj_e, journal="pnas-nexus_double", formats=("tiff",), dpi=600)
        assert res_e["committed"] is True
        post_e = deliver_mod._verify_five_format_parity(proj_e, proj_e, ignore_project_root_tiffs=True)
        assert post_e["ok"] is True and post_e["version_hash"] == res_e["version_hash"]

        # Case F: mixed-DPI same-dir delivery (350 DPI PNG + 600 DPI TIFF) preserves per-format DPI
        #         and passes REAL post-commit external_review without DPI_METADATA_MISMATCH or DELIVERY_SIZE_MISMATCH
        proj_f = tmp_path / "proj_f"
        proj_f.mkdir()
        (proj_f / "figure_editable.svg").write_bytes(svg_bytes)
        (proj_f / "figure_editable.pptx").write_bytes(pptx_bytes)
        (proj_f / "figure.pdf").write_bytes(pdf_bytes)
        px350_w, px350_h = round(178 * 350 / 25.4), round(100 * 350 / 25.4)
        png350_path = proj_f / "figure_350dpi.png"
        Image.new("RGB", (px350_w, px350_h), (245, 246, 243)).save(png350_path, dpi=(350, 350))
        (proj_f / "export_manifest.json").write_text(
            _json.dumps({
                "dpi": 350,
                "source_svg_sha256": svg_sha,
                "source_pptx_sha256": pptx_sha,
                "formats": ["pdf", "png"],
                "outputs": {
                    "pdf": {"filename": "figure.pdf", "sha256": pdf_sha},
                    "png": {"filename": "figure_350dpi.png", "sha256": _hl.sha256(png350_path.read_bytes()).hexdigest()},
                },
            }),
            encoding="utf-8",
        )
        px600_w, px600_h = round(178 * 600 / 25.4), round(100 * 600 / 25.4)

        def _fake_export_real_tif(p_dir, *, formats, dpi, out_dir, **_kw):
            out_p = Path(out_dir)
            out_p.mkdir(parents=True, exist_ok=True)
            tif_f = out_p / f"figure_{dpi}dpi.tif"
            Image.new("RGB", (px600_w, px600_h), (245, 246, 243)).save(tif_f, dpi=(dpi, dpi))
            (out_p / "export_manifest.json").write_text(
                _json.dumps({
                    "dpi": dpi,
                    "source_svg_sha256": svg_sha,
                    "source_pptx_sha256": pptx_sha,
                    "formats": list(formats),
                    "outputs": {"tiff": {"filename": tif_f.name, "sha256": _hl.sha256(tif_f.read_bytes()).hexdigest()}},
                }),
                encoding="utf-8",
            )
            return {}

        deliver_mod.export_figure_project = _fake_export_real_tif
        res_f = deliver_mod.deliver_project(proj_f, export_dir=proj_f, journal="pnas-nexus_double", formats=("tiff",), dpi=600)
        assert res_f["committed"] is True
        man_f = _json.loads((proj_f / "export_manifest.json").read_text(encoding="utf-8"))
        assert man_f["outputs"]["png"]["dpi"] == 350 and man_f["outputs"]["tiff"]["dpi"] == 600
        post_f = deliver_mod._verify_five_format_parity(proj_f, proj_f, ignore_project_root_tiffs=True)
        assert post_f["ok"] is True and post_f["version_hash"] == res_f["version_hash"]
        rev_f = review_external_figure(proj_f, export_dir=proj_f, journal="pnas-nexus_double")
        assert rev_f["metrics"]["files"]["png"]["metrics"]["pixels"] == [px350_w, px350_h]
        assert rev_f["metrics"]["files"]["tiff"]["metrics"]["pixels"] == [px600_w, px600_h]
        assert not any(
            f["code"] in ("DPI_METADATA_MISMATCH", "DELIVERY_SIZE_MISMATCH", "EFFECTIVE_PPI_BELOW_FLOOR", "EXPORT_MISMATCH")
            for f in rev_f["findings"]
        ), f"Unexpected mixed-DPI findings (full list): {rev_f['findings']}"

        # Case G: prev manifest has top-level dpi=600 with figure_350dpi.png (no per-entry dpi) AND
        #         non-string item in formats list -> filename DPI (350) wins over top-level (600),
        #         non-str formats item is safely filtered, post-commit parity & FULL external_review pass!
        proj_g = tmp_path / "proj_g"
        proj_g.mkdir()
        (proj_g / "figure_editable.svg").write_bytes(svg_bytes)
        (proj_g / "figure_editable.pptx").write_bytes(pptx_bytes)
        (proj_g / "figure.pdf").write_bytes(pdf_bytes)
        png350_g = proj_g / "figure_350dpi.png"
        Image.new("RGB", (px350_w, px350_h), (245, 246, 243)).save(png350_g, dpi=(350, 350))
        (proj_g / "export_manifest.json").write_text(
            _json.dumps({
                "dpi": 600,
                "source_svg_sha256": svg_sha,
                "source_pptx_sha256": pptx_sha,
                "formats": ["pdf", "png", {"unexpected": True}],
                "outputs": {
                    "pdf": {"filename": "figure.pdf", "sha256": pdf_sha},
                    "png": {"filename": "figure_350dpi.png", "sha256": _hl.sha256(png350_g.read_bytes()).hexdigest()},
                },
            }),
            encoding="utf-8",
        )
        res_g = deliver_mod.deliver_project(proj_g, export_dir=proj_g, journal="pnas-nexus_double", formats=("tiff",), dpi=600)
        assert res_g["committed"] is True
        man_g = _json.loads((proj_g / "export_manifest.json").read_text(encoding="utf-8"))
        assert man_g["outputs"]["png"]["dpi"] == 350 and man_g["outputs"]["tiff"]["dpi"] == 600
        assert set(man_g["formats"]) >= {"pdf", "png", "tiff"}
        post_g = deliver_mod._verify_five_format_parity(proj_g, proj_g, ignore_project_root_tiffs=True)
        assert post_g["ok"] is True and post_g["version_hash"] == res_g["version_hash"]
        rev_g = review_external_figure(proj_g, export_dir=proj_g, journal="pnas-nexus_double")
        assert rev_g["metrics"]["files"]["png"]["metrics"]["pixels"] == [px350_w, px350_h]
        assert rev_g["metrics"]["files"]["tiff"]["metrics"]["pixels"] == [px600_w, px600_h]
        assert not any(
            f["code"] in ("DPI_METADATA_MISMATCH", "DELIVERY_SIZE_MISMATCH", "EFFECTIVE_PPI_BELOW_FLOOR", "EXPORT_MISMATCH")
            for f in rev_g["findings"]
        ), f"Unexpected Case G findings: {rev_g['findings']}"
    finally:
        deliver_mod.export_figure_project = orig_export
        deliver_mod.verify_delivery_bundle = orig_verify


def test_cli_validator_and_end_to_end_review(tmp_path: Path) -> None:
    validator = _journal_arg(allow_canvas=True)
    assert validator("jacs_double") == "jacs_double"
    assert validator("THESIS_A4") == "thesis_a4"
    with pytest.raises(SystemExit):
        cli_main(["review", "fig.png", "--journal", "not_a_real_journal_xyz"])

    png = tmp_path / "jacs_plate.png"
    Image.new("RGB", (2100, 1400), (245, 246, 243)).save(png, dpi=(300, 300))
    assert cli_main(["review", str(png), "--journal", "jacs_double"]) == 0
