"""Lightweight scientific text & evidence truth manifest checker.

Verifies that approved scientific labels, chemical formulas, units, and evidence
disclosures appear verbatim (up to valid chemical/math typographic script forms)
in BOTH `figure_editable.svg` and `figure_editable.pptx`, that zero forbidden
terms appear, and that declared native overlays remain native editable PPTX text
shapes rather than being silently rasterized.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union
from xml.etree import ElementTree as ET

from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from sci_fig.backends.external_svg import _is_el_display_none
from sci_fig.compositor.chem_text import (
    _UNICODE_SUB_MAP,
    _UNICODE_SUPER_MAP,
    strip_rich_markup,
)
from sci_fig.validation.publication_audit import (
    _get_svg_prop,
    _is_svg_element_hidden,
    _iter_pptx_shapes,
    _local_tag,
)

SUPPORTED_MANIFEST_VERSION = 1

_ALLOWED_TOP_KEYS = frozenset({
    "version",
    "required_labels",
    "required_disclosures",
    "forbidden_terms",
    "editability",
    # Optional metadata fields from Scientific Briefs (ignored for pass/fail)
    "claim",
    "title",
    "figure_id",
    "notes",
    "evidence_tiers",
})
_ALLOWED_EDITABILITY_KEYS = frozenset({"native_overlays", "panel_assets"})

_UNICODE_SCRIPT_TRANS = str.maketrans({**_UNICODE_SUB_MAP, **_UNICODE_SUPER_MAP})
_MINUS_TRANS = str.maketrans({"\u2212": "-", "\u2013": "-", "\u2014": "-"})
_WS_RE = re.compile(r"\s+")
_ASCII_ALNUM_RE = re.compile(r"[A-Za-z0-9]")

_SKIP_SVG_TAGS = frozenset({
    "defs",
    "metadata",
    "script",
    "style",
    "title",
    "desc",
    "linearGradient",
    "radialGradient",
    "stop",
    "clipPath",
    "mask",
    "pattern",
    "marker",
})


def _normalize_common_glyphs(text: str) -> str:
    s = unicodedata.normalize("NFC", str(text))
    s = s.translate(_UNICODE_SCRIPT_TRANS)
    s = s.translate(_MINUS_TRANS)
    return _WS_RE.sub(" ", s).strip()


def normalize_manifest_text(text: str) -> str:
    """Normalize an expected manifest label/formula via `chem_text.strip_rich_markup`.

    Maps valid chemical/math notation (`H_2O`, `H₂O`, `H2O`, `Fe^{3+}`, `Fe³⁺`,
    `\\alpha-Al_2O_3`) to a single canonical rendered form while preserving case.
    """
    stripped = strip_rich_markup(str(text))
    return _normalize_common_glyphs(stripped)


def normalize_rendered_text(text: str) -> str:
    """Normalize rendered text extracted from SVG `<text>` or PPTX `text_frame`.

    Translates Unicode sub/superscripts and typographic minus signs and collapses
    multiline whitespace, WITHOUT stripping raw unrendered markup (`_`, `^`, `{`,
    `}`, `\\alpha`) so leaked raw syntax fails verification instead of passing.
    """
    return _normalize_common_glyphs(text)


def _matches_term(haystack: str, needle: str, *, case_sensitive: bool, boundary_guard: bool = True) -> bool:
    """Match a canonical term in canonical rendered text with ASCII alphanumeric boundary guards."""
    if not needle or not haystack:
        return False
    h = haystack if case_sensitive else haystack.lower()
    n = needle if case_sensitive else needle.lower()
    if not boundary_guard:
        return n in h
    left_boundary = r"(?<![A-Za-z0-9])" if _ASCII_ALNUM_RE.match(n[0]) else ""
    right_boundary = r"(?![A-Za-z0-9])" if _ASCII_ALNUM_RE.match(n[-1]) else ""
    pattern = f"{left_boundary}{re.escape(n)}{right_boundary}"
    return re.search(pattern, h) is not None


def _validate_str_list(raw: Any, field: str) -> List[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError(f"TEXT_MANIFEST_INVALID '{field}' must be a list of non-empty strings")
    out: List[str] = []
    for idx, item in enumerate(raw):
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"TEXT_MANIFEST_INVALID '{field}[{idx}]' must be a non-empty string")
        out.append(item.strip())
    return out


def _validate_panel_assets(raw: Any) -> List[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("TEXT_MANIFEST_INVALID 'editability.panel_assets' must be a list")
    out: List[str] = []
    for idx, item in enumerate(raw):
        if isinstance(item, str) and item.strip():
            out.append(item.strip())
        elif isinstance(item, dict) and isinstance(item.get("id"), str) and item["id"].strip():
            out.append(item["id"].strip())
        else:
            raise ValueError(
                f"TEXT_MANIFEST_INVALID 'editability.panel_assets[{idx}]' must be a non-empty string or {{'id': ...}}"
            )
    return out


def load_text_manifest(source: Union[Path, str, Mapping[str, Any]]) -> Dict[str, Any]:
    """Load and strictly validate a scientific text truth manifest (JSON path or inline dict)."""
    if isinstance(source, (Path, str)):
        p = Path(source)
        if not p.is_file():
            raise FileNotFoundError(f"TEXT_MANIFEST_NOT_FOUND manifest file not found: {p}")
        try:
            raw_obj = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ValueError(f"TEXT_MANIFEST_INVALID failed to parse JSON in {p.name}: {exc}") from exc
    elif isinstance(source, Mapping):
        raw_obj = dict(source)
    else:
        raise ValueError(
            f"TEXT_MANIFEST_INVALID expected Path, str, or dict, got {type(source).__name__}"
        )

    if not isinstance(raw_obj, dict):
        raise ValueError("TEXT_MANIFEST_INVALID manifest root must be a JSON object")

    unknown = sorted(set(raw_obj.keys()) - _ALLOWED_TOP_KEYS)
    if unknown:
        raise ValueError(f"TEXT_MANIFEST_INVALID unknown manifest keys: {unknown}")

    version = raw_obj.get("version", SUPPORTED_MANIFEST_VERSION)
    if type(version) is not int or version != SUPPORTED_MANIFEST_VERSION:
        raise ValueError(
            f"TEXT_MANIFEST_INVALID unsupported version {version!r}; expected {SUPPORTED_MANIFEST_VERSION}"
        )

    required_labels = _validate_str_list(raw_obj.get("required_labels"), "required_labels")
    required_disclosures = _validate_str_list(raw_obj.get("required_disclosures"), "required_disclosures")
    forbidden_terms = _validate_str_list(raw_obj.get("forbidden_terms"), "forbidden_terms")

    raw_edit = raw_obj.get("editability")
    native_overlays: List[str] = []
    panel_assets: List[str] = []
    if raw_edit is not None:
        if not isinstance(raw_edit, dict):
            raise ValueError("TEXT_MANIFEST_INVALID 'editability' must be an object")
        bad_ed = sorted(set(raw_edit.keys()) - _ALLOWED_EDITABILITY_KEYS)
        if bad_ed:
            raise ValueError(f"TEXT_MANIFEST_INVALID unknown editability keys: {bad_ed}")
        native_overlays = _validate_str_list(raw_edit.get("native_overlays"), "editability.native_overlays")
        panel_assets = _validate_panel_assets(raw_edit.get("panel_assets"))

    return {
        "version": SUPPORTED_MANIFEST_VERSION,
        "required_labels": required_labels,
        "required_disclosures": required_disclosures,
        "forbidden_terms": forbidden_terms,
        "editability": {
            "native_overlays": native_overlays,
            "panel_assets": panel_assets,
        },
    }


def _extract_text_element_string(text_el: ET.Element) -> str:
    """Extract visible text from an SVG `<text>` element preserving inline runs and multiline breaks."""
    parts: List[str] = []

    def _walk(el: ET.Element, is_root: bool) -> None:
        if not is_root and (_is_el_display_none(el) or _is_svg_element_hidden(el)):
            return
        tag = _local_tag(el.tag)
        if not is_root and tag == "tspan":
            is_script = (el.get("data-script") or "").strip().lower() in ("sub", "super")
            bs = (_get_svg_prop(el, "baseline-shift") or "").strip().lower()
            if bs in ("sub", "super"):
                is_script = True
            has_line_break = (
                not is_script
                and el.get("x") is not None
                and (el.get("y") is not None or el.get("dy") is not None)
                and bool("".join(parts).strip())
            )
            if has_line_break:
                parts.append("\n")
        if el.text:
            parts.append(el.text)
        for child in el:
            if _local_tag(child.tag) == "tspan":
                _walk(child, False)
            if child.tail:
                parts.append(child.tail)

    _walk(text_el, True)
    return "".join(parts)


def extract_svg_texts(svg_path: Path) -> Dict[str, Any]:
    """Extract all visible live `<text>` nodes and panel image/external-svg IDs from an SVG file."""
    root = ET.parse(svg_path).getroot()
    entries: List[Dict[str, Any]] = []
    panel_ids: List[str] = []

    def _walk(el: ET.Element, halo_group_id: str = "") -> None:
        tag = _local_tag(el.tag)
        if tag in _SKIP_SVG_TAGS or _is_el_display_none(el) or _is_svg_element_hidden(el):
            return
        if tag == "text":
            if el.get("data-halo") == "true":
                return
            raw = _extract_text_element_string(el)
            norm = normalize_rendered_text(raw)
            if norm:
                eid = el.get("id") or (halo_group_id if el.get("data-halo-fg") == "true" else "")
                entries.append({"id": eid, "raw": raw, "normalized": norm})
            return
        if tag == "image":
            img_id = el.get("id") or ""
            if img_id:
                panel_ids.append(img_id)
            return
        if tag == "g" and el.get("data-external-svg") == "true":
            oid = el.get("data-object-id") or el.get("id") or ""
            if oid:
                panel_ids.append(oid)
        next_halo_id = (
            el.get("id") or ""
            if (tag == "g" and el.get("data-text-halo") == "true")
            else halo_group_id
        )
        for child in el:
            _walk(child, next_halo_id)

    _walk(root)
    return {"texts": entries, "panel_ids": panel_ids}


def extract_pptx_texts(pptx_path: Path, *, slide_index: int = 0) -> Dict[str, Any]:
    """Extract all native editable text shapes and picture shape names from a PPTX slide."""
    prs = Presentation(str(pptx_path))
    if not prs.slides:
        return {"texts": [], "picture_names": []}
    if not (0 <= slide_index < len(prs.slides)):
        raise ValueError(f"slide_index={slide_index} out of range (0..{len(prs.slides) - 1})")
    slide = prs.slides[slide_index]

    text_entries: List[Dict[str, Any]] = []
    picture_names: List[str] = []

    for sh, _sx, _sy in _iter_pptx_shapes(slide.shapes):
        if sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
            if sh.name:
                picture_names.append(sh.name)
            continue
        if sh.has_text_frame:
            para_lines: List[str] = []
            for para in sh.text_frame.paragraphs:
                if para.runs:
                    line = "".join(r.text or "" for r in para.runs)
                else:
                    line = para.text or ""
                para_lines.append(line)
            raw = "\n".join(para_lines)
            norm = normalize_rendered_text(raw)
            if norm:
                text_entries.append({
                    "id": sh.name or "",
                    "raw": raw,
                    "normalized": norm,
                })
    return {"texts": text_entries, "picture_names": picture_names}


def _id_matches_overlay_shape(overlay_ref: str, shape_id: str) -> bool:
    if not shape_id:
        return False
    if shape_id == overlay_ref or shape_id == f"{overlay_ref}_text" or shape_id == f"{overlay_ref}_title":
        return True
    if shape_id.startswith(f"{overlay_ref}_label") or shape_id.startswith(f"{overlay_ref}_value"):
        return True
    return False


def _extract_step_asset_refs(step: Mapping[str, Any]) -> List[str]:
    """Extract asset file paths & basenames declared on a flow step."""
    refs: List[str] = []
    asset = step.get("asset")
    if isinstance(asset, Mapping):
        for k in ("image_file", "svg_file", "mesh_file", "cif"):
            val = asset.get(k)
            if isinstance(val, str) and val.strip():
                v = val.strip()
                refs.append(v)
                refs.append(Path(v).name)
    elif isinstance(asset, str) and asset.strip():
        v = asset.strip()
        refs.append(v)
        refs.append(Path(v).name)
    return refs


def _emitted_panel_names(idx: int, sid: str) -> List[str]:
    return [
        sid,
        f"image_{sid}",
        f"asset_{sid}",
        f"crop_{sid}",
        f"external_svg:{sid}:whole_panel_movable",
        f"image_s{idx}_view",
        f"asset_s{idx}_scene",
        f"crop_s{idx}_view",
        f"external_svg:s{idx}_object:whole_panel_movable",
        f"s{idx}_object",
        f"s{idx}_view",
    ]


def _panel_name_matches(candidate: str, actual: str) -> bool:
    """Match a declared panel asset candidate against an emitted PPTX/SVG panel identifier.

    Uses exact equality or the `<oid>` middle segment of
    `external_svg:<oid>:whole_panel_movable` so generic tokens (`external_svg`,
    `whole_panel_movable`) or short substrings (`a`, `s1`) never false-match.
    """
    if not candidate or not actual:
        return False
    if candidate == actual:
        return True
    if actual.startswith("external_svg:") and actual.endswith(":whole_panel_movable"):
        parts = actual.split(":")
        if len(parts) == 3 and candidate == parts[1]:
            return True
    return False


def _load_step_id_map(
    project_dir: Path,
    *,
    source_flow: Optional[Mapping[str, Any]] = None,
    extra_panel_assets: Optional[Mapping[str, Sequence[str]]] = None,
) -> Tuple[Dict[str, List[str]], Dict[str, List[str]]]:
    """Build `(id_to_emitted_names, id_to_aliases)` for every step in the project.

    Combines `flow_spec.json`, optional original `source_flow` (before content-addressed
    `data/<sha256>` rewriting), `figure_ir.json` `evidence[].source` fallback, and
    optional `extra_panel_assets` metadata.
    """
    emitted: Dict[str, List[str]] = {}
    aliases: Dict[str, List[str]] = {}
    idx_to_sid: Dict[int, str] = {}

    def _add(sid: str, idx: int, extra: Sequence[str]) -> None:
        em = emitted.setdefault(sid, [])
        for name in _emitted_panel_names(idx, sid):
            if name not in em:
                em.append(name)
        al = aliases.setdefault(sid, [])
        for item in (sid, *extra):
            if isinstance(item, str) and item.strip() and item.strip() not in al:
                al.append(item.strip())

    spec_path = project_dir / "flow_spec.json"
    if spec_path.is_file():
        try:
            spec = json.loads(spec_path.read_text(encoding="utf-8"))
        except Exception:
            spec = None
        if isinstance(spec, dict):
            for idx, step in enumerate(spec.get("steps", []) or [], start=1):
                if not isinstance(step, Mapping):
                    continue
                sid = str(step.get("id") if step.get("id") is not None else idx)
                idx_to_sid[idx] = sid
                _add(sid, idx, _extract_step_asset_refs(step))

    if isinstance(source_flow, Mapping):
        for idx, step in enumerate(source_flow.get("steps", []) or [], start=1):
            if not isinstance(step, Mapping):
                continue
            sid = str(step.get("id") if step.get("id") is not None else idx_to_sid.get(idx, idx))
            idx_to_sid.setdefault(idx, sid)
            _add(sid, idx, _extract_step_asset_refs(step))

    # Fallback: figure_ir.json evidence[].source & geometry_nodes[].params
    ir_path = project_dir / "figure_ir.json"
    if ir_path.is_file():
        try:
            ir = json.loads(ir_path.read_text(encoding="utf-8"))
        except Exception:
            ir = None
        if isinstance(ir, dict):
            for ev in ir.get("evidence", []) or []:
                if not isinstance(ev, Mapping):
                    continue
                eid = str(ev.get("id") or "")
                m = re.match(r"^s(\d+)_", eid)
                if not m:
                    continue
                idx = int(m.group(1))
                sid = idx_to_sid.get(idx, f"s{idx}")
                ev_refs: List[str] = []
                for k in ("source", "data_file"):
                    val = ev.get(k)
                    if isinstance(val, str) and val.strip():
                        v = val.strip()
                        ev_refs.append(v)
                        ev_refs.append(Path(v).name)
                _add(sid, idx, ev_refs)

    # Optional extra_panel_assets (passed from delivery manifest or default project exports/)
    panel_meta = extra_panel_assets
    if panel_meta is None:
        default_em = project_dir / "exports" / "export_manifest.json"
        if default_em.is_file():
            try:
                loaded_em = json.loads(default_em.read_text(encoding="utf-8"))
                if isinstance(loaded_em, dict) and isinstance(loaded_em.get("source_panel_assets"), dict):
                    panel_meta = loaded_em["source_panel_assets"]
            except Exception:
                panel_meta = None
    if isinstance(panel_meta, Mapping):
        for sid_key, vals in panel_meta.items():
            if not isinstance(vals, Sequence) or isinstance(vals, (str, bytes)):
                continue
            sid = str(sid_key)
            if sid in aliases:
                for v in vals:
                    if isinstance(v, str) and v.strip() and v.strip() not in aliases[sid]:
                        aliases[sid].append(v.strip())
            else:
                # Match by 1-based step index if step key isn't already known
                idx_guess = len(emitted) + 1
                _add(sid, idx_guess, [str(v) for v in vals if isinstance(v, str)])

    return emitted, aliases


def _finding(code: str, target_id: str, message: str, suggested_action: str) -> Dict[str, Any]:
    return {
        "layer": "L5_TEXT_TRUTH",
        "code": code,
        "severity": "error",
        "target_id": target_id,
        "message": message,
        "suggested_action": suggested_action,
    }


def verify_text_manifest(
    project_dir: Path,
    manifest: Union[Path, str, Mapping[str, Any]],
    *,
    slide_index: int = 0,
    source_flow: Optional[Mapping[str, Any]] = None,
    extra_panel_assets: Optional[Mapping[str, Sequence[str]]] = None,
) -> Dict[str, Any]:
    """Verify scientific text, disclosure, forbidden-term, and native-editability truth on a compiled project."""
    proj = Path(project_dir)
    spec = load_text_manifest(manifest)

    svg_path = proj / "figure_editable.svg"
    pptx_path = proj / "figure_editable.pptx"

    findings: List[Dict[str, Any]] = []
    svg_data: Dict[str, Any] = {"texts": [], "panel_ids": []}
    pptx_data: Dict[str, Any] = {"texts": [], "picture_names": []}

    if not svg_path.is_file():
        findings.append(_finding(
            "TEXT_MANIFEST_SVG_MISSING",
            "figure_editable.svg",
            "Editable SVG deliverable is missing; cannot verify scientific text truth.",
            "Rebuild the figure project before running text manifest verification.",
        ))
    else:
        try:
            svg_data = extract_svg_texts(svg_path)
        except Exception as exc:
            findings.append(_finding(
                "TEXT_MANIFEST_SVG_UNREADABLE",
                "figure_editable.svg",
                f"Could not parse figure_editable.svg: {exc}",
                "Rebuild figure_editable.svg and re-verify.",
            ))

    if not pptx_path.is_file():
        findings.append(_finding(
            "TEXT_MANIFEST_PPTX_MISSING",
            "figure_editable.pptx",
            "Editable PPTX deliverable is missing; cannot verify native PPTX text truth.",
            "Rebuild the figure project before running text manifest verification.",
        ))
    else:
        try:
            pptx_data = extract_pptx_texts(pptx_path, slide_index=slide_index)
        except Exception as exc:
            findings.append(_finding(
                "TEXT_MANIFEST_PPTX_UNREADABLE",
                "figure_editable.pptx",
                f"Could not parse figure_editable.pptx: {exc}",
                "Rebuild figure_editable.pptx and re-verify.",
            ))

    svg_texts: List[Dict[str, Any]] = svg_data["texts"]
    pptx_texts: List[Dict[str, Any]] = pptx_data["texts"]

    svg_corpus = [e["normalized"] for e in svg_texts]
    pptx_corpus = [e["normalized"] for e in pptx_texts]

    def _in_corpus(corpus: Sequence[str], needle: str, *, case_sensitive: bool, boundary_guard: bool) -> bool:
        return any(
            _matches_term(text, needle, case_sensitive=case_sensitive, boundary_guard=boundary_guard)
            for text in corpus
        )

    missing_labels_svg: List[str] = []
    missing_labels_pptx: List[str] = []
    for raw_label in spec["required_labels"]:
        canon = normalize_manifest_text(raw_label)
        if svg_path.is_file() and not _in_corpus(svg_corpus, canon, case_sensitive=True, boundary_guard=True):
            missing_labels_svg.append(raw_label)
            findings.append(_finding(
                "REQUIRED_LABEL_MISSING_SVG",
                raw_label,
                f"Required scientific label {raw_label!r} (canonical {canon!r}) is missing or garbled in figure_editable.svg.",
                "Add or fix the label in flow.yaml native overlays (avoid raw unrendered markup or typos) and rebuild.",
            ))
        if pptx_path.is_file() and not _in_corpus(pptx_corpus, canon, case_sensitive=True, boundary_guard=True):
            missing_labels_pptx.append(raw_label)
            findings.append(_finding(
                "REQUIRED_LABEL_MISSING_PPTX",
                raw_label,
                f"Required scientific label {raw_label!r} (canonical {canon!r}) is missing, garbled, or rasterized in figure_editable.pptx.",
                "Ensure the label is authored as a native free_canvas overlay so it remains live editable PPTX text.",
            ))

    missing_disclosures_svg: List[str] = []
    missing_disclosures_pptx: List[str] = []
    for raw_disc in spec["required_disclosures"]:
        canon = normalize_manifest_text(raw_disc)
        use_boundary = len(canon) < 4
        if svg_path.is_file() and not _in_corpus(svg_corpus, canon, case_sensitive=False, boundary_guard=use_boundary):
            missing_disclosures_svg.append(raw_disc)
            findings.append(_finding(
                "REQUIRED_DISCLOSURE_MISSING_SVG",
                raw_disc,
                f"Required evidence disclosure {raw_disc!r} is missing from figure_editable.svg.",
                f"Include an explicit native disclosure containing {raw_disc!r} in the figure.",
            ))
        if pptx_path.is_file() and not _in_corpus(pptx_corpus, canon, case_sensitive=False, boundary_guard=use_boundary):
            missing_disclosures_pptx.append(raw_disc)
            findings.append(_finding(
                "REQUIRED_DISCLOSURE_MISSING_PPTX",
                raw_disc,
                f"Required evidence disclosure {raw_disc!r} is missing from native text in figure_editable.pptx.",
                f"Include an explicit native disclosure containing {raw_disc!r} in flow.yaml overlays.",
            ))

    forbidden_hits_svg: List[str] = []
    forbidden_hits_pptx: List[str] = []
    for raw_term in spec["forbidden_terms"]:
        canon = normalize_manifest_text(raw_term)
        if svg_path.is_file() and _in_corpus(svg_corpus, canon, case_sensitive=False, boundary_guard=True):
            forbidden_hits_svg.append(raw_term)
            findings.append(_finding(
                "FORBIDDEN_TERM_FOUND_SVG",
                raw_term,
                f"Forbidden term {raw_term!r} found in figure_editable.svg.",
                f"Remove or replace {raw_term!r} in the figure source and rebuild.",
            ))
        if pptx_path.is_file() and _in_corpus(pptx_corpus, canon, case_sensitive=False, boundary_guard=True):
            forbidden_hits_pptx.append(raw_term)
            findings.append(_finding(
                "FORBIDDEN_TERM_FOUND_PPTX",
                raw_term,
                f"Forbidden term {raw_term!r} found in figure_editable.pptx.",
                f"Remove or replace {raw_term!r} in the figure source and rebuild.",
            ))

    # Native editable overlay check
    uneditable_overlays: List[str] = []
    for ov_ref in spec["editability"]["native_overlays"]:
        canon_ov = normalize_manifest_text(ov_ref)
        in_pptx = any(
            _id_matches_overlay_shape(ov_ref, e["id"])
            or _matches_term(e["normalized"], canon_ov, case_sensitive=True, boundary_guard=True)
            for e in pptx_texts
        )
        in_svg = any(
            _id_matches_overlay_shape(ov_ref, e["id"])
            or _matches_term(e["normalized"], canon_ov, case_sensitive=True, boundary_guard=True)
            for e in svg_texts
        )
        if not (in_pptx and in_svg):
            uneditable_overlays.append(ov_ref)
            where_missing = []
            if not in_svg:
                where_missing.append("SVG live <text>")
            if not in_pptx:
                where_missing.append("PPTX native text shape")
            findings.append(_finding(
                "NATIVE_OVERLAY_NOT_EDITABLE",
                ov_ref,
                f"Declared native overlay {ov_ref!r} was not found in {' and '.join(where_missing)}.",
                "Keep declared overlays as native free_canvas overlays instead of baking them into raster panels.",
            ))

    # Panel assets check
    missing_panel_assets: List[str] = []
    panel_assets = spec["editability"]["panel_assets"]
    if panel_assets:
        emitted_map, alias_map = _load_step_id_map(
            proj,
            source_flow=source_flow,
            extra_panel_assets=extra_panel_assets,
        )
        pptx_pics = set(pptx_data["picture_names"])
        svg_panels = set(svg_data["panel_ids"])
        for asset_ref in panel_assets:
            has_ext = bool(Path(asset_ref).suffix)
            ref_name = Path(asset_ref).name
            cands: set[str] = set()
            if asset_ref in emitted_map:
                cands.update(emitted_map[asset_ref])
            for sid, als in alias_map.items():
                if has_ext:
                    matched_alias = any(
                        a == asset_ref or Path(a).name == ref_name
                        for a in als
                    )
                else:
                    matched_alias = any(
                        a == asset_ref or Path(a).stem == asset_ref
                        for a in als
                    )
                if matched_alias:
                    cands.update(emitted_map.get(sid, [sid]))
            if not cands:
                cands.add(asset_ref)
            found_pptx = any(
                any(_panel_name_matches(c, pic) for pic in pptx_pics)
                for c in cands
            )
            found_svg = any(
                any(_panel_name_matches(c, sp) for sp in svg_panels)
                for c in cands
            )
            if not (found_pptx or found_svg):
                missing_panel_assets.append(asset_ref)
                findings.append(_finding(
                    "PANEL_ASSET_MISSING",
                    asset_ref,
                    f"Declared panel asset {asset_ref!r} was not found among movable PPTX/SVG panel assets.",
                    "Verify the step ID or panel asset filename matches the compiled figure.",
                ))

    ok = len(findings) == 0
    return {
        "ok": ok,
        "status": "PASS" if ok else "FAIL",
        "version": spec["version"],
        "svg_text_count": len(svg_texts),
        "pptx_text_count": len(pptx_texts),
        "checked": {
            "required_labels": len(spec["required_labels"]),
            "required_disclosures": len(spec["required_disclosures"]),
            "forbidden_terms": len(spec["forbidden_terms"]),
            "native_overlays": len(spec["editability"]["native_overlays"]),
            "panel_assets": len(panel_assets),
        },
        "missing_labels": {"svg": missing_labels_svg, "pptx": missing_labels_pptx},
        "missing_disclosures": {"svg": missing_disclosures_svg, "pptx": missing_disclosures_pptx},
        "forbidden_hits": {"svg": forbidden_hits_svg, "pptx": forbidden_hits_pptx},
        "uneditable_overlays": uneditable_overlays,
        "missing_panel_assets": missing_panel_assets,
        "findings": findings,
    }
