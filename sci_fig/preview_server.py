"""Zero-build local live-reload, anchor-picker, and drag-to-edit inspector server for SciDrawing."""
from __future__ import annotations

from contextlib import contextmanager
import copy
import hmac
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import secrets
import threading
import time
from typing import Any
from urllib.parse import urlparse
import webbrowser

from sci_fig.compositor.canvas_layout import canvas_marks, layer_rects
from sci_fig.compositor.chem_text import _figure_cjk
from sci_fig.compositor.layout_guard import boxes_overlap, outside_canvas
from sci_fig.compositor.open_canvas import mark_bounds
from sci_fig.flow_specs import CANVAS_PRESETS, compile_flow_spec, flow_to_ir, load_flow_spec
from sci_fig.validation.critique import audit_figure_project
from sci_fig.yaml_roundtrip import complete_overlay_mm_patch, load_yaml_rt, patch_flow_yaml

_MAX_BODY_BYTES = 1024 * 1024  # 1 MiB safety limit for local JSON patches
_STEP_ALLOWED_KEYS = frozenset({"x", "y", "w", "h", "unit", "z_index", "name", "condition", "subtitle", "panel_letter"})
_OVERLAY_ALLOWED_KEYS = frozenset(
    {
        "pos",
        "end",
        "elbow",
        "target",
        "from",
        "to",
        "w",
        "h",
        "r",
        "rx",
        "ry",
        "length_mm",
        "unit",
        "text",
        "label",
        "font_size_pt",
        "bold",
        "align",
        "color",
        "fill",
        "side",
        "locked",
        "z_index",
    }
)


def _r2(val: float) -> float:
    v = round(float(val), 2)
    return 0.0 if v == 0.0 else v


def _is_finite_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _validate_patch_dict(raw: Any, allowed_keys: frozenset[str], kind: str) -> dict[str, dict[str, Any]]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError(f"{kind} must be a JSON object mapping id -> field updates")
    clean: dict[str, dict[str, Any]] = {}
    for target_id, fields in raw.items():
        if not isinstance(target_id, str) or not target_id.strip():
            raise ValueError(f"{kind} keys must be non-empty strings")
        if not isinstance(fields, dict):
            raise ValueError(f"{kind}[{target_id!r}] must be an object")
        extra = set(fields.keys()) - allowed_keys
        if extra:
            raise ValueError(f"{kind}[{target_id!r}] has unsupported keys: {sorted(extra)}")
        out_fields: dict[str, Any] = {}
        for k, v in fields.items():
            if k in ("x", "y", "w", "h", "r", "rx", "ry", "length_mm", "font_size_pt"):
                if not _is_finite_number(v):
                    raise ValueError(f"{kind}[{target_id!r}].{k} must be a finite number")
                out_fields[k] = float(v)
            elif k == "z_index":
                if not isinstance(v, int) or isinstance(v, bool):
                    raise ValueError(f"{kind}[{target_id!r}].z_index must be an integer")
                out_fields[k] = int(v)
            elif k in ("bold", "locked"):
                if not isinstance(v, bool):
                    raise ValueError(f"{kind}[{target_id!r}].{k} must be boolean")
                out_fields[k] = v
            elif k in ("pos", "end", "elbow", "target", "from", "to"):
                if v == "auto":
                    out_fields[k] = "auto"
                elif isinstance(v, list) and len(v) == 2 and all(_is_finite_number(c) for c in v):
                    out_fields[k] = [float(v[0]), float(v[1])]
                elif isinstance(v, dict) and isinstance(v.get("ref"), str) and isinstance(v.get("at"), list):
                    at = v["at"]
                    if len(at) != 2 or not all(_is_finite_number(c) for c in at):
                        raise ValueError(f"{kind}[{target_id!r}].{k}.at must be [u, v]")
                    entry: dict[str, Any] = {"ref": v["ref"], "at": [float(at[0]), float(at[1])]}
                    if "offset_mm" in v:
                        off = v["offset_mm"]
                        if not isinstance(off, list) or len(off) != 2 or not all(_is_finite_number(c) for c in off):
                            raise ValueError(f"{kind}[{target_id!r}].{k}.offset_mm must be [dx, dy]")
                        entry["offset_mm"] = [float(off[0]), float(off[1])]
                    out_fields[k] = entry
                else:
                    raise ValueError(f"{kind}[{target_id!r}].{k} must be [x, y], 'auto', or anchor dict")
            else:
                if not isinstance(v, str):
                    raise ValueError(f"{kind}[{target_id!r}].{k} must be a string")
                out_fields[k] = v
        clean[target_id] = out_fields
    return clean


def _collect_watched_files(flow_yaml: Path) -> list[Path]:
    """Return ``flow_yaml`` plus any existing local asset files referenced inside ``flow_yaml.parent``."""
    files = [flow_yaml]
    root = flow_yaml.parent.resolve()
    try:
        doc = load_yaml_rt(flow_yaml)
    except Exception:
        return files
    if not isinstance(doc, dict):
        return files
    seen = {flow_yaml.resolve()}

    def _add_rel(raw: Any) -> None:
        if not isinstance(raw, str) or not raw.strip():
            return
        cand = (root / raw).resolve()
        if cand.is_relative_to(root) and cand.is_file() and cand not in seen:
            seen.add(cand)
            files.append(cand)

    if isinstance(doc.get("paper_style"), str):
        _add_rel(doc["paper_style"])
    for step in doc.get("steps") or []:
        if not isinstance(step, dict):
            continue
        asset = step.get("asset")
        if isinstance(asset, str):
            _add_rel(asset)
        elif isinstance(asset, dict):
            for key in ("image_file", "svg_file", "mesh_file", "cif", "paper_style"):
                _add_rel(asset.get(key))
    return files


