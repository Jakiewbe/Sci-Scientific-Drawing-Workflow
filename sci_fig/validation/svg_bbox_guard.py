"""Chromium CDP real-glyph SVG geometry QA guard.

Measures exact browser-rendered `<text>`, `<tspan>` (including sub/superscripts
and multiline visual lines), and paired background containers (`*_bg` or direct
parent `<g>` `<rect>`/`<circle>`) via `PersistentChromePreview.eval_svg_metrics`,
mapping `getBoundingClientRect()` back to physical SVG millimeters `[0, W] x [0, H]`.

Gracefully returns `available=False` ONLY when the Chrome/Edge binary is absent
or a headless CDP session cannot be initialized.
"""
from __future__ import annotations

import json
import math
import re
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union
from xml.etree import ElementTree as ET

from sci_fig.backends.capabilities import find_chrome_bin
from sci_fig.export.chrome_session import ChromeSessionUnavailable, get_preview_chrome

# Detection tolerances (physical millimeters)
CLIP_TOLERANCE_MM: float = 0.20
OVERLAP_AXIS_MM: float = 0.25
OVERLAP_AREA_FRAC: float = 0.12
LINE_COLLISION_MM: float = 0.15
CONTAINER_OVERFLOW_MM: float = 0.20
_HORIZ_LINE_OVERLAP_MIN_MM: float = 0.05

