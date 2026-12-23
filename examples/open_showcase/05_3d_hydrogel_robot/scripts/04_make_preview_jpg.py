"""Create <=1024 px JPEG previews for visual self-critique (never read raw >1280px PNGs)."""
from __future__ import annotations

import shutil
import sys
from pathlib import Path
from PIL import Image, ImageDraw


def make_stages_sheet(base: Path) -> Path:
    names = ["stage1_robot_hero.png", "stage2_vascular_nav.png", "stage3_release.png"]
    tiles = []
    for n in names:
        p = base / n
        if p.is_file():
            with Image.open(p) as im:
                rgba = im.convert("RGBA")
                bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                comp = Image.alpha_composite(bg, rgba).convert("RGB")
                comp.thumbnail((340, 340), Image.Resampling.LANCZOS)
                tiles.append((n, comp))
    if not tiles:
        raise FileNotFoundError("No stage PNGs found yet")
    pad = 12
    w = sum(t.width for _, t in tiles) + pad * (len(tiles) + 1)
    h = max(t.height for _, t in tiles) + pad * 2 + 24
    sheet = Image.new("RGB", (w, h), (245, 248, 251))
    draw = ImageDraw.Draw(sheet)
    x = pad
    for name, tile in tiles:
        sheet.paste(tile, (x, pad))
        draw.rectangle([x, pad, x + tile.width - 1, pad + tile.height - 1], outline=(180, 195, 210), width=1)
        draw.text((x + 4, pad + tile.height + 4), name, fill=(25, 46, 67))
        x += tile.width + pad
    out = base / "_stages_check.jpg"
    sheet.save(out, format="JPEG", quality=85, subsampling=0)
    print(f"Saved {out} ({out.stat().st_size/1024:.1f} KB, {sheet.size})")
    return out


def make_figure_preview(src_png: Path, out_jpg: Path, brain_copy: Path | None = None) -> Path:
    with Image.open(src_png) as im:
        rgba = im.convert("RGBA")
        bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        rgb = Image.alpha_composite(bg, rgba).convert("RGB")
        rgb.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
        out_jpg.parent.mkdir(parents=True, exist_ok=True)
        rgb.save(out_jpg, format="JPEG", quality=84, subsampling=0)
    print(f"Saved {out_jpg} ({out_jpg.stat().st_size/1024:.1f} KB, {rgb.size})")
    if brain_copy is not None:
        brain_copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(out_jpg, brain_copy)
        print(f"Copied to {brain_copy}")
    return out_jpg


if __name__ == "__main__":
    base = Path(__file__).resolve().parents[1]
    mode = sys.argv[1] if len(sys.argv) > 1 else "stages"
    if mode == "stages":
        make_stages_sheet(base)
    else:
        src = Path(sys.argv[2]) if len(sys.argv) > 2 else (base / "figure.project" / "exports" / "figure_600dpi.png")
        make_figure_preview(src, base / "preview.jpg")
