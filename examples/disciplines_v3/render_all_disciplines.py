"""Render all journal-style discipline flows on the local machine.

Run this script outside the restricted sandbox after Blender and Chrome/Edge
are available. Each flow reuses the compiler's persistent Blender worker and
writes final SVG, PPTX, PNG and PDF outputs into its own directory.
"""
from pathlib import Path
from PIL import Image, ImageDraw
from sci_fig.flow_specs import build_flow

EXPECTED_FLOW_COUNT = 15


def _make_grid(items, out_path: Path, cols: int, max_width: int = 1024) -> None:
    if not items:
        return
    pad = 16
    header = 26
    cell_w = (max_width - pad * (cols + 1)) // cols
    rendered = []
    for title, png_path in items:
        with Image.open(png_path) as im:
            rgb = im.convert("RGB")
            scale = cell_w / rgb.width
            ch = max(1, round(rgb.height * scale))
            rendered.append((title, rgb.resize((cell_w, ch), Image.Resampling.LANCZOS)))
    rows = (len(rendered) + cols - 1) // cols
    row_heights = []
    for r in range(rows):
        chunk = rendered[r * cols : (r + 1) * cols]
        row_heights.append(max(im.height for _, im in chunk) + header)
    total_h = pad + sum(rh + pad for rh in row_heights)
    canvas = Image.new("RGB", (max_width, total_h), "#FFFFFF")
    draw = ImageDraw.Draw(canvas)
    y = pad
    for r in range(rows):
        chunk = rendered[r * cols : (r + 1) * cols]
        for c, (title, im) in enumerate(chunk):
            x = pad + c * (cell_w + pad)
            draw.text((x + 2, y + 4), title, fill="#1E293B")
            canvas.paste(im, (x, y + header))
            draw.rectangle([x, y + header, x + im.width - 1, y + header + im.height - 1], outline="#E2E8F0", width=1)
        y += row_heights[r] + pad
    canvas.save(out_path, format="JPEG", quality=85, optimize=True)


def main():
    root = Path(__file__).resolve().parent
    results = []
    items = []
    for flow in sorted(root.glob("*/flow.yaml")):
        if flow.name == Path(__file__).name:
            continue
        name = flow.parent.name
        print(f"[render] {name}", flush=True)
        result = build_flow(flow, flow.parent, quality="final", samples=16)
        results.append((name, result.get("compile_ms")))
        items.append((name, flow.parent / "figure_300dpi.png"))
    if len(results) != EXPECTED_FLOW_COUNT:
        raise RuntimeError(f"expected {EXPECTED_FLOW_COUNT} discipline flows, found {len(results)}")
    _make_grid(items[:4], root / "disciplines_part1_preview.jpg", cols=2, max_width=1024)
    _make_grid(items[4:], root / "disciplines_part2_preview.jpg", cols=2, max_width=1024)
    _make_grid(items, root / "disciplines_gallery_preview.jpg", cols=2, max_width=1024)
    print("[done]", results, flush=True)


if __name__ == "__main__":
    main()
