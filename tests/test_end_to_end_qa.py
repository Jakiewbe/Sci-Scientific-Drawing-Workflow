"""Phase 1 end-to-end verification: multi-point Blender world_to_camera_view oracle + PowerPoint COM + Chrome SVG QA."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
P3_DIR = ROOT / "examples" / "out_multiscale_3d.project"
P2_DIR = ROOT / "examples" / "out_multiscale_2d.project"
CHROME_BIN = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")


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
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=90)
    assert r.returncode == 0 and all(out_png.exists() for _, out_png in pairs), f"PowerPoint export failed: {r.stderr}"


def render_chrome_svg(svg_path: Path, out_png: Path) -> None:
    assert CHROME_BIN.is_file(), "chrome.exe not found"
    html = svg_path.with_suffix(".qa.html")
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
    from sci_fig.validation.render_audit import find_png_text_chunks

    assets = P3_DIR / "assets"
    tmp_leftovers = list(assets.glob("*.tmp.*"))
    assert not tmp_leftovers, f"Found stray .tmp.* files in {assets}: {tmp_leftovers}"
    for pf in assets.glob("*.png"):
        chunks = find_png_text_chunks(pf)
        assert not chunks, f"PNG stream text chunk leak in {pf.name}: {chunks}"
        with Image.open(pf) as im:
            im.load()
            assert not im.info, f"PNG metadata leak in {pf.name}: {im.info}"
        raw = pf.read_bytes()
        assert b"D:\\" not in raw and b"C:\\" not in raw, f"Host path leak inside PNG bytes of {pf.name}"
    ir_txt = (P3_DIR / "figure_ir.json").read_text(encoding="utf-8")
    assert "D:\\\\" not in ir_txt and "C:\\\\" not in ir_txt, "Host path leak inside figure_ir.json"
    print("PASS verify_asset_hygiene (zero .tmp.* files, zero pre/post-IDAT PNG tEXt or host-path leaks)")


def main() -> None:
    verify_multi_point_oracle()
    verify_asset_hygiene()

    ppt_3d = P3_DIR / "qa_powerpoint_3d.png"
    svg_3d = P3_DIR / "qa_chrome_svg_3d.png"
    ppt_2d = P2_DIR / "qa_powerpoint_2d.png"

    export_ppts_batch([(P3_DIR / "figure_editable.pptx", ppt_3d), (P2_DIR / "figure_editable.pptx", ppt_2d)])
    render_chrome_svg(P3_DIR / "figure_editable.svg", svg_3d)

    im1 = Image.open(ppt_3d).convert("RGB")
    im2 = Image.open(svg_3d).convert("RGB")
    im1.thumbnail((1024, 540), Image.Resampling.LANCZOS)
    im2.thumbnail((1024, 540), Image.Resampling.LANCZOS)
    combo = Image.new("RGB", (max(im1.width, im2.width), im1.height + im2.height + 12), (226, 232, 240))
    combo.paste(im1, (0, 0))
    combo.paste(im2, (0, im1.height + 12))
    out_jpg = P3_DIR / "qa_phase1_ppt_and_chrome.jpg"
    combo.save(out_jpg, "JPEG", quality=80)

    im_2d = Image.open(ppt_2d).convert("RGB")
    im_2d.thumbnail((1024, 540), Image.Resampling.LANCZOS)
    out_2d_jpg = P2_DIR / "qa_phase1_2d_ppt.jpg"
    im_2d.save(out_2d_jpg, "JPEG", quality=80)
    print(f"PASS dual QA previews saved: {out_jpg} ({combo.size}) & {out_2d_jpg} ({im_2d.size})")


if __name__ == "__main__":
    main()
