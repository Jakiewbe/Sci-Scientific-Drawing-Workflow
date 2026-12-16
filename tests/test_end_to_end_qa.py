"""End-to-end real-machine verification: multi-point Blender world_to_camera_view oracle +
PowerPoint COM export + headless Chrome SVG QA across all 8 tracked example projects."""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
P3_DIR = ROOT / "examples" / "out_multiscale_3d.project"
P2_DIR = ROOT / "examples" / "out_multiscale_2d.project"
CHROME_BIN = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")

# (project dir, has_svg_chrome_preview, tracked preview filename)
PROJECTS = [
    ("out_multiscale_3d.project", True, "qa_phase1_ppt_and_chrome.jpg"),
    ("out_multiscale_2d.project", True, "qa_phase1_2d_ppt.jpg"),
    ("out_electrocatalysis_3d.project", True, "qa_phase3_3d_ppt_and_chrome.jpg"),
    ("out_electrocatalysis_25d.project", True, "qa_phase3_25d_ppt_and_chrome.jpg"),
    ("out_perovskite_qd_3d.project", True, "qa_phase5_opto_3d_ppt_and_chrome.jpg"),
    ("out_perovskite_qd_25d.project", True, "qa_phase5_opto_25d_ppt_and_chrome.jpg"),
    ("out_mrna_lnp_3d.project", True, "qa_phase5_bio_3d_ppt_and_chrome.jpg"),
    ("out_mrna_lnp_25d.project", True, "qa_phase5_bio_25d_ppt_and_chrome.jpg"),
]

# (project dir, figure json stem, modality, backend) - QA rebuilds any project whose gitignored
# 3D assets are absent (e.g. on a clean checkout) so strict audits/export never depend on
# uncommitted cache files.
BUILD_SPECS = [
    ("out_multiscale_3d.project", "fe3o4_lif_multiscale", "hybrid_3d", "blender"),
    ("out_multiscale_2d.project", "fe3o4_lif_multiscale", "vector_2d", "vector2d"),
    ("out_electrocatalysis_3d.project", "electrocatalysis_nanosheet", "hybrid_3d", "blender"),
    ("out_electrocatalysis_25d.project", "electrocatalysis_nanosheet", "2.5d", "vector2d"),
    ("out_perovskite_qd_3d.project", "perovskite_qd_solar_cell", "hybrid_3d", "blender"),
    ("out_perovskite_qd_25d.project", "perovskite_qd_solar_cell", "2.5d", "vector2d"),
    ("out_mrna_lnp_3d.project", "mrna_lnp_delivery", "hybrid_3d", "blender"),
    ("out_mrna_lnp_25d.project", "mrna_lnp_delivery", "2.5d", "vector2d"),
]


def ensure_example_builds() -> None:
    built = 0
    for proj_name, fig_stem, modality, backend in BUILD_SPECS:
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
            r = subprocess.run(
                [sys.executable, "-m", "sci_fig.cli", "build", f"examples/{fig_stem}.figure.json",
                 "--out-dir", f"examples/{proj_name}", "--modality", modality, "--backend", backend],
                cwd=str(ROOT), capture_output=True, text=True, timeout=1500,
            )
            assert r.returncode == 0, f"QA rebuild failed for {proj_name}: {r.stdout[-1500:]} {r.stderr[-800:]}"
            built += 1
    print(f"PASS ensure_example_builds ({built} rebuilt from missing deliverables/referenced assets, {len(BUILD_SPECS) - built} present)")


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