def _mtime_signature(files: list[Path]) -> tuple[tuple[str, int, int], ...]:
    sig: list[tuple[str, int, int]] = []
    for p in files:
        try:
            st = p.stat()
            sig.append((str(p), st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append((str(p), -1, -1))
    return tuple(sig)


@contextmanager
def _figure_cjk_context(meta_or_font: Any):
    cjk = meta_or_font.get("cjk_font_family") if isinstance(meta_or_font, dict) else meta_or_font
    token = _figure_cjk.set(cjk)
    try:
        yield cjk
    finally:
        _figure_cjk.reset(token)


def _fallback_autofix_overlays(
    flow_yaml: Path,
    ir: dict[str, Any],
    base_dir: Path,
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministic fallback autofix when Wave 1A's ``auto_layout`` solver is not yet present."""
    raw_flow = load_yaml_rt(flow_yaml)
    raw_ov_by_id = {
        str(ov.get("id", f"canvas_{idx}")): ov
        for idx, ov in enumerate(raw_flow.get("overlays") or [])
        if isinstance(ov, dict)
    }
    locked_ids = {
        oid for oid, ov in raw_ov_by_id.items() if ov.get("locked") is True
    }
    canvas_w = float(ir["meta"]["canvas_mm"]["width"])
    canvas_h = float(ir["meta"]["canvas_mm"]["height"])
    fig_font = ir["meta"].get("font_family", "Arial")

    overlay_updates: dict[str, dict[str, Any]] = {}
    moved: list[dict[str, Any]] = []
    resized: list[dict[str, Any]] = []

    work_overlays = copy.deepcopy(ir.get("layout", {}).get("overlays", []))
    margin = 1.0

    with _figure_cjk_context(ir.get("meta")) as fig_cjk:
        # 1. Raise font sizes below 7.0 pt for non-locked overlays.
        for ov in work_overlays:
            oid = ov["id"]
            if oid in locked_ids:
                continue
            if (ov.get("text") or ov.get("label")) and float(ov.get("font_size_pt", 9.0)) < 7.0:
                old_pt = float(ov.get("font_size_pt", 9.0))
                ov["font_size_pt"] = 7.0
                overlay_updates.setdefault(oid, {})["font_size_pt"] = 7.0
                resized.append({"id": oid, "reason": "min_font_pt", "before": old_pt, "after": 7.0})

        # 2. Clamp out-of-canvas text / box / ring overlays cleanly inward.
        for ov in work_overlays:
            oid = ov["id"]
            if oid in locked_ids:
                continue
            otype = ov["type"]
            if otype == "text":
                bb = mark_bounds(ov, fig_font, cjk_font=fig_cjk)
                if outside_canvas(bb, canvas_w, canvas_h):
                    dx = (margin - bb[0]) if bb[0] < margin else ((canvas_w - margin - bb[2]) if bb[2] > canvas_w - margin else 0.0)
                    dy = (margin - bb[1]) if bb[1] < margin else ((canvas_h - margin - bb[3]) if bb[3] > canvas_h - margin else 0.0)
                    old_pos = [_r2(ov["x_mm"]), _r2(ov["y_mm"])]
                    ov["x_mm"] = max(margin, min(canvas_w - margin, ov["x_mm"] + dx))
                    ov["y_mm"] = max(margin, min(canvas_h - margin, ov["y_mm"] + dy))
                    new_pos = [_r2(ov["x_mm"]), _r2(ov["y_mm"])]
                    if new_pos != old_pos:
                        upd = overlay_updates.setdefault(oid, {})
                        upd.update({"unit": "mm", "pos": new_pos})
                        complete_overlay_mm_patch(raw_ov_by_id.get(oid), ov, upd)
                        moved.append({"id": oid, "reason": "outside_canvas", "before": old_pos, "after": new_pos})
            elif otype == "elbow_callout":
                old_end = [_r2(ov["x2_mm"]), _r2(ov["y2_mm"])]
                nx = max(margin + 2.0, min(canvas_w - margin - 2.0, ov["x2_mm"]))
                ny = max(margin + 2.0, min(canvas_h - margin - 2.0, ov["y2_mm"]))
                new_end = [_r2(nx), _r2(ny)]
                if new_end != old_end:
                    ov["x2_mm"], ov["y2_mm"] = nx, ny
                    upd = overlay_updates.setdefault(oid, {})
                    upd.update({"unit": "mm", "end": new_end})
                    complete_overlay_mm_patch(raw_ov_by_id.get(oid), ov, upd)
                    moved.append({"id": oid, "reason": "outside_canvas", "before": old_end, "after": new_end})

        # 3. Separate overlapping non-locked text overlays vertically.
        text_ovs = [ov for ov in work_overlays if ov["type"] == "text"]
        for _ in range(6):
            any_shift = False
            for i in range(len(text_ovs)):
                for j in range(i + 1, len(text_ovs)):
                    a, b = text_ovs[i], text_ovs[j]
                    ba = mark_bounds(a, fig_font, cjk_font=fig_cjk)
                    bb = mark_bounds(b, fig_font, cjk_font=fig_cjk)
                    if not boxes_overlap(ba, bb, pad=0.3):
                        continue
                    target = b if b["id"] not in locked_ids else (a if a["id"] not in locked_ids else None)
                    other_bb = ba if target is b else bb
                    if target is None:
                        continue
                    t_bb = mark_bounds(target, fig_font, cjk_font=fig_cjk)
                    shift_down = (other_bb[3] + 0.5) - t_bb[1]
                    shift_up = (other_bb[1] - 0.5) - t_bb[3]
                    cand_down = target["y_mm"] + shift_down
                    cand_up = target["y_mm"] + shift_up
                    if cand_down + (t_bb[3] - target["y_mm"]) <= canvas_h - margin:
                        new_y = cand_down
                    elif cand_up - (target["y_mm"] - t_bb[1]) >= margin:
                        new_y = cand_up
                    else:
                        new_y = max(margin, min(canvas_h - margin, cand_down))
                    if abs(new_y - target["y_mm"]) > 0.05:
                        old_pos = [_r2(target["x_mm"]), _r2(target["y_mm"])]
                        target["y_mm"] = new_y
                        new_pos = [_r2(target["x_mm"]), _r2(target["y_mm"])]
                        upd = overlay_updates.setdefault(target["id"], {})
                        upd.update({"unit": "mm", "pos": new_pos})
                        complete_overlay_mm_patch(raw_ov_by_id.get(target["id"]), target, upd)
                        moved.append({"id": target["id"], "reason": "text_overlap", "before": old_pos, "after": new_pos})
                        any_shift = True
            if not any_shift:
                break

    return overlay_updates, moved, resized


def _render_inspector_html(token: str, flow_name: str) -> str:
    """Render the self-contained responsive HTML5/CSS/JS inspector page."""
    safe_token_js = json.dumps(token)
    safe_title = html.escape(flow_name)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<meta name="description" content="Interactive local SVG inspector, anchor picker, and YAML layout editor for SciDrawing scientific figures." />
<title>SciDrawing Inspector: {safe_title}</title>
<style>
/* Hallmark · operate · SciDrawing local SVG inspector */
:root {{
  --bg-ground: #F3F5F8;
  --bg-surface: #FCFDFE;
  --bg-subtle: #F6F8FB;
  --paper-surface: #FDFEFE;
  --check-tile: #E4E8EE;
  --canvas-shadow: 0 1px 4px rgba(15, 23, 42, 0.08);
  --ink-primary: #181818;
  --ink-secondary: #6A6A6A;
  --border-hairline: #E2E5EA;
  --border-strong: #CBD2DC;
  --accent: #1D4ED8;
  --accent-soft: #EFF6FF;
  --accent-ink: #F8FAFC;
  --status-pass: #15803D;
  --status-pass-bg: #F0FDF4;
  --status-warn: #B45309;
  --status-warn-bg: #FFFBEB;
  --status-fail: #B91C1C;
  --status-fail-bg: #FEF2F2;
  --radius-sm: 4px;
  --radius-md: 6px;
  --font-sans: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  --font-mono: ui-monospace, "Cascadia Code", "SFMono-Regular", Menlo, Consolas, monospace;
}}
* {{ box-sizing: border-box; }}
html, body {{
  margin: 0;
  padding: 0;
  height: 100%;
  overflow-x: clip;
  background: var(--bg-ground);
  color: var(--ink-primary);
  font-family: var(--font-sans);
  font-size: 13px;
  line-height: 1.4;
  -webkit-font-smoothing: antialiased;
}}
button, input, textarea {{
  font-family: inherit;
  font-size: 12px;
  color: var(--ink-primary);
}}
button:focus-visible, input:focus-visible, textarea:focus-visible {{
  outline: 2px solid var(--accent);
  outline-offset: 1px;
}}
.app {{
  display: grid;
  grid-template-rows: 48px 1fr 32px;
  height: 100vh;
  overflow: hidden;
}}
.topbar {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 0 16px;
  background: var(--bg-surface);
  border-bottom: 1px solid var(--border-hairline);
  white-space: nowrap;
  overflow-x: auto;
}}
.bar-group {{
  display: flex;
  align-items: center;
  gap: 8px;
}}
.brand {{
  font-size: 14px;
  font-weight: 600;
  letter-spacing: -0.01em;
}}
.doc-meta {{
  color: var(--ink-secondary);
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-size: 12px;
}}
.segmented {{
  display: inline-flex;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  overflow: hidden;
  background: var(--bg-subtle);
}}
.segmented button {{
  border: 0;
  background: transparent;
  padding: 4px 12px;
  height: 28px;
  cursor: pointer;
  font-weight: 500;
  color: var(--ink-secondary);
}}
.segmented button + button {{
  border-left: 1px solid var(--border-hairline);
}}
.segmented button.active {{
  background: var(--accent);
  color: var(--accent-ink);
}}
.segmented button:active {{
  filter: brightness(0.94);
}}
.btn {{
  height: 28px;
  padding: 0 12px;
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  cursor: pointer;
  font-weight: 500;
  display: inline-flex;
  align-items: center;
  gap: 8px;
}}
.btn:hover:not(:disabled) {{
  background: var(--bg-subtle);
}}
.btn:active:not(:disabled) {{
  filter: brightness(0.95);
}}
.btn:disabled {{
  opacity: 0.48;
  cursor: not-allowed;
}}
.btn.active {{
  border-color: var(--accent);
  background: var(--accent-soft);
  color: var(--accent);
}}
.btn.primary {{
  border-color: var(--accent);
  background: var(--accent);
  color: var(--accent-ink);
}}
.btn.primary:hover:not(:disabled) {{
  filter: brightness(0.95);
}}
.toggle-label {{
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: var(--ink-secondary);
  cursor: pointer;
  user-select: none;
  font-size: 12px;
}}
.workspace {{
  display: grid;
  grid-template-columns: 1fr 332px;
  min-height: 0;
  overflow: hidden;
}}
@media (max-width: 960px) {{
  .workspace {{
    grid-template-columns: 1fr;
    grid-template-rows: 1fr 280px;
  }}
  .sidebar {{
    border-left: 0 !important;
    border-top: 1px solid var(--border-hairline);
  }}
}}
.stage-wrap {{
  position: relative;
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--bg-ground);
  user-select: none;
}}
.stage-wrap.mode-anchor {{ cursor: crosshair; }}
.stage-wrap.mode-pan {{ cursor: grab; }}
.stage-wrap.mode-pan.panning {{ cursor: grabbing; }}
.canvas-frame {{
  position: relative;
  transform-origin: center center;
  box-shadow: var(--canvas-shadow), 0 0 0 1px var(--border-strong);
  background: var(--paper-surface);
}}
.canvas-frame.bg-check {{
  background-color: var(--paper-surface);
  background-image:
    linear-gradient(45deg, var(--check-tile) 25%, transparent 25%),
    linear-gradient(-45deg, var(--check-tile) 25%, transparent 25%),
    linear-gradient(45deg, transparent 75%, var(--check-tile) 75%),
    linear-gradient(-45deg, transparent 75%, var(--check-tile) 75%);
  background-size: 16px 16px;
  background-position: 0 0, 0 8px, 8px -8px, -8px 0;
}}
#svgHost svg {{
  display: block;
  width: 100%;
  height: 100%;
}}
#overlaySvg {{
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
}}
#overlaySvg.interactive {{
  pointer-events: auto;
}}
.error-banner {{
  position: absolute;
  top: 12px;
  left: 16px;
  right: 16px;
  padding: 8px 12px;
  border: 1px solid var(--status-fail);
  border-radius: var(--radius-sm);
  background: var(--status-fail-bg);
  color: var(--status-fail);
  font-family: var(--font-mono);
  font-size: 12px;
  display: none;
  z-index: 20;
  white-space: pre-wrap;
}}
.sidebar {{
  background: var(--bg-surface);
  border-left: 1px solid var(--border-hairline);
  overflow-y: auto;
  display: flex;
  flex-direction: column;
}}
.panel-section {{
  padding: 12px 16px;
  border-bottom: 1px solid var(--border-hairline);
}}
.section-head {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}}
.section-title {{
  margin: 0;
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-primary);
}}
.code-box {{
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-size: 11.5px;
  background: var(--bg-subtle);
  border: 1px solid var(--border-hairline);
  border-radius: var(--radius-sm);
  padding: 8px;
  white-space: pre-wrap;
  word-break: break-all;
  margin-bottom: 8px;
}}
.field-grid {{
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 8px;
  margin-bottom: 8px;
}}
.field {{
  display: flex;
  flex-direction: column;
  gap: 4px;
}}
.field label {{
  font-size: 11px;
  color: var(--ink-secondary);
}}
.field input, .field textarea {{
  border: 1px solid var(--border-strong);
  border-radius: var(--radius-sm);
  padding: 4px 8px;
  background: var(--bg-surface);
  font-variant-numeric: tabular-nums;
}}
.field input[type="number"] {{
  font-family: var(--font-mono);
}}
.status-pill {{
  font-size: 11px;
  font-weight: 600;
  padding: 2px 8px;
  border-radius: var(--radius-sm);
  font-variant-numeric: tabular-nums;
}}
.status-pill.PASS {{ background: var(--status-pass-bg); color: var(--status-pass); }}
.status-pill.WARN {{ background: var(--status-warn-bg); color: var(--status-warn); }}
.status-pill.FAIL {{ background: var(--status-fail-bg); color: var(--status-fail); }}
.issue-list {{
  list-style: none;
  margin: 8px 0 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}}
