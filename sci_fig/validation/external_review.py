"""Static, read-only review of finished figures. No project or renderer required."""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from itertools import combinations
from pathlib import Path
from statistics import median
from zipfile import BadZipFile
from pptx.exc import PackageNotFoundError
from xml.etree import ElementTree as ET

import numpy as np
from PIL import Image, ImageColor, ImageOps
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from sci_fig.backends.external_svg import (
    _is_el_display_none,
    classify_svg_script_tspan,
    sync_invisible_tspan_layout,
)
from sci_fig.compositor.chem_text import ALLOWED_FONT_FAMILIES, CJK_FONT_FAMILIES
from sci_fig.export.chrome_session import _STYLE_URL_ATTRS, _URL_ATTRS
from sci_fig.validation.color_audit import (
    delta_e_lab,
    relative_luminance,
    simulate_cvd_hex,
    srgb_to_linear,
    wcag_contrast_ratio,
)
from sci_fig.validation.publication_audit import (
    JOURNAL_PRESETS, resolve_journal_preset, _extract_pptx_run_font_name, _extract_pptx_run_font_pt,
    _get_svg_prop, _is_svg_element_hidden, _iter_pptx_shapes, _parse_svg_font_size_user,
    _parse_svg_length_mm, _parse_svg_transform_mat2, _mat2_mul,
)

PRESETS = {**JOURNAL_PRESETS, "thesis_a4": {"max_width_mm": 150, "rec_font_pt": 8},
           "slide_16x9": {"max_width_mm": 338.67, "rec_font_pt": 8}}


def _resolve_review_preset(journal: str) -> dict | None:
    if not isinstance(journal, str) or re.search(r"[\x00-\x1f\x7f-\x9f]", journal):
        return None
    key = journal.strip()
    if key in PRESETS:
        return PRESETS[key]
    low = key.lower()
    if low in PRESETS:
        return PRESETS[low]
    try:
        return resolve_journal_preset(journal)
    except ValueError:
        return None


def _ref_width_mm(spec: dict) -> float:
    return float(spec.get("target_width_mm") or spec.get("max_width_mm") or spec.get("min_width_mm") or 183.0)

_CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_CSS_HEX_ESC_RE = re.compile(r"\\([0-9a-fA-F]{1,6})\s?")
_CSS_CHAR_ESC_RE = re.compile(r"\\([^\r\n0-9a-fA-F])")
_CSS_IMPORT_RE = re.compile(r"@import\b", re.IGNORECASE)
_CSS_URL_OPEN_RE = re.compile(r"\burl\s*\(", re.IGNORECASE)
_SAFE_LOCAL_FRAGMENT_RE = re.compile(r"""^#[^\s"'<>()\\]+$""")
_SAFE_DATA_IMG_RE = re.compile(
    r"^data:image/(?:png|jpeg);base64,[A-Za-z0-9+/=\s]+$", re.IGNORECASE
)


def _css_has_external_ref(css_text: str) -> bool:
    """Return True if CSS/presentation text contains @import or any non-local/non-safe-data url(...)."""
    if not css_text:
        return False
    out = _CSS_COMMENT_RE.sub("", css_text)

    def _decode_hex_esc(match: re.Match[str]) -> str:
        try:
            cp = int(match.group(1), 16)
            if 0 < cp <= 0x10FFFF:
                return chr(cp)
        except ValueError:
            pass
        return ""

    out = _CSS_HEX_ESC_RE.sub(_decode_hex_esc, out)
    out = _CSS_CHAR_ESC_RE.sub(r"\1", out)
    out = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]+", "", out)

    if _CSS_IMPORT_RE.search(out):
        return True

    # Single-pass O(N) linear scan over all url(...) tokens (respecting quoted strings & rejecting unclosed url().
    pos = 0
    n = len(out)
    while pos < n:
        match = _CSS_URL_OPEN_RE.search(out, pos)
        if not match:
            break
        i = match.end()
        quote: str | None = None
        close_idx = -1
        while i < n:
            ch = out[i]
            if quote is not None:
                if ch == quote:
                    quote = None
            elif ch in ("'", '"'):
                quote = ch
            elif ch == ")":
                close_idx = i
                break
            i += 1
        if close_idx < 0:
            return True
        inner = out[match.end() : close_idx].strip().strip("'\"").strip()
        if not (_SAFE_LOCAL_FRAGMENT_RE.match(inner) or _SAFE_DATA_IMG_RE.match(inner)):
            return True
        pos = close_idx + 1
    return False


def _finding(code, message, action, severity="warning"):
    return {"code": code, "severity": severity, "message": message, "suggested_action": action}


def _check_ppi(ppi, findings, name, *, min_dpi=300, rec_dpi=None):
    floor = float(min_dpi or 300)
    if ppi < floor:
        findings.append(_finding("EFFECTIVE_PPI_BELOW_FLOOR", f"{name} yields {ppi:.1f} PPI at its target size (minimum {floor:g} PPI).",
                                 f"Use at least {math.ceil(floor / ppi * 100)}% of the source pixel dimensions or reduce print size to {ppi * 100.0 / floor:.1f}% for {floor:g} PPI." if ppi > 0 else "Provide an image with positive pixel dimensions."))
    elif rec_dpi is not None and float(rec_dpi) > floor and ppi < float(rec_dpi):
        rec = float(rec_dpi)
        findings.append(_finding("EFFECTIVE_PPI_BELOW_RECOMMENDED", f"{name} yields {ppi:.1f} PPI, below the journal's recommended {rec:g} PPI.",
                                 f"Re-export at {rec:g} PPI for the target print width when submitting high-detail figures."))


def _palette(colors, findings):
    # Only compare distinct chromatic colors. Shading is not a categorical key.
    palette = list(dict.fromkeys(colors))[:12]
    chromatic = [c for c in palette if max(ImageColor.getrgb(c))-min(ImageColor.getrgb(c)) >= 35]
    pairs = [(a,b) for a,b in combinations(chromatic, 2) if delta_e_lab(a,b) >= 20]
    cvd = {}
    for kind in ("deuteranopia", "protanopia", "tritanopia"):
        sim = {c: simulate_cvd_hex(c, kind) for c in chromatic}
        nearest = min(((delta_e_lab(sim[a], sim[b]), a, b) for a,b in pairs), default=None)
        cvd[kind] = round(nearest[0], 2) if nearest else None
        if nearest and nearest[0] < 8:
            findings.append(_finding("CVD_LOW_SEPARATION", f"{nearest[1]} and {nearest[2]} converge under {kind}.",
                                     "Add distinct markers or change the hue and luminance of one series."))
    return {"palette": palette, "cvd_min_delta_e": cvd}


