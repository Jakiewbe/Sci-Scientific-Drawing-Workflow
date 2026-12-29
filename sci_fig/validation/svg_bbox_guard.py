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

  const getLocalRadiiUser = (el, tag, bb) => {{
    if (tag === 'circle' || tag === 'ellipse') {{
      return [bb.width * 0.5, bb.height * 0.5];
    }}
    if (tag !== 'rect') return [0, 0];
    const hasRx = el.hasAttribute('rx');
    const hasRy = el.hasAttribute('ry');
    let rxU = hasRx ? (el.rx && el.rx.baseVal ? el.rx.baseVal.value : 0) : null;
    let ryU = hasRy ? (el.ry && el.ry.baseVal ? el.ry.baseVal.value : 0) : null;
    if ((rxU === null || Number.isNaN(rxU)) && (ryU === null || Number.isNaN(ryU))) {{
      const cs = getComputedStyle(el);
      const crx = parseFloat(cs.rx);
      const cry = parseFloat(cs.ry);
      if (Number.isFinite(crx) && crx > 0) rxU = crx;
      if (Number.isFinite(cry) && cry > 0) ryU = cry;
    }}
    if (rxU === null && ryU !== null) rxU = ryU;
    if (ryU === null && rxU !== null) ryU = rxU;
    rxU = Math.max(0, Math.min(Number(rxU) || 0, bb.width * 0.5));
    ryU = Math.max(0, Math.min(Number(ryU) || 0, bb.height * 0.5));
    return [rxU, ryU];
  }};

  const buildContainerGeom = (el, tag) => {{
    const r = el.getBoundingClientRect();
    if (!(r.width > 0 && r.height > 0)) return null;
    const mm = toMm(r);
    const wMm = Math.max(0, mm.x1 - mm.x0);
    const hMm = Math.max(0, mm.y1 - mm.y0);
    let rxMm = (tag === 'circle' || tag === 'ellipse') ? wMm * 0.5 : 0;
    let ryMm = (tag === 'circle' || tag === 'ellipse') ? hMm * 0.5 : 0;
    let localBox = null;
    let mmToLocal = null;
    let isRotatedCont = false;
    try {{
      const bb = el.getBBox();
      if (bb.width > 0 && bb.height > 0) {{
        const [rxU, ryU] = getLocalRadiiUser(el, tag, bb);
        if (tag === 'rect') {{
          rxMm = (rxU / bb.width) * wMm;
          ryMm = (ryU / bb.height) * hMm;
        }}
        const ctm = el.getScreenCTM();
        if (ctm) {{
          const det = ctm.a * ctm.d - ctm.b * ctm.c;
          const scaleX = Math.hypot(ctm.a * sx, ctm.b * sy);
          const scaleY = Math.hypot(ctm.c * sx, ctm.d * sy);
          if (Math.abs(det) > 1e-9 && scaleX > 1e-9 && scaleY > 1e-9) {{
            const inv = ctm.inverse();
            const deg0or180 = Math.abs(ctm.b) < 1e-3 && Math.abs(ctm.c) < 1e-3;
            isRotatedCont = !deg0or180;
            localBox = {{
              x0: bb.x * scaleX,
              y0: bb.y * scaleY,
              x1: (bb.x + bb.width) * scaleX,
              y1: (bb.y + bb.height) * scaleY,
              rx_mm: rxU * scaleX,
              ry_mm: ryU * scaleY,
            }};
            mmToLocal = [
              (inv.a / sx) * scaleX,
              (inv.b / sx) * scaleY,
              (inv.c / sy) * scaleX,
              (inv.d / sy) * scaleY,
              (inv.a * sr.left + inv.c * sr.top + inv.e) * scaleX,
              (inv.b * sr.left + inv.d * sr.top + inv.f) * scaleY,
            ];
          }}
        }}
      }}
    }} catch (_e) {{
      localBox = null;
      mmToLocal = null;
    }}
    return {{
      tag: tag,
      rect: mm,
      rx_mm: rxMm,
      ry_mm: ryMm,
      is_rotated: isRotatedCont,
      local_box: localBox,
      mm_to_local: mmToLocal,
      painted: isElementPainted(el),
    }};
  }};

  // Index visible container shapes with explicit IDs for paired *_bg lookup
  const containersById = {{}};
  for (const el of rootSvg.querySelectorAll('rect[id], circle[id], ellipse[id]')) {{
    if (isHidden(el)) continue;
    const tag = el.tagName.toLowerCase();
    const geom = buildContainerGeom(el, tag);
    if (!geom) continue;
    containersById[el.id] = {{ id: el.id, ...geom }};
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
            }} else if (
              !isExplicitScript &&
              dyNum !== null &&
              Math.abs(curDy + dyNum) > 0.85 * parentFs &&
              spFs >= parentFs * 0.85
            ) {{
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
                let localSvgBb = null;
                if (isRotated || !axisAligned) {{
                  try {{
                    const sbb = child.getBBox();
                    localSvgBb = {{
                      x0: sbb.x,
                      y0: sbb.y,
                      x1: sbb.x + sbb.width,
                      y1: sbb.y + sbb.height,
                    }};
                    if (isRotated) {{
                      localRect = {{
                        x0: sbb.x * localScaleX,
                        y0: sbb.y * localScaleY,
                        x1: (sbb.x + sbb.width) * localScaleX,
                        y1: (sbb.y + sbb.height) * localScaleY,
                      }};
                    }}
                  }} catch (_e) {{
                    localRect = null;
                    localSvgBb = null;
                  }}
                }}
                spans.push({{
                  text: spText,
                  line: lineIdx,
                  script: scriptKind,
                  rect: toMm(spr),
                  local_rect: localRect,
                  _svg_bb: localSvgBb,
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
    const lineRectMap = new Map();
    const lineSvgBbMap = new Map();
    for (const sp of spans) {{
      glyphRect = unionRect(glyphRect, sp.rect);
      lineRectMap.set(sp.line, unionRect(lineRectMap.get(sp.line), sp.rect));
      if (!axisAligned && sp._svg_bb) {{
        lineSvgBbMap.set(sp.line, unionRect(lineSvgBbMap.get(sp.line), sp._svg_bb));
      }}
      delete sp._svg_bb;
    }}
    const orderedLineKeys = Array.from(lineRectMap.keys()).sort((a, b) => a - b);
    const lineRects = orderedLineKeys.length >= 2
      ? orderedLineKeys.map((k) => lineRectMap.get(k))
      : [glyphRect];
    let lineObbs = null;
    if (!axisAligned && ctm) {{
      if (orderedLineKeys.length >= 2 && orderedLineKeys.every((k) => lineSvgBbMap.has(k))) {{
        lineObbs = orderedLineKeys.map((k) => {{
          const lb = lineSvgBbMap.get(k);
          const pts = [
            [lb.x0, lb.y0],
            [lb.x1, lb.y0],
            [lb.x1, lb.y1],
            [lb.x0, lb.y1],
          ];
          return pts.map(([px, py]) => {{
            const pt = rootSvg.createSVGPoint();
            pt.x = px;
            pt.y = py;
            const tp = pt.matrixTransform(ctm);
            return [(tp.x - sr.left) * sx, (tp.y - sr.top) * sy];
          }});
        }});
      }} else if (obbCorners) {{
        lineObbs = [obbCorners];
      }}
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
            rx_mm: containersById[cid].rx_mm,
            ry_mm: containersById[cid].ry_mm,
            is_rotated: containersById[cid].is_rotated,
            local_box: containersById[cid].local_box,
            mm_to_local: containersById[cid].mm_to_local,
            source: 'id_bg',
          }};
          break;
        }}
      }}
    }}

    // Fallback: guarded direct parent <g> containing a single <rect>/<circle>/<ellipse> and single <text>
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
          }} else if ((ctag === 'rect' || ctag === 'circle' || ctag === 'ellipse') && !isHidden(ch) && isElementPainted(ch)) {{
            const geom = buildContainerGeom(ch, ctag);
            if (geom && rectArea(geom.rect) <= 0.80 * W * H) {{
              directShapes.push({{ el: ch, ...geom }});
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
              rx_mm: sh.rx_mm,
              ry_mm: sh.ry_mm,
              is_rotated: sh.is_rotated,
              local_box: sh.local_box,
              mm_to_local: sh.mm_to_local,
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
      line_rects: lineRects,
      line_obbs: lineObbs,
      spans: spans,
      line_count: lineRects.length,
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
    svg_rect_px: {{ width: sr.width, height: sr.height }},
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


def _point_outside_ellipse_mm(ux: float, uy: float, a: float, b: float) -> float:
    """Exact Euclidean distance (mm) from first-quadrant point (ux, uy) outside ellipse (a, b)."""
    if a <= 1e-9 or b <= 1e-9:
        return math.hypot(max(0.0, ux), max(0.0, uy))
    ux = max(0.0, float(ux))
    uy = max(0.0, float(uy))
    if (ux / a) ** 2 + (uy / b) ** 2 <= 1.0 + 1e-12:
        return 0.0
    if abs(a - b) <= 1e-9:
        return max(0.0, math.hypot(ux, uy) - a)

    # Solve f(t) = (b^2 - a^2) cos(t) sin(t) + a*ux*sin(t) - b*uy*cos(t) = 0 on [0, pi/2]
    lo = 0.0
    hi = math.pi * 0.5
    t = math.atan2(a * uy, b * ux)
    diff = b * b - a * a
    for _ in range(10):
        st = math.sin(t)
        ct = math.cos(t)
        f = diff * ct * st + a * ux * st - b * uy * ct
        if abs(f) <= 1e-12:
            break
        if f < 0.0:
            lo = t
        else:
            hi = t
        df = diff * (ct * ct - st * st) + a * ux * ct + b * uy * st
        if abs(df) > 1e-12:
            cand = t - f / df
            t = cand if (lo < cand < hi) else (0.5 * (lo + hi))
        else:
            t = 0.5 * (lo + hi)
    qx = a * math.cos(t)
    qy = b * math.sin(t)
    return math.hypot(ux - qx, uy - qy)


def _container_corner_protrusions_mm(
    corners: Sequence[Tuple[float, float]],
    cont: Dict[str, Any],
    overflow_tol_mm: float,
) -> Dict[str, float]:
    """Check whether all 4 text bbox corners lie inside a circle, ellipse, or rounded-rect."""
    c = cont["rect"]
    cx0, cy0, cx1, cy1 = float(c["x0"]), float(c["y0"]), float(c["x1"]), float(c["y1"])
    cw = max(0.0, cx1 - cx0)
    ch = max(0.0, cy1 - cy0)
    if cw <= 1e-6 or ch <= 1e-6:
        return {}

    tag = str(cont.get("tag") or "rect").lower()
    if tag in ("circle", "ellipse"):
        rx = cw * 0.5
        ry = ch * 0.5
    else:
        rx = min(cw * 0.5, max(0.0, float(cont.get("rx_mm") or 0.0)))
        ry = min(ch * 0.5, max(0.0, float(cont.get("ry_mm") or 0.0)))
        if rx <= 1e-4 or ry <= 1e-4:
            return {}

    mx = 0.5 * (cx0 + cx1)
    my = 0.5 * (cy0 + cy1)
    ix = max(0.0, cw * 0.5 - rx)
    iy = max(0.0, ch * 0.5 - ry)
    corner_names = ("top_left", "top_right", "bottom_right", "bottom_left")
    outs: Dict[str, float] = {}
    for idx, (px, py) in enumerate(corners):
        ux = abs(float(px) - mx) - ix
        uy = abs(float(py) - my) - iy
        if ux > 0.0 and uy > 0.0:
            dist = _point_outside_ellipse_mm(ux, uy, rx, ry)
            if dist > overflow_tol_mm:
                label = corner_names[idx] if idx < len(corner_names) else f"corner_{idx}"
                outs[label] = round(dist, 3)
    return outs


def _is_finite_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)


def _is_valid_rect(rect: Any) -> bool:
    return (
        isinstance(rect, dict)
        and all(_is_finite_number(rect.get(k)) for k in ("x0", "y0", "x1", "y1"))
        and float(rect["x1"]) >= float(rect["x0"]) - 1e-6
        and float(rect["y1"]) >= float(rect["y0"]) - 1e-6
    )


def _validate_dom_payload(raw: Any) -> None:
    """Strictly validate the Chromium CDP measurement payload schema before trusting results."""
    if not isinstance(raw, dict):
        raise RuntimeError(f"SVG_BBOX_MEASURE_FAILED: unexpected payload {type(raw).__name__}")
    if "error" in raw:
        raise RuntimeError(f"SVG_BBOX_MEASURE_FAILED: {raw['error']}")
    sr = raw.get("svg_rect_px")
    if (
        not isinstance(sr, dict)
        or not _is_finite_number(sr.get("width"))
        or not _is_finite_number(sr.get("height"))
        or float(sr["width"]) <= 0.0
        or float(sr["height"]) <= 0.0
    ):
        raise RuntimeError("SVG_BBOX_MEASURE_FAILED: missing or invalid svg_rect_px")
    texts = raw.get("texts")
    if not isinstance(texts, list):
        raise RuntimeError("SVG_BBOX_MEASURE_FAILED: missing or invalid texts list")
    for idx, item in enumerate(texts):
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("id"), str)
            or not isinstance(item.get("text"), str)
            or not _is_valid_rect(item.get("rect"))
        ):
            raise RuntimeError(f"SVG_BBOX_MEASURE_FAILED: malformed text entry at index {idx}")
        spans = item.get("spans")
        if spans is not None:
            if not isinstance(spans, list):
                raise RuntimeError(f"SVG_BBOX_MEASURE_FAILED: malformed spans list at index {idx}")
            for s_idx, sp in enumerate(spans):
                if not isinstance(sp, dict) or not _is_valid_rect(sp.get("rect")):
                    raise RuntimeError(f"SVG_BBOX_MEASURE_FAILED: malformed span {s_idx} at text index {idx}")
                if not isinstance(sp.get("text"), str):
                    raise RuntimeError(f"SVG_BBOX_MEASURE_FAILED: missing or invalid span.text at text index {idx}, span {s_idx}")
                if "line" in sp and (not isinstance(sp["line"], int) or isinstance(sp["line"], bool)):
                    raise RuntimeError(f"SVG_BBOX_MEASURE_FAILED: invalid span.line at text index {idx}, span {s_idx}")
                if "local_rect" in sp and sp["local_rect"] is not None and not _is_valid_rect(sp["local_rect"]):
                    raise RuntimeError(f"SVG_BBOX_MEASURE_FAILED: invalid span.local_rect at text index {idx}, span {s_idx}")
        line_rects = item.get("line_rects")
        if line_rects is not None:
            if not isinstance(line_rects, list) or not all(_is_valid_rect(lr) for lr in line_rects):
                raise RuntimeError(f"SVG_BBOX_MEASURE_FAILED: malformed line_rects at text index {idx}")
        cont = item.get("container")
        if cont is not None:
            if not isinstance(cont, dict) or not isinstance(cont.get("id"), str) or not _is_valid_rect(cont.get("rect")):
                raise RuntimeError(f"SVG_BBOX_MEASURE_FAILED: malformed container at text index {idx}")


def _apply_affine_2d(mat: Sequence[float], x: float, y: float) -> Tuple[float, float]:
    a, b, c, d, e, f = (
        float(mat[0]),
        float(mat[1]),
        float(mat[2]),
        float(mat[3]),
        float(mat[4]),
        float(mat[5]),
    )
    return (a * x + c * y + e, b * x + d * y + f)


def _text_corner_sets(t: Dict[str, Any]) -> List[Tuple[str, List[Tuple[float, float]]]]:
    """Collect outer text OBB/rect corners plus per-line corners for multiline containment checks."""
    r = t["rect"]
    outer = [tuple(p) for p in t["obb"]] if t.get("obb") else _rect_poly(r)
    sets: List[Tuple[str, List[Tuple[float, float]]]] = [("outer", outer)]
    line_obbs = t.get("line_obbs")
    line_rects = t.get("line_rects")
    if not t.get("axis_aligned", True) and line_obbs:
        for idx, lob in enumerate(line_obbs):
            sets.append((f"line{idx}", [tuple(p) for p in lob]))
    elif line_rects and len(line_rects) >= 2:
        for idx, lr in enumerate(line_rects):
            sets.append((f"line{idx}", _rect_poly(lr)))
    return sets


def _evaluate_container_overflow(
    t: Dict[str, Any],
    cont: Dict[str, Any],
    overflow_tol_mm: float,
) -> Tuple[Dict[str, float], Dict[str, float]]:
    """Evaluate text overflow against container straight edges & curved corners in container local mm space."""
    sides: Dict[str, float] = {}
    corner_outs: Dict[str, float] = {}
    corner_sets = _text_corner_sets(t)

    local_box = cont.get("local_box")
    mm_to_local = cont.get("mm_to_local")
    use_local = (
        isinstance(local_box, dict)
        and _is_valid_rect(local_box)
        and isinstance(mm_to_local, (list, tuple))
        and len(mm_to_local) == 6
        and all(_is_finite_number(v) for v in mm_to_local)
    )

    if use_local:
        lx0, ly0, lx1, ly1 = (
            float(local_box["x0"]),
            float(local_box["y0"]),
            float(local_box["x1"]),
            float(local_box["y1"]),
        )
        local_cont = {
            "tag": cont.get("tag"),
            "rect": local_box,
            "rx_mm": local_box.get("rx_mm", 0.0),
            "ry_mm": local_box.get("ry_mm", 0.0),
        }
        left_out = top_out = right_out = bottom_out = 0.0
        for set_name, pts in corner_sets:
            lpts = [_apply_affine_2d(mm_to_local, float(px), float(py)) for px, py in pts]
            for lx, ly in lpts:
                left_out = max(left_out, lx0 - lx)
                top_out = max(top_out, ly0 - ly)
                right_out = max(right_out, lx - lx1)
                bottom_out = max(bottom_out, ly - ly1)
            c_outs = _container_corner_protrusions_mm(lpts, local_cont, overflow_tol_mm)
            for cname, dist in c_outs.items():
                key = cname if set_name == "outer" else f"{set_name}_{cname}"
                if key not in corner_outs or dist > corner_outs[key]:
                    corner_outs[key] = dist
        if left_out > overflow_tol_mm:
            sides["left"] = round(left_out, 3)
        if top_out > overflow_tol_mm:
            sides["top"] = round(top_out, 3)
        if right_out > overflow_tol_mm:
            sides["right"] = round(right_out, 3)
        if bottom_out > overflow_tol_mm:
            sides["bottom"] = round(bottom_out, 3)
    else:
        r = t["rect"]
        c = cont["rect"]
        left_out = max(0.0, float(c["x0"]) - float(r["x0"]))
        top_out = max(0.0, float(c["y0"]) - float(r["y0"]))
        right_out = max(0.0, float(r["x1"]) - float(c["x1"]))
        bottom_out = max(0.0, float(r["y1"]) - float(c["y1"]))
        if left_out > overflow_tol_mm:
            sides["left"] = round(left_out, 3)
        if top_out > overflow_tol_mm:
            sides["top"] = round(top_out, 3)
        if right_out > overflow_tol_mm:
            sides["right"] = round(right_out, 3)
        if bottom_out > overflow_tol_mm:
            sides["bottom"] = round(bottom_out, 3)
        for set_name, pts in corner_sets:
            c_outs = _container_corner_protrusions_mm(pts, cont, overflow_tol_mm)
            for cname, dist in c_outs.items():
                key = cname if set_name == "outer" else f"{set_name}_{cname}"
                if key not in corner_outs or dist > corner_outs[key]:
                    corner_outs[key] = dist

    if corner_outs:
        sides["corner"] = max(corner_outs.values())
    return sides, corner_outs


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

    Accepts either an SVG `Path` or an SVG XML string.
    Returns `available=False, status="SKIPPED"` ONLY when headless Chrome/Edge is genuinely
    not installed (`find_chrome_bin() is None`). When Chrome IS installed and measurement fails
    (timeout after retry, JS error, CDP/socket error, malformed XML/payload), returns
    `available=True, status="ERROR", reason=<concise error>`.
    """
    chrome_bin = find_chrome_bin()
    if chrome_bin is None:
        canvas_mm = [0.0, 0.0]
        view_box = None
        try:
            if isinstance(svg_source, Path):
                svg_preview = svg_source.read_text(encoding="utf-8")
            elif (
                isinstance(svg_source, str)
                and not svg_source.lstrip().startswith("<")
                and Path(svg_source).is_file()
            ):
                svg_preview = Path(svg_source).read_text(encoding="utf-8")
            else:
                svg_preview = str(svg_source)
            w_mm, h_mm, view_box = _resolve_svg_canvas_mm(svg_preview, target_width_mm=target_width_mm)
            canvas_mm = [round(w_mm, 3), round(h_mm, 3)]
        except Exception:
            pass
        return {
            "available": False,
            "status": "SKIPPED",
            "reason": "Chrome/Edge unavailable",
            "canvas_mm": canvas_mm,
            "view_box": view_box,
            "texts": [],
            "elapsed_ms": 0.0,
        }

    t0 = time.perf_counter()
    canvas_mm = [0.0, 0.0]
    view_box = None
    try:
        if isinstance(svg_source, Path):
            svg_text = svg_source.read_text(encoding="utf-8")
        elif isinstance(svg_source, str) and not svg_source.lstrip().startswith("<") and Path(svg_source).is_file():
            svg_text = Path(svg_source).read_text(encoding="utf-8")
        else:
            svg_text = str(svg_source)

        w_mm, h_mm, view_box = _resolve_svg_canvas_mm(svg_text, target_width_mm=target_width_mm)
        canvas_mm = [round(w_mm, 3), round(h_mm, 3)]

        js_expr = _build_dom_measure_js(w_mm, h_mm)
        sess = get_preview_chrome(chrome_bin=chrome_bin)
        raw = sess.eval_svg_metrics(
            svg_text,
            w_mm,
            h_mm,
            js_expr,
            timeout_sec=timeout_sec,
        )
        _validate_dom_payload(raw)
    except Exception as exc:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        msg = str(exc).strip() or type(exc).__name__
        reason = msg if type(exc).__name__ in msg else f"{type(exc).__name__}: {msg}"
        return {
            "available": True,
            "status": "ERROR",
            "reason": reason,
            "canvas_mm": canvas_mm,
            "view_box": view_box,
            "texts": [],
            "elapsed_ms": round(elapsed_ms, 2),
        }

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return {
        "available": True,
        "status": "OK",
        "canvas_mm": canvas_mm,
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
    if not measurement.get("available") or measurement.get("status") != "OK":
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
        sides, corner_outs = _evaluate_container_overflow(t, cont, container_overflow_mm)

        if sides:
            max_out = max(sides.values())
            side_desc = ", ".join(f"{k}={v:.2f} mm" for k, v in sides.items())
            details: Dict[str, Any] = {
                "target_id": t["id"],
                "container_id": cont["id"],
                "container_tag": cont.get("tag"),
                "container_source": cont.get("source"),
                "text": t["text"],
                "bbox_mm": _round_rect(r),
                "container_bbox_mm": _round_rect(c),
                "protrusion_mm": sides,
                "max_overflow_mm": round(max_out, 3),
            }
            if corner_outs:
                details["corner_protrusions_mm"] = corner_outs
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
                "details": details,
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
        lines_a = ta.get("line_rects") or [ra]
        obbs_a = ta.get("line_obbs")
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

            # Fast coarse outer-bbox pre-filter
            outer_ox = min(float(ra["x1"]), float(rb["x1"])) - max(float(ra["x0"]), float(rb["x0"]))
            if outer_ox <= overlap_axis_mm:
                continue
            outer_oy = min(float(ra["y1"]), float(rb["y1"])) - max(float(ra["y0"]), float(rb["y0"]))
            if outer_oy <= overlap_axis_mm:
                continue

            lines_b = tb.get("line_rects") or [rb]
            obbs_b = tb.get("line_obbs")
            need_obb = (not ta.get("axis_aligned", True)) or (not tb.get("axis_aligned", True))
            worst_hit: Optional[Tuple[float, float, float, Dict[str, float], Dict[str, float]]] = None

            for idx_a, la in enumerate(lines_a):
                la_area = max(0.0, float(la["x1"]) - float(la["x0"])) * max(0.0, float(la["y1"]) - float(la["y0"]))
                if la_area <= 1e-6:
                    continue
                for idx_b, lb in enumerate(lines_b):
                    lox = min(float(la["x1"]), float(lb["x1"])) - max(float(la["x0"]), float(lb["x0"]))
                    if lox <= overlap_axis_mm:
                        continue
                    loy = min(float(la["y1"]), float(lb["y1"])) - max(float(la["y0"]), float(lb["y0"]))
                    if loy <= overlap_axis_mm:
                        continue
                    lb_area = max(0.0, float(lb["x1"]) - float(lb["x0"])) * max(0.0, float(lb["y1"]) - float(lb["y0"]))
                    min_l_area = min(la_area, lb_area)
                    if min_l_area <= 1e-6:
                        continue
                    lfrac = (lox * loy) / min_l_area
                    if lfrac <= overlap_area_frac:
                        continue
                    if need_obb:
                        if obbs_a and idx_a < len(obbs_a):
                            poly_a = [tuple(p) for p in obbs_a[idx_a]]
                        elif ta.get("obb"):
                            poly_a = [tuple(p) for p in ta["obb"]]
                        else:
                            poly_a = _rect_poly(la)
                        if obbs_b and idx_b < len(obbs_b):
                            poly_b = [tuple(p) for p in obbs_b[idx_b]]
                        elif tb.get("obb"):
                            poly_b = [tuple(p) for p in tb["obb"]]
                        else:
                            poly_b = _rect_poly(lb)
                        if not _convex_polys_intersect(poly_a, poly_b, min_penetration=overlap_axis_mm):
                            continue
                    area_hit = lox * loy
                    if worst_hit is None or area_hit > worst_hit[0] * worst_hit[1]:
                        worst_hit = (lox, loy, lfrac, la, lb)

            if worst_hit is None:
                continue

            ox, oy, frac, hit_la, hit_lb = worst_hit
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
                    "line_bbox_a_mm": _round_rect(hit_la),
                    "line_bbox_b_mm": _round_rect(hit_lb),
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
            "reason": meas.get("reason", "Chrome/Edge unavailable"),
            "canvas_mm": meas.get("canvas_mm", [0.0, 0.0]),
            "text_count": 0,
            "tspan_count": 0,
            "container_pairs": 0,
            "elapsed_ms": meas.get("elapsed_ms", 0.0),
            "finding_counts": {},
            "findings": [],
        }

    if meas.get("status") != "OK":
        reason = str(meas.get("reason") or f"Unexpected CDP SVG geometry status: {meas.get('status')!r}")
        suggestion = "Inspect SVG XML validity and headless Chrome/Edge CDP health, then re-run SVG geometry audit."
        return {
            "available": True,
            "checked": False,
            "status": "ERROR",
            "reason": reason,
            "canvas_mm": meas.get("canvas_mm", [0.0, 0.0]),
            "text_count": 0,
            "tspan_count": 0,
            "container_pairs": 0,
            "elapsed_ms": meas.get("elapsed_ms", 0.0),
            "finding_counts": {"SVG_GEOMETRY_AUDIT_FAILED": 1},
            "findings": [
                {
                    "code": "SVG_GEOMETRY_AUDIT_FAILED",
                    "severity": "error",
                    "target_id": "svg",
                    "message": f"Chrome CDP SVG geometry audit failed: {reason}",
                    "suggested_action": suggestion,
                    "suggestion": suggestion,
                    "details": {"reason": reason},
                }
            ],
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