.issue-item {{
  padding: 8px;
  border: 1px solid var(--border-hairline);
  border-radius: var(--radius-sm);
  cursor: pointer;
  background: var(--bg-surface);
}}
.issue-item:hover {{
  border-color: var(--accent);
  background: var(--bg-subtle);
}}
.issue-head {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  font-family: var(--font-mono);
  font-size: 11px;
  margin-bottom: 4px;
}}
.issue-sev.error {{ color: var(--status-fail); font-weight: 600; }}
.issue-sev.warning {{ color: var(--status-warn); font-weight: 600; }}
.issue-msg {{
  color: var(--ink-secondary);
  font-size: 12px;
  word-break: break-word;
}}
.empty-note {{
  color: var(--ink-secondary);
  font-size: 12px;
}}
.statusbar {{
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 0 16px;
  background: var(--bg-surface);
  border-top: 1px solid var(--border-hairline);
  color: var(--ink-secondary);
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  font-size: 11.5px;
  white-space: nowrap;
  overflow: hidden;
}}
.toast {{
  position: fixed;
  right: 16px;
  bottom: 44px;
  padding: 8px 12px;
  background: var(--ink-primary);
  color: var(--accent-ink);
  border-radius: var(--radius-sm);
  font-size: 12px;
  opacity: 0;
  pointer-events: none;
  transform: translateY(4px);
  transition: opacity 180ms cubic-bezier(0.16, 1, 0.3, 1), transform 180ms cubic-bezier(0.16, 1, 0.3, 1);
  z-index: 40;
}}
.toast.show {{
  opacity: 1;
  transform: translateY(0);
}}
@media (prefers-reduced-motion: reduce) {{
  .toast {{
    transition: none;
  }}
}}
</style>
</head>
<body>
<div class="app">
  <header class="topbar">
    <div class="bar-group">
      <span class="brand">SciDrawing Inspector</span>
      <span class="doc-meta" id="docMeta">{safe_title}</span>
    </div>
    <div class="bar-group">
      <div class="segmented" role="group" aria-label="Interaction Mode">
        <button id="modePan" data-mode="pan" type="button">Inspect</button>
        <button id="modeAnchor" data-mode="anchor" type="button" class="active">Anchor Picker</button>
        <button id="modeDrag" data-mode="drag" type="button">Drag-to-Edit</button>
      </div>
      <button id="btnZoomOut" class="btn" type="button" title="Zoom out">−</button>
      <span class="doc-meta" id="zoomReadout">100%</span>
      <button id="btnZoomIn" class="btn" type="button" title="Zoom in">+</button>
      <button id="btnZoomFit" class="btn" type="button">Fit</button>
      <button id="btnBgToggle" class="btn" type="button">Bg: White</button>
      <button id="btnGridToggle" class="btn active" type="button">10 mm Grid</button>
      <label class="toggle-label"><input type="checkbox" id="chkSnap" checked /> 0.5 mm snap</label>
    </div>
    <div class="bar-group">
      <label class="toggle-label"><input type="checkbox" id="chkAutoSave" /> Auto-Save</label>
      <button id="btnDiscard" class="btn" type="button" disabled>Discard</button>
      <button id="btnSave" class="btn primary" type="button" disabled>Save to YAML</button>
      <button id="btnRebuild" class="btn" type="button">Rebuild</button>
    </div>
  </header>

  <main class="workspace">
    <section class="stage-wrap mode-anchor" id="stageWrap">
      <div class="error-banner" id="errorBanner" role="alert"></div>
      <div class="canvas-frame" id="canvasFrame">
        <div id="svgHost"></div>
        <svg id="overlaySvg" xmlns="http://www.w3.org/2000/svg" aria-label="Interactive figure overlay"></svg>
      </div>
    </section>

    <aside class="sidebar">
      <div class="panel-section">
        <div class="section-head">
          <h2 class="section-title">Anchor Picker</h2>
          <button id="btnCopyAnchor" class="btn" type="button">Copy YAML</button>
        </div>
        <div class="code-box" id="anchorReadout">Hover or click any layer to inspect mm and {{ref, at: [u, v]}}</div>
      </div>

      <div class="panel-section">
        <div class="section-head">
          <h2 class="section-title">Selected Element</h2>
          <span class="doc-meta" id="selectedIdTag">none</span>
        </div>
        <div id="inspectorForm" class="empty-note">Switch to Drag-to-Edit and click any overlay or step box.</div>
      </div>

      <div class="panel-section" style="flex: 1;">
        <div class="section-head">
          <h2 class="section-title">Live Critique</h2>
          <div class="bar-group">
            <span class="status-pill PASS" id="critiquePill">PASS</span>
            <button id="btnAutofix" class="btn" type="button">Autofix</button>
          </div>
        </div>
        <div class="doc-meta" id="critiqueSummary">0 errors · 0 warnings</div>
        <ul class="issue-list" id="issueList"></ul>
      </div>
    </aside>
  </main>

  <footer class="statusbar">
    <span id="coordStatus">x: -- mm  y: -- mm</span>
    <span id="hoverAnchorStatus">layer: --</span>
    <span id="revStatus">Rev #0 · idle</span>
  </footer>
</div>
<div class="toast" id="toast"></div>