def _review_image(path, spec, width, findings, *, check_text_residue=True, expected_dpi=None):
    with Image.open(path) as source:
        dpi = source.info.get("dpi")
        if dpi:
            dpi = tuple(float(v) for v in dpi)
        mode = source.mode
        if mode not in ("RGB","RGBA"):
            findings.append(_finding("RASTER_COLOR_MODE",f"Raster mode is {mode}.","Supply an RGB or RGBA master."))
        ref_w = _ref_width_mm(spec)
        expected = expected_dpi if expected_dpi is not None else (600 if path.suffix.lower() in (".tiff",".tif") else int(spec.get("min_dpi", 300)))
        if path.suffix.lower() in (".tiff",".tif",".png"):
            if not dpi or len(dpi)!=2 or any(not math.isfinite(v) or abs(v-expected)>1 for v in dpi):
                findings.append(_finding("DPI_METADATA_MISMATCH",f"Expected {expected} DPI, found {dpi}.",
                                         "Export with matching resolution metadata."))
            if (width or expected==600) and source.width+1 < expected*(width or ref_w)/25.4:
                findings.append(_finding("RASTER_PIXEL_BUDGET", f"Too few pixels for {expected} DPI at target width.",
                                         "Render at the intended physical width."))
        im = ImageOps.exif_transpose(source)
        pixels = list(im.size)
        if width is not None:
            max_w = spec.get("max_width_mm")
            min_w = spec.get("min_width_mm")
            if max_w is not None and float(width) > float(max_w) + 0.5:
                findings.append(_finding("RASTER_WIDTH_EXCEEDED", f"Target width ({float(width):.1f} mm) exceeds selected column ({max_w} mm).", "Reduce target print width to fit journal column limit."))
            if min_w is not None and float(width) < float(min_w) - 0.5:
                findings.append(_finding("RASTER_WIDTH_BELOW_MIN", f"Target width ({float(width):.1f} mm) is below journal minimum ({min_w} mm).", "Increase target print width to meet journal minimum."))
        ppi = im.width * 25.4 / (width or ref_w)
        _check_ppi(ppi, findings, "Raster", min_dpi=spec.get("min_dpi", 300), rec_dpi=spec.get("rec_dpi"))
        im.thumbnail((1024, 1024))
        rgba = im.convert("RGBA")
        rgb = Image.new("RGB", im.size, "white")
        rgb.paste(rgba, mask=rgba.getchannel("A"))
    data = np.asarray(rgb, dtype=np.int16)
    border = np.concatenate((data[0], data[-1], data[:,0], data[:,-1]))
    bg = np.median(border, axis=0).astype(int)
    mask = np.max(np.abs(data-bg), axis=2) > 12
    ys, xs = np.nonzero(mask)
    margin = contrast = ink_contrast = None
    occupancy = 0
    if xs.size:
        margin = min(int(xs.min()), int(ys.min()), im.width-1-int(xs.max()), im.height-1-int(ys.max()))
        occupancy = ((int(xs.max()-xs.min())+1)*(int(ys.max()-ys.min())+1))/(im.width*im.height)
        if margin <= 1:
            findings.append(_finding("EDGE_CLIPPED", "Foreground reaches the edge.", "Inspect for clipping or increase margins."))
        if occupancy < .06:
            findings.append(_finding("EXCESSIVE_WHITESPACE", "The foreground occupies under 6% of the frame.", "Tighten the canvas."))
        total_pixels = im.width * im.height
        fg_pixels = data[mask]
        bg_hex = "#%02x%02x%02x" % tuple(bg)
        # Compute exact per-pixel WCAG contrast against estimated background so
        # per-channel RGB medians can never synthesize nonexistent contrast.
        fg_lin = srgb_to_linear(fg_pixels.astype(np.float64) / 255.0)
        fg_lum = 0.2126 * fg_lin[:, 0] + 0.7152 * fg_lin[:, 1] + 0.0722 * fg_lin[:, 2]
        bg_lum = relative_luminance(bg_hex)
        px_contrast = (np.maximum(fg_lum, bg_lum) + 0.05) / (np.minimum(fg_lum, bg_lum) + 0.05)
        contrast = float(np.median(px_contrast))

        high_mask = px_contrast >= 3.0
        high_fraction = int(np.count_nonzero(high_mask)) / float(total_pixels)
        if high_fraction >= 0.005:
            ink_contrast = float(np.median(px_contrast[high_mask]))
        else:
            dists = np.linalg.norm(fg_pixels - bg, axis=1)
            p80 = float(np.percentile(dists, 80))
            strict_mask = dists > p80
            ink_top20_mask = strict_mask if np.any(strict_mask) else (dists >= p80)
            if np.any(ink_top20_mask):
                ink_contrast = float(np.median(px_contrast[ink_top20_mask]))
        if contrast < 1.5 and not (high_fraction >= 0.005 and ink_contrast is not None and ink_contrast >= 3.0):
            findings.append(_finding("LOW_CONTRAST", "Median foreground and estimated background have low contrast.",
                                     "Check text and boundaries on both white and grey."))
    quant = rgb.quantize(colors=12)
    pal = quant.getpalette()
    colors = ["#%02x%02x%02x" % tuple(pal[3*i:3*i+3]) for n,i in sorted(quant.getcolors(), reverse=True)
              if n >= .003*im.width*im.height]
    extra = {}
    if check_text_residue:
        from sci_fig.backends.image_prep import detect_text_residue
        residue = detect_text_residue(rgb)
        extra["text_residue"] = residue
        if residue["suspected"]:
            findings.append(_finding(
                "TEXT_RESIDUE_SUSPECTED",
                residue["warning"] or "Suspected baked-in raster text or pseudo-text labels detected.",
                "Strip baked-in raster text from the baseplate and add editable text labels via free_canvas overlays.",
            ))
    return {"format": "raster", "color_mode":mode, "pixels": pixels, "declared_dpi": dpi,
            "target_width_mm": width or ref_w, "effective_ppi": round(ppi, 2),
            "sample_pixels": list(im.size), "edge_margin_sample_px": margin, "foreground_bbox_fraction": round(occupancy, 4),
            "foreground_background_contrast": round(contrast, 2) if contrast is not None else None,
            "foreground_ink_contrast": round(ink_contrast, 2) if ink_contrast is not None else None,
            **extra, **_palette(colors, findings)}


def _typography(fonts, sizes, spec, findings):
    if sizes and min(sizes) < spec["rec_font_pt"]-.01:
        findings.append(_finding("FONT_TOO_SMALL", f"Smallest label is {min(sizes):.2f} pt.",
                                 f"Use at least {spec['rec_font_pt']} pt at the intended size."))
    if fonts.difference(ALLOWED_FONT_FAMILIES):
        findings.append(_finding("DISALLOWED_FONT_FAMILY", "Non-publication fonts detected.", "Use a supported Latin and CJK pair."))
    if len(fonts.difference(CJK_FONT_FAMILIES)) > 1 or len(fonts.intersection(CJK_FONT_FAMILIES)) > 1:
        findings.append(_finding("MIXED_FONT_FAMILIES", "Multiple fonts for the same script.", "Unify body and label fonts."))
    return {"fonts": sorted(fonts), "min_font_pt": round(min(sizes), 2) if sizes else None,
            "median_font_pt": round(median(sizes), 2) if sizes else None}


