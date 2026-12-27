"""Publication export engine: SVG master -> vector PDF + exact-DPI PNG/TIFF.

Uses headless Chrome/Edge as the zero-network SVG rasterizer/PDF printer and Pillow
for exact pixel cropping, DPI metadata embedding (PNG pHYs + TIFF resolution/sRGB ICC/LZW),
and host-metadata stripping. Zero external PDF library dependencies required.
"""
from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import subprocess
import tempfile
import zlib
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from xml.etree import ElementTree as ET

from PIL import Image, ImageCms, PngImagePlugin

from sci_fig.backends.capabilities import find_chrome_bin, find_chrome_bins
from sci_fig.compositor.atomic import atomic_commit_files, file_sha256, project_exclusive_lock

ALLOWED_EXPORT_FORMATS = ("pdf", "png", "tiff")
MAX_EXPORT_MEGAPIXELS = 100.0
MIN_EXPORT_DPI = 150
MAX_EXPORT_DPI = 1200

_MM_RE = re.compile(r"^\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*mm\s*$", re.IGNORECASE)
_MEDIABOX_RE = re.compile(rb"/MediaBox\s*\[\s*([0-9.+\-eE\s]+)\]")
_STREAM_RE = re.compile(rb"stream\r?\n(.*?)\r?\nendstream", re.DOTALL)


def _parse_svg_dimensions_mm(svg_path: Path, ir_fallback: Optional[Dict[str, Any]] = None) -> Tuple[float, float]:
    root = ET.fromstring(svg_path.read_text(encoding="utf-8"))
    mw = _MM_RE.match(root.attrib.get("width", ""))
    mh = _MM_RE.match(root.attrib.get("height", ""))
    if mw and mh:
        w, h = float(mw.group(1)), float(mh.group(1))
        if w > 0 and h > 0:
            return w, h
    if ir_fallback:
        cm = ir_fallback.get("meta", {}).get("canvas_mm", {})
        w, h = float(cm.get("width", 0.0)), float(cm.get("height", 0.0))
        if w > 0 and h > 0:
            return w, h
    raise ValueError(f"EXPORT_INVALID_SVG_SIZE could not resolve physical mm dimensions from {svg_path.name}")


def _normalize_formats(formats: Sequence[str]) -> List[str]:
    out: List[str] = []
    for raw in formats:
        f = str(raw).strip().lower()
        if f == "tif":
            f = "tiff"
        if f not in ALLOWED_EXPORT_FORMATS:
            raise ValueError(f"EXPORT_UNSUPPORTED_FORMAT unsupported format {raw!r}; allowed: {ALLOWED_EXPORT_FORMATS}")
        if f not in out:
            out.append(f)
    if not out:
        raise ValueError("EXPORT_NO_FORMATS at least one format (pdf, png, tiff) must be specified")
    return out


def _build_inline_svg_html(svg_text: str, width_mm: float, height_mm: float, css_w: Optional[float] = None, css_h: Optional[float] = None, *, transparent: bool = False) -> str:
    # Strip XML declaration so SVG embeds cleanly into HTML5
    body_svg = re.sub(r"^\s*<\?xml[^>]*\?>\s*", "", svg_text, count=1)
    if css_w is not None and css_h is not None:
        # Override outer <svg ...> width/height to exact CSS px for device-scale rasterization
        def _patch_open_tag(m: re.Match[str]) -> str:
            tag = m.group(0)
            tag = re.sub(r'\swidth="[^"]*"', f' width="{css_w:.6f}px"', tag, count=1)
            tag = re.sub(r'\sheight="[^"]*"', f' height="{css_h:.6f}px"', tag, count=1)
            if 'style="' in tag:
                tag = re.sub(r'style="([^"]*)"', r'style="\1;display:block;"', tag, count=1)
            else:
                tag = tag[:-1] + ' style="display:block">'
            return tag

        body_svg = re.sub(r"<svg\b[^>]*>", _patch_open_tag, body_svg, count=1)
        page_css = ""
    else:
        page_css = f"@page {{ size: {width_mm:.4f}mm {height_mm:.4f}mm; margin: 0; }}"
        body_svg = re.sub(
            r"<svg\b([^>]*)>",
            lambda m: m.group(0) if 'style="' in m.group(0) else f'<svg{m.group(1)} style="display:block">',
            body_svg,
            count=1,
        )

    return (
        "<!doctype html><html><head><meta charset=\"utf-8\"><title>sci-fig</title><style>"
        f"{page_css}"
        f"html, body {{ margin: 0; padding: 0; background: {'transparent' if transparent else '#ffffff'}; overflow: hidden; }}"
        "</style></head><body>"
        f"{body_svg}"
        "</body></html>"
    )


