"""Build a single <=1024px JPEG comparison contact sheet for visual QA across T01-T06 Routes A/B/C."""
from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = ROOT / "poc" / "results" / "samples"
OUT_JPG = ROOT / "poc" / "results" / "phase0_visual_comparison.jpg"


def load_thumb(path: Path, size: int = 160) -> Image.Image:
    if not path.exists():
        im = Image.new("RGB", (size, size), (240, 240, 240))
        d = ImageDraw.Draw(im)
        d.text((12, size // 2 - 6), "N/A / FAIL", fill=(180, 40, 40))
        return im
    raw = Image.open(path).convert("RGBA")
    # Checkerboard background so true transparency vs opaque background is immediately visible!
    bg = Image.new("RGBA", raw.size, (255, 255, 255, 255))
    tile = 24
    d = ImageDraw.Draw(bg)
    for y in range(0, raw.height, tile):
        for x in range(0, raw.width, tile):
            if ((x // tile) + (y // tile)) % 2 == 1:
                d.rectangle([x, y, x + tile - 1, y + tile - 1], fill=(226, 232, 240, 255))
    comp = Image.alpha_composite(bg, raw).convert("RGB")
    comp.thumbnail((size, size), Image.Resampling.LANCZOS)
    out = Image.new("RGB", (size, size), (255, 255, 255))
    out.paste(comp, ((size - comp.width) // 2, (size - comp.height) // 2))
    return out


def main() -> None:
    cases = ["T01", "T02", "T03", "T04", "T05", "T06"]
    cols = [
        ("Route A: Sculta Preview", lambda c: SAMPLES / "route_A_sculta_jolteon" / f"{c}_sculta_preview.png"),
        ("Route A: Sculta+Jolt PT", lambda c: SAMPLES / "route_A_sculta_jolteon" / f"{c}_jolt_pt_512.png"),
        ("Route B: PyMesh+Jolt Fast", lambda c: SAMPLES / "route_B_pymesh_jolteon" / f"{c}_jolt_fast_512.png"),
        ("Route B: PyMesh+Jolt PT", lambda c: SAMPLES / "route_B_pymesh_jolteon" / f"{c}_jolt_pt_512.png"),
        ("Route C: Blender CPU", lambda c: SAMPLES / "route_C_blender_cpu" / f"{c}_blender_512.png"),
    ]
    cell = 156
    pad = 8
    header_h = 26
    left_w = 48
    W = left_w + len(cols) * (cell + pad) + pad
    H = header_h + len(cases) * (cell + pad) + pad

    sheet = Image.new("RGB", (W, H), (255, 255, 255))
    draw = ImageDraw.Draw(sheet)

    for ci, (label, _) in enumerate(cols):
        x = left_w + ci * (cell + pad) + 4
        draw.text((x, 6), label[:24], fill=(15, 23, 42))

    for ri, cid in enumerate(cases):
        y = header_h + ri * (cell + pad)
        draw.text((8, y + cell // 2 - 6), cid, fill=(15, 23, 42))
        for ci, (_, fn) in enumerate(cols):
            x = left_w + ci * (cell + pad)
            th = load_thumb(fn(cid), cell)
            sheet.paste(th, (x, y))
            draw.rectangle([x, y, x + cell - 1, y + cell - 1], outline=(203, 213, 225))

    sheet.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
    sheet.save(OUT_JPG, "JPEG", quality=82)
    print(f"Saved {OUT_JPG} ({sheet.width}x{sheet.height}, {OUT_JPG.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