def _hierarchy(labels, findings, spec=None):
    roles = {"panel":[], "title":[], "annotation":[]}
    panel_texts = []
    # Named panels disambiguate single-letter axis ticks (e.g. X, Y, R, S).
    named = any(name.lower().startswith("panel") and re.fullmatch(r"\(?[a-zA-Z]\)?[.)]?", value.strip())
                for name, value, _ in labels)
    for name, value, size in labels:
        panel = (not named or name.lower().startswith("panel")) and re.fullmatch(r"\(?[a-zA-Z]\)?[.)]?",value.strip())
        role = "panel" if panel else "title" if re.search("title|heading",name,re.I) else "annotation"
        roles[role].append(size)
        if panel:
            panel_texts.append((value.strip(), size))
    summary = {role:round(median(sizes),2) for role,sizes in roles.items() if sizes}
    if any(a+.05<b for a,b in zip(list(summary.values()),list(summary.values())[1:])):
        findings.append(_finding("FONT_HIERARCHY",f"Median font sizes by inferred role: {summary}.",
                                 "Check panel letters, titles and annotations in descending order."))
    if isinstance(spec, dict) and panel_texts:
        expected_policy = spec.get("panel_tag_case_policy") or spec.get("panel_tag_case")
        letters = [(re.sub(r"[^A-Za-z]", "", txt), sz) for txt, sz in panel_texts]
        letters = [(ch, sz) for ch, sz in letters if ch]
        if expected_policy == "either_bold":
            pass  # Official guideline explicitly permits either bold lowercase (a, b, c) or uppercase (A, B, C)
        elif expected_policy in ("upper_bold", "paren_upper") and any(ch.islower() for ch, _ in letters):
            findings.append(_finding(
                "PANEL_LABEL_CASE_MISMATCH",
                f"Detected lowercase panel label(s) where journal expects uppercase ({spec.get('panel_label_style', expected_policy)}).",
                "Convert panel tags to uppercase bold letters (A, B, C).",
            ))
        elif expected_policy in ("lower_bold", "paren_lower") and any(ch.isupper() for ch, _ in letters):
            findings.append(_finding(
                "PANEL_LABEL_CASE_MISMATCH",
                f"Detected uppercase panel label(s) where journal expects lowercase ({spec.get('panel_label_style', expected_policy)}).",
                "Convert panel tags to lowercase bold letters (a, b, c).",
            ))
        req_panel_pt = spec.get("panel_label_font_pt")
        if req_panel_pt is not None:
            min_panel_pt = min(sz for _, sz in panel_texts)
            if min_panel_pt < float(req_panel_pt) - 0.05:
                findings.append(_finding(
                    "PANEL_LABEL_FONT_TOO_SMALL",
                    f"Panel label size is {min_panel_pt:.2f} pt, below journal requirement ({float(req_panel_pt):g} pt).",
                    f"Increase panel label font size to at least {float(req_panel_pt):g} pt.",
                ))
    return summary


def _text_collisions(shapes, page, findings):
    # Compare siblings in the same coordinate system. Distinct groups can have local origins.
    boxes = []
    for sh in shapes:
        if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
            _text_collisions(sh.shapes,page,findings)
        elif sh.has_text_frame and sh.text.strip() and not sh.rotation and sh.width and sh.height:
            boxes.append((sh.left,sh.top,sh.left+sh.width,sh.top+sh.height,sh.name))
    boxes.sort()
    for i,(x,y,r,b,name) in enumerate(boxes):
        for j in range(i+1,len(boxes)):
            u,v,s,t,other = boxes[j]
            if u>=r:
                break
            overlap = (min(r,s)-u)*max(0,min(b,t)-max(y,v))
            if overlap > .25*min((r-x)*(b-y),(s-u)*(t-v)):
                findings.append(_finding("TEXT_BOX_OVERLAP",f"Slide {page}: {name} overlaps {other}.",
                                         "Inspect text extents in PowerPoint and separate the labels."))


def _review_pptx(path, spec, width, findings):
    prs = Presentation(path)
    fonts, sizes, images, pages = set(), [], [], []
    scale = width / (prs.slide_width/36000) if width else 1
    labels = []
    for page, slide in enumerate(prs.slides, 1):
        _text_collisions(slide.shapes,page,findings)
        texts = vectors = 0
        page_images = []
        for sh, sx, sy in _iter_pptx_shapes(slide.shapes):
            if sh.has_text_frame and sh.text.strip():
                texts += 1
                first = len(sizes)
                for para in sh.text_frame.paragraphs:
                    for run in para.runs:
                        if not run.text.strip():
                            continue
                        name = _extract_pptx_run_font_name(para, run)
                        if name:
                            fonts.add(name)
                        ea = run._r.find(".//{*}ea")
                        if ea is not None and ea.get("typeface"):
                            fonts.add(ea.get("typeface"))
                        pt = _extract_pptx_run_font_pt(para, run)
                        if pt is not None:
                            sizes.append(pt*scale*min(sx, sy))
                if len(sizes)>first:
                    labels.append((sh.name,sh.text,max(sizes[first:])))
            if sh.shape_type != MSO_SHAPE_TYPE.PICTURE:
                if sh.shape_type in (MSO_SHAPE_TYPE.AUTO_SHAPE, MSO_SHAPE_TYPE.LINE, MSO_SHAPE_TYPE.FREEFORM):
                    vectors += 1
                continue
            try:
                pw, ph = sh.image.size
                w, h = sh.width*sx/36000, sh.height*sy/36000
                vw, vh = pw*(1-sh.crop_left-sh.crop_right), ph*(1-sh.crop_top-sh.crop_bottom)
                if min(w,h,vw,vh) <= 0:
                    raise ValueError("empty crop")
            except (ValueError, KeyError, OSError, AttributeError, TypeError):
                findings.append(_finding("PPTX_IMAGE_UNREADABLE", f"Cannot inspect picture on slide {page}.",
                                         "Embed a valid picture with a non-empty crop.", "error"))
                continue
            ppi = min(vw/w, vh/h)*25.4/scale
            stretched = abs((w/h)/(vw/vh)-1) > .03
            page_images.append(w*h*36000**2/(prs.slide_width*prs.slide_height))
            images.append({"slide": page, "name": sh.name, "pixels": [pw, ph],
                           "visible_pixels": [round(vw, 2), round(vh, 2)], "size_mm": [round(w, 2), round(h, 2)],
                           "effective_ppi": round(ppi, 2), "stretched": stretched})
            _check_ppi(ppi, findings, f"Slide {page}, picture {len(page_images)}", min_dpi=spec.get("min_dpi", 300), rec_dpi=spec.get("rec_dpi"))
            if stretched:
                findings.append(_finding("IMAGE_ASPECT_STRETCHED", f"Picture {len(page_images)} on slide {page} exceeds 3% distortion.",
                                         "Lock the aspect ratio or crop the picture to fit."))
        if len(page_images) == 1 and page_images[0] >= .8 and not texts:
            findings.append(_finding("FLATTENED_PPTX_RISK", f"Slide {page} is dominated by one image without editable text.",
                                     "Keep labels in native text boxes."))
        pages.append({"slide": page, "native_text_shapes": texts, "native_vector_shapes": vectors, "pictures": len(page_images)})
    if not pages:
        findings.append(_finding("EMPTY_PPTX", "No slides found.", "Add the figure to a slide.", "error"))
    if any(p["native_text_shapes"] for p in pages) and (not fonts or not sizes):
        findings.append(_finding("FONT_INHERITED", "Some text metrics require theme resolution.", "Verify inherited styles in PowerPoint."))
    return {"format": "pptx", "size_mm":[prs.slide_width/36000,prs.slide_height/36000],
            "font_hierarchy_pt":_hierarchy(labels,findings,spec), "slides": len(pages), "pages": pages, "images": images,
            "native_text_shapes": sum(p["native_text_shapes"] for p in pages),
            "native_vector_shapes": sum(p["native_vector_shapes"] for p in pages), **_typography(fonts, sizes, spec, findings)}