def _isolated_browser_env(tmp: Path) -> Dict[str, str]:
    """Isolate TEMP/LOCALAPPDATA/XDG dirs into `tmp` so Crashpad works in restricted sandboxes."""
    env = dict(os.environ)
    env_tmp = tmp / "env_tmp"
    env_local = tmp / "env_local"
    env_tmp.mkdir(exist_ok=True)
    env_local.mkdir(exist_ok=True)
    env["TEMP"] = str(env_tmp.resolve())
    env["TMP"] = str(env_tmp.resolve())
    env["TMPDIR"] = str(env_tmp.resolve())
    env["LOCALAPPDATA"] = str(env_local.resolve())
    env["XDG_CONFIG_HOME"] = str(env_local.resolve())
    env["XDG_CACHE_HOME"] = str(env_tmp.resolve())
    env.pop("CHROME_CRASHPAD_PIPE_NAME", None)
    return env


def _run_isolated(cmd, tmp, output, timeout_sec, kind):
    dumps = tmp / "crash_dumps"
    dumps.mkdir(exist_ok=True)
    hardened_flags = [
        f"--crash-dumps-dir={dumps.resolve()}",
        "--disable-crash-reporter",
        "--disable-breakpad",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    full_cmd = [cmd[0], *hardened_flags, *cmd[1:]]
    env = _isolated_browser_env(tmp)
    try:
        res = subprocess.run(
            full_cmd,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"EXPORT_{kind}_FAILED {Path(cmd[0]).name}: {type(exc).__name__} (timeout {timeout_sec}s)") from exc
    if res.returncode or not output.is_file() or output.stat().st_size < 100:
        err = " ".join((res.stderr or "").split())[-500:]
        sandbox_crash = res.returncode in (4294930433, -1073741790, -1073741502) or "crashpad" in err.lower()
        hint = (
            "SANDBOX_BROWSER_BLOCKED: Check crashpad permissions/TEMP access or run export outside restricted sandbox."
            if sandbox_crash
            else "Check browser policy, TEMP and profile locks."
        )
        raise RuntimeError(f"EXPORT_{kind}_FAILED {Path(cmd[0]).name} exit={res.returncode}. {hint} {err}")


def _browser_candidates(primary: Path) -> List[Path]:
    """Return `[primary, *other_discovered_browsers]` without duplicates."""
    out: List[Path] = [primary]
    try:
        prim_key = str(primary.resolve()).lower()
    except OSError:
        prim_key = str(primary).lower()
    for alt in find_chrome_bins():
        try:
            key = str(alt.resolve()).lower()
        except OSError:
            key = str(alt).lower()
        if key != prim_key:
            out.append(alt)
    return out


def _run_chrome_pdf(
    chrome: Path,
    svg_text: str,
    width_mm: float,
    height_mm: float,
    timeout_sec: int = 90,
    *,
    allow_fallback: bool = False,
) -> bytes:
    last_exc: Optional[Exception] = None
    browsers = _browser_candidates(chrome) if allow_fallback else [chrome]
    for browser in browsers:
        with tempfile.TemporaryDirectory(prefix="scifig_pdf_") as td:
            tmp = Path(td)
            html_path = tmp / "export.html"
            pdf_path = tmp / "export.pdf"
            prof_dir = tmp / "chrome_profile"
            html_path.write_text(_build_inline_svg_html(svg_text, width_mm, height_mm), encoding="utf-8")
            cmd = [
                str(browser),
                "--headless=new",
                "--disable-gpu",
                "--no-pdf-header-footer",
                "--host-resolver-rules=MAP * ~NOTFOUND",
                f"--user-data-dir={prof_dir.resolve()}",
                f"--print-to-pdf={pdf_path.resolve()}",
                html_path.resolve().as_uri(),
            ]
            try:
                _run_isolated(cmd, tmp, pdf_path, timeout_sec, "PDF")
                return pdf_path.read_bytes()
            except RuntimeError as exc:
                last_exc = exc
                continue
    assert last_exc is not None
    raise last_exc


def _run_chrome_raster(
    chrome: Path,
    svg_text: str,
    width_mm: float,
    height_mm: float,
    dpi: int,
    timeout_sec: int = 90,
    *,
    transparent: bool = False,
    minimum_pixels: bool = False,
    allow_fallback: bool = False,
) -> Image.Image:
    # Preserve the historical pixel grid for existing figures. Layered canvases
    # use a minimum pixel budget so the column-width review never loses a pixel.
    pixels = math.ceil if minimum_pixels else round
    pw = max(1, pixels(width_mm * dpi / 25.4))
    ph = max(1, pixels(height_mm * dpi / 25.4))
    mp = (pw * ph) / 1_000_000.0
    if mp > MAX_EXPORT_MEGAPIXELS:
        raise ValueError(
            f"EXPORT_TOO_LARGE target raster {pw}x{ph} ({mp:.1f} MP) exceeds {MAX_EXPORT_MEGAPIXELS:.0f} MP limit"
        )
    # Use integer device scale factor so Chrome never hits Windows viewport caps at 600+ DPI
    scale = 4 if max(pw, ph) > 4000 else (2 if max(pw, ph) > 2000 else 1)
    css_w = pw / float(scale)
    css_h = ph / float(scale)
    win_w = int(math.ceil(css_w)) + 16
    win_h = int(math.ceil(css_h)) + 16

    last_exc: Optional[Exception] = None
    browsers = _browser_candidates(chrome) if allow_fallback else [chrome]
    for browser in browsers:
        with tempfile.TemporaryDirectory(prefix="scifig_ras_") as td:
            tmp = Path(td)
            html_path = tmp / "export.html"
            raw_png = tmp / "raw.png"
            prof_dir = tmp / "chrome_profile"
            html_path.write_text(
                _build_inline_svg_html(svg_text, width_mm, height_mm, css_w=css_w, css_h=css_h, transparent=transparent),
                encoding="utf-8",
            )
            cmd = [
                str(browser),
                "--headless=new",
                "--disable-gpu",
                "--host-resolver-rules=MAP * ~NOTFOUND",
                f"--user-data-dir={prof_dir.resolve()}",
                f"--window-size={win_w},{win_h}",
                f"--force-device-scale-factor={scale}",
                *(["--default-background-color=00000000"] if transparent else []),
                f"--screenshot={raw_png.resolve()}",
                html_path.resolve().as_uri(),
            ]
            try:
                _run_isolated(cmd, tmp, raw_png, timeout_sec, "RASTER")
            except RuntimeError as exc:
                last_exc = exc
                continue
            with Image.open(raw_png) as im:
                im.load()
                if im.width < pw or im.height < ph:
                    raise RuntimeError(
                        f"EXPORT_RASTER_TRUNCATED Chrome screenshot {im.size} smaller than target {(pw, ph)}"
                    )
                cropped = im.crop((0, 0, pw, ph))
                if transparent:
                    return cropped.convert("RGBA")
                if cropped.mode in ("RGBA", "LA"):
                    bg = Image.new("RGB", (pw, ph), (255, 255, 255))
                    bg.paste(cropped, mask=cropped.split()[-1])
                    return bg
                return cropped.convert("RGB")
    assert last_exc is not None
    raise last_exc


def rasterize_svg_fast(
    svg_text: str,
    width_mm: float,
    height_mm: float,
    dpi: int = 150,
    *,
    transparent: bool = False,
    minimum_pixels: bool = False,
    timeout_sec: float = 30.0,
    chrome_bin: Optional[Path] = None,
) -> Image.Image:
    """Fast SVG->PNG rasterization via persistent headless Chrome CDP.

    Transparently falls back to fresh isolated `_run_chrome_raster` if CDP is
    unavailable in a restricted environment. Strictly for preview / inspect_render
    workflows; publication PDF and TIFF exports remain on isolated subprocesses.
    """
    from sci_fig.export.chrome_session import ChromeSessionUnavailable, get_preview_chrome

    chrome = Path(chrome_bin) if chrome_bin is not None else find_chrome_bin()
    if chrome is None:
        raise RuntimeError(
            "EXPORT_BACKEND_MISSING: headless Chrome/Edge binary not found; "
            "install Chrome/Edge or set SCI_FIG_CHROME_BIN for PNG rasterization."
        )
    try:
        return get_preview_chrome(chrome).render_svg_png(
            svg_text,
            width_mm,
            height_mm,
            dpi,
            transparent=transparent,
            minimum_pixels=minimum_pixels,
            timeout_sec=timeout_sec,
        )
    except ChromeSessionUnavailable:
        return _run_chrome_raster(
            chrome,
            svg_text,
            width_mm,
            height_mm,
            dpi,
            timeout_sec=max(10, int(math.ceil(timeout_sec))),
            transparent=transparent,
            minimum_pixels=minimum_pixels,
            allow_fallback=True,
        )


def _encode_clean_png(im: Image.Image, dpi: int) -> bytes:
    """Encode RGB PNG with exact pHYs DPI metadata and zero text/host chunks."""
    buf = io.BytesIO()
    im.save(buf, format="PNG", dpi=(dpi, dpi), pnginfo=PngImagePlugin.PngInfo(), optimize=False)
    return buf.getvalue()


def _encode_clean_tiff(im: Image.Image, dpi: int) -> bytes:
    """Encode publication-ready LZW RGB TIFF with embedded sRGB ICC profile and exact DPI."""
    buf = io.BytesIO()
    icc_bytes = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    im.save(
        buf,
        format="TIFF",
        compression="tiff_lzw",
        dpi=(float(dpi), float(dpi)),
        icc_profile=icc_bytes,
        tiffinfo={305: "sci-fig"},
    )
    return buf.getvalue()


def inspect_pdf_deliverable(pdf_path: Path) -> Dict[str, Any]:
    """Dependency-free PDF physical MediaBox, Font, and Image XObject inspector."""
    raw = pdf_path.read_bytes()
    if not raw.startswith(b"%PDF-"):
        raise ValueError(f"INVALID_PDF {pdf_path.name} missing %PDF- header")
    mboxes = _MEDIABOX_RE.findall(raw)
    if not mboxes:
        # Also inspect compressed object streams if any
        for stream_body in _STREAM_RE.findall(raw):
            try:
                dec = zlib.decompress(stream_body)
            except Exception:
                continue
            mboxes.extend(_MEDIABOX_RE.findall(dec))
    if not mboxes:
        raise ValueError(f"INVALID_PDF {pdf_path.name} missing /MediaBox")
    nums = [float(x) for x in mboxes[0].split()]
    if len(nums) != 4:
        raise ValueError(f"INVALID_PDF {pdf_path.name} malformed /MediaBox {mboxes[0]!r}")
    w_pt = abs(nums[2] - nums[0])
    h_pt = abs(nums[3] - nums[1])
    w_mm = w_pt * 25.4 / 72.0
    h_mm = h_pt * 25.4 / 72.0

    # Aggregate raw + decompressed object streams for font/image counts
    corpus = bytearray(raw)
    for stream_body in _STREAM_RE.findall(raw):
        try:
            corpus.extend(b"\n")
            corpus.extend(zlib.decompress(stream_body))
        except Exception:
            continue
    font_count = len(re.findall(rb"/Type\s*/Font\b", corpus))
    image_count = len(re.findall(rb"/Subtype\s*/Image\b", corpus))
    return {
        "page_count": len(mboxes),
        "width_pt": round(w_pt, 4),
        "height_pt": round(h_pt, 4),
        "width_mm": round(w_mm, 4),
        "height_mm": round(h_mm, 4),
        "font_objects": font_count,
        "image_xobjects": image_count,
        "bytes": len(raw),
    }


def inspect_raster_deliverable(img_path: Path) -> Dict[str, Any]:
    """Inspect exported PNG/TIFF pixel dimensions, physical mm size, and DPI tags."""
    with Image.open(img_path) as im:
        im.load()
        w_px, h_px = im.size
        dpi_info = im.info.get("dpi")
        if isinstance(dpi_info, (tuple, list)) and len(dpi_info) >= 2:
            dpi_x, dpi_y = float(dpi_info[0]), float(dpi_info[1])
        else:
            dpi_x = dpi_y = 0.0
        w_mm = (w_px / dpi_x * 25.4) if dpi_x > 0 else 0.0
        h_mm = (h_px / dpi_y * 25.4) if dpi_y > 0 else 0.0
        has_icc = bool(im.info.get("icc_profile"))
        compression = im.info.get("compression")
        return {
            "format": im.format,
            "mode": im.mode,
            "width_px": w_px,
            "height_px": h_px,
            "dpi_x": round(dpi_x, 3),
            "dpi_y": round(dpi_y, 3),
            "width_mm": round(w_mm, 4),
            "height_mm": round(h_mm, 4),
            "has_icc": has_icc,
            "compression": compression,
            "bytes": img_path.stat().st_size,
        }


def export_figure_project(
    project_dir: Path,
    formats: Sequence[str] = ("pdf", "png", "tiff"),
    dpi: int = 300,
    out_dir: Optional[Path] = None,
    lock_timeout_sec: float = 15.0,
    allow_draft: bool = False,
    fast_preview: bool = False,
) -> Dict[str, Any]:
    """Deterministically export compiled figure.project/ to PDF and/or exact-DPI PNG/TIFF.

    Writes outputs atomically into `<project_dir>/exports/` (or explicit `out_dir`) alongside
    `export_manifest.json` containing source SVG hash, output hashes, and physical metrics.
    """
    project_dir = Path(project_dir)
    if not isinstance(dpi, int) or isinstance(dpi, bool) or not (MIN_EXPORT_DPI <= dpi <= MAX_EXPORT_DPI):
        raise ValueError(f"EXPORT_INVALID_DPI dpi must be int in [{MIN_EXPORT_DPI}, {MAX_EXPORT_DPI}], got {dpi!r}")
    norm_formats = _normalize_formats(formats)

    svg_path = project_dir / "figure_editable.svg"
    ir_path = project_dir / "figure_ir.json"
    if not svg_path.is_file():
        raise FileNotFoundError(f"EXPORT_MISSING_SVG {svg_path} does not exist; run `sci-fig build` first")

    chrome = find_chrome_bin()
    if chrome is None:
        raise RuntimeError(
            "EXPORT_BACKEND_MISSING: headless Chrome/Edge binary not found; "
            "install Chrome/Edge or set SCI_FIG_CHROME_BIN for PDF/PNG/TIFF export."
        )

    target_dir = Path(out_dir) if out_dir is not None else (project_dir / "exports")

    # Hold exclusive project lock across the SVG read + manifest commit so `source_svg_sha256`
    # always matches the exact SVG bytes rendered into PDF/PNG/TIFF.
    with project_exclusive_lock(project_dir, timeout_sec=lock_timeout_sec):
        if not svg_path.is_file():
            raise FileNotFoundError(f"EXPORT_MISSING_SVG {svg_path} does not exist; run `sci-fig build` first")
        ir_data = json.loads(ir_path.read_text(encoding="utf-8")) if ir_path.is_file() else None
        if isinstance(ir_data, dict) and not allow_draft:
            modality = ir_data.get("visual_direction", {}).get("modality", "hybrid_3d")
            if modality in ("hybrid_3d", "full_3d"):
                from sci_fig.ir.validator import is_image_group, is_vector_group

                obj_map_exp = {o["object_id"]: o for o in ir_data.get("geometry_nodes", []) if isinstance(o, dict) and "object_id" in o}
                active_3d_gids = {
                    g["group_id"]
                    for g in ir_data.get("scene_groups", [])
                    if isinstance(g, dict) and "group_id" in g and not is_vector_group(g, obj_map_exp)
                    and not is_image_group(g, obj_map_exp)
                }
                rcache = ir_data.get("edit_state", {}).get("render_cache", {})
                if isinstance(rcache, dict):
                    draft_gids = [
                        gid
                        for gid in sorted(active_3d_gids)
                        if isinstance(rcache.get(gid), dict)
                        and isinstance(rcache[gid].get("render_meta"), dict)
                        and str(rcache[gid]["render_meta"].get("render_quality", rcache[gid]["render_meta"].get("quality", "publication"))).lower() == "draft"
                    ]
                    if draft_gids:
                        raise ValueError(
                            f"EXPORT_DRAFT_FORBIDDEN scene_groups {draft_gids} were rendered in 'draft' mode; "
                            f"recompile with `--quality publication` or pass `allow_draft=True` explicitly."
                        )
        width_mm, height_mm = _parse_svg_dimensions_mm(svg_path, ir_fallback=ir_data)
        svg_bytes = svg_path.read_bytes()
        svg_sha = hashlib.sha256(svg_bytes).hexdigest()
        svg_text = svg_bytes.decode("utf-8")

        staged: Dict[Path, bytes] = {}
        outputs_meta: Dict[str, Dict[str, Any]] = {}

        if "pdf" in norm_formats:
            pdf_bytes = _run_chrome_pdf(chrome, svg_text, width_mm, height_mm, allow_fallback=True)
            pdf_out = target_dir / "figure.pdf"
            staged[pdf_out] = pdf_bytes
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as tf:
                tf.write(pdf_bytes)
                tmp_pdf = Path(tf.name)
            try:
                pdf_info = inspect_pdf_deliverable(tmp_pdf)
            finally:
                tmp_pdf.unlink(missing_ok=True)
            if abs(pdf_info["width_mm"] - width_mm) > 0.35 or abs(pdf_info["height_mm"] - height_mm) > 0.35:
                raise RuntimeError(
                    f"EXPORT_PDF_SIZE_MISMATCH expected {width_mm:.2f}x{height_mm:.2f} mm, "
                    f"got {pdf_info['width_mm']:.2f}x{pdf_info['height_mm']:.2f} mm"
                )
            outputs_meta["pdf"] = {
                "filename": pdf_out.name,
                "sha256": hashlib.sha256(pdf_bytes).hexdigest(),
                **pdf_info,
            }

        if "png" in norm_formats or "tiff" in norm_formats:
            min_px = "overlays" in (ir_data or {}).get("layout", {})
            tol_mm = 25.4 / float(dpi) + 1e-4
            isolated_im: Optional[Image.Image] = None
            if not fast_preview or "tiff" in norm_formats:
                # Publication exports (and ALL TIFF exports, even if fast_preview=True)
                # MUST use the fresh isolated Chrome subprocess for deterministic auditability.
                isolated_im = _run_chrome_raster(
                    chrome, svg_text, width_mm, height_mm, dpi, minimum_pixels=min_px, allow_fallback=True
                )
            if "png" in norm_formats:
                if fast_preview:
                    png_im = rasterize_svg_fast(
                        svg_text,
                        width_mm,
                        height_mm,
                        dpi=dpi,
                        transparent=False,
                        minimum_pixels=min_px,
                        chrome_bin=chrome,
                    )
                else:
                    assert isolated_im is not None
                    png_im = isolated_im
                png_bytes = _encode_clean_png(png_im, dpi)
                png_out = target_dir / f"figure_{dpi}dpi.png"
                staged[png_out] = png_bytes
                with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
                    tf.write(png_bytes)
                    tmp_png = Path(tf.name)
                try:
                    p_info = inspect_raster_deliverable(tmp_png)
                finally:
                    tmp_png.unlink(missing_ok=True)
                if abs(p_info["width_mm"] - width_mm) > tol_mm or abs(p_info["height_mm"] - height_mm) > tol_mm:
                    raise RuntimeError(f"EXPORT_PNG_SIZE_MISMATCH {p_info}")
                outputs_meta["png"] = {
                    "filename": png_out.name,
                    "sha256": hashlib.sha256(png_bytes).hexdigest(),
                    **p_info,
                }
            if "tiff" in norm_formats:
                assert isolated_im is not None
                tif_bytes = _encode_clean_tiff(isolated_im, dpi)
                tif_out = target_dir / f"figure_{dpi}dpi.tif"
                staged[tif_out] = tif_bytes
                with tempfile.NamedTemporaryFile(suffix=".tif", delete=False) as tf:
                    tf.write(tif_bytes)
                    tmp_tif = Path(tf.name)
                try:
                    t_info = inspect_raster_deliverable(tmp_tif)
                finally:
                    tmp_tif.unlink(missing_ok=True)
                if abs(t_info["width_mm"] - width_mm) > tol_mm or abs(t_info["height_mm"] - height_mm) > tol_mm:
                    raise RuntimeError(f"EXPORT_TIFF_SIZE_MISMATCH {t_info}")
                outputs_meta["tiff"] = {
                    "filename": tif_out.name,
                    "sha256": hashlib.sha256(tif_bytes).hexdigest(),
                    **t_info,
                }

        manifest: Dict[str, Any] = {
            "schema_version": "1.0.0",
            "source_svg": "figure_editable.svg",
            "source_svg_sha256": svg_sha,
            "canvas_mm": {"width": round(width_mm, 4), "height": round(height_mm, 4)},
            "dpi": dpi,
            "formats": norm_formats,
            "outputs": outputs_meta,
        }
        manifest_path = target_dir / "export_manifest.json"
        staged[manifest_path] = (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode("utf-8")

        target_dir.mkdir(parents=True, exist_ok=True)
        atomic_commit_files(staged)

    return {
        "ok": True,
        "out_dir": str(target_dir),
        "manifest_path": str(manifest_path),
        **manifest,
    }
