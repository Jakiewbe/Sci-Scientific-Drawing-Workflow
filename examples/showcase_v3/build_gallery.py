"""Rebuild the seven assets, four-step flow and same-model style comparison."""
import argparse
from pathlib import Path
import sys

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from sci_fig.asset_specs import STYLE_PRESETS
from sci_fig.backends.render_engines import shutdown_persistent_workers
from sci_fig.flow_specs import build_flow
from sci_fig.modeling import build_asset


def font(size):
    for name in ("arialbd.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def tile(canvas, path, box):
    x, y, w, h = box
    with Image.open(path) as source:
        im = source.convert("RGBA")
    im.thumbnail((w,h), Image.Resampling.LANCZOS)
    canvas.paste(im, (x+(w-im.width)//2, y+(h-im.height)//2), im)


def sheets(root):
    canvas = Image.new("RGB", (3000,740), "white")
    draw = ImageDraw.Draw(canvas)
    for i, style in enumerate(STYLE_PRESETS):
        tile(canvas, root/"styles"/style/"asset.png", (600*i,0,600,613))
        draw.text((600*i+300,650), style, fill="#1C3A4D", font=font(37), anchor="mm")
        if i:
            draw.line((i*600,100,i*600,662), fill="#D8E0E5", width=2)
    canvas.save(root/"five_styles.png", dpi=(300,300))
    canvas.thumbnail((1024,1024), Image.Resampling.LANCZOS)
    canvas.save(root/"styles_preview.jpg", quality=95)

    board = Image.new("RGB", (2048,1740), "white")
    draw = ImageDraw.Draw(board)
    captions = ["Dispersion","Tube furnace","Core–shell section","Supported particles",
                "Porous microsphere","LiF lattice","Interfacial transport"]
    for index, path in enumerate(sorted(HERE.glob("0*.yaml"))):
        x = (index%4)*512+(256 if index>=4 else 0)
        y = index//4*555
        tile(board, root/path.stem/"asset.png", (x+10,y,492,485))
        draw.text((x+256,y+505), f"{index+1:02}   {captions[index]}",
                  fill="#173548", font=font(26), anchor="mm")
    draw.line((62,1106,1986,1106), fill="#CBD8DD", width=3)
    tile(board, root/"08_flow"/"figure_300dpi.png", (16,1130,2016,597))
    board.save(root/"gallery.png", dpi=(300,300))
    board.thumbnail((1024,1024),Image.Resampling.LANCZOS)
    board.save(root/"gallery_preview.jpg",quality=95)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--sheets-only", action="store_true", help="Compose already rendered files")
    args = parser.parse_args()
    try:
        if not args.sheets_only:
            for path in sorted(HERE.glob("0*.yaml")):
                build_asset(path, args.out/path.stem, "final")
            for style in STYLE_PRESETS:
                build_asset(HERE/"03_shell.yaml", args.out/"styles"/style, "final", style)
            build_flow(HERE/"flow.yaml", args.out/"08_flow", "final")
        sheets(args.out)
    finally:
        shutdown_persistent_workers()


if __name__ == "__main__":
    main()