def _review_svg(path, spec, width, findings, *, check_svg_geometry=False):
    root = ET.parse(path).getroot()
    vb = [float(v) for v in (root.get("viewBox") or "").replace(",", " ").split()]
    if root.tag.rsplit("}", 1)[-1] != "svg" or len(vb) != 4 or not all(map(math.isfinite, vb)) or min(vb[2:]) <= 0:
        findings.append(_finding("SVG_VIEWBOX_MISSING", "Missing or invalid SVG viewBox.", "Export with a positive viewBox.", "error"))
        return {"format": "svg"}
    def physical(raw):
        if raw and re.fullmatch(r"\s*[\d.]+\s*", raw):
            raw = raw.strip()+"px"
        return _parse_svg_length_mm(raw)
    w, h = physical(root.get("width")), physical(root.get("height"))
    if not w or not h:
        findings.append(_finding("SVG_SIZE_MISSING", "No explicit physical size.", "Set width and height in mm."))
    max_w = spec.get("max_width_mm")
    min_w = spec.get("min_width_mm")
    eff_w = width or w
    if eff_w and max_w is not None and eff_w > float(max_w)+.5:
        findings.append(_finding("SVG_WIDTH_EXCEEDED", f"SVG width ({eff_w:.1f} mm) exceeds selected column ({max_w} mm).", "Check the final print size."))
    if eff_w and min_w is not None and eff_w < float(min_w)-.5:
        findings.append(_finding("SVG_WIDTH_BELOW_MIN", f"SVG width ({eff_w:.1f} mm) is below journal minimum ({min_w} mm).", "Increase figure width to meet the journal minimum."))
    mm = (width or w or _ref_width_mm(spec))/vb[2]
    if w and h:
        mm = min(w/vb[2], h/vb[3]) * (width/w if width else 1)
    fonts, sizes, colors = set(), [], Counter()
    tags = Counter()
    labels = []
    external = False
    for el in root.iter():
        for key, val in el.attrib.items():
            klow = key.rsplit("}", 1)[-1].lower()
            if klow in _URL_ATTRS:
                cleaned = val.strip()
                if not (_SAFE_LOCAL_FRAGMENT_RE.match(cleaned) or _SAFE_DATA_IMG_RE.match(cleaned)):
                    external = True
        if _css_has_external_ref(el.get("style") or ""):
            external = True
        if el.tag.rsplit("}", 1)[-1].lower() == "style" and _css_has_external_ref(el.text or ""):
            external = True
        for key in _STYLE_URL_ATTRS:
            if _css_has_external_ref(el.get(key) or "") or _css_has_external_ref(_get_svg_prop(el, key) or ""):
                external = True
    if external:
        findings.append(_finding("SVG_EXTERNAL_LINK", "External reference detected.", "Embed the asset or use a local fragment.", "error"))

    def visit(el, parent_size, family, matrix, group_id="", cur_vb_h=vb[3], dy_state=None, in_script=False, following_siblings=(), sibling_start_idx=0, in_non_cat_role=False):
        tag = el.tag.rsplit("}", 1)[-1]
        if (
            tag in ("defs", "metadata", "script", "style", "linearGradient", "radialGradient", "stop")
            or _is_el_display_none(el)
            or (tag == "text" and el.get("data-halo") == "true")
        ):
            return
        if _is_svg_element_hidden(el):
            if tag == "tspan" and dy_state is not None:
                sync_invisible_tspan_layout(el, parent_size, vb_h=cur_vb_h, dy_state=dy_state)
            return
        tags[tag] += 1
        eff_non_cat_role = in_non_cat_role or (el is not root and el.get("data-color-role") in ("shading", "zone_tint"))
        matrix = _mat2_mul(matrix, _parse_svg_transform_mat2(el.get("transform")))
        if el is not root and tag == "svg":
            nvb_raw = (el.get("viewBox") or "").replace(",", " ").split()
            if len(nvb_raw) == 4:
                try:
                    nvb = [float(v) for v in nvb_raw]
                except ValueError:
                    nvb = []
                if len(nvb) == 4 and all(map(math.isfinite, nvb)) and min(nvb[2:]) > 0:
                    cur_vb_h = nvb[3]
                    def _nested_user_len(raw):
                        if not raw:
                            return None
                        s = raw.strip()
                        if re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", s):
                            return float(s)
                        val_mm = _parse_svg_length_mm(s)
                        return (val_mm / mm) if (val_mm is not None and mm > 0) else None
                    nw = _nested_user_len(el.get("width"))
                    nh = _nested_user_len(el.get("height"))
                    if nw and nh and nw > 0 and nh > 0:
                        sx, sy = nw / nvb[2], nh / nvb[3]
                        par = (el.get("preserveAspectRatio") or "").strip().lower()
                        if par.startswith("none"):
                            matrix = _mat2_mul(matrix, (sx, 0.0, 0.0, sy))
                        else:
                            s = min(sx, sy)
                            matrix = _mat2_mul(matrix, (s, 0.0, 0.0, s))
        size = _parse_svg_font_size_user(_get_svg_prop(el, "font-size"), parent_size)
        size = parent_size if size is None else size
        family = _get_svg_prop(el, "font-family") or family
        if not eff_non_cat_role:
            for prop in ("stroke", "fill"):
                color = _get_svg_prop(el, prop)
                if color:
                    try:
                        colors["#%02x%02x%02x" % ImageColor.getrgb(color)[:3]] += 1
                    except ValueError:
                        continue
        bs = (_get_svg_prop(el, "baseline-shift") or "").strip().lower()
        if tag == "text":
            child_dy_state = {"cur_dy": 0.0}
        elif tag == "tspan":
            child_dy_state = dy_state if dy_state is not None else {"cur_dy": 0.0}
        else:
            child_dy_state = dy_state
        is_script = classify_svg_script_tspan(
            tag,
            el,
            parent_size,
            size,
            vb_h=cur_vb_h,
            dy_state=child_dy_state,
            in_script=in_script,
            baseline_shift=bs,
            allow_trusted_data_script=False,
            following_siblings=following_siblings,
            sibling_start_idx=sibling_start_idx,
        )
        if tag in ("text", "tspan") and ((el.text or "").strip() or any((c.tail or "").strip() for c in el)):
            if not is_script:
                sizes.append(size*mm*72/25.4*min(math.hypot(*matrix[:2]), math.hypot(*matrix[2:])))
            fonts.update(f.strip().strip("'\"") for f in family.split(",")
                         if f.strip() and f.strip() not in {"serif", "sans-serif", "monospace"})
        first = len(sizes)
        next_gid = el.get("id", "") if (tag == "g" and el.get("data-text-halo") == "true") else group_id
        children = list(el)
        is_text_ctx = tag in ("text", "tspan")
        for idx, child in enumerate(children):
            visit(
                child,
                size,
                family,
                matrix,
                next_gid,
                cur_vb_h,
                child_dy_state,
                is_script,
                children if is_text_ctx else (),
                (idx + 1) if is_text_ctx else 0,
                eff_non_cat_role,
            )
        if tag=="text":
            points = sizes[first:] or [size*mm*72/25.4*min(math.hypot(*matrix[:2]),math.hypot(*matrix[2:]))]
            labels.append((el.get("id","") or (group_id if el.get("data-halo-fg") == "true" else ""), "".join(el.itertext()), max(points)))
    visit(root, 16, "", (1,0,0,1))
    if not sizes:
        findings.append(_finding("SVG_NO_LIVE_TEXT", "No visible live text. Paths may include outlined labels.",
                                 "Re-export with live text. Outlined glyph sizes cannot be verified automatically."))
    # Check Adobe Illustrator SVG 1.1 compatibility pitfalls (paint-order, auto-start-reverse,
    # baseline-shift, and quoted/comma-stacked font-family) outside nested third-party plots.
    svg11_hits: Counter[str] = Counter()
    def _scan_svg11(el):
        if el is not root and el.get("data-external-svg") == "true":
            return
        ltag = el.tag.rsplit("}", 1)[-1]
        if ltag == "marker" and (el.get("orient") or "").strip().lower() == "auto-start-reverse":
            svg11_hits["auto-start-reverse"] += 1
        if (_get_svg_prop(el, "paint-order") or "").strip():
            svg11_hits["paint-order"] += 1
        if (_get_svg_prop(el, "baseline-shift") or "").strip():
            svg11_hits["baseline-shift"] += 1
        raw_ff = el.get("font-family")
        if raw_ff and ("," in raw_ff or "'" in raw_ff or '"' in raw_ff):
            svg11_hits["font-family-stack"] += 1
        for child in el:
            _scan_svg11(child)
    _scan_svg11(root)
    if svg11_hits:
        summary = ", ".join(f"{k}={v}" for k, v in sorted(svg11_hits.items()))
        findings.append(_finding(
            "SVG11_ILLUSTRATOR_COMPAT",
            f"SVG uses SVG 2.0/CSS constructs that break in Adobe Illustrator ({summary}).",
            "Use explicit vector polygon arrowheads, dual-layer text halos, single-font <tspan> runs, and numeric dy sub/superscripts.",
        ))
    extra = {}
    if check_svg_geometry:
        if external:
            extra["svg_geometry_audit"] = {
                "available": None,
                "checked": False,
                "status": "BLOCKED_EXTERNAL_REF",
                "text_count": 0,
                "tspan_count": 0,
                "container_pairs": 0,
                "elapsed_ms": 0.0,
                "finding_counts": {},
                "reason": "Skipped CDP geometry audit because SVG contains external references (SVG_EXTERNAL_LINK).",
            }
        else:
            from sci_fig.validation.svg_bbox_guard import audit_svg_geometry
            try:
                geom = audit_svg_geometry(path, target_width_mm=width)
            except Exception as exc:
                reason = str(exc).strip() or type(exc).__name__
                if type(exc).__name__ not in reason:
                    reason = f"{type(exc).__name__}: {reason}"
                extra["svg_geometry_audit"] = {
                    "available": True,
                    "checked": False,
                    "status": "ERROR",
                    "text_count": 0,
                    "tspan_count": 0,
                    "container_pairs": 0,
                    "elapsed_ms": 0.0,
                    "finding_counts": {"SVG_GEOMETRY_AUDIT_FAILED": 1},
                    "reason": reason,
                }
                findings.append(_finding(
                    "SVG_GEOMETRY_AUDIT_FAILED",
                    f"Chrome CDP SVG geometry audit failed: {reason}",
                    "Inspect SVG markup and headless Chrome/Edge CDP health, then re-run SVG geometry audit.",
                    "error",
                ))
            else:
                extra["svg_geometry_audit"] = {
                    "available": geom["available"],
                    "checked": geom["checked"],
                    "status": geom["status"],
                    "text_count": geom["text_count"],
                    "tspan_count": geom["tspan_count"],
                    "container_pairs": geom["container_pairs"],
                    "elapsed_ms": geom["elapsed_ms"],
                    "finding_counts": geom.get("finding_counts", {}),
                    **({"reason": geom["reason"]} if "reason" in geom else {}),
                }
                has_audit_failed = False
                for item in geom["findings"]:
                    action = item.get("suggested_action") or item.get("suggestion") or "Inspect SVG geometry and re-run."
                    findings.append(_finding(item["code"], item["message"], action, item["severity"]))
                    if item.get("code") == "SVG_GEOMETRY_AUDIT_FAILED" and item.get("severity") == "error":
                        has_audit_failed = True
                if geom.get("status") == "ERROR" and not has_audit_failed:
                    reason = str(geom.get("reason") or "Unknown CDP geometry audit failure")
                    findings.append(_finding(
                        "SVG_GEOMETRY_AUDIT_FAILED",
                        f"Chrome CDP SVG geometry audit failed: {reason}",
                        "Inspect SVG markup and headless Chrome/Edge CDP health, then re-run SVG geometry audit.",
                        "error",
                    ))
    return {"format": "svg", "font_hierarchy_pt":_hierarchy(labels,findings,spec), "view_box": vb, "size_mm": [w, h], "text_count": tags["text"],
            "path_count": tags["path"], "image_count": tags["image"], "external_links": external,
            "svg11_illustrator_issues": dict(svg11_hits),
            **extra,
            **_typography(fonts, sizes, spec, findings), **_palette([c for c,_ in colors.most_common()], findings)}


