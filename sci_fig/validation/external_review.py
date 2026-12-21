"""Static, read-only review of finished figures. No project or renderer required."""
from __future__ import annotations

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

from sci_fig.compositor.chem_text import ALLOWED_FONT_FAMILIES, CJK_FONT_FAMILIES
from sci_fig.validation.color_audit import delta_e_lab, simulate_cvd_hex, wcag_contrast_ratio
from sci_fig.validation.publication_audit import (
    JOURNAL_PRESETS, _extract_pptx_run_font_name, _extract_pptx_run_font_pt,
    _get_svg_prop, _is_svg_element_hidden, _iter_pptx_shapes, _parse_svg_font_size_user,
    _parse_svg_length_mm, _parse_svg_transform_mat2, _mat2_mul,
)

PRESETS = {**JOURNAL_PRESETS, "thesis_a4": {"max_width_mm": 150, "rec_font_pt": 8},
           "slide_16x9": {"max_width_mm": 338.67, "rec_font_pt": 8}}


def _finding(code, message, action, severity="warning"):
    return {"code": code, "severity": severity, "message": message, "suggested_action": action}


def _check_ppi(ppi, findings, name):
    if ppi < 300:
        findings.append(_finding("EFFECTIVE_PPI_BELOW_FLOOR", f"{name} yields {ppi:.1f} PPI at its target size.",
                                 "Increase the source pixel count or reduce the print width."))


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


def _review_image(path, spec, width, findings):
    with Image.open(path) as source:
        dpi = source.info.get("dpi")
        im = ImageOps.exif_transpose(source)
        pixels = list(im.size)
        ppi = im.width * 25.4 / (width or spec["max_width_mm"])
        _check_ppi(ppi, findings, "Raster")
        im.thumbnail((1024, 1024))
        rgba = im.convert("RGBA")
        rgb = Image.new("RGB", im.size, "white")
        rgb.paste(rgba, mask=rgba.getchannel("A"))
    data = np.asarray(rgb, dtype=np.int16)
    border = np.concatenate((data[0], data[-1], data[:,0], data[:,-1]))
    bg = np.median(border, axis=0).astype(int)
    mask = np.max(np.abs(data-bg), axis=2) > 12
    ys, xs = np.nonzero(mask)
    margin = contrast = None
    occupancy = 0
    if xs.size:
        margin = min(int(xs.min()), int(ys.min()), im.width-1-int(xs.max()), im.height-1-int(ys.max()))
        occupancy = ((int(xs.max()-xs.min())+1)*(int(ys.max()-ys.min())+1))/(im.width*im.height)
        if margin <= 1:
            findings.append(_finding("EDGE_CLIPPED", "Foreground reaches the edge.", "Inspect for clipping or increase margins."))
        if occupancy < .06:
            findings.append(_finding("EXCESSIVE_WHITESPACE", "The foreground occupies under 6% of the frame.", "Tighten the canvas."))
        fg = np.median(data[mask], axis=0).astype(int)
        contrast = wcag_contrast_ratio("#%02x%02x%02x" % tuple(fg), "#%02x%02x%02x" % tuple(bg))
        if contrast < 1.5:
            findings.append(_finding("LOW_CONTRAST", "Median foreground and estimated background have low contrast.",
                                     "Check text and boundaries on both white and grey."))
    quant = rgb.quantize(colors=12)
    pal = quant.getpalette()
    colors = ["#%02x%02x%02x" % tuple(pal[3*i:3*i+3]) for n,i in sorted(quant.getcolors(), reverse=True)
              if n >= .003*im.width*im.height]
    return {"format": "raster", "pixels": pixels, "declared_dpi": dpi,
            "target_width_mm": width or spec["max_width_mm"], "effective_ppi": round(ppi, 2),
            "sample_pixels": list(im.size), "edge_margin_sample_px": margin, "foreground_bbox_fraction": round(occupancy, 4),
            "foreground_background_contrast": round(contrast, 2) if contrast is not None else None,
            **_palette(colors, findings)}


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


def _review_pptx(path, spec, width, findings):
    prs = Presentation(path)
    fonts, sizes, images, pages = set(), [], [], []
    scale = width / (prs.slide_width/36000) if width else 1
    for page, slide in enumerate(prs.slides, 1):
        texts = vectors = 0
        page_images = []
        for sh, sx, sy in _iter_pptx_shapes(slide.shapes):
            if sh.has_text_frame and sh.text.strip():
                texts += 1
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
            _check_ppi(ppi, findings, f"Slide {page}, picture {len(page_images)}")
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
    return {"format": "pptx", "slides": len(pages), "pages": pages, "images": images,
            "native_text_shapes": sum(p["native_text_shapes"] for p in pages),
            "native_vector_shapes": sum(p["native_vector_shapes"] for p in pages), **_typography(fonts, sizes, spec, findings)}