_LEN_RE = re.compile(r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*(mm|cm|in|pt|px)?\s*$", re.IGNORECASE)


def _parse_svg_length_mm(raw: Optional[str]) -> Optional[float]:
    """Parse an SVG root width/height length into physical mm (unitless defaults to CSS px)."""
    if not raw:
        return None
    m = _LEN_RE.match(raw)
    if not m:
        return None
    val = float(m.group(1))
    if not math.isfinite(val) or val <= 0:
        return None
    unit = (m.group(2) or "px").lower()
    if unit == "mm":
        return val
    if unit == "cm":
        return val * 10.0
    if unit == "in":
        return val * 25.4
    if unit == "pt":
        return val * (25.4 / 72.0)
    if unit == "px":
        return val * (25.4 / 96.0)
    return val


def _resolve_svg_canvas_mm(
    svg_text: str,
    target_width_mm: Optional[float] = None,
) -> Tuple[float, float, Optional[List[float]]]:
    """Extract physical `(width_mm, height_mm, viewBox)` from an SVG XML string."""
    root = ET.fromstring(svg_text)
    if root.tag.rsplit("}", 1)[-1] != "svg":
        raise ValueError("SVG_INVALID_ROOT root element is not <svg>")

    vb_list: Optional[List[float]] = None
    vb_raw = (root.get("viewBox") or "").replace(",", " ").split()
    if len(vb_raw) == 4:
        parsed = [float(v) for v in vb_raw]
        if all(math.isfinite(v) for v in parsed) and parsed[2] > 0 and parsed[3] > 0:
            vb_list = parsed

    w_mm = _parse_svg_length_mm(root.get("width"))
    h_mm = _parse_svg_length_mm(root.get("height"))

    if w_mm is None or h_mm is None:
        if vb_list is not None:
            if w_mm is not None:
                h_mm = w_mm * (vb_list[3] / vb_list[2])
            elif h_mm is not None:
                w_mm = h_mm * (vb_list[2] / vb_list[3])
            else:
                w_mm, h_mm = vb_list[2], vb_list[3]
        else:
            raise ValueError("SVG_MISSING_DIMENSIONS could not resolve physical width/height or viewBox")

    if target_width_mm is not None:
        tw = float(target_width_mm)
        if not math.isfinite(tw) or tw <= 0:
            raise ValueError(f"Invalid target_width_mm: {target_width_mm!r}")
        scale = tw / w_mm
        w_mm = tw
        h_mm = h_mm * scale

    if not (math.isfinite(w_mm) and math.isfinite(h_mm) and w_mm > 0 and h_mm > 0):
        raise ValueError(f"Invalid resolved SVG physical size: ({w_mm}, {h_mm})")
    return w_mm, h_mm, vb_list


def _build_dom_measure_js(width_mm: float, height_mm: float) -> str:
    """Build the self-contained browser JS expression measuring real glyph & container rects in mm."""
    w_js = json.dumps(float(width_mm))
    h_js = json.dumps(float(height_mm))
    return f"""(() => {{
  const W = {w_js};
  const H = {h_js};
  const rootSvg = document.querySelector('body > svg') || document.querySelector('svg');
  if (!rootSvg) return {{ error: 'SVG_ROOT_NOT_FOUND' }};
  const sr = rootSvg.getBoundingClientRect();
  if (!(sr.width > 0 && sr.height > 0)) return {{ error: 'SVG_ZERO_RECT' }};
  const sx = W / sr.width;
  const sy = H / sr.height;

  const toMm = (r) => ({{
    x0: (r.left - sr.left) * sx,
    y0: (r.top - sr.top) * sy,
    x1: (r.right - sr.left) * sx,
    y1: (r.bottom - sr.top) * sy,
  }});

  const NON_RENDERED_TAGS = new Set([
    'defs', 'clippath', 'mask', 'pattern', 'marker', 'symbol', 'title', 'desc', 'metadata', 'style', 'script'
  ]);

  const isHidden = (el) => {{
    let cur = el;
    let first = true;
    while (cur && cur.nodeType === 1) {{
      const tag = (cur.tagName || '').toLowerCase();
      if (NON_RENDERED_TAGS.has(tag)) return true;
      const cs = getComputedStyle(cur);
      if (cs.display === 'none') return true;
      const op = parseFloat(cs.opacity);
      if (!Number.isNaN(op) && op <= 1e-6) return true;
      if (first && (cs.visibility === 'hidden' || cs.visibility === 'collapse')) return true;
      if (cur === rootSvg) break;
      cur = cur.parentElement;
      first = false;
    }}
    return false;
  }};

  const isHaloStrokeLayer = (textEl) => {{
    if (textEl.getAttribute('data-halo') === 'true') return true;
    const p = textEl.parentElement;
    if (p && p.getAttribute('data-text-halo') === 'true') {{
      const attrFill = (textEl.getAttribute('fill') || '').trim().toLowerCase();
      if (attrFill === 'none') return true;
    }}
    return false;
  }};

  const isElementPainted = (el) => {{
    const cs = getComputedStyle(el);
    const fill = (cs.fill || '').trim().toLowerCase();
    const stroke = (cs.stroke || '').trim().toLowerCase();
    const sw = parseFloat(cs.strokeWidth) || 0;
    const fop = cs.fillOpacity === '' ? 1 : parseFloat(cs.fillOpacity);
    const sop = cs.strokeOpacity === '' ? 1 : parseFloat(cs.strokeOpacity);
    const hasFill = Boolean(fill && fill !== 'none' && fill !== 'transparent' && (Number.isNaN(fop) || fop > 1e-6));
    const hasStroke = Boolean(stroke && stroke !== 'none' && stroke !== 'transparent' && sw > 1e-6 && (Number.isNaN(sop) || sop > 1e-6));
    return hasFill || hasStroke;
  }};

  const parseDyNumeric = (raw, refFs) => {{
    if (!raw) return null;
    const m = String(raw).trim().match(/^([+-]?(?:\\d+(?:\\.\\d*)?|\\.\\d+))\\s*(em|px|pt|mm|%)?$/i);
    if (!m) return null;
    const v = parseFloat(m[1]);
    if (!Number.isFinite(v)) return null;
    const u = (m[2] || '').toLowerCase();
    if (u === 'em') return v * refFs;
    if (u === '%') return (v / 100.0) * refFs;
    return v;
  }};

  const unionRect = (a, b) => {{
    if (!a) return b;
    if (!b) return a;
    return {{
      x0: Math.min(a.x0, b.x0),
      y0: Math.min(a.y0, b.y0),
      x1: Math.max(a.x1, b.x1),
      y1: Math.max(a.y1, b.y1),
    }};
  }};

  const rectArea = (r) => Math.max(0, r.x1 - r.x0) * Math.max(0, r.y1 - r.y0);

  // Index visible container shapes with explicit IDs for paired *_bg lookup
  const containersById = {{}};
  for (const el of rootSvg.querySelectorAll('rect[id], circle[id], ellipse[id]')) {{
    if (isHidden(el)) continue;
    const r = el.getBoundingClientRect();
    if (!(r.width > 0 && r.height > 0)) continue;
    const mm = toMm(r);
    containersById[el.id] = {{
      id: el.id,
      tag: el.tagName.toLowerCase(),
      rect: mm,
      painted: isElementPainted(el),
    }};
  }}

  const texts = [];
  let textSeq = 0;

  for (const textEl of rootSvg.querySelectorAll('text')) {{
    if (isHaloStrokeLayer(textEl)) continue;
    if (isHidden(textEl)) continue;
    const fullText = (textEl.textContent || '');
    if (!fullText.trim()) continue;
    if (!isElementPainted(textEl)) {{
      const anyPaintedTspan = Array.from(textEl.querySelectorAll('tspan')).some(
        (sp) => !isHidden(sp) && (sp.textContent || '').trim() && isElementPainted(sp)
      );
      if (!anyPaintedTspan) continue;
    }}

    const tr = textEl.getBoundingClientRect();
    if (!(tr.width > 0 && tr.height > 0)) continue;
    const textRectMm = toMm(tr);

    const parent = textEl.parentElement;
    const isHaloGroup = Boolean(parent && parent.getAttribute('data-text-halo') === 'true');
    const rawId = textEl.id || (isHaloGroup ? (parent.id || '') : '');
    const effId = rawId || ('text#' + textSeq);
    textSeq += 1;

    const extAncestor = textEl.closest('[data-external-svg="true"]');
    const inExternalSvg = Boolean(extAncestor);
    const externalSvgId = extAncestor
      ? (extAncestor.getAttribute('data-object-id') || extAncestor.id || 'external_svg')
      : '';

    const ctm = textEl.getScreenCTM();
    let axisAligned = true;
    let isRotated = false;
    let localScaleX = sx;
    let localScaleY = sy;
    let obbCorners = null;
    if (ctm) {{
      const a = ctm.a, b = ctm.b, c = ctm.c, d = ctm.d;
      const deg0or180 = Math.abs(b) < 1e-3 && Math.abs(c) < 1e-3;
      const deg90or270 = Math.abs(a) < 1e-3 && Math.abs(d) < 1e-3;
      axisAligned = deg0or180 || deg90or270;
      isRotated = !deg0or180;
      localScaleX = Math.hypot(a, b) * sx;
      localScaleY = Math.hypot(c, d) * sy;
      if (!axisAligned) {{
        try {{
          const bb = textEl.getBBox();
          const pts = [
            [bb.x, bb.y],
            [bb.x + bb.width, bb.y],
            [bb.x + bb.width, bb.y + bb.height],
            [bb.x, bb.y + bb.height],
          ];
          obbCorners = pts.map(([px, py]) => {{
            const pt = rootSvg.createSVGPoint();
            pt.x = px;
            pt.y = py;
            const tp = pt.matrixTransform(ctm);
            return [(tp.x - sr.left) * sx, (tp.y - sr.top) * sy];
          }});
        }} catch (_e) {{
          obbCorners = null;
        }}
      }}
    }}

    const parentFs = parseFloat(getComputedStyle(textEl).fontSize) || 12.0;
    const spans = [];
    let lineIdx = 0;
    let curDy = 0.0;
    let curLineY = textEl.getAttribute('y');
    let seenAnyChunk = false;

    const recordRange = (node, scriptKind) => {{
      const txt = node.nodeValue || '';
      if (!txt.trim()) return;
      seenAnyChunk = true;
      try {{
        const range = document.createRange();
        range.selectNodeContents(node);
        const rr = range.getBoundingClientRect();
        if (rr.width > 0 && rr.height > 0) {{
          spans.push({{
            text: txt,
            line: lineIdx,
            script: scriptKind,
            rect: toMm(rr),
            local_rect: null,
          }});
        }}
      }} catch (_e) {{}}
    }};

    const walkChildren = (container, inheritedScript) => {{
      for (const child of container.childNodes) {{
        if (child.nodeType === 3) {{
          recordRange(child, inheritedScript);
        }} else if (child.nodeType === 1 && child.tagName.toLowerCase() === 'tspan') {{
          if (isHidden(child)) continue;
          const hasX = child.hasAttribute('x');
          const hasY = child.hasAttribute('y');
          const rawY = child.getAttribute('y');
          const rawDy = child.getAttribute('dy');
          const spFs = parseFloat(getComputedStyle(child).fontSize) || parentFs;
          const dyNum = parseDyNumeric(rawDy, spFs);
          const ds = (child.getAttribute('data-script') || '').trim().toLowerCase();
          const bsRaw = (
            child.getAttribute('baseline-shift') ||
            (getComputedStyle(child).baselineShift || '')
          ).trim().toLowerCase();
          const isExplicitScript = (
            ds === 'sub' || ds === 'super' || bsRaw === 'sub' || bsRaw === 'super'
          );

          let startedNewLine = false;
          if (seenAnyChunk) {{
            if (hasY && (rawY !== curLineY || hasX)) {{
              startedNewLine = true;
            }} else if (hasX && dyNum !== null && Math.abs(dyNum) > 1e-6 && !isExplicitScript) {{
              startedNewLine = true;
            }}
          }}
          if (startedNewLine) {{
            lineIdx += 1;
            curDy = 0.0;
            if (hasY) curLineY = rawY;
          }} else if (dyNum !== null) {{
            curDy = Math.round((curDy + dyNum) * 1000) / 1000;
          }}

          let scriptKind = inheritedScript;
          if (ds === 'sub' || ds === 'super') {{
            scriptKind = ds;
          }} else if (bsRaw === 'sub' || bsRaw === 'super') {{
            scriptKind = bsRaw;
          }} else if (Math.abs(curDy) > 1e-4 && (spFs < parentFs * 0.88 || Math.abs(curDy) > 0.15)) {{
            scriptKind = curDy > 0 ? 'sub' : 'super';
          }} else if (Math.abs(curDy) <= 1e-4) {{
            scriptKind = null;
          }}

          const hasChildTspan = Array.from(child.children).some(
            (c) => c.tagName.toLowerCase() === 'tspan'
          );
          if (hasChildTspan) {{
            walkChildren(child, scriptKind);
          }} else {{
            const spText = child.textContent || '';
            if (spText.trim()) {{
              seenAnyChunk = true;
              const spr = child.getBoundingClientRect();
              if (spr.width > 0 && spr.height > 0) {{
                let localRect = null;
                if (isRotated) {{
                  try {{
                    const sbb = child.getBBox();
                    localRect = {{
                      x0: sbb.x * localScaleX,
                      y0: sbb.y * localScaleY,
                      x1: (sbb.x + sbb.width) * localScaleX,
                      y1: (sbb.y + sbb.height) * localScaleY,
                    }};
                  }} catch (_e) {{
                    localRect = null;
                  }}
                }}
                spans.push({{
                  text: spText,
                  line: lineIdx,
                  script: scriptKind,
                  rect: toMm(spr),
                  local_rect: localRect,
                }});
              }}
            }}
          }}
        }}
      }}
    }};

    walkChildren(textEl, null);

    // Union of <text> rect and all visible <tspan> rects (guarantees protruding scripts are captured)
    let glyphRect = textRectMm;
    for (const sp of spans) {{
      glyphRect = unionRect(glyphRect, sp.rect);
    }}

    // Resolve paired background container
    let container = null;
    if (rawId) {{
      const candidates = [rawId + '_bg'];
      if (rawId.endsWith('_text') && rawId.length > 5) {{
        candidates.push(rawId.slice(0, -5) + '_bg');
      }}
      const lblMatch = rawId.match(/^(.+)_label\\d+$/);
      if (lblMatch) {{
        candidates.push(lblMatch[1] + '_bg');
      }}
      for (const cid of candidates) {{
        if (containersById[cid]) {{
          container = {{
            id: containersById[cid].id,
            tag: containersById[cid].tag,
            rect: containersById[cid].rect,
            source: 'id_bg',
          }};
          break;
        }}
      }}
    }}

    // Fallback: guarded direct parent <g> containing a single <rect>/<circle> and single <text>
    if (!container && !inExternalSvg) {{
      const hostEl = isHaloGroup ? parent : textEl;
      const parentG = hostEl.parentElement;
      if (
        parentG &&
        parentG.tagName.toLowerCase() === 'g' &&
        !(parentG.id || '').startsWith('layer_') &&
        parentG.getAttribute('data-text-halo') !== 'true' &&
        parentG.getAttribute('data-external-svg') !== 'true'
      ) {{
        let directTexts = 0;
        const directShapes = [];
        for (const ch of parentG.children) {{
          const ctag = ch.tagName.toLowerCase();
          if (ctag === 'text') {{
            if (!isHaloStrokeLayer(ch) && !isHidden(ch) && (ch.textContent || '').trim()) {{
              directTexts += 1;
            }}
          }} else if (ctag === 'g' && ch.getAttribute('data-text-halo') === 'true') {{
            if (!isHidden(ch) && (ch.textContent || '').trim()) {{
              directTexts += 1;
            }}
          }} else if ((ctag === 'rect' || ctag === 'circle') && !isHidden(ch) && isElementPainted(ch)) {{
            const cr = ch.getBoundingClientRect();
            if (cr.width > 0 && cr.height > 0) {{
              const cm = toMm(cr);
              if (rectArea(cm) <= 0.80 * W * H) {{
                directShapes.push({{ el: ch, tag: ctag, rect: cm }});
              }}
            }}
          }}
        }}
        if (directTexts === 1 && directShapes.length === 1) {{
          const sh = directShapes[0];
          const cx = 0.5 * (glyphRect.x0 + glyphRect.x1);
          const cy = 0.5 * (glyphRect.y0 + glyphRect.y1);
          if (cx >= sh.rect.x0 && cx <= sh.rect.x1 && cy >= sh.rect.y0 && cy <= sh.rect.y1) {{
            container = {{
              id: sh.el.id || ((parentG.id || effId) + '_' + sh.tag),
              tag: sh.tag,
              rect: sh.rect,
              source: 'parent_group',
            }};
          }}
        }}
      }}
    }}

    texts.push({{
      id: effId,
      raw_id: rawId,
      text: fullText.trim(),
      rect: glyphRect,
      text_rect: textRectMm,
      spans: spans,
      line_count: lineIdx + 1,
      is_halo_group: isHaloGroup,
      in_external_svg: inExternalSvg,
      external_svg_id: externalSvgId,
      axis_aligned: axisAligned,
      is_rotated: isRotated,
      obb: obbCorners,
      container: container,
    }});
  }}

  return {{
    canvas_mm: [W, H],
    svg_rect_px: [sr.width, sr.height],
    texts: texts,
  }};
}})()"""


def _round_rect(r: Dict[str, float]) -> Dict[str, float]:
    return {
        "x0": round(float(r["x0"]), 3),
        "y0": round(float(r["y0"]), 3),
        "x1": round(float(r["x1"]), 3),
        "y1": round(float(r["y1"]), 3),
    }


def _rect_poly(r: Dict[str, float]) -> List[Tuple[float, float]]:
    return [
        (float(r["x0"]), float(r["y0"])),
        (float(r["x1"]), float(r["y0"])),
        (float(r["x1"]), float(r["y1"])),
        (float(r["x0"]), float(r["y1"])),
    ]


def _convex_polys_intersect(
    poly_a: Sequence[Tuple[float, float]],
    poly_b: Sequence[Tuple[float, float]],
    min_penetration: float = 0.0,
) -> bool:
    """2D Separating Axis Theorem intersection check for convex polygons."""
    for poly in (poly_a, poly_b):
        n = len(poly)
        for i in range(n):
            x1, y1 = poly[i]
            x2, y2 = poly[(i + 1) % n]
            nx, ny = -(y2 - y1), (x2 - x1)
            norm = math.hypot(nx, ny)
            if norm <= 1e-12:
                continue
            nx /= norm
            ny /= norm
            proj_a = [p[0] * nx + p[1] * ny for p in poly_a]
            proj_b = [p[0] * nx + p[1] * ny for p in poly_b]
            overlap = min(max(proj_a), max(proj_b)) - max(min(proj_a), min(proj_b))
            if overlap <= min_penetration:
                return False
    return True


def _short_text(value: str, limit: int = 40) -> str:
    clean = " ".join(str(value).split())
    return clean if len(clean) <= limit else (clean[: limit - 1] + "…")


def measure_svg_text_geometry(
    svg_source: Union[str, Path],
    *,
    target_width_mm: Optional[float] = None,
    timeout_sec: float = 15.0,
) -> Dict[str, Any]:
    """Measure real rendered SVG glyph & container bboxes via persistent headless Chrome CDP.

    Accepts either an SVG `Path` or an SVG XML string. Returns `available=False` ONLY when
    no Chrome/Edge binary is found or the persistent CDP session cannot be initialized.
    """
    if isinstance(svg_source, Path):
        svg_text = svg_source.read_text(encoding="utf-8")
    elif isinstance(svg_source, str) and not svg_source.lstrip().startswith("<") and Path(svg_source).is_file():
        svg_text = Path(svg_source).read_text(encoding="utf-8")
    else:
        svg_text = str(svg_source)

    w_mm, h_mm, view_box = _resolve_svg_canvas_mm(svg_text, target_width_mm=target_width_mm)

    chrome_bin = find_chrome_bin()
    if chrome_bin is None:
        return {
            "available": False,
            "reason": "Headless Chrome/Edge binary not found.",
            "canvas_mm": [round(w_mm, 3), round(h_mm, 3)],
            "view_box": view_box,
            "texts": [],
            "elapsed_ms": 0.0,
        }

    js_expr = _build_dom_measure_js(w_mm, h_mm)
    t0 = time.perf_counter()
    try:
        sess = get_preview_chrome(chrome_bin=chrome_bin)
        raw = sess.eval_svg_metrics(
            svg_text,
            w_mm,
            h_mm,
            js_expr,
            timeout_sec=timeout_sec,
        )
    except ChromeSessionUnavailable as exc:
        return {
            "available": False,
            "reason": str(exc),
            "canvas_mm": [round(w_mm, 3), round(h_mm, 3)],
            "view_box": view_box,
            "texts": [],
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    if not isinstance(raw, dict) or "error" in raw:
        err = raw.get("error") if isinstance(raw, dict) else f"unexpected payload {type(raw).__name__}"
        raise RuntimeError(f"SVG_BBOX_MEASURE_FAILED: {err}")

    return {
        "available": True,
        "canvas_mm": [round(w_mm, 3), round(h_mm, 3)],
        "view_box": view_box,
        "svg_rect_px": raw.get("svg_rect_px"),
        "texts": raw.get("texts") or [],
        "elapsed_ms": round(elapsed_ms, 2),
    }


def analyze_svg_text_geometry(
    measurement: Dict[str, Any],
    *,
    clip_tolerance_mm: float = CLIP_TOLERANCE_MM,
    overlap_axis_mm: float = OVERLAP_AXIS_MM,
    overlap_area_frac: float = OVERLAP_AREA_FRAC,
    line_collision_mm: float = LINE_COLLISION_MM,
    container_overflow_mm: float = CONTAINER_OVERFLOW_MM,
) -> List[Dict[str, Any]]:
    """Run deterministic geometry QA checks on physical-mm browser measurements."""
    if not measurement.get("available"):
        return []

    canvas = measurement.get("canvas_mm") or [0.0, 0.0]
    w_mm, h_mm = float(canvas[0]), float(canvas[1])
    texts: List[Dict[str, Any]] = list(measurement.get("texts") or [])
    findings: List[Dict[str, Any]] = []

    # 1. Canvas clipping (`SVG_TEXT_CLIPPED_CANVAS`)
    for t in texts:
        r = t["rect"]
        sides: Dict[str, float] = {}
        left_out = max(0.0, -float(r["x0"]))
        top_out = max(0.0, -float(r["y0"]))
        right_out = max(0.0, float(r["x1"]) - w_mm)
        bottom_out = max(0.0, float(r["y1"]) - h_mm)
        if left_out > clip_tolerance_mm:
            sides["left"] = round(left_out, 3)
        if top_out > clip_tolerance_mm:
            sides["top"] = round(top_out, 3)
        if right_out > clip_tolerance_mm:
            sides["right"] = round(right_out, 3)
        if bottom_out > clip_tolerance_mm:
            sides["bottom"] = round(bottom_out, 3)

        clipped_scripts: List[Dict[str, Any]] = []
        for sp in t.get("spans") or []:
            sr = sp.get("rect")
            if not sr:
                continue
            sp_out = max(
                max(0.0, -float(sr["x0"])),
                max(0.0, -float(sr["y0"])),
                max(0.0, float(sr["x1"]) - w_mm),
                max(0.0, float(sr["y1"]) - h_mm),
            )
            if sp_out > clip_tolerance_mm and sp.get("script") in ("sub", "super"):
                clipped_scripts.append({
                    "text": sp.get("text", ""),
                    "script": sp.get("script"),
                    "protrusion_mm": round(sp_out, 3),
                })

        if sides:
            max_out = max(sides.values())
            side_desc = ", ".join(f"{k}={v:.2f} mm" for k, v in sides.items())
            script_note = (
                f" (including script spans {[s['text'] for s in clipped_scripts]})"
                if clipped_scripts
                else ""
            )
            findings.append({
                "code": "SVG_TEXT_CLIPPED_CANVAS",
                "severity": "error",
                "target_id": t["id"],
                "message": (
                    f"Text '{_short_text(t['text'])}' (id={t['id']!r}) extends outside canvas "
                    f"[0, {w_mm:.1f}]x[0, {h_mm:.1f}] mm by {side_desc}{script_note}."
                ),
                "suggested_action": (
                    "Move the label inward, enlarge canvas margins, or add safe sub/superscript clearance."
                ),
                "details": {
                    "target_id": t["id"],
                    "text": t["text"],
                    "bbox_mm": _round_rect(r),
                    "canvas_mm": [round(w_mm, 3), round(h_mm, 3)],
                    "protrusion_mm": sides,
                    "max_protrusion_mm": round(max_out, 3),
                    "clipped_scripts": clipped_scripts,
                },
            })

    # 2. Container overflow (`SVG_TEXT_OVERFLOWS_CONTAINER`)
    for t in texts:
        cont = t.get("container")
        if not cont or not cont.get("rect"):
            continue
        r = t["rect"]
        c = cont["rect"]
        sides = {}
        left_out = max(0.0, float(c["x0"]) - float(r["x0"]))
        top_out = max(0.0, float(c["y0"]) - float(r["y0"]))
        right_out = max(0.0, float(r["x1"]) - float(c["x1"]))
        bottom_out = max(0.0, float(r["y1"]) - float(c["y1"]))
        if left_out > container_overflow_mm:
            sides["left"] = round(left_out, 3)
        if top_out > container_overflow_mm:
            sides["top"] = round(top_out, 3)
        if right_out > container_overflow_mm:
            sides["right"] = round(right_out, 3)
        if bottom_out > container_overflow_mm:
            sides["bottom"] = round(bottom_out, 3)

        if sides:
            max_out = max(sides.values())
            side_desc = ", ".join(f"{k}={v:.2f} mm" for k, v in sides.items())
            findings.append({
                "code": "SVG_TEXT_OVERFLOWS_CONTAINER",
                "severity": "warning",
                "target_id": t["id"],
                "message": (
                    f"Text '{_short_text(t['text'])}' (id={t['id']!r}) protrudes outside paired "
                    f"container '{cont['id']}' by {side_desc}."
                ),
                "suggested_action": (
                    "Widen/enlarge the background container or pad_mm to accommodate real CJK/sub/superscript glyph extents."
                ),
                "details": {
                    "target_id": t["id"],
                    "container_id": cont["id"],
                    "container_source": cont.get("source"),
                    "text": t["text"],
                    "bbox_mm": _round_rect(r),
                    "container_bbox_mm": _round_rect(c),
                    "protrusion_mm": sides,
                    "max_overflow_mm": round(max_out, 3),
                },
            })

    # 3. Multiline script/line collision (`SVG_SCRIPT_LINE_COLLISION`)
    for t in texts:
        spans = t.get("spans") or []
        if not spans:
            continue
        lines_map: Dict[int, List[Dict[str, Any]]] = {}
        for sp in spans:
            ln = int(sp.get("line", 0))
            lines_map.setdefault(ln, []).append(sp)
        if len(lines_map) < 2:
            continue

        use_local = bool(t.get("is_rotated")) and all(sp.get("local_rect") is not None for sp in spans)
        rect_key = "local_rect" if use_local else "rect"

        ordered_lines = sorted(lines_map.items(), key=lambda kv: kv[0])
        for idx in range(len(ordered_lines) - 1):
            ln_a, spans_a = ordered_lines[idx]
            ln_b, spans_b = ordered_lines[idx + 1]
            worst: Optional[Tuple[float, float, Dict[str, Any], Dict[str, Any]]] = None
            for sa in spans_a:
                ra = sa.get(rect_key)
                if not ra:
                    continue
                for sb in spans_b:
                    rb = sb.get(rect_key)
                    if not rb:
                        continue
                    hx = min(float(ra["x1"]), float(rb["x1"])) - max(float(ra["x0"]), float(rb["x0"]))
                    if hx <= _HORIZ_LINE_OVERLAP_MIN_MM:
                        continue
                    vy = min(float(ra["y1"]), float(rb["y1"])) - max(float(ra["y0"]), float(rb["y0"]))
                    if vy > line_collision_mm:
                        if worst is None or vy > worst[0]:
                            worst = (vy, hx, sa, sb)
            if worst is not None:
                vy, hx, sa, sb = worst
                findings.append({
                    "code": "SVG_SCRIPT_LINE_COLLISION",
                    "severity": "warning",
                    "target_id": t["id"],
                    "message": (
                        f"Multiline text '{_short_text(t['text'])}' (id={t['id']!r}) line {ln_a} "
                        f"('{_short_text(sa['text'], 16)}') collides vertically with line {ln_b} "
                        f"('{_short_text(sb['text'], 16)}') by {vy:.2f} mm (horiz overlap {hx:.2f} mm)."
                    ),
                    "suggested_action": (
                        "Increase line_spacing (e.g. >= 1.32 when adjacent lines contain subscripts/superscripts)."
                    ),
                    "details": {
                        "target_id": t["id"],
                        "text": t["text"],
                        "line_a": ln_a,
                        "line_b": ln_b,
                        "span_a": {"text": sa["text"], "script": sa.get("script"), "bbox_mm": _round_rect(sa[rect_key])},
                        "span_b": {"text": sb["text"], "script": sb.get("script"), "bbox_mm": _round_rect(sb[rect_key])},
                        "vertical_overlap_mm": round(vy, 3),
                        "horizontal_overlap_mm": round(hx, 3),
                    },
                })

    # 4. Pairwise visible `<text>` overlap (`SVG_TEXT_OVERLAP`)
    indexed = sorted(texts, key=lambda item: float(item["rect"]["x0"]))
    n_texts = len(indexed)
    for i in range(n_texts):
        ta = indexed[i]
        ra = ta["rect"]
        area_a = max(0.0, float(ra["x1"]) - float(ra["x0"])) * max(0.0, float(ra["y1"]) - float(ra["y0"]))
        if area_a <= 1e-6:
            continue
        for j in range(i + 1, n_texts):
            tb = indexed[j]
            rb = tb["rect"]
            if float(rb["x0"]) >= float(ra["x1"]) - overlap_axis_mm:
                break
            # Skip internal clutter inside the same nested third-party external SVG panel
            if (
                ta.get("in_external_svg")
                and tb.get("in_external_svg")
                and ta.get("external_svg_id") == tb.get("external_svg_id")
            ):
                continue

            ox = min(float(ra["x1"]), float(rb["x1"])) - max(float(ra["x0"]), float(rb["x0"]))
            if ox <= overlap_axis_mm:
                continue
            oy = min(float(ra["y1"]), float(rb["y1"])) - max(float(ra["y0"]), float(rb["y0"]))
            if oy <= overlap_axis_mm:
                continue

            area_b = max(0.0, float(rb["x1"]) - float(rb["x0"])) * max(0.0, float(rb["y1"]) - float(rb["y0"]))
            min_area = min(area_a, area_b)
            if min_area <= 1e-6:
                continue
            frac = (ox * oy) / min_area
            if frac <= overlap_area_frac:
                continue

            # For oblique rotated labels, verify actual oriented bounding boxes intersect
            if not ta.get("axis_aligned", True) or not tb.get("axis_aligned", True):
                poly_a = [tuple(p) for p in ta["obb"]] if ta.get("obb") else _rect_poly(ra)
                poly_b = [tuple(p) for p in tb["obb"]] if tb.get("obb") else _rect_poly(rb)
                if not _convex_polys_intersect(poly_a, poly_b, min_penetration=overlap_axis_mm):
                    continue

            findings.append({
                "code": "SVG_TEXT_OVERLAP",
                "severity": "warning",
                "target_id": f"{ta['id']}<->{tb['id']}",
                "message": (
                    f"Text '{_short_text(ta['text'], 24)}' (id={ta['id']!r}) overlaps "
                    f"'{_short_text(tb['text'], 24)}' (id={tb['id']!r}) by "
                    f"{ox:.2f}x{oy:.2f} mm ({frac * 100:.1f}% of smaller box)."
                ),
                "suggested_action": (
                    "Separate the two labels or use elbow_callout / label_offset_mm to resolve the collision."
                ),
                "details": {
                    "target_a": ta["id"],
                    "target_b": tb["id"],
                    "text_a": ta["text"],
                    "text_b": tb["text"],
                    "bbox_a_mm": _round_rect(ra),
                    "bbox_b_mm": _round_rect(rb),
                    "overlap_x_mm": round(ox, 3),
                    "overlap_y_mm": round(oy, 3),
                    "overlap_area_frac": round(frac, 4),
                },
            })

    return findings


def audit_svg_geometry(
    svg_source: Union[str, Path],
    *,
    target_width_mm: Optional[float] = None,
    timeout_sec: float = 15.0,
    clip_tolerance_mm: float = CLIP_TOLERANCE_MM,
    overlap_axis_mm: float = OVERLAP_AXIS_MM,
    overlap_area_frac: float = OVERLAP_AREA_FRAC,
    line_collision_mm: float = LINE_COLLISION_MM,
    container_overflow_mm: float = CONTAINER_OVERFLOW_MM,
) -> Dict[str, Any]:
    """Run real-glyph Chromium CDP geometry QA on an SVG file or markup string."""
    meas = measure_svg_text_geometry(
        svg_source,
        target_width_mm=target_width_mm,
        timeout_sec=timeout_sec,
    )
    if not meas.get("available"):
        return {
            "available": False,
            "checked": False,
            "status": "SKIPPED",
            "reason": meas.get("reason", "Chrome unavailable"),
            "canvas_mm": meas.get("canvas_mm", [0.0, 0.0]),
            "text_count": 0,
            "tspan_count": 0,
            "container_pairs": 0,
            "elapsed_ms": meas.get("elapsed_ms", 0.0),
            "finding_counts": {},
            "findings": [],
        }

    findings = analyze_svg_text_geometry(
        meas,
        clip_tolerance_mm=clip_tolerance_mm,
        overlap_axis_mm=overlap_axis_mm,
        overlap_area_frac=overlap_area_frac,
        line_collision_mm=line_collision_mm,
        container_overflow_mm=container_overflow_mm,
    )
    texts = meas.get("texts") or []
    tspan_count = sum(len(t.get("spans") or []) for t in texts)
    container_pairs = sum(1 for t in texts if t.get("container"))
    counts = Counter(f["code"] for f in findings)
    if any(f["severity"] == "error" for f in findings):
        status = "FAIL"
    elif findings:
        status = "WARN"
    else:
        status = "PASS"

    return {
        "available": True,
        "checked": True,
        "status": status,
        "canvas_mm": meas["canvas_mm"],
        "text_count": len(texts),
        "tspan_count": tspan_count,
        "container_pairs": container_pairs,
        "elapsed_ms": meas["elapsed_ms"],
        "finding_counts": dict(sorted(counts.items())),
        "findings": findings,
    }