def export_ppts_batch(pairs: list[tuple[Path, Path]]) -> None:
    """Export one or more PPTX files inside a single PowerPoint COM session (avoids Quit/relaunch COM race)."""
    body = []
    for pptx_path, out_png in pairs:
        body.append(
            f"""
    $pres = $pp.Presentations.Open('{str(pptx_path.resolve())}', $true, $false, $false)
    try {{
        $pres.Slides.Item(1).Export('{str(out_png.resolve())}', 'PNG', 1960, 980)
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
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=180)
    assert r.returncode == 0 and all(out_png.exists() for _, out_png in pairs), f"PowerPoint export failed: {r.stderr}"
    print(f"PASS PowerPoint COM exported {len(pairs)} PPTX deliverables")


def render_chrome_svg(svg_path: Path, out_png: Path) -> None:
    import uuid

    assert CHROME_BIN.is_file(), "chrome.exe not found"
    # Unique sibling wrapper page: never collide with (overwrite and then delete) a pre-existing
    # `figure_editable.qa.html` in the project directory.
    html = svg_path.with_name(f"{svg_path.name}.qa.{uuid.uuid4().hex}.html")
    html.write_text(
        '<!doctype html><html><body style="margin:0;background:#fff;">'
        f'<img src="{svg_path.name}" style="width:1568px;height:784px;display:block;"/>'
        "</body></html>",
        encoding="utf-8",
    )
    try:
        r = subprocess.run(
            [
                str(CHROME_BIN),
                "--headless=new",
                "--disable-gpu",
                "--window-size=1580,810",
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

    # Scan every example project deliverable for host path leakage and temp-file leftovers.
    for proj_name, _has_svg, _jpg in PROJECTS:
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
                raw = pf.read_bytes()
                assert b"D:\\" not in raw and b"C:\\" not in raw, f"Host path leak inside PNG bytes of {proj_name}/assets/{pf.name}"

    assets = P3_DIR / "assets"
    assert not list(assets.glob("*.tmp.*")), f"Found stray .tmp.* files in {assets}"
    print("PASS verify_asset_hygiene (all 8 projects incl. PPTX XML parts: zero .tmp.* files, zero PNG tEXt or host-path leaks)")


def verify_strict_audits() -> None:
    jobs = [
        ("out_multiscale_3d.project", "custom", "."),
        ("out_multiscale_2d.project", "custom", "."),
        ("out_electrocatalysis_3d.project", "nature_double", "examples"),
        ("out_electrocatalysis_25d.project", "nature_double", "examples"),
        ("out_perovskite_qd_3d.project", "nature_double", "examples"),
        ("out_perovskite_qd_25d.project", "nature_double", "examples"),
        ("out_mrna_lnp_3d.project", "nature_double", "examples"),
        ("out_mrna_lnp_25d.project", "nature_double", "examples"),
    ]
    for proj_name, journal, base_dir in jobs:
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
    print(f"PASS verify_strict_audits ({len(jobs)}/8 example projects: 0 errors, 0 warnings)")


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


def _compose_two(top: Image.Image, bottom: Image.Image, out_jpg: Path) -> tuple[int, int]:
    im1, im2 = top.copy(), bottom.copy()
    im1.thumbnail((1024, 540), Image.Resampling.LANCZOS)
    im2.thumbnail((1024, 540), Image.Resampling.LANCZOS)
    combo = Image.new("RGB", (max(im1.width, im2.width), im1.height + im2.height + 12), (226, 232, 240))
    combo.paste(im1, (0, 0))
    combo.paste(im2, (0, im1.height + 12))
    combo.save(out_jpg, "JPEG", quality=80)
    return combo.size


def main() -> None:
    ensure_example_builds()
    verify_multi_point_oracle()
    verify_asset_hygiene()
    verify_strict_audits()

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        ppt_jobs = []
        for proj_name, _has_svg, _jpg in PROJECTS:
            pptx = ROOT / "examples" / proj_name / "figure_editable.pptx"
            assert pptx.is_file(), f"Missing deliverable {pptx}"
            ppt_jobs.append((pptx, tmp / f"{proj_name}.ppt.png"))
        export_ppts_batch(ppt_jobs)

        chrome_jobs = 0
        for proj_name, has_svg, _jpg in PROJECTS:
            assert has_svg, f"{proj_name} must be Chrome-verified"
            svg = ROOT / "examples" / proj_name / "figure_editable.svg"
            assert svg.is_file(), f"Missing SVG deliverable {svg}"
            render_chrome_svg(svg, tmp / f"{proj_name}.chrome.png")
            chrome_jobs += 1
        assert chrome_jobs == len(PROJECTS), f"Chrome jobs {chrome_jobs} != {len(PROJECTS)}"
        print(f"PASS headless Chrome rendered {chrome_jobs} SVG deliverables")

        # Real-machine re-export refreshes the tracked preview JPGs and proves each render is non-blank.
        for proj_name, has_svg, jpg_name in PROJECTS:
            proj_dir = ROOT / "examples" / proj_name
            ppt_im = _assert_rendered_nonblank(tmp / f"{proj_name}.ppt.png", f"{proj_name}/pptx")
            chrome_im = _assert_rendered_nonblank(tmp / f"{proj_name}.chrome.png", f"{proj_name}/chrome")
            out_jpg = proj_dir / jpg_name
            size = _compose_two(ppt_im, chrome_im, out_jpg)
            print(f"  QA {proj_name}: {jpg_name} {size}")

    print(f"PASS all {len(PROJECTS)} example projects exported via PowerPoint COM + Chrome and previews refreshed")


if __name__ == "__main__":
    main()
