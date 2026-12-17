"""End-to-end real-machine verification: multi-point Blender world_to_camera_view oracle +
PowerPoint COM export + headless Chrome SVG QA across all 12 tracked example & flagship projects."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
P3_DIR = ROOT / "examples" / "out_multiscale_3d.project"
CHROME_BIN = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")

# Unified QA specification across all 12 tracked projects (8 Phase 1-5 examples + 4 Phase 9-12 flagships):
# paired_jpg: single stacked JPG; ppt_jpg/svg_jpg: dedicated <=1024px flagship previews.
PROJECT_SPECS: List[Dict[str, object]] = [
    {
        "proj_dir": "out_multiscale_3d.project",
        "fig_stem": "fe3o4_lif_multiscale",
        "modality": "hybrid_3d",
        "backend": "blender",
        "allow_extensions": False,
        "journal": "custom",
        "base_dir": ".",
        "paired_jpg": "qa_phase1_ppt_and_chrome.jpg",
    },
    {
        "proj_dir": "out_multiscale_2d.project",
        "fig_stem": "fe3o4_lif_multiscale",
        "modality": "vector_2d",
        "backend": "vector2d",
        "allow_extensions": False,
        "journal": "custom",
        "base_dir": ".",
        "paired_jpg": "qa_phase1_2d_ppt.jpg",
    },
    {
        "proj_dir": "out_electrocatalysis_3d.project",
        "fig_stem": "electrocatalysis_nanosheet",
        "modality": "hybrid_3d",
        "backend": "blender",
        "allow_extensions": False,
        "journal": "nature_double",
        "base_dir": "examples",
        "paired_jpg": "qa_phase3_3d_ppt_and_chrome.jpg",
    },
    {
        "proj_dir": "out_electrocatalysis_25d.project",
        "fig_stem": "electrocatalysis_nanosheet",
        "modality": "2.5d",
        "backend": "vector2d",
        "allow_extensions": False,
        "journal": "nature_double",
        "base_dir": "examples",
        "paired_jpg": "qa_phase3_25d_ppt_and_chrome.jpg",
    },
    {
        "proj_dir": "out_perovskite_qd_3d.project",
        "fig_stem": "perovskite_qd_solar_cell",
        "modality": "hybrid_3d",
        "backend": "blender",
        "allow_extensions": False,
        "journal": "nature_double",
        "base_dir": "examples",
        "paired_jpg": "qa_phase5_opto_3d_ppt_and_chrome.jpg",
    },
    {
        "proj_dir": "out_perovskite_qd_25d.project",
        "fig_stem": "perovskite_qd_solar_cell",
        "modality": "2.5d",
        "backend": "vector2d",
        "allow_extensions": False,
        "journal": "nature_double",
        "base_dir": "examples",
        "paired_jpg": "qa_phase5_opto_25d_ppt_and_chrome.jpg",
    },
    {
        "proj_dir": "out_mrna_lnp_3d.project",
        "fig_stem": "mrna_lnp_delivery",
        "modality": "hybrid_3d",
        "backend": "blender",
        "allow_extensions": False,
        "journal": "nature_double",
        "base_dir": "examples",
        "paired_jpg": "qa_phase5_bio_3d_ppt_and_chrome.jpg",
    },
    {
        "proj_dir": "out_mrna_lnp_25d.project",
        "fig_stem": "mrna_lnp_delivery",
        "modality": "2.5d",
        "backend": "vector2d",
        "allow_extensions": False,
        "journal": "nature_double",
        "base_dir": "examples",
        "paired_jpg": "qa_phase5_bio_25d_ppt_and_chrome.jpg",
    },
    {
        "proj_dir": "out_perovskite_materials_v3.project",
        "fig_stem": "perovskite_materials_v3",
        "modality": "hybrid_3d",
        "backend": "blender",
        "allow_extensions": True,
        "journal": "nature_double",
        "base_dir": "examples",
        "ppt_jpg": "qa_phase9_ppt_thumb.jpg",
        "svg_jpg": "qa_phase9_svg_thumb.jpg",
    },
    {
        "proj_dir": "out_catalysis_nature_v3.project",
        "fig_stem": "catalysis_nature_v3",
        "modality": "vector_2d",
        "backend": "vector2d",
        "allow_extensions": False,
        "journal": "nature_double",
        "base_dir": "examples",
        "ppt_jpg": "qa_nature_v3_ppt_thumb.jpg",
        "svg_jpg": "qa_nature_v3_svg_thumb.jpg",
    },
    {
        "proj_dir": "out_catalysis_nature_3d_v3.project",
        "fig_stem": "catalysis_nature_3d_v3",
        "modality": "hybrid_3d",
        "backend": "blender",
        "allow_extensions": True,
        "journal": "nature_double",
        "base_dir": "examples",
        "ppt_jpg": "qa_nature_3d_v3_ppt_thumb.jpg",
        "svg_jpg": "qa_nature_3d_v3_svg_thumb.jpg",
    },
    {
        "proj_dir": "out_solid_state_battery_science_v1.project",
        "fig_stem": "solid_state_battery_science_v1",
        "modality": "hybrid_3d",
        "backend": "blender",
        "allow_extensions": True,
        "journal": "science_double",
        "base_dir": "examples",
        "ppt_jpg": "qa_science_v1_ppt_thumb.jpg",
        "svg_jpg": "qa_science_v1_svg_thumb.jpg",
    },
]


def ensure_example_builds() -> None:
    built = 0
    for spec in PROJECT_SPECS:
        proj_name = str(spec["proj_dir"])
        pdir = ROOT / "examples" / proj_name
        missing = not all((pdir / f).is_file() for f in ("figure_ir.json", "figure_editable.pptx", "figure_editable.svg"))
        if not missing:
            try:
                cached_ir = json.loads((pdir / "figure_ir.json").read_text(encoding="utf-8"))
            except Exception:
                missing = True
            else:
                for cache_entry in cached_ir.get("edit_state", {}).get("render_cache", {}).values():
                    rel_png = cache_entry.get("png_rel_path") if isinstance(cache_entry, dict) else None
                    if rel_png and not (pdir / rel_png).is_file():
                        missing = True
                        break
        if missing:
            cmd = [
                sys.executable,
                "-m",
                "sci_fig.cli",
                "build",
                f"examples/{spec['fig_stem']}.figure.json",
                "--out-dir",
                f"examples/{proj_name}",
                "--modality",
                str(spec["modality"]),
                "--backend",
                str(spec["backend"]),
            ]
            if bool(spec.get("allow_extensions")):
                cmd.append("--allow-extensions")
            r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=1500)
            assert r.returncode == 0, f"QA rebuild failed for {proj_name}: {r.stdout[-1500:]} {r.stderr[-800:]}"
            built += 1
    print(f"PASS ensure_example_builds ({built} rebuilt from missing deliverables/referenced assets, {len(PROJECT_SPECS) - built} present)")


def verify_multi_point_oracle() -> None:
    ir = json.loads((P3_DIR / "figure_ir.json").read_text(encoding="utf-8"))
    cache = ir["edit_state"]["render_cache"]
    checked = 0
    for anc in ir["anchors"]:
        gid, aid = anc["group_id"], anc["anchor_id"]
        uv_calc = anc["projected_uv"]
        uv_oracle = cache[gid].get("render_meta", {}).get("probe_uvs", {}).get(aid)
        assert uv_oracle is not None, f"Missing Blender world_to_camera_view oracle for {aid} in {gid}"
        err = max(abs(uv_calc[0] - uv_oracle[0]), abs(uv_calc[1] - uv_oracle[1]))
        print(f"  ORACLE {aid} ({gid}): calc={uv_calc} blender={uv_oracle[:2]} max_err={err:.6f}")
        assert err < 0.002, f"Oracle mismatch on {aid}: err={err}"
        checked += 1
    assert checked == 4, f"Expected 4 verified anchors (including T_object-transformed member), got {checked}"
    print(f"PASS verify_multi_point_oracle ({checked}/4 anchors including T_object multi-member transform)")


def export_ppts_batch(pairs: List[Tuple[Path, Path]]) -> None:
    """Export PPTX files in a single PowerPoint COM session preserving exact slide aspect ratio."""
    body = []
    for pptx_path, out_png in pairs:
        body.append(
            f"""
    $pres = $pp.Presentations.Open('{str(pptx_path.resolve())}', $true, $false, $false)
    try {{
        $sw = [double]$pres.PageSetup.SlideWidth
        $sh = [double]$pres.PageSetup.SlideHeight
        $eh = [int][Math]::Max(320, [Math]::Round(1960.0 * ($sh / [Math]::Max(1.0, $sw))))
        $pres.Slides.Item(1).Export('{str(out_png.resolve())}', 'PNG', 1960, $eh)
    }} finally {{
        $pres.Close()
    }}"""
        )
    ps = (
        "$ErrorActionPreference = 'Stop'\n"
        "$pp = New-Object -ComObject PowerPoint.Application\n"
        "try {\n"
        + "\n".join(body)
        + "\n} finally {\n    $pp.Quit()\n}\n"
    )
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=240)
    assert r.returncode == 0 and all(out_png.exists() for _, out_png in pairs), f"PowerPoint export failed: {r.stderr}"
    print(f"PASS PowerPoint COM exported {len(pairs)} PPTX deliverables")


def _svg_aspect_px(svg_path: Path, target_w: int = 1568) -> Tuple[int, int]:
    root = ET.fromstring(svg_path.read_text(encoding="utf-8"))
    vb = (root.get("viewBox") or "").replace(",", " ").split()
    if len(vb) == 4:
        vw, vh = float(vb[2]), float(vb[3])
        if vw > 0 and vh > 0:
            return target_w, max(320, int(round(target_w * vh / vw)))
    return target_w, target_w // 2


def render_chrome_svg(svg_path: Path, out_png: Path) -> None:
    assert CHROME_BIN.is_file(), "chrome.exe not found"
    w_px, h_px = _svg_aspect_px(svg_path)
    html = svg_path.with_name(f"{svg_path.name}.qa.{uuid.uuid4().hex}.html")
    html.write_text(
        '<!doctype html><html><body style="margin:0;background:#fff;">'
        f'<img src="{svg_path.name}" style="width:{w_px}px;height:{h_px}px;display:block;"/>'
        "</body></html>",
        encoding="utf-8",
    )
    try:
        r = subprocess.run(
            [
                str(CHROME_BIN),
                "--headless=new",
                "--disable-gpu",
                f"--window-size={w_px + 12},{h_px + 26}",
                f"--screenshot={out_png.resolve()}",
                html.resolve().as_uri(),
            ],
            capture_output=True,
            text=True,
            timeout=45,
        )
        assert r.returncode == 0 and out_png.exists(), f"Chrome SVG render failed: {r.stderr}"
    finally:
        if html.exists():
            html.unlink()


def verify_asset_hygiene() -> None:
    import zipfile

    from sci_fig.validation.render_audit import find_png_text_chunks

    for spec in PROJECT_SPECS:
        proj_name = str(spec["proj_dir"])
        pdir = ROOT / "examples" / proj_name
        for fname in ("figure_ir.json", "figure_editable.svg", "figure_editable.pptx"):
            fp = pdir / fname
            assert fp.is_file(), f"Missing deliverable {fp}"
            raw = fp.read_bytes()
            assert b"D:\\" not in raw and b"C:\\" not in raw, f"Host path leak inside {proj_name}/{fname}"
        pptx_path = pdir / "figure_editable.pptx"
        with zipfile.ZipFile(pptx_path) as zf:
            for info in zf.infolist():
                data = zf.read(info.filename)
                assert b"D:\\" not in data and b"C:\\" not in data, (
                    f"Host path leak inside {proj_name}/figure_editable.pptx -> {info.filename}"
                )
        assets_dir = pdir / "assets"
        if assets_dir.is_dir():
            assert not list(assets_dir.glob("*.tmp.*")), f"Found stray .tmp.* files in {assets_dir}"
            for pf in assets_dir.glob("*.png"):
                chunks = find_png_text_chunks(pf)
                assert not chunks, f"PNG stream text chunk leak in {proj_name}/assets/{pf.name}: {chunks}"
                with Image.open(pf) as im:
                    im.load()
                    assert not im.info, f"PNG metadata leak in {proj_name}/assets/{pf.name}: {im.info}"
                # Verify all non-IDAT PNG chunks contain zero Windows host path substrings
                # (avoid scanning compressed IDAT zlib stream which has ~4% 3-byte random collision rate on 700 KB PNGs).
                raw = pf.read_bytes()
                pos = 8
                while pos + 12 <= len(raw):
                    clen = int.from_bytes(raw[pos : pos + 4], "big")
                    ctype = raw[pos + 4 : pos + 8]
                    cdata = raw[pos + 8 : pos + 8 + clen]
                    if ctype != b"IDAT":
                        assert b"D:\\" not in cdata and b"C:\\" not in cdata, (
                            f"Host path leak inside PNG {ctype!r} chunk of {proj_name}/assets/{pf.name}"
                        )
                    pos += 12 + clen

    assets = P3_DIR / "assets"
    assert not list(assets.glob("*.tmp.*")), f"Found stray .tmp.* files in {assets}"
    print(f"PASS verify_asset_hygiene (all {len(PROJECT_SPECS)} projects incl. PPTX XML parts: zero .tmp.* files, zero PNG tEXt or host-path leaks)")


def verify_strict_audits() -> None:
    for spec in PROJECT_SPECS:
        proj_name = str(spec["proj_dir"])
        journal = str(spec["journal"])
        base_dir = str(spec["base_dir"])
        r = subprocess.run(
            [sys.executable, "-m", "sci_fig.cli", "audit", f"examples/{proj_name}", "--journal", journal,
             "--strict", "--base-dir", base_dir],
            cwd=str(ROOT), capture_output=True, text=True, timeout=180,
        )
        assert r.returncode == 0, f"strict audit failed for {proj_name}: {r.stdout[-1000:]} {r.stderr[-500:]}"
        rep = json.loads(r.stdout)
        assert rep["overall_status"] == "PASS" and rep["summary"]["errors"] == 0 and rep["summary"]["warnings"] == 0, (
            f"{proj_name} strict audit not clean: {rep['summary']} {rep['issues'][:3]}"
        )
    print(f"PASS verify_strict_audits ({len(PROJECT_SPECS)}/{len(PROJECT_SPECS)} projects: 0 errors, 0 warnings)")


def _assert_rendered_nonblank(png_path: Path, label: str) -> Image.Image:
    with Image.open(png_path) as raw:
        im = raw.convert("RGB")
    assert im.width >= 800 and im.height >= 400, f"{label}: suspiciously small render {im.size}"
    small = im.copy()
    small.thumbnail((400, 400), Image.Resampling.BILINEAR)
    raw_bytes = small.tobytes()
    n_pix = len(raw_bytes) // 3
    non_white = sum(
        1
        for i in range(0, len(raw_bytes), 3)
        if raw_bytes[i] < 245 or raw_bytes[i + 1] < 245 or raw_bytes[i + 2] < 245
    )
    frac = non_white / float(max(1, n_pix))
    assert 0.02 <= frac <= 0.98, f"{label}: rendered image looks blank/fully filled (non-white fraction={frac:.3f})"
    return im


def _compose_two(top: Image.Image, bottom: Image.Image, out_jpg: Path) -> Tuple[int, int]:
    im1, im2 = top.copy(), bottom.copy()
    im1.thumbnail((1024, 540), Image.Resampling.LANCZOS)
    im2.thumbnail((1024, 540), Image.Resampling.LANCZOS)
    combo = Image.new("RGB", (max(im1.width, im2.width), im1.height + im2.height + 12), (226, 232, 240))
    combo.paste(im1, (0, 0))
    combo.paste(im2, (0, im1.height + 12))
    combo.save(out_jpg, "JPEG", quality=80)
    return combo.size


def _save_single_thumb(im: Image.Image, out_jpg: Path) -> Tuple[int, int]:
    cp = im.copy()
    cp.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
    cp.save(out_jpg, "JPEG", quality=80)
    return cp.size


def main() -> None:
    ensure_example_builds()
    verify_multi_point_oracle()
    verify_asset_hygiene()
    verify_strict_audits()

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        ppt_jobs = []
        for spec in PROJECT_SPECS:
            proj_name = str(spec["proj_dir"])
            pptx = ROOT / "examples" / proj_name / "figure_editable.pptx"
            assert pptx.is_file(), f"Missing deliverable {pptx}"
            ppt_jobs.append((pptx, tmp / f"{proj_name}.ppt.png"))
        export_ppts_batch(ppt_jobs)

        chrome_jobs = 0
        for spec in PROJECT_SPECS:
            proj_name = str(spec["proj_dir"])
            svg = ROOT / "examples" / proj_name / "figure_editable.svg"
            assert svg.is_file(), f"Missing SVG deliverable {svg}"
            render_chrome_svg(svg, tmp / f"{proj_name}.chrome.png")
            chrome_jobs += 1
        assert chrome_jobs == len(PROJECT_SPECS), f"Chrome jobs {chrome_jobs} != {len(PROJECT_SPECS)}"
        print(f"PASS headless Chrome rendered {chrome_jobs} SVG deliverables")

        for spec in PROJECT_SPECS:
            proj_name = str(spec["proj_dir"])
            proj_dir = ROOT / "examples" / proj_name
            ppt_im = _assert_rendered_nonblank(tmp / f"{proj_name}.ppt.png", f"{proj_name}/pptx")
            chrome_im = _assert_rendered_nonblank(tmp / f"{proj_name}.chrome.png", f"{proj_name}/chrome")
            if "paired_jpg" in spec:
                jpg_name = str(spec["paired_jpg"])
                size = _compose_two(ppt_im, chrome_im, proj_dir / jpg_name)
                print(f"  QA {proj_name}: {jpg_name} {size}")
            else:
                ppt_jpg = str(spec["ppt_jpg"])
                svg_jpg = str(spec["svg_jpg"])
                s_ppt = _save_single_thumb(ppt_im, proj_dir / ppt_jpg)
                s_svg = _save_single_thumb(chrome_im, proj_dir / svg_jpg)
                print(f"  QA {proj_name}: {ppt_jpg} {s_ppt}, {svg_jpg} {s_svg}")

    print(f"PASS all {len(PROJECT_SPECS)} example & flagship projects exported via PowerPoint COM + Chrome and previews verified")


if __name__ == "__main__":
    main()