def _review_pdf(path, spec, width, findings):
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError
    from pypdf.generic import ContentStream
    def mult(a,b):
        return (a[0]*b[0]+a[1]*b[2],a[0]*b[1]+a[1]*b[3],
                a[2]*b[0]+a[3]*b[2],a[2]*b[1]+a[3]*b[3],
                a[4]*b[0]+a[5]*b[2]+b[4],a[4]*b[1]+a[5]*b[3]+b[5])
    images, pages, colors = [], [], set()
    identity = (1,0,0,1,0,0)
    def walk(stream, resources, matrix, depth=0):
        if depth>16:
            raise ValueError("Nested PDF forms")
        stack = []
        for operands,op in ContentStream(stream, reader).operations:
            if op==b"q":
                stack.append(matrix)
            elif op==b"Q":
                matrix = stack.pop()
            elif op==b"cm":
                matrix = mult(tuple(map(float,operands)),matrix)
            elif op in (b"rg",b"RG",b"k",b"K",b"g",b"G"):
                colors.add({b"rg":"RGB",b"k":"CMYK",b"g":"Gray"}[op.lower()])
            elif op==b"Do":
                obj = resources["/XObject"][operands[0]]
                if obj.get("/Subtype")=="/Form":
                    walk(obj,obj["/Resources"] if "/Resources" in obj else resources,
                         mult(tuple(map(float,obj.get("/Matrix",identity))),matrix),depth+1)
                elif obj.get("/Subtype")=="/Image":
                    w,h = math.hypot(*matrix[:2]), math.hypot(*matrix[2:4])
                    if not w or not h:
                        raise ValueError("Degenerate PDF image transform")
                    ppi = 72*min(obj["/Width"]/w,obj["/Height"]/h)/scale
                    space = obj.get("/ColorSpace","unknown")
                    if isinstance(space,list) and space[0]=="/ICCBased":
                        mode = {1:"Gray",3:"RGB",4:"CMYK"}.get(space[1].get_object().get("/N"),"ICC")
                    else:
                        mode = str(space[0] if isinstance(space,list) else space).lstrip("/").removeprefix("Device")
                    images.append(dict(effective_ppi=round(ppi,2),color_mode=mode))
                    colors.add(mode)
                    _check_ppi(ppi,findings,"PDF image", min_dpi=spec.get("min_dpi", 300), rec_dpi=spec.get("rec_dpi"))
    try:
        reader = PdfReader(path)
        for page in reader.pages:
            unit = float(page.user_unit)
            size = [float(x)*unit*25.4/72 for x in (page.mediabox.width,page.mediabox.height)]
            if page.rotation%180:
                size.reverse()
            if min(size)<=0 or page.get_contents() is None or not page.get_contents().get_data().strip():
                raise ValueError("Empty PDF")
            pages.append(size)
            scale = unit*(width/size[0] if width else 1)
            walk(page.get_contents(),page["/Resources"],identity)
        if not pages:
            raise ValueError("Empty PDF")
    except (PyPdfError,IndexError,TypeError,ZeroDivisionError) as exc:
        raise ValueError("Invalid PDF") from exc
    max_w = spec.get("max_width_mm")
    min_w = spec.get("min_width_mm")
    eff_pdf_w = width or pages[0][0]
    if len(pages)!=1 or (max_w is not None and eff_pdf_w>float(max_w)+1):
        findings.append(_finding("PDF_PAGE_GEOMETRY","Unexpected page count or width.","Check page size and margins."))
    if len(pages)==1 and min_w is not None and eff_pdf_w<float(min_w)-1:
        findings.append(_finding("PDF_WIDTH_BELOW_MIN",f"PDF width ({eff_pdf_w:.1f} mm) is below journal minimum ({min_w} mm).","Increase page width to meet the journal minimum."))
    if any("CMYK" in c for c in colors):
        findings.append(_finding("PDF_COLOR_MODE","Detected CMYK content.","Check the publication color workflow."))
    return dict(format="pdf",page_count=len(pages),size_mm=pages[0],images=images,color_modes=sorted(colors))


