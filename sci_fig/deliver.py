"""Atomic publication delivery transaction with PPTX sync, strict QA, text truth, and 5-format parity.

Stages all work inside a temporary staging directory so any build, sync, export,
or strict quality-gate failure leaves the last good `out_dir`, `export_dir`, and
source `flow.yaml` untouched.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import tempfile
from pathlib import Path, PureWindowsPath
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from pptx import Presentation

from sci_fig.compositor.atomic import (
    atomic_commit_files,
    atomic_write_text,
    file_sha256,
    project_exclusive_lock,
)
from sci_fig.export.publication import (
    MAX_EXPORT_DPI,
    MIN_EXPORT_DPI,
    _normalize_formats,
    export_figure_project,
)
from sci_fig.flow_specs import CANVAS_PRESETS, build_flow, load_flow_spec
from sci_fig.validation.critique import audit_figure_project
from sci_fig.validation.external_review import review_external_figure
from sci_fig.validation.publication_audit import JOURNAL_PRESETS, canonicalize_journal_preset, is_valid_journal_preset, _iter_pptx_shapes
from sci_fig.validation.text_manifest import load_text_manifest, verify_text_manifest
from sci_fig.yaml_roundtrip import _backup_path_for

_ALL_JOURNAL_PRESETS = frozenset(JOURNAL_PRESETS.keys()) | frozenset(CANVAS_PRESETS.keys())
_FIVE_FORMATS = ("svg", "pptx", "pdf", "png", "tiff")


def _compute_version_hash(
    format_hashes: Mapping[str, Optional[str]],
    *,
    source_flow_sha256: Optional[str] = None,
    anchor_files_sha256: Optional[Mapping[str, str]] = None,
) -> str:
    payload: Dict[str, Any] = {
        "formats": {k: format_hashes.get(k) for k in _FIVE_FORMATS},
    }
    if source_flow_sha256:
        payload["source_flow_sha256"] = source_flow_sha256
    if anchor_files_sha256:
        payload["anchor_files_sha256"] = dict(sorted(anchor_files_sha256.items()))
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _is_unsafe_rel_path(raw: str) -> bool:
    if raw.startswith(("//", "\\\\")):
        return True
    if bool(PureWindowsPath(raw).drive) or Path(raw).is_absolute():
        return True
    return False


def _collect_anchor_file_hashes(flow_spec: Mapping[str, Any], base_dir: Path) -> Dict[str, str]:
    """Collect SHA-256 hashes of any `anchors_file` sidecars declared on steps."""
    out: Dict[str, str] = {}
    root = base_dir.resolve()
    for step in flow_spec.get("steps", []) or []:
        if not isinstance(step, Mapping):
            continue
        af = step.get("anchors_file")
        if isinstance(af, str) and af.strip():
            if _is_unsafe_rel_path(af.strip()):
                continue
            cand = (root / af).resolve(strict=False)
            if cand.is_file() and cand.is_relative_to(root):
                sha = file_sha256(cand)
                if sha:
                    out[af] = sha
    return out


def _validate_sync_pptx_provenance(
    sync_pptx: Path,
    flow_spec: Mapping[str, Any],
    *,
    slide_index: int = 0,
) -> List[str]:
    """Verify `sync_pptx` opens cleanly and contains shapes matching `flow_spec`."""
    if not sync_pptx.is_file():
        raise FileNotFoundError(f"SYNC_PPTX_NOT_FOUND edited PPTX not found: {sync_pptx}")
    prs = Presentation(str(sync_pptx))
    if not prs.slides or not (0 <= slide_index < len(prs.slides)):
        raise ValueError(
            f"SYNC_INVALID_SLIDE slide_index={slide_index} out of range (0..{max(0, len(prs.slides) - 1)})"
        )
    slide = prs.slides[slide_index]

    expected_exact: set[str] = set()
    expected_prefixes: List[str] = []
    for idx, step in enumerate(flow_spec.get("steps", []) or [], start=1):
        if not isinstance(step, Mapping):
            continue
        canon = str(step.get("id") if step.get("id") is not None else idx)
        expected_exact.update({
            f"image_s{idx}_view",
            f"asset_s{idx}_scene",
            f"crop_s{idx}_view",
            f"external_svg:s{idx}_object:whole_panel_movable",
            f"s{idx}_view",
            canon,
            f"image_{canon}",
            f"node_step_{idx}",
            f"step_{idx}",
        })
    for idx, ov in enumerate(flow_spec.get("overlays", []) or []):
        if not isinstance(ov, Mapping):
            continue
        oid = str(ov.get("id") if ov.get("id") is not None else f"canvas_{idx}")
        expected_exact.update({oid, f"{oid}_text", f"{oid}_bg", f"{oid}_title"})
        expected_prefixes.extend([f"{oid}_label", f"{oid}_value"])

    matched: List[str] = []
    for sh, _sx, _sy in _iter_pptx_shapes(slide.shapes):
        name = sh.name or ""
        if not name:
            continue
        if name in expected_exact or any(name.startswith(pref) for pref in expected_prefixes):
            matched.append(name)

    if not matched:
        raise ValueError(
            f"SYNC_PROVENANCE_MISMATCH '{sync_pptx.name}' (slide {slide_index}) contains no shapes "
            f"matching any step or overlay in flow.yaml."
        )
    return sorted(set(matched))


def _collect_source_panel_assets(flow_spec: Mapping[str, Any]) -> Dict[str, List[str]]:
    """Collect original step asset paths/basenames before content-addressed rewriting."""
    out: Dict[str, List[str]] = {}
    for idx, step in enumerate(flow_spec.get("steps", []) or [], start=1):
        if not isinstance(step, Mapping):
            continue
        sid = str(step.get("id") if step.get("id") is not None else idx)
        refs: List[str] = []
        asset = step.get("asset")
        if isinstance(asset, Mapping):
            for k in ("image_file", "svg_file", "mesh_file", "cif"):
                val = asset.get(k)
                if isinstance(val, str) and val.strip():
                    v = val.strip()
                    if v not in refs:
                        refs.append(v)
                    bn = Path(v).name
                    if bn not in refs:
                        refs.append(bn)
        elif isinstance(asset, str) and asset.strip():
            v = asset.strip()
            refs.append(v)
            bn = Path(v).name
            if bn not in refs:
                refs.append(bn)
        if refs:
            out[sid] = refs
    return out


def _enrich_export_manifest(
    project_dir: Path,
    export_dir: Path,
    *,
    source_flow_sha256: Optional[str] = None,
    anchor_files_sha256: Optional[Mapping[str, str]] = None,
    source_panel_assets: Optional[Mapping[str, Sequence[str]]] = None,
) -> Dict[str, Any]:
    """Attach unified 5-format provenance (`source_pptx_sha256`, `version_hash`, etc.) to `export_manifest.json`."""
    manifest_path = export_dir / "export_manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"EXPORT_MANIFEST_MISSING {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    svg_sha = file_sha256(project_dir / "figure_editable.svg")
    pptx_sha = file_sha256(project_dir / "figure_editable.pptx")
    if svg_sha:
        manifest["source_svg_sha256"] = svg_sha
    if pptx_sha:
        manifest["source_pptx_sha256"] = pptx_sha
    if source_flow_sha256:
        manifest["source_flow_sha256"] = source_flow_sha256
    if anchor_files_sha256:
        manifest["anchor_files_sha256"] = dict(sorted(anchor_files_sha256.items()))
    if source_panel_assets:
        manifest["source_panel_assets"] = {k: list(v) for k, v in source_panel_assets.items()}
    manifest["delivery_schema_version"] = "1.0.0"

    outputs = manifest.get("outputs") if isinstance(manifest.get("outputs"), dict) else {}
    proj_manifest_path = project_dir / "export_manifest.json"
    proj_outputs: Dict[str, Any] = {}
    if proj_manifest_path.is_file() and proj_manifest_path.resolve() != manifest_path.resolve():
        try:
            pm = json.loads(proj_manifest_path.read_text(encoding="utf-8"))
            if isinstance(pm, dict) and pm.get("source_svg_sha256") == svg_sha and isinstance(pm.get("outputs"), dict):
                proj_outputs = pm["outputs"]
        except Exception:
            proj_outputs = {}

    fmt_hashes: Dict[str, Optional[str]] = {"svg": svg_sha, "pptx": pptx_sha}
    for fmt in ("pdf", "png", "tiff"):
        entry = outputs.get(fmt) or (proj_outputs.get(fmt) if fmt in ("pdf", "png") else None)
        fmt_hashes[fmt] = entry.get("sha256") if isinstance(entry, dict) else None

    manifest["version_hash"] = _compute_version_hash(
        fmt_hashes,
        source_flow_sha256=source_flow_sha256,
        anchor_files_sha256=anchor_files_sha256,
    )
    atomic_write_text(manifest_path, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    return manifest


def _verify_five_format_parity(
    project_dir: Path,
    export_dir: Path,
    *,
    ignore_project_root_tiffs: bool = False,
    flow_yaml: Optional[Path] = None,
) -> Dict[str, Any]:
    """Cryptographically verify all 5 publication formats match a single revision with zero stale siblings."""
    proj = project_dir.resolve()
    exp = export_dir.resolve()
    findings: List[Dict[str, Any]] = []

    def _err(code: str, target: str, msg: str) -> None:
        findings.append({
            "layer": "L5_DELIVERY_PARITY",
            "code": code,
            "severity": "error",
            "target_id": target,
            "message": msg,
            "suggested_action": "Re-run scidrawing deliver to atomically rebuild and re-export all 5 formats.",
        })

    svg_path = proj / "figure_editable.svg"
    pptx_path = proj / "figure_editable.pptx"
    svg_sha = file_sha256(svg_path)
    pptx_sha = file_sha256(pptx_path)
    if not svg_sha:
        _err("MISSING_DELIVERABLE", "figure_editable.svg", "Missing figure_editable.svg in project directory.")
    if not pptx_sha:
        _err("MISSING_DELIVERABLE", "figure_editable.pptx", "Missing figure_editable.pptx in project directory.")

    manifest_path = exp / "export_manifest.json"
    receipt: Optional[Dict[str, Any]] = None
    if not manifest_path.is_file():
        _err("EXPORT_MANIFEST_MISSING", "export_manifest.json", f"Missing export_manifest.json in {exp.name}.")
    else:
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                receipt = loaded
            else:
                _err("EXPORT_MANIFEST_INVALID", "export_manifest.json", "export_manifest.json root is not an object.")
        except Exception as exc:
            _err("EXPORT_MANIFEST_INVALID", "export_manifest.json", f"Failed to parse export_manifest.json: {exc}")

    proj_receipt: Optional[Dict[str, Any]] = None
    proj_manifest_path = proj / "export_manifest.json"
    if proj_manifest_path.is_file() and proj_manifest_path.resolve() != manifest_path.resolve():
        try:
            loaded_pr = json.loads(proj_manifest_path.read_text(encoding="utf-8"))
            if isinstance(loaded_pr, dict) and svg_sha and loaded_pr.get("source_svg_sha256") == svg_sha:
                proj_receipt = loaded_pr
        except Exception:
            proj_receipt = None

    if receipt is not None:
        if svg_sha and receipt.get("source_svg_sha256") != svg_sha:
            _err(
                "DELIVERABLE_HASH_MISMATCH",
                "figure_editable.svg",
                "export_manifest.json source_svg_sha256 does not match current figure_editable.svg.",
            )
        if pptx_sha:
            rec_pptx_sha = receipt.get("source_pptx_sha256")
            if not isinstance(rec_pptx_sha, str) or not rec_pptx_sha.strip():
                _err(
                    "DELIVERABLE_HASH_MISMATCH",
                    "figure_editable.pptx",
                    "export_manifest.json is missing required source_pptx_sha256.",
                )
            elif rec_pptx_sha != pptx_sha:
                _err(
                    "DELIVERABLE_HASH_MISMATCH",
                    "figure_editable.pptx",
                    "export_manifest.json source_pptx_sha256 does not match current figure_editable.pptx.",
                )
        if flow_yaml is not None:
            fp = Path(flow_yaml)
            if not fp.is_file():
                _err(
                    "FLOW_SPEC_NOT_FOUND",
                    fp.name,
                    f"Source flow file '{fp.name}' not found on disk.",
                )
            else:
                live_flow_sha = file_sha256(fp)
                rec_flow_sha = receipt.get("source_flow_sha256")
                if not isinstance(rec_flow_sha, str) or not rec_flow_sha.strip() or rec_flow_sha != live_flow_sha:
                    _err(
                        "SOURCE_FLOW_HASH_MISMATCH",
                        fp.name,
                        f"export_manifest.json source_flow_sha256 does not match live '{fp.name}'.",
                    )
                try:
                    live_spec = load_flow_spec(fp)
                except Exception as exc:
                    _err(
                        "FLOW_SPEC_INVALID",
                        fp.name,
                        f"Failed to load source flow '{fp.name}': {exc}",
                    )
                else:
                    # Verify every declared anchors_file exists and matches recorded hashes
                    root_flow = fp.parent.resolve()
                    missing_anchor = False
                    for step in live_spec.get("steps", []) or []:
                        if not isinstance(step, Mapping):
                            continue
                        af = step.get("anchors_file")
                        if isinstance(af, str) and af.strip():
                            if _is_unsafe_rel_path(af.strip()):
                                missing_anchor = True
                                _err(
                                    "ANCHOR_HASH_MISMATCH",
                                    af,
                                    f"Declared anchors_file '{af}' uses an absolute, drive-relative, or UNC path.",
                                )
                                continue
                            cand = (root_flow / af).resolve(strict=False)
                            if not (cand.is_file() and cand.is_relative_to(root_flow)):
                                missing_anchor = True
                                _err(
                                    "ANCHOR_HASH_MISMATCH",
                                    af,
                                    f"Declared anchors_file '{af}' is missing or outside flow directory.",
                                )
                    live_anchors = _collect_anchor_file_hashes(live_spec, fp.parent)
                    raw_rec_anchors = receipt.get("anchor_files_sha256")
                    rec_anchors = raw_rec_anchors if isinstance(raw_rec_anchors, dict) else {}
                    if not missing_anchor and (
                        (raw_rec_anchors is not None and not isinstance(raw_rec_anchors, dict))
                        or dict(sorted(rec_anchors.items())) != dict(sorted(live_anchors.items()))
                    ):
                        _err(
                            "ANCHOR_HASH_MISMATCH",
                            "anchors_file",
                            "export_manifest.json anchor_files_sha256 does not match live anchor sidecar(s) on disk.",
                        )

    outputs = receipt.get("outputs") if (isinstance(receipt, dict) and isinstance(receipt.get("outputs"), dict)) else {}
    proj_outputs = (
        proj_receipt.get("outputs")
        if (isinstance(proj_receipt, dict) and isinstance(proj_receipt.get("outputs"), dict))
        else {}
    )

    resolved_paths: Dict[str, Optional[Path]] = {
        "svg": svg_path if svg_sha else None,
        "pptx": pptx_path if pptx_sha else None,
        "pdf": None,
        "png": None,
        "tiff": None,
    }
    format_hashes: Dict[str, Optional[str]] = {
        "svg": svg_sha,
        "pptx": pptx_sha,
        "pdf": None,
        "png": None,
        "tiff": None,
    }

    for fmt in ("pdf", "png", "tiff"):
        entry = outputs.get(fmt)
        base_root = exp
        if not isinstance(entry, dict) and fmt in ("pdf", "png") and isinstance(proj_outputs.get(fmt), dict):
            entry = proj_outputs[fmt]
            base_root = proj
        if not isinstance(entry, dict) or not isinstance(entry.get("filename"), str):
            _err(
                "MISSING_DELIVERABLE",
                fmt,
                f"Format '{fmt}' is missing from export_manifest.json; cannot verify 5-format parity.",
            )
            continue
        fname = entry["filename"]
        if Path(fname).name != fname or ":" in fname:
            _err("EXPORT_MANIFEST_INVALID", fname, f"Unsafe filename {fname!r} in export_manifest.json.")
            continue
        fpath = base_root / fname
        if not fpath.is_file() or not fpath.resolve().is_relative_to(base_root):
            _err("MISSING_DELIVERABLE", fname, f"Exported {fmt.upper()} file '{fname}' is missing on disk.")
            continue
        live_sha = file_sha256(fpath)
        expected_sha = entry.get("sha256")
        if not expected_sha or live_sha != expected_sha:
            _err(
                "DELIVERABLE_HASH_MISMATCH",
                fname,
                f"Live SHA-256 of '{fname}' does not match export_manifest.json (stale or tampered {fmt.upper()}).",
            )
            continue
        resolved_paths[fmt] = fpath
        format_hashes[fmt] = live_sha

    # Check for untracked/competing stale TIFF files in export_dir (and root project_dir if separate)
    manifest_tiff_name = (
        outputs["tiff"].get("filename")
        if isinstance(outputs.get("tiff"), dict)
        else None
    )
    if exp.is_dir():
        for cand in sorted(exp.iterdir()):
            if not cand.is_file():
                continue
            if cand.suffix.lower() in (".tif", ".tiff") and cand.name.startswith("figure"):
                if manifest_tiff_name is None or cand.name != manifest_tiff_name:
                    _err(
                        "STALE_DELIVERABLE_CONFLICT",
                        cand.name,
                        f"Untracked stale TIFF '{cand.name}' present in export directory '{exp.name}'.",
                    )

    if not ignore_project_root_tiffs and proj.is_dir() and exp != proj:
        for cand in sorted(proj.iterdir()):
            if not cand.is_file():
                continue
            if cand.suffix.lower() in (".tif", ".tiff") and cand.name.startswith("figure"):
                cand_sha = file_sha256(cand)
                if cand_sha != format_hashes.get("tiff"):
                    _err(
                        "STALE_DELIVERABLE_CONFLICT",
                        cand.name,
                        f"Stale root TIFF '{cand.name}' in project directory does not match current delivery.",
                    )

    version_hash = _compute_version_hash(
        format_hashes,
        source_flow_sha256=receipt.get("source_flow_sha256") if isinstance(receipt, dict) else None,
        anchor_files_sha256=receipt.get("anchor_files_sha256") if isinstance(receipt, dict) else None,
    )
    return {
        "ok": len(findings) == 0,
        "version_hash": version_hash,
        "formats": format_hashes,
        "paths": {k: (str(v) if v is not None else None) for k, v in resolved_paths.items()},
        "manifest_path": str(manifest_path) if manifest_path.is_file() else None,
        "findings": findings,
    }


def _collect_dir_files(src_dir: Path, dst_dir: Path) -> Dict[Path, bytes]:
    staged: Dict[Path, bytes] = {}
    for root_str, _dirs, files in os.walk(src_dir):
        root_p = Path(root_str)
        for fname in files:
            src_f = root_p / fname
            if fname == ".sci_fig.commit.lock":
                continue
            rel = src_f.relative_to(src_dir)
            staged[dst_dir / rel] = src_f.read_bytes()
    return staged


def _atomic_commit_with_removals(
    staged_files: Dict[Path, bytes],
    remove_paths: Sequence[Path],
    *,
    lock_dir: Path,
    lock_timeout_sec: float = 15.0,
) -> None:
    """Atomically stage stale removals, commit staged files, and finalize unlinks with full rollback.

    Moves every existing file in `remove_paths` to a same-directory `.stale_bak` path
    BEFORE mutating any target via `atomic_commit_files`, so a locked file (e.g. Windows
    `PermissionError`) aborts cleanly before any deliverable changes.
    """
    staged_resolved = {p.resolve(strict=False) for p in staged_files}
    to_remove: List[Path] = []
    seen_remove: set[Path] = set()
    for p in remove_paths:
        rp = p.resolve(strict=False)
        if rp in staged_resolved or rp in seen_remove:
            continue
        if p.is_file():
            seen_remove.add(rp)
            to_remove.append(p)
    with project_exclusive_lock(lock_dir, timeout_sec=lock_timeout_sec):
        moved_backups: List[Tuple[Path, Path]] = []
        try:
            # Phase 1: move stale files aside atomically BEFORE committing any target files
            for idx, rp in enumerate(to_remove):
                if not rp.exists():
                    continue
                bak_path = rp.parent / f".{rp.name}.{os.getpid()}.{idx}.{secrets.token_hex(4)}.stale_bak"
                os.replace(str(rp), str(bak_path))
                moved_backups.append((rp, bak_path))
        except Exception as exc:
            for orig_p, bak_p in reversed(moved_backups):
                try:
                    if bak_p.exists():
                        os.replace(str(bak_p), str(orig_p))
                except OSError:
                    pass
            raise RuntimeError(f"DELIVER_STALE_CLEANUP_FAILED {exc}") from exc

        # Phase 2: atomically commit staged target files; restore stale backups on any failure
        try:
            atomic_commit_files(staged_files, lock_dir=lock_dir, _already_locked=True)
        except Exception:
            for orig_p, bak_p in reversed(moved_backups):
                try:
                    if bak_p.exists():
                        os.replace(str(bak_p), str(orig_p))
                except OSError:
                    pass
            raise

        # Phase 3: target commit succeeded; remove staged stale backup files
        for _orig_p, bak_p in moved_backups:
            try:
                if bak_p.exists():
                    bak_p.unlink()
            except OSError:
                pass


def _build_findings_bundle(
    audit_report: Dict[str, Any],
    review_report: Dict[str, Any],
    parity: Dict[str, Any],
    text_manifest_report: Optional[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    audit_issues = list(audit_report.get("issues", []))
    review_findings = list(review_report.get("findings", []))
    parity_findings = list(parity.get("findings", []))
    tm_findings = list(text_manifest_report.get("findings", [])) if text_manifest_report else []

    combined: List[Dict[str, Any]] = []
    for item in audit_issues:
        combined.append({"source": "audit", **item})
    for item in tm_findings:
        combined.append({"source": "text_manifest", **item})
    for item in parity_findings:
        combined.append({"source": "hash_parity", **item})
    for item in review_findings:
        combined.append({"source": "review", **item})

    summary = {
        "audit_errors": int(audit_report.get("summary", {}).get("errors", 0)),
        "audit_warnings": int(audit_report.get("summary", {}).get("warnings", 0)),
        "review_errors": sum(1 for f in review_findings if f.get("severity") == "error"),
        "review_warnings": sum(1 for f in review_findings if f.get("severity") == "warning"),
        "text_manifest_errors": len(tm_findings),
        "hash_parity_errors": len(parity_findings),
        "audit_codes": [i.get("code") for i in audit_issues if i.get("severity") in ("error", "warning")],
        "review_codes": [f.get("code") for f in review_findings if f.get("severity") in ("error", "warning")],
        "text_manifest_codes": [f.get("code") for f in tm_findings],
        "hash_parity_codes": [f.get("code") for f in parity_findings],
        "findings": combined[:15],
    }
    return combined, summary


def verify_delivery_bundle(
    project_dir: Path,
    *,
    export_dir: Optional[Path] = None,
    journal: str = "nature_double",
    dpi: Optional[int] = None,
    strict: bool = True,
    check_svg_geometry: bool = True,
    manifest_path: Optional[Union[Path, str, Mapping[str, Any]]] = None,
    slide_index: int = 0,
    audit_report: Optional[Dict[str, Any]] = None,
    text_manifest_report: Optional[Dict[str, Any]] = None,
    source_flow: Optional[Mapping[str, Any]] = None,
    flow_yaml: Optional[Path] = None,
    ignore_project_root_tiffs: bool = False,
    base_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Read-only verification of a delivered project + export directory bundle.

    Checks L1-L5 audit (+ optional Chrome CDP SVG geometry), optional scientific
    text truth manifest, `review_external_figure` on ALL 5 actual deliverables
    (including custom `export_dir`), and unified 5-format cryptographic hash parity.
    """
    proj = Path(project_dir)
    try:
        journal = canonicalize_journal_preset(journal, allow_canvas=True)
    except ValueError as exc:
        raise ValueError(f"Unsupported journal preset {journal!r}; choose from {sorted(_ALL_JOURNAL_PRESETS)} or a SciFigureAtlas journal") from exc
    target_export_dir = Path(export_dir) if export_dir is not None else (proj / "exports")
    audit_journal = journal if is_valid_journal_preset(journal, allow_canvas=False) else "custom"

    if audit_report is None:
        audit_report = audit_figure_project(
            proj,
            journal_preset=audit_journal,
            base_dir=base_dir or proj,
            check_svg_geometry=check_svg_geometry,
            export_dir=target_export_dir,
        )

    if text_manifest_report is None and manifest_path is not None:
        extra_panel_assets: Optional[Dict[str, Any]] = None
        exp_manifest_file = target_export_dir / "export_manifest.json"
        if exp_manifest_file.is_file():
            try:
                loaded_em = json.loads(exp_manifest_file.read_text(encoding="utf-8"))
                if isinstance(loaded_em, dict) and isinstance(loaded_em.get("source_panel_assets"), dict):
                    extra_panel_assets = loaded_em["source_panel_assets"]
            except Exception:
                extra_panel_assets = None
        eff_source_flow = source_flow
        if eff_source_flow is None and flow_yaml is not None and Path(flow_yaml).is_file():
            try:
                eff_source_flow = load_flow_spec(Path(flow_yaml))
            except Exception:
                eff_source_flow = None
        text_manifest_report = verify_text_manifest(
            proj,
            manifest_path,
            slide_index=slide_index,
            source_flow=eff_source_flow,
            extra_panel_assets=extra_panel_assets,
        )

    pub_metrics = audit_report.get("metrics", {}).get("publication", {})
    svg_geom_meta = pub_metrics.get("svg_geometry_audit") or {}
    svg_geometry_checked = bool(svg_geom_meta.get("checked", False))
    svg_geometry_status = str(svg_geom_meta.get("status") or ("SKIPPED" if not check_svg_geometry else "ERROR"))

    review_report = review_external_figure(
        proj,
        journal=journal,
        export_dir=target_export_dir,
        expected_dpi=dpi,
        check_svg_geometry=False,
        require_pptx_hash=True,
    )
    parity = _verify_five_format_parity(
        proj,
        target_export_dir,
        ignore_project_root_tiffs=ignore_project_root_tiffs,
        flow_yaml=flow_yaml,
    )

    audit_status = str(audit_report.get("overall_status", "FAIL"))
    review_status = str(review_report.get("status", "FAIL"))

    audit_ok = (audit_status == "PASS") if strict else (audit_status != "FAIL")
    review_ok = (review_status == "PASS") if strict else (review_status != "FAIL")
    text_manifest_ok = True if text_manifest_report is None else bool(text_manifest_report["ok"])
    if check_svg_geometry:
        svg_geom_ok = svg_geometry_checked and (
            (svg_geometry_status == "PASS") if strict else (svg_geometry_status != "FAIL")
        )
    else:
        svg_geom_ok = True
    hash_parity_ok = bool(parity["ok"])

    delivery_ready = bool(audit_ok and review_ok and text_manifest_ok and svg_geom_ok and hash_parity_ok)
    combined_findings, findings_summary = _build_findings_bundle(
        audit_report, review_report, parity, text_manifest_report
    )
    if check_svg_geometry and not svg_geometry_checked:
        has_geom_err = any(f.get("code") == "SVG_GEOMETRY_AUDIT_FAILED" for f in combined_findings)
        if not has_geom_err:
            geom_finding = {
                "source": "audit",
                "layer": "L5_PUBLICATION",
                "code": "SVG_GEOMETRY_NOT_CHECKED",
                "severity": "error",
                "target_id": "figure_editable.svg",
                "message": (
                    f"SVG geometry check was required (check_svg_geometry=True) but did not complete "
                    f"(status={svg_geometry_status}, reason={svg_geom_meta.get('reason', 'unavailable')})."
                ),
                "suggested_action": "Install/enable headless Chrome or Edge CDP, or explicitly pass check_svg_geometry=False.",
            }
            combined_findings.append(geom_finding)
            findings_summary["audit_errors"] += 1
            findings_summary["audit_codes"].append("SVG_GEOMETRY_NOT_CHECKED")
            findings_summary["findings"] = combined_findings[:15]

    exported_files: Dict[str, str] = {}
    for fmt in _FIVE_FORMATS:
        p = parity["paths"].get(fmt)
        if p:
            exported_files[fmt] = p
    if parity.get("manifest_path"):
        exported_files["manifest"] = parity["manifest_path"]

    reviewed_files = dict(review_report.get("metrics", {}).get("reviewed_files") or {})

    return {
        "ok": True,
        "delivery_ready": delivery_ready,
        "version_hash": parity["version_hash"],
        "project_dir": str(proj),
        "export_dir": str(target_export_dir),
        "exported_files": exported_files,
        "reviewed_files": reviewed_files,
        "journal": journal,
        "dpi": dpi,
        "strict": strict,
        "audit_status": audit_status,
        "review_status": review_status,
        "svg_geometry_checked": svg_geometry_checked,
        "svg_geometry_status": svg_geometry_status,
        "hash_parity": parity,
        "text_manifest": text_manifest_report,
        "findings": combined_findings,
        "findings_summary": findings_summary,
    }