<script>
(() => {{
  const TOKEN = {safe_token_js};
  const state = {{
    mode: "anchor",
    meta: null,
    revision: -1,
    zoom: 1.0,
    panX: 0,
    panY: 0,
    checkBg: false,
    showGrid: true,
    snapHalfMm: true,
    autoSave: false,
    pickedAnchor: null,
    selected: null,
    pendingSteps: {{}},
    pendingOverlays: {{}},
    drag: null,
    panning: null,
    highlightId: null,
    busy: false,
  }};

  const elStage = document.getElementById("stageWrap");
  const elFrame = document.getElementById("canvasFrame");
  const elSvgHost = document.getElementById("svgHost");
  const elOverlaySvg = document.getElementById("overlaySvg");
  const elError = document.getElementById("errorBanner");
  const elDocMeta = document.getElementById("docMeta");
  const elZoomReadout = document.getElementById("zoomReadout");
  const elCoordStatus = document.getElementById("coordStatus");
  const elHoverAnchor = document.getElementById("hoverAnchorStatus");
  const elRevStatus = document.getElementById("revStatus");
  const elAnchorReadout = document.getElementById("anchorReadout");
  const elSelectedId = document.getElementById("selectedIdTag");
  const elInspectorForm = document.getElementById("inspectorForm");
  const elCritiquePill = document.getElementById("critiquePill");
  const elCritiqueSummary = document.getElementById("critiqueSummary");
  const elIssueList = document.getElementById("issueList");
  const elBtnSave = document.getElementById("btnSave");
  const elBtnDiscard = document.getElementById("btnDiscard");
  const elBtnAutofix = document.getElementById("btnAutofix");
  const elToast = document.getElementById("toast");

  let toastTimer = null;
  function showToast(msg) {{
    elToast.textContent = msg;
    elToast.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => elToast.classList.remove("show"), 1800);
  }}

  function r2(v) {{
    return Math.round(v * 100) / 100;
  }}

  function snapMm(v) {{
    return state.snapHalfMm ? Math.round(v * 2) / 2 : r2(v);
  }}

  function pendingCount() {{
    return Object.keys(state.pendingSteps).length + Object.keys(state.pendingOverlays).length;
  }}

  function updateDirtyControls() {{
    const count = pendingCount();
    elBtnSave.disabled = count === 0 || state.busy;
    elBtnDiscard.disabled = count === 0 || state.busy;
    elBtnSave.textContent = count > 0 ? `Save to YAML (${{count}})` : "Save to YAML";
  }}

  function applyTransform() {{
    elFrame.style.transform = `translate(${{state.panX}}px, ${{state.panY}}px) scale(${{state.zoom}})`;
    elZoomReadout.textContent = `${{Math.round(state.zoom * 100)}}%`;
  }}

  function fitCanvas() {{
    if (!state.meta || !state.meta.canvas_mm) return;
    const W = state.meta.canvas_mm.width;
    const H = state.meta.canvas_mm.height;
    const pxPerMm = 3.7795275591;
    elFrame.style.width = `${{W * pxPerMm}}px`;
    elFrame.style.height = `${{H * pxPerMm}}px`;
    const rect = elStage.getBoundingClientRect();
    const zx = (rect.width - 48) / (W * pxPerMm);
    const zy = (rect.height - 48) / (H * pxPerMm);
    state.zoom = Math.max(0.25, Math.min(3.5, Math.min(zx, zy)));
    state.panX = 0;
    state.panY = 0;
    applyTransform();
  }}

  function clientToMm(clientX, clientY) {{
    if (!state.meta || !state.meta.canvas_mm) return null;
    const rect = elFrame.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return null;
    const x = ((clientX - rect.left) / rect.width) * state.meta.canvas_mm.width;
    const y = ((clientY - rect.top) / rect.height) * state.meta.canvas_mm.height;
    return {{ x, y }};
  }}

  function findLayerAt(x, y) {{
    if (!state.meta || !state.meta.layer_rects) return null;
    const entries = Object.entries(state.meta.layer_rects);
    for (let i = entries.length - 1; i >= 0; i--) {{
      const [id, r] = entries[i];
      if (x >= r.x_mm && x <= r.x_mm + r.w_mm && y >= r.y_mm && y <= r.y_mm + r.h_mm) {{
        const u = Math.max(0, Math.min(1, (x - r.x_mm) / Math.max(r.w_mm, 1e-6)));
        const v = Math.max(0, Math.min(1, (y - r.y_mm) / Math.max(r.h_mm, 1e-6)));
        return {{ ref: id, u: Math.round(u * 1000) / 1000, v: Math.round(v * 1000) / 1000, rect: r }};
      }}
    }}
    return null;
  }}

  function formatAnchorYaml(hit, x, y) {{
    if (hit) {{
      return `{{ref: "${{hit.ref}}", at: [${{hit.u}}, ${{hit.v}}]}}  # (${{r2(x)}}, ${{r2(y)}}) mm`;
    }}
    return `[${{r2(x)}}, ${{r2(y)}}]  # unit: mm`;
  }}

  function createSvgEl(tag, attrs) {{
    const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(attrs || {{}})) el.setAttribute(k, String(v));
    return el;
  }}

  function renderOverlayLayer() {{
    elOverlaySvg.innerHTML = "";
    if (!state.meta || !state.meta.canvas_mm) return;
    const W = state.meta.canvas_mm.width;
    const H = state.meta.canvas_mm.height;
    elOverlaySvg.setAttribute("viewBox", `0 0 ${{W}} ${{H}}`);
    elOverlaySvg.classList.toggle("interactive", state.mode === "drag");

    // 1. 10 mm metric grid
    if (state.showGrid) {{
      const gGrid = createSvgEl("g", {{ "pointer-events": "none", opacity: "0.55" }});
      for (let gx = 10; gx < W; gx += 10) {{
        gGrid.appendChild(createSvgEl("line", {{ x1: gx, y1: 0, x2: gx, y2: H, stroke: "#94A3B8", "stroke-width": "0.18", "stroke-dasharray": "0.8,0.8" }}));
        const t = createSvgEl("text", {{ x: gx + 0.6, y: 2.6, fill: "#64748B", "font-size": "2.3", "font-family": "monospace" }});
        t.textContent = String(gx);
        gGrid.appendChild(t);
      }}
      for (let gy = 10; gy < H; gy += 10) {{
        gGrid.appendChild(createSvgEl("line", {{ x1: 0, y1: gy, x2: W, y2: gy, stroke: "#94A3B8", "stroke-width": "0.18", "stroke-dasharray": "0.8,0.8" }}));
        const t = createSvgEl("text", {{ x: 0.6, y: gy - 0.5, fill: "#64748B", "font-size": "2.3", "font-family": "monospace" }});
        t.textContent = String(gy);
        gGrid.appendChild(t);
      }}
      elOverlaySvg.appendChild(gGrid);
    }}

    // 2. Highlight from clicked critique issue
    if (state.highlightId) {{
      const box = findHighlightBox(state.highlightId);
      if (box) {{
        elOverlaySvg.appendChild(createSvgEl("rect", {{
          x: box[0] - 0.8, y: box[1] - 0.8,
          width: Math.max(2, box[2] - box[0] + 1.6),
          height: Math.max(2, box[3] - box[1] + 1.6),
          fill: "rgba(185, 28, 28, 0.10)",
          stroke: "#B91C1C",
          "stroke-width": "0.55",
          "stroke-dasharray": "1.2,0.8",
          "pointer-events": "none",
        }}));
      }}
    }}

    // 3. Picked anchor crosshair
    if (state.mode === "anchor" && state.pickedAnchor) {{
      const pa = state.pickedAnchor;
      const gPin = createSvgEl("g", {{ "pointer-events": "none" }});
      if (pa.hit && pa.hit.rect) {{
        const r = pa.hit.rect;
        gPin.appendChild(createSvgEl("rect", {{
          x: r.x_mm, y: r.y_mm, width: r.w_mm, height: r.h_mm,
          fill: "none", stroke: "#1D4ED8", "stroke-width": "0.35", "stroke-dasharray": "1.2,0.8",
        }}));
      }}
      gPin.appendChild(createSvgEl("circle", {{ cx: pa.x, cy: pa.y, r: "1.1", fill: "#1D4ED8", stroke: "#FFFFFF", "stroke-width": "0.35" }}));
      elOverlaySvg.appendChild(gPin);
    }}

    // 4. Drag-to-Edit handles for steps and overlays
    if (state.mode === "drag") {{
      const gSteps = createSvgEl("g", {{}});
      for (const st of state.meta.steps || []) {{
        const p = state.pendingSteps[st.id] || {{}};
        const x = p.x ?? st.x_mm;
        const y = p.y ?? st.y_mm;
        const w = p.w ?? st.w_mm;
        const h = p.h ?? st.h_mm;
        const isSel = state.selected && state.selected.kind === "step" && state.selected.id === st.id;
        const rect = createSvgEl("rect", {{
          x, y, width: w, height: h,
          fill: isSel ? "rgba(29, 78, 216, 0.08)" : "rgba(29, 78, 216, 0.01)",
          stroke: isSel ? "#1D4ED8" : "rgba(29, 78, 216, 0.35)",
          "stroke-width": isSel ? "0.55" : "0.25",
          "stroke-dasharray": isSel ? "" : "1.2,0.8",
          style: "cursor: move;",
          "data-kind": "step",
          "data-id": st.id,
        }});
        rect.addEventListener("pointerdown", (ev) => startItemDrag(ev, "step", st));
        gSteps.appendChild(rect);
      }}
      elOverlaySvg.appendChild(gSteps);

      const gOvs = createSvgEl("g", {{}});
      for (const ov of state.meta.overlays || []) {{
        const bb = overlayDisplayBounds(ov);
        const isSel = state.selected && state.selected.kind === "overlay" && state.selected.id === ov.id;
        const rect = createSvgEl("rect", {{
          x: bb[0], y: bb[1],
          width: Math.max(3, bb[2] - bb[0]),
          height: Math.max(3, bb[3] - bb[1]),
          fill: isSel ? "rgba(29, 78, 216, 0.14)" : "rgba(29, 78, 216, 0.04)",
          stroke: isSel ? "#1D4ED8" : "rgba(15, 23, 42, 0.45)",
          "stroke-width": isSel ? "0.55" : "0.28",
          style: "cursor: move;",
          "data-kind": "overlay",
          "data-id": ov.id,
        }});
        rect.addEventListener("pointerdown", (ev) => startItemDrag(ev, "overlay", ov));
        gOvs.appendChild(rect);
      }}
      elOverlaySvg.appendChild(gOvs);
    }}
  }}

  function overlayDisplayBounds(ov) {{
    const p = state.pendingOverlays[ov.id] || {{}};
    const dx = computeOverlayDelta(ov, p).dx;
    const dy = computeOverlayDelta(ov, p).dy;
    const b = ov.bounds || [ov.x_mm - 2, ov.y_mm - 2, ov.x_mm + 2, ov.y_mm + 2];
    return [b[0] + dx, b[1] + dy, b[2] + dx, b[3] + dy];
  }}

  function computeOverlayDelta(ov, p) {{
    if (!p) return {{ dx: 0, dy: 0 }};
    if (ov.type === "elbow_callout" && Array.isArray(p.end)) {{
      return {{ dx: p.end[0] - ov.x2_mm, dy: p.end[1] - ov.y2_mm }};
    }}
    if ((ov.type === "arrow" || ov.type === "divider") && Array.isArray(p.from)) {{
      return {{ dx: p.from[0] - ov.x_mm, dy: p.from[1] - ov.y_mm }};
    }}
    if (Array.isArray(p.pos)) {{
      return {{ dx: p.pos[0] - ov.x_mm, dy: p.pos[1] - ov.y_mm }};
    }}
    return {{ dx: 0, dy: 0 }};
  }}

  function findHighlightBox(targetId) {{
    if (!state.meta) return null;
    for (const ov of state.meta.overlays || []) {{
      if (ov.id === targetId || (ov.svg_ids || []).includes(targetId)) return ov.bounds;
    }}
    for (const st of state.meta.steps || []) {{
      if (st.id === targetId || st.node_id === targetId || `image_${{st.node_id}}` === targetId) {{
        return [st.x_mm, st.y_mm, st.x_mm + st.w_mm, st.y_mm + st.h_mm];
      }}
    }}
    return null;
  }}

  function applyLiveSvgPreview(kind, item, dx, dy) {{
    const svgRoot = elSvgHost.querySelector("svg");
    if (!svgRoot) return;
    for (const sid of item.svg_ids || []) {{
      const node = svgRoot.getElementById(sid);
      if (node) {{
        node.setAttribute("transform", `translate(${{dx}}, ${{dy}})`);
      }}
    }}
  }}

  function startItemDrag(ev, kind, item) {{
    ev.stopPropagation();
    ev.preventDefault();
    const pt = clientToMm(ev.clientX, ev.clientY);
    if (!pt) return;
    state.selected = {{ kind, id: item.id }};
    renderInspector();
    const existing = kind === "step" ? state.pendingSteps[item.id] : state.pendingOverlays[item.id];
    const baseDx = kind === "step"
      ? ((existing && existing.x !== undefined ? existing.x : item.x_mm) - item.x_mm)
      : computeOverlayDelta(item, existing).dx;
    const baseDy = kind === "step"
      ? ((existing && existing.y !== undefined ? existing.y : item.y_mm) - item.y_mm)
      : computeOverlayDelta(item, existing).dy;
    state.drag = {{ kind, item, startPt: pt, baseDx, baseDy, moved: false }};
    renderOverlayLayer();
  }}

  function updateDrag(ev) {{
    const d = state.drag;
    if (!d) return;
    const pt = clientToMm(ev.clientX, ev.clientY);
    if (!pt) return;
    const W = state.meta.canvas_mm.width;
    const H = state.meta.canvas_mm.height;
    const rawDx = d.baseDx + (pt.x - d.startPt.x);
    const rawDy = d.baseDy + (pt.y - d.startPt.y);
    if (Math.hypot(pt.x - d.startPt.x, pt.y - d.startPt.y) > 0.15) d.moved = true;
    const it = d.item;

    if (d.kind === "step") {{
      const nx = Math.max(0, Math.min(W - it.w_mm, snapMm(it.x_mm + rawDx)));
      const ny = Math.max(0, Math.min(H - it.h_mm, snapMm(it.y_mm + rawDy)));
      state.pendingSteps[it.id] = {{
        ...(state.pendingSteps[it.id] || {{}}),
        unit: "mm", x: r2(nx), y: r2(ny), w: r2(it.w_mm), h: r2(it.h_mm),
      }};
      applyLiveSvgPreview("step", it, nx - it.x_mm, ny - it.y_mm);
      elCoordStatus.textContent = `step ${{it.id}}: x=${{r2(nx)}} mm  y=${{r2(ny)}} mm`;
    }} else {{
      const prev = state.pendingOverlays[it.id] || {{}};
      if (it.type === "elbow_callout") {{
        const ex = Math.max(0.5, Math.min(W - 0.5, snapMm(it.x2_mm + rawDx)));
        const ey = Math.max(0.5, Math.min(H - 0.5, snapMm(it.y2_mm + rawDy)));
        state.pendingOverlays[it.id] = {{ ...prev, unit: "mm", end: [r2(ex), r2(ey)] }};
        applyLiveSvgPreview("overlay", it, ex - it.x2_mm, ey - it.y2_mm);
      }} else if (it.type === "arrow" || it.type === "divider") {{
        const fx = Math.max(0, Math.min(W, snapMm(it.x_mm + rawDx)));
        const fy = Math.max(0, Math.min(H, snapMm(it.y_mm + rawDy)));
        const sdx = fx - it.x_mm;
        const sdy = fy - it.y_mm;
        const tx = Math.max(0, Math.min(W, r2(it.x2_mm + sdx)));
        const ty = Math.max(0, Math.min(H, r2(it.y2_mm + sdy)));
        state.pendingOverlays[it.id] = {{ ...prev, unit: "mm", from: [r2(fx), r2(fy)], to: [tx, ty] }};
        applyLiveSvgPreview("overlay", it, sdx, sdy);
      }} else {{
        const px = Math.max(0.2, Math.min(W - 0.2, snapMm(it.x_mm + rawDx)));
        const py = Math.max(0.2, Math.min(H - 0.2, snapMm(it.y_mm + rawDy)));
        state.pendingOverlays[it.id] = {{ ...prev, unit: "mm", pos: [r2(px), r2(py)] }};
        applyLiveSvgPreview("overlay", it, px - it.x_mm, py - it.y_mm);
      }}
      elCoordStatus.textContent = `overlay ${{it.id}}: Δ(${{r2(rawDx)}}, ${{r2(rawDy)}}) mm`;
    }}
    updateDirtyControls();
    renderInspector();
    renderOverlayLayer();
  }}

  async function finishDrag() {{
    const d = state.drag;
    state.drag = null;
    if (d && d.moved && state.autoSave) {{
      await savePending();
    }}
  }}

  function renderInspector() {{
    if (!state.selected || !state.meta) {{
      elSelectedId.textContent = "none";
      elInspectorForm.innerHTML = '<div class="empty-note">Switch to Drag-to-Edit and click any overlay or step box.</div>';
      return;
    }}
    elSelectedId.textContent = `${{state.selected.kind}}:${{state.selected.id}}`;
    if (state.selected.kind === "step") {{
      const st = (state.meta.steps || []).find((s) => s.id === state.selected.id);
      if (!st) return;
      const p = state.pendingSteps[st.id] || {{}};
      const x = p.x ?? st.x_mm, y = p.y ?? st.y_mm, w = p.w ?? st.w_mm, h = p.h ?? st.h_mm;
      elInspectorForm.innerHTML = `
        <div class="field-grid">
          <div class="field"><label>x (mm)</label><input id="inX" type="number" step="0.5" value="${{x}}" /></div>
          <div class="field"><label>y (mm)</label><input id="inY" type="number" step="0.5" value="${{y}}" /></div>
          <div class="field"><label>w (mm)</label><input id="inW" type="number" step="0.5" value="${{w}}" /></div>
          <div class="field"><label>h (mm)</label><input id="inH" type="number" step="0.5" value="${{h}}" /></div>
        </div>
        <button id="btnApplyField" class="btn" type="button">Stage Changes</button>`;
      document.getElementById("btnApplyField").onclick = async () => {{
        state.pendingSteps[st.id] = {{
          unit: "mm",
          x: r2(parseFloat(document.getElementById("inX").value)),
          y: r2(parseFloat(document.getElementById("inY").value)),
          w: r2(parseFloat(document.getElementById("inW").value)),
          h: r2(parseFloat(document.getElementById("inH").value)),
        }};
        updateDirtyControls();
        renderOverlayLayer();
        if (state.autoSave) await savePending();
      }};
    }} else {{
      const ov = (state.meta.overlays || []).find((o) => o.id === state.selected.id);
      if (!ov) return;
      const p = state.pendingOverlays[ov.id] || {{}};
      const isCallout = ov.type === "elbow_callout";
      const px = isCallout ? (p.end ? p.end[0] : ov.x2_mm) : (p.pos ? p.pos[0] : ov.x_mm);
      const py = isCallout ? (p.end ? p.end[1] : ov.y2_mm) : (p.pos ? p.pos[1] : ov.y_mm);
      const txtVal = p.text ?? p.label ?? ov.text ?? ov.label ?? "";
      const ptVal = p.font_size_pt ?? ov.font_size_pt ?? 9;
      const hasText = ov.type === "text" || ov.type === "elbow_callout" || ov.type === "scale_bar" || ov.text !== undefined;
      const isBox = ov.type === "box";
      const isRing = ov.type === "ring";
      elInspectorForm.innerHTML = `
        <div class="field-grid">
          <div class="field"><label>${{isCallout ? "end x" : "x"}} (mm)</label><input id="inOx" type="number" step="0.5" value="${{r2(px)}}" /></div>
          <div class="field"><label>${{isCallout ? "end y" : "y"}} (mm)</label><input id="inOy" type="number" step="0.5" value="${{r2(py)}}" /></div>
          ${{isBox ? `<div class="field"><label>w (mm)</label><input id="inOw" type="number" step="0.5" min="0.5" value="${{r2(p.w ?? ov.w_mm)}}" /></div>
          <div class="field"><label>h (mm)</label><input id="inOh" type="number" step="0.5" min="0.5" value="${{r2(p.h ?? ov.h_mm)}}" /></div>` : ""}}
          ${{isRing ? `<div class="field"><label>rx (mm)</label><input id="inOrx" type="number" step="0.5" min="0.3" value="${{r2(p.rx ?? ov.rx_mm)}}" /></div>
          <div class="field"><label>ry (mm)</label><input id="inOry" type="number" step="0.5" min="0.3" value="${{r2(p.ry ?? ov.ry_mm)}}" /></div>` : ""}}
        </div>
        ${{hasText ? `
        <div class="field" style="margin-bottom:8px;"><label>${{ov.type === "scale_bar" ? "label" : "text"}}</label><textarea id="inOtxt" rows="2"></textarea></div>
        <div class="field-grid">
          <div class="field"><label>font_size_pt</label><input id="inOpt" type="number" step="0.5" min="5" max="72" value="${{ptVal}}" /></div>
        </div>` : ""}}
        <button id="btnApplyOv" class="btn" type="button">Stage Changes</button>`;
      const txtEl = document.getElementById("inOtxt");
      if (txtEl) txtEl.value = txtVal;
      document.getElementById("btnApplyOv").onclick = async () => {{
        const patch = {{ ...(state.pendingOverlays[ov.id] || {{}}), unit: "mm" }};
        const nx = r2(parseFloat(document.getElementById("inOx").value));
        const ny = r2(parseFloat(document.getElementById("inOy").value));
        if (isCallout) patch.end = [nx, ny];
        else if (ov.type === "arrow" || ov.type === "divider") {{
          patch.from = [nx, ny];
          patch.to = [r2(ov.x2_mm + (nx - ov.x_mm)), r2(ov.y2_mm + (ny - ov.y_mm))];
        }} else patch.pos = [nx, ny];
        if (isBox) {{
          patch.w = r2(parseFloat(document.getElementById("inOw").value));
          patch.h = r2(parseFloat(document.getElementById("inOh").value));
        }}
        if (isRing) {{
          patch.rx = r2(parseFloat(document.getElementById("inOrx").value));
          patch.ry = r2(parseFloat(document.getElementById("inOry").value));
        }}
        if (txtEl) {{
          if (ov.type === "scale_bar") patch.label = txtEl.value;
          else patch.text = txtEl.value;
          patch.font_size_pt = parseFloat(document.getElementById("inOpt").value);
        }}
        state.pendingOverlays[ov.id] = patch;
        updateDirtyControls();
        renderOverlayLayer();
        if (state.autoSave) await savePending();
      }};
    }}
  }}

  function renderCritique() {{
    const cr = (state.meta && state.meta.critique) || {{ overall_status: "PASS", errors: 0, warnings: 0, issues: [] }};
    const safeStatus = ["PASS", "WARN", "FAIL"].includes(cr.overall_status) ? cr.overall_status : "PASS";
    elCritiquePill.textContent = safeStatus;
    elCritiquePill.className = `status-pill ${{safeStatus}}`;
    elCritiqueSummary.textContent = `${{cr.errors || 0}} errors · ${{cr.warnings || 0}} warnings`;
    elIssueList.replaceChildren();
    const issues = cr.issues || [];
    if (!issues.length) {{
      const emptyLi = document.createElement("li");
      emptyLi.className = "empty-note";
      emptyLi.textContent = "No layout or publication warnings detected.";
      elIssueList.appendChild(emptyLi);
      return;
    }}
    for (const issue of issues) {{
      const li = document.createElement("li");
      li.className = "issue-item";
      const head = document.createElement("div");
      head.className = "issue-head";
      const sev = document.createElement("span");
      const sevClass = issue.severity === "error" ? "error" : "warning";
      sev.className = `issue-sev ${{sevClass}}`;
      sev.textContent = issue.code || "ISSUE";
      const target = document.createElement("span");
      target.textContent = issue.target_id || "";
      head.appendChild(sev);
      head.appendChild(target);
      const msg = document.createElement("div");
      msg.className = "issue-msg";
      msg.textContent = issue.message || "";
      li.appendChild(head);
      li.appendChild(msg);
      li.onclick = () => {{
        state.highlightId = issue.target_id || null;
        renderOverlayLayer();
      }};
      elIssueList.appendChild(li);
    }}
  }}

  async function apiPost(path, payload) {{
    const resp = await fetch(path, {{
      method: "POST",
      headers: {{
        "Content-Type": "application/json",
        "X-SciDrawing-Token": TOKEN,
      }},
      body: JSON.stringify(payload || {{}}),
    }});
    const data = await resp.json().catch(() => ({{ ok: false, error: `HTTP ${{resp.status}}` }}));
    if (!resp.ok) throw new Error(data.error || `Request failed (${{resp.status}})`);
    return data;
  }}

  async function loadMetaAndSvg(fitFirst = false) {{
    const metaResp = await fetch("/api/meta", {{ cache: "no-store" }});
    const meta = await metaResp.json();
    state.meta = meta;
    state.revision = meta.revision ?? 0;
    if (meta.canvas_mm) {{
      elDocMeta.textContent = `${{meta.canvas_mm.width}} × ${{meta.canvas_mm.height}} mm`;
    }}
    if (meta.last_error) {{
      elError.style.display = "block";
      elError.textContent = `Build error: ${{meta.last_error}}`;
    }} else {{
      elError.style.display = "none";
      elError.textContent = "";
    }}
    elRevStatus.textContent = `Rev #${{state.revision}} · ${{Math.round(meta.last_build_ms || 0)}} ms · watching`;
    const svgResp = await fetch(`/api/svg?rev=${{state.revision}}`, {{ cache: "no-store" }});
    if (svgResp.ok) {{
      const svgText = await svgResp.text();
      elSvgHost.innerHTML = svgText;
    }}
    if (fitFirst) fitCanvas();
    renderCritique();
    renderInspector();
    renderOverlayLayer();
  }}

  async function savePending() {{
    if (!pendingCount() || state.busy) return;
    state.busy = true;
    updateDirtyControls();
    try {{
      await apiPost("/api/patch", {{
        step_updates: state.pendingSteps,
        overlay_updates: state.pendingOverlays,
        backup: true,
        rebuild: true,
      }});
      state.pendingSteps = {{}};
      state.pendingOverlays = {{}};
      await loadMetaAndSvg(false);
      showToast("Saved to flow.yaml & rebuilt");
    }} catch (err) {{
      elError.style.display = "block";
      elError.textContent = String(err.message || err);
    }} finally {{
      state.busy = false;
      updateDirtyControls();
    }}
  }}

  // Mode buttons
  for (const btn of document.querySelectorAll(".segmented button")) {{
    btn.onclick = () => {{
      state.mode = btn.dataset.mode;
      for (const b of document.querySelectorAll(".segmented button")) {{
        b.classList.toggle("active", b === btn);
      }}
      elStage.classList.toggle("mode-anchor", state.mode === "anchor");
      elStage.classList.toggle("mode-pan", state.mode === "pan");
      renderOverlayLayer();
    }};
  }}

  document.getElementById("btnZoomIn").onclick = () => {{ state.zoom = Math.min(5, state.zoom * 1.2); applyTransform(); }};
  document.getElementById("btnZoomOut").onclick = () => {{ state.zoom = Math.max(0.2, state.zoom / 1.2); applyTransform(); }};
  document.getElementById("btnZoomFit").onclick = () => fitCanvas();
  document.getElementById("btnBgToggle").onclick = (ev) => {{
    state.checkBg = !state.checkBg;
    elFrame.classList.toggle("bg-check", state.checkBg);
    ev.currentTarget.textContent = state.checkBg ? "Bg: Check" : "Bg: White";
    ev.currentTarget.classList.toggle("active", state.checkBg);
  }};
  document.getElementById("btnGridToggle").onclick = (ev) => {{
    state.showGrid = !state.showGrid;
    ev.currentTarget.classList.toggle("active", state.showGrid);
    renderOverlayLayer();
  }};
  document.getElementById("chkSnap").onchange = (ev) => {{ state.snapHalfMm = ev.target.checked; }};
  document.getElementById("chkAutoSave").onchange = (ev) => {{ state.autoSave = ev.target.checked; }};
  elBtnSave.onclick = () => savePending();
  elBtnDiscard.onclick = async () => {{
    state.pendingSteps = {{}};
    state.pendingOverlays = {{}};
    updateDirtyControls();
    await loadMetaAndSvg(false);
    showToast("Discarded unsaved edits");
  }};
  document.getElementById("btnRebuild").onclick = async () => {{
    try {{
      await apiPost("/api/rebuild", {{}});
      await loadMetaAndSvg(false);
      showToast("Rebuilt from flow.yaml");
    }} catch (err) {{
      elError.style.display = "block";
      elError.textContent = String(err.message || err);
    }}
  }};
  elBtnAutofix.onclick = async () => {{
    elBtnAutofix.disabled = true;
    try {{
      const res = await apiPost("/api/autofix", {{}});
      await loadMetaAndSvg(false);
      const count = (res.moved ? res.moved.length : 0) + (res.resized ? res.resized.length : 0);
      showToast(count > 0 ? `Autofix adjusted ${{count}} item(s)` : "No autofix changes needed");
    }} catch (err) {{
      elError.style.display = "block";
      elError.textContent = String(err.message || err);
    }} finally {{
      elBtnAutofix.disabled = false;
    }}
  }};
  document.getElementById("btnCopyAnchor").onclick = async () => {{
    const text = elAnchorReadout.textContent.trim();
    if (!text) return;
    try {{
      await navigator.clipboard.writeText(text);
      showToast("Copied anchor YAML");
    }} catch {{
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      showToast("Copied anchor YAML");
    }}
  }};

  // Stage pointer interactions (zoom, pan, anchor picker, drag completion)
  elStage.addEventListener("wheel", (ev) => {{
    ev.preventDefault();
    const factor = ev.deltaY < 0 ? 1.12 : 1 / 1.12;
    state.zoom = Math.max(0.2, Math.min(6, state.zoom * factor));
    applyTransform();
  }}, {{ passive: false }});

  elStage.addEventListener("pointerdown", (ev) => {{
    if (state.mode === "pan" || ev.button === 1) {{
      state.panning = {{ x: ev.clientX, y: ev.clientY, panX: state.panX, panY: state.panY }};
      elStage.classList.add("panning");
    }} else if (state.mode === "anchor" && ev.button === 0) {{
      const pt = clientToMm(ev.clientX, ev.clientY);
      if (!pt) return;
      const hit = findLayerAt(pt.x, pt.y);
      state.pickedAnchor = {{ x: pt.x, y: pt.y, hit }};
      elAnchorReadout.textContent = formatAnchorYaml(hit, pt.x, pt.y);
      renderOverlayLayer();
    }}
  }});

  window.addEventListener("pointermove", (ev) => {{
    if (state.drag) {{
      updateDrag(ev);
      return;
    }}
    if (state.panning) {{
      state.panX = state.panning.panX + (ev.clientX - state.panning.x);
      state.panY = state.panning.panY + (ev.clientY - state.panning.y);
      applyTransform();
      return;
    }}
    const pt = clientToMm(ev.clientX, ev.clientY);
    if (!pt) return;
    elCoordStatus.textContent = `x: ${{r2(pt.x).toFixed(2)}} mm  y: ${{r2(pt.y).toFixed(2)}} mm`;
    const hit = findLayerAt(pt.x, pt.y);
    if (hit) {{
      elHoverAnchor.textContent = `{{ref: "${{hit.ref}}", at: [${{hit.u}}, ${{hit.v}}]}}`;
    }} else {{
      elHoverAnchor.textContent = "layer: canvas";
    }}
  }});

  window.addEventListener("pointerup", () => {{
    if (state.panning) {{
      state.panning = null;
      elStage.classList.remove("panning");
    }}
    if (state.drag) {{
      finishDrag();
    }}
  }});

  // Live watch polling
  setInterval(async () => {{
    if (state.busy || state.drag) return;
    try {{
      const resp = await fetch("/api/status", {{ cache: "no-store" }});
      if (!resp.ok) return;
      const st = await resp.json();
      if (st.revision !== state.revision && pendingCount() === 0) {{
        await loadMetaAndSvg(false);
      }}
    }} catch {{
      // Server stopped or restarting
    }}
  }}, 1200);

  loadMetaAndSvg(true);
}})();
</script>
</body>
</html>
"""


class PreviewSession:
    """Thread-safe local HTTP live-reload & drag/anchor-picker session bound strictly to 127.0.0.1."""

    def __init__(
        self,
        flow_yaml: Path,
        out_dir: Path | None = None,
        *,
        port: int = 0,
        quality: str = "preview",
    ) -> None:
        self.flow_yaml = Path(flow_yaml).resolve()
        if not self.flow_yaml.is_file():
            raise FileNotFoundError(f"flow.yaml not found: {self.flow_yaml}")
        self.out_dir = (
            Path(out_dir).resolve()
            if out_dir is not None
            else (self.flow_yaml.parent / "figure.project").resolve()
        )
        self.requested_port = int(port)
        self.quality = quality
        self.token = secrets.token_urlsafe(32)

        self._lock = threading.RLock()
        self._revision = 0
        self._building = False
        self._last_build_ms = 0.0
        self._last_error: str | None = None
        self._last_ir: dict[str, Any] | None = None
        self._last_flow: dict[str, Any] | None = None
        self._meta_cache: dict[str, Any] = {}
        self._watched_sig: tuple[tuple[str, int, int], ...] = ()
        self._watched_count = 1

        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        if self._httpd is None:
            return self.requested_port
        return int(self._httpd.server_address[1])

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    def _build_meta_locked(self, flow: dict[str, Any], ir: dict[str, Any]) -> dict[str, Any]:
        canvas_mm = dict(ir["meta"]["canvas_mm"])
        fig_font = ir["meta"].get("font_family", "Arial")
        fig_cjk = ir["meta"].get("cjk_font_family") or flow.get("cjk_font_family")
        with _figure_cjk_context(fig_cjk):
            rects = layer_rects(ir, self.out_dir)

            steps_meta: list[dict[str, Any]] = []
            layer_rects_meta: dict[str, dict[str, Any]] = {}
            scene_nodes = [n for n in ir["layout"]["nodes"] if n["kind"] == "scene_group"]
            obj_map = {o["object_id"]: o for o in ir["geometry_nodes"]}
            group_map = {g["group_id"]: g for g in ir["scene_groups"]}

            for idx, (step, node) in enumerate(zip(flow.get("steps", []), scene_nodes), start=1):
                step_id = str(step.get("id") if step.get("id") is not None else idx)
                nid = node["node_id"]
                gid = node["ref_id"]
                gen = obj_map[group_map[gid]["member_object_ids"][0]]["generator"]
                fitted, is_circle = rects.get(nid, ((node["x_mm"], node["y_mm"], node["w_mm"], node["h_mm"]), False))
                fx, fy, fw, fh = (float(v) for v in fitted)
                svg_ids = [f"image_{nid}", f"panel_{nid}", f"asset_{gid}", f"external_svg_{nid}_{group_map[gid]['member_object_ids'][0]}"]
                steps_meta.append(
                    {
                        "id": step_id,
                        "node_id": nid,
                        "index": idx,
                        "x_mm": _r2(node["x_mm"]),
                        "y_mm": _r2(node["y_mm"]),
                        "w_mm": _r2(node["w_mm"]),
                        "h_mm": _r2(node["h_mm"]),
                        "img_rect": [_r2(fx), _r2(fy), _r2(fw), _r2(fh)],
                        "circle": bool(is_circle),
                        "generator": gen,
                        "svg_ids": svg_ids,
                    }
                )
                layer_rects_meta[step_id] = {
                    "x_mm": _r2(fx),
                    "y_mm": _r2(fy),
                    "w_mm": _r2(fw),
                    "h_mm": _r2(fh),
                    "node_id": nid,
                    "circle": bool(is_circle),
                }

            raw_ov_by_id = {
                str(ov.get("id") if ov.get("id") is not None else f"canvas_{idx}"): ov
                for idx, ov in enumerate(flow.get("overlays") or [])
                if isinstance(ov, dict)
            }
            parts_by_prefix: dict[str, list[dict[str, Any]]] = {}
            try:
                for part in canvas_marks(ir, self.out_dir):
                    pid = part["id"]
                    parts_by_prefix.setdefault(pid, []).append(part)
            except Exception:
                pass

            overlays_meta: list[dict[str, Any]] = []
            for ov in ir["layout"].get("overlays", []):
                oid = ov["id"]
                otype = ov["type"]
                raw_ov = raw_ov_by_id.get(oid, {})
                svg_ids = [f"{oid}_text"] if otype == "elbow_callout" else [oid, f"{oid}_text", f"{oid}_bg"]
                if otype == "text":
                    bb = mark_bounds(ov, fig_font, cjk_font=fig_cjk)
                elif otype == "box":
                    bb = (ov["x_mm"], ov["y_mm"], ov["x_mm"] + ov["w_mm"], ov["y_mm"] + ov["h_mm"])
                elif otype == "ring":
                    bb = (ov["x_mm"] - ov["rx_mm"], ov["y_mm"] - ov["ry_mm"], ov["x_mm"] + ov["rx_mm"], ov["y_mm"] + ov["ry_mm"])
                elif otype in ("arrow", "divider", "scale_bar"):
                    x0, x1 = sorted((ov["x_mm"], ov["x2_mm"]))
                    y0, y1 = sorted((ov["y_mm"], ov["y2_mm"]))
                    bb = (x0 - 1.5, y0 - 1.5, x1 + 1.5, y1 + 1.5)
                elif otype == "elbow_callout":
                    txt_parts = parts_by_prefix.get(f"{oid}_text")
                    if txt_parts:
                        bb = mark_bounds(txt_parts[0], fig_font, cjk_font=fig_cjk)
                    else:
                        bb = (ov["x2_mm"] - 4.0, ov["y2_mm"] - 2.5, ov["x2_mm"] + 4.0, ov["y2_mm"] + 2.5)
                else:
                    bb = (ov["x_mm"], ov["y_mm"], ov["x_mm"] + ov.get("w_mm", 8.0), ov["y_mm"] + ov.get("h_mm", 8.0))

                entry: dict[str, Any] = {
                    "id": oid,
                    "type": otype,
                    "x_mm": _r2(ov["x_mm"]),
                    "y_mm": _r2(ov["y_mm"]),
                    "bounds": [_r2(v) for v in bb],
                    "svg_ids": svg_ids,
                    "locked": bool(raw_ov.get("locked", False)),
                }
                for k in ("x2_mm", "y2_mm", "w_mm", "h_mm", "rx_mm", "ry_mm", "text", "label", "font_size_pt", "align", "side"):
                    if k in ov:
                        entry[k] = _r2(ov[k]) if isinstance(ov[k], float) else ov[k]
                overlays_meta.append(entry)

            critique_summary: dict[str, Any] = {
                "overall_status": "PASS",
                "errors": 0,
                "warnings": 0,
                "issues": [],
            }
            try:
                report = audit_figure_project(self.out_dir, base_dir=self.out_dir)
                critique_summary = {
                    "overall_status": report.get("overall_status", "PASS"),
                    "errors": int(report.get("summary", {}).get("errors", 0)),
                    "warnings": int(report.get("summary", {}).get("warnings", 0)),
                    "issues": [
                        {
                            "layer": iss.get("layer", ""),
                            "code": iss.get("code", ""),
                            "severity": iss.get("severity", "warning"),
                            "target_id": iss.get("target_id", ""),
                            "message": iss.get("message", ""),
                            "suggested_patch": iss.get("suggested_patch"),
                        }
                        for iss in report.get("issues", [])
                    ],
                }
            except Exception as exc:
                critique_summary = {
                    "overall_status": "WARN",
                    "errors": 0,
                    "warnings": 1,
                    "issues": [
                        {
                            "layer": "L5_AUDIT",
                            "code": "AUDIT_SKIPPED",
                            "severity": "warning",
                            "target_id": "figure",
                            "message": str(exc),
                        }
                    ],
                }

            return {
                "ok": True,
                "revision": self._revision,
                "last_build_ms": self._last_build_ms,
                "last_error": self._last_error,
                "canvas_mm": canvas_mm,
                "steps": steps_meta,
                "layer_rects": layer_rects_meta,
                "overlays": overlays_meta,
                "critique": critique_summary,
            }

    def rebuild(self) -> dict[str, Any]:
        """Compile ``flow.yaml`` into ``out_dir`` and refresh live metadata and critique."""
        with self._lock:
            self._building = True
            t0 = time.perf_counter()
            watched = _collect_watched_files(self.flow_yaml)
            self._watched_count = len(watched)
            self._watched_sig = _mtime_signature(watched)
            try:
                flow = load_flow_spec(self.flow_yaml)
                ir, _, _ = compile_flow_spec(
                    flow,
                    self.flow_yaml,
                    self.out_dir,
                    self.quality,
                    style=None,
                    changes=(),
                    samples=None,
                    paper_style=None,
                )
                self._revision += 1
                self._last_build_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                self._last_error = None
                self._last_ir = ir
                self._last_flow = flow
                self._meta_cache = self._build_meta_locked(flow, ir)
                return copy.deepcopy(self._meta_cache)
            except Exception as exc:
                self._revision += 1
                self._last_build_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                self._last_error = str(exc)
                fallback_canvas = {"width": 183.0, "height": 105.0}
                try:
                    raw = load_yaml_rt(self.flow_yaml)
                    if isinstance(raw, dict):
                        c = raw.get("canvas") or CANVAS_PRESETS.get(raw.get("canvas_preset"))
                        if c and len(c) == 2:
                            fallback_canvas = {"width": float(c[0]), "height": float(c[1])}
                except Exception:
                    pass
                self._meta_cache = {
                    "ok": False,
                    "revision": self._revision,
                    "last_build_ms": self._last_build_ms,
                    "last_error": self._last_error,
                    "canvas_mm": fallback_canvas,
                    "steps": self._meta_cache.get("steps", []),
                    "layer_rects": self._meta_cache.get("layer_rects", {}),
                    "overlays": self._meta_cache.get("overlays", []),
                    "critique": {
                        "overall_status": "FAIL",
                        "errors": 1,
                        "warnings": 0,
                        "issues": [
                            {
                                "layer": "L0_BUILD",
                                "code": "BUILD_ERROR",
                                "severity": "error",
                                "target_id": "flow.yaml",
                                "message": self._last_error,
                            }
                        ],
                    },
                }
                return copy.deepcopy(self._meta_cache)
            finally:
                self._building = False

    def check_watch_and_status(self) -> dict[str, Any]:
        """Check source file mtimes, auto-rebuilding on disk changes, and return status."""
        with self._lock:
            watched = _collect_watched_files(self.flow_yaml)
            sig = _mtime_signature(watched)
            if sig != self._watched_sig and not self._building:
                self.rebuild()
            c = self._meta_cache.get("canvas_mm") or {"width": 183.0, "height": 105.0}
            return {
                "ok": self._last_error is None,
                "revision": self._revision,
                "building": self._building,
                "last_build_ms": self._last_build_ms,
                "last_error": self._last_error,
                "flow_yaml": str(self.flow_yaml),
                "out_dir": str(self.out_dir),
                "watched_files": self._watched_count,
                "canvas_mm": [c["width"], c["height"]],
            }

    def get_meta(self) -> dict[str, Any]:
        with self._lock:
            if not self._meta_cache:
                self.rebuild()
            return copy.deepcopy(self._meta_cache)

    def get_svg_bytes(self) -> bytes | None:
        with self._lock:
            svg_path = self.out_dir / "figure_editable.svg"
            if not svg_path.is_file():
                self.rebuild()
            if not svg_path.is_file():
                return None
            return svg_path.read_bytes()

    def apply_patch(
        self,
        step_updates: dict[str, dict[str, Any]] | None = None,
        overlay_updates: dict[str, dict[str, Any]] | None = None,
        *,
        backup: bool = True,
        rebuild: bool = True,
    ) -> tuple[int, dict[str, Any]]:
        clean_steps = _validate_patch_dict(step_updates, _STEP_ALLOWED_KEYS, "step_updates")
        clean_overlays = _validate_patch_dict(overlay_updates, _OVERLAY_ALLOWED_KEYS, "overlay_updates")
        with self._lock:
            if any(upd.get("unit") == "mm" for upd in clean_overlays.values()):
                try:
                    raw_flow = load_yaml_rt(self.flow_yaml)
                    ref_ir: dict[str, Any] | None = None
                    try:
                        ref_ir = flow_to_ir(load_flow_spec(self.flow_yaml), self.flow_yaml, data_dir=self.out_dir)
                    except Exception:
                        ref_ir = self._last_ir
                    if isinstance(raw_flow, dict) and isinstance(ref_ir, dict):
                        raw_ov_by_id = {
                            str(ov.get("id") if ov.get("id") is not None else f"canvas_{idx}"): ov
                            for idx, ov in enumerate(raw_flow.get("overlays") or [])
                            if isinstance(ov, dict)
                        }
                        ir_ov_by_id = {
                            ov["id"]: ov
                            for ov in (ref_ir.get("layout", {}).get("overlays") or [])
                            if isinstance(ov, dict) and "id" in ov
                        }
                        for oid, upd in clean_overlays.items():
                            if upd.get("unit") == "mm":
                                complete_overlay_mm_patch(raw_ov_by_id.get(oid), ir_ov_by_id.get(oid), upd)
                except Exception:
                    pass
            patch_res = patch_flow_yaml(
                self.flow_yaml,
                step_updates=clean_steps,
                overlay_updates=clean_overlays,
                backup=bool(backup),
                dry_run=False,
            )
            if rebuild:
                meta = self.rebuild()
                if not meta.get("ok"):
                    return 422, {
                        "ok": False,
                        "patch": patch_res,
                        "revision": self._revision,
                        "error": self._last_error,
                        "meta": meta,
                    }
                return 200, {
                    "ok": True,
                    "patch": patch_res,
                    "revision": self._revision,
                    "build_ms": self._last_build_ms,
                    "meta": meta,
                }
            self._watched_sig = _mtime_signature(_collect_watched_files(self.flow_yaml))
            return 200, {"ok": True, "patch": patch_res, "revision": self._revision}

    def run_autofix(self) -> tuple[int, dict[str, Any]]:
        with self._lock:
            target_ir: dict[str, Any] | None = None
            try:
                flow = load_flow_spec(self.flow_yaml)
                target_ir = flow_to_ir(flow, self.flow_yaml, data_dir=self.out_dir)
            except Exception as exc:
                if self._last_ir is not None:
                    target_ir = self._last_ir
                else:
                    return 422, {"ok": False, "error": f"Cannot parse flow.yaml for autofix: {exc}"}

            overlay_updates: dict[str, dict[str, Any]] = {}
            moved: list[dict[str, Any]] = []
            resized: list[dict[str, Any]] = []

            # Prefer Wave 1A's layout solver if installed/merged, otherwise use deterministic fallback.
            with _figure_cjk_context(target_ir.get("meta")):
                try:
                    from sci_fig.compositor.auto_layout import solve_canvas_overlays  # type: ignore[import-not-found]

                    ir_copy = copy.deepcopy(target_ir)
                    raw_flow = load_yaml_rt(self.flow_yaml)
                    raw_ov_by_id = {
                        str(ov.get("id", f"canvas_{idx}")): ov
                        for idx, ov in enumerate(raw_flow.get("overlays") or [])
                        if isinstance(ov, dict)
                    }
                    locked_ids = {
                        oid for oid, ov in raw_ov_by_id.items() if ov.get("locked") is True
                    }
                    report = solve_canvas_overlays(ir_copy, self.out_dir, locked_ids=locked_ids, autofix=True)
                    moved = list(report.get("moved", []))
                    resized = list(report.get("resized", []))
                    by_id = {ov["id"]: ov for ov in ir_copy.get("layout", {}).get("overlays", [])}
                    for rec in moved:
                        oid = rec.get("id")
                        if oid in by_id:
                            ov = by_id[oid]
                            raw_ov = raw_ov_by_id.get(oid, {})
                            upd = overlay_updates.setdefault(oid, {})
                            if ov["type"] == "elbow_callout":
                                upd["unit"] = "mm"
                                upd["end"] = [_r2(ov["x2_mm"]), _r2(ov["y2_mm"])]
                                if "side" in ov:
                                    upd["side"] = ov["side"]
                                if (
                                    "elbow_mm" in ov
                                    and isinstance(ov["elbow_mm"], (list, tuple))
                                    and len(ov["elbow_mm"]) == 2
                                ):
                                    upd["elbow"] = [_r2(ov["elbow_mm"][0]), _r2(ov["elbow_mm"][1])]
                                complete_overlay_mm_patch(raw_ov, ov, upd)
                            else:
                                raw_pos = raw_ov.get("pos") if isinstance(raw_ov, dict) else None
                                src_bind = (
                                    (ov.get("bindings") or {}).get("pos")
                                    if isinstance(ov.get("bindings"), dict)
                                    else None
                                )
                                if (
                                    isinstance(raw_pos, dict)
                                    and isinstance(src_bind, dict)
                                    and "offset_mm" in src_bind
                                ):
                                    new_bind = dict(raw_pos)
                                    new_bind["offset_mm"] = [
                                        _r2(src_bind["offset_mm"][0]),
                                        _r2(src_bind["offset_mm"][1]),
                                    ]
                                    upd["pos"] = new_bind
                                else:
                                    upd["unit"] = "mm"
                                    upd["pos"] = [_r2(ov["x_mm"]), _r2(ov["y_mm"])]
                                    complete_overlay_mm_patch(raw_ov, ov, upd)
                    for rec in resized:
                        oid = rec.get("id")
                        if oid in by_id and "font_size_pt" in by_id[oid]:
                            overlay_updates.setdefault(oid, {})["font_size_pt"] = float(by_id[oid]["font_size_pt"])
                except ImportError:
                    overlay_updates, moved, resized = _fallback_autofix_overlays(
                        self.flow_yaml, target_ir, self.out_dir
                    )

            patch_res = patch_flow_yaml(
                self.flow_yaml,
                overlay_updates=overlay_updates,
                backup=True,
                dry_run=False,
            )
            meta = self.rebuild()
            status_code = 200 if meta.get("ok") else 422
            return status_code, {
                "ok": bool(meta.get("ok")),
                "moved": moved,
                "resized": resized,
                "patch": patch_res,
                "revision": self._revision,
                "meta": meta,
                "error": self._last_error,
            }

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        session = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

            def _send_bytes(self, code: int, body: bytes, content_type: str) -> None:
                self.send_response(code)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)

            def _send_json(self, code: int, payload: dict[str, Any]) -> None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self._send_bytes(code, raw, "application/json; charset=utf-8")

            def _allowed_hosts(self) -> set[str]:
                p = session.port
                hosts = {f"127.0.0.1:{p}", f"localhost:{p}", f"[::1]:{p}"}
                if p == 80:
                    hosts.update({"127.0.0.1", "localhost", "[::1]"})
                return hosts

            def _allowed_origins(self) -> set[str]:
                return {f"http://{h}" for h in self._allowed_hosts()}

            def _check_host(self) -> bool:
                host = (self.headers.get("Host") or "").strip().lower()
                if host not in self._allowed_hosts():
                    self._send_json(403, {"ok": False, "error": "FORBIDDEN invalid Host header"})
                    return False
                return True

            def _check_origin(self) -> bool:
                if "Origin" in self.headers:
                    origin = (self.headers.get("Origin") or "").strip().lower()
                    if origin not in self._allowed_origins():
                        self._send_json(403, {"ok": False, "error": "FORBIDDEN invalid Origin header"})
                        return False
                return True

            def _check_csrf(self) -> bool:
                provided = self.headers.get("X-SciDrawing-Token", "")
                if not provided or not hmac.compare_digest(provided, session.token):
                    self._send_json(403, {"ok": False, "error": "FORBIDDEN missing or invalid X-SciDrawing-Token"})
                    return False
                return True

            def _read_json_body(self) -> dict[str, Any] | None:
                raw_len = self.headers.get("Content-Length", "0")
                try:
                    length = int(raw_len)
                except ValueError:
                    self._send_json(400, {"ok": False, "error": "Invalid Content-Length"})
                    return None
                if length < 0 or length > _MAX_BODY_BYTES:
                    self._send_json(413, {"ok": False, "error": "Request body exceeds 1 MiB limit"})
                    return None
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    parsed = json.loads(raw.decode("utf-8"))
                except Exception as exc:
                    self._send_json(400, {"ok": False, "error": f"Invalid JSON body: {exc}"})
                    return None
                if not isinstance(parsed, dict):
                    self._send_json(400, {"ok": False, "error": "Expected a JSON object body"})
                    return None
                return parsed

            def do_GET(self) -> None:
                if not self._check_host():
                    return
                path = urlparse(self.path).path
                if path == "/":
                    page = _render_inspector_html(session.token, session.flow_yaml.name).encode("utf-8")
                    self._send_bytes(200, page, "text/html; charset=utf-8")
                    return
                if path == "/api/status":
                    self._send_json(200, session.check_watch_and_status())
                    return
                if path == "/api/meta":
                    self._send_json(200, session.get_meta())
                    return
                if path == "/api/svg":
                    svg_bytes = session.get_svg_bytes()
                    if svg_bytes is None:
                        self._send_json(404, {"ok": False, "error": session._last_error or "SVG not available"})
                        return
                    self._send_bytes(200, svg_bytes, "image/svg+xml; charset=utf-8")
                    return
                self._send_json(404, {"ok": False, "error": f"Not found: {path}"})

            def do_POST(self) -> None:
                if not self._check_host():
                    return
                if not self._check_origin():
                    return
                path = urlparse(self.path).path
                if path not in ("/api/patch", "/api/rebuild", "/api/autofix"):
                    self._send_json(404, {"ok": False, "error": f"Not found: {path}"})
                    return
                if not self._check_csrf():
                    return
                body = self._read_json_body()
                if body is None:
                    return
                if path == "/api/patch":
                    try:
                        code, payload = session.apply_patch(
                            step_updates=body.get("step_updates"),
                            overlay_updates=body.get("overlay_updates"),
                            backup=bool(body.get("backup", True)),
                            rebuild=bool(body.get("rebuild", True)),
                        )
                    except ValueError as exc:
                        self._send_json(400, {"ok": False, "error": str(exc)})
                        return
                    self._send_json(code, payload)
                    return
                if path == "/api/rebuild":
                    meta = session.rebuild()
                    self._send_json(200 if meta.get("ok") else 422, {"ok": bool(meta.get("ok")), "meta": meta, "revision": session._revision})
                    return
                if path == "/api/autofix":
                    code, payload = session.run_autofix()
                    self._send_json(code, payload)
                    return

        return _Handler

    def start(self) -> "PreviewSession":
        """Perform initial build and start the 127.0.0.1 HTTP server in a managed background thread."""
        if self._httpd is not None:
            return self
        self.rebuild()

        class _LocalThreadingServer(ThreadingHTTPServer):
            daemon_threads = True
            allow_reuse_address = True

        self._httpd = _LocalThreadingServer(("127.0.0.1", self.requested_port), self._make_handler())
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            kwargs={"poll_interval": 0.05},
            name=f"scidrawing-preview-{self.port}",
            daemon=True,
        )
        self._thread.start()
        return self

    def stop(self) -> None:
        """Stop the HTTP server and join its worker thread cleanly with zero leaked threads."""
        httpd = self._httpd
        thread = self._thread
        self._httpd = None
        self._thread = None
        if httpd is not None:
            try:
                httpd.shutdown()
            finally:
                httpd.server_close()
        if thread is not None and thread.is_alive():
            thread.join(timeout=2.0)

    def __enter__(self) -> "PreviewSession":
        return self.start()

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.stop()


def serve_preview(
    flow_yaml: Path,
    out_dir: Path | None = None,
    port: int = 8765,
    open_browser: bool = False,
    *,
    block: bool = False,
) -> PreviewSession:
    """Start a local preview server bound to ``127.0.0.1`` and optionally open a browser or block."""
    session = PreviewSession(flow_yaml, out_dir=out_dir, port=port)
    session.start()
    if open_browser:
        webbrowser.open(session.url)
    if block:
        try:
            while session._thread is not None and session._thread.is_alive():
                session._thread.join(timeout=0.5)
        except KeyboardInterrupt:
            pass
        finally:
            session.stop()
    return session