def _review_directory(
    path,
    journal,
    width,
    findings,
    *,
    check_svg_geometry=False,
    export_dir=None,
    expected_dpi=None,
    require_pptx_hash=False,
):
    if export_dir is not None:
        exp_root = Path(export_dir).resolve()
        proj_root = path.resolve()
        svg_path = path / "figure_editable.svg"
        pptx_path = path / "figure_editable.pptx"
        manifest_path = exp_root / "export_manifest.json"
        receipt = None
        if manifest_path.is_file() and manifest_path.resolve().is_relative_to(exp_root):
            try:
                loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    receipt = loaded
            except (OSError, ValueError, TypeError, RecursionError):
                receipt = None

        manifest_dpi = None
        if isinstance(receipt, dict):
            raw_dpi = receipt.get("dpi")
            if isinstance(raw_dpi, int) and not isinstance(raw_dpi, bool) and raw_dpi > 0:
                manifest_dpi = raw_dpi
        eff_export_dpi = expected_dpi or manifest_dpi or 600

        outputs = receipt.get("outputs") if isinstance(receipt, dict) and isinstance(receipt.get("outputs"), dict) else {}
        proj_manifest_path = proj_root / "export_manifest.json"
        proj_receipt = None
        if proj_manifest_path.is_file() and proj_manifest_path.resolve().is_relative_to(proj_root):
            try:
                loaded_pr = json.loads(proj_manifest_path.read_text(encoding="utf-8"))
                if isinstance(loaded_pr, dict):
                    proj_receipt = loaded_pr
            except (OSError, ValueError, TypeError, RecursionError):
                proj_receipt = None
        proj_outputs = (
            proj_receipt.get("outputs")
            if isinstance(proj_receipt, dict) and isinstance(proj_receipt.get("outputs"), dict)
            else {}
        )

        # Check root SVG/PPTX and manifest source hash consistency first
        svg_sha = hashlib.sha256(svg_path.read_bytes()).hexdigest() if (svg_path.is_file() and svg_path.resolve().is_relative_to(proj_root)) else None
        pptx_sha = hashlib.sha256(pptx_path.read_bytes()).hexdigest() if (pptx_path.is_file() and pptx_path.resolve().is_relative_to(proj_root)) else None
        proj_receipt_fresh = bool(
            isinstance(proj_receipt, dict)
            and svg_sha
            and proj_receipt.get("source_svg_sha256") == svg_sha
        )

        def _resolve_entry_dpi(entry_obj, fname_str, fallback_dpi):
            if isinstance(entry_obj, dict):
                ed = entry_obj.get("dpi")
                if isinstance(ed, int) and not isinstance(ed, bool) and ed > 0:
                    return ed
            m_dpi = re.search(r"_(\d+)dpi\.", str(fname_str), re.I)
            if m_dpi:
                return int(m_dpi.group(1))
            return fallback_dpi

        def _safe_export_file(fmt_key, fallbacks, *, allow_proj_fallback=False):
            entry = outputs.get(fmt_key)
            if isinstance(entry, dict) and isinstance(entry.get("filename"), str):
                fname = entry["filename"]
                if Path(fname).name == fname and ":" not in fname:
                    cand = exp_root / fname
                    if cand.resolve().is_relative_to(exp_root):
                        return cand, exp_root, entry, _resolve_entry_dpi(entry, fname, eff_export_dpi)
            if allow_proj_fallback and proj_receipt_fresh:
                p_entry = proj_outputs.get(fmt_key)
                if isinstance(p_entry, dict) and isinstance(p_entry.get("filename"), str):
                    fname = p_entry["filename"]
                    if Path(fname).name == fname and ":" not in fname:
                        cand = proj_root / fname
                        if cand.is_file() and cand.resolve().is_relative_to(proj_root):
                            p_dpi = proj_receipt.get("dpi")
                            eff_p_dpi = p_dpi if (isinstance(p_dpi, int) and not isinstance(p_dpi, bool) and p_dpi > 0) else 300
                            return cand, proj_root, p_entry, _resolve_entry_dpi(p_entry, fname, eff_p_dpi)
            for fb in fallbacks:
                cand = exp_root / fb
                if cand.is_file() and cand.resolve().is_relative_to(exp_root):
                    return cand, exp_root, entry if isinstance(entry, dict) else None, _resolve_entry_dpi(entry, fb, eff_export_dpi)
            return exp_root / fallbacks[0], exp_root, entry if isinstance(entry, dict) else None, eff_export_dpi

        pdf_file, pdf_bound, pdf_entry, _ = _safe_export_file("pdf", ("figure.pdf",), allow_proj_fallback=True)
        png_file, png_bound, png_entry, png_dpi = _safe_export_file(
            "png", (f"figure_{eff_export_dpi}dpi.png", "figure_300dpi.png"), allow_proj_fallback=True
        )
        tiff_file, tiff_bound, tiff_entry, tiff_dpi = _safe_export_file(
            "tiff",
            (f"figure_{eff_export_dpi}dpi.tif", f"figure_{eff_export_dpi}dpi.tiff", "figure_600dpi.tif", "figure_600dpi.tiff"),
            allow_proj_fallback=False,
        )

        if receipt is None:
            findings.append(_finding("EXPORT_MISMATCH", f"Missing or unreadable export_manifest.json in {exp_root.name}.",
                                     "Re-run scidrawing deliver to regenerate consistent 5-format exports.", "error"))
        else:
            if not svg_sha or receipt.get("source_svg_sha256") != svg_sha:
                findings.append(_finding("EXPORT_MISMATCH", "Export manifest source_svg_sha256 does not match current figure_editable.svg.",
                                         "Re-run scidrawing deliver to rebuild and re-export all formats.", "error"))
            rec_pptx_sha = receipt.get("source_pptx_sha256")
            has_rec_pptx = isinstance(rec_pptx_sha, str) and bool(rec_pptx_sha.strip())
            if require_pptx_hash:
                if not has_rec_pptx or not pptx_sha or rec_pptx_sha != pptx_sha:
                    findings.append(_finding("EXPORT_MISMATCH", "Export manifest source_pptx_sha256 is missing or does not match current figure_editable.pptx.",
                                             "Re-run scidrawing deliver to rebuild and re-export all formats.", "error"))
            elif has_rec_pptx and (not pptx_sha or rec_pptx_sha != pptx_sha):
                findings.append(_finding("EXPORT_MISMATCH", "Export manifest source_pptx_sha256 does not match current figure_editable.pptx.",
                                         "Re-run scidrawing deliver to rebuild and re-export all formats.", "error"))

        # Detect any competing/untracked stale TIFF files in export_dir
        manifest_tiff_name = tiff_entry.get("filename") if isinstance(tiff_entry, dict) else None
        if exp_root.is_dir():
            for stale_cand in sorted(exp_root.iterdir()):
                if not stale_cand.is_file():
                    continue
                if stale_cand.suffix.lower() in (".tif", ".tiff") and stale_cand.name.startswith("figure"):
                    if manifest_tiff_name is None or stale_cand.name != manifest_tiff_name:
                        findings.append(_finding(
                            "EXPORT_MISMATCH",
                            f"Untracked or stale TIFF deliverable '{stale_cand.name}' found in {exp_root.name}.",
                            "Remove stale exports and re-run scidrawing deliver.",
                            "error",
                        ))

        items = [
            ("svg", svg_path, proj_root, None, None),
            ("pptx", pptx_path, proj_root, None, None),
            ("pdf", pdf_file, pdf_bound, pdf_entry, None),
            ("png", png_file, png_bound, png_entry, png_dpi),
            ("tiff", tiff_file, tiff_bound, tiff_entry, tiff_dpi),
        ]
        reports = {}
        reviewed_files = {}
        physical = None
        for kind, f, root_bound, entry, fmt_dpi in items:
            if not f.is_file() or not f.resolve().is_relative_to(root_bound):
                findings.append(_finding("MISSING_DELIVERABLE", f.name, "Supply the missing file via scidrawing deliver.", "error"))
                continue
            if kind in ("pdf", "png", "tiff"):
                expected_sha = entry.get("sha256") if isinstance(entry, dict) else None
                actual_sha = hashlib.sha256(f.read_bytes()).hexdigest()
                if not expected_sha or actual_sha != expected_sha:
                    findings.append(_finding(
                        "EXPORT_MISMATCH",
                        f"Exported {kind.upper()} '{f.name}' hash does not match export_manifest.json (stale or tampered deliverable).",
                        "Re-run scidrawing deliver to regenerate synchronized deliverables.",
                        "error",
                    ))
            reviewed_files[kind] = str(f)
            report = review_external_figure(
                f,
                journal=journal,
                target_width_mm=width or (physical[0] if physical else None),
                check_svg_geometry=check_svg_geometry if kind == "svg" else False,
                expected_dpi=fmt_dpi,
                _standalone=False,
            )
            metrics = report["metrics"]
            reports[kind] = report
            if kind == "svg" and metrics.get("size_mm") and all(metrics["size_mm"]):
                physical = metrics["size_mm"]
            if physical and (metrics.get("pixels") or metrics.get("size_mm") and all(metrics["size_mm"])):
                if "pixels" in metrics:
                    check_dpi = fmt_dpi or (600 if kind == "tiff" else 300)
                    mismatch = any(abs(v - mm * check_dpi / 25.4) > 1.1 for v, mm in zip(metrics["pixels"], physical))
                else:
                    mismatch = any(abs(v - mm) > (1 if kind == "pdf" else .1) for v, mm in zip(metrics["size_mm"], physical))
                if mismatch:
                    findings.append(_finding("DELIVERY_SIZE_MISMATCH", f.name, "Match the physical SVG dimensions.", "error"))
            findings.extend(dict(item, file=f.name) for item in report["findings"])
        return dict(format="project", export_dir=str(exp_root), reviewed_files=reviewed_files, files=reports)

    ir_dpi = 300
    ir_file = path / "figure_ir.json"
    if ir_file.is_file() and ir_file.resolve().is_relative_to(path.resolve()):
        try:
            loaded_ir = json.loads(ir_file.read_text(encoding="utf8"))
            meta_obj = loaded_ir.get("meta") if isinstance(loaded_ir, dict) else None
            raw_ir_dpi = meta_obj.get("dpi") if isinstance(meta_obj, dict) else None
            if isinstance(raw_ir_dpi, int) and not isinstance(raw_ir_dpi, bool) and raw_ir_dpi > 0:
                ir_dpi = raw_ir_dpi
        except (OSError, ValueError, TypeError):
            pass

    png_name = f"figure_{ir_dpi}dpi.png"
    png_expected_dpi = ir_dpi
    if not (path / png_name).is_file():
        if (path / "figure_300dpi.png").is_file():
            png_name = "figure_300dpi.png"
            png_expected_dpi = 300
        elif (path / "figure.png").is_file():
            png_name = "figure.png"
            png_expected_dpi = ir_dpi

    files = {"svg":"figure_editable.svg","pptx":"figure_editable.pptx","pdf":"figure.pdf",
             "png":png_name,"tiff":"figure_600dpi.tiff"}
    # Prefer an explicitly assembled delivery. The CLI exports into exports/
    # by default, where a previous revision may still have a different TIFF.
    exp_sub_tiffs = (
        sorted(
            f"exports/{p.name}"
            for p in (path / "exports").glob("figure_*dpi.tif*")
            if p.is_file()
        )
        if (path / "exports").is_dir()
        else []
    )
    tiff_candidates = [
        f"figure_{ir_dpi}dpi.tiff",
        f"figure_{ir_dpi}dpi.tif",
        "figure_600dpi.tiff",
        "figure_600dpi.tif",
        f"exports/figure_{ir_dpi}dpi.tif",
        f"exports/figure_{ir_dpi}dpi.tiff",
        "exports/figure_600dpi.tif",
        "exports/figure_600dpi.tiff",
        *exp_sub_tiffs,
    ]
    for candidate in dict.fromkeys(tiff_candidates):
        if (path / candidate).exists():
            files["tiff"] = candidate
            break
    tiff_m = re.search(r"_(\d+)dpi\.tiff?$", files["tiff"], re.I)
    tiff_expected_dpi = int(tiff_m.group(1)) if tiff_m else 600
    reports = {}
    physical = None
    for kind,filename in files.items():
        f = path/filename
        if not f.is_file() or not f.resolve().is_relative_to(path.resolve()):
            findings.append(_finding("MISSING_DELIVERABLE",filename,"Supply the missing file. For TIFF run scidrawing export <project> --formats tiff --dpi 600.","error"))
            continue
        if filename.startswith("exports/"):
            manifest = f.with_name("export_manifest.json")
            svg = path / files["svg"]
            try:
                if not manifest.resolve().is_relative_to(path.resolve()) or "svg" not in reports:
                    raise ValueError("Missing local manifest or SVG")
                receipt = json.loads(manifest.read_text(encoding="utf8"))
                output = receipt["outputs"]["tiff"]
                current = (receipt["source_svg_sha256"] == hashlib.sha256(svg.read_bytes()).hexdigest()
                           and output["filename"] == f.name
                           and output["sha256"] == hashlib.sha256(f.read_bytes()).hexdigest())
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                current = False
            if not current:
                findings.append(_finding("EXPORT_MISMATCH", "Cannot verify the exported TIFF against this SVG.",
                                         "Run scidrawing export <project> --formats tiff --dpi 600 again.", "error"))
                continue
        kind_dpi = tiff_expected_dpi if kind == "tiff" else (png_expected_dpi if kind == "png" else None)
        report = review_external_figure(
            f,
            journal=journal,
            target_width_mm=width or (physical[0] if physical else None),
            check_svg_geometry=check_svg_geometry if kind == "svg" else False,
            expected_dpi=kind_dpi,
            _standalone=False,
        )
        metrics = report["metrics"]
        reports[kind]=report
        if kind=="svg" and metrics.get("size_mm") and all(metrics["size_mm"]):
            physical = metrics["size_mm"]
        if physical and (metrics.get("pixels") or metrics.get("size_mm") and all(metrics["size_mm"])):
            if "pixels" in metrics:
                dpi = kind_dpi or (600 if kind=="tiff" else 300)
                mismatch = any(abs(v-mm*dpi/25.4)>1.1 for v,mm in zip(metrics["pixels"],physical))
            else:
                mismatch = any(abs(v-mm)>(1 if kind=="pdf" else .1) for v,mm in zip(metrics["size_mm"],physical))
            if mismatch:
                findings.append(_finding("DELIVERY_SIZE_MISMATCH",filename,"Match the physical SVG dimensions.","error"))
        findings.extend(dict(item,file=filename) for item in report["findings"])
    return dict(format="project",files=reports)