def _review_svg(path, spec, width, findings):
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
    if w and w > spec["max_width_mm"]+.5 and not width:
        findings.append(_finding("SVG_WIDTH_EXCEEDED", "SVG exceeds the selected column.", "Check the final print size."))
    mm = (width or w or spec["max_width_mm"])/vb[2]
    if w and h:
        mm = min(w/vb[2], h/vb[3]) * (width/w if width else 1)
    fonts, sizes, colors = set(), [], Counter()
    tags = Counter()
    external = False
    for el in root.iter():
        for key, val in el.attrib.items():
            if key.rsplit("}", 1)[-1] in ("href", "src") and not val.strip().startswith(("#", "data:")):
                external = True
        style = (el.get("style") or "") + (el.text or "" if el.tag.endswith("style") else "")
        if re.search(r"@import|url\(\s*['\"]?(?:https?:|file:|//|\.\.?/)", style, re.I):
            external = True
        for key in ("fill", "stroke", "filter", "clip-path", "mask"):
            value = _get_svg_prop(el, key) or ""
            if "url(" in value and not re.match(r"""url\(\s*['"]?#""", value):
                external = True
    if external:
        findings.append(_finding("SVG_EXTERNAL_LINK", "External reference detected.", "Embed the asset or use a local fragment.", "error"))

    def visit(el, parent_size, family, matrix):
        tag = el.tag.rsplit("}", 1)[-1]
        if tag in ("defs", "metadata", "script", "style") or _is_svg_element_hidden(el):
            return
        tags[tag] += 1
        matrix = _mat2_mul(matrix, _parse_svg_transform_mat2(el.get("transform")))
        size = _parse_svg_font_size_user(_get_svg_prop(el, "font-size"), parent_size)
        size = parent_size if size is None else size
        family = _get_svg_prop(el, "font-family") or family
        for prop in ("stroke", "fill"):
            color = _get_svg_prop(el, prop)
            if color:
                try:
                    colors["#%02x%02x%02x" % ImageColor.getrgb(color)[:3]] += 1
                except ValueError:
                    continue
        if tag in ("text", "tspan") and ((el.text or "").strip() or any((c.tail or "").strip() for c in el)):
            if _get_svg_prop(el, "baseline-shift") not in ("sub", "super"):
                sizes.append(size*mm*72/25.4*min(math.hypot(*matrix[:2]), math.hypot(*matrix[2:])))
            fonts.update(f.strip().strip("'\"") for f in family.split(",")
                         if f.strip() and f.strip() not in {"serif", "sans-serif", "monospace"})
        for child in el:
            visit(child, size, family, matrix)
    visit(root, 16, "", (1,0,0,1))
    if not sizes:
        findings.append(_finding("SVG_NO_LIVE_TEXT", "No visible live text. Paths may include outlined labels.",
                                 "Check labels in the source editor before delivery."))
    return {"format": "svg", "view_box": vb, "size_mm": [w, h], "text_count": tags["text"],
            "path_count": tags["path"], "image_count": tags["image"], "external_links": external,
            **_typography(fonts, sizes, spec, findings), **_palette([c for c,_ in colors.most_common()], findings)}


RASTERS = (".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp")


def review_external_figure(path: Path, *, journal: str = "nature_double", target_width_mm: float | None = None) -> dict:
    path = Path(path)
    suffix = path.suffix.lower()
    inspect = _review_image if suffix in RASTERS else {".svg": _review_svg, ".pptx": _review_pptx}.get(suffix)
    findings, metrics = [], {}
    if journal not in PRESETS or (target_width_mm is not None and
                                  (not math.isfinite(target_width_mm) or target_width_mm <= 0)):
        findings.append(_finding("INVALID_TARGET", "Invalid review target.", "Choose a preset and a positive width.", "error"))
    elif inspect is None:
        findings.append(_finding("UNSUPPORTED_FORMAT", "Unsupported external figure.", "Use PNG, JPEG, TIFF, WebP, SVG or PPTX.", "error"))
    else:
        try:
            metrics = inspect(path, PRESETS[journal], target_width_mm, findings)
        except (OSError, ValueError, ET.ParseError, RecursionError, KeyError, OverflowError, BadZipFile, PackageNotFoundError):
            findings.append(_finding("UNREADABLE_FIGURE", "The input could not be parsed.", "Check the format and re-export the file.", "error"))
    status = "FAIL" if any(f["severity"] == "error" for f in findings) else ("WARN" if findings else "PASS")
    return {"status": status, "metrics": metrics, "findings": findings}