def deliver_project(
    project_dir: Path,
    *,
    journal: str = "nature_double",
    formats: Sequence[str] = ("pdf", "png", "tiff"),
    dpi: int = 600,
    strict: bool = False,
    check_svg_geometry: Optional[bool] = None,
    manifest_path: Optional[Union[Path, str, Mapping[str, Any]]] = None,
    export_dir: Optional[Path] = None,
    allow_draft: bool = False,
    verify_only: bool = False,
    flow_yaml: Optional[Path] = None,
    lock_timeout_sec: float = 15.0,
    base_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Export and strictly verify an existing compiled `figure.project/` directory."""
    proj = Path(project_dir)
    if not proj.is_dir():
        raise FileNotFoundError(f"Project directory not found: {proj}")
    try:
        journal = canonicalize_journal_preset(journal, allow_canvas=True)
    except ValueError as exc:
        raise ValueError(f"Unsupported journal preset {journal!r}; choose from {sorted(_ALL_JOURNAL_PRESETS)} or a SciFigureAtlas journal") from exc
    if not isinstance(dpi, int) or isinstance(dpi, bool) or not (MIN_EXPORT_DPI <= dpi <= MAX_EXPORT_DPI):
        raise ValueError(f"EXPORT_INVALID_DPI dpi must be int in [{MIN_EXPORT_DPI}, {MAX_EXPORT_DPI}], got {dpi!r}")
    norm_formats = _normalize_formats(formats)
    if manifest_path is not None:
        load_text_manifest(manifest_path)

    eff_geom = bool(strict) if check_svg_geometry is None else bool(check_svg_geometry)
    target_export_dir = Path(export_dir) if export_dir is not None else (proj / "exports")

    assets_res = (proj / "assets").resolve(strict=False)
    exp_res = target_export_dir.resolve(strict=False)
    if exp_res == assets_res or exp_res.is_relative_to(assets_res):
        raise ValueError("EXPORT_PATH_INVALID export_dir cannot target project assets/")

    if verify_only:
        result = verify_delivery_bundle(
            proj,
            export_dir=target_export_dir,
            journal=journal,
            dpi=dpi,
            strict=strict,
            check_svg_geometry=eff_geom,
            manifest_path=manifest_path,
            flow_yaml=flow_yaml,
            base_dir=base_dir or proj,
        )
        result["formats"] = norm_formats
        return result

    # Stage exports into a temporary sibling directory and verify BEFORE committing so any
    # strict audit/text_manifest/review failure leaves target_export_dir untouched.
    target_export_dir.parent.mkdir(parents=True, exist_ok=True)
    stage_exp = Path(
        tempfile.mkdtemp(prefix=f".deliver_exp_{target_export_dir.name}_", dir=str(target_export_dir.parent))
    )
    try:
        export_figure_project(
            proj,
            formats=norm_formats,
            dpi=dpi,
            out_dir=stage_exp,
            lock_timeout_sec=lock_timeout_sec,
            allow_draft=allow_draft,
            fast_preview=False,
        )
        # Preserve prior source_flow / anchor provenance ONLY when live SVG & PPTX match previous manifest
        cur_svg_sha = file_sha256(proj / "figure_editable.svg")
        cur_pptx_sha = file_sha256(proj / "figure_editable.pptx")
        prev_panel_assets: Optional[Dict[str, Sequence[str]]] = None
        prev_flow_sha: Optional[str] = None
        prev_anchor_hashes: Optional[Dict[str, str]] = None
        prev_manifest = target_export_dir / "export_manifest.json"
        if prev_manifest.is_file():
            try:
                loaded_pm = json.loads(prev_manifest.read_text(encoding="utf-8"))
                if isinstance(loaded_pm, dict):
                    if isinstance(loaded_pm.get("source_panel_assets"), dict):
                        prev_panel_assets = loaded_pm["source_panel_assets"]
                    if (
                        cur_svg_sha
                        and cur_pptx_sha
                        and loaded_pm.get("source_svg_sha256") == cur_svg_sha
                        and loaded_pm.get("source_pptx_sha256") == cur_pptx_sha
                    ):
                        if isinstance(loaded_pm.get("source_flow_sha256"), str):
                            prev_flow_sha = loaded_pm["source_flow_sha256"]
                        if isinstance(loaded_pm.get("anchor_files_sha256"), dict):
                            prev_anchor_hashes = loaded_pm["anchor_files_sha256"]
            except Exception:
                pass
        _enrich_export_manifest(
            proj,
            stage_exp,
            source_flow_sha256=prev_flow_sha,
            anchor_files_sha256=prev_anchor_hashes,
            source_panel_assets=prev_panel_assets,
        )

        verified = verify_delivery_bundle(
            proj,
            export_dir=stage_exp,
            journal=journal,
            dpi=dpi,
            strict=strict,
            check_svg_geometry=eff_geom,
            manifest_path=manifest_path,
            flow_yaml=flow_yaml,
            ignore_project_root_tiffs=True,
            base_dir=base_dir or proj,
        )

        def _map_exp_path(raw_p: Optional[str]) -> Optional[str]:
            if not raw_p:
                return None
            sp = Path(raw_p).resolve(strict=False)
            exp_s = stage_exp.resolve(strict=False)
            if sp.is_relative_to(exp_s):
                return str(target_export_dir / sp.relative_to(exp_s))
            return raw_p

        committed = False
        if verified["delivery_ready"]:
            staged_files = _collect_dir_files(stage_exp, target_export_dir)

            # When exporting directly into project_dir (`export_dir == proj`), preserve untouched fresh
            # format receipts (e.g. pdf/png exported from identical SVG) from existing project
            # export_manifest.json, preserving per-format DPI (entry DPI > filename DPI > top-level DPI).
            if exp_res == proj.resolve() and prev_manifest.is_file():
                staged_man_key = target_export_dir / "export_manifest.json"
                if staged_man_key in staged_files:
                    def _pick_fmt_dpi(ent_dict: Dict[str, Any], top_dpi: Any) -> Optional[int]:
                        raw_ed = ent_dict.get("dpi")
                        if isinstance(raw_ed, int) and not isinstance(raw_ed, bool) and raw_ed > 0:
                            return raw_ed
                        fn_val = ent_dict.get("filename")
                        if isinstance(fn_val, str):
                            m_fn = re.search(r"_(\d+)dpi\.", fn_val, re.I)
                            if m_fn:
                                return int(m_fn.group(1))
                        if isinstance(top_dpi, int) and not isinstance(top_dpi, bool) and top_dpi > 0:
                            return top_dpi
                        return None

                    prev_m = json.loads(prev_manifest.read_text(encoding="utf-8"))
                    new_m = json.loads(staged_files[staged_man_key].decode("utf-8"))
                    if (
                        isinstance(prev_m, dict)
                        and isinstance(new_m, dict)
                        and cur_svg_sha
                        and prev_m.get("source_svg_sha256") == cur_svg_sha
                        and isinstance(prev_m.get("outputs"), dict)
                        and isinstance(new_m.get("outputs"), dict)
                    ):
                        prev_dpi = prev_m.get("dpi")
                        new_dpi = new_m.get("dpi")
                        merged_outs: Dict[str, Any] = {}
                        for fmt_k, fmt_v in prev_m["outputs"].items():
                            if isinstance(fmt_v, dict):
                                ent = dict(fmt_v)
                                eff_d = _pick_fmt_dpi(ent, prev_dpi)
                                if eff_d is not None:
                                    ent["dpi"] = eff_d
                                merged_outs[fmt_k] = ent
                            else:
                                merged_outs[fmt_k] = fmt_v
                        for fmt_k, fmt_v in new_m["outputs"].items():
                            if isinstance(fmt_v, dict):
                                ent = dict(fmt_v)
                                eff_d = _pick_fmt_dpi(ent, new_dpi)
                                if eff_d is not None:
                                    ent["dpi"] = eff_d
                                merged_outs[fmt_k] = ent
                            else:
                                merged_outs[fmt_k] = fmt_v
                        new_m["outputs"] = merged_outs
                        prev_fmts = [f for f in (prev_m.get("formats") or []) if isinstance(f, str)] if isinstance(prev_m.get("formats"), list) else []
                        new_fmts = [f for f in (new_m.get("formats") or []) if isinstance(f, str)] if isinstance(new_m.get("formats"), list) else []
                        out_keys = [k for k in merged_outs.keys() if isinstance(k, str)]
                        new_m["formats"] = list(dict.fromkeys([*prev_fmts, *new_fmts, *out_keys]))
                        staged_files[staged_man_key] = (
                            json.dumps(new_m, indent=2, ensure_ascii=False) + "\n"
                        ).encode("utf-8")

            # Stage missing standard root PDF / PNG inside a temporary dir so they commit
            # atomically with target_export_dir (zero partial mutations to proj on failure).
            if export_dir is None:
                root_png_dpi = 300
                try:
                    if is_valid_journal_preset(journal, allow_canvas=False):
                        from sci_fig.validation.publication_audit import resolve_journal_preset
                        root_png_dpi = max(300, int(resolve_journal_preset(journal).get("min_dpi", 300)))
                except Exception:
                    root_png_dpi = 300
                root_png_name = f"figure_{root_png_dpi}dpi.png"
                # Only generate a missing root PNG when NO root figure_*dpi.png exists yet;
                # never overwrite or delete an already-verified root PNG after verify_delivery_bundle.
                has_root_png = proj.is_dir() and any(
                    cand_png.is_file() and bool(re.fullmatch(r"figure_\d+dpi\.png", cand_png.name, re.I))
                    for cand_png in proj.iterdir()
                )
                missing_root = [
                    fmt
                    for fmt, exists in (("pdf", (proj / "figure.pdf").is_file()), ("png", has_root_png))
                    if not exists
                ]
                if missing_root:
                    stage_root_exp = Path(
                        tempfile.mkdtemp(prefix=f".deliver_root_{proj.name}_", dir=str(proj.parent))
                    )
                    try:
                        export_figure_project(
                            proj,
                            formats=missing_root,
                            dpi=root_png_dpi,
                            out_dir=stage_root_exp,
                            lock_timeout_sec=lock_timeout_sec,
                            allow_draft=allow_draft,
                            fast_preview=False,
                        )
                        for fmt, fname in (("pdf", "figure.pdf"), ("png", root_png_name)):
                            if fmt in missing_root and (stage_root_exp / fname).is_file():
                                staged_files[proj / fname] = (stage_root_exp / fname).read_bytes()
                        # Reconcile root export_manifest.json atomically if generated
                        stage_root_manifest = stage_root_exp / "export_manifest.json"
                        if stage_root_manifest.is_file():
                            new_rm = json.loads(stage_root_manifest.read_text(encoding="utf-8"))
                            existing_rm_path = proj / "export_manifest.json"
                            if existing_rm_path.is_file():
                                try:
                                    cur_rm = json.loads(existing_rm_path.read_text(encoding="utf-8"))
                                    if (
                                        isinstance(cur_rm, dict)
                                        and cur_rm.get("source_svg_sha256") == new_rm.get("source_svg_sha256")
                                        and isinstance(cur_rm.get("outputs"), dict)
                                    ):
                                        merged_outputs = dict(cur_rm["outputs"])
                                        merged_outputs.update(new_rm.get("outputs") or {})
                                        cur_rm["outputs"] = merged_outputs
                                        if "png" in missing_root and new_rm.get("dpi") is not None:
                                            cur_rm["dpi"] = new_rm["dpi"]
                                        cur_fmts = [f for f in cur_rm["formats"] if isinstance(f, str)] if isinstance(cur_rm.get("formats"), list) else []
                                        new_fmts = [f for f in new_rm["formats"] if isinstance(f, str)] if isinstance(new_rm.get("formats"), list) else []
                                        cur_rm["formats"] = list(
                                            dict.fromkeys([*cur_fmts, *new_fmts, *(k for k in merged_outputs.keys() if isinstance(k, str))])
                                        )
                                        new_rm = cur_rm
                                except Exception:
                                    pass
                            staged_files[existing_rm_path] = (
                                json.dumps(new_rm, indent=2, ensure_ascii=False) + "\n"
                            ).encode("utf-8")
                    finally:
                        shutil.rmtree(stage_root_exp, ignore_errors=True)
            staged_resolved = {p.resolve(strict=False) for p in staged_files}
            # Never remove any deliverable that participated in verified 5-format parity or review
            protected_paths = set(staged_resolved)
            for _p_val in (verified["hash_parity"].get("paths") or {}).values():
                _mapped = _map_exp_path(_p_val)
                if _mapped:
                    protected_paths.add(Path(_mapped).resolve(strict=False))
            for _p_val in (verified.get("reviewed_files") or {}).values():
                _mapped = _map_exp_path(_p_val)
                if _mapped:
                    protected_paths.add(Path(_mapped).resolve(strict=False))
            stale_remove: List[Path] = []
            seen_remove: set[Path] = set()
            if target_export_dir.is_dir():
                for cand in target_export_dir.iterdir():
                    is_stale_tif = cand.is_file() and cand.suffix.lower() in (".tif", ".tiff") and cand.name.startswith("figure")
                    is_stale_dpi_png = cand.is_file() and bool(re.fullmatch(r"figure_\d+dpi\.png", cand.name, re.I))
                    if is_stale_tif or is_stale_dpi_png:
                        cr = cand.resolve(strict=False)
                        if cr not in protected_paths and cr not in seen_remove:
                            seen_remove.add(cr)
                            stale_remove.append(cand)
            if proj.is_dir() and exp_res != proj.resolve():
                staged_root_dpi_pngs = any(
                    p.parent.resolve(strict=False) == proj.resolve(strict=False)
                    and re.fullmatch(r"figure_\d+dpi\.png", p.name, re.I)
                    for p in staged_files
                )
                for cand in proj.iterdir():
                    is_stale_tif = cand.is_file() and cand.suffix.lower() in (".tif", ".tiff") and cand.name.startswith("figure")
                    is_stale_png = (
                        staged_root_dpi_pngs
                        and cand.is_file()
                        and bool(re.fullmatch(r"figure_\d+dpi\.png", cand.name, re.I))
                    )
                    if is_stale_tif or is_stale_png:
                        cr = cand.resolve(strict=False)
                        if cr not in protected_paths and cr not in seen_remove:
                            seen_remove.add(cr)
                            stale_remove.append(cand)
            _atomic_commit_with_removals(
                staged_files,
                stale_remove,
                lock_dir=proj,
                lock_timeout_sec=lock_timeout_sec,
            )
            committed = True

        mapped_parity = dict(verified["hash_parity"])
        if committed:
            verified["exported_files"] = {
                k: str(_map_exp_path(v)) for k, v in verified["exported_files"].items() if _map_exp_path(v)
            }
            verified["reviewed_files"] = {
                k: str(_map_exp_path(v)) for k, v in verified["reviewed_files"].items() if _map_exp_path(v)
            }
            mapped_parity["paths"] = {
                k: _map_exp_path(v)
                for k, v in (verified["hash_parity"].get("paths") or {}).items()
            }
            mapped_parity["manifest_path"] = _map_exp_path(verified["hash_parity"].get("manifest_path"))
        else:
            verified["exported_files"] = {}
            verified["reviewed_files"] = {}
            mapped_parity["paths"] = {k: None for k in (verified["hash_parity"].get("paths") or {})}
            mapped_parity["manifest_path"] = None

        verified["export_dir"] = str(target_export_dir)
        verified["hash_parity"] = mapped_parity
        verified["committed"] = committed
        verified["rolled_back"] = not committed
        verified["formats"] = norm_formats
        return verified
    finally:
        shutil.rmtree(stage_exp, ignore_errors=True)


def deliver_figure(
    flow_yaml: Path,
    out_dir: Path,
    *,
    sync_pptx: Optional[Path] = None,
    slide_index: int = 0,
    journal: str = "nature_double",
    formats: Sequence[str] = ("pdf", "png", "tiff"),
    dpi: int = 600,
    strict: bool = True,
    check_svg_geometry: bool = True,
    manifest_path: Optional[Union[Path, str, Mapping[str, Any]]] = None,
    export_dir: Optional[Path] = None,
    allow_draft: bool = False,
    paper_style: Optional[Union[str, Path]] = None,
    lock_timeout_sec: float = 15.0,
) -> Dict[str, Any]:
    """Execute an atomic end-to-end figure delivery transaction.

    1. Validates source `flow.yaml`, optional `sync_pptx`, and optional `manifest_path`.
    2. Stages sync, `quality="final"` rebuild, audit, text-truth verification, export,
       and 5-format review inside a temporary staging directory under `out_dir.parent`.
    3. Commits `out_dir`, `export_dir`, and synced `flow.yaml` (with `.bak`) atomically
       ONLY when all enabled gates pass (`delivery_ready == True`). Any failure leaves
       the previous good `out_dir`, `export_dir`, and `flow.yaml` completely intact.
    """
    flow_path = Path(flow_yaml)
    out_path = Path(out_dir)

    if not flow_path.is_file():
        raise FileNotFoundError(f"FLOW_SPEC_NOT_FOUND flow.yaml not found: {flow_path}")
    try:
        journal = canonicalize_journal_preset(journal, allow_canvas=True)
    except ValueError as exc:
        raise ValueError(f"Unsupported journal preset {journal!r}; choose from {sorted(_ALL_JOURNAL_PRESETS)} or a SciFigureAtlas journal") from exc
    if not isinstance(dpi, int) or isinstance(dpi, bool) or not (MIN_EXPORT_DPI <= dpi <= MAX_EXPORT_DPI):
        raise ValueError(f"EXPORT_INVALID_DPI dpi must be int in [{MIN_EXPORT_DPI}, {MAX_EXPORT_DPI}], got {dpi!r}")
    norm_formats = _normalize_formats(formats)

    # 1. Pre-validate inputs before touching staging or disk
    source_flow_spec = load_flow_spec(flow_path)
    if manifest_path is not None:
        load_text_manifest(manifest_path)

    matched_sync_shapes: List[str] = []
    sync_path: Optional[Path] = None
    if sync_pptx is not None:
        sync_path = Path(sync_pptx)
        matched_sync_shapes = _validate_sync_pptx_provenance(
            sync_path, source_flow_spec, slide_index=slide_index
        )

    target_export_dir = Path(export_dir) if export_dir is not None else (out_path / "exports")
    out_res = out_path.resolve(strict=False)
    exp_res = target_export_dir.resolve(strict=False)
    assets_res = (out_path / "assets").resolve(strict=False)
    if exp_res == assets_res or exp_res.is_relative_to(assets_res):
        raise ValueError("EXPORT_PATH_INVALID export_dir cannot target out_dir/assets/")

    # 2. Prepare temporary staging directories under out_dir.parent
    out_path.parent.mkdir(parents=True, exist_ok=True)
    stage_root = Path(
        tempfile.mkdtemp(prefix=f".deliver_staging_{out_path.name}_", dir=str(out_path.parent))
    )
    stage_project_dir = stage_root / "project"
    stage_project_dir.mkdir(parents=True, exist_ok=True)

    export_inside_out = exp_res == out_res or exp_res.is_relative_to(out_res)
    if exp_res == out_res:
        stage_export_dir = stage_project_dir
    elif export_inside_out:
        stage_export_dir = stage_project_dir / exp_res.relative_to(out_res)
    else:
        stage_export_dir = stage_root / "exports"

    staged_yaml: Optional[Path] = None
    try:
        # Preserve prior history & locks in staging without modifying live out_dir
        if (out_path / ".history").is_dir():
            shutil.copytree(out_path / ".history", stage_project_dir / ".history")
        if (out_path / ".locks.json").is_file():
            shutil.copy2(out_path / ".locks.json", stage_project_dir / ".locks.json")

        # 3. Optional staged PPTX sync (in flow_path.parent so all relative asset paths resolve identically)
        sync_info: Optional[Dict[str, Any]] = None
        sync_warnings: List[str] = []
        effective_yaml = flow_path
        effective_flow_spec = source_flow_spec

        if sync_path is not None:
            from sci_fig.pptx_bridge import sync_from_pptx

            fd, tmp_yaml_name = tempfile.mkstemp(
                prefix=".deliver_sync_",
                suffix=flow_path.suffix or ".yaml",
                dir=str(flow_path.parent),
            )
            staged_yaml = Path(tmp_yaml_name)
            with os.fdopen(fd, "wb") as fh:
                fh.write(flow_path.read_bytes())

            sync_res = sync_from_pptx(
                sync_path,
                staged_yaml,
                slide_index=slide_index,
                dry_run=False,
                backup=False,
            )
            effective_flow_spec = load_flow_spec(staged_yaml)
            sync_warnings = list(sync_res.get("warnings") or [])
            sync_info = {
                "pptx_file": str(sync_path),
                "slide_index": slide_index,
                "matched_shapes": matched_sync_shapes,
                "updated_steps": list(sync_res.get("updated_steps", [])),
                "updated_overlays": list(sync_res.get("updated_overlays", [])),
                "changes": list(sync_res.get("changes", [])),
                "warnings": sync_warnings,
                "yaml_written": False,
                "backup_path": None,
            }
            effective_yaml = staged_yaml

        source_flow_sha = file_sha256(effective_yaml)
        anchor_hashes = _collect_anchor_file_hashes(effective_flow_spec, flow_path.parent)
        source_panel_assets = _collect_source_panel_assets(effective_flow_spec)

        # Always rebuild quality="final" from the updated YAML with delivery target DPI
        build_res = build_flow(
            effective_yaml,
            stage_project_dir,
            quality="final",
            paper_style=paper_style,
            journal=journal,
            fast_preview=False,
            dpi=dpi,
        )

        # 4. Export requested formats at dpi into stage_export_dir + unified 5-format SHA-256 manifest
        # Export BEFORE L1-L5 audit so publication_audit strictly verifies the actual staged export_manifest.json.
        export_figure_project(
            stage_project_dir,
            formats=norm_formats,
            dpi=dpi,
            out_dir=stage_export_dir,
            lock_timeout_sec=lock_timeout_sec,
            allow_draft=allow_draft,
            fast_preview=False,
        )
        _enrich_export_manifest(
            stage_project_dir,
            stage_export_dir,
            source_flow_sha256=source_flow_sha,
            anchor_files_sha256=anchor_hashes,
            source_panel_assets=source_panel_assets,
        )

        # 5. Strict L1-L5 audit (+ optional Chrome CDP SVG geometry) & optional text truth manifest
        audit_journal = journal if is_valid_journal_preset(journal, allow_canvas=False) else "custom"
        audit_report = audit_figure_project(
            stage_project_dir,
            journal_preset=audit_journal,
            base_dir=stage_project_dir,
            check_svg_geometry=check_svg_geometry,
            export_dir=stage_export_dir,
        )
        text_manifest_report = (
            verify_text_manifest(
                stage_project_dir,
                manifest_path,
                slide_index=slide_index,
                source_flow=effective_flow_spec,
            )
            if manifest_path is not None
            else None
        )

        # 6. Review ACTUAL delivery/export artifacts and enforce unified 5-format hash parity
        verified = verify_delivery_bundle(
            stage_project_dir,
            export_dir=stage_export_dir,
            journal=journal,
            dpi=dpi,
            strict=strict,
            check_svg_geometry=check_svg_geometry,
            manifest_path=None,
            slide_index=slide_index,
            audit_report=audit_report,
            text_manifest_report=text_manifest_report,
            base_dir=stage_project_dir,
        )

        delivery_ready = bool(verified["delivery_ready"])
        combined_findings = verified["findings"]
        findings_summary = verified["findings_summary"]

        # 7. Atomic commit ONLY when delivery_ready is True; otherwise roll back leaving out_dir intact
        committed = False
        committed_exported_files: Dict[str, str] = {}
        committed_reviewed_files: Dict[str, str] = {}

        # Map staged paths to their final logical target paths (never leaking temp staging dir names)
        def _map_target_path(staged_p: Optional[str]) -> Optional[str]:
            if not staged_p:
                return None
            sp = Path(staged_p).resolve(strict=False)
            proj_s = stage_project_dir.resolve(strict=False)
            exp_s = stage_export_dir.resolve(strict=False)
            if sp.is_relative_to(exp_s) and not export_inside_out:
                return str(target_export_dir / sp.relative_to(exp_s))
            if sp.is_relative_to(proj_s):
                return str(out_path / sp.relative_to(proj_s))
            return staged_p

        mapped_parity = dict(verified["hash_parity"])
        mapped_parity["paths"] = {
            k: (_map_target_path(v) if committed else None)
            for k, v in (verified["hash_parity"].get("paths") or {}).items()
        }
        mapped_parity["manifest_path"] = (
            _map_target_path(verified["hash_parity"].get("manifest_path")) if committed else None
        )

        if delivery_ready:
            staged_files = _collect_dir_files(stage_project_dir, out_path)
            if not export_inside_out:
                staged_files.update(_collect_dir_files(stage_export_dir, target_export_dir))

            if sync_info is not None and staged_yaml is not None and sync_info["changes"]:
                bak_path = _backup_path_for(flow_path)
                staged_files[bak_path] = flow_path.read_bytes()
                staged_files[flow_path] = staged_yaml.read_bytes()
                sync_info["yaml_written"] = True
                sync_info["backup_path"] = str(bak_path)

            # Remove any stale competing TIFFs and old-DPI PNGs from previous revisions in out_path / target_export_dir
            staged_resolved = {p.resolve(strict=False) for p in staged_files}
            stale_remove: List[Path] = []
            seen_remove: set[Path] = set()
            for scan_dir in (out_path, target_export_dir, out_path / "exports"):
                if scan_dir.is_dir():
                    for cand in scan_dir.iterdir():
                        is_stale_tif = cand.is_file() and cand.suffix.lower() in (".tif", ".tiff") and cand.name.startswith("figure")
                        is_stale_dpi_png = cand.is_file() and bool(re.fullmatch(r"figure_\d+dpi\.png", cand.name, re.I))
                        if is_stale_tif or is_stale_dpi_png:
                            cr = cand.resolve(strict=False)
                            if cr not in staged_resolved and cr not in seen_remove:
                                seen_remove.add(cr)
                                stale_remove.append(cand)

            _atomic_commit_with_removals(
                staged_files,
                stale_remove,
                lock_dir=out_path,
                lock_timeout_sec=lock_timeout_sec,
            )
            committed = True

            committed_exported_files = {
                k: str(_map_target_path(v)) for k, v in verified["exported_files"].items() if _map_target_path(v)
            }
            committed_reviewed_files = {
                k: str(_map_target_path(v)) for k, v in verified["reviewed_files"].items() if _map_target_path(v)
            }
            mapped_parity["paths"] = {
                k: _map_target_path(v)
                for k, v in (verified["hash_parity"].get("paths") or {}).items()
            }
            mapped_parity["manifest_path"] = _map_target_path(verified["hash_parity"].get("manifest_path"))

        return {
            "ok": True,
            "delivery_ready": delivery_ready,
            "committed": committed,
            "rolled_back": not committed,
            "version_hash": verified["version_hash"],
            "project_dir": str(out_path),
            "export_dir": str(target_export_dir),
            "exported_files": committed_exported_files,
            "reviewed_files": committed_reviewed_files,
            "journal": journal,
            "dpi": dpi,
            "formats": norm_formats,
            "strict": strict,
            "audit_status": verified["audit_status"],
            "review_status": verified["review_status"],
            "svg_geometry_checked": verified["svg_geometry_checked"],
            "svg_geometry_status": verified["svg_geometry_status"],
            "hash_parity": mapped_parity,
            "text_manifest": text_manifest_report,
            "sync": sync_info,
            "warnings": sync_warnings,
            "revision": build_res.get("rev"),
            "findings": combined_findings,
            "findings_summary": findings_summary,
        }
    finally:
        if staged_yaml is not None and staged_yaml.exists():
            try:
                staged_yaml.unlink()
            except OSError:
                pass
        shutil.rmtree(stage_root, ignore_errors=True)