RASTERS = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp")


def review_external_figure(
    path: Path,
    *,
    journal: str = "nature_double",
    target_width_mm: float | None = None,
    check_svg_geometry: bool = False,
    export_dir: Path | None = None,
    expected_dpi: int | None = None,
    require_pptx_hash: bool = False,
    _standalone: bool = True,
) -> dict:
    path = Path(path)
    suffix = path.suffix.lower()
    inspect = (
        (lambda p, s, w, f: _review_image(p, s, w, f, check_text_residue=_standalone, expected_dpi=expected_dpi))
        if suffix in RASTERS
        else {
            ".svg": (lambda p, s, w, f: _review_svg(p, s, w, f, check_svg_geometry=check_svg_geometry)),
            ".pptx": _review_pptx,
            ".pdf": _review_pdf,
        }.get(suffix)
    )
    findings, metrics = [], {}
    preset_spec = _resolve_review_preset(journal)
    if preset_spec is None or (target_width_mm is not None and
                               (not math.isfinite(target_width_mm) or target_width_mm <= 0)):
        findings.append(_finding("INVALID_TARGET", "Invalid review target.", "Choose a preset and a positive width.", "error"))
    elif path.is_dir():
        metrics = _review_directory(
            path,
            journal,
            target_width_mm,
            findings,
            check_svg_geometry=check_svg_geometry,
            export_dir=export_dir,
            expected_dpi=expected_dpi,
            require_pptx_hash=require_pptx_hash,
        )
    elif not path.exists():
        findings.append(_finding("FILE_NOT_FOUND", f"Figure not found: {path.name!r}.",
                                 "Check the input path relative to the current directory.", "error"))
    elif inspect is None:
        findings.append(_finding("UNSUPPORTED_FORMAT", f"Unsupported external figure extension: {suffix!r}.", "Use PNG, JPEG, TIFF, WebP, SVG, PDF, PPTX or a project directory.", "error"))
    else:
        try:
            metrics = inspect(path, preset_spec, target_width_mm, findings)
        except (OSError, ValueError, ET.ParseError, RecursionError, KeyError, OverflowError, BadZipFile, PackageNotFoundError):
            findings.append(_finding("UNREADABLE_FIGURE", "The input could not be parsed.", "Check the format and re-export the file.", "error"))
    status = "FAIL" if any(f["severity"] == "error" for f in findings) else ("WARN" if findings else "PASS")
    return {"status": status, "metrics": metrics, "findings": findings}
